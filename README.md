# Lot Watch

**An LLM-led quality and returns loop for a D2C apparel brand.** It turns the daily flood of customer complaints into factory action.

Built as the application task for the March (marchtee.com) software developer role in Pune.
All data is synthetic.

---

## The problem

March sells premium Supima and Suvin basics made in production lots at Tiruppur. Every day customers write in through the return form, WhatsApp, email and reviews. A typical message looks like this:

> *"Bhai heavy tee ek wash ke baad chhota ho gaya, length kam ho gayi hai. naya bhej do"*

Today a person has to:

1. read every message, often in Hinglish, indirect or with typos;
2. work out what is actually wrong (shrinkage? fit? colour bleed? courier?);
3. find which order, SKU and **production lot** the item came from;
4. notice when complaints cluster ("Heavy Crew lot 14 keeps shrinking");
5. tell the factory, with evidence;
6. reply to each customer with what the return policy allows.

Steps 3 and 4 are where it breaks down. Patterns are spotted weeks late, after hundreds more units from a bad lot have shipped. The clues are spread across hundreds of messages, and nobody joins them to production data by hand.

## What Lot Watch does

Every morning (cron, or **Run now** in the dashboard), it works through these stages:

```
 customer messages ──► 1. READ (LLM)            category, ask, product hints, evidence quote, confidence
                       │   guardrail: the quote must exist verbatim, otherwise human review
                       ▼
                     2. TRACE (SQL)             order no / phone → order item → SKU → production lot
                       ▼
                     3. DETECT (statistics)     complaint rate per lot, lot×colour, lot×size, style×size,
                       │                        compared with the same style's other production (Poisson test,
                       │                        min count, min lift). No LLM: false alarms to the factory are costly.
                       ▼
                     4. EXPLAIN (LLM)           ranked root-cause hypotheses from lot facts and sibling lots;
                       │                        actions; a draft QC note to the Tiruppur factory
                       ▼
                     5. RESPOND (rules + LLM)   return-policy decision in code; the LLM only writes the reply
                       ▼
                     6. HUMAN APPROVES          every outbound message is a draft: edit, approve, queue
```

### Why it's built this way

The LLM is used only where the input is messy language. Wherever being wrong is expensive, the work is done in code that can be checked.

| Step | Who does it | Why |
|---|---|---|
| Understand a Hinglish complaint | **LLM** (Gemini Flash) | Rules can't read "fits my 12-year-old now" as shrinkage |
| Link it to a production lot | **SQL** | Traceability must be exact, never guessed |
| Decide whether a lot is abnormal | **Statistics** | Has to be reproducible and explainable to a factory |
| Explain *why* and draft the factory note | **LLM** | Reasoning over lot facts, sibling lots and quotes |
| Decide refund, exchange or replacement | **Rules** (`policy.py`) | Money decisions follow written policy, not a model |
| Word the reply in March's voice | **LLM** | Tone and language |
| Send anything | **A human** | Approve or edit in one click |

Every LLM call uses **structured output** (pydantic schema enforced by the API), is **cached** in Postgres, and is **logged** with tokens, latency and cost. Prompts are **versioned**, and the version is stored with every result.

## Does it work? (measured, not eyeballed)

The synthetic dataset has known answers. Three quality problems are planted, plus one decoy:

1. **HCR-L14** (Heavy Crew, new knit batch, shortened compaction): shrinkage
2. **HML-L09/L10** (Hammo Lite, pattern v3 grading change): size L runs small
3. **CCS-L07** (Classic Crew, new navy dye recipe): midnight navy colour bleed
4. *Decoy:* a courier delay surge from 15 to 22 Nov. It is an ops problem and must **not** be sent to the factory.

`lotwatch score` compares the pipeline with ground truth and with the keyword rules a developer would write first.

Results on 904 messages (895 historical and 9 "this morning"), with `gemini-3.5-flash`:

| Metric | **Lot Watch (Gemini Flash)** | Keyword rules |
|---|---|---|
| Issue category correct (12 classes) | **99.2%** | 72.0% |
| Product-quality vs service correct | **100%** | 84.1% |
| Customer ask correct (refund / exchange / …) | **99.3%** | 86.1% |
| Linked to the right production lot | **84.6%** | 79.8% |
| Planted quality problems found | **3 / 3** | 3 / 3, with weaker signal |
| Courier-delay decoy sent to the factory | **no** | no |
| False alarms | **0** | 0 |

Why the LLM matters even though the rules also "found" all three problems: the rules caught only 16 of the shrinkage complaints on HCR-L14, while Gemini caught 32. Shrinkage recall went from 58% to 100%, and fit-complaint recall from about 55% to 100%. With real, messier data, the rules would fall below the detection threshold. The LLM makes the statistics see the problem weeks earlier.

Two more checks:
- **Paraphrased vs template messages:** 99.6% vs 98.5% category accuracy. Gemini paraphrasing the test data did not inflate its own score.
- **The remaining errors are genuinely ambiguous.** For example, *"Exchange was approved but I haven't got the new size"* reads as a delivery delay rather than a refund/exchange status question.

**Calibration caveat:** the model reports about 0.9 confidence even on its few mistakes, so model confidence alone is a weak review signal. Lot Watch also sends any quality complaint it **can't trace to a lot** to a human (2.1% of messages).

