import os
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "output", "tables", "monthly_panel_raw_validated.csv")
OUT = os.path.join(BASE, "paper", "figures", "fig_rc_raw_scatter_validated_line.png")

plt.rcParams.update({
    "font.family": "serif",
    "font.size": 10,
    "axes.titlesize": 12,
    "axes.labelsize": 11,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "legend.fontsize": 9,
    "figure.dpi": 150,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})

RAW = "#E24A33"
VALID = "#348ABD"


def main():
    df = pd.read_csv(SRC)
    df = df[(df["technology"] == "overall") & (df["n_units"] > 0)].copy()
    df["rc_pct"] = 100.0 * df["rc"] / df["n_units"]
    df["t"] = df["data_year"] + (df["data_month"] - 1) / 12.0

    raw = df[df["dataset"] == "raw"].sort_values("t")
    val = df[df["dataset"] == "validated"].sort_values("t")

    fig, ax = plt.subplots(figsize=(9, 4.6))
    ax.scatter(raw["t"], raw["rc_pct"], s=22, color=RAW, alpha=0.55,
               edgecolors="none", label="Raw fleet (monthly points)", zorder=2)
    ax.plot(val["t"], val["rc_pct"], color=VALID, marker="s", ms=6, lw=2.0,
            label="Validated fleet (connected)", zorder=3)

    ax.set_xlabel("Year")
    ax.set_ylabel("Recurrent congestion (%)")
    ax.set_title("RC prevalence over time: raw monthly points vs. validated trend",
                 fontweight="bold")
    years = sorted(df["data_year"].unique())
    ax.set_xticks(years)
    ax.set_xticklabels(years, rotation=45)
    ax.legend(frameon=True, loc="upper right")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(OUT)
    plt.close()
    print(f"saved {OUT}")
    print(f"raw points: {len(raw)}  validated points: {len(val)}")


if __name__ == "__main__":
    main()
