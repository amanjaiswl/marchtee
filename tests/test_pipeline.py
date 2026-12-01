"""End-to-end on the synthetic dataset with the rules model (no API key needed)."""

import re

from fastapi.testclient import TestClient

from lotwatch.db import connect


def test_seed_shape(seeded):
    s = seeded["seed"]
    assert s["lots"] == 30 and s["orders"] > 7000 and 700 < s["tickets"] < 1200


def test_every_ticket_processed_and_most_linked_to_a_lot(seeded):
    r = seeded["run"]
    assert r["tickets"] == seeded["seed"]["tickets"]
    assert r["linked_to_lot"] / r["tickets"] > 0.85


def test_planted_problems_found_decoy_ignored(seeded):
    from lotwatch.evaluate import run_eval

    d = run_eval(save=False)["detection"]
    assert all(p["detected"] for p in d["planted"]), d["planted"]
    assert not d["decoy_raised_as_qc_incident"]
    assert len(d["false_alarms"]) <= 1


def test_every_incident_has_brief_and_factory_note(seeded):
    with connect() as conn:
        rows = conn.execute("select i.id, i.brief, d.id as note from incidents i"
                            " left join drafts d on d.incident_id = i.id and d.kind = 'qc_note'").fetchall()
    assert rows and all(r["brief"] and r["note"] for r in rows)


def test_replies_only_for_open_tickets_and_carry_policy(seeded):
    with connect() as conn:
        rows = conn.execute("select t.status, d.policy from drafts d join tickets t on t.id = d.ticket_id"
                            " where d.kind = 'customer_reply'").fetchall()
    assert rows and all(r["status"] == "open" and r["policy"]["offer"] for r in rows)


def test_rerun_is_idempotent(seeded):
    from lotwatch.llm.client import RuleLLM
    from lotwatch.pipeline.run import run_pipeline

    r = run_pipeline(lambda m: None, RuleLLM())
    assert r["status"] == "ok" and r["tickets"] == 0 and r["incidents_new"] == 0


def test_dashboard_pages_and_approval_flow(seeded):
    from lotwatch.web.app import app

    with TestClient(app) as c:
        for path in ["/", "/incidents", "/incidents/1", "/inbox", "/inbox?view=review", "/inbox?view=all",
                     "/inbox?view=qc", "/lots", "/quality", "/api/summary"]:
            assert c.get(path).status_code == 200, path
        page = c.get("/inbox").text
        tid = re.search(r'hx-get="/inbox/(\d+)"', page).group(1)
        assert c.get(f"/inbox/{tid}").status_code == 200

        with connect() as conn:
            d = conn.execute("select id from drafts where kind='customer_reply' and status='draft' limit 1").fetchone()["id"]
        r = c.post(f"/drafts/{d}/approve", data={"body": "Edited by a human"})
        assert r.status_code == 200 and "approved" in r.text
        with connect() as conn:
            ob = conn.execute("select body from outbox where draft_id=%s", (d,)).fetchone()
        assert ob["body"] == "Edited by a human"
        assert c.post(f"/drafts/{d}/reopen").status_code == 200

        assert c.post("/api/tickets", json={"text": "heavy crew shrunk", "phone": "+91 9000000000"}).status_code == 200
        assert c.post("/quality/score", follow_redirects=True).status_code == 200
        assert c.post("/demo/inject").json()["injected"] > 0
