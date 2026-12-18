"""Rendering a completed job's result (shape: n8n/README.md, "Result shape") as HTML and plain text."""

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.models import Job

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"

DIMENSION_LABELS = {
    "pricing": "Pricing",
    "features": "Features",
    "positioning": "Positioning",
    "target_customers": "Target customers",
    "go_to_market": "Go-to-market",
}


def safe_url(value: Any) -> str | None:
    """Only http(s) links reach the report: the result is model output and could carry javascript: URLs."""
    if isinstance(value, str) and value.lower().startswith(("http://", "https://")) and len(value) <= 2000:
        return value
    return None


def dimension_label(value: Any) -> str:
    return DIMENSION_LABELS.get(value, str(value).replace("_", " ").capitalize())


def _env(autoescape: bool) -> Environment:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html"]) if autoescape else False,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["safe_url"] = safe_url
    env.filters["dimension"] = dimension_label
    return env


_html = _env(autoescape=True)
_text = _env(autoescape=False)


MARKET_SCOPES = {"global": "Global", "multi_region": "Several regions", "national": "One country", "unknown": "Not stated"}
PERIODS = {"month": "/month", "year": "/year", "one_time": " one-time", "unknown": ""}


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def money(amount: Any, currency: str, per_user: bool = False, period: str = "unknown") -> str:
    """e.g. "USD 1,234.50/user/month". Whole amounts drop the decimals."""
    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
        return "not converted"
    number = f"{amount:,.0f}" if float(amount).is_integer() else f"{amount:,.2f}"
    return f"{currency} {number}{'/user' if per_user else ''}{PERIODS.get(period, '')}"


def _pricing(r: dict) -> dict[str, Any] | None:
    p = r.get("pricing")
    if not isinstance(p, dict) or not isinstance(p.get("currency"), str):
        return None
    cur = p["currency"]
    fx = p.get("fx") if isinstance(p.get("fx"), dict) else {}
    rows = []
    for x in _list(p.get("points")):
        if not isinstance(x, dict):
            continue
        per_user, period = x.get("per_user") is True, x.get("period") or "unknown"
        rows.append({
            "company": x.get("company") or "",
            "plan": x.get("plan") or "",
            "converted": money(x.get("converted_amount"), cur, per_user, period),
            "monthly": money(x.get("converted_monthly"), cur, per_user, "month") if period == "year" else "",
            "original": money(x.get("amount"), str(x.get("currency") or ""), per_user, period),
            "same_currency": x.get("currency") == cur,
            "source_url": x.get("source_url"),
        })
    rates = fx.get("rates_to_report_currency") if isinstance(fx.get("rates_to_report_currency"), dict) else {}
    return {
        "currency": cur,
        "basis": p.get("basis"),
        "rows": rows,
        "rates": [f"1 {k} = {v} {cur}" for k, v in rates.items()],
        "fx_provider": fx.get("provider") or "",
        "fx_date": fx.get("date") or "",
        "unconverted": _list(p.get("unconverted")),
    }


def context(job: Job) -> dict[str, Any]:
    r = job.result or {}
    req = job.request
    companies = [req["company"]["name"], *(c["name"] for c in req["competitors"])]
    sources = [s for s in _list(r.get("sources")) if isinstance(s, dict) and safe_url(s.get("url"))]
    return {
        "title": subject(job),
        "company": req["company"]["name"],
        "companies": companies,
        "executive_summary": r.get("executive_summary") or "",
        "market_perspective": r.get("market_perspective") or "",
        "markets": [m for m in _list(r.get("markets")) if isinstance(m, dict)],
        "market_scopes": MARKET_SCOPES,
        "pricing": _pricing(r),
        "profiles": _list(r.get("profiles")),
        "comparison": _list(r.get("comparison")),
        "differentiators": _list(r.get("differentiators")),
        "strengths_weaknesses": _list(r.get("strengths_weaknesses")),
        "opportunities": _list(r.get("opportunities")),
        "threats": _list(r.get("threats")),
        "recommendations": _list(r.get("recommendations")),
        "sources": sources,
        "source_numbers": {s["url"]: i for i, s in enumerate(sources, 1)},
        "limitations": _list(r.get("limitations")),
        "model": job.model or (r.get("meta") or {}).get("model") or "",
        "generated_at": (r.get("meta") or {}).get("generated_at") or (job.finished_at.isoformat() if job.finished_at else ""),
    }


def subject(job: Job) -> str:
    req = job.request
    rivals = " and ".join(c["name"] for c in req["competitors"])
    return f"Competitive analysis: {req['company']['name']} vs {rivals}"


def render_html(job: Job) -> str:
    return _html.get_template("report.html").render(**context(job))


def render_text(job: Job) -> str:
    return _text.get_template("report.txt").render(**context(job))
