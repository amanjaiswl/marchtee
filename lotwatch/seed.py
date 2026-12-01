"""Synthetic but realistic dataset for March.

Generates the catalogue, production lots (Tiruppur), ~8.5k orders over four
months with lot traceability, and ~700 customer tickets. Three quality problems
are planted, plus one decoy that must NOT become a factory QC incident:

  1. HCR-L14 (Heavy Crew, dye house B, new fabric batch): shrinkage spike
  2. HML-L09/L10 (Hammo Lite, new pattern grading): size L runs small
  3. CCS-L07 (Classic Crew): midnight navy colour bleed
  4. Decoy: courier delay surge for orders placed 15-22 Nov (ops, not product)

Ground truth goes to gold_labels and data/planted.json; the pipeline never reads it.
"""

import json
import random
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from .catalog import SIZES, STYLES, size_down, size_up
from .config import ROOT, settings
from .db import connect, reset_all
from .seed_text import ASK_PHRASES, CITIES, FIRST_NAMES, LAST_NAMES, NOISE, TEMPLATES

UTC = timezone.utc
START = datetime(2026, 8, 1, tzinfo=UTC)
SIZE_WEIGHTS = [0.05, 0.18, 0.32, 0.27, 0.13, 0.05]
STYLE_WEIGHTS = {"HCR": 0.22, "CCS": 0.22, "HML": 0.18, "CVN": 0.07, "HPL": 0.12, "CHN": 0.07, "SLC": 0.12}
# (first lot number, number of lots) per style
LOT_PLAN = {"HCR": (11, 5), "CCS": (4, 5), "CVN": (1, 4), "HML": (6, 5), "HPL": (1, 4), "CHN": (1, 3), "SLC": (1, 4)}
DYE_HOUSES = ["Dye House A (Avinashi Rd)", "Dye House B (Palladam)", "Dye House C (Perundurai)"]
UNITS = ["Tiruppur Unit 1", "Tiruppur Unit 2"]

# Per-unit monthly-ish base probability of each product issue.
BASE_ITEM_RATES = {
    "fit_runs_small": 0.016, "fit_runs_large": 0.012, "shrinkage": 0.004,
    "pilling": 0.004, "colour_issue": 0.002, "construction_defect": 0.003, "wrong_item": 0.002,
}
BASE_ORDER_RATES = {
    "delivery_delay": 0.008, "pickup_failed": 0.003, "refund_status": 0.004,
    "general_query": 0.006, "praise": 0.007,
}
DECOY_WINDOW = (datetime(2026, 11, 15, tzinfo=UTC), datetime(2026, 11, 23, tzinfo=UTC))

PLANTED = [
    {"name": "Heavy Crew lot HCR-L14 shrinking after wash", "category": "shrinkage", "lot": "HCR-L14"},
    {"name": "Hammo Lite size L runs small from new pattern (HML-L09, HML-L10)",
     "category": "fit_runs_small", "style": "HML", "size": "L", "lots": ["HML-L09", "HML-L10"]},
    {"name": "Classic Crew midnight navy bleeding in lot CCS-L07",
     "category": "colour_issue", "lot": "CCS-L07", "colour": "midnight navy"},
]
DECOY = {"name": "Courier delay surge 15-22 Nov", "category": "delivery_delay"}


def planted_item_rate(cat: str, style: str, lot: str, colour: str, size: str) -> float | None:
    if cat == "shrinkage" and lot == "HCR-L14":
        return 0.06
    if cat == "fit_runs_small" and lot in ("HML-L09", "HML-L10") and size == "L":
        return 0.15
    if cat == "colour_issue" and lot == "CCS-L07" and colour == "midnight navy":
        return 0.14
    return None


def _template_ok(t: str, style_code: str, colour: str) -> bool:
    low = t.lower()
    if "hammo" in low and style_code != "HML":
        return False
    if "navy" in low and colour != "midnight navy":
        return False
    if "supima" in low and style_code not in ("CCS", "CVN", "CHN"):
        return False
    return True


