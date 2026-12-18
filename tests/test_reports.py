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


def test_markets_and_converted_prices_are_in_both_reports():
    html = reports.render_html(job_with(sample_result()))
    for text in ("Markets and regions", "Rival Two sells mainly in India", "United States", "North America, Europe", "Several regions",
                 "Prices in USD", "1 INR = 0.011111 USD", "2026-12-17", "USD 133.33/user/year", "≈ USD 11.11/user/month",
                 "INR 12,000/user/year", "not converted", "XYZ 50/month", "currency Acme CRM's own prices are listed in.", "Converted at 1 INR"):
        assert text in html, text
    text = reports.render_text(job_with(sample_result()))
    assert "  - Rival Two, Growth: USD 133.33/user/year (≈ USD 11.11/user/month) [listed as INR 12,000/user/year]" in text
    assert "  - Rival Two: HQ not stated; sells in not stated; scope not stated" in text


def test_requested_currency_is_explained():
    r = sample_result()
    r["pricing"]["basis"] = "requested"
    assert "USD was chosen for this report." in reports.render_html(job_with(r))


def test_result_without_markets_or_pricing_still_renders():
    r = sample_result()
    for k in ("markets", "pricing", "market_perspective"):
        del r[k]
    html = reports.render_html(job_with(r))
    assert "Markets and regions" not in html and "Prices in" not in html
