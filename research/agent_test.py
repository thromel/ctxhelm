#!/usr/bin/env python3
"""Real agents with repository access. Criteria: 2026-12-24-contribution.md, stage 2.

  tool     find the files a later commit changed: agent alone vs. agent with ctxhelm
  wording  stage 1b again, but the agent can read and search the repository

Each run gets the parent snapshot, read-only tools, and no user or project settings.

usage: agent_test.py {tool,wording} REPO --out FILE [--limit N] [--budget USD]
                     [--claude PATH] [--ctxhelm PATH] [--model ID]
       agent_test.py verdict {tool,wording} FILE...
       agent_test.py --test
"""
import argparse, collections, concurrent.futures, json, os, random, stat, subprocess, sys, tempfile

import gap_pilot as g

READ_ONLY = "Read,Grep,Glob"
TOOL_ASK = ('A commit titled "{subject}" is about to be made in this repository. Inspect the code and '
            "decide which existing files it must change. Do not edit anything. End your answer with a line "
            "FILES: followed by one repository-relative path per line and nothing after them.")
WORDING_ASK = ("\n\nYou can read and search the repository. Do not edit anything. End your answer with a line "
               "FILES: followed by one path per line, or NONE.")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout


def snapshot(repo, sha, where):
    """Checkout of the parent commit with no ref to anything later."""
    parent = git(repo, "rev-parse", sha + "^").strip()
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", repo, where], check=True)
    git(where, "checkout", "-q", "--detach", parent)
    git(where, "remote", "remove", "origin")
    for ref in git(where, "for-each-ref", "--format=%(refname)").split():
        git(where, "update-ref", "-d", ref)
    for name in ("ORIG_HEAD", "FETCH_HEAD", "logs"):
        subprocess.run(["rm", "-rf", os.path.join(where, ".git", name)], check=True)


def listed(answer):
    return g.paths(answer.rsplit("FILES:", 1)[1].strip()) if "FILES:" in answer else set()


class Agent:
    def __init__(self, a):
        self.a, self.spent = a, 0.0

    def __call__(self, cwd, ask, with_ctxhelm=False):
        # Checked before each run, so runs already in flight can pass the limit slightly.
        if self.spent >= self.a.budget:
            raise RuntimeError(f"stopped at the ${self.a.budget} limit")
        cmd = [self.a.claude, "-p", "--model", self.a.model, "--output-format", "json", "--setting-sources", "",
               "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands", "--tools", READ_ONLY]
        env, allowed = dict(os.environ), READ_ONLY
        if with_ctxhelm:
            home = tempfile.mkdtemp()
            env["CTXHELM_HOME"] = home
            before = set(git(cwd, "status", "--porcelain").splitlines())
            subprocess.run([self.a.ctxhelm, "setup", "repo", "--repo", cwd], env=env, check=True, capture_output=True)
            assert set(git(cwd, "status", "--porcelain").splitlines()) != before, "setup wrote nothing"
            server = {"mcpServers": {"ctxhelm": {"command": self.a.ctxhelm, "args": ["serve-mcp"],
                                                 "env": {"CTXHELM_HOME": home}}}}
            guidance = open(os.path.join(cwd, "AGENTS.md")).read()
            start = guidance.index("<!-- ctxhelm:start -->")  # only the section ctxhelm manages
            cmd += ["--mcp-config", json.dumps(server), "--append-system-prompt", guidance[start:]]
            allowed += ",mcp__ctxhelm"
        cmd += ["--allowedTools", allowed]
        r = subprocess.run(cmd, input=ask, capture_output=True, text=True, cwd=cwd, env=env, timeout=900)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            raise RuntimeError(f"agent failed: {(r.stderr or r.stdout)[-300:]}")
        self.spent += out.get("total_cost_usd") or 0
        if r.returncode or out.get("is_error"):
            raise RuntimeError(f"agent failed: {str(out)[-300:]}")
        return {"files": sorted(listed(out["result"])), "answered": "FILES:" in out["result"],
                "turns": out.get("num_turns"), "usd": out.get("total_cost_usd")}


