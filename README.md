# Open Deep Researcher

A LangGraph research assistant. It turns a question into a bounded research plan, searches the web, records where each piece of evidence came from, looks for gaps and disagreements, and writes a report whose citations are checked against the sources it actually retrieved.

> Citations being present does **not** mean the report is correct. The checks in this repo confirm that every citation points to a real, retrieved source. They do not confirm that the source supports the claim. See [Evaluation](#evaluation).

## Architecture

```
                  ┌──────────── shared core (src/deep_research_from_scratch) ─────────────┐
                  │ config.py      settings, budgets, startup key validation             │
                  │ models.py      ResearchPlan, Source, EvidenceItem, Citation, Report  │
                  │ providers/     search adapters (Tavily, Fixtures) + lazy LLM factory │
                  │ sources.py     URL safety, canonicalise, dedupe, rank (diversity)    │
                  │ safety.py      untrusted-content policy & delimiting                 │
                  │ research_core  bounded search → normalise → verified excerpts        │
                  │ citations.py   resolve/renumber ids, coverage, bibliography          │
                  │ report.py      grounded drafting + validation section                │
                  └──────────────────────────────────────────────────────────────────────┘
```

### Graph entry points (`langgraph.json`)

| Graph id | What it does | Flow |
|---|---|---|
| `scope_research` | Clarifies the request and produces a brief plus 2–N subquestions | `clarify_with_user → write_research_brief` |
| `research_agent` | One bounded researcher: web search, then compressed notes with source ids | `llm_call ⇄ tool_node → compress_research` |
| `research_agent_mcp` | The same researcher over local files through MCP, limited to **read-only** tools | same loop, MCP executor |
| `research_agent_supervisor` | An LLM lead hands sub-topics to researchers, with concurrency limits enforced in code | `supervisor ⇄ supervisor_tools` |
| `research_agent_full` | The end-to-end pipeline (used by the chat UI) | below |

`research_agent_full` stages (`state.stage` records progress):

1. `start_run` checks configuration and starts the run clock and budget counters.
2. `clarify_with_user` asks one clarifying question if needed, and the run ends there.
3. `write_research_brief` writes the brief and focused subquestions.
4. `review_plan` pauses only when `ODR_REVIEW_BRIEF=true`. Resume with `true` to approve, or with `{"brief": ..., "subquestions": [...]}` to edit.
5. `research_subquestion` runs once per subquestion, all in parallel via `Send`. Each is a bounded researcher, and each finishes as its own checkpointed task.
6. `assess_gaps` makes one structured pass to find gaps and conflicting claims, and proposes at most `ODR_MAX_FOLLOWUP_QUERIES` follow-up searches.
7. `research_subquestion` runs once more, only for those follow-ups.
8. `write_report` drafts from the evidence, validates the citations, and adds a bibliography and audit section.

All graphs share the evidence state (`state_research.EvidenceState`): `sources` (registry keyed by stable id), `evidence`, `errors`, `usage` and `raw_result_urls`.

## Setup

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/amalsalilan/Infosys-Springboard-Virtual-Internship-6.0-Open-Deep-Researcher-batch-2.git
cd Infosys-Springboard-Virtual-Internship-6.0-Open-Deep-Researcher-batch-2
uv sync --group dev --extra dev
cp .env.example .env        # then set TAVILY_API_KEY and GOOGLE_API_KEY
uv run langgraph dev --allow-blocking
```

Open Studio at `https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024`. Start a **new thread for each research question**: the source registry builds up within a thread.

The MCP graph also needs Node.js (`npx`). It serves `src/deep_research_from_scratch/files/`, or `ODR_MCP_FILES_DIR` if set.

### Docker

```bash
cp .env.example .env                      # add keys
docker volume create langgraph-checkpoints
docker compose up --build
```

- API: `http://127.0.0.1:2024` (behind nginx, bound to localhost only)
- Chat UI: `http://127.0.0.1:3001` (uses `research_agent_full`)
- Checkpoints, meaning thread state including retrieved source text and reports, are kept in the `langgraph-checkpoints` volume. To delete all stored research, run `docker compose down` and then `docker volume rm langgraph-checkpoints`.

## Environment variables

| Variable | Required | Purpose |
|---|---|---|
| `TAVILY_API_KEY` | live search | Tavily web search |
| `GOOGLE_API_KEY` | default models | Gemini (all roles by default) |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | only if used | Needed when you set `ODR_MODEL_<ROLE>=openai:...` / `anthropic:...` |
| `ODR_MODEL_<ROLE>` | no | Per-role model, where ROLE is one of `SCOPE, RESEARCH, SUMMARIZE, COMPRESS, SUPERVISOR, WRITER` |
| `ODR_SEARCH_PROVIDER` | no | `tavily` (default) or `fixtures` (offline **test** mode) |
| `ODR_REVIEW_BRIEF` | no | Pause for plan review |
| `ODR_MAX_SOURCE_AGE_DAYS` | no | Flag sources older than N days as `stale` and rank them lower |
| `ODR_MAX_*` budgets | no | See `.env.example` for search, loop, concurrency, source, retry, timeout, run-time and report-length limits |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY` | no | Optional tracing (see below) |

Missing keys are reported by name (never by value) as soon as a run starts, or the first time a model role is used. The message says which variable to set.

## Providers, data transfer and cost

- **Tavily** receives every search query and returns page content. Each search uses Tavily credits. A full run makes at most `ODR_MAX_SEARCH_CALLS` searches (default 12).
- **Gemini** (or the provider you configure) receives your question, the brief, and **retrieved page text** for summarisation and drafting. Each source with content costs one summarisation call. A typical default run makes roughly 15–40 model calls. Check the provider's current pricing; this repo does not hard-code prices. `usage.search_calls`, `usage.model_calls` and `usage.failed_calls` in the final state show what a run actually used.
- **LangSmith** is off unless `LANGSMITH_TRACING=true`. When on, full prompts, retrieved page text, tool calls and reports are uploaded to LangSmith under your account.
- **No silent fallback.** If Tavily or the model fails, the error is recorded in `state.errors` and shown in the report. Mock or fixture data is used only when you explicitly set `ODR_SEARCH_PROVIDER=fixtures`, and every such report starts with a **TEST FIXTURE OUTPUT** banner.
- Retries: transient search failures (timeouts, rate limits, 5xx) are retried with exponential backoff, up to `ODR_MAX_RETRIES` times. Authentication and bad-request errors are not retried.

## Citations and evidence

- Each retrieved result is normalised into a `Source` with these fields: `id` (stable hash of the canonical URL, e.g. `S1a2b3c4d`), `url`, `title`, `publisher` (host name, not a credibility judgement), `retrieved_at`, `published_at` (**only when the provider returns a parseable date**; never inferred), `snippet`, truncated `content`, and `flags`.
- Flags: `stale`, `no_content`, `truncated`, `possible_injection`, `unsummarized`, `test_fixture`.
- URLs are canonicalised (tracking parameters, `www.`, fragments and trailing slashes removed) and deduplicated by canonical URL, then by title and publisher. Non-http(s) URLs, URLs with embedded credentials, and loopback/private/link-local hosts are dropped.
- `EvidenceItem`s are excerpts the summariser model quoted, **kept only if they appear verbatim in the page text**. Invented quotes are discarded.
- The writer cites with source ids. `citations.validate_and_render` then:
  - removes any id not in the registry and lists it in a warning,
  - renumbers the rest to `[1]`, `[2]`, …,
  - builds the bibliography **from registry metadata**, not from model text,
  - measures citation coverage.
- Each report contains Summary, body, **Disagreements and uncertainty**, **Open questions**, **Sources**, and **About this report** (citation stats plus warnings about failed or skipped searches, stale, undated or flagged sources). `state.report` holds the structured `FinalReport` (markdown, citations with excerpts, validation) for clients that need to look up a citation.

## Security model

- Retrieved pages, MCP output and tool results are **untrusted data**. Every system prompt includes `UNTRUSTED_POLICY`. Retrieved text is wrapped in `<untrusted_source>` blocks, and any delimiter tags inside the text are neutralised. Text that looks like an injection attempt is flagged and disclosed in the report.
- The structural defence is that no tool reachable from retrieved content can act on the outside world. The researcher has only `tavily_search` (read-only, executed by the graph with budgets) and `think_tool`. Unknown tool calls are refused. The MCP graph binds only an allowlist of read-only filesystem tools (`write_file`, `edit_file`, `move_file` etc. are never exposed), with a 20-second timeout per call and size limits.
- The app never fetches pages itself; Tavily does. `sources.validate_url(resolve_dns=True)` exists for any future direct fetcher.
- Keys are read from the environment and are never logged or included in error messages (covered by tests).
- These measures reduce prompt-injection risk but cannot rule it out: a model may still be swayed by persuasive content it is summarising.

## Tests and evaluation

```bash
uv run pytest                                   # 52 offline tests, no network or keys
uv run ruff check src tests evals
uv run mypy src --ignore-missing-imports
uv run python evals/run_eval.py --mode offline  # fixture pipeline checks
uv run python evals/run_eval.py --mode live --limit 2   # real providers: costs money, sends data
```

Tests cover each graph's state transitions, normalisation and dedup, URL safety, citation validation, provider errors and retries, search, loop and concurrency budgets, cancellation (checkpointed evidence survives), partial researcher failure, prompt-injection isolation, the MCP read-only allowlist, config validation, and reports built from no, partial or conflicting evidence. They use `deep_research_from_scratch.testing` fake models and `tests/fixtures/search` data. **These are tests, not research.**

### Evaluation

See [evals/README.md](evals/README.md) for the metric definitions and the manual review method for unsupported claims.

## Known limitations

- Unsupported-claim rate requires manual labelling. There is no automatic factuality judge.
- Retrieval recall on live questions is measured against human-chosen "expected domains", which is a coarse signal.
- Token counts and money cost are not measured; only call counts are.
- If a run is cancelled while a researcher task is in flight, that task's partial results are lost. Completed tasks and stages are preserved in the checkpoint, and a retry resumes from there.
- The search budget across parallel researchers is split up front (allowance per researcher), so a run can finish with some budget unused.
- The chat UI shows the report as markdown. It has no dedicated source inspector panel yet. Studio shows `sources`, `evidence` and `report.citations` in the state view.
- The notebooks are historical tutorials and do not reflect the current modules (see CLAUDE.md).

## Troubleshooting

- `ConfigurationError: Missing required environment variables: ...`: set the named keys in `.env`, or use `ODR_SEARCH_PROVIDER=fixtures` only for tests.
- Report says "search call(s) failed": check the Tavily plan and credits. Rate limits are retried automatically before they are reported.
- `UnicodeEncodeError` in `langgraph dev` logs on Windows: set `PYTHONIOENCODING=utf-8`. This comes from the console encoding, not the graphs.
- MCP graph fails to start: install Node.js so that `npx` is on PATH.
