# Factory Studio Demo

**A reproducible, synthetic demo of an evidence-first monitoring workflow.** It reads aggregate fixture data, proposes a primary alert, checks the evidence in a separate deterministic reviewer, and gates acceptance against known fixture labels.

This is a standalone portfolio project, not the original Factory Studio. It contains no LLM calls, production integration, live feature-store access, private code or real-world data.

## Try it locally

Python 3.10+ and the standard library are enough. No install, tokens or network access.

```bash
python3 factory_demo.py --json benchmark.json --html report.html
python3 factory_demo.py --inject-fault --json benchmark.json --html report.html
python3 -m unittest -v
```

Open `report.html` in your browser. The JSON includes evidence, the initial proposal, the reviewer verdict, the accepted category and the expected fixture label. The CLI exits with 1 when fixture acceptance fails and 2 on invalid input/output.

## How it works

| Stage | What it checks |
| --- | --- |
| Evidence | Partition presence, nonempty baseline days, median rows/null rate/mean, current aggregates |
| Proposal | One category per case, in order: missing partition, insufficient baseline, volume drop, null spike, mean shift, healthy |
| Review | Recalculates the expected decision from evidence without calling the classifier, and returns pass or revise |
| Acceptance | Rechecks the final proposal and compares it with known fixture labels. A reviewer pass alone is not enough |

The example thresholds are explicit: at least three nonempty baseline days; row count below 60% of baseline median; null rate up by at least 15 percentage points; absolute mean change at least 35% of the baseline scale with a 0.10 floor. Mean shift also requires three usable baseline means. An empty partition is not an absent partition; an all-null partition has no mean.

## Measured result on the bundled fixture

| CLI mode | Known labels matched | Reviewer revisions | Acceptance |
| --- | ---: | ---: | --- |
| Default | 12 / 12 | 0 | PASS |
| One intentionally omitted proposal | 12 / 12 | 1 | PASS |

These are results of the provided 12 hand-labeled synthetic cases, not an accuracy estimate on real incidents. `--inject-fault` sets the first alert proposal to healthy; the reviewer corrects it, then the fixture gate checks the final result. More than one issue can exist in a partition, but this demo reports the primary category only. Common-mode logic and shared thresholds remain limitations; this is not assurance for production changes.

See [описание на русском](README.ru.md).