class Generator:
    def __init__(self, seed: int = 42):
        self.rng = random.Random(seed)

    # ---------- catalogue & lots ----------
    def build_lots(self) -> list[dict]:
        rng = self.rng
        lots = []
        for st in STYLES:
            first, n = LOT_PLAN[st.code]
            span = 118 / n
            for i in range(n):
                num = first + i
                code = f"{st.code}-L{num:02d}"
                cut = date(2026, 7, 10) + timedelta(days=int(i * span + rng.randint(0, 4)))
                dye = rng.choice(DYE_HOUSES)
                batch = f"FB-{st.code}-{cut:%y%m}-{rng.randint(1, 9):02d}"
                notes = None
                if code == "HCR-L14":
                    dye = DYE_HOUSES[1]
                    batch = f"FB-HCR-{cut:%y%m}-NEW"
                    notes = "First lot on new knit supplier batch; compaction run shortened to meet dispatch date."
                if code == "HCR-L12":
                    dye = DYE_HOUSES[1]  # same dye house, normal fabric: lets the LLM rule dye house out
                if code in ("HML-L09", "HML-L10"):
                    notes = "Pattern v3: body width grading revised for L/XL."
                if code == "CCS-L07":
                    dye = DYE_HOUSES[2]
                    notes = "Midnight navy shade re-matched with new reactive dye recipe."
                lots.append({
                    "lot_code": code, "style": st.code, "fabric_batch": batch, "dye_house": dye,
                    "unit": rng.choice(UNITS), "cut_date": cut,
                    "available": datetime.combine(cut + timedelta(days=14), datetime.min.time(), UTC),
                    "notes": notes, "sold": 0,
                })
        return lots

    def pick_lot(self, lots_by_style: dict, style: str, when: datetime) -> dict:
        eligible = [lt for lt in lots_by_style[style] if lt["available"] <= when]
        if len(eligible) >= 2 and self.rng.random() < 0.3:
            return eligible[-2]
        return eligible[-1]

    # ---------- text ----------
    def product_phrase(self, st) -> str:
        r = self.rng.random()
        if r < 0.12:
            return self.rng.choice(["tee", "t-shirt", "tshirt"])
        if r < 0.3:
            return st.name
        return self.rng.choice(st.aliases)

    def render(self, cat: str, ask: str, ctx: dict) -> str:
        rng = self.rng
        style_code, colour = ctx.get("style", ""), ctx.get("c", "")
        options = [t for t in TEMPLATES[cat] if _template_ok(t, style_code, colour)]
        text = rng.choice(options).format(**ctx)
        phrases = ASK_PHRASES["exchange_size_down" if ask == "exchange_size" and cat == "fit_runs_large" else ask]
        ask_text = rng.choice(phrases).format(**ctx)
        noise = rng.choice(NOISE) if rng.random() < 0.35 and cat not in ("delivery_delay", "praise") else ""
        parts = [p for p in (text, ask_text, noise) if p]
        msg = ""
        for part in parts:
            if msg and msg[-1] not in ".!?":
                msg += rng.choice([".", ".", "!", ","])
            msg = f"{msg} {part}".strip()
        if rng.random() < 0.25:
            msg = rng.choice(["Hi", "Hello team,", "hey", "Hi March,", "Namaste"]) + " " + msg
        if ctx.get("o") and rng.random() < 0.3:
            msg += rng.choice([f" Order {ctx['o']}.", f" (order no {ctx['o']})", f" #{ctx['o']}"])
        if rng.random() < 0.2:
            msg = msg.lower()
        return msg

    def choose_ask(self, cat: str) -> str:
        r = self.rng.random()
        if cat in ("fit_runs_small", "fit_runs_large"):
            return "exchange_size" if r < 0.7 else "refund" if r < 0.9 else "none"
        if cat in ("shrinkage", "pilling", "colour_issue", "construction_defect"):
            return "replacement" if r < 0.35 else "refund" if r < 0.7 else "store_credit" if r < 0.8 else "none"
        if cat == "wrong_item":
            return "replacement" if r < 0.7 else "refund"
        if cat == "delivery_delay":
            return "info" if r < 0.85 else "refund"
        if cat in ("pickup_failed", "refund_status", "general_query"):
            return "info" if cat != "general_query" else "none"
        return "none"

    # ---------- main ----------
    def generate(self) -> dict:
        rng = self.rng
        as_of = settings.as_of
        lots = self.build_lots()
        lots_by_style = defaultdict(list)
        for lt in lots:
            lots_by_style[lt["style"]].append(lt)
        style_by_code = {s.code: s for s in STYLES}

        customers: list[tuple[str, str]] = []
        orders, items, tickets = [], [], []
        order_seq = 10001
        days = (as_of - START).days
        city_names, city_w = zip(*CITIES)
        for day in range(days):
            d0 = START + timedelta(days=day)
            n = int(55 + 25 * day / days + (15 if d0.weekday() >= 5 else 0) + rng.gauss(0, 6))
            for _ in range(max(n, 20)):
                placed = d0 + timedelta(minutes=rng.randint(0, 1439))
                if customers and rng.random() < 0.2:
                    name, phone = rng.choice(customers)
                else:
                    name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
                    phone = f"+91 9{rng.randint(100000000, 999999999)}"
                    customers.append((name, phone))
                city = rng.choices(city_names, city_w)[0]
                in_decoy = DECOY_WINDOW[0] <= placed < DECOY_WINDOW[1]
                transit = rng.randint(5, 9) if in_decoy and rng.random() < 0.5 else rng.randint(1, 4)
                delivered = placed + timedelta(days=transit, hours=rng.randint(0, 10))
                if delivered > as_of:
                    delivered = None
                order = {"order_no": f"MR-{order_seq}", "customer_name": name, "phone": phone,
                         "city": city, "placed_at": placed, "delivered_at": delivered, "items": []}
                order_seq += 1
                for _ in range(rng.choices([1, 2, 3], [0.55, 0.3, 0.15])[0]):
                    st = style_by_code[rng.choices(list(STYLE_WEIGHTS), list(STYLE_WEIGHTS.values()))[0]]
                    lot = self.pick_lot(lots_by_style, st.code, placed)
                    lot["sold"] += 1
                    item = {"order": order, "style": st.code, "colour": rng.choice(st.colours),
                            "size": rng.choices(SIZES, SIZE_WEIGHTS)[0], "lot": lot["lot_code"],
                            "price": st.price_inr, "final_sale": rng.random() < 0.05}
                    order["items"].append(item)
                    items.append(item)
                orders.append(order)

                # ---- order-level tickets ----
                for cat, p in BASE_ORDER_RATES.items():
                    if cat == "delivery_delay" and in_decoy:
                        p = 0.07
                    if cat in ("pickup_failed", "refund_status") and not delivered:
                        continue
                    if rng.random() < p:
                        if cat == "delivery_delay":
                            created = placed + timedelta(days=rng.randint(3, 6), hours=rng.randint(0, 12))
                        elif cat in ("pickup_failed", "refund_status"):
                            created = delivered + timedelta(days=rng.randint(5, 20))
                        elif delivered:
                            created = delivered + timedelta(days=rng.randint(0, 10))
                        else:
                            created = placed + timedelta(days=1)
                        it = rng.choice(order["items"])
                        tickets.append(self.make_ticket(cat, order, it, created, style_by_code, order_level=True))

                # ---- item-level product tickets ----
                if not delivered:
                    continue
                for it in order["items"]:
                    for cat, p in BASE_ITEM_RATES.items():
                        planted = planted_item_rate(cat, it["style"], it["lot"], it["colour"], it["size"])
                        if rng.random() < (planted if planted is not None else p):
                            lag = (rng.randint(1, 8) if cat in ("fit_runs_small", "fit_runs_large", "wrong_item")
                                   else rng.randint(4, 25))
                            created = delivered + timedelta(days=lag, hours=rng.randint(0, 12))
                            tickets.append(self.make_ticket(cat, order, it, created, style_by_code))
                            break

        tickets = [t for t in tickets if t["created_at"] <= as_of]
        tickets.sort(key=lambda t: t["created_at"])
        for lt in lots:
            lt["qty"] = int(lt["sold"] * rng.uniform(1.12, 1.4)) + 40
        return {"lots": lots, "orders": orders, "items": items, "tickets": tickets}

    def make_ticket(self, cat, order, item, created, style_by_code, order_level=False) -> dict:
        rng = self.rng
        st = style_by_code[item["style"]]
        size = item["size"]
        other_colours = [c for c in st.colours if c != item["colour"]] or [item["colour"]]
        ctx = {
            "p": self.product_phrase(st), "c": item["colour"], "s": size,
            "su": size_up(size), "sd": size_down(size), "o": order["order_no"],
            "d": rng.randint(4, 12), "c2": rng.choice(other_colours),
            "s2": rng.choice([s for s in SIZES if s != size]), "style": st.code,
        }
        ask = self.choose_ask(cat)
        channel = rng.choices(["return_form", "whatsapp", "email", "review"], [0.35, 0.4, 0.2, 0.05])[0]
        order_no = order["order_no"] if channel == "return_form" or rng.random() < 0.3 else None
        phone = order["phone"] if channel != "review" else None
        return {
            "channel": channel, "customer_name": order["customer_name"], "phone": phone,
            "order_no": order_no, "raw_text": self.render(cat, ask, ctx), "created_at": created,
            # A question is a request for information. (Relabelled after rendering so the
            # random stream, and therefore the dataset, stays identical.)
            "gold_category": cat, "gold_ask": "info" if cat == "general_query" else ask,
            "gold_item": None if order_level else item, "gold_lot": None if order_level else item["lot"],
        }


