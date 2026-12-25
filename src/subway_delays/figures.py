"""Draw the charts of the README. They show the data and the 2026 test. They choose nothing.

Run:  uv run python -m subway_delays.figures
"""

import matplotlib

matplotlib.use("Agg")  # Write files only. Do not open a window.

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import PercentFormatter

from subway_delays.db import PROJECT_ROOT, connect
from subway_delays.train_model import test_scores
from subway_delays.training_table import LABEL, load_table

FOLDER = PROJECT_ROOT / "docs" / "images"
MIN_EVENTS = 500  # The share of a rare cause is not reliable.

BLUE, GRAY = "#257de0", "#b9b8b1"
INK, QUIET, GRID = "#1a1a19", "#5f5e5a", "#e4e3dd"
STYLE = {
    "font.family": "DejaVu Sans",
    "font.size": 11,
    "text.color": INK,
    "axes.labelcolor": QUIET,
    "axes.edgecolor": GRID,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.titlesize": 12.5,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.titlepad": 14,
    "xtick.color": QUIET,
    "ytick.color": QUIET,
    "savefig.dpi": 160,
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.2,
}


def cause_shares(table: pd.DataFrame) -> pd.Series:
    """The share of long delays for each frequent cause, from low to high."""
    causes = table[table["cause"] != "other"].groupby("cause")[LABEL].agg(["mean", "size"])
    return causes.loc[causes["size"] >= MIN_EVENTS, "mean"].sort_values()


def draw_causes(table: pd.DataFrame) -> plt.Figure:
    shares, average = cause_shares(table), table[LABEL].mean()
    figure, axes = plt.subplots(figsize=(8.5, 5))
    axes.axvline(average, color=QUIET, linewidth=1, linestyle=(0, (4, 3)), zorder=0)
    axes.barh(shares.index.str.capitalize(), shares, height=0.62, color=BLUE)
    for row, share in enumerate(shares):
        # The white box keeps the number clear where it crosses the line.
        box = {"facecolor": "white", "edgecolor": "none", "pad": 1.5}
        axes.text(share + 0.012, row, f"{share:.0%}", va="center", bbox=box)
    axes.text(average + 0.012, -0.05, f"All events: {average:.0%}", color=QUIET, va="center")
    axes.set_title("Share of problems that last more than 30 minutes")
    axes.set_xlim(0, 1)
    axes.xaxis.set_visible(False)
    axes.spines[["bottom", "left"]].set_visible(False)
    axes.tick_params(axis="y", length=0, labelcolor=INK)
    return figure


def draw_results(scores: dict) -> plt.Figure:
    figure, (left, right) = plt.subplots(1, 2, figsize=(11, 4.4), width_ratios=(1, 1.15))
    figure.subplots_adjust(wspace=0.28)

    shares = {
        "Random choice": scores["long_share"],
        "Simple rule": scores["rule"]["Top 10% correct"],
        "Model": scores["model"]["Top 10% correct"],
    }
    left.bar(list(shares), list(shares.values()), width=0.55, color=[GRAY, GRAY, BLUE])
    for place, share in enumerate(shares.values()):
        left.text(place, share + 0.02, f"{share:.0%}", ha="center", weight="bold")
    left.set_title("Long delays in the 10% of events\nwith the highest chance")
    left.set_ylim(0, 1)
    left.yaxis.set_visible(False)
    left.spines["left"].set_visible(False)
    left.tick_params(axis="x", length=0, labelcolor=INK)

    groups = pd.DataFrame(scores["chance_check"])
    right.plot([0, 1], [0, 1], color=QUIET, linewidth=1, linestyle=(0, (4, 3)))
    right.text(0.45, 0.5, "Perfect", color=QUIET, ha="right")
    right.plot(groups["predicted"], groups["actual"], color=BLUE, linewidth=2, marker="o", markersize=7)
    right.set_title("Predicted chance and actual share,\nin ten equal groups of events")
    right.set_xlabel("Predicted chance of a long delay")
    right.set_ylabel("Actual share of long delays")
    right.set(xlim=(0, 1), ylim=(0, 1))
    right.xaxis.set_major_formatter(PercentFormatter(1))
    right.yaxis.set_major_formatter(PercentFormatter(1))
    right.grid(color=GRID, linewidth=0.8)
    right.set_axisbelow(True)
    return figure


def main() -> None:
    with connect() as conn:
        table = load_table(conn)
    FOLDER.mkdir(parents=True, exist_ok=True)
    with plt.rc_context(STYLE):
        draw_causes(table).savefig(FOLDER / "causes.png", facecolor="white")
        draw_results(test_scores(table)).savefig(FOLDER / "results.png", facecolor="white")
    print(f"Saved causes.png and results.png in {FOLDER}")


if __name__ == "__main__":
    main()
