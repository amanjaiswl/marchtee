"""Structured-output contracts. The LLM must return exactly these shapes;
Gemini enforces them via response_schema and pydantic validates again."""

from typing import Literal

from pydantic import BaseModel, Field

from ..catalog import CATEGORIES, COLOURS, CUSTOMER_ASKS, SIZES, STYLES

Category = Literal[tuple(CATEGORIES)]  # type: ignore[valid-type]
Ask = Literal[tuple(CUSTOMER_ASKS)]  # type: ignore[valid-type]
StyleCode = Literal[tuple([s.code for s in STYLES] + ["unknown"])]  # type: ignore[valid-type]
Colour = Literal[tuple(COLOURS + ["unknown"])]  # type: ignore[valid-type]
Size = Literal[tuple(SIZES + ["unknown"])]  # type: ignore[valid-type]
Severity = Literal["low", "medium", "high"]


class TicketExtraction(BaseModel):
    ticket_id: str = Field(description="Echo the ticket id exactly as given")
    category: Category = Field(description="Primary issue. If a message has a product-quality issue and a service issue, pick the product-quality issue.")
    severity: Severity
    customer_ask: Ask
    style_code: StyleCode = Field(description="Product style from the catalogue, or unknown")
    colour: Colour
    size: Size = Field(description="Size the customer HAS (the one they received), not the one they want")
    order_ref: str = Field(description="Order number mentioned in the text, e.g. MR-12345, or empty string")
    language: Literal["english", "hinglish", "hindi", "other"]
    summary_en: str = Field(description="One short English sentence for the ops team")
    evidence: str = Field(description="Shortest verbatim quote from the message that justifies the category")
    confidence: float = Field(description="0-1: how sure you are about the category")


class ExtractionBatch(BaseModel):
    results: list[TicketExtraction]


class Hypothesis(BaseModel):
    cause: str
    likelihood: Literal["high", "medium", "low"]
    evidence: str = Field(description="Which numbers / lot facts / customer quotes support or weaken this")
    how_to_verify: str = Field(description="Concrete test or check the factory can run")


class Action(BaseModel):
    action: str
    owner: Literal["factory", "warehouse", "customer_care", "merchandising"]
    urgency: Literal["today", "this_week", "next_lot"]


class IncidentBrief(BaseModel):
    headline: str = Field(description="One line, plain English, includes lot/style and the problem")
    severity: Severity
    what_customers_report: str
    hypotheses: list[Hypothesis] = Field(description="2-4 ranked root-cause hypotheses")
    actions: list[Action]
    qc_note_subject: str
    qc_note_body: str = Field(description="Message to the Tiruppur factory QC lead. Factual, numbered checks, no blame.")


class Reply(BaseModel):
    ticket_id: str
    reply: str


class ReplyBatch(BaseModel):
    results: list[Reply]
