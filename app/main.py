"""HTTP entry points for the service usage dashboard."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

from .usage import FilterError, UsageReport, build_report, load_usage


APP_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.usage = load_usage(APP_DIR.parent / "service-usage.json")
    yield


app = FastAPI(title="Service usage", lifespan=lifespan)


@app.get("/api/usage")
def usage(
    request: Request,
    service: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> UsageReport:
    """Return observations and totals for an inclusive date range and optional service."""
    try:
        return build_report(request.app.state.usage, service=service, start=start, end=end)
    except FilterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
