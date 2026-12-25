#!/usr/bin/env python3
"""Pilot: does one cheap closed-book question tell us which repo facts a model needs?

A fact is an obligation mined from git history: "commits that touch T also touch C".
Facts come from the oldest 80% of commits. Everything is scored on the newest 20%,
by exact path, with no LLM judge.

  gate   ask once per fact, on the newest training commit that obeyed it, with no
         facts shown; the fact is a GAP if the model does not name C
  test   on later commits, ask with: none / all facts / gap facts / placebo
         (placebo = same sentences with companions from other facts)

usage: gap_pilot.py mine REPO
       gap_pilot.py run REPO --cmd 'MODEL COMMAND READING STDIN' --out FILE [--limit N]
       gap_pilot.py verdict FILE...
       gap_pilot.py wording REPO --cmd ... --out FILE   stage 1b: rule vs. base rate
       gap_pilot.py wording-verdict FILE...
       gap_pilot.py --test
See 2026-12-24-contribution.md for the kill criteria, fixed before the first run.
"""
import argparse, collections, concurrent.futures, json, random, re, shlex, subprocess, sys, tempfile

MAX_FILES, MIN_SUPPORT, MIN_CONF, MIN_LIFT = 30, 5, 0.6, 3.0
ARMS = ("none", "all", "gap", "placebo")


def commits(repo):
    """Oldest first: ("sha subject", set of paths). Bulk commits say nothing about pairs."""
    log = subprocess.run(["git", "-C", repo, "log", "--reverse", "--no-merges", "--no-renames",
                          "--name-only", "--format=%x00%H %s"], capture_output=True, check=True).stdout
    for block in log.decode("utf-8", "replace").split("\0")[1:]:
        subject, *files = block.split("\n")
        files = {f for f in files if f}
        if 2 <= len(files) <= MAX_FILES:
            yield subject, files


def triggers(path):
    parts = path.split("/")
    return [path] + ["/".join(parts[:n]) + "/" for n in range(1, len(parts))]


def touched(trigger, files, companion):
    return any(f != companion and (f == trigger or trigger.endswith("/") and f.startswith(trigger))
               for f in files)


def mine(history):
    """Best trigger per companion, by F1, above the support, confidence and lift floors."""
    seen, pair = collections.Counter(), collections.Counter()
    file_count = collections.Counter()
    for _, files in history:
        by_trigger = collections.defaultdict(set)
        for f in files:
            for t in triggers(f):
                by_trigger[t].add(f)
        file_count.update(files)
        for t, members in by_trigger.items():
            seen[t] += 1
            for c in files:
                if members != {c}:
                    pair[t, c] += 1
    alone = collections.Counter()  # commits where C was the only thing under T
    for _, files in history:
        for c in files:
            for t in triggers(c):
                if not touched(t, files, c):
                    alone[t, c] += 1
    best = {}
    for (t, c), n in pair.items():
        exposed = seen[t] - alone[t, c]
        conf = n / exposed
        if n < MIN_SUPPORT or conf < MIN_CONF or conf < MIN_LIFT * file_count[c] / len(history):
            continue
        f1 = 2 * n / (exposed + file_count[c])
        if (f1, t) > best.get(c, (0, ""))[:2]:
            best[c] = (f1, t, n, exposed)
    return [{"trigger": t, "companion": c, "support": n, "exposed": e}
            for c, (_, t, n, e) in sorted(best.items())]


def sentence(fact, companion=None):
    what = "any file under " if fact["trigger"].endswith("/") else ""
    return f"- Changes to {what}{fact['trigger']} also need an update to {companion or fact['companion']}."


def prompt(repo_name, subject, shown, facts):
    rules = "\nRepository facts:\n" + "\n".join(facts) + "\n" if facts else ""
    return (f"Repository: {repo_name}\nA commit titled \"{subject}\" edits these files:\n"
            + "\n".join(sorted(shown)) + f"\n{rules}\nWhich other files in this repository must the "
            "same commit also update? List only files you are confident about, one repository-relative "
            "path per line, at most 5. If none, answer NONE. No explanation.")


def paths(answer):
    return {re.sub(r"^[\s*`-]+|[\s`]+$", "", line) for line in answer.splitlines()[:20]} - {"", "NONE"}


