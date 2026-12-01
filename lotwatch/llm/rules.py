"""Rule-based stand-in for the LLM.

Two jobs: (1) lets the full app and test-suite run with no API key, and
(2) is the *baseline* the eval compares Gemini against: "is the LLM actually
better than the keyword rules a developer would write first?"
"""

import re

from ..catalog import COLOURS, SIZES, STYLES
from .schemas import Action, Hypothesis, IncidentBrief, TicketExtraction

KEYWORDS = [
    ("shrinkage", ["shrunk", "shrank", "shrink", "after wash", "chhota ho gaya", "length kam"]),
    ("colour_issue", ["bled", "bleed", "colour is running", "faded", "rang", "stain", "colour transfer"]),
    ("pilling", ["pilling", "fuzz", "bobbly", "roye"]),
    ("construction_defect", ["seam", "hole", "stitch", "twisting", "silai", "collar"]),
    ("wrong_item", ["instead of", "received", "galat", "package had"]),
    ("pickup_failed", ["pickup"]),
    ("refund_status", ["refund still", "store credit?", "refund kab"]),
    ("delivery_delay", ["not delivered", "tracking", "delivery nahi", "in transit", "out for delivery"]),
    ("fit_runs_small", ["tight", "chota", "small", "snug"]),
    ("fit_runs_large", ["loose", "huge", "baggy", "dheela", "massive"]),
    ("praise", ["love", "best", "dream", "premium", "maza"]),
    ("general_query", ["?"]),
]
ORDER_RE = re.compile(r"MR-?\s?(\d{5})", re.I)


def extract(ticket: dict) -> TicketExtraction:
    text = ticket["raw_text"]
    low = text.lower()
    category, evidence = "general_query", ""
    for cat, words in KEYWORDS:
        hit = next((w for w in words if w in low), None)
        if hit:
            category, evidence = cat, hit
            break
    ask = "none"
    if any(w in low for w in ("refund", "money back")):
        ask = "refund"
    elif any(w in low for w in ("exchange", "swap", "instead pls", "smaller", "bigger")):
        ask = "exchange_size"
    elif any(w in low for w in ("replace", "naya bhej")):
        ask = "replacement"
    elif "credit" in low:
        ask = "store_credit"
    elif any(w in low for w in ("status", "update", "kya hua", "check")):
        ask = "info"
    style = next((s.code for s in STYLES for a in sorted(s.aliases, key=len, reverse=True) if a in low), "unknown")
    colour = next((c for c in COLOURS if c in low), "unknown")
    size = next((s for s in SIZES if re.search(rf"\b{s}\b", text)), "unknown")
    m = ORDER_RE.search(text)
    return TicketExtraction(
        ticket_id=str(ticket["id"]), category=category, severity="medium", customer_ask=ask,
        style_code=style, colour=colour, size=size, order_ref=f"MR-{m.group(1)}" if m else "",
        language="english", summary_en=text[:120], evidence=evidence, confidence=0.7 if evidence else 0.4,
    )


def brief(ctx: dict) -> IncidentBrief:
    inc = ctx["incident"]
    where = inc.get("lot_code") or f"{inc['style_name']} size {inc.get('size')}"
    return IncidentBrief(
        headline=f"{inc['category_label']} spike in {where}",
        severity="high" if inc["lift"] > 6 else "medium",
        what_customers_report=f"{inc['issues']} complaints of {inc['category_label'].lower()} out of {inc['units']} units.",
        hypotheses=[Hypothesis(cause="Process deviation in this lot", likelihood="medium",
                               evidence=f"Rate {inc['rate_pct']}% vs baseline {inc['baseline_pct']}%",
                               how_to_verify="Retest retained samples from the lot")],
        actions=[Action(action=f"Hold unsold stock of {where}", owner="warehouse", urgency="today"),
                 Action(action="Retest retained samples", owner="factory", urgency="this_week")],
        qc_note_subject=f"[Lot Watch] {inc['category_label']} in {where}",
        qc_note_body=(f"Hello,\n\nWe are seeing {inc['issues']} customer reports of {inc['category_label'].lower()} "
                      f"in {where} ({inc['rate_pct']}% vs {inc['baseline_pct']}% for other lots).\n\n"
                      "1. Please retest retained samples.\n2. Share the process sheet for this lot.\n\n"
                      "Lot Watch, March Quality (Pune)"),
    )


def reply(item: dict) -> str:
    name = (item.get("customer_name") or "there").split()[0]
    offer = item["policy"]["offer"].replace("_", " ")
    return (f"Hi {name}, thank you for writing to us and sorry about this. "
            f"We'd like to help: {offer}. {item['policy'].get('timeline', '')}\n\nTeam March")
