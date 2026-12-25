# Interview notes

Design decisions, roughly in the order I made them. For each: what I chose, what else I looked at, and why.

## The benchmark

### Writing my own target repos

Both targets (`targets/inventory`, `targets/pricing`) are a few hundred lines I wrote for this. Real open-source repos were the obvious alternative, but popular code is likely in the models' training data, and I needed control over the tests so I could decide which bugs the suite catches and which it misses. Small repos also fit in a model's context, so a miss is about reasoning and not about the agent failing to find the file.

### Bugs as find/replace patches, checked by a command

Each case is a `find`/`replace` pair in TOML with the planted line range written next to it. I looked at mutation tools (mutmut-style AST operators), but they produce lots of trivial or equivalent mutants and none of the realistic ones on my list, such as a missing `await` or a race on a counter. `bughunt bench verify` applies every patch to a fresh copy, checks it matches exactly once, and runs the tests to confirm the `caught_by_tests` label, so the catalog can't drift away from the code.

### Mixing caught and uncaught bugs

14 of the 30 bugs break an existing test and 16 don't. A benchmark where every bug fails a test mostly measures whether the agent can read a stack trace. The uncaught half (timezones, races, defaults that contradict the docs, untested edges) is where reading the code has to do the work.

### Clean cases

Five cases have no bug: three are the untouched repos and two apply a refactor that keeps behavior the same. Without them precision has no denominator for "should have said nothing", and an agent that always reports something would look fine.

### Pinning `TZ=UTC` in the sandbox

Tests need to give the same answer on my laptop, in Docker and in CI. The side effect is that timezone bugs never fail a test, which matches what happens on most CI machines. The catalog labels those cases `caught_by_tests = false` instead of pretending otherwise.

## The agent

### No agent framework

The loop in `agent.py` is about 130 lines: send messages and tool specs, run whatever tools come back, append the results, stop on a report or a limit. With a framework I'd spend interview time explaining the framework. This way every step, and every token count, is visible in code I wrote.

### A thin provider wrapper

`ChatModel.complete(system, messages, tools)` returns a `ModelTurn` with text, tool calls and usage. There are two adapters: Anthropic's SDK, and one OpenAI-compatible adapter that covers OpenAI, Ollama, Gemini, Groq and OpenRouter by changing `base_url`. Both use native tool calling. One detail that matters for Anthropic: the assistant's raw content blocks are replayed unchanged on the next turn, because thinking blocks have to come back exactly as they were sent.

### Read-only tools with hard caps

Five tools, no shell. Paths are resolved and refused if they leave the repo copy, reads are capped at 250 lines, results at 12,000 characters, findings at 5 per review. The caps keep a confused agent from burning tokens, and the missing shell keeps the comparison about reviewing instead of exploring the filesystem.

### Docker sandbox, with a local fallback

`run_tests` runs in a container with `--network none`, a read-only bind mount, `--cap-drop ALL`, memory, CPU and PID limits, and a timeout. My laptop doesn't have Docker, so there is also a local mode: a subprocess on a throwaway copy with API keys stripped from the environment and the same timeout. CI exercises the Docker path; results record which sandbox produced them.

### Stop conditions

The agent stops when it reports (configurable), at the step limit, at a total token budget (400k by default) or after 15 minutes. A model error ends the case with `stop_reason = "error"` instead of crashing the run, and the error goes into the results. I'd rather see one failed case in the table than lose a whole run.

### Versioned prompts

`v1` is two sentences. `v2` adds a workflow (look around, run the tests, read the suspicious code, report the smallest range) and says most reviews contain at most one bug, sometimes none. `v3` adds a checklist of common bug classes and asks the model not to report below 0.5 confidence. They're plain files, so a prompt change shows up in a diff and gets its own row in the ablation.

## Scoring

### Right file and overlapping lines

A finding counts when the file matches and its range overlaps the planted range, with one line of slack for off-by-one reporting. I considered exact line matches, but the "right" line of a bug is often fuzzy (the condition or the line it guards?), and an LLM judge would add cost and its own noise.

### Rules against gaming

Ranges longer than 15 lines don't count, so "the whole function" isn't a catch. Matching is one-to-one: a second report of the same bug is a duplicate, which adds nothing to recall and isn't counted against precision. Any finding on a clean case is a false alarm.

### Location only, for now

The score ignores whether the explanation is right. For these small, single-bug cases the location is a decent proxy, but it would miss a correct line with a wrong reason. Grading explanations is the first thing I'd add (see question 10).

## Cost and reproducibility

### A free path for everything

The default configs use Ollama (local) or Gemini's free tier, and there is an offline baseline that needs no model at all. The Claude configs work, but `BUGHUNT_BUDGET_USD` defaults to 0, so a paid run is refused until I raise it on purpose.

### Estimate, confirm, cap

Before an eval the CLI prints a token and dollar estimate (from past runs of the same config when there are any, otherwise a rough per-step guess) and asks for confirmation. During the run, `eval.max_dollars` stops it once actual spend passes the cap, and a ledger in `.cache/spend.json` enforces the project-wide budget across runs. Models missing from `configs/pricing.toml` are refused unless I pass `--allow-unpriced`, so a typo in a model name can't run unmetered.

