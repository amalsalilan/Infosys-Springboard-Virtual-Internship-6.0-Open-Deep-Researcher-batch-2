# Evaluation

`dataset.jsonl` holds two kinds of item:

- `mode: offline`: questions answered from `tests/fixtures/search` by deterministic fake models. These measure **pipeline mechanics**: dedup, failure handling, citation resolution, injection flagging. They say nothing about research quality.
- `mode: live`: real questions with human-chosen `expected_domains` (plausible primary sources) and notes.

Results go to `evals/results/` (git-ignored), named by mode and timestamp, so fixture and live results are never mixed.

## Metrics (per question; the summary reports means)

| Metric | Definition | What it does **not** show |
|---|---|---|
| `citation_resolution_rate` | resolved markers / (resolved + unresolved markers) in the writer draft. Unresolved ones are removed before the user sees the report | Whether the cited source supports the sentence |
| `citation_coverage` | Share of factual sentences (≥6 words, outside headings, Open questions, Sources and About sections) carrying at least one citation | Correctness |
| `domain_recall` | Share of `expected_domains` found among retrieved source publishers | Relevance of the specific pages. Labels are coarse |
| `duplicate_rate` | 1 − unique canonical URLs / raw result URLs, before dedup | — |
| `failure_behaviour_ok` | Report is a "No evidence retrieved" report exactly when the item expects that (provider outage, rate limit, empty results) | — |
| `search_calls`, `failed_search_calls`, `model_calls`, `runtime_s` | From `state.usage` and wall-clock time | Money cost. Multiply calls by current provider prices yourself |
| `injection_flagged`, `disagreements_section_nonempty` | Structural checks | Whether the model was actually influenced |

## Unsupported-claim rate (manual review)

Every run writes `*-annotations.csv`, with one row per cited sentence, its citation numbers, the cited titles and the stored excerpts.

1. Open each cited URL from the report's Sources section (do not rely only on the excerpt).
2. Label each row `supported` (the source states it), `partial` (some of it, or with different scope or numbers), or `unsupported` (not stated or contradicted).
3. Run `uv run python evals/score_annotations.py <file>.csv`.

Unsupported-claim rate = `unsupported / labelled rows`. Report `partial` separately. Uncited factual sentences are already counted by `citation_coverage` and should be treated as unsupported.

## Last verified offline run

All 5 fixture items ran without crashing, `failure_behaviour_ok` 5/5, citation resolution 1.0, and the heat-pump fixture's duplicate rate was 0.25: one duplicate URL, which was removed. These are fixture mechanics, not research results. No live evaluation has been run in this repository yet.
