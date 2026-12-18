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


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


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
