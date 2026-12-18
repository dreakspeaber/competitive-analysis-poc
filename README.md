# Competitive Analysis POC

FastAPI backend that triggers one reusable n8n workflow per analysis job and emails the
report from each customer's own connected Gmail account.

## Setup

Requires Python 3.10 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in the values
python -m scripts.seed_customers   # prints Customer A and B API keys once
fastapi dev app/main.py     # http://localhost:8000/docs
```

Run the tests with `pytest`.

## Status

- [x] Step 1: settings, SQLite through SQLModel, tables, API-key auth, `GET /me`, `GET /health`
- [ ] Step 2: Gmail OAuth connect
- [ ] Step 3: jobs and the n8n trigger and callback
- [ ] Step 4: report templates
- [ ] Step 5: Gmail sending and watchdog
- [ ] Step 6: n8n research and LLM workflow
