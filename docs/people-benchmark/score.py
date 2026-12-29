"""Deterministic open-set replay. Images/embeddings never leave the private working directory."""

import json
import os
import sys
from pathlib import Path

import numpy as np

CACHE = Path(os.environ.get("PEOPLE_EVAL_DIR", Path.home() / ".cache/9drive-people-eval")).resolve()
OUT = Path(__file__).parent / "results"
W = [0, 0.5, 0.75, 1.0]
CUTS = [0.30, 0.34, 0.38, 0.42, 0.46, 0.50, 0.54, 0.58, 0.62, 0.66, 0.70]


def save(path, value):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + chr(10))


def corpus(name):
    parts = [np.load(CACHE / f"part{j}.npz") for j in ({"att": [4], "cfp": [5]}.get(name, range(4)))]

    def join(k):
        return np.concatenate([p[k] for p in parts])

    ids, labels, x, q, counts = map(join, ("ids", "labels", "x", "q", "counts"))
    assert len(np.unique(ids)) == len(x) == (counts > 0).sum()
    assert np.isfinite(x).all() and np.allclose(np.linalg.norm(x, axis=1), 1)
    groups = {}
    for i in range(len(x)) if name == "cfp" else np.argsort(ids):
        groups.setdefault(int(labels[i]), []).append(int(i))
    order = sorted(groups, key=lambda k: (len(groups[k]), k))
    if name == "cfp":
        order = sorted(groups)
    elif name != "att":
        order = order[int(name == "test") :: 2]
    stats = dict(
        input=len(counts),
        detected=len(ids),
        multiple=int((counts > 1).sum()),
        identities=len(order),
        selected=sum(len(groups[k]) for k in order),
    )
    return x, q, [groups[k] for k in order], stats, counts