def write_to_db(data: dict) -> dict:
    as_of = settings.as_of
    with connect() as conn:
        style_ids = {}
        for st in STYLES:
            style_ids[st.code] = conn.execute(
                "insert into styles(code,name,fabric,fit,price_inr) values (%s,%s,%s,%s,%s) returning id",
                (st.code, st.name, st.fabric, st.fit, st.price_inr)).fetchone()["id"]
        sku_ids = {}
        for st in STYLES:
            for c in st.colours:
                for s in SIZES:
                    code = f"{st.code}-{c.upper().replace(' ', '')[:6]}-{s}"
                    sku_ids[(st.code, c, s)] = conn.execute(
                        "insert into skus(style_id,colour,size,sku_code) values (%s,%s,%s,%s) returning id",
                        (style_ids[st.code], c, s, code)).fetchone()["id"]
        lot_ids = {}
        for lt in data["lots"]:
            lot_ids[lt["lot_code"]] = conn.execute(
                "insert into production_lots(lot_code,style_id,fabric_batch,dye_house,unit,cut_date,qty,notes)"
                " values (%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                (lt["lot_code"], style_ids[lt["style"]], lt["fabric_batch"], lt["dye_house"], lt["unit"],
                 lt["cut_date"], lt["qty"], lt["notes"])).fetchone()["id"]

        with conn.cursor() as cur:
            for o in data["orders"]:
                cur.execute(
                    "insert into orders(order_no,customer_name,phone,city,placed_at,delivered_at)"
                    " values (%s,%s,%s,%s,%s,%s) returning id",
                    (o["order_no"], o["customer_name"], o["phone"], o["city"], o["placed_at"], o["delivered_at"]))
                o["id"] = cur.fetchone()["id"]
            rows = [(it["order"]["id"], sku_ids[(it["style"], it["colour"], it["size"])], lot_ids[it["lot"]],
                     1, it["price"], it["final_sale"]) for it in data["items"]]
            cur.executemany(
                "insert into order_items(order_id,sku_id,lot_id,qty,unit_price,final_sale)"
                " values (%s,%s,%s,%s,%s,%s) returning id", rows, returning=True)
            ids = []
            while True:
                ids.append(cur.fetchone()["id"])
                if not cur.nextset():
                    break
            for it, iid in zip(data["items"], ids):
                it["id"] = iid

            for n, t in enumerate(data["tickets"], start=1):
                status = "open" if t["created_at"] >= as_of - timedelta(days=5) else "closed"
                cur.execute(
                    "insert into tickets(ext_id,channel,customer_name,phone,order_no,raw_text,created_at,status)"
                    " values (%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                    (f"T-{n:05d}", t["channel"], t["customer_name"], t["phone"], t["order_no"],
                     t["raw_text"], t["created_at"], status))
                tid = cur.fetchone()["id"]
                gi = t["gold_item"]
                cur.execute(
                    "insert into gold_labels(ticket_id,category,customer_ask,order_item_id,lot_id) values (%s,%s,%s,%s,%s)",
                    (tid, t["gold_category"], t["gold_ask"], gi["id"] if gi else None,
                     lot_ids[t["gold_lot"]] if t["gold_lot"] else None))
    return {"styles": len(STYLES), "lots": len(data["lots"]), "orders": len(data["orders"]),
            "units": len(data["items"]), "tickets": len(data["tickets"])}


