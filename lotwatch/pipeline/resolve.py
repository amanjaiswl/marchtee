"""Step 2 (deterministic): link a ticket to the exact order item, SKU and
production lot. The LLM only supplies hints (style/colour/size mentions); the
join to orders and lots is plain SQL, so traceability can't be hallucinated."""

import re

from ..llm.schemas import TicketExtraction

ORDER_RE = re.compile(r"MR[-\s]?(\d{5})", re.I)


def _norm_order(ref: str | None) -> str | None:
    if not ref:
        return None
    m = ORDER_RE.search(ref) or re.fullmatch(r"\s*#?(\d{5})\s*", ref)
    return f"MR-{m.group(1)}" if m else None


def _items_for_orders(conn, order_ids: list[int]) -> list[dict]:
    if not order_ids:
        return []
    return conn.execute(
        "select oi.id as order_item_id, oi.sku_id, oi.lot_id, oi.order_id, s.colour, s.size, st.code as style_code,"
        " o.placed_at from order_items oi join skus s on s.id = oi.sku_id join styles st on st.id = s.style_id"
        " join orders o on o.id = oi.order_id where oi.order_id = any(%s) order by o.placed_at desc, oi.id",
        (order_ids,)).fetchall()


def _score(item: dict, ext: TicketExtraction) -> int:
    score = 0
    if ext.style_code != "unknown":
        score += 4 if item["style_code"] == ext.style_code else -2
    if ext.colour != "unknown" and item["colour"] == ext.colour:
        score += 2
    if ext.size != "unknown" and item["size"] == ext.size:
        score += 1
    return score


def resolve(conn, ticket: dict, ext: TicketExtraction) -> dict:
    out = {"order_item_id": None, "sku_id": None, "lot_id": None, "method": "unresolved"}
    order_ids, method = [], None
    for ref in (ticket.get("order_no"), ext.order_ref, ticket["raw_text"]):
        no = _norm_order(ref)
        if no:
            row = conn.execute("select id from orders where order_no = %s", (no,)).fetchone()
            if row:
                order_ids, method = [row["id"]], "order_no"
                break
    if not order_ids and ticket.get("phone"):
        rows = conn.execute(
            "select id from orders where phone = %s and placed_at <= %s order by placed_at desc limit 3",
            (ticket["phone"], ticket["created_at"])).fetchall()
        order_ids, method = [r["id"] for r in rows], "phone"

    items = _items_for_orders(conn, order_ids)
    if items:
        scored = sorted(items, key=lambda it: _score(it, ext), reverse=True)  # stable: most recent first on ties
        best = scored[0]
        top = _score(best, ext)
        ambiguous = len(items) > 1 and sum(1 for it in items if _score(it, ext) == top) > 1
        out.update(order_item_id=best["order_item_id"], sku_id=best["sku_id"], lot_id=best["lot_id"],
                   method=method + (":ambiguous" if ambiguous else ""))
        return out

    # No order found: best effort SKU from the text; lot stays unknown.
    if ext.style_code != "unknown" and ext.colour != "unknown" and ext.size != "unknown":
        row = conn.execute(
            "select s.id from skus s join styles st on st.id = s.style_id"
            " where st.code = %s and s.colour = %s and s.size = %s",
            (ext.style_code, ext.colour, ext.size)).fetchone()
        if row:
            out.update(sku_id=row["id"], method="catalogue_guess")
    return out