class Replay:
    def __init__(self, name):
        x, q, groups, info, counts = corpus(name)
        self.pose = np.flatnonzero(counts) % 14 if name == "cfp" else None
        self.x, self.q, self.info = x, q, info
        gallery, probes, y, pairs = [], [], [], []
        for j, members in enumerate(groups):
            label = -1
            if name == "cfp" and int(j + 1) % 5 and sum(self.pose[members] < 6) >= 2:
                label = len(gallery)
                gallery.append([m for m in members if self.pose[m] < 6])
                members = [m for m in members if self.pose[m] >= 6]
            elif name != "cfp" and len(members) >= 3 and j % 5:
                n = max(2, int(0.6 * len(members)))
                label = len(gallery)
                gallery.append(members[:n])
                members = members[n:]
            elif len(members) >= 2:
                pairs.append((members[0], len(probes) + 1))
            probes.extend(members)
            y.extend([label] * len(members))
        self.g, self.p, self.y = gallery, np.array(probes), np.array(y)
        self.quality = q[self.p]
        if name == "cfp":
            assert len(groups) == 500 and len(gallery) == 400
            self.info["detected_by_view"] = [int((self.pose < 10).sum()), int((self.pose >= 10).sum())]
        self.a, self.b = np.array(pairs).T
        self.known = self.y >= 0
        # Cache probe dot products offline. Reference selection uses enrollment rows only.
        base = np.array(sum(gallery, []))
        hard = np.repeat(np.arange(len(gallery)), list(map(len, gallery)))[(x[self.a] @ x[base].T).argmax(1)]
        self.dest = np.r_[np.random.default_rng(938).integers(len(gallery), size=len(pairs)), hard]
        self.inj_rows = np.tile(self.b, 2)
        self.dots = x[self.p] @ x.T
        self.info.update(
            albums=len(gallery),
            enrollment=len(base),
            known=int(self.known.sum()),
            unknown=int((~self.known).sum()),
            injections_per_arm=len(pairs),
            below_quality=int((self.quality < 0.25).sum()),
        )

    def choose(self, group, cap, guard, diverse=False):
        rows = np.array(sorted(group, key=lambda i: -self.q[i]))
        if guard > 0:
            gram = self.x[rows] @ self.x[rows].T
            np.fill_diagonal(gram, -1)
            rows = rows[gram.max(1) >= guard]
        if not diverse or len(rows) <= cap:
            return rows[:cap]
        # Deterministic, training-free quality/diversity ablation. No look at the probe.
        gram = self.x[rows] @ self.x[rows].T
        selected = [0]
        for _ in range(1, cap):
            score = 0.5 * self.q[rows] + 0.5 * (1 - gram[selected].max(0))
            score[selected] = -np.inf
            selected.append(int(score.argmax()))
        return rows[selected]

    def prepare(self, cap=12, guard=0, diverse=False):
        shape = (len(self.p), len(self.g), 4)
        s = np.full(shape, -2, dtype="f")
        groups = [self.choose(g, cap, guard, diverse) for g in self.g]
        for j, rows in enumerate(groups):
            if len(rows):
                vals = self.dots[:, rows]
                s[:, j, 0] = vals.mean(1)
                n = min(3, len(rows))
                s[:, j, 1 : n + 1] = np.sort(vals, axis=1)[:, ::-1][:, :n]
        self.refs = groups
        self.stats = dict(active=sum(len(r) > 0 for r in groups), refs=sum(map(len, groups)))
        # One bad manual assignment at a time. Compare the next independent image of that unknown.
        inj = s[self.inj_rows].copy()
        for i, (source, target, probe) in enumerate(zip(np.tile(self.a, 2), self.dest, self.inj_rows)):
            sel = self.choose(self.g[target] + [source], cap, guard, diverse)
            vals = self.dots[probe, sel]
            inj[i, target, :] = -2
            if len(vals):
                inj[i, target, 0] = vals.mean()
                n = min(3, len(vals))
                inj[i, target, 1 : n + 1] = np.sort(vals)[::-1][:n]
        self.s = np.concatenate((s, inj))
        self.qq = np.r_[self.quality, self.quality[self.inj_rows]]

    def score(self, rule):
        avg, best, second, third = self.s.transpose(2, 0, 1)
        if rule == "v3":
            scores = avg
        elif rule == "bounded":
            scores = best
        else:
            scores = np.where(second > -2, rule * best + (1 - rule) * second, -2)
        index = scores.argmax(1)
        top = scores[np.arange(len(index)), index]
        rival = np.partition(scores, -2, axis=1)[:, -2]
        if rule == "bounded":
            support = np.where(
                self.qq >= 0.65, second[np.arange(len(index)), index], third[np.arange(len(index)), index]
            )
            top = np.where(
                (support - rival >= 0.06) & (support >= np.where(self.qq >= 0.65, 0.76, 0.85)), 1.0, -2.0
            )
        return index, top, top - rival

    def decide(self, ranking, cut, margin):
        choice, score, diff = ranking
        return np.where((score >= cut) & (diff >= margin) & (self.qq[: len(choice)] >= 0.25), choice, -1)

    def report(self, pred):
        keep = self.known
        regular, dirty = np.split(pred, [len(self.p)])
        hit = (regular == self.y) & keep
        count = np.bincount(self.y[keep])
        byid = np.bincount(self.y[hit], minlength=len(count)) / count
        bad = (dirty == self.dest) & (regular[self.inj_rows] != self.dest)
        rand, hard = np.split(bad, 2)
        return dict(
            correct=int(hit.sum()),
            wrong=int((keep & ~hit & (regular >= 0)).sum()),
            unknown_fp=int((~keep & (regular >= 0)).sum()),
            macro=round(float(byid.mean()), 6),
            random_spill=int(rand.sum()),
            hard_spill=int(hard.sum()),
            random_to_target=int((dirty == self.dest)[: len(rand)].sum()),
            hard_to_target=int((dirty == self.dest)[len(rand) :].sum()),
        )

    def run(self, rule, cut, margin):
        return self.decide(self.score(rule), cut, margin)


def choose_policy(sim):
    # Lock selection on dev only. Failure to meet safety constraints is not a reason to loosen them.
    feasible = []
    for guard in (0, 0.32, 0.42, 0.52):
        sim.prepare(guard=guard)
        for weight in W:
            ranking = sim.score(weight)
            for cut in CUTS:
                for margin in (0.03, 0.06, 0.10):
                    r = sim.report(sim.decide(ranking, cut, margin))
                    if (
                        r["unknown_fp"] <= 0.005 * sim.info["unknown"]
                        and r["wrong"] <= 0.005 * sim.info["known"]
                        and r["random_spill"] <= 0.01 * sim.info["injections_per_arm"]
                        and r["hard_spill"] <= 0.02 * sim.info["injections_per_arm"]
                    ):
                        feasible.append(
                            (
                                r["macro"],
                                r["correct"],
                                -r["hard_spill"],
                                -r["unknown_fp"],
                                cut,
                                margin,
                                guard,
                                weight,
                            )
                        )
    if not feasible:
        raise RuntimeError("No dev candidate satisfied the predeclared constraints")
    *_, cut, margin, guard, weight = max(feasible)
    return dict(
        weight=weight,
        cut=cut,
        margin=margin,
        guard=guard,
        feasible=len(feasible),
        tried=len(CUTS) * len(W) * 4 * 3,
    )


