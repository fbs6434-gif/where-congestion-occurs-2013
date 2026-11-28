#!/usr/bin/env python3
"""Plot RC and panel-aware TIS trends from output/corrected_tis/monthly_corrected.csv."""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(BASE_DIR, "output", "corrected_tis", "monthly_corrected.csv")
OUT = os.path.join(BASE_DIR, "output", "corrected_tis", "figures")
os.makedirs(OUT, exist_ok=True)

COLORS = {"cable": "#c0392b", "dsl": "#2980b9", "fiber": "#27ae60"}
MARKERS = {"cable": "o", "dsl": "s", "fiber": "^"}
LABELS = {"cable": "Cable", "dsl": "DSL", "fiber": "Fiber"}

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.dpi": 150,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})


def load():
    df = pd.read_csv(CSV)
    df = df[df["technology"].isin(["cable", "dsl", "fiber", "overall"])].copy()
    return df


def tech_series(df, tech, metric):
    sub = df[df["technology"] == tech].sort_values("data_year")
    return sub["data_year"].to_numpy(), sub[metric].to_numpy()


def plot_by_tech(df, metric, ylabel, title, fname, legacy=False):
    fig, ax = plt.subplots(figsize=(8, 5))
    for tech in ("cable", "dsl", "fiber"):
        x, y = tech_series(df, tech, metric)
        ax.plot(x, y, color=COLORS[tech], marker=MARKERS[tech], lw=2.2, ms=7,
                label=LABELS[tech], zorder=5)
        if legacy:
            lx, ly = tech_series(df, tech, "tis_fixed_pct")
            ax.plot(lx, ly, color=COLORS[tech], lw=1.2, ls="--", alpha=0.55,
                    marker=MARKERS[tech], ms=4, zorder=3)
    if legacy:
        ax.plot([], [], color="#7f8c8d", lw=1.2, ls="--", label="Legacy fixed panel")
    ax.axvline(2017.5, color="#7f8c8d", lw=1, ls=":")
    ax.text(2017.6, ax.get_ylim()[1] * 0.08, "FCC panel\nchanges",
            fontsize=7.5, color="#555", va="bottom")
    ax.set_xlabel("Year")
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontweight="bold")
    ax.set_xticks(sorted(df["data_year"].unique()))
    ax.grid(True, alpha=0.25)
    ax.legend(frameon=False, fontsize=7, ncol=2)
    fig.savefig(os.path.join(OUT, fname))
    plt.close(fig)
    print("wrote", fname)


def plot_overall(df):
    fig, ax = plt.subplots(figsize=(8, 5))
    x, rc = tech_series(df, "overall", "rc_pct")
    _, tis = tech_series(df, "overall", "tis_pct")
    _, fixed = tech_series(df, "overall", "tis_fixed_pct")
    ax.plot(x, rc, color="#c0392b", marker="o", lw=2.5, ms=7, label="RC% (unchanged)")
    ax.plot(x, tis, color="#8e44ad", marker="s", lw=2.5, ms=7,
            label="TIS% (panel-aware)")
    ax.plot(x, fixed, color="#8e44ad", marker="s", lw=1.3, ls="--", ms=4,
            alpha=0.55, label="TIS% (legacy fixed panel)")
    ax.axvline(2017.5, color="#7f8c8d", lw=1, ls=":")
    ax.set_xlabel("Year")
    ax.set_ylabel("Share of units (%)")
    ax.set_title("Overall RC and TIS, 2011–2023", fontweight="bold")
    ax.set_xticks(sorted(df["data_year"].unique()))
    ax.grid(True, alpha=0.25)
    ax.legend(frameon=False, fontsize=8)
    fig.savefig(os.path.join(OUT, "corrected_overall_trend.png"))
    plt.close(fig)
    print("wrote corrected_overall_trend.png")


def plot_combined(df):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), sharex=True)
    for tech in ("cable", "dsl", "fiber"):
        x, y = tech_series(df, tech, "rc_pct")
        axes[0].plot(x, y, color=COLORS[tech], marker=MARKERS[tech], lw=2.2,
                     ms=6, label=LABELS[tech])
        x, y = tech_series(df, tech, "tis_pct")
        axes[1].plot(x, y, color=COLORS[tech], marker=MARKERS[tech], lw=2.2,
                     ms=6, label=LABELS[tech])
        x, y = tech_series(df, tech, "tis_fixed_pct")
        axes[1].plot(x, y, color=COLORS[tech], lw=1.1, ls="--", alpha=0.5)
    for ax, title in zip(axes, ("(a) Recurrent congestion (RC)",
                                "(b) Tight initial segment (TIS)")):
        ax.axvline(2017.5, color="#7f8c8d", lw=1, ls=":")
        ax.set_title(title, fontweight="bold")
        ax.set_xlabel("Year")
        ax.set_xticks(sorted(df["data_year"].unique()))
        ax.grid(True, alpha=0.25)
        ax.legend(frameon=False, fontsize=8)
    axes[0].set_ylabel("RC (%)")
    axes[1].set_ylabel("TIS (% evaluable units)")
    axes[1].text(0.02, 0.96, "solid = panel-aware; dashed = legacy fixed panel",
                 transform=axes[1].transAxes, fontsize=7.5, va="top", color="#555")
    fig.suptitle("Congestion prevalence across FCC measurement years", fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "corrected_RC_TIS_by_tech.png"))
    plt.close(fig)
    print("wrote corrected_RC_TIS_by_tech.png")


def main():
    df = load()
    plot_by_tech(df, "rc_pct", "RC (%)",
                 "Recurrent Congestion (RC) Prevalence by Technology",
                 "corrected_RC_by_tech.png")
    plot_by_tech(df, "tis_pct", "TIS (% evaluable units)",
                 "Panel-aware Tight Initial Segment (TIS) Prevalence",
                 "corrected_TIS_by_tech.png", legacy=True)
    plot_overall(df)
    plot_combined(df)
    df.to_csv(os.path.join(BASE_DIR, "output", "corrected_tis", "corrected_tis_by_tech.csv"),
              index=False)


if __name__ == "__main__":
    main()
