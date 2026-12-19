"""Reconstruct GCC known_to_fail from field changes and the Dataset-Full snapshot."""

import re
from collections import Counter
from datetime import date
from statistics import mean, median

from common.time_interval_analysis import build_gcc_version_map
from rq1.compute_lifecycle_full import get_t1_from_regression_norm


END_DATE = "2025-12-31"
RELEASES = build_gcc_version_map()


def tokens(value):
    return set(re.findall(r"[^,\s]+", value))


def earliest(versions):
    release = get_t1_from_regression_norm(versions, RELEASES)
    return release.date().isoformat() if release else None


def replay(report_id, versions, intervals, history):
    """Check the reverse deltas against the snapshot, then locate the first entry."""
    created = intervals["T2"][:10]
    final = intervals["T1"][:10]
    if earliest(versions) != final:
        raise ValueError(f"Release mapping disagrees with RQ1 for GCC {report_id}")
    row = dict(id=report_id, status="usable", T2=created, T1=final,
               snapshot_days=float(intervals["T1_T2_days"]))

    def exclude(reason):
        return dict(row, status=reason)

    # Do not silently retokenize a composite value in the published snapshot.
    if any(len(tokens(v)) != 1 for v in versions):
        return exclude("composite_snapshot_token")
    changes = []
    for event in sorted(history, key=lambda e: e["when"]):
        day = event["when"][:10]
        removed, added = tokens(event["removed"]), tokens(event["added"])
        if day > END_DATE or not (removed or added):
            continue
        if day < created:
            return exclude("event_before_T2")
        changes.append((event["when"], removed, added))
    if not changes:
        if any(e["when"][:10] > END_DATE for e in history):
            return exclude("only_after_window")
        return exclude("no_recorded_version_delta")

    state = set(versions)
    for _, removed, added in reversed(changes):
        # Older entries replace an entire space-separated list. Shared tokens
        # are valid only when the old and new lists are complete states.
        if removed & added and state != added:
            return exclude("ambiguous_full_replacement")
        if not added <= state or (removed - added) & state:
            return exclude("history_snapshot_conflict")
        state = (state - added) | removed
    if state and not state <= set().union(*(rm for _, rm, _ in changes)):
        return exclude("unsupported_initial_versions")

    initial = bool(state)
    first = (created, earliest(state)) if initial else None
    eligible = created if first and first[1] and first[1] <= created else None
    for when, removed, added in changes:
        if removed & added and state != removed:
            return exclude("ambiguous_full_replacement")
        state = (state - removed) | added
        release = earliest(state)
        if state and first is None:
            first = (when, release)
        if eligible is None and release and release <= created:
            eligible = when
    if state != set(versions) or first is None or eligible is None:
        raise ValueError(f"Cannot reproduce the final state for GCC {report_id}")

    when, release = first
    lag = (date.fromisoformat(when[:10]) - date.fromisoformat(created)).days
    row.update(initial_state="nonempty" if initial else "empty", initial_eligible=eligible == created,
               first_when=when, first_release=release, first_eligible=eligible, lag_days=lag,
               timing="initial" if initial else ("same_day" if lag == 0 else "later_date"))
    if not release:
        row["pair"] = "unmapped_first"
    elif release > created:
        row["pair"] = "first_after_report"
    else:
        row["first_days"] = (date.fromisoformat(created) - date.fromisoformat(release)).days
        row["change_days"] = row["snapshot_days"] - row["first_days"]
        row["pair"] = "earlier" if final < release else "later" if final > release else "same"
    return row


def summarize(rows):
    usable = [r for r in rows if r["status"] == "usable"]
    paired = [r for r in usable if "first_days" in r]
    first = [r["first_days"] for r in paired]
    snapshot = [r["snapshot_days"] for r in paired]
    lag = [r["lag_days"] for r in usable]
    timing = Counter(r["timing"] for r in usable)
    summary = dict(total=len(rows), status=Counter(r["status"] for r in rows),
                   reconstructable=len(usable), first_entry=timing,
                   same_day_pct=round(100 * timing["same_day"] / len(usable), 2),
                   entry_lag_days=dict(n=len(lag), mean=round(mean(lag), 2), median=median(lag)),
                   paired_n=len(paired), valid_only_after_first_label=len(usable) - len(paired),
                   paired_status=Counter(r["pair"] for r in usable))
    for statistic in (mean, median):
        a, b = statistic(first), statistic(snapshot)
        summary[statistic.__name__] = dict(first_days=round(a, 2), snapshot_days=round(b, 2),
                                           difference_days=round(b - a, 2),
                                           reduction_pct=round(100 * (b - a) / b, 2))
    return summary
