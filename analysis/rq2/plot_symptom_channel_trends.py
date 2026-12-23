"""Plot the six annual series from analyze_symptom_channel_trends.py."""

import csv
import math

import matplotlib
from analyze_symptom_channel_trends import DEFAULT_OUTPUT, PHASES

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

COMPILERS = ["GCC", "LLVM"]
SYMPTOMS = ["Crash", "Miscompilation"]
CHANNELS = ["All", "fuzzer-found", "non-fuzzer-marked"]
YEARS = list(range(2016, 2026))


def read(name):
    with (DEFAULT_OUTPUT / "annual" / name).open() as src:
        return list(csv.DictReader(src))


plt.rcParams.update(
    {
        "font.size": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.spines.bottom": False,
        "axes.titlelocation": "left",
        "axes.titleweight": "bold",
        "axes.labelcolor": "#415169",
        "text.color": "#152d46",
        "xtick.color": "#415169",
        "ytick.color": "#415169",
        "pdf.fonttype": 42,
    }
)
colors = ["#64748b", "#007b78", "#c45225"]


def plot(name, title, unit, panels, labels, palette, foot):
    rows = len(panels) // 2
    h = 1.6 + 4 * rows
    fig, axes = plt.subplots(rows, 2, figsize=(13, h), squeeze=False)
    fig.subplots_adjust(
        top=1 - 1.65 / h,
        bottom=1.3 / h,
        hspace=0.84,
        wspace=0.19,
        left=0.073,
        right=0.98,
    )
    fig.text(0.042, 1 - 0.37 / h, title, fontsize=17, weight="bold")
    fig.legend(
        [Line2D([], [], color=x, marker="o", lw=2, markersize=4) for x in palette],
        labels,
        loc="upper left",
        bbox_to_anchor=(0.035, 1 - 0.47 / h),
        frameon=False,
        ncol=3,
    )
    for ax, (subtitle, data) in zip(axes.flat, panels):
        ax.set_title(subtitle, pad=10)
        for j, (values, ns) in enumerate(data):
            ax.plot(
                YEARS,
                [float(x) if x != "" else math.nan for x in values],
                color=palette[j],
                marker=["o", "s", "^"][j],
                lw=1.9,
                ms=4,
            )
            for x, n in zip(YEARS, ns):
                ax.text(
                    x,
                    -0.20 - j * 0.078,
                    n,
                    transform=ax.get_xaxis_transform(),
                    ha="center",
                    color=palette[j],
                    size=8,
                )
        ax.text(-0.04, -0.20, "N", transform=ax.transAxes, weight="bold", size=8)
        ax.set_xticks(YEARS)
        ax.set_xlim(2015.55, 2025.45)
        ax.set_ylim(bottom=0)
        ax.yaxis.set_major_locator(MaxNLocator(5, integer=unit == "Reports"))
        ax.set_ylabel(unit)
        ax.tick_params(length=0, pad=6, labelsize=9)
        ax.grid(axis="y", color="#dbe4ed")
        ax.set_axisbelow(True)
    fig.text(0.04, 0.18 / h, foot, fontsize=9, color="#48576c")
    fig.savefig(DEFAULT_OUTPUT / "figures" / (name + ".pdf"))
    fig.savefig(DEFAULT_OUTPUT / "figures" / (name + ".png"), dpi=145)
    plt.close(fig)


def series(table, c, s, g, val, n):
    a = [
        r
        for r in table
        if r["compiler"] == c and r["symptom"] == s and (not g or g == r["channel"])
    ]
    assert [int(r["period"]) for r in a] == YEARS
    return [r[val] for r in a], [r[n] for r in a]


def split(table, compilers, metrics):
    return [
        (c + "  /  " + s + "  " + tag, [series(table, c, s, g, v, n) for g in CHANNELS])
        for tag, v, n in metrics
        for c in compilers
        for s in SYMPTOMS
    ]


def main():
    (DEFAULT_OUTPUT / "figures").mkdir(parents=True, exist_ok=True)
    counts = read("counts.csv")
    shares = read("symptom_shares.csv")
    priority = read("priority.csv")
    life = read("lifecycle.csv")

    panels = [
        (
            c + "  /  " + s,
            [series(counts, c, s, None, v, v) for v in ["total", "fuzzer", "unmarked"]],
        )
        for c in COMPILERS
        for s in SYMPTOMS
    ]
    plot(
        "A1",
        "Annual reports by discovery channel",
        "Reports",
        panels,
        CHANNELS,
        colors,
        "N rows follow legend order. Panels use independent vertical scales. Years refer to report creation.",
    )
    panels = [
        (c, [series(counts, c, s, None, "fuzzer_pct", "total") for s in SYMPTOMS])
        for c in COMPILERS
    ]
    plot(
        "A2",
        "Share of each symptom marked as fuzzer-found",
        "Share (%)",
        panels,
        SYMPTOMS,
        colors[1:],
        "N = all reports of each symptom, in legend order. The first LLVM years have small denominators. Panel scales differ.",
    )
    panels = [
        (
            c + "  /  " + g + "  /  " + den,
            [series(shares, c, s, g, v, n) for s in SYMPTOMS],
        )
        for v, n, den in [
            ("pct_all", "all_n", "all"),
            ("pct_classified", "classified_n", "classified"),
        ]
        for c in COMPILERS
        for g in CHANNELS[1:]
    ]
    plot(
        "A3",
        "Symptom mix within each discovery channel",
        "Share (%)",
        panels,
        SYMPTOMS,
        colors[1:],
        "N = channel reports in the indicated denominator. Each row of panels compares channels for the same compiler.",
    )

    foot = "N rows show valid reports in legend order. Gaps indicate no valid reports. Vertical scales vary across panels."
    plot(
        "B",
        "High-priority GCC reports (P1 or P2)",
        "Share (%)",
        split(priority, COMPILERS[:1], [("", "high_pct", "valid_n")]),
        CHANNELS,
        colors,
        foot,
    )
    plot_lifecycle(life)


def plot_lifecycle(life):
    foot = "N rows show valid reports in legend order. Gaps indicate no valid reports. Vertical scales vary across panels."
    plot(
        "C1",
        "Time from report to linked Git commit",
        "Median days",
        split(life, COMPILERS, [("T2–T4", PHASES[0] + "_median", PHASES[0] + "_n")]),
        CHANNELS,
        colors,
        foot,
    )
    plot(
        "C2",
        "Time before and after the first detected acceleration in comment activity",
        "Median days",
        split(
            life,
            COMPILERS,
            [(t[:5].replace("_", "–"), t + "_median", t + "_n") for t in PHASES[1:]],
        ),
        CHANNELS,
        colors,
        foot,
    )


if __name__ == "__main__":
    main()
