"""Follow-up diagnostics only. Frozen scorer, not another tuning pass."""

import json
import os
import sys
import time

from score import CACHE, OUT, Replay, corpus, np, save

P = json.loads((OUT / "policy.json").read_text())
assert P["weight"] == 0


def corrections(name):
    replay = Replay(name)
    guard = P["guard"]
    replay.prepare(guard=guard)
    ranking = replay.score(P["weight"])
    outputs = replay.decide(ranking, P["cut"], P["margin"])
    n = len(replay.p)
    clean = outputs[:n]
    # Compare single-move reference promotion vs matching X against OLD gallery first.
    # A manual X is new evidence only if it passed the same auto-assignment rule without itself.
    source_rows = np.array([np.flatnonzero(replay.p == a)[0] for a in replay.a])
    promoted = np.tile(clean[source_rows], 2) == replay.dest
    affected = clean[replay.inj_rows]
    guarded = np.where(promoted, outputs[n:], affected)
    spill = (guarded == replay.dest) & (affected != replay.dest)
    arm = len(source_rows)
    # Delete the highest-quality active representative of each album, one scenario at a time.
    # Only that album's score changes; compare local top-two update to dense rerank over every album.
    S = replay.s[:n, :, 2]
    j = np.arange(n)
    order = np.argsort(-S, axis=1, kind="stable")[:, :3]
    lost = wrong_shift = touched = remote = changes = competitors = mismatch = restored = 0
    for a, refs in enumerate(replay.refs):
        if not len(refs):
            continue
        group = replay.g[a]
        remain = [i for i in group if i != refs[0]]
        new = replay.choose(remain, 12, guard)
        next_scores = (
            np.full(n, -2.0, dtype="f") if len(new) < 2 else np.sort(replay.dots[:, new], axis=1)[:, -2]
        )
        # Brute-force reference.
        oracle = S.copy()
        oracle[:, a] = next_scores
        win = oracle.argmax(1)
        best = oracle[j, win]
        rival = np.partition(oracle, -2, axis=1)[:, -2]
        full = replay.decide((win, best, best - rival), P["cut"], P["margin"])
        # Cache top three pre-edit albums. Candidate set = old top three + the changed one.
        vals = np.column_stack([S[j[:, None], order], next_scores])
        vals[:, :3][order == a] = -3
        k = vals.argmax(1)
        choice = np.where(k == 3, a, order[j, np.minimum(k, 2)])
        v = vals[j, k]
        runner = np.partition(vals, -2, axis=1)[:, -2]
        after = replay.decide((choice, v, v - runner), P["cut"], P["margin"])
        mismatch += int((full != after).sum())
        changes += int((clean != full).sum())
        prev_owner = clean == a
        touched += int(prev_owner.sum())
        lost += int((prev_owner & (full != a)).sum())
        wrong_shift += int((prev_owner & (full >= 0) & (full != a)).sum())
        remote += int(((clean != full) & ~prev_owner).sum())
        competitors += int(((clean != full) & (clean >= 0) & ~prev_owner).sum())
        # Reinstate the same face in its original membership and verify the chosen reference IDs.
        restored += int(np.array_equal(replay.choose(group, 12, guard), refs))
    assert mismatch == 0 and restored == replay.stats["active"]
    return dict(
        scenarios=restored,
        decisions=n * restored,
        local_vs_dense_mismatches=mismatch,
        owner_before=touched,
        lost_owner=lost,
        shifted_to_other=wrong_shift,
        all_changes=changes,
        changed_outside_owner=remote,
        changed_other_accepted=competitors,
        precheck_admitted=[int(promoted[:arm].sum()), int(promoted[arm:].sum())],
        precheck_spill=[int(spill[:arm].sum()), int(spill[arm:].sum())],
    )


