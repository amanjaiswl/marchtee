"""lotwatch CLI.

  lotwatch seed        # (re)create the synthetic March dataset
  lotwatch run         # one pass of the daily loop (cron this at 8am)
  lotwatch score       # score the pipeline against ground truth
  lotwatch serve       # dashboard on http://127.0.0.1:8000
  lotwatch reset-runs  # forget pipeline outputs, keep data + LLM cache
  lotwatch models      # list Gemini models available to your key
  lotwatch paraphrase  # one-off: Gemini rewrites synthetic tickets to sound less templated
"""

import argparse
import json
import logging


def main() -> None:
    ap = argparse.ArgumentParser(prog="lotwatch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed").add_argument("--seed", type=int, default=42)
    run = sub.add_parser("run")
    run.add_argument("--rules", action="store_true", help="use the keyword baseline instead of Gemini")
    sub.add_parser("score").add_argument("--json", action="store_true")
    srv = sub.add_parser("serve")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8000)
    sub.add_parser("reset-runs")
    sub.add_parser("models")
    sub.add_parser("paraphrase")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    from . import db

    db.init_schema()
    if args.cmd == "seed":
        from . import seed

        print(seed.run(args.seed))
    elif args.cmd == "run":
        from .llm.client import RuleLLM, get_llm
        from .pipeline.run import run_pipeline

        stats = run_pipeline(print, RuleLLM() if args.rules else get_llm())
        raise SystemExit(0 if stats["status"] == "ok" else 1)
    elif args.cmd == "score":
        from .evaluate import format_report, run_eval

        r = run_eval()
        print(json.dumps(r, indent=2, default=str) if args.json else format_report(r))
    elif args.cmd == "serve":
        import uvicorn

        uvicorn.run("lotwatch.web.app:app", host=args.host, port=args.port)
    elif args.cmd == "reset-runs":
        db.reset_pipeline_outputs()
        print("pipeline outputs cleared")
    elif args.cmd == "paraphrase":
        from . import paraphrase

        print(f"{paraphrase.run()} tickets paraphrased; saved to data/paraphrased.json")
    elif args.cmd == "models":
        from google import genai

        from .config import settings

        client = genai.Client(api_key=settings.gemini_api_key)
        for m in client.models.list():
            if "flash" in m.name:
                print(m.name)


if __name__ == "__main__":
    main()
