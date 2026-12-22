"""PDF rendering with WeasyPrint and a restricted URL fetcher (steering §5, §13).

Only in-memory source-page images generated for this export and local template
assets under ``app/templates`` or ``app/static`` may be fetched. Every other
URL (network, arbitrary file paths, traversal) is refused.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from urllib.parse import unquote, urlparse

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from weasyprint import HTML
from weasyprint.urls import URLFetcherResponse

_APP_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = _APP_DIR / "templates"
STATIC_DIR = _APP_DIR / "static"
ALLOWED_ASSET_ROOTS = (TEMPLATES_DIR.resolve(), STATIC_DIR.resolve())


class ExportError(RuntimeError):
    """PDF export failed safely."""


_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    undefined=StrictUndefined,
)


def make_url_fetcher(page_images: dict[str, bytes]):
    """Build a fetcher that only serves whitelisted pages and local assets."""

    def fetcher(url: str, *args, **kwargs):
        if url in page_images:
            return URLFetcherResponse(
                url,
                body=page_images[url],
                headers={"Content-Type": "image/png"},
            )
        parsed = urlparse(url)
        if parsed.scheme in ("", "file"):
            raw_path = unquote(parsed.path if parsed.scheme == "file" else url)
            try:
                candidate = Path(raw_path).resolve()
            except OSError as exc:
                raise ValueError("Ressource locale invalide.") from exc
            if candidate.is_file() and any(
                candidate.is_relative_to(root) for root in ALLOWED_ASSET_ROOTS
            ):
                mime = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
                return URLFetcherResponse(
                    url, body=candidate.read_bytes(), headers={"Content-Type": mime}
                )
        raise ValueError("Ressource externe refusée.")

    return fetcher


def render_pdf(context: dict, page_images: dict[str, bytes]) -> bytes:
    try:
        template = _jinja_env.get_template("export.html")
        html = template.render(**context)
        document = HTML(
            string=html,
            base_url=str(TEMPLATES_DIR),
            url_fetcher=make_url_fetcher(page_images),
        )
        return document.write_pdf()
    except Exception as exc:
        raise ExportError("La génération du PDF a échoué.") from exc
