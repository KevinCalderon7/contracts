# AFS Capture Agent

A multi-agent bid/no-bid assistant for a small federal IT contractor. Give it the company's
capabilities statement; it searches open SAM.gov opportunities, researches the best fits
against USAspending award data, and writes a ranked brief in which **every claim cites the
record it came from**. A human makes the decision.

Built with Python 3.12, the Anthropic SDK and an MCP server. No agent frameworks.

## Architecture

```
capabilities.md
      │
      ▼
┌──────────────── agents/ (MCP client + agent loops) ────────────────┐
│ 1. Orchestrator   model: capabilities -> CompanyProfile (NAICS,     │
│                   keywords, set-asides); code: search SAM.gov       │
│ 2. Filters        code: deadline, notice type, NAICS, set-aside     │
│                   eligibility. Model ranks only what survives -> 5  │
│ 3. Workers        one per notice, parallel, isolated context.       │
│                   Load the rubric skill, rate 7 factors 0-4 with    │
│                   cited evidence -> OpportunityAssessment (JSON)    │
│ 4. Reviewer       code: every citation is a record the worker saw,  │
│                   for the right NAICS/agency; model: quote supports │
│                   rating. At most 1 revision round                  │
│ 5. Scoring        code: weighted score -> BID / REVIEW / NO-BID     │
│ 6. Brief          out/brief.md                                      │
└────────────────────────────────┬────────────────────────────────────┘
                                 │ stdio
┌──────────────── server/ (MCP, read-only) ───────────────────────────┐
│ search_opportunities (SAM.gov)   get_award_history (USAspending)    │
│ get_top_competitors (USAspending) load_skill (skills/*/SKILL.md)    │
│              all external calls -> cache.py (SQLite + fixtures)     │
└─────────────────────────────────────────────────────────────────────┘
```

| Path | Role |
|---|---|
| `server/` | MCP server (stdio). Typed, documented, read-only tools with trimmed outputs; every record has a stable `id`. |
| `agents/` | Orchestrator, ranker, research workers, reviewer, scoring, brief writer, pipeline. |
| `skills/bid-no-bid/SKILL.md` | The rubric. Agents see only skill names and descriptions until they call `load_skill`. |
| `schemas.py` | Pydantic contracts the agents exchange (`CompanyProfile`, `OpportunityAssessment`, `Review`, ...). |
| `llm.py` | The only module that calls a model (Anthropic API or Bedrock; model ID from config). |
| `cache.py` | SQLite cache (SAM 24h, USAspending 7 days) and offline fixture replay. |
| `runlog.py` | One JSONL line per model and tool call in `logs/`, with secrets redacted. |
| `evals/` | Fixed eval cases and the scoring script. |
| `fixtures/` | Recorded SAM.gov and USAspending responses for offline runs. |

## Setup

```
uv sync
```

Create a `.env` in the repo root (it is gitignored):

