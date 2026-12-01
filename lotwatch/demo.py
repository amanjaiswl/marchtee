"""Live-demo helper: simulate a fresh morning's inbox so the Run button has
something new to chew on (a few more HCR-L14 shrinkage complaints plus noise)."""

import random
from datetime import timedelta

from .catalog import STYLES
from .config import settings
from .db import connect
from .seed import Generator


def inject_messages(n_shrink: int = 5, n_noise: int = 4) -> int:
    gen = Generator(seed=random.randint(0, 10**6))
    style_by_code = {s.code: s for s in STYLES}
    with connect() as conn:
        def buyers(sql, args, k):
            return conn.execute(sql + " order by random() limit %s", (*args, k)).fetchall()

        base = ("select o.*, oi.id as item_id, oi.lot_id, s.colour, s.size, st.code as style, l.lot_code"
                " from order_items oi join orders o on o.id = oi.order_id join skus s on s.id = oi.sku_id"
                " join styles st on st.id = s.style_id join production_lots l on l.id = oi.lot_id"
                " where o.delivered_at is not null and o.delivered_at < %s")
        picks = [("shrinkage", r) for r in buyers(base + " and l.lot_code = 'HCR-L14'",
                                                 (settings.as_of - timedelta(days=6),), n_shrink)]
        picks += [(random.choice(["fit_runs_large", "delivery_delay", "praise", "general_query", "pilling"]), r)
                  for r in buyers(base, (settings.as_of - timedelta(days=3),), n_noise)]
        seq = conn.execute("select count(*) as n from tickets").fetchone()["n"]
        for i, (cat, r) in enumerate(picks, start=1):
            order = {"order_no": r["order_no"], "customer_name": r["customer_name"], "phone": r["phone"]}
            item = {"style": r["style"], "colour": r["colour"], "size": r["size"], "lot": r["lot_code"]}
            t = gen.make_ticket(cat, order, item, settings.as_of - timedelta(minutes=5 * i), style_by_code,
                                order_level=cat in ("delivery_delay", "praise", "general_query"))
            tid = conn.execute(
                "insert into tickets(ext_id,channel,customer_name,phone,order_no,raw_text,created_at,status)"
                " values (%s,%s,%s,%s,%s,%s,%s,'open') returning id",
                (f"T-LIVE-{seq + i:05d}", t["channel"], t["customer_name"], t["phone"], t["order_no"],
                 t["raw_text"], t["created_at"])).fetchone()["id"]
            conn.execute("insert into gold_labels(ticket_id,category,customer_ask,order_item_id,lot_id)"
                         " values (%s,%s,%s,%s,%s)",
                         (tid, cat, t["gold_ask"], None if t["gold_item"] is None else r["item_id"],
                          None if t["gold_item"] is None else r["lot_id"]))
    return len(picks)