def tool_cases(repo, limit):
    history = list(g.commits(repo))
    pool = [(s, fs) for s, fs in history[int(len(history) * 0.8):] if len(fs) <= 8]
    random.Random(0).shuffle(pool)
    for s, fs in pool:
        if limit <= 0:
            return
        sha, subject = s.split(" ", 1)
        target = sorted(fs & g.tree(repo, sha + "^"))
        if len(target) >= 2:
            limit -= 1
            yield {"sha": sha, "subject": subject, "target": target}


def jobs_for(a, repo):
    if a.mode == "tool":
        for case in tool_cases(repo, a.limit):
            ask = TOOL_ASK.format(subject=case["subject"])
            yield case, [("alone", ask, False), ("ctxhelm", ask, True)]
        return
    facts, cases = g.build(list(g.commits(repo)), a.limit, repo)
    name = os.path.basename(repo.rstrip("/"))
    for case in cases:
        here = [f for f in facts if g.touched(f["trigger"], case["shown"], f["companion"])
                and f["companion"] not in case["shown"]]
        case["companion"] = facts[case["fact"]]["companion"]
        yield case, [(arm, g.prompt(name, case["subject"], case["shown"], [say(f) for f in here] if say else [])
                      + WORDING_ASK, False)
                     for arm, say in (("none", None), ("rule", g.sentence), ("rate", g.base_rate))]


def run(a):
    repo, agent, rows, errors = os.path.abspath(a.repo), Agent(a), [], []
    if os.path.exists(a.out):  # resume: keep finished runs, try only the failed ones again
        old = json.load(open(a.out))
        rows, agent.spent = old["rows"], old["usd"]
    done = {(r["sha"], r.get("fact"), r["arm"]) for r in rows}

    def one(job):
        case, arm, ask, with_ctxhelm = job
        with tempfile.TemporaryDirectory() as tmp:
            where = os.path.join(tmp, os.path.basename(repo))
            snapshot(repo, case["sha"], where)
            return {**case, "arm": arm, **agent(where, ask, with_ctxhelm)}

    jobs = [(case, *arm) for case, arms in jobs_for(a, repo) for arm in arms
            if (case["sha"], case.get("fact"), arm[0]) not in done]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for job, future in [(j, pool.submit(one, j)) for j in jobs]:
            try:
                rows.append(future.result())
            except Exception as e:
                errors.append({"sha": job[0]["sha"], "arm": job[1], "error": str(e)[-300:]})
    json.dump({"mode": a.mode, "model": a.model, "usd": round(agent.spent, 3), "errors": errors, "rows": rows},
              open(a.out, "w"), indent=1)
    print(f"{a.out}: {len(rows)} runs, {len(errors)} errors, ${agent.spent:.2f}")


def f1(row):
    hit = len(set(row["files"]) & set(row["target"]))
    return 2 * hit / (len(row["files"]) + len(row["target"]))


def interval(units, measure):
    rng, keys = random.Random(0), sorted(units)
    draws = sorted(measure([units[k] for k in rng.choices(keys, k=len(keys))]) for _ in range(4000))
    return round(measure(list(units.values())), 3), [round(draws[100], 3), round(draws[3899], 3)]


def verdict(mode, files):
    arms = ("alone", "ctxhelm") if mode == "tool" else ("none", "rule", "rate")
    cases, errors = collections.defaultdict(dict), 0
    for name in files:
        data = json.load(open(name))
        errors += len(data["errors"])
        for r in data["rows"]:
            cases[name, r["sha"], r.get("fact")][r["arm"]] = r
    whole = {k: v for k, v in cases.items() if set(v) == set(arms)}  # paired cases only
    out = {"pairedCases": len(whole), "droppedCases": len(cases) - len(whole), "errors": errors}
    for arm in arms:
        rows = [v[arm] for v in whole.values()]
        out[arm] = {k: round(sum(r[k] or 0 for r in rows) / len(rows), 3) for k in ("turns", "usd", "answered")}
    mean = lambda xs: sum(xs) / len(xs) if xs else 0.0
    if mode == "tool":
        for arm in arms:
            out[arm]["f1"] = round(mean([f1(v[arm]) for v in whole.values()]), 3)
        value, ci = interval(whole, lambda s: mean([f1(v["ctxhelm"]) - f1(v["alone"]) for v in s]))
        out["f1Gain"] = {"value": value, "ci95": ci}
        out["passed"] = {"C ctxhelm finds more of the right files (interval above 0)": ci[0] > 0}
        return out
    groups = collections.defaultdict(list)
    for (name, _, fact), v in whole.items():
        groups[name, fact].append(v)

    def net(arm):
        def measure(sample):
            rows = [v for group in sample for v in group]
            named = lambda x, due: mean([v[x]["companion"] in v[x]["files"] for v in rows if v[x]["due"] is due])
            return named(arm, True) - named("none", True) - (named(arm, False) - named("none", False))
        return measure

    for label, measure in (("ruleNet", net("rule")), ("rateNet", net("rate")),
                           ("rateMinusRule", lambda s: net("rate")(s) - net("rule")(s))):
        value, ci = interval(groups, measure)
        out[label] = {"value": value, "ci95": ci}
    out["passed"] = {"D base rate beats rule (interval above 0)": out["rateMinusRule"]["ci95"][0] > 0,
                     "E base rate beats no facts (interval above 0)": out["rateNet"]["ci95"][0] > 0}
    return out


