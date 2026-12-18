"""Rendering a completed job's result (shape: n8n/README.md, "Result shape") as HTML and plain text."""

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.models import Job

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"

DIMENSION_LABELS = {
    "market": "Market and region",
    "pricing": "Pricing",
    "features": "Features",
    "positioning": "Positioning",
    "target_customers": "Target customers",
    "go_to_market": "Go-to-market",
}


SCOPE_LABELS = {
    "global": "Global",
    "multi_region": "Several regions",
    "single_country": "One country",
    "unknown": "Unknown",
}


def scope_label(value: Any) -> str:
    return SCOPE_LABELS.get(value, "Unknown")


def money(amount: Any, currency: Any) -> str:
    """'USD 27.75', or a dash when there is no amount (no reference rate for that currency)."""
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return "–"
    return f"{currency} {amount:,.2f}"


def price_terms(plan: dict) -> str:
    unit = "per user " if plan.get("unit") == "per_user" else ""
    period = {"month": "per month", "year": "per year", "one_time": "one-time"}.get(plan.get("period"), "")
    return f"{unit}{period}".strip()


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
    env.filters["scope"] = scope_label
    env.globals["money"] = money
    env.globals["price_terms"] = price_terms
    return env


_html = _env(autoescape=True)
_text = _env(autoescape=False)


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def context(job: Job) -> dict[str, Any]:
    r = job.result or {}
    req = job.request
    companies = [req["company"]["name"], *(c["name"] for c in req["competitors"])]
    sources = [s for s in _list(r.get("sources")) if isinstance(s, dict) and safe_url(s.get("url"))]
    profiles = [p for p in _list(r.get("profiles")) if isinstance(p, dict)]
    pricing = r.get("pricing") if isinstance(r.get("pricing"), dict) else {}
    return {
        "title": subject(job),
        "company": req["company"]["name"],
        "companies": companies,
        "executive_summary": r.get("executive_summary") or "",
        "market_perspective": r.get("market_perspective") or "",
        "markets": [(p.get("name"), p["market"]) for p in profiles if isinstance(p.get("market"), dict)],
        "pricing": pricing,
        "plans": [x for x in _list(pricing.get("plans")) if isinstance(x, dict)],
        "rates": (pricing.get("rates") or {}) if isinstance(pricing.get("rates"), dict) else {},
        "profiles": profiles,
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
