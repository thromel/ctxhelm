#!/usr/bin/env python3
"""Paired Recall@10, ctxhelm vs. lexical, from `ctxhelm eval history --format json` files.

usage: retrieval_verdict.py FILE...     (rule: 2026-12-24-contribution.md)
"""
import collections, json, random, sys


def recall(targets, files):
    return len(set(targets) & set(files[:10])) / len(targets)


def main(names):
    repos = {}
    for name in names:
        commits = [c for c in json.load(open(name))["commits"] if c["retrievalTargetFiles"]]
        top = [f for f, _ in collections.Counter(
            f for c in commits for f in c["retrievalTargetFiles"]).most_common(10)]
        repos[name] = [(recall(c["retrievalTargetFiles"], c["recommendedContextFiles"]),
                        recall(c["retrievalTargetFiles"], c["lexicalBaselineFiles"]),
                        recall(c["retrievalTargetFiles"], top)) for c in commits]
        n = len(commits)
        ctx, lex, fixed = (sum(r[i] for r in repos[name]) / n for i in range(3))
        print(f"{name}: n={n} ctxhelm={ctx:.3f} lexical={lex:.3f} fixed-list={fixed:.3f}")
    rng = random.Random(0)

    def delta(sample):
        return sum(sum(a - b for a, b, _ in rows) / len(rows) for rows in sample) / len(sample)

    draws = sorted(delta([rng.choices(r, k=len(r)) for r in repos.values()]) for _ in range(4000))
    print(f"ctxhelm - lexical = {delta(list(repos.values())):+.3f}  95% [{draws[100]:+.3f}, {draws[3899]:+.3f}]")


main(sys.argv[1:])
