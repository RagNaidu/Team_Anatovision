"""Chart for docs/BENCHMARK_BASELINES.md from eval/accuracy/baselines/*.json. Needs matplotlib (not a project dependency):
  python3 -m venv ~/anatovision_chart_venv && ~/anatovision_chart_venv/bin/pip install matplotlib
  ~/anatovision_chart_venv/bin/python scripts/accuracy/baselines_chart.py"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "eval" / "accuracy" / "baselines"
m, c = json.loads((D / "metrics.json").read_text()), json.loads((D / "catch_metrics.json").read_text())
BLUE, ORANGE, INK, MUTED = "#257de0", "#f47230", "#191919", "#666666"


def bars(ax, groups, series, title):
    w, n = 0.36, len(series)
    for si, (label, color, key) in enumerate(series):
        xs, ys, lo, hi = [], [], [], []
        for gi, g in enumerate(groups):
            r = key(g)
            x = gi + (si - (n - 1) / 2) * (w + 0.03)
            ax.bar(x, 100 * r["p"], w, color=color, label=label, linewidth=0) if gi == 0 else ax.bar(x, 100 * r["p"], w, color=color, linewidth=0)
            ax.errorbar(x, 100 * r["p"], yerr=[[max(0, 100 * (r["p"] - r["lo"]))], [max(0, 100 * (r["hi"] - r["p"]))]], color=INK, capsize=3, lw=1)
            ax.text(x, min(100 * r["hi"] + 2.5, 108), f"{100 * r['p']:.0f}%", ha="center", va="bottom", fontsize=10, color=INK)
    ax.set_xticks(range(len(groups)))
    ax.set_ylim(0, 115)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_yticklabels([f"{t}%" for t in (0, 25, 50, 75, 100)], color=MUTED)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="y", color="#e6e6e6", lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    ax.set_title(title, loc="left", fontsize=12, color=INK, pad=12)
    ax.legend(frameon=False, fontsize=9, loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=1)


fig, (a1, a2) = plt.subplots(1, 2, figsize=(12.5, 6.0), gridspec_kw={"width_ratios": [3, 2]})
names = ["A  Gemma alone\n(no retrieval)", "B  Retrieval + answer\n(no grader)", "C  Full AnatoVision\n(retrieval + grader)"]
bars(a1, ["A", "B", "C"], [("Correct vs. reference (58 answerable questions)", BLUE, lambda g: m[g]["answerable"]["correct"]),
                           ("Answered a not-covered question, no source (20)", ORANGE, lambda g: m[g]["not_covered"]["ungrounded_answer"])],
     "Same model, three systems")
a1.set_xticklabels(names, fontsize=10, color=INK)
bars(a2, ["x"], [("Planted errors flagged (30)", BLUE, lambda g: c["planted"]["flagged"]), ("Clean answers wrongly flagged (30)", ORANGE, lambda g: c["clean"]["wrongly_flagged"])],
     "Grader catch rate")
a2.set_xlim(-1.1, 1.1)
a2.set_xticklabels(["Grader on 30 answers + 30 copies\nwith one swapped structure"], fontsize=10, color=INK)
fig.text(0.01, 0.01, "Bars: share of items; whiskers: 95% Wilson interval. Higher is better for blue, lower is better for orange.", fontsize=8.5, color=MUTED)
fig.tight_layout(rect=(0, 0.04, 1, 1))
out = ROOT / "docs" / "benchmark_baselines.png"
fig.savefig(out, dpi=160, facecolor="white")
print(out)