def placebo(live, facts, rng):
    """Same sentences, with companions that no live fact names, so the text loads but is wrong."""
    true = {f["companion"] for f in live}
    out = []
    for f in live:
        pool = [g["companion"] for g in facts if g["companion"] not in true] or ["LICENSE"]
        out.append(sentence(f, rng.choice(pool)))
    return out


def tree(repo, sha):
    out = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", "-z", sha],
                         capture_output=True, check=True).stdout
    return set(out.decode("utf-8", "replace").split("\0"))


def build(history, limit, repo=None, seed=0):
    cut = int(len(history) * 0.8)
    if repo:  # drop companions already deleted or renamed by the end of training
        alive = tree(repo, history[cut - 1][0].split(" ", 1)[0])
        shas = {(s.split(" ", 1)[1], frozenset(fs)): s.split(" ", 1)[0] for s, fs in history}
        history = [(s.split(" ", 1)[1], fs) for s, fs in history]
    train, held = history[:cut], history[cut:]
    facts, cases, rng = mine(train), [], random.Random(seed)
    if repo:
        facts = [f for f in facts if f["companion"] in alive]
    for i, fact in enumerate(facts):
        t, c = fact["trigger"], fact["companion"]
        fact["gate"] = next(((s, sorted(fs - {c})) for s, fs in reversed(train)
                             if c in fs and touched(t, fs, c)), None)
        hits = [(s, fs) for s, fs in held if touched(t, fs, c)]
        obeyed = [h for h in hits if c in h[1]]
        broken = [h for h in hits if c not in h[1]]
        for due, pool in ((True, obeyed), (False, broken)):
            for s, fs in rng.sample(pool, min(2, len(pool))):
                cases.append({"fact": i, "due": due, "subject": s, "shown": sorted(fs - {c}),
                              "sha": shas[s, frozenset(fs)] if repo else None})
    rng.shuffle(cases)
    return facts, cases[:limit]


def run(repo_name, facts, cases, ask, seed=0):
    rng = random.Random(seed)
    live = [[i for i, f in enumerate(facts) if touched(f["trigger"], case["shown"], f["companion"])
             and f["companion"] not in case["shown"]] for case in cases]
    used = sorted(set().union(*live))  # probe every fact any arm could show
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        gates = list(pool.map(lambda i: ask(prompt(repo_name, *facts[i]["gate"], [])), used))
        for i, answer in zip(used, gates):
            facts[i]["gap"] = facts[i]["companion"] not in paths(answer)
        jobs = []
        for case, indexes in zip(cases, live):
            here = [facts[i] for i in indexes]
            texts = {"none": [], "all": [sentence(f) for f in here],
                     "gap": [sentence(f) for f in here if f["gap"]],
                     "placebo": placebo(here, facts, rng)}
            for arm in ARMS:
                jobs.append((case, arm, texts[arm]))
        # Identical prompts (an arm with no facts) share one answer, so noise is not an effect.
        prompts = [prompt(repo_name, c["subject"], c["shown"], text) for c, _, text in jobs]
        answers = dict(zip(dict.fromkeys(prompts), pool.map(ask, dict.fromkeys(prompts))))
    rows = []
    for (case, arm, text), p in zip(jobs, prompts):
        fact = facts[case["fact"]]
        rows.append({"fact": case["fact"], "gap": fact["gap"], "due": case["due"], "arm": arm,
                     "named": fact["companion"] in paths(answers[p]), "factChars": sum(map(len, text))})
    return rows


def base_rate(fact):
    what = "any file under " if fact["trigger"].endswith("/") else ""
    return (f"- {fact['support']} of {fact['exposed']} past commits that changed {what}{fact['trigger']} also "
            f"updated {fact['companion']}. Decide from the title and files whether this one needs it.")


def run_wording(repo_name, facts, cases, ask):
    """Stage 1b: the same facts as nothing, as a rule, and as a base rate."""
    jobs = []
    for case in cases:
        here = [f for f in facts if touched(f["trigger"], case["shown"], f["companion"])
                and f["companion"] not in case["shown"]]
        for arm, say in (("none", None), ("rule", sentence), ("rate", base_rate)):
            text = [say(f) for f in here] if say else []
            jobs.append((case, arm, prompt(repo_name, case["subject"], case["shown"], text)))
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        unique = dict.fromkeys(p for _, _, p in jobs)
        answers = dict(zip(unique, pool.map(ask, unique)))
    return [{"fact": c["fact"], "due": c["due"], "arm": arm,
             "named": facts[c["fact"]]["companion"] in paths(answers[p])} for c, arm, p in jobs]


