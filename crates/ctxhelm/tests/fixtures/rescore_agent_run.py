"""Turn the archived phase 322 report into a well-formed v2 checker fixture.

usage: rescore_agent_run.py REPORT RUNNER_SCRIPT OUTPUT [--keep-retries]
The lane numbers came from retried runs, so the output is test data, not evidence.
"""
import hashlib, json, pathlib, sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4] / "scripts"))
from agent_run_scoring import PRIMARY_LANE, compare_lanes, outcome_claim, primary, summarize_lanes


def strip_retries(value):
    if isinstance(value, dict):
        for key in ("retryCost", "retryAttempted", "bestLane"):
            value.pop(key, None)
        value = value.values()
    if not isinstance(value, (str, int, float, type(None))):
        for item in value:
            strip_retries(item)


def efficiency(base, lane):
    """Same fields the runner writes, from per-lane totals."""
    pairs = {"TargetReadCoverage": "averageTargetReadCoverage", "ReadFileCount": "readFileCount",
             "IrrelevantReadCount": "irrelevantReadCount", "TargetReadPrecision": "targetReadPrecision",
             "IrrelevantReadRate": "irrelevantReadRate"}
    get = lambda row, key: row.get(key, row.get("targetReadCoverage"))
    out = {"analysisAvailable": True, "baselineLane": "baseline", "efficientCtxhelmLane": PRIMARY_LANE}
    for name, key in pairs.items():
        out["baseline" + name], out["efficient" + name] = get(base, key), get(lane, key)
    diff = lambda name: out["efficient" + name] - out["baseline" + name]
    recovered = lane["targetReadCount"] - base["targetReadCount"]
    out.update(
        targetReadCoverageDelta=diff("TargetReadCoverage"), targetReadPrecisionDelta=diff("TargetReadPrecision"),
        irrelevantReadRateDelta=diff("IrrelevantReadRate"), extraReadFileCount=diff("ReadFileCount"),
        extraIrrelevantReadCount=diff("IrrelevantReadCount"), recoveredTargetReadCount=recovered,
        extraReadsPerRecoveredTarget=diff("ReadFileCount") / recovered if recovered > 0 else 0.0,
        extraIrrelevantReadsPerRecoveredTarget=diff("IrrelevantReadCount") / recovered if recovered > 0 else 0.0)
    return out


report_path, runner, output, *flags = sys.argv[1:]
report = json.loads(pathlib.Path(report_path).read_text())
report["runner"].update(contractVersion="ctxhelm-agent-run-codex-runner-v2",
                        scriptSha256=hashlib.sha256(pathlib.Path(runner).read_bytes()).hexdigest())
if "--keep-retries" not in flags:
    strip_retries(report)
for task in report["tasks"]:
    baseline = next(lane for lane in task["lanes"] if lane["lane"] == "baseline")
    rows = compare_lanes(baseline, [lane for lane in task["lanes"] if lane is not baseline])
    headline = primary(rows)
    lane = next(lane for lane in task["lanes"] if lane["lane"] == PRIMARY_LANE)
    task["comparison"].update({k: v for k, v in headline.items() if k not in ("lane", "comparable")},
                              primaryLane=PRIMARY_LANE, laneComparisons=rows,
                              readEfficiency=efficiency(baseline["metrics"], lane["metrics"]))
rows = [task["comparison"] for task in report["tasks"]]
total = report["aggregate"]
for field in ("targetCoverageDelta", "targetReadCoverageDelta"):
    total[field + "Average"] = sum(row[field] for row in rows) / len(rows)
for field in ("irrelevantReadDelta", "commandExecutionDelta", "readFileDelta"):
    total[field + "Sum"] = sum(row[field] for row in rows)
by_lane = {row["lane"]: row for row in total["laneSummaries"]}
total.update(primaryLane=PRIMARY_LANE, laneComparisons=summarize_lanes(rows),
             outcomeClaim=outcome_claim(True, total["targetReadCoverageDeltaAverage"]),
             readEfficiency=efficiency(by_lane["baseline"], by_lane[PRIMARY_LANE]))
pathlib.Path(output).write_text(json.dumps(report, indent=2))
