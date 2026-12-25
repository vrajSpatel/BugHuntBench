"""Small viewer for eval results: pick a run and a case, see what the agent did.

    pip install -e ".[ui]"
    streamlit run ui/app.py
"""

from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

from bughunt.cases import load_cases
from bughunt.injector import case_diff
from bughunt.paths import RESULTS_DIR
from bughunt.trace import read_trace

LABELS = {
    "tp": "correct",
    "fp": "wrong",
    "duplicate": "duplicate",
    "too_broad": "too broad",
    "ignored": "ignored (low confidence)",
}


def find_runs(results_dir: Path) -> list[str]:
    runs = {p.parent.relative_to(results_dir).as_posix() for p in results_dir.glob("**/repeat-*")}
    return sorted(runs)


@st.cache_data
def cached_cases():
    return {c.id: c for c in load_cases()}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def verdict(case, score: dict) -> str:
    if case.is_clean:
        return "clean case, nothing reported" if not score.get("n_findings") else "false alarm on a clean case"
    return "caught" if score.get("caught") else "missed"


def show_finding(finding: dict, label: str) -> None:
    where = f"`{finding['file']}:{finding['start_line']}-{finding['end_line']}`"
    st.markdown(f"**{LABELS.get(label, label or 'unscored')}**, {where}, confidence {finding.get('confidence', 0):.2f}")
    st.caption(finding.get("explanation", ""))


def show_event(event: dict) -> None:
    if event["type"] == "model":
        calls = ", ".join(c["name"] for c in event.get("tool_calls", [])) or "no tool call"
        tokens = event.get("input_tokens", 0) + event.get("cache_read_tokens", 0)
        meta = f"{tokens:,} in / {event.get('output_tokens', 0):,} out"
        if event.get("cached_response"):
            meta += ", from cache"
        with st.expander(f"step {event['step']}: model asks for {calls} ({meta})"):
            if event.get("text"):
                st.markdown(event["text"])
            st.json(event.get("tool_calls", []), expanded=False)
    elif event["type"] == "tool":
        flag = " (error)" if event.get("is_error") else ""
        args = ", ".join(f"{k}={v!r}" for k, v in event.get("arguments", {}).items())
        with st.expander(f"step {event['step']}: {event['tool']}({args[:80]}){flag}"):
            st.code(event.get("result", ""), language=None)
    else:
        st.caption(json.dumps(event))


def main() -> None:
    st.set_page_config(page_title="BugHunt Bench", layout="wide")
    st.title("BugHunt Bench results")

    runs = find_runs(RESULTS_DIR)
    if not runs:
        st.info(f"No results under `{RESULTS_DIR}` yet. Run `bughunt ablate configs/suites/baseline.toml` first.")
        return

    run = st.sidebar.selectbox("Run", runs)
    run_dir = RESULTS_DIR / run
    repeats = sorted(p.name for p in run_dir.glob("repeat-*"))
    repeat = st.sidebar.selectbox("Repeat", repeats)
    repeat_dir = run_dir / repeat

    summary_path = repeat_dir / "summary.json"
    if summary_path.exists():
        s = load_json(summary_path)
        cols = st.columns(5)
        cols[0].metric("Recall", f"{s['recall']:.0%}", help=f"{s['caught']} of {s['bug_cases']} planted bugs")
        cols[1].metric("Precision", "n/a" if s["precision"] is None else f"{s['precision']:.0%}")
        cols[2].metric("Clean flagged", f"{s['clean_flagged']} / {s['clean_cases']}")
        cols[3].metric("$ per case", f"${s['mean_dollars']:.4f}")
        cols[4].metric("Seconds per case", f"{s['mean_seconds']:.1f}")
        st.caption(f"{s.get('model')} · prompt {s.get('prompt')} · tools: {', '.join(s.get('tools', []))} · "
                   f"{s.get('date')} · `{s.get('command')}`")

    cases = cached_cases()
    case_files = sorted((repeat_dir / "cases").glob("*.json"))
    if not case_files:
        st.warning("This repeat has no case results.")
        return
    results = {p.stem: load_json(p) for p in case_files}

    def label(cid: str) -> str:
        return f"{cid}: {verdict(cases[cid], results[cid].get('score', {}))}" if cid in cases else cid

    case_id = st.sidebar.selectbox("Case", list(results), format_func=label)
    result = results[case_id]
    case = cases.get(case_id)

    left, right = st.columns([2, 3])
    with left:
        st.subheader(case_id)
        if case:
            st.markdown(f"**Verdict:** {verdict(case, result.get('score', {}))}")
            if case.is_clean:
                st.markdown("No bug planted.")
            else:
                st.markdown(f"**Bug type:** {case.bug_type}  \n**Planted at:** `{case.file}:{case.lines[0]}-{case.lines[1]}`  \n"
                            f"**Do the tests fail?** {'yes' if case.caught_by_tests else 'no'}")
                st.markdown(case.description)
        st.markdown(f"Stopped: `{result.get('stop_reason')}` after {result.get('steps')} steps, "
                    f"{result.get('seconds', 0):.1f}s")
        if result.get("error"):
            st.error(result["error"])

        st.markdown("#### Findings")
        findings = result.get("findings", [])
        labels = result.get("score", {}).get("labels", [""] * len(findings))
        if not findings:
            st.caption("The agent reported nothing.")
        for finding, lab in zip(findings, labels, strict=False):
            show_finding(finding, lab)

        if case and case.patch:
            st.markdown("#### Planted change" if not case.is_clean else "#### Change applied (no bug)")
            st.code(case_diff(case), language="diff")

    with right:
        st.markdown("#### Step log")
        trace_path = repeat_dir / "traces" / f"{case_id}.jsonl"
        if not trace_path.exists():
            st.caption("No trace for this case.")
        else:
            for event in read_trace(trace_path):
                show_event(event)
        if result.get("final_text"):
            st.markdown("#### Final message")
            st.markdown(result["final_text"])


main()