def wording_verdict(files):
    groups = collections.defaultdict(list)
    for name in files:
        for r in json.load(open(name))["rows"]:
            groups[name, r["fact"]].append(r)

    def measure(rows):
        def r(arm, due):
            return rate([x for x in rows if x["arm"] == arm and x["due"] is due]) or 0.0
        out = {}
        for arm in ("rule", "rate"):
            out[arm + "RecallGain"] = r(arm, True) - r("none", True)
            out[arm + "FalseAlarmRise"] = r(arm, False) - r("none", False)
            out[arm + "Net"] = out[arm + "RecallGain"] - out[arm + "FalseAlarmRise"]
        return out

    point, rng, keys = measure([r for g in groups.values() for r in g]), random.Random(0), sorted(groups)
    draws = [measure([x for k in rng.choices(keys, k=len(keys)) for x in groups[k]]) for _ in range(2000)]
    ci = {k: [round(sorted(d[k] for d in draws)[i], 3) for i in (50, 1949)] for k in point}
    return {**{k: {"value": round(v, 3), "ci95": ci[k]} for k, v in point.items()},
            "passed": {"A base rate raises false alarms at most 20 points": point["rateFalseAlarmRise"] <= 0.2,
                       "B net gain at least 40 points, interval above 20":
                           point["rateNet"] >= 0.4 and ci["rateNet"][0] > 0.2}}


def rate(rows):
    return round(sum(r["named"] for r in rows) / len(rows), 3) if rows else None


def summarize(rows):
    out = {"cases": len(rows) // len(ARMS), "facts": len({r["fact"] for r in rows}),
           "gapFacts": len({r["fact"] for r in rows if r["gap"]})}
    for arm in ARMS:
        mine_ = [r for r in rows if r["arm"] == arm]
        out[arm] = {"recallWhenDue": rate([r for r in mine_ if r["due"]]),
                    "falseAlarmWhenNotDue": rate([r for r in mine_ if not r["due"]]),
                    "factChars": sum(r["factChars"] for r in mine_)}
    for name, flag in (("gapFactsOnly", True), ("knownFactsOnly", False)):
        part = [r for r in rows if r["gap"] is flag and r["due"]]
        out[name] = {arm: rate([r for r in part if r["arm"] == arm]) for arm in ("none", "all", "placebo")}
    return out


def verdict(files):
    """Pool the runs and apply the four criteria from 2026-12-24-contribution.md."""
    rows = []
    for name in files:
        rows += [{**r, "key": (name, r["fact"])} for r in json.load(open(name))["rows"]]
    probed = {(n, i): f["gap"] for n in files for i, f in enumerate(json.load(open(n))["facts"]) if "gap" in f}

    def measure(rows):
        def r(arm, due, gap=None):
            return rate([x for x in rows if x["arm"] == arm and x["due"] is due
                         and gap in (None, x["gap"])]) or 0.0
        gain = r("all", True) - r("none", True)
        chars = {arm: sum(x["factChars"] for x in rows if x["arm"] == arm) for arm in ARMS}
        return {"gainKept": (r("gap", True) - r("none", True)) / gain if gain > 0 else 0.0,
                "textKept": chars["gap"] / max(chars["all"], 1),
                "falseAlarmRise": r("gap", False) - r("none", False),
                "factOverPlacebo": r("all", True, True) - r("placebo", True, True)}

    point = measure(rows)
    # Cases of one fact are not independent, so resample facts, not cases.
    groups = collections.defaultdict(list)
    for x in rows:
        groups[x["key"]].append(x)
    rng, keys, draws = random.Random(0), sorted(groups), []
    for _ in range(2000):
        draws.append(measure([x for k in rng.choices(keys, k=len(keys)) for x in groups[k]]))
    ci = {k: [round(sorted(d[k] for d in draws)[i], 3) for i in (50, 1949)] for k in point}
    share = sum(probed.values()) / len(probed)
    passed = {"1 gap share 20-80%": 0.2 <= share <= 0.8,
              "2 keeps 90% of gain, at most 70% of text": point["gainKept"] >= 0.9 and point["textKept"] <= 0.7,
              "3 false alarms up at most 15 points": point["falseAlarmRise"] <= 0.15,
              "4 beats placebo by 20 points": point["factOverPlacebo"] >= 0.2}
    return {"probedFacts": len(probed), "gapShare": round(share, 3),
            **{k: {"value": round(v, 3), "ci95": ci[k]} for k, v in point.items()}, "passed": passed}


