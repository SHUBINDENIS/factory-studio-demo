"""Deterministic aggregate monitoring demo; no integrations or external dependencies."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from html import escape
import json
import math
from pathlib import Path
import statistics
import sys

MIN_BASELINE = 3
MIN_ROWS_RATIO = 0.60
NULL_DELTA = 0.15
MEAN_DELTA = 0.35
MEAN_FLOOR = 0.10
CATEGORIES = ("partition_missing", "baseline_insufficient", "volume_drop", "null_spike", "mean_shift", "healthy")
SEVERITY = {"partition_missing": "critical", "volume_drop": "critical", "null_spike": "warning",
            "mean_shift":"warning", "baseline_insufficient":"inspect", "healthy":"ok"}


@dataclass(frozen=True)
class Aggregate:
    rows: int
    nulls: int
    mean: float | None

    @classmethod
    def from_record(cls, doc):
        if not isinstance(doc, dict) or set(doc) != {"rows", "nulls", "mean"}:
            raise ValueError("aggregate requires exactly rows, nulls and mean")
        rows, nulls, mean = doc["rows"], doc["nulls"], doc["mean"]
        if type(rows) is not int or type(nulls) is not int or not 0 <= nulls <= rows <= 10**12:
            raise ValueError("aggregate requires bounded integer counts with 0 <= nulls <= rows")
        if rows == nulls:
            if mean is not None:
                raise ValueError("empty or all-null aggregates cannot have a mean")
        elif type(mean) not in (int, float) or not -10**12 <= mean <= 10**12 or not math.isfinite(mean):
            raise ValueError("non-null rows require a bounded finite mean")
        return cls(rows, nulls, mean)

    @property
    def null_rate(self):
        return self.nulls / self.rows if self.rows else None

    def as_record(self):
        return {"rows": self.rows, "nulls": self.nulls, "mean": self.mean}


def parse_cases(doc):
    if not isinstance(doc, dict) or set(doc) != {"synthetic", "cases"} or doc["synthetic"] is not True:
        raise ValueError("this demo accepts only explicitly synthetic fixtures")
    raw_cases = doc["cases"]
    if not isinstance(raw_cases, list) or not 1 <= len(raw_cases) <= 500:
        raise ValueError("cases must be a non-empty bounded list")
    seen, cases = set(), []
    for case in raw_cases:
        if not isinstance(case, dict) or set(case) != {"id", "baseline", "current", "expected"}:
            raise ValueError("each case requires id, baseline, current and expected")
        name, history, latest, expected = (case[k] for k in ("id", "baseline", "current", "expected"))
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or name in seen:
            raise ValueError("case ids must be nonempty and unique")
        if not isinstance(history, list) or len(history) > 60:
            raise ValueError("baseline must be a bounded list")
        if expected not in CATEGORIES:
            raise ValueError("expected must be a known category")
        seen.add(name)
        cases.append((name, [Aggregate.from_record(x) for x in history],
                      Aggregate.from_record(latest) if latest is not None else None, expected))
    return cases


def collect_evidence(history, current):
    volume = [a.rows for a in history if a.rows]
    null_rates = [a.null_rate for a in history if a.rows]
    means = [a.mean for a in history if a.mean is not None]
    median = lambda xs: statistics.median(xs) if xs else None
    return {"partition_present": current is not None, "baseline_days": len(volume), "median_rows": median(volume),
            "median_null_rate": median(null_rates), "median_mean": median(means),
            "baseline_mean_days": len(means), "current": current.as_record() if current is not None else None,
            "current_null_rate": current.null_rate if current is not None else None}


def classify(evidence):
    """Primary alert, with precedence: partition, baseline, volume, nulls, mean."""
    if not evidence["partition_present"]:
        return "partition_missing"
    if evidence["baseline_days"] < MIN_BASELINE:
        return "baseline_insufficient"
    current = evidence["current"]
    if current["rows"] < evidence["median_rows"] * MIN_ROWS_RATIO:
        return "volume_drop"
    if evidence["current_null_rate"] - evidence["median_null_rate"] >= NULL_DELTA:
        return "null_spike"
    if current["mean"] is not None and evidence["baseline_mean_days"] >= MIN_BASELINE:
        base = evidence["median_mean"]
        if abs(current["mean"] - base) >= MEAN_DELTA * max(abs(base), MEAN_FLOOR):
            return "mean_shift"
    return "healthy"


def review(evidence, proposed):
    """Reconstruct decisions independently of classify(), from aggregate evidence."""
    def expected_category():
        sample = evidence["current"]
        if sample is None:
            return "partition_missing"
        base_rows = evidence["median_rows"]
        if evidence["baseline_days"] < MIN_BASELINE or base_rows is None or base_rows <= 0:
            return "baseline_insufficient"
        if sample["rows"] < base_rows * MIN_ROWS_RATIO:
            return "volume_drop"
        curr_null_rate = sample["nulls"] / sample["rows"]
        if curr_null_rate - evidence["median_null_rate"] >= NULL_DELTA:
            return "null_spike"
        old, new = evidence["median_mean"], sample["mean"]
        if evidence["baseline_mean_days"] >= MIN_BASELINE and old is not None and new is not None:
            if abs(old - new) >= max(MEAN_FLOOR, abs(old)) * MEAN_DELTA:
                return "mean_shift"
        return "healthy"
    suggested = expected_category()
    return {"status": "pass" if proposed == suggested else "revise",
            "proposed": proposed, "recommended": suggested}


def run(cases, inject_fault=False):
    results = []
    fault_injected = False
    for name, history, current, expected in cases:
        evidence = collect_evidence(history, current)
        proposed = classify(evidence)
        if inject_fault and not fault_injected and proposed not in ("healthy", "baseline_insufficient"):
            proposed = "healthy"
            fault_injected = True
        first = review(evidence, proposed)
        final = first["recommended"] if first["status"] == "revise" else proposed
        second = review(evidence, final)
        results.append({"id":name,"evidence":evidence,"review":first,"category":final,"severity":SEVERITY[final],
                        "fixture_expected":expected, "accepted":second["status"]=="pass", "matches_fixture":final==expected})
    counts = {category: sum(r["category"] == category for r in results) for category in CATEGORIES}
    matched = sum(r["matches_fixture"] for r in results)
    revised = sum(r["review"]["status"] == "revise" for r in results)
    published = sum(r["accepted"] and r["matches_fixture"] for r in results)
    return {"synthetic":True,"summary":{"total":len(results),"matches":matched,"review_revisions":revised,
            "accepted":published,"release_ready":published==len(results),"categories":counts},"cases":results}


def html_report(doc):
    summary = doc["summary"]
    rows = []
    for r in doc["cases"]:
        e = r["evidence"]
        current = e["current"]
        observed = "Missing partition" if current is None else f'{current["rows"]} rows · {current["nulls"]} nulls · mean {current["mean"] if current["mean"] is not None else "n/a"}'
        rows.append(f'<tr><th scope="row">{escape(r["id"])}</th><td><span class="{escape(r["severity"])}">'
                    f'{escape(r["category"].replace("_"," "))}</span></td><td>{escape(observed)}</td>'
                    f'<td>{"Revised" if r["review"]["status"]=="revise" else "Passed"}</td>'
                    f'<td>{"Match" if r["matches_fixture"] else "Mismatch"}</td></tr>')
    state = "PASS" if summary["release_ready"] else "REVISE"
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Factory Studio Demo</title><style>body{margin:0;background:#f1f7f5;color:#142d27;font:17px/1.5 system-ui}'
            'header{background:#12352c;color:white;padding:2rem max(1rem,calc((100vw - 64rem)/2))}'
            'main{max-width:64rem;margin:auto;padding:1rem}h1{font-size:clamp(2rem,7vw,3.8rem);line-height:1.04;margin:.6rem 0}'
            '.counts{display:grid;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr));gap:.8rem;margin:1rem 0}'
            '.counts article{background:#fff;border:1px solid #cbdfd7;border-radius:.75rem;padding:1rem}'
            '.counts strong{display:block;font-size:1.5rem}.scroll{overflow:auto;background:white;border-radius:.8rem}'
            'table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:.68rem;border-bottom:1px solid #cbdfd7;white-space:nowrap}'
            'td span{display:inline-block;border-radius:20px;padding:.2rem .55rem}.critical{background:#ffe5de;color:#8f2415}'
            '.warning{background:#fff0cb;color:#714200}.inspect{background:#deebff;color:#203e73}.ok{background:#dff3ea;color:#07563e}'
            ':focus-visible{outline:2px solid #174b3e;outline-offset:3px}</style>'
            '<header>SYNTHETIC BENCHMARK<h1>Factory Studio Demo</h1><p>Aggregate checks, evidence, deterministic review and acceptance.</p></header>'
            '<main><section class="counts" aria-label="Benchmark summary">'
            f'<article><strong>{summary["matches"]}/{summary["total"]}</strong>Fixture matches</article>'
            f'<article><strong>{summary["review_revisions"]}</strong>Review revisions</article>'
            f'<article><strong>{state}</strong>Acceptance</article></section>'
            '<h2>Case evidence</h2><p>No live monitoring, production data or model evaluation.</p>'
            '<div class="scroll" tabindex="0" role="region" aria-label="Evidence table, horizontally scrollable"><table><thead>'
            '<tr><th>Case</th><th>Final category</th><th>Observed</th><th>Review</th><th>Known fixture</th></tr></thead><tbody>'
            + "".join(rows) + '</tbody></table></div></main></html>\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=Path(__file__).with_name("data") / "synthetic.json")
    parser.add_argument("--json", type=Path, help="write the full machine-readable benchmark")
    parser.add_argument("--html", type=Path, help="write a static HTML report")
    parser.add_argument("--inject-fault", action="store_true", help="omit one alert at the proposal stage to exercise review")
    args = parser.parse_args(argv)
    try:
        if args.fixture.stat().st_size > 1024*1024:
            raise ValueError("fixture exceeds 1 MiB")
        document = parse_cases(json.loads(args.fixture.read_text(encoding="utf-8")))
        result = run(document, args.inject_fault)
        if args.json is not None:
            args.json.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        if args.html is not None:
            args.html.write_text(html_report(result), encoding="utf-8")
    except (OSError, ValueError, RecursionError) as err:
        print(f"Demo error: {err}", file=sys.stderr)
        return 2
    print(json.dumps(result["summary"], sort_keys=True))
    return 0 if result["summary"]["release_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
