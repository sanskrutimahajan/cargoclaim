# CargoClaim
Checks and organizes cargo-damage claim evidence. It never decides fault, coverage or payout. All data is synthetic.

## Run it
Python 3.10+:

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    pytest -q                              # pipeline, red team, eval gate, bias/privacy, coordinator actions, API, resilience
    streamlit run app.py                   # UI (claims console)
    flask --app api run                    # REST API on :5000   (production: gunicorn -c deploy/gunicorn.conf.py api:app)
    python mcp_server.py                   # MCP server (read-only tools)
    python run_cli.py data/samples/bl4471_incomplete.txt

Docker: `cp .env.example .env && docker compose up --build` (UI :8501, API :8000).

## Operate it (Assignment 6)
    python ops/loadtest.py                 # latency + throughput (add --url/--key to test a deployed API)
    python ops/report.py                   # health report from the audit and feedback logs
    python eval/run_eval.py --label x      # 57-case evaluation; eval/run_redteam.py: 16 attacks

Docs: `docs/DEPLOYMENT.md` (architecture, deploy steps, scaling, MLOps, metrics, observability, improvement loop),
`docs/EVALUATION_SECURITY.md` (A5), `docs/DESIGN.md` (A4). Optional: set `GOOGLE_API_KEY` for the LLM summary.
