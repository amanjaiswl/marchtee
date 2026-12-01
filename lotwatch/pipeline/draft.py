"""Step 4b (LLM): explain incidents and draft messages. Nothing is sent: every
draft waits for a human to approve or edit it in the dashboard."""

from psycopg.types.json import Jsonb

from ..catalog import CATEGORIES
from ..config import settings
from ..llm.client import LLM
from . import policy


def incident_context(conn, inc_id: int) -> dict:
    inc = conn.execute(
        "select i.*, st.name as style_name, st.code as style_code, st.fabric, l.lot_code, l.fabric_batch,"
        " l.dye_house, l.unit, l.cut_date, l.qty as lot_qty, l.notes as lot_notes"
        " from incidents i join styles st on st.id = i.style_id left join production_lots l on l.id = i.lot_id"
        " where i.id = %s", (inc_id,)).fetchone()
    cat = inc["category"]
    siblings = conn.execute(
        "select l.lot_code, l.fabric_batch, l.dye_house, l.unit, l.cut_date, l.notes,"
        " count(distinct oi.id) as units,"
        " count(e.ticket_id) filter (where e.category = %s) as issues"
        " from production_lots l left join order_items oi on oi.lot_id = l.id"
        " left join ticket_extractions e on e.order_item_id = oi.id"
        " where l.style_id = %s group by l.id order by l.cut_date", (cat, inc["style_id"])).fetchall()
    for s in siblings:
        s["rate_pct"] = round(100 * s["issues"] / s["units"], 2) if s["units"] else None
    samples = conn.execute(
        "select t.raw_text, e.summary_en, e.customer_ask, s.size, s.colour, t.created_at::date as date"
        " from ticket_extractions e join tickets t on t.id = e.ticket_id left join skus s on s.id = e.sku_id"
        " where e.ticket_id = any(%s) order by t.created_at desc limit 12", (inc["ticket_ids"],)).fetchall()
    dist = conn.execute(
        "select s.size, s.colour, count(*) as n from ticket_extractions e join skus s on s.id = e.sku_id"
        " where e.ticket_id = any(%s) group by 1, 2 order by n desc limit 10", (inc["ticket_ids"],)).fetchall()
    sold = None
    unsold = None
    if inc["lot_id"]:
        sold = conn.execute("select count(*) as n from order_items where lot_id = %s", (inc["lot_id"],)).fetchone()["n"]
        unsold = max(inc["lot_qty"] - sold, 0)
    return {
        "incident": {
            "category": cat, "category_label": CATEGORIES[cat], "scope": inc["scope"],
            "style_name": inc["style_name"], "style_fabric": inc["fabric"], "lot_code": inc["lot_code"],
            "colour": inc["colour"], "size": inc["size"], "issues": inc["issues"], "units": inc["units"],
            "rate_pct": round(100 * inc["rate"], 2), "baseline_pct": round(100 * inc["baseline"], 2),
            "lift": round(inc["lift"], 1), "p_value": f"{inc['p_value']:.1e}",
        },
        "lot_facts": None if not inc["lot_id"] else {
            "lot_code": inc["lot_code"], "fabric_batch": inc["fabric_batch"], "dye_house": inc["dye_house"],
            "unit": inc["unit"], "cut_date": inc["cut_date"], "notes": inc["lot_notes"],
            "produced": inc["lot_qty"], "sold": sold, "unsold_in_warehouse": unsold,
        },
        "sibling_lots_same_style": siblings,
        "complaints_by_size_colour": dist,
        "customer_quotes": samples,
        "today": settings.as_of.date(),
    }


def brief_incident(conn, llm: LLM, inc_id: int, run_id=None) -> None:
    ctx = incident_context(conn, inc_id)
    b = llm.brief(ctx, run_id)
    conn.execute("update incidents set brief = %s, updated_at = now() where id = %s",
                 (Jsonb({**b.model_dump(), "model": llm.model}), inc_id))
    unit = (ctx["lot_facts"] or {}).get("unit") or "Tiruppur"
    conn.execute(
        "insert into drafts(kind, incident_id, recipient, subject, body) values ('qc_note', %s, %s, %s, %s)"
        " on conflict (incident_id) where kind = 'qc_note' do update set subject = excluded.subject,"
        " body = excluded.body, created_at = now() where drafts.status = 'draft'",
        (inc_id, f"QC Lead, {unit}", b.qc_note_subject, b.qc_note_body))


def _open_tickets_needing_reply(conn) -> list[dict]:
    return conn.execute(
        "select t.id as ticket_id, t.raw_text, t.customer_name, t.channel, t.created_at, t.phone,"
        " e.category, e.customer_ask, e.summary_en, e.language, e.order_item_id,"
        " o.order_no, o.delivered_at, oi.final_sale, st.name || ' ' || s.colour || ' ' || s.size as product"
        " from tickets t join ticket_extractions e on e.ticket_id = t.id"
        " left join order_items oi on oi.id = e.order_item_id left join orders o on o.id = oi.order_id"
        " left join skus s on s.id = oi.sku_id left join styles st on st.id = s.style_id"
        " left join drafts d on d.ticket_id = t.id and d.kind = 'customer_reply'"
        " where t.status = 'open' and d.id is null order by t.created_at desc limit %s",
        (settings.max_replies_per_run,)).fetchall()


def draft_replies(conn, llm: LLM, run_id=None, progress=lambda m: None) -> int:
    rows = _open_tickets_needing_reply(conn)
    if not rows:
        return 0
    known = {r["tid"] for r in conn.execute(
        "select unnest(ticket_ids) as tid from incidents where status <> 'resolved'").fetchall()}
    items = []
    for r in rows:
        item = None
        if r["order_item_id"]:
            item = {"delivered_at": r["delivered_at"], "final_sale": r["final_sale"],
                    "order_no": r["order_no"], "product": r["product"]}
        pol = policy.decide(r["category"], r["customer_ask"], r["created_at"], item, r["ticket_id"] in known)
        items.append({"ticket_id": r["ticket_id"], "customer_name": r["customer_name"], "channel": r["channel"],
                      "message": r["raw_text"], "language": r["language"], "summary": r["summary_en"],
                      "incident_known": r["ticket_id"] in known, "policy": pol})
    n = 0
    for i in range(0, len(items), 10):
        batch = items[i:i + 10]
        for it, rep in zip(batch, llm.replies(batch, run_id)):
            conn.execute(
                "insert into drafts(kind, ticket_id, recipient, subject, body, policy)"
                " values ('customer_reply', %s, %s, %s, %s, %s) on conflict do nothing",
                (it["ticket_id"], it["customer_name"] or "customer", f"Re: your message ({it['channel']})",
                 rep.reply, Jsonb(it["policy"])))
            n += 1
        progress(f"replies: {n}/{len(items)} drafted")
    return n
