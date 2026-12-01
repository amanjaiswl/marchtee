"""Dashboard: FastAPI + Jinja + HTMX. Server-rendered on purpose: small, fast,
no build step, and every number on screen is a SQL query you can read."""

import asyncio
from contextlib import asynccontextmanager
import json
import threading
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from .. import db
from ..catalog import CATEGORIES, CUSTOMER_ASKS, QC_CATEGORIES
from ..config import settings
from ..llm.client import get_llm
from ..pipeline import draft as draft_mod

HERE = Path(__file__).parent


@asynccontextmanager
async def lifespan(_app):
    db.init_schema()
    yield


app = FastAPI(title="Lot Watch", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(CATEGORIES=CATEGORIES, ASKS=CUSTOMER_ASKS, QC=QC_CATEGORIES, settings=settings)


def _pct(x, digits=1):
    return "–" if x is None else f"{100 * x:.{digits}f}%"


templates.env.filters["pct"] = _pct
templates.env.filters["tojson_safe"] = lambda v: Markup(json.dumps(v, default=str))


def highlight(text: str, needle: str | None) -> Markup:
    if not needle:
        return escape(text)
    i = text.lower().find(needle.lower())
    if i < 0:
        return escape(text)
    return escape(text[:i]) + Markup("<mark>") + escape(text[i:i + len(needle)]) + Markup("</mark>") + escape(text[i + len(needle):])


templates.env.filters["highlight"] = highlight


def q(sql, args=()):
    with db.connect() as conn:
        return conn.execute(sql, args).fetchall()


def q1(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def render(request: Request, name: str, **ctx):
    ctx.setdefault("active", name.split(".")[0])
    ctx.setdefault("llm_model", settings.gemini_model if settings.use_gemini else "rules-baseline (no API key)")
    return templates.TemplateResponse(request, name, ctx)


# ---------------------------------------------------------------- run state
class RunState:
    def __init__(self):
        self.running = False
        self.lines: list[str] = []
        self.stats: dict | None = None
        self.lock = threading.Lock()


RUN = RunState()


def _run_in_background():
    from ..pipeline.run import run_pipeline

    try:
        RUN.stats = run_pipeline(lambda m: RUN.lines.append(m))
    except Exception as e:  # pragma: no cover
        RUN.lines.append(f"FAILED: {e}")
    finally:
        RUN.running = False


@app.post("/run")
def start_run():
    with RUN.lock:
        if not RUN.running:
            RUN.running, RUN.lines, RUN.stats = True, [], None
            threading.Thread(target=_run_in_background, daemon=True).start()
    return JSONResponse({"running": True})


@app.get("/run/stream")
async def run_stream():
    async def gen():
        sent = 0
        while True:
            while sent < len(RUN.lines):
                yield {"event": "line", "data": RUN.lines[sent]}
                sent += 1
            if not RUN.running:
                yield {"event": "done", "data": json.dumps(RUN.stats or {}, default=str)}
                return
            await asyncio.sleep(0.25)

    return EventSourceResponse(gen())


@app.post("/demo/inject")
def inject():
    from ..demo import inject_messages

    n = inject_messages()
    return JSONResponse({"injected": n})


# ---------------------------------------------------------------- pages
@app.get("/", response_class=HTMLResponse)
def today(request: Request):
    as_of = settings.as_of
    kpi = q1(
        "select (select count(*) from tickets where status='open') as open_tickets,"
        " (select count(*) from tickets t left join ticket_extractions e on e.ticket_id=t.id where e.ticket_id is null) as unread,"
        " (select count(*) from ticket_extractions) as triaged,"
        " (select count(*) from ticket_extractions where not needs_review) as auto_ok,"
        " (select count(*) from ticket_extractions where lot_id is not null) as linked,"
        " (select count(*) from incidents where status <> 'resolved') as open_incidents,"
        " (select count(*) from drafts where status='draft') as pending_drafts,"
        " (select count(*) from outbox) as queued")
    last_run = q1("select * from pipeline_runs where status <> 'running' order by id desc limit 1")
    incidents = q(
        "select i.*, st.name as style_name, l.lot_code from incidents i join styles st on st.id=i.style_id"
        " left join production_lots l on l.id=i.lot_id where i.status <> 'resolved' order by i.p_value")
    weekly = q(
        "select date_trunc('week', t.created_at)::date as wk,"
        " count(*) filter (where e.category = any(%s)) as qc,"
        " count(*) filter (where e.category is not null and not (e.category = any(%s))) as service"
        " from tickets t join ticket_extractions e on e.ticket_id=t.id group by 1 order by 1",
        (list(QC_CATEGORIES), list(QC_CATEGORIES)))
    by_cat = q("select category, count(*) as n from ticket_extractions where ticket_id in"
               " (select id from tickets where created_at >= %s) group by 1 order by 2 desc",
               (as_of - timedelta(days=7),))
    dd = q1("select count(*) filter (where t.created_at >= %s) as last7,"
            " count(*) filter (where t.created_at < %s and t.created_at >= %s) as prior28"
            " from tickets t join ticket_extractions e on e.ticket_id=t.id where e.category='delivery_delay'",
            (as_of - timedelta(days=7), as_of - timedelta(days=7), as_of - timedelta(days=35)))
    ops = None
    if dd and dd["last7"] >= 8 and dd["last7"] > 2 * (dd["prior28"] / 4 or 1):
        ops = {"last7": dd["last7"], "weekly_avg": round(dd["prior28"] / 4, 1)}
    return render(request, "today.html", kpi=kpi, last_run=last_run, incidents=incidents,
                  weekly=weekly, by_cat=by_cat, ops=ops, running=RUN.running)


@app.get("/incidents", response_class=HTMLResponse)
def incidents_page(request: Request):
    rows = q("select i.*, st.name as style_name, l.lot_code, d.status as note_status from incidents i"
             " join styles st on st.id=i.style_id left join production_lots l on l.id=i.lot_id"
             " left join drafts d on d.incident_id=i.id and d.kind='qc_note' order by i.status='resolved', i.p_value")
    return render(request, "incidents.html", rows=rows)


@app.get("/incidents/{inc_id}", response_class=HTMLResponse)
def incident_detail(request: Request, inc_id: int):
    inc = q1("select i.*, st.name as style_name, l.lot_code from incidents i join styles st on st.id=i.style_id"
             " left join production_lots l on l.id=i.lot_id where i.id=%s", (inc_id,))
    if not inc:
        raise HTTPException(404)
    with db.connect() as conn:
        ctx = draft_mod.incident_context(conn, inc_id)
    note = q1("select * from drafts where incident_id=%s and kind='qc_note'", (inc_id,))
    tickets = q("select t.*, e.summary_en, e.evidence, e.customer_ask, s.size, s.colour, l.lot_code from tickets t"
                " join ticket_extractions e on e.ticket_id=t.id left join skus s on s.id=e.sku_id"
                " left join production_lots l on l.id=e.lot_id where t.id = any(%s) order by t.created_at desc",
                (inc["ticket_ids"],))
    return render(request, "incident.html", active="incidents", inc=inc, ctx=ctx, note=note, tickets=tickets)


@app.post("/incidents/{inc_id}/status")
def incident_status(inc_id: int, status: str = Form(...)):
    if status not in ("open", "acknowledged", "resolved"):
        raise HTTPException(400)
    with db.connect() as conn:
        conn.execute("update incidents set status=%s, updated_at=now() where id=%s", (status, inc_id))
    return RedirectResponse(f"/incidents/{inc_id}", status_code=303)


@app.get("/inbox", response_class=HTMLResponse)
def inbox(request: Request, view: str = "open", ticket: int | None = None):
    where = {"open": "t.status='open'", "review": "e.needs_review", "all": "true",
             "qc": "e.category = any(%(qc)s)"}.get(view, "t.status='open'")
    rows = q("select t.id, t.channel, t.customer_name, t.raw_text, t.created_at, t.status, e.category,"
             " e.confidence, e.needs_review, d.status as draft_status from tickets t"
             " left join ticket_extractions e on e.ticket_id=t.id"
             " left join drafts d on d.ticket_id=t.id and d.kind='customer_reply'"
             f" where {where} order by t.created_at desc limit 300", {"qc": list(QC_CATEGORIES)})
    counts = q1("select count(*) filter (where t.status='open') as open, count(*) filter (where e.needs_review) as review,"
                " count(*) filter (where e.category = any(%s)) as qc, count(*) as total from tickets t"
                " left join ticket_extractions e on e.ticket_id=t.id", (list(QC_CATEGORIES),))
    counts["all"] = counts.pop("total")
    selected = ticket or (rows[0]["id"] if rows else None)
    return render(request, "inbox.html", rows=rows, view=view, counts=counts, selected=selected,
                  detail=_ticket_detail(selected) if selected else None)


def _ticket_detail(tid: int) -> dict | None:
    t = q1("select t.*, e.category, e.severity, e.customer_ask, e.style_code, e.colour, e.size, e.summary_en,"
           " e.evidence, e.language, e.confidence, e.needs_review, e.resolve_method, e.model, e.prompt_version,"
           " e.lot_id, o.order_no as linked_order, o.delivered_at, o.city, st.name as style_name,"
           " s.colour as sku_colour, s.size as sku_size, l.lot_code, oi.final_sale"
           " from tickets t left join ticket_extractions e on e.ticket_id=t.id"
           " left join order_items oi on oi.id=e.order_item_id left join orders o on o.id=oi.order_id"
           " left join skus s on s.id=coalesce(e.sku_id, oi.sku_id) left join styles st on st.id=s.style_id"
           " left join production_lots l on l.id=e.lot_id where t.id=%s", (tid,))
    if not t:
        return None
    reply = q1("select * from drafts where ticket_id=%s and kind='customer_reply'", (tid,))
    incs = q("select i.id, i.category, l.lot_code, st.name as style_name, i.size, i.colour from incidents i"
             " join styles st on st.id=i.style_id left join production_lots l on l.id=i.lot_id"
             " where %s = any(i.ticket_ids)", (tid,))
    return {"t": t, "reply": reply, "incidents": incs}


@app.get("/inbox/{tid}", response_class=HTMLResponse)
def inbox_detail(request: Request, tid: int):
    d = _ticket_detail(tid)
    if not d:
        raise HTTPException(404)
    return render(request, "_ticket.html", detail=d)


@app.post("/drafts/{draft_id}/{action}", response_class=HTMLResponse)
def decide_draft(request: Request, draft_id: int, action: str, body: str = Form("")):
    if action not in ("approve", "reject", "reopen"):
        raise HTTPException(400)
    with db.connect() as conn:
        d = conn.execute("select * from drafts where id=%s", (draft_id,)).fetchone()
        if not d:
            raise HTTPException(404)
        if action == "approve":
            final = body.strip() or d["body"]
            edited = final if final != d["body"] else None
            conn.execute("update drafts set status='approved', edited_body=%s, decided_at=now() where id=%s",
                         (edited, draft_id))
            channel = "email" if d["kind"] == "qc_note" else "whatsapp"
            conn.execute("insert into outbox(draft_id, channel, recipient, subject, body) values (%s,%s,%s,%s,%s)",
                         (draft_id, channel, d["recipient"], d["subject"], final))
            if d["kind"] == "qc_note" and d["incident_id"]:
                conn.execute("update incidents set status='acknowledged' where id=%s and status='open'",
                             (d["incident_id"],))
        elif action == "reject":
            conn.execute("update drafts set status='rejected', decided_at=now() where id=%s", (draft_id,))
        else:
            conn.execute("update drafts set status='draft', decided_at=null where id=%s", (draft_id,))
            conn.execute("delete from outbox where draft_id=%s", (draft_id,))
        d = conn.execute("select * from drafts where id=%s", (draft_id,)).fetchone()
    return render(request, "_draft.html", d=d)


@app.get("/lots", response_class=HTMLResponse)
def lots(request: Request):
    cats = [c for c in CATEGORIES if c in QC_CATEGORIES]
    rows = q(
        "select l.id, l.lot_code, l.dye_house, l.fabric_batch, l.cut_date, l.notes, st.name as style_name,"
        " (select count(*) from order_items oi where oi.lot_id=l.id) as units,"
        " coalesce((select jsonb_object_agg(category, n) from (select e.category, count(*) as n from ticket_extractions e"
        "   where e.lot_id=l.id group by 1) x), '{}'::jsonb) as issues"
        " from production_lots l join styles st on st.id=l.style_id order by st.id, l.cut_date")
    flagged = {(r["lot_id"], r["category"]) for r in q("select lot_id, category from incidents where lot_id is not null")}
    for r in rows:
        r["rates"] = {c: (r["issues"].get(c, 0) / r["units"] if r["units"] else 0) for c in cats}
    # Normalise colour per column: each issue type has its own natural base rate.
    col_max = {c: max((r["rates"][c] for r in rows), default=0) or 1 for c in cats}
    return render(request, "lots.html", rows=rows, cats=cats, flagged=flagged, col_max=col_max)


@app.get("/quality", response_class=HTMLResponse)
def quality(request: Request):
    ev = q1("select * from eval_runs order by id desc limit 1")
    usage = q("select purpose, model, count(*) filter (where not cached) as calls, count(*) filter (where cached) as cached,"
              " sum(input_tokens) as tin, sum(output_tokens) as tout, sum(cost_usd) as cost,"
              " avg(latency_ms) filter (where not cached) as ms, count(*) filter (where not ok) as errors"
              " from llm_calls group by 1, 2 order by 1")
    runs = q("select * from pipeline_runs order by id desc limit 10")
    review = q("select e.category, count(*) as n from ticket_extractions e where e.needs_review group by 1 order by 2 desc")
    return render(request, "quality.html", ev=ev["results"] if ev else None, ev_at=ev["created_at"] if ev else None,
                  usage=usage, runs=runs, review=review)


@app.post("/quality/score")
def rescore():
    from ..evaluate import run_eval

    run_eval()
    return RedirectResponse("/quality", status_code=303)


# ---------------------------------------------------------------- API
class TicketIn(BaseModel):
    channel: str = "whatsapp"
    customer_name: str | None = None
    phone: str | None = None
    order_no: str | None = None
    text: str


@app.post("/api/tickets")
def api_ingest(t: TicketIn):
    """Webhook for the return form / WhatsApp / email bridge."""
    from datetime import datetime, timezone

    with db.connect() as conn:
        n = conn.execute("select count(*) as n from tickets").fetchone()["n"]
        row = conn.execute(
            "insert into tickets(ext_id,channel,customer_name,phone,order_no,raw_text,created_at,status)"
            " values (%s,%s,%s,%s,%s,%s,%s,'open') returning id",
            (f"T-API-{n + 1:05d}", t.channel, t.customer_name, t.phone, t.order_no, t.text,
             min(datetime.now(timezone.utc), settings.as_of))).fetchone()
    return {"id": row["id"], "status": "queued for next run"}


@app.get("/api/summary")
def api_summary():
    return {
        "incidents": q("select i.id, i.category, i.scope, l.lot_code, i.size, i.colour, i.issues, i.units, i.lift,"
                       " i.p_value, i.status, i.brief->>'headline' as headline from incidents i"
                       " left join production_lots l on l.id=i.lot_id order by i.p_value"),
        "last_run": q1("select id, status, stats from pipeline_runs order by id desc limit 1"),
    }
