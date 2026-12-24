"""HTML to PDF for every module: the only place that calls WeasyPrint.

WeasyPrint fetches whatever the HTML points at, ``file://`` and internal
addresses included, so one unescaped value would let its author read server
files through the PDF. Our templates only embed ``data:`` images; nothing
else is fetched.
"""

from __future__ import annotations


def html_to_pdf(html: str) -> bytes:
    """Render ``html``. Raises ``ImportError`` when WeasyPrint is missing."""
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher

    pdf = HTML(string=html, url_fetcher=URLFetcher(allowed_protocols=("data",))).write_pdf()
    assert pdf is not None  # no target given, so WeasyPrint returns the bytes
    return pdf
