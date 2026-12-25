# Plan

The goal is to answer one question with numbers: can a tool-using code-review agent find bugs that were planted on purpose, and which changes (tools, prompt, model, step budget) actually help?

Constraints I set for myself:

- No money. Everything has to run on free tiers, a local model, or an offline baseline. Paid APIs are supported but locked behind an explicit budget.
- No agent framework in the core loop. I want to be able to explain every step.
- Every number that ends up in METRICS.md has to come from a command I can re-run.

## Milestones

Each one is small enough to build and test in a sitting.

- [x] 1. Target repos. Two small projects written from scratch: `targets/inventory` (Python, stdlib only: a product store on sqlite, a service layer, a framework-free JSON API, reports) and `targets/pricing` (JavaScript, `node:test`, no dependencies: dates, money, pricing rules, a rate service, a quote book). Done when both test suites pass in UTC and in my local timezone.
- [x] 2. Bug catalog and injector. 30 bug cases and 5 clean cases as find/replace patches in `bench/cases/*.toml`, covering all 12 bug types. `bughunt bench verify` applies each patch to a fresh copy, checks it matches exactly once, and checks that the `caught_by_tests` label is true. Done when verify passes on all 35.
- [x] 3. Tools and sandbox. `list_files`, `read_file`, `search`, `run_tests`, `report_bug`, all read-only and jailed to the repo copy. `run_tests` runs in Docker (no network, read-only mount, time limit) or, where Docker isn't available, in a local subprocess with a scrubbed environment.
- [x] 4. Model wrappers. One small interface (`ChatModel.complete`) with two adapters: Anthropic's SDK, and an OpenAI-compatible one that also covers Ollama, Gemini, Groq and OpenRouter through `base_url`. Native tool calling on both. Response cache and price table.
- [x] 5. Agent loop. Plan, call tools, stop on report, step limit, token budget or time limit. Every model turn and tool call goes to a JSONL step log. System prompts live in `prompts/v1.md`, `v2.md`, `v3.md`.
- [x] 6. Scoring, runner, CLI. File plus overlapping lines, one-to-one matching, false alarms on clean cases. Resumable runs on disk. Spend estimate and confirmation before anything paid.
- [x] 7. Offline baseline and report. A scripted reviewer (tests + lint) that drives the same loop, so the harness can be tested end to end for $0 and the LLM runs have a floor. `bughunt report` writes tables, CSVs and charts.
- [x] 8. Notebook and viewer. `notebooks/results.ipynb` with the tables and error analysis from real traces; a Streamlit page to browse runs.
- [ ] 9. LLM runs. The free grid (`configs/suites/llm-free.toml`, Ollama) and/or the Claude grid (`configs/suites/llm-anthropic.toml`). Not run yet; see METRICS.md.
- [x] 10. Write-up. README, INTERVIEW_NOTES.md, METRICS.md, CI.

## Folder layout

```
bench/cases/          inventory.toml, pricing.toml: the 35 cases
configs/              run configs (baseline, main, gemini, anthropic), pricing.toml
configs/suites/       ablation grids
prompts/              v1.md, v2.md, v3.md
sandbox/              Dockerfiles for the test sandbox
src/bughunt/
  cases.py            load and validate the catalog
  injector.py         copy a target and apply one case
  sandbox.py          run a target's tests (Docker or local)
  tools.py            the five tools and their limits
  agent.py            the review loop
  llm/                ChatModel interface, Anthropic and OpenAI-compatible adapters,
                      cache, prices, offline baseline, scripted model for tests
  scoring.py          match findings to ground truth
  runner.py           run cases, write results/, summaries
  budget.py           token and dollar estimates
  report.py           tables and charts
  cli.py              `bughunt` command
targets/inventory/    Python target + tests
targets/pricing/      JavaScript target + tests
tests/                unit tests for the harness
notebooks/            results.ipynb
ui/                   Streamlit viewer
results/              raw results (one JSON per case, JSONL traces)
reports/              generated tables and charts
```

## Tool schemas

All paths are relative to the repo root. Anything that resolves outside it is refused.

| Tool | Arguments | Returns |
|---|---|---|
| `list_files` | optional `path` (sub-directory), `pattern` (file-name glob) | file paths with line counts; hidden folders, caches and `node_modules` skipped; max 400 entries |
| `read_file` | `path`, optional `start_line`, `end_line` | numbered lines, max 250 per call |
| `search` | `pattern`, optional `regex`, `ignore_case`, `path`, `glob` | `path:line: text`, max 60 hits; plain text unless `regex` is true |
| `run_tests` | none | pass/fail counts plus the failing tests' output, max 6,000 chars; result memoized per review |
| `report_bug` | `file`, `start_line`, `end_line`, `explanation`, `confidence` (0 to 1) | confirmation; max 5 findings per review |

Every result is capped at 12,000 characters. Unknown arguments are dropped and wrong types are coerced or rejected with an error the model can read.

## Case format

```toml
repo = "inventory"
language = "python"

[[case]]
id = "inv-01"
bug_type = "off-by-one"
file = "inventory/service.py"
lines = [69, 69]            # inclusive, in the patched file
caught_by_tests = true      # checked by `bughunt bench verify`
description = "Page offset is page * size instead of (page - 1) * size, so page 1 skips the first page of results."
find = 'items = self.store.page(offset=(page - 1) * size, limit=size, sort=sort)'
replace = 'items = self.store.page(offset=page * size, limit=size, sort=sort)'
```

Clean cases use `bug_type = "none"`. Three of the five are the untouched repos; two apply a behavior-preserving refactor, so "the code changed" never means "there is a bug".

## Scoring

A finding is correct when it names the planted file and its line range overlaps the planted range (with one line of slack). Ranges longer than 15 lines don't count. Only one finding per case can be correct; repeats of the same bug are duplicates. Any finding on a clean case is a false alarm. Per run: recall, precision, false-alarm rate on clean cases, tokens, dollars and seconds per case.
