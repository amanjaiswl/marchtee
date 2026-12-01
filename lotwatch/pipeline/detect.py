"""Step 3 (deterministic): find complaint rates that are abnormally high for a
lot, lot x colour, lot x size or style x size, relative to the same style's
other production. No LLM here: a false alarm to the factory is expensive, so
this is plain counting plus a Poisson tail test with minimum-count and lift gates."""

import math
from collections import defaultdict
from dataclasses import dataclass, field

from ..catalog import FIT_CATEGORIES, QC_CATEGORIES
from ..config import settings


def poisson_sf(k: int, lam: float) -> float:
    """P(X >= k) for X ~ Poisson(lam), computed in log space (no underflow)."""
    if k <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    log_lam = math.log(lam)
    if k <= lam:  # bulk of the mass is above k: 1 - CDF(k-1) is well conditioned
        cdf = sum(math.exp(-lam + i * log_lam - math.lgamma(i + 1)) for i in range(k))
        return max(0.0, 1.0 - cdf)
    total, i = 0.0, k  # upper tail: terms shrink geometrically, sum directly
    while i < k + 10000:
        t = math.exp(-lam + i * log_lam - math.lgamma(i + 1))
        total += t
        if t < total * 1e-15:
            break
        i += 1
    return min(1.0, total)


@dataclass
class Candidate:
    category: str
    scope: str
    key: tuple
    style_id: int
    lot_id: int | None = None
    colour: str | None = None
    size: str | None = None
    issues: int = 0
    units: int = 0
    baseline: float = 0.0
    p_value: float = 1.0
    ticket_ids: list[int] = field(default_factory=list)

    @property
    def rate(self) -> float:
        return self.issues / self.units if self.units else 0.0

    @property
    def lift(self) -> float:
        return self.rate / self.baseline if self.baseline else float("inf")

    @property
    def incident_key(self) -> str:
        return f"{self.category}|{self.scope}|" + "|".join(str(k) for k in self.key)


SCOPES = {
    "lot": lambda r: (r["lot_id"],),
    "lot_colour": lambda r: (r["lot_id"], r["colour"]),
    "lot_size": lambda r: (r["lot_id"], r["size"]),
    "style_size": lambda r: (r["style_id"], r["size"]),
}


def load(conn):
    units = conn.execute(
        "select oi.lot_id, l.style_id, s.colour, s.size, sum(oi.qty)::int as n"
        " from order_items oi join orders o on o.id = oi.order_id join skus s on s.id = oi.sku_id"
        " join production_lots l on l.id = oi.lot_id where o.delivered_at is not null"
        " group by 1, 2, 3, 4").fetchall()
    issues = conn.execute(
        "select e.ticket_id, e.category, oi.lot_id, l.style_id, s.colour, s.size"
        " from ticket_extractions e join order_items oi on oi.id = e.order_item_id"
        " join skus s on s.id = oi.sku_id join production_lots l on l.id = oi.lot_id"
        " where e.category = any(%s)", (list(QC_CATEGORIES),)).fetchall()
    return units, issues


def find_candidates(units: list[dict], issues: list[dict]) -> list[Candidate]:
    min_issues, min_lift, max_p = settings.min_issues, settings.min_lift, settings.max_p_value
    total_units = sum(u["n"] for u in units) or 1
    style_units = defaultdict(int)
    for u in units:
        style_units[u["style_id"]] += u["n"]

    flagged = []
    for cat in QC_CATEGORIES:
        cat_issues = [i for i in issues if i["category"] == cat]
        if not cat_issues:
            continue
        global_rate = len(cat_issues) / total_units
        style_issues = defaultdict(int)
        for i in cat_issues:
            style_issues[i["style_id"]] += 1
        for scope, keyf in SCOPES.items():
            if scope == "style_size" and cat not in FIT_CATEGORIES:
                continue
            g_units, g_style = defaultdict(int), {}
            for u in units:
                k = keyf(u)
                g_units[k] += u["n"]
                g_style[k] = u["style_id"]
            g_issues = defaultdict(list)
            for i in cat_issues:
                g_issues[keyf(i)].append(i["ticket_id"])
            for k, tids in g_issues.items():
                n, sid = g_units.get(k, 0), g_style.get(k)
                if len(tids) < min_issues or not n or sid is None:
                    continue
                rest_units = style_units[sid] - n
                rest_issues = style_issues[sid] - len(tids)
                base = rest_issues / rest_units if rest_units > 0 else global_rate
                base = max(base, 0.25 * global_rate)
                c = Candidate(cat, scope, k, sid, issues=len(tids), units=n, baseline=base,
                              ticket_ids=sorted(tids))
                if scope.startswith("lot"):
                    c.lot_id = k[0]
                if scope == "lot_colour":
                    c.colour = k[1]
                if scope in ("lot_size", "style_size"):
                    c.size = k[1]
                c.p_value = poisson_sf(c.issues, n * base)
                if c.lift >= min_lift and c.p_value <= max_p:
                    flagged.append(c)
    return dedupe(flagged)


def dedupe(cands: list[Candidate]) -> list[Candidate]:
    """Keep the most significant view of each cluster of complaints: drop a
    candidate whose tickets mostly overlap an already-kept, stronger one."""
    kept: list[Candidate] = []
    for c in sorted(cands, key=lambda c: (c.p_value, -c.issues)):
        mine = set(c.ticket_ids)
        if any(k.category == c.category and len(mine & set(k.ticket_ids)) >= 0.5 * len(mine) for k in kept):
            continue
        kept.append(c)
    return kept


def upsert_incidents(conn, cands: list[Candidate]) -> tuple[list[int], list[int]]:
    new_ids, updated_ids = [], []
    for c in cands:
        prev = conn.execute("select issues from incidents where key = %s", (c.incident_key,)).fetchone()
        row = conn.execute(
            "insert into incidents(key,scope,category,style_id,lot_id,colour,size,issues,units,rate,baseline,lift,"
            "p_value,ticket_ids) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            " on conflict (key) do update set issues=excluded.issues, units=excluded.units, rate=excluded.rate,"
            " baseline=excluded.baseline, lift=excluded.lift, p_value=excluded.p_value,"
            " ticket_ids=excluded.ticket_ids, updated_at=now()"
            " returning id, (xmax = 0) as inserted",
            (c.incident_key, c.scope, c.category, c.style_id, c.lot_id, c.colour, c.size, c.issues, c.units,
             c.rate, c.baseline, c.lift, c.p_value, c.ticket_ids)).fetchone()
        if row["inserted"]:
            new_ids.append(row["id"])
        elif prev and prev["issues"] != c.issues:  # only re-explain when the evidence changed
            updated_ids.append(row["id"])
    return new_ids, updated_ids


def detect(conn) -> tuple[list[Candidate], list[int], list[int]]:
    units, issues = load(conn)
    cands = find_candidates(units, issues)
    new_ids, updated_ids = upsert_incidents(conn, cands)
    return cands, new_ids, updated_ids