**Cost and speed** (estimated at $0.30 / $2.50 per 1M input/output tokens; set your actual rates in `.env`):
- Full 4-month backfill of 895 messages: 69 calls, about 261k tokens, **about $0.38**, about 3.5 minutes.
- A normal morning (9 new messages): 3 calls, **about $0.015**, 32 seconds.
- Responses are cached, so re-runs cost nothing. Incidents are re-explained only when their evidence changes.

## Run it

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/). Postgres is optional; an embedded PostgreSQL 16 starts automatically.

```bash
cp .env.example .env            # add GEMINI_API_KEY (works without one, using the rules baseline)
uv sync
uv run lotwatch seed            # synthetic March data: 30 lots, ~8.7k orders, ~900 messages
uv run lotwatch run             # one pass of the daily loop
uv run lotwatch score           # accuracy and detection vs ground truth
uv run lotwatch serve           # dashboard on http://127.0.0.1:8000
uv run pytest                   # 19 tests, no API key needed
```

To use your own Postgres instead: `docker compose up -d`, then set `DATABASE_URL` (see `.env.example`).

Cron, every morning at 8:00:

```
0 8 * * *  cd /path/to/lotwatch && uv run lotwatch run >> run.log 2>&1
```

Ingest webhook for the return form or WhatsApp bridge:

```bash
curl -X POST localhost:8000/api/tickets -H 'content-type: application/json' \
  -d '{"channel":"whatsapp","phone":"+91 9...","text":"heavy crew shrunk after one wash"}'
```

## Dashboard

- **Today:** what needs a human, open incidents, the ops signal (courier surge), a Run button with a live log, and a *Simulate new messages* button for demos.
- **Incident:** stats (rate, baseline, lift, p-value), complaint rate by sibling lot, lot facts (fabric batch, dye house, production notes, **unsold units that can still be held**), LLM root-cause hypotheses, actions, and an editable factory QC note.
- **Inbox:** the raw message with the evidence highlighted, what the model read, the deterministic trace to the lot, the policy decision, and the drafted reply.
- **Lots:** a lot × issue heatmap, the view a QC lead would otherwise rebuild in Excel.
- **AI quality:** the pipeline against the rules baseline, per-category precision and recall, common confusions, cost and latency per step, run history.

## Code map

```
lotwatch/
  catalog.py            styles, colours, sizes, issue taxonomy
  seed.py, seed_text.py synthetic data generator with planted problems and ground truth
  paraphrase.py         one-off Gemini rewrite of template messages (cached in data/paraphrased.json)
  llm/
    schemas.py          structured-output contracts (pydantic)
    prompts.py          versioned prompts
    client.py           Gemini client: cache, retries, token/cost log; RuleLLM baseline
    rules.py            keyword baseline (also the no-key fallback)
  pipeline/
    extract.py          LLM read + guardrails (verbatim evidence, confidence gate)
    resolve.py          ticket → order → SKU → lot (SQL)
    detect.py           Poisson tail test over lot/colour/size slices, dedupe
    policy.py           return/exchange/replacement rules (public policy + marked assumptions)
    draft.py            incident brief, factory note, customer replies
    run.py              orchestrator; records every run
  evaluate.py           scoring vs ground truth and the rules baseline
  web/                  FastAPI + Jinja + HTMX + Chart.js (no build step)
db/schema.sql           Postgres schema
tests/                  unit tests (stats, guardrails, policy) + end-to-end + dashboard
```

## Honest limitations and next steps

- **Synthetic data.** Messages come from templates, and about 60% were paraphrased by Gemini so they read like real customers. The same model family then reads them, which may flatter its accuracy slightly; the template-only messages act as a control. The real test is a week of March's actual inbox.
- **Policy assumptions.** The 14-day window, final-sale exclusion and one pickup attempt come from marchtee.com. The 90-day defect window and refund timelines are **assumptions**, clearly marked in `policy.py`.
- **Phone matching.** When there is no order number, linking by phone picks the best matching item from the customer's last three orders. This is the main source of wrong-lot links.
- **Next:** photo understanding (shrinkage and pilling photos are common), a WhatsApp Business API bridge, a weekly factory scorecard per dye house and fabric supplier, and a feedback loop where human corrections become new few-shot examples and eval cases.

## 60-second demo video script

| Time | Screen | Voice-over |
|---|---|---|
| 0:00–0:08 | Inbox, scrolling raw Hinglish and WhatsApp messages | "March gets hundreds of messages like these. Someone reads every one, and quality patterns get noticed weeks late." |
| 0:08–0:18 | Today page → **Simulate new messages** → **Run now**, live log streaming | "Lot Watch runs every morning. Gemini Flash reads each message, then plain SQL traces it to the exact production lot." |
| 0:18–0:32 | Incident page for HCR-L14: red bar among sibling lots, lot facts | "Statistics, not the LLM, flag that lot HCR-L14 has 12× the normal shrinkage rate. Same dye house as the healthy lots, but the first on a new knit batch with a shortened compaction run, and 188 units are still in the warehouse." |
| 0:32–0:42 | Likely causes and the factory QC note → edit → **Approve** | "The model ranks likely causes and drafts the note to the Tiruppur factory. Nothing goes out without a human click." |
| 0:42–0:50 | Inbox ticket: policy box and drafted reply | "Refund or exchange is decided by rules from the return policy. The LLM only writes the reply." |
| 0:50–0:60 | AI quality page: pipeline vs rules baseline, planted issues found, decoy ignored | "And it's measured: accuracy against ground truth, the courier-delay decoy ignored, and under two cents a day to run." |