def snapshot(sim, policy, export=False):
    result = {"counts": sim.info}
    sim.prepare()
    v3 = sim.run("v3", 0.42, 0)
    bound = sim.run("bounded", 1, 0)
    result["v3"] = sim.report(v3)
    result["bounded"] = sim.report(bound)
    result["max_only"] = sim.report(sim.run(1.0, policy["cut"], policy["margin"]))
    if export:
        n = len(sim.p)
        inject = []
        hard = sim.dest[len(sim.a) :]
        pred = v3[-len(hard) :]
        for a, b, target, out in zip(sim.a, sim.b, hard, pred):
            if out == target and v3[b] != target:
                inject.append([int(a), int(sim.p[b]), int(target)])
        groups = corpus("test")[2]
        rng = np.random.default_rng(1045)
        singles = [g for g in groups if len(g) == 1]
        repeated = [g[:6] for g in groups if len(g) > 1]
        cold = singles[:240] + [repeated[j] for j in rng.permutation(len(repeated))[:260]]
        save(
            CACHE / "oracle.json",
            dict(
                gallery=[g.tolist() for g in sim.refs],
                probes=sim.p.tolist(),
                known=sim.known.tolist(),
                cold=cold,
                inject=inject,
                full=sim.g,
                v3=v3[:n].tolist(),
                bounded=bound[:n].tolist(),
                quality=sim.q.tolist(),
            ),
        )
        sim.x.tofile(CACHE / "x.bin")
    for cap, guard, diverse in (
        [(12, 0, False)]
        + [(k, policy["guard"], False) for k in (4, 8, 16, 24, 9999)]
        + [(12, policy["guard"], True), (12, policy["guard"], False)]
    ):
        sim.prepare(cap, guard, diverse)
        r = sim.run(policy["weight"], policy["cut"], policy["margin"])
        key = f"k{cap}_g{guard}" + ("_diverse" if diverse else "")
        result[key] = {**sim.stats, **sim.report(r)}
    result["primary"] = result[key]
    # Paired bootstrap of macro recall change, resampling enrolled identities, not correlated photographs.
    y = sim.y[sim.known]

    def macro_members(a):
        z = a[: len(sim.p)][sim.known]
        return np.bincount(y[z == y], minlength=len(sim.g)) / np.bincount(y)

    diff = macro_members(r) - macro_members(v3)
    draws = np.random.default_rng(511).choice(diff, (5000, len(diff))).mean(1)
    result["macro_delta_v3_ci95"] = np.quantile(draws, [0.025, 0.975]).round(6).tolist()
    if sim.pose is not None:
        for k, mask in [("frontal", sim.pose[sim.p] < 10), ("profile", sim.pose[sim.p] >= 10)]:
            view = dict(
                known=int((mask & sim.known).sum()),
                unknown=int((mask & ~sim.known).sum()),
                low_quality_known=int((mask & sim.known & (sim.quality < 0.25)).sum()),
            )
            for label, alg in [("primary", r), ("v3", v3), ("bounded", bound)]:
                pred = alg[: len(mask)]
                view[label] = dict(
                    correct=int((mask & sim.known & (pred == sim.y)).sum()),
                    wrong=int((mask & sim.known & (pred != sim.y) & (pred >= 0)).sum()),
                    unknown_fp=int((mask & ~sim.known & (pred >= 0)).sum()),
                )
            result[k] = view
    return result


if __name__ == "__main__":
    assert not CACHE.is_relative_to(Path(__file__).resolve().parents[2]) and CACHE.stat().st_mode & 0o077 == 0
    os.umask(0o077)
    name = sys.argv[1]
    assert name in ("dev", "test", "att", "cfp")
    sim = Replay(name)
    if name == "dev":
        policy = choose_policy(sim)
        save(OUT / "policy.json", policy)
    else:
        policy = json.loads((OUT / "policy.json").read_text())
    result = snapshot(sim, policy, name == "test")
    save(OUT / f"{name}.json", result)
    print(name, policy, result["counts"], result["primary"])
