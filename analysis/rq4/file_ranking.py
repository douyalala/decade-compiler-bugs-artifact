"""Transfer neighbor and historical component evidence to ranked fix files."""

import localization_data as bm
import numpy as np

CFG = {"top_neighbors": 10}


class Evaluation:
    def __init__(self, data, train, query, report, struct):
        self.report = bm.normalize_score_rows(report)
        self.struct = bm.normalize_score_rows(struct)
        self.files = sorted(
            {f for i in train for f in data["records"][int(i)]["fix_files"]}
        )
        lookup = {f: i for i, f in enumerate(self.files)}
        self.train_files = [
            [lookup[f] for f in data["records"][int(i)]["fix_files"]] for i in train
        ]
        self.truth = [
            [lookup[f] for f in data["records"][int(i)]["fix_files"] if f in lookup]
            for i in query
        ]
        evidence = bm.build_component_evidence(report, data["records"], train)
        self.component = np.zeros((len(query), len(self.files)), dtype=np.float64)
        self.component_mask = np.zeros_like(self.component, dtype=bool)
        for j, e in enumerate(evidence):
            maximum = max(e.values(), default=0)
            for f, s in e.items():
                self.component_mask[j, lookup[f]] = True
                self.component[j, lookup[f]] = s / maximum if maximum > 0 else 0
        self.active_has_struct = data["has_struct"][query]

    def retrieve(self, alpha):
        sim = (
            (self.report + alpha * self.struct) / (1.0 + alpha)
            if alpha > 0
            else self.report.copy()
        )
        if alpha > 0:
            sim[~self.active_has_struct] = self.report[~self.active_has_struct]
        values = np.zeros_like(self.component)
        mask = np.zeros_like(self.component_mask)
        for j, row in enumerate(sim):
            for local in bm.top_indices(row, min(CFG["top_neighbors"], len(row))):
                for f in self.train_files[int(local)]:
                    mask[j, f] = True
                    values[j, f] += max(float(row[local]), 0)
            maximum = values[j].max(initial=0)
            if maximum > 0:
                values[j] /= maximum
        return values, mask

    def file_scores(self, ret, retmask, beta):
        scores = (ret + beta * self.component) / (1.0 + beta)
        mask = (retmask | self.component_mask) if beta > 0 else retmask
        return scores, mask

    def top5_hits(self, scores, mask):
        hits = 0
        for j, truth in enumerate(self.truth):
            eligible = [f for f in truth if mask[j, f]]
            if eligible:
                best = min(eligible, key=lambda f, row=scores[j]: (-row[f], f))
                rank = (
                    1
                    + int(np.sum(mask[j] & (scores[j] > scores[j, best])))
                    + int(
                        np.sum(mask[j, :best] & (scores[j, :best] == scores[j, best]))
                    )
                )
                hits += int(rank <= 5)
        return hits
