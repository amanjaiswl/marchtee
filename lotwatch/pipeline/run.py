"""The daily loop: read -> link -> detect -> explain -> draft. Run it from cron,
the CLI (`lotwatch run`) or the dashboard's Run button."""

import time

from psycopg.types.json import Jsonb

from ..catalog import QC_CATEGORIES
from ..db import connect
from ..llm.client import LLM, get_llm
from . import detect, draft, extract, resolve


def run_pipeline(progress=print, llm: LLM | None = None) -> dict:
    llm = llm or get_llm()
    t0 = time.monotonic()
    with connect() as conn:
        run_id = conn.execute("insert into pipeline_runs default values returning id").fetchone()["id"]
    lines: list[str] = []

    def say(msg: str):
        lines.append(msg)
        progress(msg)

    stats: dict = {"model": llm.model}
    try:
        say(f"run #{run_id} started with model {llm.model}")
        with connect() as conn:
            tickets = extract.pending_tickets(conn)
        say(f"ingest: {len(tickets)} new tickets")
        stats["tickets"] = len(tickets)

        results = extract.extract_all(llm, tickets, run_id, say)
        resolved = review = 0
        from ..llm.prompts import EXTRACT_VERSION
        with connect() as conn:
            for t, e, needs_review, _reasons in results:
                link = resolve.resolve(conn, t, e)
                resolved += link["lot_id"] is not None
                if e.category in QC_CATEGORIES and link["lot_id"] is None:
                    needs_review = True  # a quality complaint we can't trace needs a person
                review += needs_review
                conn.execute(
                    "insert into ticket_extractions(ticket_id,category,severity,customer_ask,style_code,colour,size,"
                    "summary_en,evidence,language,confidence,needs_review,order_item_id,sku_id,lot_id,resolve_method,"
                    "model,prompt_version) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                    " on conflict (ticket_id) do nothing",
                    (t["id"], e.category, e.severity, e.customer_ask, e.style_code, e.colour, e.size, e.summary_en,
                     e.evidence, e.language, e.confidence, needs_review, link["order_item_id"], link["sku_id"],
                     link["lot_id"], link["method"], llm.model, EXTRACT_VERSION))
        stats.update(linked_to_lot=resolved, needs_review=review)
        say(f"resolve: {resolved}/{len(results)} linked to a production lot, {review} flagged for human review")

        with connect() as conn:
            cands, new_ids, updated_ids = detect.detect(conn)
        stats.update(incidents_new=len(new_ids), incidents_updated=len(updated_ids))
        for c in cands:
            say(f"detect: {c.category} {c.scope}={c.key} {c.issues}/{c.units} units, "
                f"{c.lift:.1f}x baseline, p={c.p_value:.1e}")
        say(f"detect: {len(new_ids)} new incidents, {len(updated_ids)} updated")

        with connect() as conn:
            to_brief = [r["id"] for r in conn.execute(
                "select id from incidents where status <> 'resolved' and (brief is null or id = any(%s))",
                (new_ids + updated_ids,)).fetchall()]
        for inc_id in to_brief:
            with connect() as conn:
                draft.brief_incident(conn, llm, inc_id, run_id)
            say(f"brief: incident #{inc_id} explained, factory QC note drafted")

        with connect() as conn:
            n = draft.draft_replies(conn, llm, run_id, say)
        stats["replies_drafted"] = n

        with connect() as conn:
            usage = conn.execute(
                "select count(*) filter (where not cached) as calls, count(*) filter (where cached) as cached,"
                " coalesce(sum(input_tokens),0) as tin, coalesce(sum(output_tokens),0) as tout,"
                " coalesce(sum(cost_usd),0) as cost from llm_calls where run_id = %s", (run_id,)).fetchone()
        stats.update(llm_calls=usage["calls"], llm_cached=usage["cached"], input_tokens=usage["tin"],
                     output_tokens=usage["tout"], cost_usd=round(usage["cost"], 4),
                     seconds=round(time.monotonic() - t0, 1))
        say(f"done in {stats['seconds']}s: {usage['calls']} LLM calls ({usage['cached']} cached), "
            f"{usage['tin'] + usage['tout']:,} tokens, ~${stats['cost_usd']:.4f}")
        status = "ok"
    except Exception as e:
        say(f"FAILED: {e}")
        stats["error"] = str(e)
        status = "failed"
    with connect() as conn:
        conn.execute("update pipeline_runs set finished_at = now(), status = %s, stats = %s, log = %s where id = %s",
                     (status, Jsonb(stats), lines, run_id))
    stats["run_id"], stats["status"] = run_id, status
    return stats
