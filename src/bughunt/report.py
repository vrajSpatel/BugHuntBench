"""Turn results/ into tables and charts.

Writes reports/RESULTS.md, reports/runs.csv, reports/cases.csv, an
interactive reports/charts.html (Plotly) and static PNGs under
reports/figures/ for the README (GitHub doesn't render Plotly).
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .cases import Case, load_cases
from .paths import REPORTS_DIR, RESULTS_DIR
from .scoring import normalize_path, overlaps


def load_summaries(results_dir: Path = RESULTS_DIR) -> pd.DataFrame:
    rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(results_dir.glob("**/repeat-*/summary.json"))]
    return pd.DataFrame(rows)


def load_case_results(results_dir: Path = RESULTS_DIR) -> pd.DataFrame:
    rows = []
    for path in sorted(results_dir.glob("**/repeat-*/cases/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        usage = data.get("usage", {})
        score = data.get("score", {})
        rows.append(
            {
                "run": path.parents[2].relative_to(results_dir).as_posix(),
                "repeat": data["repeat"],
                "case_id": data["case_id"],
                "repo": data["repo"],
                "bug_type": data["bug_type"],
                "is_clean": data["is_clean"],
                "caught_by_tests": data["caught_by_tests"],
                "caught": score.get("caught", False),
                "tp": score.get("tp", 0),
                "fp": score.get("fp", 0),
                "too_broad": score.get("too_broad", 0),
                "n_findings": score.get("n_findings", len(data.get("findings", []))),
                "input_tokens": usage.get("input_tokens", 0) + usage.get("cache_read_tokens", 0) + usage.get("cache_write_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "dollars": data.get("dollars"),
                "seconds": data["seconds"],
                "steps": data["steps"],
                "stop_reason": data["stop_reason"],
                "error": data.get("error"),
                "findings": data.get("findings", []),
            }
        )
    return pd.DataFrame(rows)


def run_table(summaries: pd.DataFrame) -> pd.DataFrame:
    """One row per run; metrics averaged over repeats (recall also gets a std)."""
    if summaries.empty:
        return summaries
    grouped = summaries.groupby("run", sort=False)
    table = pd.DataFrame(
        {
            "model": grouped["model"].first(),
            "prompt": grouped["prompt"].first(),
            "tools": grouped["tools"].first().map(lambda t: "+tests" if "run_tests" in t else "no tests"),
            "max_steps": grouped["max_steps"].first(),
            "repeats": grouped.size(),
            "bug_cases": grouped["bug_cases"].first(),
            "clean_cases": grouped["clean_cases"].first(),
            "recall": grouped["recall"].mean(),
            "recall_std": grouped["recall"].std(ddof=1).fillna(0.0),
            "caught": grouped["caught"].mean(),
            "precision": grouped["precision"].mean(),
            "false_findings": grouped["false_findings"].mean(),
            "clean_flagged": grouped["clean_flagged"].mean(),
            "false_alarm_rate": grouped["false_alarm_rate"].mean(),
            "recall_tests_catch": grouped["recall_tests_catch"].mean(),
            "recall_tests_miss": grouped["recall_tests_miss"].mean(),
            "tokens_per_case": grouped["mean_input_tokens"].mean() + grouped["mean_output_tokens"].mean(),
            "dollars_per_case": grouped["mean_dollars"].mean(),
            "seconds_per_case": grouped["mean_seconds"].mean(),
            "steps_per_case": grouped["mean_steps"].mean(),
        }
    )
    return table.reset_index()


def type_table(case_results: pd.DataFrame) -> pd.DataFrame:
    bugs = case_results[~case_results["is_clean"]]
    if bugs.empty:
        return pd.DataFrame()
    return bugs.pivot_table(index="bug_type", columns="run", values="caught", aggfunc="mean").sort_index()


def miss_reason(case: Case, findings: list[dict], max_span: int = 15, tolerance: int = 1) -> str:
    if not findings:
        return "no report"
    in_file = [f for f in findings if normalize_path(f["file"]) == case.file]
    if not in_file:
        return "wrong file"
    if any(overlaps(f["start_line"], f["end_line"], case.lines, tolerance) for f in in_file):
        return "too broad"
    return "right file, wrong lines"


def miss_table(case_results: pd.DataFrame, cases: list[Case] | None = None) -> pd.DataFrame:
    by_id = {c.id: c for c in (cases or load_cases())}
    missed = case_results[(~case_results["is_clean"]) & (~case_results["caught"])].copy()
    if missed.empty:
        return pd.DataFrame()
    missed["reason"] = [miss_reason(by_id[cid], f) for cid, f in zip(missed["case_id"], missed["findings"], strict=True)]
    counts = missed.pivot_table(index="reason", columns="run", values="case_id", aggfunc="count", fill_value=0)
    # Per-repeat average, so a run with 3 repeats isn't counted three times.
    repeats = case_results.groupby("run")["repeat"].nunique()
    return counts / repeats[counts.columns]


# --- formatting -----------------------------------------------------------------


def pct(value) -> str:
    return "n/a" if value is None or pd.isna(value) else f"{value * 100:.0f}%"


def num(value, digits: int = 1) -> str:
    return "n/a" if value is None or pd.isna(value) else f"{value:,.{digits}f}"


def count(value) -> str:
    """Whole numbers stay whole; averages over repeats get one decimal."""
    if value is None or pd.isna(value):
        return "n/a"
    return str(int(round(value))) if abs(value - round(value)) < 1e-9 else f"{value:.1f}"


def money(value) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return "$0" if value == 0 else f"${value:.4f}"


def markdown(rows: list[list[str]], header: list[str]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def headline_markdown(table: pd.DataFrame) -> str:
    header = ["Run", "Model", "Prompt", "Tools", "Steps", "Repeats", "Caught", "Recall", "Precision",
              "Clean flagged", "Wrong findings", "Tokens/case", "$/case", "s/case"]
    rows = []
    for r in table.itertuples():
        recall = pct(r.recall) + (f" ± {r.recall_std * 100:.0f}" if r.repeats > 1 else "")
        rows.append([r.run, r.model, r.prompt, r.tools, r.max_steps, r.repeats, f"{count(r.caught)}/{r.bug_cases}",
                     recall, pct(r.precision), f"{count(r.clean_flagged)}/{r.clean_cases}", count(r.false_findings),
                     num(r.tokens_per_case, 0), money(r.dollars_per_case), num(r.seconds_per_case, 2)])
    return markdown(rows, header)


def frame_markdown(df: pd.DataFrame, fmt=pct) -> str:
    header = [df.index.name or ""] + [str(c) for c in df.columns]
    rows = [[idx] + [fmt(v) for v in row] for idx, row in zip(df.index, df.to_numpy(), strict=True)]
    return markdown(rows, header)


# --- charts ---------------------------------------------------------------------


def _plotly_charts(table: pd.DataFrame, types: pd.DataFrame, path: Path) -> None:
    import plotly.express as px
    import plotly.graph_objects as go

    long = table.melt(id_vars="run", value_vars=["recall", "precision", "false_alarm_rate"], var_name="metric")
    bars = px.bar(long, x="run", y="value", color="metric", barmode="group", title="Recall, precision, false alarms by run")
    bars.update_yaxes(tickformat=".0%", range=[0, 1])
    figures = [bars]
    if not types.empty:
        heat = go.Figure(go.Heatmap(z=types.values, x=list(types.columns), y=list(types.index),
                                    colorscale="Blues", zmin=0, zmax=1, text=types.map(pct).values,
                                    texttemplate="%{text}"))
        heat.update_layout(title="Recall by bug type")
        figures.append(heat)
    priced = table.dropna(subset=["dollars_per_case"])
    if not priced.empty:
        scatter = px.scatter(priced, x="dollars_per_case", y="recall", text="run", title="Cost vs recall")
        scatter.update_yaxes(tickformat=".0%")
        figures.append(scatter)
    html = "\n".join(f.to_html(full_html=False, include_plotlyjs="cdn" if i == 0 else False) for i, f in enumerate(figures))
    path.write_text(f"<html><head><meta charset='utf-8'><title>BugHunt Bench results</title></head><body>{html}</body></html>",
                    encoding="utf-8")


def _static_charts(table: pd.DataFrame, types: pd.DataFrame, out_dir: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []

    fig, ax = plt.subplots(figsize=(8, 0.6 * len(table) + 1.5))
    y = range(len(table))
    ax.barh([i - 0.19 for i in y], table["recall"], height=0.36, xerr=table["recall_std"], color="#4C72B0", label="recall")
    ax.barh([i + 0.19 for i in y], table["precision"].fillna(0), height=0.36, color="#DD8452", label="precision")
    ax.set_yticks(list(y), table["run"])
    ax.set_xlim(0, 1)
    ax.invert_yaxis()
    ax.set_xlabel("share")
    ax.legend(loc="lower right")
    ax.set_title("Recall and precision per run (30 bugs, 5 clean cases)")
    fig.tight_layout()
    paths.append(out_dir / "recall_by_run.png")
    fig.savefig(paths[-1], dpi=120)
    plt.close(fig)

    if not types.empty:
        fig, ax = plt.subplots(figsize=(1.6 * len(types.columns) + 3, 0.45 * len(types) + 1.5))
        im = ax.imshow(types.values.astype(float), cmap="Blues", vmin=0, vmax=1, aspect="auto")
        ax.set_xticks(range(len(types.columns)), types.columns, rotation=30, ha="right")
        ax.set_yticks(range(len(types.index)), types.index)
        for (i, j), v in pd.DataFrame(types.values).stack().items():
            ax.text(j, i, pct(v), ha="center", va="center", color="white" if v > 0.6 else "black", fontsize=8)
        fig.colorbar(im, ax=ax, fraction=0.03)
        ax.set_title("Recall by bug type")
        fig.tight_layout()
        paths.append(out_dir / "recall_by_type.png")
        fig.savefig(paths[-1], dpi=120)
        plt.close(fig)
    return paths


def write_report(results_dir: Path = RESULTS_DIR, out_dir: Path = REPORTS_DIR) -> list[Path]:
    summaries = load_summaries(results_dir)
    if summaries.empty:
        raise FileNotFoundError(f"no summaries under {results_dir}; run `bughunt eval` first")
    case_results = load_case_results(results_dir)
    table = run_table(summaries)
    types = type_table(case_results)
    misses = miss_table(case_results)

    out_dir.mkdir(parents=True, exist_ok=True)
    written = [out_dir / "runs.csv", out_dir / "cases.csv", out_dir / "RESULTS.md", out_dir / "charts.html"]
    table.to_csv(written[0], index=False)
    case_results.drop(columns=["findings"]).to_csv(written[1], index=False)

    split_rows = [[r.run, pct(r.recall_tests_catch), pct(r.recall_tests_miss)] for r in table.itertuples()]
    bugs = case_results[~case_results["is_clean"]].drop_duplicates("case_id")
    n_catch = int(bugs["caught_by_tests"].sum())
    n_miss = len(bugs) - n_catch
    sections = [
        "# Results",
        "Generated by `bughunt report` from the files under `results/`. Do not edit by hand.",
        "## All runs",
        headline_markdown(table),
        "Recall = planted bugs found (right file, overlapping lines). Precision = correct findings / all findings. "
        "Clean flagged = clean cases (no bug) where the agent reported something. "
        "Metrics are means over repeats; ± is the standard deviation of recall across repeats.",
        "## Bugs the tests catch vs bugs they miss",
        markdown(split_rows, ["Run", f"Recall: tests catch it ({n_catch})", f"Recall: tests miss it ({n_miss})"]),
        "## Recall by bug type",
        frame_markdown(types) if not types.empty else "_no bug cases_",
        "## Why bugs were missed",
        "Missed bug cases per repeat, by what the agent reported instead.",
        frame_markdown(misses, fmt=count) if not misses.empty else "_nothing missed_",
    ]
    written[2].write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    _plotly_charts(table, types, written[3])
    written += _static_charts(table, types, out_dir / "figures")
    return written
