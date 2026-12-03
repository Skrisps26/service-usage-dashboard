# Service usage

A morning review page for eight services. It opens to the last seven days in the file, ranks services by failed requests, and highlights a service whose error rate worsened enough to review. Select a service to see its daily observations.

## Run

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run from the repo root:

```sh
uv run --locked uvicorn app.main:app
```

Open <http://127.0.0.1:8000/>. The first run may download Python and dependencies; the dashboard itself uses no external assets or services.

```sh
curl -fsS 'http://127.0.0.1:8000/api/usage?service=search&start=2026-10-24&end=2026-10-30'
uv run --locked python -m pytest -q tests/test_usage.py tests/test_api.py
```

`GET /api/usage` accepts an optional service and inclusive ISO date range. Omit the dates for the latest week in the export. See [API docs](http://127.0.0.1:8000/docs) for the response schema. FastAPI loads the fixture once at startup. `app/usage.py` owns normalization and reporting; the JSON route and Jinja/Bootstrap page share that report.

## What the numbers mean

- **Failed requests** is the sum of recorded errors. **Error rate** is that sum divided by recorded requests, not an average of daily percentages. **Recorded spend** sums known costs only; the dashboard marks it partial when costs or service-days are missing.
- **Review first** compares two consecutive seven-day periods ending on the selected end date, regardless of the start date. It skips services with incomplete weeks and shows the largest increase of at least 0.25 percentage points. This is a triage cue, not a diagnosis or an SLA rule. In the default view, `search` rises from 0.84% to 2.70% and accounts for 42,156 failures.
- **p95 latency** is the reported daily value for a service and region. Daily percentiles are not combined into a fleet or weekly percentile.

## What changed in the data

The original JSON is unchanged. The report uses 238 of 241 observations:

- Removed an identical October 12 `payments-api` duplicate.
- Normalized service casing, which exposed two different October 19 rows for the same `payments-api` key. Excluded both rather than guessing which was right or reassigning one to the missing `web-gateway` day. Both gaps are visible on the full-range view.
- Kept two missing p95 values unavailable without dropping the rest of those rows.
- Excluded the unexplained negative `search` cost on October 9 from spend, while retaining its requests and errors. This is not a net billing total.

**One thing I’d change:** validate unique day/service/region keys at export and reconcile conflicts and cost adjustments against the source. That would let the dashboard distinguish a confirmed billing credit from a bad value and recover observations it currently excludes.
