"""Explicit public, localized product pages (no session or customer data)."""

from pathlib import Path

from aiohttp import web


def localized_page(request: web.Request, kind: str) -> web.FileResponse | None:
    """Only select known files; never interpolate untrusted query text into paths."""
    language = request.query.get("lang", "")
    filenames = {
        # The localized root is the current product landing. The older static
        # integration pages had incomplete localization and stale content.
        ("site", "az"): "landing.html",
        ("site", "en"): "landing.html",
        ("site", "ru"): "landing.html",
        ("privacy", "az"): "privacy-policy-az.html",
        ("privacy", "en"): "privacy-policy-en.html",
        ("privacy", "ru"): "privacy-policy.html",
    }
    filename = "support.html" if kind == "support" else filenames.get((kind, language))
    if filename is None:
        return None
    path = Path(__file__).resolve().parent / "docs" / filename
    if not path.is_file():
        raise web.HTTPNotFound(text="Public information page not found")
    response = web.FileResponse(path)
    response.headers["Cache-Control"] = "no-cache, max-age=0, must-revalidate"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response

