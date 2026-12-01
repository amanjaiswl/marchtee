from datetime import datetime, timedelta, timezone

from lotwatch.llm.schemas import TicketExtraction
from lotwatch.pipeline import policy
from lotwatch.pipeline.detect import dedupe, find_candidates, poisson_sf
from lotwatch.pipeline.extract import guardrails

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def ext(**kw):
    base = dict(ticket_id="1", category="shrinkage", severity="medium", customer_ask="refund", style_code="HCR",
                colour="black", size="M", order_ref="", language="english", summary_en="s",
                evidence="shrunk", confidence=0.9)
    base.update(kw)
    return TicketExtraction(**base)


# ---- statistics
def test_poisson_tail_matches_known_values():
    assert abs(poisson_sf(5, 5.0) - 0.5595) < 1e-3
    assert poisson_sf(0, 3.0) == 1.0
    assert poisson_sf(41, 4.0) < 1e-20
    assert 0 < poisson_sf(1000, 900.0) < 0.01  # no underflow on large lambda


def _units(lots, n=500):
    return [{"lot_id": lot, "style_id": 1, "colour": "black", "size": "M", "n": n} for lot in lots]


def test_detects_a_spiking_lot_and_ignores_normal_noise():
    units = _units([1, 2, 3, 4])
    issues = [{"ticket_id": i, "category": "shrinkage", "lot_id": 4, "style_id": 1, "colour": "black", "size": "M"}
              for i in range(20)]
    issues += [{"ticket_id": 100 + i, "category": "shrinkage", "lot_id": 1 + i % 3, "style_id": 1,
                "colour": "black", "size": "M"} for i in range(3)]
    cands = find_candidates(units, issues)
    assert len(cands) == 1 and cands[0].lot_id == 4 and cands[0].category == "shrinkage"


def test_small_counts_never_alarm():
    units = _units([1, 2])
    issues = [{"ticket_id": i, "category": "pilling", "lot_id": 2, "style_id": 1, "colour": "black", "size": "M"}
              for i in range(3)]
    assert find_candidates(units, issues) == []


def test_dedupe_keeps_strongest_view_of_same_complaints():
    from lotwatch.pipeline.detect import Candidate

    a = Candidate("shrinkage", "lot", (4,), 1, issues=20, units=500, p_value=1e-12, ticket_ids=list(range(20)))
    b = Candidate("shrinkage", "lot_size", (4, "M"), 1, issues=12, units=200, p_value=1e-8, ticket_ids=list(range(12)))
    assert dedupe([b, a]) == [a]


# ---- guardrails
def test_guardrail_rejects_evidence_not_in_message():
    e, review, reasons = guardrails({"raw_text": "the tee shrank a lot"}, ext(evidence="colour ran", confidence=0.95))
    assert review and e.confidence <= 0.5 and "verbatim" in reasons[0]


def test_guardrail_accepts_real_quote_case_and_space_insensitive():
    _, review, _ = guardrails({"raw_text": "It  SHRUNK after one wash"}, ext(evidence="shrunk after one wash"))
    assert not review


# ---- policy (deterministic; the LLM can't override it)
def item(days_ago, final_sale=False):
    return {"delivered_at": NOW - timedelta(days=days_ago), "final_sale": final_sale, "order_no": "MR-1"}


def test_fit_within_14_days_gets_size_exchange():
    assert policy.decide("fit_runs_small", "exchange_size", NOW, item(5))["offer"] == "size_exchange"


def test_fit_after_14_days_is_outside_window():
    d = policy.decide("fit_runs_small", "exchange_size", NOW, item(20))
    assert d["offer"] == "outside_window_size_advice" and not d["eligible"]


def test_final_sale_fit_cannot_be_exchanged():
    assert policy.decide("fit_runs_large", "exchange_size", NOW, item(3, True))["offer"] == "final_sale_no_exchange"


def test_defect_gets_replacement_or_refund_as_asked():
    assert policy.decide("shrinkage", "replacement", NOW, item(30))["offer"] == "free_replacement"
    assert policy.decide("shrinkage", "refund", NOW, item(30))["offer"] == "refund_to_original_payment"


def test_final_sale_defect_escalates_unless_known_batch_issue():
    assert policy.decide("colour_issue", "refund", NOW, item(10, True))["offer"] == "escalate_to_human"
    assert policy.decide("colour_issue", "refund", NOW, item(10, True), incident_known=True)["eligible"]


def test_unmatched_order_asks_for_details():
    assert policy.decide("shrinkage", "refund", NOW, None)["offer"] == "ask_for_order_details"
