"""Step 4: report templates."""

import uuid

from app.models import Job, JobStatus
from app.services import reports
from tests.fakes import job_request, sample_result


def job_with(result: dict) -> Job:
    return Job(id=uuid.uuid4(), customer_id=uuid.uuid4(), status=JobStatus.completed, request=job_request(), result=result, model="m")


def test_html_report_has_every_section_and_numbered_citations():
    html = reports.render_html(job_with(sample_result()))
    for text in ("Executive summary", "Side-by-side comparison", "Company profiles", "Key differentiators",
                 "Strengths and weaknesses", "Opportunities", "Threats", "Recommendations for Acme CRM", "Limitations", "Sources",
                 "Pricing", "Features", "$35/user/month", "Not found in sources", "(interpretation)"):
        assert text in html, text
    # Rival One's pricing page is source 2 in the Sources list, so its citations read [2]
    assert 'href="https://rival1.example/pricing" style="color:#2563eb;text-decoration:none;">[2]' in html
    assert "<script" not in html


def test_text_report_mirrors_the_html():
    text = reports.render_text(job_with(sample_result()))
    assert text.startswith("Competitive analysis: Acme CRM vs Rival One and Rival Two")
    assert "  - Rival One: $35/user/month" in text
    assert "  1. Publish an integrations roadmap" in text
    assert "[3] https://rival2.example/pricing" in text
    assert "<" not in text


def test_model_output_cannot_inject_markup_or_links():
    r = sample_result()
    r["executive_summary"] = "<script>alert(1)</script><img src=x onerror=alert(2)>"
    r["differentiators"] = [{"company": "Rival One", "point": "x", "source_urls": ["javascript:alert(3)"]}]
    r["sources"].append({"url": "javascript:alert(4)", "kind": "page"})
    r["profiles"][0]["website"] = "javascript:alert(5)"
    html = reports.render_html(job_with(r))
    assert "<script>" not in html and "<img" not in html and "&lt;script&gt;" in html
    assert "javascript:" not in html


def test_sparse_result_still_renders():
    html = reports.render_html(job_with({"executive_summary": "Short.", "comparison": [{"dimension": "pricing", "values": {}}]}))
    assert "Short." in html and "Not found in sources" in html and "Key differentiators" not in html


def test_subject():
    assert reports.subject(job_with(sample_result())) == "Competitive analysis: Acme CRM vs Rival One and Rival Two"


def result_with_markets_and_prices() -> dict:
    r = sample_result()
    src = r["sources"][0]["url"]
    markets = [("United States", ["North America", "Europe"], "global"), ("India", ["India"], "single_country"), ("Germany", ["Europe"], "multi_region")]
    for p, (hq, regions, scope) in zip(r["profiles"], markets):
        p["market"] = {"headquarters_country": hq, "regions": regions, "scope": scope, "source_urls": [src]}
    r["market_perspective"] = "Rival One sells in India only, so its rupee prices are local prices."
    r["pricing"] = {
        "base_currency": "USD",
        "base_currency_reason": "Acme CRM lists its prices in USD",
        "rates": {"as_of": "2025 average (approximate)", "per_one_unit_in_base": {"INR": 0.0115607, "EUR": 1.1236}, "note": "Fixed reference rates, not live market rates."},
        "plans": [
            {"company": "Acme CRM", "plan": "Lite", "amount": 14, "currency": "USD", "period": "month", "unit": "per_user", "amount_in_base": 14, "monthly_in_base": 14, "source_url": src},
            {"company": "Rival One", "plan": "Pro", "amount": 2400, "currency": "INR", "period": "month", "unit": "per_user", "amount_in_base": 27.75, "monthly_in_base": 27.75, "source_url": src},
            {"company": "Rival Two", "plan": "Team", "amount": 240, "currency": "EUR", "period": "year", "unit": "flat", "amount_in_base": 269.66, "monthly_in_base": 22.47, "source_url": src},
            {"company": "Rival Two", "plan": "Odd", "amount": 5, "currency": "XYZ", "period": "month", "unit": "flat", "amount_in_base": None, "monthly_in_base": None, "source_url": src},
        ],
        "unconverted_currencies": ["XYZ"],
    }
    r["comparison"].insert(0, {"dimension": "market", "values": {"Acme CRM": {"value": "United States, global", "status": "sourced", "source_urls": [src]}}})
    return r


def test_html_report_puts_markets_and_converted_prices_in_context():
    html = reports.render_html(job_with(result_with_markets_and_prices()))
    for text in ("Market context", "Rival One sells in India only", "Based in", "One country", "Several regions",
                 "Market and region", "Pricing in USD", "Acme CRM lists its prices in USD",
                 "fixed reference rates (2025 average (approximate)), not live rates", "1 INR = USD 0.0115607",
                 "USD 27.75 per user per month", "INR 2,400.00 per user per month", "USD 269.66 per year", "USD 22.47"):
        assert text in html, text
    assert html.index("Market context") < html.index("Side-by-side comparison") < html.index("Pricing in USD") < html.index("Company profiles")
    assert "XYZ 5.00 per month" in html and "–" in html  # no rate: shown as listed, no conversion


def test_text_report_has_markets_and_converted_prices():
    text = reports.render_text(job_with(result_with_markets_and_prices()))
    assert "MARKET CONTEXT" in text and "  - Rival One: based in India; serves India; scope One country" in text
    assert "PRICING IN USD" in text
    assert "  - Rival One, Pro: USD 27.75 per user per month (listed as INR 2,400.00)" in text
    assert "<" not in text


def test_old_results_without_markets_or_prices_still_render():
    html = reports.render_html(job_with(sample_result()))
    assert "Market context" not in html and "Pricing in" not in html
