"""Plotting helpers used by the analysis scripts."""

from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def plot_keyword_classification_donut(
    classification: dict[str, Any], output_file: str
) -> None:
    """Plot the five classified symptom categories as a donut chart."""
    categories = [
        "Crash",
        "Correctness",
        "Miscompilation",
        "Diagnostic",
        "Misoptimization",
    ]
    labels = [category for category in categories if category in classification]
    sizes = [classification[category]["count"] for category in labels]
    if not sizes:
        print("  Warning: no classified data; skipping donut chart")
        return

    total = sum(sizes)
    percentages = [(size / total * 100) if total else 0 for size in sizes]
    plt.figure(figsize=(10, 8))
    colors = plt.cm.Set3(np.linspace(0, 1, len(labels)))
    wedges, _, autotexts = plt.pie(
        sizes,
        autopct="%1.1f%%",
        startangle=90,
        colors=colors,
        labels=None,
        pctdistance=0.85,
        wedgeprops={"width": 0.5, "edgecolor": "w"},
    )
    for autotext, percentage in zip(autotexts, percentages):
        if percentage < 5:
            autotext.set_text("")
        else:
            autotext.set_fontsize(18)
            autotext.set_color("black")
            autotext.set_weight("bold")

    legend_labels = [
        f"{label}: {percentage:.1f}%"
        for label, percentage in zip(labels, percentages)
    ]
    plt.legend(
        wedges,
        legend_labels,
        loc="center left",
        bbox_to_anchor=(1, 0, 0.5, 1),
        fontsize=20,
    )
    plt.axis("equal")
    plt.tight_layout()
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    plt.close()
    print(f"  Saved to: {output_file}")
