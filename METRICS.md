# Metrics

Every number here was produced by the command next to it, on the date given. If a number isn't in this file, it hasn't been measured.

Before quoting anything: all review results below come from the **offline baseline** (`heuristic/tests+lint`), a scripted reviewer with no language model. They are not LLM agent results. The LLM grids haven't been run yet (see the last section).

Machine for timings: Windows 11 laptop, local sandbox (no Docker), Python 3.13, Node 22.

## Benchmark

| Metric | Value | Command | Date |
|---|---|---|---|
| Cases | 35: 30 planted bugs + 5 clean | `bughunt bench verify --sandbox local` | 2026-12-25 |
| Bug types covered | 12 | `bughunt bench verify --sandbox local` | 2026-12-25 |
| Bugs that break an existing test | 14 of 30 (16 don't) | `bughunt bench verify --sandbox local` | 2026-12-25 |
| Python target tests (pristine) | 53 passed | `cd targets/inventory && pytest -q` (TZ=UTC) | 2026-12-25 |
| JavaScript target tests (pristine) | 25 passed | `cd targets/pricing && node --test` (TZ=UTC) | 2026-12-25 |

## Harness

| Metric | Value | Command | Date |
|---|---|---|---|
| Unit tests | 130 passed, 5 skipped (Docker-only tests, skipped without Docker) | `pytest -q` | 2026-12-25 |
| Lint | clean | `ruff check src tests ui` | 2026-12-25 |
| API spend so far | $0.00 | no `.cache/spend.json` ledger exists | 2026-12-25 |

## Offline baseline results

All rows: `bughunt ablate configs/suites/baseline.toml --yes --fresh`, then `bughunt report` (tables in `reports/RESULTS.md`, raw data in `results/baseline/`). Date: 2026-12-24.

| Run | Recall | Precision | False alarms on clean cases | Wrong findings | $/case | s/case |
|---|---|---|---|---|---|---|
| tests + lint (3 repeats) | 50% (15/30) | 47% (15/32) | 3/5 (60%) | 17 | $0 | 0.92 |
| tests only | 33% (10/30) | 71% (10/14) | 0/5 (0%) | 4 | $0 | 0.84 |
| lint only (no `run_tests` tool) | 20% (6/30) | 24% (6/25) | 3/5 (60%) | 19 | $0 | 0.04 |

| Metric | Value | Date |
|---|---|---|
| Run-to-run spread, tests + lint, 3 repeats | 0 points (std of recall); the baseline is deterministic | 2026-12-24 |
| Ablation: adding the `run_tests` tool to lint only | recall 20% → 50% (+30 points), precision 24% → 47% | 2026-12-24 |
| Ablation: adding lint to tests only | recall 33% → 50% (+17 points), precision 71% → 47%, clean cases flagged 0/5 → 3/5 | 2026-12-24 |
| Recall on the 14 bugs the tests catch (tests + lint) | 71% (10/14) | 2026-12-24 |
| Recall on the 16 bugs the tests miss (tests + lint) | 31% (5/16) | 2026-12-24 |
| Wrong findings caused by one whitelisted f-string in `store.py` (tests + lint) | 13 of 17 | 2026-12-24 |
| Bugs no baseline variant caught | 15 of 30 | 2026-12-24 |

The last three rows come from `notebooks/results.ipynb`, which reads the same `results/baseline/` files.

## Cost estimates (not measured spend)

From `bughunt estimate <config or suite>` on 2026-12-25. These are rough guesses (12 steps per case, no prompt caching) until a real run of the same config exists, at which point the estimate switches to measured tokens.

| Config | Case runs | Estimated cost |
|---|---|---|
| `configs/baseline.toml` | 35 | $0 |
| `configs/main.toml` (Ollama, qwen3:8b, local) | 35 | $0 |
| `configs/gemini.toml` (Gemini free tier) | 35 | $0 |
| `configs/anthropic.toml` (Claude Haiku 5.5) | 35 | $0.36 |
| `configs/suites/llm-free.toml` (full grid) | 280 | $0 |
| `configs/suites/llm-anthropic.toml` (full grid) | 280 | $9.64 ($7.22 of it the Sonnet 5.5 row) |

## Not measured yet

No LLM run has happened, so there are no LLM recall, precision, cost-per-review or variance numbers. To produce them for free:

```bash
ollama pull qwen3:8b && ollama pull qwen3:14b
bughunt ablate configs/suites/llm-free.toml
bughunt report
```

Then add the new rows here with the command and date.
