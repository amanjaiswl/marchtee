"""One-off: make synthetic tickets read less like templates.

Gemini rewrites ~60% of messages in a more natural, varied voice while keeping
meaning, labels and order numbers. Results are saved to data/paraphrased.json
(keyed by ticket ext_id) and re-applied by `lotwatch seed`, so the dataset is
reproducible and the API is only called once.

Caveat (stated in the README too): the same model family that later extracts
these messages also paraphrased them, which can flatter its accuracy a little.
The template-only tickets in the mix act as a control.
"""

import json
import random

from pydantic import BaseModel

from .config import ROOT, settings
from .db import connect

PATH = ROOT / "data" / "paraphrased.json"

SYSTEM = """You rewrite customer-service messages for a synthetic test dataset of an Indian D2C apparel brand.
Rewrite each message so it sounds like a different real person wrote it: vary length, tone, punctuation,
typos and phrasing. Indian English and Hinglish are both natural; keep the original language mix roughly.
STRICT: keep the same problem, the same request (refund / exchange / replacement / credit / info / nothing),
the same product/colour/size facts and any order number exactly. Don't add new problems or requests.
Return one rewrite per id."""


class Rewrite(BaseModel):
    id: str
    text: str


class RewriteBatch(BaseModel):
    results: list[Rewrite]


def load() -> dict[str, dict]:
    """{ext_id: {"src": original template text, "text": rewrite}}"""
    return json.loads(PATH.read_text()) if PATH.exists() else {}


def apply(conn) -> int:
    """Apply rewrites only where the ticket still has the exact source text, so a
    change to the generator can never pin a rewrite onto the wrong message."""
    n = 0
    for ext_id, rw in load().items():
        n += conn.execute("update tickets set raw_text = %s where ext_id = %s and raw_text = %s",
                          (rw["text"], ext_id, rw["src"])).rowcount
    return n


def run(fraction: float = 0.6, batch: int = 25) -> int:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    existing = load()
    with connect() as conn:
        rows = conn.execute("select ext_id, raw_text from tickets order by id").fetchall()
    rng = random.Random(7)
    todo = [r for r in rows if rng.random() < fraction and r["ext_id"] not in existing]
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        payload = json.dumps([{"id": r["ext_id"], "message": r["raw_text"]} for r in chunk], ensure_ascii=False)
        resp = client.models.generate_content(
            model=settings.gemini_model, contents=payload,
            config=types.GenerateContentConfig(system_instruction=SYSTEM, response_mime_type="application/json",
                                               response_schema=RewriteBatch, temperature=1.0))
        out = resp.parsed if isinstance(resp.parsed, RewriteBatch) else RewriteBatch.model_validate_json(resp.text)
        src = {r["ext_id"]: r["raw_text"] for r in chunk}
        for rw in out.results:
            if rw.id in src and rw.text.strip():
                existing[rw.id] = {"src": src[rw.id], "text": rw.text.strip()}
        PATH.write_text(json.dumps(existing, ensure_ascii=False, indent=0))
        print(f"paraphrased {min(i + batch, len(todo))}/{len(todo)}")
    with connect() as conn:
        apply(conn)
    return len(existing)