def stream():
    # A simulated manual move demotes an active reference; its new membership alone cannot lend
    # evidence. Reverse the exact sequence via explicit reinstatement (not ordinary auto-matching).
    r = Replay("test")
    r.prepare(guard=P["guard"])
    scores = r.s[: len(r.p), :, 2].copy()
    truth = scores.copy()
    row = np.arange(len(r.p))

    def decide(m, indices):
        best = m.argmax(1)
        rival = np.partition(m, -2, axis=1)[:, -2]
        top = m[np.arange(len(best)), best]
        return np.where(
            (top >= P["cut"]) & (top - rival >= P["margin"]) & (r.quality[indices] >= 0.25), best, -1
        )

    def column(group):
        refs = r.choose(group, 12, P["guard"])
        return (
            np.sort(r.dots[:, refs], axis=1)[:, -2] if len(refs) >= 2 else np.full(len(r.p), -2.0, dtype="f")
        )

    groups = [g.copy() for g in r.g]
    plan = []
    rng = np.random.default_rng(1764)
    while len(plan) < 500:
        before = len(plan)
        for a in rng.permutation(len(groups)):
            sel = r.choose(groups[a], 12, P["guard"])
            if len(sel) >= 2:
                member = int(sel[0])
                plan.append((int(a), member, groups[a].index(member)))
                groups[a].remove(member)
                if len(plan) == 500:
                    break
        assert len(plan) > before
    groups = [g.copy() for g in r.g]
    saved = decide(scores, row)
    local = saved.copy()
    touched = []
    rerank = []
    dense = []
    changed = 0
    for j, (a, member, pos) in enumerate(plan + plan[::-1]):
        if j < 500:
            assert groups[a].pop(pos) == member
        else:
            groups[a].insert(pos, member)
        # Offline controlled comparison: exact uncapped inverse range on outgoing + incoming refs.
        # Second-best score can change a valid winner only if at least two similarities are >= cut-margin.
        next_col = column(groups[a])
        floor = P["cut"] - P["margin"] - 1e-6
        dirty = row[(scores[:, a] >= floor) | (next_col >= floor)]
        scores[:, a] = next_col
        if (j + 1) % 100 == 0:
            rebuilt = np.column_stack([column(g) for g in groups])
            assert np.array_equal(rebuilt, scores)
        t = time.perf_counter_ns()
        next_local = decide(scores[dirty], dirty)
        rerank.append((time.perf_counter_ns() - t) / 1e6)
        changed += int((next_local != local[dirty]).sum())
        local[dirty] = next_local
        t = time.perf_counter_ns()
        expected = decide(scores, row)
        dense.append((time.perf_counter_ns() - t) / 1e6)
        assert np.array_equal(local, expected)
        touched.append(len(dirty))
    assert groups == r.g and np.array_equal(scores, truth) and np.array_equal(local, saved)
    return dict(
        events=len(touched),
        probes=len(row),
        total=len(touched) * len(row),
        dirty=sum(touched),
        max_dirty=max(touched),
        changed=changed,
        mismatches=0,
        final_restored=True,
        full_rebuilds=10,
        local_rerank_ms=np.percentile(rerank, [50, 95, 99]).round(5).tolist(),
        dense_rerank_ms=np.percentile(dense, [50, 95, 99]).round(5).tolist(),
    )


def retrieve():
    sys.path.insert(0, str(CACHE / "wheels"))
    import faiss

    faiss.omp_set_num_threads(1)
    rng = np.random.default_rng(557)
    sim = Replay("test")
    sim.prepare(guard=P["guard"])
    enrolled = sim.x[np.concatenate(sim.refs)]
    inputs = sim.x[sim.p[rng.choice(len(sim.p), 512, replace=False)]]
    # Separate scale stress: exact vs approximate on held-out query vectors, not more identities.
    all_faces = np.vstack((sim.x, corpus("att")[0], corpus("cfp")[0]))
    rng.shuffle(all_faces)
    q = all_faces[:512]
    base = all_faces[512:]

    def one(x, queries):
        result = dict(points=len(x), queries=len(queries))

        def timed(index):
            index.search(queries[:4], 32)
            times = []
            hits = []
            for row in queries:
                start = time.perf_counter_ns()
                _, ids = index.search(row[None], 32)
                times.append((time.perf_counter_ns() - start) / 1e6)
                hits.append(set(ids[0]))
            return hits, np.percentile(times, [50, 95, 99]).round(4).tolist()

        flat = faiss.IndexFlatIP(512)
        flat.add(x)
        exact, result["flat_ms"] = timed(flat)
        graph = faiss.IndexHNSWFlat(512, 24, faiss.METRIC_INNER_PRODUCT)
        graph.hnsw.efConstruction = 128
        start = time.monotonic()
        graph.add(x)
        result["build_s"] = round(time.monotonic() - start, 3)
        for ef in [64, 128, 256]:
            graph.hnsw.efSearch = ef
            hits, latency = timed(graph)
            overlap = [len(a & b) for a, b in zip(hits, exact)]
            result[f"ef{ef}"] = dict(
                ms=latency,
                recall32=round(sum(overlap) / (32 * len(hits)), 6),
                missing_any=sum(v < 32 for v in overlap),
            )
        return result

    result = dict(gallery=one(enrolled, inputs), all_faces=one(base, q))
    # Perturbed copies for load only; not a real 100k gallery or recognition trial.
    scaled = np.empty((100000, 512), dtype="f")
    for r in range(0, len(scaled), 1000):
        z = base[rng.integers(len(base), size=1000)] + rng.normal(0, 0.025, (1000, 512)).astype("f")
        scaled[r : r + 1000] = z / np.linalg.norm(z, axis=1, keepdims=True)
    result["synthetic_load"] = one(scaled, q)
    return result


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "stream":
        result = stream()
    elif sys.argv[1] == "index":
        result = retrieve()
    else:
        assert sys.argv[1] == "edits"
        result = {name: corrections(name) for name in ["test", "att", "cfp"]}
    print(result)
    save(OUT / (sys.argv[1] + ".json"), result)