FAKE = r'''#!/usr/bin/env python3
import json, os, re, sys
ask = sys.stdin.read()
assert not os.path.exists("later.txt"), "snapshot shows the future"
files = re.findall(r"need an update to (\S+)\.$", ask, re.M)
if "mcp__ctxhelm" in sys.argv[-1]:
    files = ["src/a.py", "gen/a.lock"]
print(json.dumps({"result": "ok\nFILES:\n" + ("\n".join(files) or "NONE"), "num_turns": 1, "total_cost_usd": 0.01}))
'''


def self_check():
    with tempfile.TemporaryDirectory() as tmp:
        repo, fake, helm = (os.path.join(tmp, n) for n in ("demo", "claude", "ctxhelm"))
        os.makedirs(repo + "/src"); os.makedirs(repo + "/gen")
        subprocess.run(["git", "init", "-q", repo], check=True)
        git(repo, "config", "user.name", "t"); git(repo, "config", "user.email", "t@example.invalid")
        for i in range(60):
            names = ["src/a.py", "gen/a.lock"] if i % 4 == 1 else ["src/b.py", f"src/n{i}.py"]
            if i == 58:
                names = ["src/a.py", "src/b.py"]  # the obligation does not apply here
            for n in names:
                open(f"{repo}/{n}", "a").write(f"{i}\n")
            git(repo, "add", "-A"); git(repo, "commit", "-qm", f"change {i}")
        open(repo + "/later.txt", "w").write("x"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "later")
        open(fake, "w").write(FAKE)
        open(helm, "w").write('#!/bin/sh\nprintf "<!-- ctxhelm:start -->use it" >> "$4/AGENTS.md"\n')
        for f in (fake, helm):
            os.chmod(f, os.stat(f).st_mode | stat.S_IXUSR)
        for mode in ("tool", "wording"):
            out = os.path.join(tmp, mode + ".json")
            run(argparse.Namespace(mode=mode, repo=repo, out=out, limit=4, budget=5.0, claude=fake, ctxhelm=helm, model="m"))
            v = verdict(mode, [out])
            assert v["errors"] == 0 and v["droppedCases"] == 0 and v["pairedCases"] > 1, (v, json.load(open(out))["errors"])
            if mode == "tool":
                assert v["alone"]["f1"] == 0 and v["ctxhelm"]["f1"] > 0, v
            else:
                assert v["ruleNet"]["value"] == 0 and v["rateNet"]["value"] == 0, v
        out = os.path.join(tmp, "stop.json")
        run(argparse.Namespace(mode="tool", repo=repo, out=out, limit=4, budget=0.0, claude=fake, ctxhelm=helm, model="m"))
        assert not json.load(open(out))["rows"], "ran past the budget"
    print("ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        self_check()
    elif sys.argv[1:2] == ["verdict"]:
        print(json.dumps(verdict(sys.argv[2], sys.argv[3:]), indent=1))
    else:
        ap = argparse.ArgumentParser()
        ap.add_argument("mode", choices=["tool", "wording"]); ap.add_argument("repo")
        ap.add_argument("--out", required=True); ap.add_argument("--limit", type=int, default=15)
        ap.add_argument("--budget", type=float, default=5.0); ap.add_argument("--claude", default="claude")
        ap.add_argument("--ctxhelm", default="ctxhelm"); ap.add_argument("--model", default="claude-haiku-5-5")
        run(ap.parse_args())