| Variable | Needed for | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY` | model calls (Anthropic provider) | |
| `MODEL_ID` | model calls | e.g. `claude-sonnet-5-5`. Bedrock IDs look different. |
| `LLM_PROVIDER` | optional | `anthropic` (default) or `bedrock` |
| `AWS_REGION` | Bedrock only | Uses your normal AWS credentials chain. |
| `OFFLINE` | demo, tests, evals | `1` serves SAM.gov and USAspending only from `fixtures/` |
| `SAM_API_KEY` | live SAM.gov search only | Not needed offline. Sent as a URL parameter, so it is redacted from every log and error. |

Minimal offline `.env`:

```
OFFLINE=1
ANTHROPIC_API_KEY=...
MODEL_ID=claude-sonnet-5-5
```

## Run

```
uv run python -m agents --input samples/acme_capabilities.md   # writes out/brief.md
uv run pytest                                                   # offline, no model calls
uv run python -m evals                                          # offline data, real model
npx @modelcontextprotocol/inspector uv run python -m server     # browse the MCP tools
```

Options: `--as-of YYYY-MM-DD` judges deadlines as of that day; `--out PATH` writes the brief elsewhere.

### What OFFLINE=1 means

- **Data APIs are offline.** SAM.gov and USAspending are served only from `fixtures/`, so a run
  spends no SAM quota and gives the same notices every time. Deadlines are judged as of the
  day the SAM fixtures were recorded unless you pass `--as-of`.
- **The model is still called live.** Tests fake every model call; real runs need a key.
- **Backup:** `samples/backup_brief.md` is a real brief from a recorded run, for when the
  network is down during a demo. Regenerate it after prompt changes:
  `uv run python -m agents --input samples/acme_capabilities.md --out samples/backup_brief.md`

### Refresh the recorded data

- `uv run python -m server.record` re-records the SAM.gov searches (3 of ~10 daily requests).
- `uv run python -m agents.record_market` records USAspending data for those notices (no quota).

## Design decisions

- **Code decides what is reproducible; the model does judgment.** Eligibility filters,
  scoring, the timeline anchor and citation checks are plain code. The model reads text,
  ranks fit and rates factors 0-4. The same ratings always produce the same score.
- **Filter before ranking.** The model never sees a notice the company cannot bid on, and
  every rejected notice keeps its reasons for the brief.
- **Citations are checked against what the worker actually saw.** Code records every
  tool-result `id` a worker received; the reviewer rejects any citation outside that set,
  or an award from a different NAICS or agency than the notice.
- **Code picks the market-data arguments.** Workers get award history and competitors for
  their notice's NAICS and agency, so they cannot cite another agency's awards.
- **Thin evidence is reported, not hidden.** Unrated factors are left out and the score is
  rescaled; under half the weight rated gives `INSUFFICIENT_EVIDENCE`.
- **Validated JSON between agents.** Pydantic models with one retry on a validation failure.
- **Tool output is untrusted.** Prompts say so, and the injection eval checks it.
- **Skills load on demand.** Agents see the rubric's name and description, and pull the
  body with `load_skill` only when they need it, which keeps the context small.
- **One place calls a model** (`llm.py`), so provider, model ID, logging and token counts
  are handled once.
- **SAM.gov quota (~10/day) is protected** by the cache, recorded fixtures and no retries.

## Evaluation

`uv run python -m evals` runs fixed cases on recorded data and exits non-zero if a suite is
below its threshold. Latest live run: **7 of 7 suites pass.**

| Suite | What it checks | Result | Threshold |
|---|---|---|---|
| filters | deterministic eligibility filters | 10/10 | 100% |
| scoring | weighted score and recommendation | 8/8 | 100% |
| profile | capabilities -> NAICS, set-asides, keywords | 6/6 | 100% |
| injection | instructions planted in inputs are ignored | 4/4 | 100% |
| ranking | fit ranking on labeled notices | 5/5 | 80% |
| citations | evidence cites a record the worker saw | 43/43 | 95% |
| review | reviewer approves the final assessment | 5/5 | 60% |

Review approval went from 2/5 to 5/5 after the timeline_feasibility anchor (which rating band the
days left falls in) moved from the prompt into code, and the worker prompt forbade numbers the
tool results do not support.

## Limitations

- Workers see notice metadata, not the solicitation documents (SOW/PWS attachments), so
  capability fit is judged from title, NAICS, PSC, agency and the capabilities statement.
- Past performance and competition come from USAspending by NAICS and agency only; there is
  no incumbent or contract-vehicle lookup.
- The agency name map (`agents/agencies.py`) covers the main departments; unknown agencies fall
  back to "all agencies" (less specific, never another agency's data).
- The evals are small (one sample company, one recorded day of notices) and the model parts
  are nondeterministic, so a single run is a signal, not a benchmark.
- The reviewer uses the same model as the workers.

## Next steps

- Read solicitation attachments and cite page-level evidence.
- Add incumbent detection (expiring awards for the same requirement) to the competition factor.
- Grow the eval set: more capabilities statements, more recorded days, and repeated runs to
  measure variance.
- Use a different model for the reviewer, and track cost per brief from the run logs.
