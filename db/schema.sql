-- Lot Watch schema. Idempotent: safe to run on every start.

create table if not exists styles (
    id          serial primary key,
    code        text unique not null,
    name        text not null,
    fabric      text not null,
    fit         text not null,
    price_inr   int  not null
);

create table if not exists skus (
    id        serial primary key,
    style_id  int not null references styles(id),
    colour    text not null,
    size      text not null,
    sku_code  text unique not null
);

-- A production lot is one cut/knit/dye batch from the factory. Tracing every
-- shipped unit back to its lot is what makes quality issues actionable.
create table if not exists production_lots (
    id            serial primary key,
    lot_code      text unique not null,
    style_id      int  not null references styles(id),
    fabric_batch  text not null,
    dye_house     text not null,
    unit          text not null,
    cut_date      date not null,
    qty           int  not null,
    notes         text
);

create table if not exists orders (
    id             serial primary key,
    order_no       text unique not null,
    customer_name  text not null,
    phone          text not null,
    city           text not null,
    placed_at      timestamptz not null,
    delivered_at   timestamptz
);

create table if not exists order_items (
    id          serial primary key,
    order_id    int  not null references orders(id),
    sku_id      int  not null references skus(id),
    lot_id      int  not null references production_lots(id),
    qty         int  not null default 1,
    unit_price  int  not null,
    final_sale  boolean not null default false
);
create index if not exists order_items_lot_idx on order_items(lot_id);
create index if not exists order_items_order_idx on order_items(order_id);
create index if not exists orders_phone_idx on orders(phone);

-- Raw inbound customer messages (return form, WhatsApp, email, reviews).
create table if not exists tickets (
    id             serial primary key,
    ext_id         text unique not null,
    channel        text not null,
    customer_name  text,
    phone          text,
    order_no       text,
    raw_text       text not null,
    created_at     timestamptz not null,
    status         text not null default 'open'   -- open | closed
);

-- What the LLM read out of each ticket + what the deterministic resolver linked it to.
create table if not exists ticket_extractions (
    ticket_id       int primary key references tickets(id) on delete cascade,
    category        text not null,
    severity        text not null,
    customer_ask    text not null,
    style_code      text,
    colour          text,
    size            text,
    summary_en      text not null,
    evidence        text,
    language        text,
    confidence      real not null,
    needs_review    boolean not null default false,
    order_item_id   int references order_items(id),
    sku_id          int references skus(id),
    lot_id          int references production_lots(id),
    resolve_method  text,
    model           text not null,
    prompt_version  text not null,
    created_at      timestamptz not null default now()
);
create index if not exists te_lot_cat_idx on ticket_extractions(lot_id, category);

create table if not exists incidents (
    id           serial primary key,
    key          text unique not null,
    scope        text not null,        -- lot | lot_colour | lot_size | style_size
    category     text not null,
    style_id     int references styles(id),
    lot_id       int references production_lots(id),
    colour       text,
    size         text,
    issues       int  not null,
    units        int  not null,
    rate         double precision not null,
    baseline     double precision not null,
    lift         double precision not null,
    p_value      double precision not null,
    ticket_ids   int[] not null,
    status       text not null default 'open',   -- open | acknowledged | resolved
    brief        jsonb,
    first_seen   timestamptz not null default now(),
    updated_at   timestamptz not null default now()
);

create table if not exists drafts (
    id           serial primary key,
    kind         text not null,         -- qc_note | customer_reply
    incident_id  int references incidents(id) on delete cascade,
    ticket_id    int references tickets(id) on delete cascade,
    recipient    text not null,
    subject      text,
    body         text not null,
    edited_body  text,
    policy       jsonb,
    status       text not null default 'draft',  -- draft | approved | rejected
    created_at   timestamptz not null default now(),
    decided_at   timestamptz
);
create unique index if not exists drafts_reply_uniq on drafts(ticket_id) where kind = 'customer_reply';
create unique index if not exists drafts_qc_uniq on drafts(incident_id) where kind = 'qc_note';

-- Approved messages land here; a real deployment would have a worker send them.
create table if not exists outbox (
    id         serial primary key,
    draft_id   int not null references drafts(id) on delete cascade,
    channel    text not null,
    recipient  text not null,
    subject    text,
    body       text not null,
    queued_at  timestamptz not null default now()
);

create table if not exists pipeline_runs (
    id           serial primary key,
    started_at   timestamptz not null default now(),
    finished_at  timestamptz,
    status       text not null default 'running',
    stats        jsonb not null default '{}'::jsonb,
    log          text[] not null default '{}'
);

create table if not exists llm_calls (
    id              serial primary key,
    run_id          int references pipeline_runs(id) on delete set null,
    purpose         text not null,
    model           text not null,
    prompt_version  text not null,
    input_tokens    int not null default 0,
    output_tokens   int not null default 0,
    cost_usd        double precision not null default 0,
    latency_ms      int not null default 0,
    cached          boolean not null default false,
    ok              boolean not null default true,
    error           text,
    created_at      timestamptz not null default now()
);

create table if not exists llm_cache (
    key         text primary key,
    response    jsonb not null,
    created_at  timestamptz not null default now()
);

create table if not exists eval_runs (
    id          serial primary key,
    created_at  timestamptz not null default now(),
    results     jsonb not null
);

-- Ground truth for the synthetic data (kept separate; the pipeline never reads it).
create table if not exists gold_labels (
    ticket_id      int primary key references tickets(id) on delete cascade,
    category       text not null,
    customer_ask   text not null,
    order_item_id  int,
    lot_id         int
);
