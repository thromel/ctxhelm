"""Exploratory checks run AFTER mine_undone_fixes.py failed its fixed criterion.
usage: python3 research/sensitivity.py CURL_REPO"""
import re, sys
import mine_undone_fixes as m
cs=list(m.commits(sys.argv[1]))
base=m.is_fix
strict=re.compile(r"\b(crash|overflow|use-after-free|leak|regression|CVE-\d+|null deref|race condition|double.free|infinite loop|hang)",re.I)
small={c[0] for c in cs if len(c[3])<=20}
def go(name,f,stream=cs):
    m.is_fix=f; r=m.report(*m.mine(stream)); print(name,{k:r[k] for k in("events","fix_lines_removed","fix_lines_restored","age_matched_lift")})
go("prereg",base)
go("strict-severity",lambda x:bool(strict.search(x.split("\n")[0])) and base(x))
go("body-Fixes#",lambda x:bool(re.search(r"^(fixes|closes|bug:|reported-by)",x,re.I|re.M)))
print("--- excluding bulk-undo commit 4a5aa6682d")
cs2=[c for c in cs if not c[0].startswith("4a5aa6682d")]
body=lambda x:bool(re.search(r"^(fixes|closes|bug:|reported-by)",x,re.I|re.M))
go("prereg",base,cs2); go("body-Fixes#",body,cs2)
print("--- same, declared reverts no longer count as restores")
cs3=[c for c in cs2 if not m.REVERT.search(c[2])]
go("prereg",base,cs3); go("body-Fixes#",body,cs3)
print("--- body label by era (confound: tag only became habitual later)")
import datetime
for a,b in((0,2010),(2010,2016),(2016,2030)):
    y=lambda c:datetime.datetime.fromtimestamp(c[1]).year
    era=[c for c in cs2 if a<=y(c)<b]
    print(a,b,"tagged share",round(sum(body(c[2]) for c in era)/len(era),2),end=" "); go("body",body,era)
print("--- commit-level alarm precision (would a guard's warning have been right?)")
for name,f in(("prereg",base),("body-Fixes#",body)):
    m.is_fix=f; live={}; warned=set()
    for sha,ts,msg,adds,dels in cs2:
        at={s for _,s in adds}
        if any(live.get(k) for k in dels if k[1] not in at) and not m.REVERT.search(msg): warned.add(sha)
        for k in dels: live.pop(k,None)
        for k in adds: live.setdefault(k,f(msg))
    ev=m.mine(cs2)[2]; hit={r for _,r,_ in ev}
    print(name,"commits warned",len(warned),"later restored",len(hit&warned),f"{100*len(hit&warned)/len(warned):.1f}%")
