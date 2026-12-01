import os
import tempfile

import pytest

# Isolated embedded Postgres for tests; never touches the dev database.
_TMP = tempfile.mkdtemp(prefix="lotwatch-test-")
os.environ["PGDATA_DIR"] = _TMP
os.environ.pop("DATABASE_URL", None)
os.environ["LLM_MODE"] = "fake"


@pytest.fixture(scope="session")
def seeded():
    from lotwatch import seed
    from lotwatch.llm.client import RuleLLM
    from lotwatch.pipeline.run import run_pipeline

    stats = seed.run(42)
    run = run_pipeline(lambda m: None, RuleLLM())
    assert run["status"] == "ok", run
    return {"seed": stats, "run": run}