### A response cache that still allows variance

Responses are cached by a hash of the model, system prompt, messages, tools and the repeat index. Including the repeat index matters: without it, repeat 2 would replay repeat 1 from the cache and the run-to-run spread would always be zero. Re-running a finished config costs nothing.

### No server-side fallbacks or routing

Some APIs can retry a refused request on a different model. I left that off because a single run could then mix two models, and the model comparison would quietly stop being one.

### Where the variance comes from

Local and Gemini configs use temperature 0.2 so the three repeats differ a little. Current Claude models reject non-default sampling parameters, so the Anthropic adapter doesn't send them and the spread there is the model's own.

### Results as plain files

One JSON per case, one JSONL trace per case, a `summary.json` per repeat that records the exact command and the date. Runs resume where they stopped, and every number in METRICS.md traces back to a file and a command.

## The offline baseline

### Why it exists

`heuristic/tests+lint` drives the same loop and tools as an LLM: it runs the tests, reads every source file, maps a failure back to a source line (stack frame first, then matching the failing test's name to function names), and otherwise runs four lint rules modeled on bandit and eslint checks. It tests the harness end to end for $0 and gives the LLM runs a floor to beat.

### Its bias

I wrote both the bugs and the baseline, so it isn't a neutral opponent. I kept the lint rules generic and left the noisy one alone (it flags a whitelisted f-string in every inventory case). But I did adjust the name-matching rules once, after seeing it miss inv-15, so treat its tests-only recall as slightly optimistic.

## How LangGraph would change this

The loop would become a graph: a model node, a tool node (LangGraph ships a `ToolNode`), and a conditional edge that checks the stop rules, with the conversation in a typed state object. In return I'd get checkpointing, which means resuming a half-finished review or replaying it from any step, plus streaming and human-in-the-loop interrupts. What I'd give up is direct control over the provider message format (the Anthropic raw-block replay above), exact per-step token logging in my own format, and a smaller dependency tree. With one agent and five tools the graph is a single cycle, so it would mostly add structure. I'd reach for it if the reviewer split into roles, for example a planner, a reviewer and a verifier that re-checks each finding before it's reported, or if reviews ran long enough that resuming from a checkpoint paid off.

## Ten questions I'd expect

**1. How do you know the benchmark measures what you want?**
The ground truth exists by construction: each bug is a patch with a known file and line range, and `bench verify` confirms every patch applies and every test label is true. The cases mix bugs the tests catch with bugs they don't, plus clean cases, so recall, precision and false alarms each have something to measure. The weak spot is scale. 35 cases from one author means each case moves recall by over 3 points.

**2. Why report recall, precision and false-alarm rate separately?**
They fail in different ways. An agent that reports five findings per case gets high recall and useless precision, and one that never reports gets perfect precision on the clean cases. For a code reviewer, false alarms are what make people stop reading the comments, so they get their own number.

**3. How do you stop an agent from gaming the scorer?**
Ranges over 15 lines don't count, only one finding per case can be correct, there's a cap of five findings, and clean cases punish reporting for the sake of it. The agent never sees the scoring rules or which file was patched.

**4. LLM outputs are non-deterministic. How do you deal with that?**
The main config runs three times and the report shows the mean and standard deviation of recall. The cache key includes the repeat index so repeats are real samples. Any ablation difference smaller than that spread gets reported as "no clear difference".

**5. What about data contamination?**
The target code was written for this project and never published before it, so a model can't have memorized these bugs. That's the main reason I didn't use well-known open-source repos.

**6. Does letting the agent run tests help?**
For the offline baseline, adding `run_tests` takes recall from 20% (lint only) to 50%, and every bug it gains is one the tests break. For an LLM the question is more interesting, because it can read code without tests. The ablation `no-tests` in both LLM suites measures exactly that, on the same 35 cases.

**7. How do you keep cost under control?**
An estimate and a confirmation before any paid run, a per-run dollar cap, a project-wide budget that defaults to zero, a response cache so re-runs are free, prompt caching on Anthropic, a step limit, a token budget, and caps on every tool result. The free configs (Ollama, Gemini) cost nothing.

**8. Which bugs are hardest, and why?**
The ones that leave nothing to observe. The tests run in UTC, so timezone bugs pass. The tests call things one at a time, so races don't show. A wrong default is consistent with the rest of the code, and only the README or a comment says it's wrong. And some bugs sit on an edge no test covers, like reserving exactly the remaining stock. In the baseline, 11 bugs fall into these four groups and none of them were caught.

**9. How would you scale this to real code?**
Take real bug-fix commits from open-source history and revert the fix, the way SWE-bench builds its tasks. Give the agent the diff under review instead of the whole repo. Use larger sandboxes per language. The harness wouldn't change much: cases would still be patches with ground-truth ranges.

**10. How would you grade the explanation, and not just the location?**
Add an LLM judge with a short rubric (does the explanation name the actual fault and its runtime effect?), and check it against a few dozen findings I label by hand before trusting it. The judge would score only findings that already match on location, which keeps it cheap and keeps the location score as the main metric.
