"""Step 1: turn raw customer messages into structured issues (LLM), then apply
deterministic guardrails before anything downstream trusts the output."""

import re
from concurrent.futures import ThreadPoolExecutor

from ..config import settings
from ..llm.client import LLM, RuleLLM
from ..llm.schemas import TicketExtraction

REVIEW_CONFIDENCE = 0.6


def pending_tickets(conn) -> list[dict]:
    return conn.execute(
        "select t.* from tickets t left join ticket_extractions e on e.ticket_id = t.id"
        " where e.ticket_id is null order by t.created_at").fetchall()


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def guardrails(ticket: dict, ext: TicketExtraction) -> tuple[TicketExtraction, bool, list[str]]:
    """Returns (extraction, needs_review, reasons). The evidence quote must really
    exist in the message: a cheap, strong check against hallucinated labels."""
    reasons = []
    if ext.evidence and _norm(ext.evidence) not in _norm(ticket["raw_text"]):
        reasons.append("evidence not found verbatim in message")
        ext.confidence = min(ext.confidence, 0.5)
    if not ext.evidence:
        reasons.append("no evidence quote")
    ext.confidence = max(0.0, min(1.0, ext.confidence))
    if ext.confidence < REVIEW_CONFIDENCE:
        reasons.append(f"low confidence {ext.confidence:.2f}")
    return ext, bool(reasons), reasons


def extract_all(llm: LLM, tickets: list[dict], run_id=None, progress=lambda m: None):
    size = settings.extract_batch_size
    batches = [tickets[i:i + size] for i in range(0, len(tickets), size)]
    results: list[tuple[dict, TicketExtraction, bool, list[str]]] = []
    done = 0

    def work(batch):
        return batch, llm.extract_batch(batch, run_id)

    workers = 1 if isinstance(llm, RuleLLM) else settings.llm_concurrency
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for batch, exts in pool.map(work, batches):
            for t, e in zip(batch, exts):
                e, review, reasons = guardrails(t, e)
                results.append((t, e, review, reasons))
            done += len(batch)
            progress(f"extract: {done}/{len(tickets)} tickets read")
    return results