def self_check():
    # src/a* always needs gen/a.lock (a gap); src/b.py always needs tests/b.py (known).
    history = [(f"c{i}", {"src/a/x.py", "src/a/y.py", "gen/a.lock"} if i % 3 == 0 else
                {"src/b.py", "tests/b.py"} if i % 3 == 1 else {f"docs/{i}.md", f"misc/{i}.txt"})
               for i in range(90)]
    facts, cases = build(history, 100)
    by_companion = {f["companion"]: f for f in facts}
    assert by_companion["gen/a.lock"]["trigger"].startswith("src/a/"), by_companion
    assert "docs/2.md" not in by_companion

    def model(p):  # guesses test files, and otherwise only repeats what it is told
        told = re.findall(r"^- Changes to .* need an update to (\S+)\.$", p, re.M)
        return "\n".join(told + (["`tests/b.py`"] if "src/b.py" in p else [])) or "NONE"

    rows = run("demo", facts, cases, model)
    s = summarize(rows)
    assert by_companion["gen/a.lock"]["gap"] and not by_companion["tests/b.py"]["gap"]
    assert s["gapFactsOnly"]["none"] == 0 and s["gapFactsOnly"]["all"] == 1, s
    assert s["knownFactsOnly"]["none"] == 1, s
    assert s["gap"]["recallWhenDue"] == s["all"]["recallWhenDue"], s
    assert s["gap"]["factChars"] < s["all"]["factChars"], s
    assert s["gapFactsOnly"]["placebo"] == 0, s
    # A model that obeys rules blindly but ignores base rates nets nothing from either.
    w = run_wording("demo", facts, cases, model)
    assert all(r["named"] for r in w if r["arm"] == "rule" and r["due"]), w
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        json.dump({"rows": w}, f); f.flush()
        assert wording_verdict([f.name])["passed"] == {
            "A base rate raises false alarms at most 20 points": True,
            "B net gain at least 40 points, interval above 20": False}
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        json.dump({"rows": rows, "facts": facts}, f); f.flush()
        v = verdict([f.name])
    assert v["gainKept"]["value"] == 1 and v["factOverPlacebo"]["value"] == 1, v
    print("ok")


def main():
    if sys.argv[1:] == ["--test"]:
        return self_check()
    if sys.argv[1:2] == ["verdict"]:
        return print(json.dumps(verdict(sys.argv[2:]), indent=1))
    if sys.argv[1:2] == ["wording-verdict"]:
        return print(json.dumps(wording_verdict(sys.argv[2:]), indent=1))
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["mine", "run", "wording"]); ap.add_argument("repo")
    ap.add_argument("--cmd"); ap.add_argument("--out"); ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--name"); a = ap.parse_args()
    facts, cases = build(list(commits(a.repo)), a.limit, a.repo)
    if a.mode == "mine":
        due = sum(c["due"] for c in cases)
        print(f"{len(facts)} facts; {len(cases)} later cases ({due} due, {len(cases) - due} not due)")
        for f in facts[:40]:
            print(f"  {f['support']}/{f['exposed']}  {f['trigger']}  ->  {f['companion']}")
        return
    empty = tempfile.mkdtemp()  # nothing to read, so the answer is closed-book

    def ask(p):
        r = subprocess.run(shlex.split(a.cmd), input=p, capture_output=True, text=True, cwd=empty, timeout=300)
        if r.returncode or not r.stdout.strip():
            raise RuntimeError(f"model command failed: {r.stderr[-300:]}")  # never score a crash as a miss
        return r.stdout

    name = a.name or a.repo.rstrip("/").split("/")[-1]
    if a.mode == "wording":
        rows = run_wording(name, facts, cases, ask)
        return open(a.out, "w").write(json.dumps({"cmd": a.cmd, "rows": rows, "facts": facts}, indent=1))
    rows = run(name, facts, cases, ask)
    result = {"cmd": a.cmd, "summary": summarize(rows), "rows": rows, "facts": facts}
    open(a.out, "w").write(json.dumps(result, indent=1))
    print(json.dumps(result["summary"], indent=1))


if __name__ == "__main__":
    main()
