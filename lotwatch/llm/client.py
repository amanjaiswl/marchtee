"""LLM access behind one small interface with two implementations:

- GeminiLLM: Gemini Flash with structured output, a Postgres response cache,
  retry/backoff on rate limits, and per-call token + cost logging.
- RuleLLM: keyword rules; used when no API key is set, in tests, and as the
  eval baseline.
"""

import hashlib
import json
import logging
import time

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from ..config import settings
from ..db import connect
from . import prompts, rules
from .schemas import ExtractionBatch, IncidentBrief, Reply, ReplyBatch, TicketExtraction

log = logging.getLogger(__name__)


def _log_call(run_id, purpose, model, version, tin=0, tout=0, ms=0, cached=False, ok=True, error=None):
    cost = (tin * settings.price_in_per_m + tout * settings.price_out_per_m) / 1e6
    with connect() as conn:
        conn.execute(
            "insert into llm_calls(run_id,purpose,model,prompt_version,input_tokens,output_tokens,cost_usd,"
            "latency_ms,cached,ok,error) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (run_id, purpose, model, version, tin, tout, 0 if cached else cost, ms, cached, ok, error))


class LLM:
    model = "base"

    def extract_batch(self, tickets: list[dict], run_id=None) -> list[TicketExtraction]:
        raise NotImplementedError

    def brief(self, ctx: dict, run_id=None) -> IncidentBrief:
        raise NotImplementedError

    def replies(self, items: list[dict], run_id=None) -> list[Reply]:
        raise NotImplementedError


class RuleLLM(LLM):
    model = "rules-baseline"

    def extract_batch(self, tickets, run_id=None):
        return [rules.extract(t) for t in tickets]

    def brief(self, ctx, run_id=None):
        return rules.brief(ctx)

    def replies(self, items, run_id=None):
        return [Reply(ticket_id=str(i["ticket_id"]), reply=rules.reply(i)) for i in items]


class GeminiLLM(LLM):
    def __init__(self, model: str | None = None):
        from google import genai

        self.model = model or settings.gemini_model
        self.client = genai.Client(api_key=settings.gemini_api_key)

    def _config(self, system: str, schema: type[BaseModel], think: bool):
        from google.genai import types

        kw = dict(system_instruction=system, response_mime_type="application/json",
                  response_schema=schema, temperature=0.2)
        if not think:  # high-volume steps: keep reasoning short for latency and cost
            if self.model.startswith("gemini-2.5"):
                kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
            else:
                kw["thinking_config"] = types.ThinkingConfig(thinking_level="low")
        return types.GenerateContentConfig(**kw)

    def _call(self, purpose, version, system, prompt, schema, run_id=None, think=False):
        key = hashlib.sha256(json.dumps([self.model, version, system, prompt, schema.__name__]).encode()).hexdigest()
        with connect() as conn:
            hit = conn.execute("select response from llm_cache where key=%s", (key,)).fetchone()
        if hit:
            _log_call(run_id, purpose, self.model, version, cached=True)
            return schema.model_validate(hit["response"])

        from google.genai import errors

        delay, last_err = 2.0, None
        for attempt in range(6):
            t0 = time.monotonic()
            try:
                resp = self.client.models.generate_content(
                    model=self.model, contents=prompt, config=self._config(system, schema, think))
                ms = int((time.monotonic() - t0) * 1000)
                data = resp.parsed if isinstance(resp.parsed, schema) else schema.model_validate_json(resp.text)
                um = resp.usage_metadata
                tin = um.prompt_token_count or 0
                tout = (um.candidates_token_count or 0) + (getattr(um, "thoughts_token_count", 0) or 0)
                _log_call(run_id, purpose, self.model, version, tin, tout, ms)
                with connect() as conn:
                    conn.execute("insert into llm_cache(key,response) values (%s,%s) on conflict do nothing",
                                 (key, Jsonb(data.model_dump())))
                return data
            except errors.APIError as e:
                last_err = e
                if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                    log.warning("Gemini %s (attempt %d), retrying in %.0fs", e.code, attempt + 1, delay)
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
                    continue
                break
            except Exception as e:  # malformed JSON / validation: retry once, then give up
                last_err = e
                if attempt < 1:
                    continue
                break
        _log_call(run_id, purpose, self.model, version, ok=False, error=str(last_err)[:500])
        raise RuntimeError(f"Gemini call failed for {purpose}: {last_err}")

    def extract_batch(self, tickets, run_id=None):
        out = self._call("extract", prompts.EXTRACT_VERSION, prompts.EXTRACT_SYSTEM,
                         prompts.extract_prompt(tickets), ExtractionBatch, run_id)
        by_id = {r.ticket_id: r for r in out.results}
        results = []
        for t in tickets:
            r = by_id.get(str(t["id"]))
            if r is None:  # model dropped one: retry it alone
                single = self._call("extract", prompts.EXTRACT_VERSION, prompts.EXTRACT_SYSTEM,
                                    prompts.extract_prompt([t]), ExtractionBatch, run_id)
                r = single.results[0] if single.results else None
            if r is None:
                r = rules.extract(t)
                r.confidence = 0.0
            r.ticket_id = str(t["id"])
            results.append(r)
        return results

    def brief(self, ctx, run_id=None):
        return self._call("brief", prompts.BRIEF_VERSION, prompts.BRIEF_SYSTEM,
                          prompts.brief_prompt(ctx), IncidentBrief, run_id, think=True)

    def replies(self, items, run_id=None):
        out = self._call("reply", prompts.REPLY_VERSION, prompts.REPLY_SYSTEM,
                         prompts.reply_prompt(items), ReplyBatch, run_id)
        by_id = {r.ticket_id: r for r in out.results}
        return [by_id.get(str(i["ticket_id"])) or Reply(ticket_id=str(i["ticket_id"]), reply=rules.reply(i))
                for i in items]


def get_llm() -> LLM:
    return GeminiLLM() if settings.use_gemini else RuleLLM()
