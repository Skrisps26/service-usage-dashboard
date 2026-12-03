"""HTTP entry points for the service usage dashboard."""

from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .usage import FilterError, UsageReport, build_report, load_usage


APP_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.usage = load_usage(APP_DIR.parent / "service-usage.json")
    yield


app = FastAPI(title="Service usage", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")


def _usd(cents: int | None) -> str:
    if cents is None:
        return "—"
    dollars, remainder = divmod(cents, 100)
    return f"${dollars:,}.{remainder:02}"


def _short_date(value: date) -> str:
    return f"{value:%b} {value.day}"


templates.env.filters.update(
    integer=lambda value: f"{value:,}",
    percent=lambda value: f"{value:.2%}" if value is not None else "—",
    short_date=_short_date,
    usd=_usd,
)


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


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard(
    request: Request,
    service: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> HTMLResponse:
    dataset = request.app.state.usage
    try:
        report = build_report(dataset, service=service, start=start, end=end)
    except FilterError as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "metadata": dataset.metadata,
                "report": None,
                "selection": {"service": (service or "").strip().casefold(), "start": start, "end": end},
                "error": str(exc),
            },
            status_code=422,
        )
    return templates.TemplateResponse(
        request,
        "index.html",
        {"metadata": dataset.metadata, "report": report, "selection": report.filters},
    )
