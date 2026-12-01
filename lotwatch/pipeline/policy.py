"""Step 4a (deterministic): what may we offer this customer?

Public rules are from marchtee.com/returns: 14-day returns/exchanges, unused
with tags, shipping fees non-refundable, final-sale items excluded, one pickup
attempt. Rules marked ASSUMED are placeholders for March's internal quality
policy and should be confirmed with the team. The LLM only words the reply;
it can never change the decision made here.
"""

from datetime import datetime

from ..catalog import QC_CATEGORIES

RETURN_WINDOW_DAYS = 14          # public
QUALITY_CLAIM_DAYS = 90          # ASSUMED: defects reported within 90 days are covered
WRONG_ITEM_DAYS = 30             # ASSUMED

DEFECTS = QC_CATEGORIES - {"fit_runs_small", "fit_runs_large"}


def decide(category: str, ask: str, ticket_created: datetime, item: dict | None,
           incident_known: bool = False) -> dict:
    facts: dict = {"category": category, "customer_ask": ask, "incident_known": incident_known}
    if item:
        delivered = item.get("delivered_at")
        days = (ticket_created - delivered).days if delivered else None
        facts.update(order_no=item.get("order_no"), product=item.get("product"),
                     days_since_delivery=days, final_sale=item.get("final_sale", False))
    else:
        days = None

    def result(offer, eligible, reason, timeline="", human=False):
        return {"offer": offer, "eligible": eligible, "reason": reason, "timeline": timeline,
                "needs_human": human, "facts": facts}

    if category == "praise":
        return result("thank_customer", True, "Positive feedback")
    if category == "general_query":
        return result("answer_question", True, "Information request", human=True)
    if category == "delivery_delay":
        return result("escalate_to_courier", True, "Shipment delayed",
                      "We will update you within 24 hours with a firm delivery date.")
    if category == "pickup_failed":
        return result("reschedule_pickup_or_self_ship", True,
                      "Site policy: one pickup attempt; we can arrange one more or the customer ships it back",
                      "Pickup can be rescheduled within 2 working days.")
    if category == "refund_status":
        return result("check_refund_status", True, "Status request",
                      "Refunds go to the original payment method; store credit is valid for 1 year.", human=True)

    if item is None:
        return result("ask_for_order_details", False, "Could not match the message to an order")
    if days is None:
        return result("ask_for_order_details", False, "Order not delivered yet", human=True)

    if category == "wrong_item":
        if days <= WRONG_ITEM_DAYS:
            return result("free_replacement_or_refund", True, "Our fulfilment error",
                          "Correct item ships within 2 working days of pickup.")
        return result("escalate_to_human", False, "Wrong-item claim after 30 days", human=True)

    if category in DEFECTS:
        if item.get("final_sale") and not incident_known:
            return result("escalate_to_human", False, "Final-sale item; defect claims need review", human=True)
        if days <= QUALITY_CLAIM_DAYS:
            offer = "refund_to_original_payment" if ask == "refund" else "free_replacement"
            return result(offer, True,
                          "Quality defect within the claim window" + (" (known batch issue)" if incident_known else ""),
                          "Replacement ships within 3 working days." if offer == "free_replacement"
                          else "Refund in 5-7 working days after pickup.")
        return result("escalate_to_human", False, f"Defect reported {days} days after delivery", human=True)

    # fit issues
    if item.get("final_sale"):
        return result("final_sale_no_exchange", False, "Final-sale items cannot be returned or exchanged",
                      "Happy to help with sizing for a future order.")
    if days <= RETURN_WINDOW_DAYS:
        if ask == "refund":
            return result("return_for_refund", True,
                          f"Within the {RETURN_WINDOW_DAYS}-day window; item must be unused with tags. Shipping fees are non-refundable.",
                          "Schedule pickup from the order page.")
        return result("size_exchange", True,
                      f"Within the {RETURN_WINDOW_DAYS}-day window; item must be unused with tags.",
                      "Schedule pickup from the order page; the new size ships once picked up.")
    return result("outside_window_size_advice", False,
                  f"Delivered {days} days ago, outside the {RETURN_WINDOW_DAYS}-day window",
                  "Share size guidance for the next order.")
