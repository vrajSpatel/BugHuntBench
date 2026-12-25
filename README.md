# BugHunt Bench

[![tests](https://github.com/vrajSpatel/BugHuntBench/actions/workflows/ci.yml/badge.svg)](https://github.com/vrajSpatel/BugHuntBench/actions/workflows/ci.yml)

**Can a code-review agent find bugs that were planted on purpose?**

This repo has three parts:

- A benchmark of 30 bugs planted one at a time into two small repos I wrote (Python and JavaScript), plus 5 clean cases with no bug. 14 of the bugs break an existing test; 16 don't.
- A review agent that uses five read-only tools (`list_files`, `read_file`, `search`, `run_tests`, `report_bug`) and works with Claude or any OpenAI-compatible model, including free local ones. There's no agent framework in the loop.
- A harness that scores each finding against the ground truth (right file, overlapping lines) and compares tools, prompts, models and step limits on recall, false alarms, tokens, dollars and seconds.

## Results so far

Only the offline baseline has been run so far, so everything below was produced for $0. The baseline is a scripted reviewer with no LLM: it runs the tests, maps each failure back to a source line, and runs four lint rules. It uses the same agent loop and tools an LLM would, so it checks the harness end to end and sets a floor for the LLM runs.

| Reviewer | Tools | Bugs caught (of 30) | Precision | Clean cases flagged (of 5) | Cost per case |
|---|---|---|---|---|---|
| tests + lint (3 repeats) | all five | 15 (50%) | 47% | 3 | $0 |
| tests only | all five | 10 (33%) | 71% | 0 | $0 |
| lint only | no `run_tests` | 6 (20%) | 24% | 3 | $0 |

![Recall and precision per run](reports/figures/recall_by_run.png)

What the baseline misses is the interesting part. No variant catches 15 of the 30 bugs:

- Timezone bugs pass, because the sandbox runs in UTC like most CI.
- Race conditions never trigger, because the tests make one call at a time.
- Wrong defaults look fine. Only the README or a comment says what the default should be.
- Stack traces blame the wrong function. In js-09 the crash is in `isCouponValid`, but the bug is the null check its caller lost.

Those are the cases an LLM reviewer has to win. The lint rules also have a precision problem: one whitelisted f-string in `store.py` causes 13 of the 17 wrong findings. The error analysis, with real traces, is in [`notebooks/results.ipynb`](notebooks/results.ipynb).

Every number, with the command that produced it and the date: [METRICS.md](METRICS.md). All the tables: [reports/RESULTS.md](reports/RESULTS.md).

## How it works

```mermaid
flowchart TD
    cases["bench/cases/*.toml<br/>30 bugs + 5 clean cases"] --> inject["injector<br/>fresh copy of the target, one patch applied"]
    inject --> model

    subgraph loop["agent loop: stops on report, step limit, token or time budget"]
        direction LR
        model["model<br/>Claude, OpenAI-compatible, or offline baseline"] -- "tool calls" --> tools["tools<br/>list_files, read_file, search,<br/>run_tests, report_bug"]
        tools -- "results" --> model
    end

    tools -. "run_tests" .-> sandbox["sandbox<br/>Docker: no network, read-only, time limit"]
    tools -- "findings" --> score["scoring<br/>right file + overlapping lines"]
    model -. "every step" .-> log["JSONL step log<br/>tool, args, result size, tokens, time"]
    score --> out["results/ then bughunt report<br/>tables, charts, notebook, Streamlit viewer"]
```

1. The injector copies a target repo to a temp folder and applies one case's patch.
2. The agent gets a short task ("review this repo for bugs") and a versioned system prompt (`prompts/v1.md` to `v3.md`), then calls tools until it reports or hits a limit. All tools are read-only and can't leave the repo copy.
3. `run_tests` runs the target's test suite in Docker with no network and a timeout. Where Docker isn't available, it runs in a local subprocess with API keys removed from the environment.
4. Scoring: a finding is correct if it names the planted file and overlaps the planted lines (±1). Ranges over 15 lines don't count, only one finding per case can be correct, and any finding on a clean case is a false alarm.

The design decisions and the trade-offs behind them are in [INTERVIEW_NOTES.md](INTERVIEW_NOTES.md). The original plan, tool schemas and case format are in [PLAN.md](PLAN.md).

## Quick start

You need Python 3.11+ and Node 20+ (for the JavaScript target's tests). Docker is optional.

```bash
git clone https://github.com/vrajSpatel/BugHuntBench
cd BugHuntBench
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

pytest -q                          # harness unit tests
bughunt bench verify               # every patch applies, every "caught by tests" label is true
```

### Review one case

```bash
bughunt cases list
bughunt cases show js-09                      # the planted diff and the ground truth
bughunt run js-09                             # offline baseline; prints the trace and the verdict
bughunt run js-09 --config configs/main.toml  # same case with a local model through Ollama
```

### Run the full eval

```bash
bughunt eval configs/baseline.toml            # 35 cases, free
bughunt ablate configs/suites/baseline.toml   # the baseline grid behind the table above
bughunt report                                # reports/RESULTS.md, CSVs, charts
```

Browse the results with `pip install -e ".[ui]"` and `streamlit run ui/app.py`. Re-run the notebook with `pip install -e ".[notebook]"`.

### With a language model, still free

Local, through [Ollama](https://ollama.com):

```bash
ollama pull qwen3:8b
bughunt eval configs/main.toml
bughunt ablate configs/suites/llm-free.toml   # with/without tests, prompts v1-v3, 8b vs 14b, 10 vs 25 steps, 3 repeats
```

Or use Gemini's free tier: copy `.env.example` to `.env`, set `GEMINI_API_KEY`, and run `bughunt eval configs/gemini.toml`. The free tier limits requests per minute and per day, so a full run may take two sittings. Finished cases are skipped and responses are cached, so a re-run picks up where it stopped.

Claude works too (`configs/anthropic.toml`, `configs/suites/llm-anthropic.toml`), but it costs money. Sign in with `ant auth login` or set `ANTHROPIC_API_KEY`, then raise `BUGHUNT_BUDGET_USD` in `.env`. It defaults to 0, which refuses every paid run. Before anything paid, the CLI prints an estimate and asks for confirmation. Each run also has its own dollar cap.

## Cost of a full run

These are estimates from `bughunt estimate`: a rough 12 steps per case, with no prompt caching assumed.

| What | Case runs | Estimated cost |
|---|---|---|
| Offline baseline grid | 175 | $0 |
| Free LLM grid (Ollama) | 280 | $0 (your own hardware) |
| One pass with Claude Haiku 5.5 | 35 | about $0.36 |
| Full Claude grid (Haiku 5.5, with Sonnet 5.5 as the larger model) | 280 | about $9.64, of which $7.22 is the Sonnet row |

## Layout

```
bench/cases/     the 35 cases (patches + ground truth)
targets/         the two repos under review, with their own tests
src/bughunt/     agent, tools, sandbox, model adapters, scoring, runner, CLI
prompts/         system prompt versions
configs/         run configs, ablation suites, prices
results/         raw results: one JSON and one JSONL trace per case
reports/         generated tables and charts
notebooks/       results and error analysis
ui/              Streamlit viewer
tests/           harness unit tests (run in CI)
```

## What I'd try next

- Run the free LLM grid and put the numbers in METRICS.md.
- Add a verifier step: before a finding is accepted, ask the model for the input that triggers the bug, and measure what that does to false alarms.
- Review a diff instead of a whole repo, which is closer to how code review actually works.
- Grade the explanations with an LLM judge, checked against findings I label by hand.
- Add more cases, written by other people. With 30 bugs, one case moves recall by more than 3 points.
- Use real bugs: revert bug-fix commits from open-source projects, the way SWE-bench builds its tasks.

## How this was built

I built this with help from an AI coding assistant (Claude). Every number in this README and in METRICS.md comes from a command that was actually run, and METRICS.md lists the command and the date.

## License

MIT, see [LICENSE](LICENSE).
