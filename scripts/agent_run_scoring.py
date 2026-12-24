"""Outcome scoring shared by the agent-run harnesses and the proof checker.

Every ctxhelm lane is compared with the baseline. The headline is always
PRIMARY_LANE, chosen before any run: it is the flow ctxhelm tells agents to use.
Never pick the headline lane from its results.

The runner fingerprint covers only the harness script, so bump
runner_contract_version there when scoring changes.
"""

PRIMARY_LANE = "ctxhelm-plan"

# report field -> (lane metric, sign that makes a positive delta favour ctxhelm)
DELTAS = {
    "targetCoverageDelta": ("targetCoverage", 1),
    "targetReadCoverageDelta": ("targetReadCoverage", 1),
    "irrelevantReadDelta": ("irrelevantReadCount", -1),
    "commandExecutionDelta": ("commandExecutionCount", -1),
    "readFileDelta": ("readFileCount", -1),
}


def eligible(lane):
    return bool(lane.get("evaluationEligible", lane.get("status") == "passed"))


def outcome_claim(comparable, target_read_delta):
    """Only target reads decide the claim. Fewer reads cannot offset missed targets."""
    if not comparable:
        return "insufficient_comparable_lanes"
    if target_read_delta > 1e-9:
        return "ctxhelm_improved"
    if target_read_delta < -1e-9:
        return "ctxhelm_regressed"
    return "ctxhelm_matched"


def compare_lanes(baseline, ctxhelm_lanes):
    """One entry per ctxhelm lane. Deltas are zero when the pair is not comparable."""
    base = baseline.get("metrics", {})
    rows = []
    for lane in ctxhelm_lanes:
        comparable = eligible(baseline) and eligible(lane)
        metrics = lane.get("metrics", {})
        row = {"lane": lane.get("lane"), "comparable": comparable}
        for field, (metric, sign) in DELTAS.items():
            delta = sign * ((metrics.get(metric) or 0) - (base.get(metric) or 0))
            row[field] = delta if comparable else 0
        row["outcomeClaim"] = outcome_claim(comparable, row["targetReadCoverageDelta"])
        rows.append(row)
    return rows


def primary(rows):
    return next(row for row in rows if row["lane"] == PRIMARY_LANE)


def summarize_lanes(comparisons):
    """Average each lane's target-read delta over the tasks where it was comparable."""
    by_lane = {}
    for comparison in comparisons:
        for row in comparison.get("laneComparisons", []):
            by_lane.setdefault(row["lane"], []).append(row)
    summary = []
    for lane, rows in sorted(by_lane.items()):
        deltas = [row["targetReadCoverageDelta"] for row in rows if row["comparable"]]
        average = sum(deltas) / len(deltas) if deltas else 0.0
        summary.append({
            "lane": lane,
            "comparableTaskCount": len(deltas),
            "targetReadCoverageDeltaAverage": average,
            "improvedTaskCount": sum(delta > 1e-9 for delta in deltas),
            "regressedTaskCount": sum(delta < -1e-9 for delta in deltas),
            "outcomeClaim": outcome_claim(bool(deltas), average),
        })
    return summary


def _self_check():
    def lane(name, coverage, reads=1, ok=True):
        return {"lane": name, "evaluationEligible": ok,
                "metrics": {"targetReadCoverage": coverage, "irrelevantReadCount": reads}}

    def score(base, plan, brief):
        return compare_lanes(base, [lane("ctxhelm-brief", brief), plan])

    lost = score(lane("baseline", 1.0), lane(PRIMARY_LANE, 0.0, reads=0), 1.0)
    won = score(lane("baseline", 0.0), lane(PRIMARY_LANE, 1.0), 0.0)
    # Fewer irrelevant reads, or a better secondary lane, must not hide a loss.
    assert primary(lost)["outcomeClaim"] == "ctxhelm_regressed"
    assert primary(won)["outcomeClaim"] == "ctxhelm_improved"
    # One win and one loss cancel out.
    totals = summarize_lanes([{"laneComparisons": lost}, {"laneComparisons": won}])
    assert primary(totals)["outcomeClaim"] == "ctxhelm_matched"
    assert primary(totals)["regressedTaskCount"] == primary(totals)["improvedTaskCount"] == 1
    # A crashed baseline is not a ctxhelm win.
    crashed = primary(score(lane("baseline", 0.0, ok=False), lane(PRIMARY_LANE, 1.0), 1.0))
    assert crashed["outcomeClaim"] == "insufficient_comparable_lanes"
    assert crashed["targetReadCoverageDelta"] == 0


if __name__ == "__main__":
    _self_check()
    print("ok")