def run(seed: int = 42) -> dict:
    reset_all()
    data = Generator(seed).generate()
    stats = write_to_db(data)
    if seed == 42:  # re-apply the saved Gemini paraphrases (see paraphrase.py), if any
        from . import paraphrase

        with connect() as conn:
            stats["paraphrased"] = paraphrase.apply(conn)
    export()
    return stats


def export() -> None:
    """Write the dataset as plain files too (handy for reviewers and other tools)."""
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "planted.json").write_text(json.dumps({"planted": PLANTED, "decoy": DECOY}, indent=2))
    with connect() as conn, open(ROOT / "data" / "tickets.jsonl", "w") as f:
        rows = conn.execute(
            "select t.ext_id, t.channel, t.order_no, t.raw_text, t.created_at, g.category, g.customer_ask,"
            " l.lot_code from tickets t join gold_labels g on g.ticket_id = t.id"
            " left join production_lots l on l.id = g.lot_id order by t.id").fetchall()
        for r in rows:
            f.write(json.dumps({"id": r["ext_id"], "channel": r["channel"], "order_no": r["order_no"],
                                "text": r["raw_text"], "created_at": r["created_at"].isoformat(),
                                "gold_category": r["category"], "gold_ask": r["customer_ask"],
                                "gold_lot": r["lot_code"]}, ensure_ascii=False) + "\n")
