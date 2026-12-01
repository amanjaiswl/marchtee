"""Measure the pipeline against ground truth instead of eyeballing it.

- Extraction: category / ask accuracy, per-category precision & recall
- Traceability: is the ticket linked to the right production lot?
- Detection: were the planted problems found, was the decoy ignored, any false alarms?
- Baseline: the same metrics for keyword rules, so the LLM has to earn its cost.
"""

from collections import Counter

from psycopg.types.json import Jsonb

from .catalog import CATEGORIES, QC_CATEGORIES
from .db import connect
from .llm import rules
from .pipeline import resolve
from .seed import PLANTED


def _prf(pairs: list[tuple[str, str]]) -> dict:
    out = {}
    for cat in CATEGORIES:
        tp = sum(1 for g, p in pairs if g == cat and p == cat)
        fp = sum(1 for g, p in pairs if g != cat and p == cat)
        fn = sum(1 for g, p in pairs if g == cat and p != cat)
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        out[cat] = {"support": tp + fn, "precision": prec, "recall": rec}
    return out


def _metrics(rows: list[dict], key_cat: str, key_ask: str, key_lot: str) -> dict:
    n = len(rows) or 1
    pairs = [(r["gold_category"], r[key_cat]) for r in rows]
    lot_rows = [r for r in rows if r["gold_lot"] is not None and r["gold_category"] in QC_CATEGORIES]
    return {
        "n": len(rows),
        "category_accuracy": sum(g == p for g, p in pairs) / n,
        "ask_accuracy": sum(r["gold_ask"] == r[key_ask] for r in rows) / n,
        "qc_vs_service_accuracy": sum((g in QC_CATEGORIES) == (p in QC_CATEGORIES) for g, p in pairs) / n,
        "lot_link_accuracy": (sum(r["gold_lot"] == r[key_lot] for r in lot_rows) / len(lot_rows)) if lot_rows else None,
        "per_category": _prf(pairs),
        "top_confusions": [
            {"gold": g, "predicted": p, "count": c}
            for (g, p), c in Counter((g, p) for g, p in pairs if g != p).most_common(6)
        ],
    }


def _detection(conn) -> dict:
    incs = conn.execute(
        "select i.id, i.category, i.scope, i.size, i.colour, i.issues, i.lift, st.code as style, l.lot_code"
        " from incidents i join styles st on st.id = i.style_id left join production_lots l on l.id = i.lot_id"
    ).fetchall()
    found, matched_ids = [], set()
    for p in PLANTED:
        hit = None
        for i in incs:
            if i["category"] != p["category"]:
                continue
            if "lot" in p and i["lot_code"] == p["lot"]:
                hit = i
            elif "lots" in p and (i["lot_code"] in p["lots"] or (i["style"] == p["style"] and i["size"] == p["size"])):
                hit = i
            if hit:
                break
        if hit:
            matched_ids.add(hit["id"])
        found.append({"planted": p["name"], "detected": bool(hit),
                      "incident_id": hit["id"] if hit else None,
                      "as": f"{hit['scope']} {hit['lot_code'] or hit['style']} {hit['colour'] or ''} {hit['size'] or ''}".strip() if hit else None})
    false_alarms = [dict(i) for i in incs if i["id"] not in matched_ids]
    return {
        "planted": found,
        "recall": sum(f["detected"] for f in found) / len(found),
        "incidents": len(incs),
        "false_alarms": false_alarms,
        "decoy_raised_as_qc_incident": any(i["category"] == "delivery_delay" for i in incs),
    }


def run_eval(save: bool = True) -> dict:
    with connect() as conn:
        rows = conn.execute(
            "select t.*, g.category as gold_category, g.customer_ask as gold_ask, g.lot_id as gold_lot,"
            " e.category as llm_category, e.customer_ask as llm_ask, e.lot_id as llm_lot, e.model,"
            " e.prompt_version, e.needs_review"
            " from tickets t join gold_labels g on g.ticket_id = t.id"
            " left join ticket_extractions e on e.ticket_id = t.id").fetchall()
        processed = [r for r in rows if r["llm_category"] is not None]
        # Baseline: keyword rules + the same deterministic resolver.
        for r in rows:
            ext = rules.extract(r)
            r["rule_category"], r["rule_ask"] = ext.category, ext.customer_ask
            r["rule_lot"] = resolve.resolve(conn, r, ext)["lot_id"]
        result = {
            "model": processed[0]["model"] if processed else None,
            "prompt_version": processed[0]["prompt_version"] if processed else None,
            "pipeline": _metrics(processed, "llm_category", "llm_ask", "llm_lot") if processed else None,
            "needs_review_rate": (sum(r["needs_review"] for r in processed) / len(processed)) if processed else None,
            "baseline_rules": _metrics(rows, "rule_category", "rule_ask", "rule_lot"),
            "detection": _detection(conn),
        }
        if save:
            conn.execute("insert into eval_runs(results) values (%s)", (Jsonb(result),))
    return result


def format_report(r: dict) -> str:
    def pct(x):
        return "n/a" if x is None else f"{100 * x:.1f}%"

    lines = [f"Model: {r['model']}  prompt: {r['prompt_version']}", ""]
    lines.append(f"{'metric':28}{'pipeline':>12}{'rules baseline':>16}")
    b = r["baseline_rules"]
    p = r["pipeline"] or {}
    for k in ("category_accuracy", "ask_accuracy", "qc_vs_service_accuracy", "lot_link_accuracy"):
        lines.append(f"{k:28}{pct(p.get(k)):>12}{pct(b.get(k)):>16}")
    lines.append(f"{'sent to human review':28}{pct(r['needs_review_rate']):>12}")
    lines.append("")
    d = r["detection"]
    for f in d["planted"]:
        lines.append(f"[{'FOUND' if f['detected'] else 'MISSED'}] {f['planted']}" + (f"  -> {f['as']}" if f["as"] else ""))
    lines.append(f"Decoy (courier delays) raised as a QC incident: {'YES (bad)' if d['decoy_raised_as_qc_incident'] else 'no (good)'}")
    lines.append(f"False alarms: {len(d['false_alarms'])}")
    for fa in d["false_alarms"]:
        lines.append(f"   - {fa['category']} {fa['scope']} {fa['lot_code'] or fa['style']} {fa['size'] or ''} ({fa['issues']} issues, {fa['lift']:.1f}x)")
    if p:
        lines.append("")
        lines.append("Most common category confusions (pipeline):")
        for c in p["top_confusions"]:
            lines.append(f"   {c['gold']} -> {c['predicted']}: {c['count']}")
    return "\n".join(lines)
