# AFS Capture Agent

Bid/no-bid briefs for a small federal IT contractor: give it a capabilities statement, get a
ranked brief of open SAM.gov opportunities where every claim cites the record it came from.
See CLAUDE.md for the architecture.

## Run

```
uv sync
uv run pytest                                                    # offline, no model calls
uv run python -m agents --input samples/acme_capabilities.md    # writes out/brief.md
```

`.env` needs `ANTHROPIC_API_KEY` and `MODEL_ID` (or `LLM_PROVIDER=bedrock`, `AWS_REGION` and a
Bedrock model ID). Copy `.env.example` to start.

## What OFFLINE=1 means

- **Data APIs are offline.** SAM.gov and USAspending are served only from `fixtures/`, so a run
  spends no SAM quota and gives the same notices every time. Deadlines are judged as of the
  day the SAM fixtures were recorded unless you pass `--as-of`.
- **The model is still called live.** Tests fake every model call; real runs need a key.
- **Backup:** `samples/backup_brief.md` is a real brief from a recorded run, for when the
  network is down during a demo. Regenerate it after prompt changes:
  `uv run python -m agents --input samples/acme_capabilities.md --out samples/backup_brief.md`

## Refresh the recorded data

- `uv run python -m server.record` re-records the SAM.gov searches (3 of ~10 daily requests).
- `uv run python -m agents.record_market` records USAspending data for those notices (no quota).
