#!/usr/bin/env python3
"""Kill test: do later commits silently undo bug fixes, and does "this line came
from a fix" predict it?

Walks history oldest-first and tracks every substantive line by (file, text):
  F adds a line -> R removes it (without re-adding it anywhere) -> a later fix
  commit adds the same text back to the same file  ==> "restored".

Criteria fixed before the first run (2026-12-24), on curl:
  volume: >= 30 (F, R, F2) events where F is a fix and R is not a declared revert
  signal: restore rate of fix-added lines >= 2x other lines, matched on line age

usage: mine_undone_fixes.py REPO [--events N]      self-check: --test
"""
import collections, json, random, re, subprocess, sys

FIX = re.compile(r"\b(fix(es|ed|ing)?|bug|regression|crash(es|ed)?|leak(s|ed)?|"
                 r"overflow|use-after-free|null deref\w*|race condition|CVE-\d+)\b", re.I)
NOT_FIX = re.compile(r"\b(typos?|spelling|comments?|whitespace|indent\w*|warnings?|"
                     r"docs?|checksrc|formatting)\b", re.I)
REVERT = re.compile(r"^revert\b|this reverts commit", re.I | re.M)
CODE = re.compile(r"\.(c|h|cc|cpp|hpp|rs|py|js|ts|tsx|java|kt|go|rb|swift|m|mm)$")
AGES = [30, 180, 730, 10**9]  # days


def is_fix(msg):
    subject = msg.split("\n", 1)[0]
    return bool(FIX.search(subject)) and not NOT_FIX.search(subject)


def substantive(s):
    # ponytail: text identity, so a reworded restore is missed (undercounts);
    # use AST or blame tracking if the effect survives this.
    return len(s) >= 15 and re.search(r"[A-Za-z]{3}", s) and not re.match(
        r"(//|/\*|\*|#\s*(include|endif|else|if|ifdef|ifndef)|import |use |from )", s)


def commits(repo):
    p = subprocess.Popen(
        ["git", "-C", repo, "log", "--reverse", "--topo-order", "--no-merges", "--no-renames",
         "--no-ext-diff", "--no-color", "-p", "-U0", "--format=%x01%H%x02%ct%x02%B%x03"],
        stdout=subprocess.PIPE, text=True, errors="replace")
    head = None; path = None; in_msg = False; msg = []; adds = []; dels = []
    in_hunk = False
    for line in p.stdout:
        line = line.rstrip("\n")
        if line.startswith("\x01"):
            if head: yield (*head, "\n".join(msg), adds, dels)
            sha, ts, first = line[1:].split("\x02", 2)
            head = (sha, int(ts)); adds, dels, path, in_hunk = [], [], None, False
            in_msg = not first.endswith("\x03"); msg = [first.rstrip("\x03")]
        elif in_msg:
            in_msg = not line.endswith("\x03"); msg.append(line.rstrip("\x03"))
        elif line.startswith("diff --git "):
            in_hunk = False
            m = re.search(r" b/(.*)$", line); path = m and m.group(1)
            if path and not CODE.search(path): path = None
        elif line.startswith("@@"): in_hunk = True
        elif in_hunk and path and line[:1] in "+-":
            s = line[1:].strip()
            if substantive(s): (adds if line[0] == "+" else dels).append((path, s))
    if head: yield (*head, "\n".join(msg), adds, dels)
    if p.wait(): sys.exit("git log failed")


def mine(stream):
    live, gone = {}, {}
    n = collections.Counter(); restored = collections.Counter(); events = {}
    for sha, ts, msg, adds, dels in stream:
        fix, revert = is_fix(msg), bool(REVERT.search(msg))
        added_text = {s for _, s in adds}
        for key in set(dels):
            if key[1] in added_text: continue            # moved or re-indented
            o = live.pop(key, None)
            if o and not revert and o[0] != sha:
                age = next(i for i, d in enumerate(AGES) if (ts - o[1]) / 86400 <= d)
                gone[key] = (o, sha, age); n[o[2], age] += 1
        for key in set(adds):
            g = gone.pop(key, None)
            if g and (fix or revert):
                o, r, age = g
                restored[o[2], age] += 1
                if o[2]: events.setdefault((o[0], r, sha), []).append(key)
            live.setdefault(key, (sha, ts, fix))
    return n, restored, events


def report(n, restored, events):
    rows, exp = [], 0.0
    for i, d in enumerate(AGES):
        f, o = n[True, i], n[False, i]
        rf, ro = restored[True, i] / f if f else 0, restored[False, i] / o if o else 0
        exp += f * ro
        rows.append({"age_days_max": d, "fix_removed": f, "fix_restored_pct": round(100 * rf, 2),
                     "other_removed": o, "other_restored_pct": round(100 * ro, 2)})
    got = sum(restored[True, i] for i in range(len(AGES)))
    return {"events": len(events), "fix_lines_removed": sum(n[True, i] for i in range(len(AGES))),
            "fix_lines_restored": got, "age_matched_lift": round(got / exp, 2) if exp else None,
            "by_age": rows}


def test():
    k = ("a.c", "if(len > sizeof(buf)) return ERR;"); k2 = ("a.c", "int unrelated = compute();")
    day = 86400
    s = [("f1", 0, "fix overflow in parser", [k], []), ("x0", 1, "add feature", [k2], []),
         ("r1", 5 * day, "simplify parser", [], [k, k2]), ("f2", 9 * day, "parser: fix crash", [k], [])]
    n, r, e = mine(s)
    assert list(e) == [("f1", "r1", "f2")] and r[True, 0] == 1 and r[False, 0] == 0 and n[False, 0] == 1
    s[2] = ("r1", 5 * day, "Revert \"fix overflow\"", [], [k]); assert not mine(s)[2]
    s[2] = ("r1", 5 * day, "move code", [("b.c", k[1])], [k]); assert not mine(s)[2]
    assert is_fix("url: fix crash on empty host") and not is_fix("docs: fix typo")
    print("ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]: sys.exit(test())
    n, r, ev = mine(commits(sys.argv[1]))
    print(json.dumps(report(n, r, ev), indent=1))
    if "--events" in sys.argv:
        k = int(sys.argv[sys.argv.index("--events") + 1])
        for (f, rm, f2), keys in random.Random(0).sample(sorted(ev.items()), min(k, len(ev))):
            print(json.dumps({"fix": f[:10], "removed_by": rm[:10], "restored_by": f2[:10],
                              "lines": [list(x) for x in keys[:3]], "n": len(keys)}))
