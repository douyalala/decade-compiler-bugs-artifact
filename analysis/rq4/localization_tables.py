"""Generate RQ4 LaTeX tables and a source map for their displayed values."""

import csv
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ("bm25", "bge", "hybrid")
LABELS = {"bm25": "BM25", "bge": "BGE", "hybrid": "Hybrid"}


def build(output):
    def load(name, key):
        with (output / name).open() as f:
            return {tuple(row[k] for k in key): row for row in csv.DictReader(f)}

    metrics = load("metrics.csv", ["scope", "compiler", "group", "method"])
    ceilings = load("ceilings.csv", ["scope", "compiler", "group"])
    pairs = load("paired.csv", ["scope", "compiler", "group", "method"])
    folder = output / "tables"
    folder.mkdir(exist_ok=True)
    tables = {}
    ledger = []

    def cell(value, digits, unit, source, n=None, d=None, signed=False):
        display = format(value, ("+" if signed else "") + f".{digits}f")
        if unit == "%":
            percent = Decimal(n) * 100 / Decimal(d)
            display = str(
                percent.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
            )
        ledger.append(
            {
                "table": name,
                "row": tag,
                "display": display,
                "unit": unit,
                "source": source,
                "numerator": n,
                "denominator": d,
                "precision": digits,
            }
        )
        return display

    def metric(row, key):
        n = int(row["n"])
        source = (
            "/".join(row[k] for k in ("scope", "compiler", "group", "method"))
            + "/"
            + key
        )
        if key == "MAP":
            return cell(float(row[key]), 4, "MAP", source)
        h = int(row[key])
        return cell(100 * h / n, 2, "%", source, h, n)

    def start(name, caption, columns, header):
        tables[name] = [
            r"\begin{table}[htbp]",
            r"\centering\small",
            r"\caption{" + caption + "}",
            r"\label{tab:fl-" + name + "}",
            r"\begin{tabular}{" + columns + "}",
            r"\hline",
            header + r" \\ \hline",
        ]

    def row(label, values):
        tables[name].append(label + " & " + " & ".join(values) + r" \\ % " + tag)

    name = "main"
    start(
        name,
        "File-level localization results. Top-$K$ entries are percentages; absolute gains are percentage points for Top-$K$ and differences in MAP for MAP. Relative gains are percentages.",
        "lrrrr",
        "Configuration & Top-1 & Top-5 & Top-10 & MAP",
    )
    for c in ("gcc", "llvm"):
        tables[name].append(
            r"\multicolumn{5}{l}{\textbf{" + c.upper() + r"}} \\ \hline"
        )
        for m in MODELS:
            values = {}
            for conf in ("base", "full"):
                tag = f"{c}-{m}-{conf}"
                r = metrics["2024", c, "all", m + "_" + conf]
                values[conf] = [
                    float(r[k]) * (1 if k == "MAP" else 100 / int(r["n"]))
                    for k in ("hit1", "hit5", "hit10", "MAP")
                ]
                row(
                    LABELS[m] + " " + conf.title(),
                    [metric(r, k) for k in ("hit1", "hit5", "hit10", "MAP")],
                )
            for relative in (False, True):
                tag = f"{c}-{m}-" + ("relative" if relative else "absolute")
                cells = []
                for k, x, y in zip(
                    ("hit1", "hit5", "hit10", "MAP"), values["base"], values["full"]
                ):
                    val = 100 * (y - x) / x if relative else y - x
                    cells.append(
                        cell(
                            val,
                            2 if relative or k != "MAP" else 4,
                            "relative %"
                            if relative
                            else ("MAP difference" if k == "MAP" else "pp"),
                            f"2024/{c}/all/{m}: full vs base/{k}",
                            signed=True,
                        )
                    )
                row("Relative gain" if relative else "Absolute gain", cells)
            tables[name].append(r"\hline")
        tag = c + "-popularity"
        r = metrics["2024", c, "all", "popularity"]
        row("Popularity", [metric(r, k) for k in ("hit1", "hit5", "hit10", "MAP")])
        tag = c + "-oracle"
        r = ceilings["2024", c, "all"]
        h = int(r["covered"])
        n = int(r["n"])
        row(
            "Oracle ceiling",
            [
                r"\multicolumn{3}{c}{"
                + cell(100 * h / n, 2, "%", f"2024/{c}/all/covered", h, n)
                + "}",
                "---",
            ],
        )
    name = "temporal"
    start(
        name,
        "Top-5 localization on the fixed 2025 test set by last year of history. Cells give Base / Full (gain in percentage points).",
        "llccc",
        "Compiler & Retrieval & 2022 & 2023 & 2024",
    )
    for c in ("gcc", "llvm"):
        for m in MODELS:
            tag = f"{c}-{m}-time"
            cells = []
            for y in ("2022", "2023", "2024"):
                a = metrics[y, c, "all", m + "_base"]
                b = metrics[y, c, "all", m + "_full"]
                gain = cell(
                    float(pairs[y, c, "all", m]["delta_pp"]),
                    2,
                    "pp",
                    f"{y}/{c}/all/{m}/delta_pp",
                    signed=True,
                )
                cells.append(
                    metric(a, "hit5") + "/" + metric(b, "hit5") + " (" + gain + ")"
                )
            row(c.upper() + " & " + LABELS[m], cells)
    name = "ablation"
    start(
        name,
        "Top-5 hit rates (percent) for report text alone (Base), either additional signal, and both signals (Full). Each partial configuration uses the retrieval parameters selected for its Full model.",
        "llrrrr",
        "Project & Retriever & Base & +Fingerprint & +Component & Full",
    )
    for c in ("gcc", "llvm"):
        for m in MODELS:
            tag = f"ablation-{c}-{m}"
            row(
                c.upper() + " & " + LABELS[m],
                [
                    metric(metrics["2024", c, "all", m + "_" + conf], "hit5")
                    for conf in ("base", "fingerprint", "component", "full")
                ],
            )
    for name, scope, groups, caption in [
        (
            "lifecycle",
            "lifecycle",
            [f"{y}_{g}" for y in (2024, 2025) for g in ("short", "long")],
            "Top-5 by creation year and total resolution lifetime on the 2024--2025 test set. Intervals are paired bootstrap intervals for Full minus Base.",
        ),
        (
            "channel",
            "2024",
            ["fuzzer", "unmarked"],
            "Top-5 by discovery channel on the 2025 test set. Intervals are paired bootstrap intervals for Full minus Base.",
        ),
    ]:
        start(
            name,
            caption,
            "llrlrrrl",
            r"Project & Group & $n$ & Retriever & Base (\%) & Full (\%) & Gain (pp) & 95\% CI (pp)",
        )
        tables[name].insert(2, r"\setlength{\tabcolsep}{3pt}")
        for c in ("gcc", "llvm"):
            for g in groups:
                group_label = {
                    "fuzzer": "Fuzzer-found",
                    "unmarked": "Non-fuzzer-marked",
                }.get(g, g.replace("_", " "))
                for m in MODELS:
                    tag = f"{c}-{g}-{m}-{name}"
                    r = pairs[scope, c, g, m]
                    prefix = f"{scope}/{c}/{g}/{m}/"
                    first = m == MODELS[0]
                    label = f"{c.upper()} & {group_label}" if first else " & "
                    cells = [
                        cell(int(r["n"]), 0, "reports", prefix + "n") if first else "",
                        LABELS[m],
                    ]
                    cells.extend(
                        metric(metrics[scope, c, g, m + "_" + conf], "hit5")
                        for conf in ("base", "full")
                    )
                    cells.append(
                        cell(
                            float(r["delta_pp"]),
                            2,
                            "pp",
                            prefix + "delta_pp",
                            signed=True,
                        )
                    )
                    lo = cell(float(r["lo_pp"]), 2, "pp", prefix + "lo_pp")
                    hi = cell(float(r["hi_pp"]), 2, "pp", prefix + "hi_pp")
                    row(label, [*cells, f"[{lo}, {hi}]"])
    for name, lines in tables.items():
        (folder / (name + ".tex")).write_text(
            "\n".join(lines + [r"\hline", r"\end{tabular}", r"\end{table}"]) + "\n"
        )
    (folder / "values.json").write_text(json.dumps(ledger, indent=2) + "\n")


if __name__ == "__main__":
    build(ROOT / "results/rq4")
