"""Turn a bare URL into a proper launcher tile.

Pasting ``https://fli.cx/`` should not leave you with a tile called "fli" and a
placeholder globe if the site itself knows better. This module does a single,
small, bounded HTTP GET to the address the user typed and pulls out:

* the page ``<title>`` (or ``og:site_name``) for the tile name,
* a ``<link rel="icon">`` / ``apple-touch-icon`` / ``og:image`` for the artwork,
* the meta description (used as a hint in the add-app dialog).

Everything here is optional and best-effort: a failed probe must never stop the
user from adding the app. Only ``http``/``https`` is ever fetched, the response
is capped, and redirects are followed a handful of times at most. Nothing is
sent anywhere else — this is a normal request from the user's own computer to
the site the user chose, exactly like opening it in a browser tab.
"""

from __future__ import annotations

import html
import re
import urllib.error
import urllib.parse
import urllib.request

from . import storage

USER_AGENT = ("Mozilla/5.0 (compatible; SideeEnhanced/1.0; "
              "+local-launcher) AppleWebKit/537.36")
MAX_BYTES = 96_000
TIMEOUT = 4.0
MAX_REDIRECTS = 4

_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_OG_SITE = re.compile(
    r'<meta[^>]+property\s*=\s*["\']og:site_name["\'][^>]*>', re.I)
_OG_TITLE = re.compile(
    r'<meta[^>]+property\s*=\s*["\']og:title["\'][^>]*>', re.I)
_DESCRIPTION = re.compile(
    r'<meta[^>]+name\s*=\s*["\']description["\'][^>]*>', re.I)
_CONTENT = re.compile(r'content\s*=\s*["\'](.*?)["\']', re.I | re.S)
_ICON_LINK = re.compile(r"<link\b[^>]*>", re.I | re.S)
_REL = re.compile(r'rel\s*=\s*["\']([^"\']+)["\']', re.I)
_HREF = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.I)
_OG_IMAGE = re.compile(
    r'<meta[^>]+property\s*=\s*["\']og:image["\'][^>]*>', re.I)
_BASE = re.compile(r'<base\b[^>]*href\s*=\s*["\']([^"\']+)["\']', re.I)

# Preferred icon sizes, best first.
_ICON_RANK = {"apple-touch-icon": 0, "icon": 1, "shortcut icon": 2,
              "mask-icon": 3, "fluid-icon": 4}

_TAG_STRIP = re.compile(r"<[^>]+>")


class ProbeError(ValueError):
    """The URL could not be probed (reported to the user, never fatal)."""


def clean_text(raw: str, limit: int = 60) -> str:
    """Decode entities, collapse whitespace, and keep the label short."""
    text = html.unescape(_TAG_STRIP.sub(" ", raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        space = cut.rfind(" ")
        text = (cut[:space] if space > limit * 0.6 else cut).rstrip(" .,;:-|·") + "…"
    return text


def _meta_content(pattern: re.Pattern, page: str) -> str:
    tag = pattern.search(page)
    if not tag:
        return ""
    value = _CONTENT.search(tag.group(0))
    return html.unescape(value.group(1)).strip() if value else ""


def _absolute(candidate: str, base: str) -> str:
    candidate = (candidate or "").strip()
    if not candidate or candidate.startswith("data:"):
        return ""
    try:
        joined = urllib.parse.urljoin(base, candidate)
        parts = urllib.parse.urlsplit(joined)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return joined


def _pick_icon(page: str, base: str) -> str:
    """The most useful icon the page advertises, else the site favicon."""
    best: tuple[int, str] | None = None
    for tag in _ICON_LINK.findall(page):
        rel = (_REL.search(tag).group(1).lower().strip()
               if _REL.search(tag) else "")
        if "icon" not in rel:
            continue
        href = _HREF.search(tag)
        if not href:
            continue
        url = _absolute(href.group(1), base)
        if not url:
            continue
        rank = _ICON_RANK.get(rel, 5)
        if best is None or rank < best[0]:
            best = (rank, url)
    if best:
        return best[1]
    image = _absolute(_meta_content(_OG_IMAGE, page), base)
    if image:
        return image
    parts = urllib.parse.urlsplit(base)
    return f"{parts.scheme}://{parts.netloc}/favicon.ico"


def _read(handle, limit: int = MAX_BYTES) -> tuple[str, str]:
    """Read a capped amount and decode it, returning (text, charset)."""
    raw = handle.read(limit)
    charset = handle.headers.get_content_charset() or "utf-8"
    try:
        text = raw.decode(charset, errors="replace")
    except (LookupError, UnicodeError):
        text = raw.decode("utf-8", errors="replace")
    return text, charset


def _fetch(url: str, timeout: float) -> tuple[str, str]:
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as handle:
            scheme = urllib.parse.urlsplit(handle.geturl()).scheme
            if scheme not in ("http", "https"):
                raise ProbeError("That address redirected somewhere unsafe.")
            return _read(handle)
    except ProbeError:
        raise
    except urllib.error.HTTPError as error:
        raise ProbeError(
            f"The site answered with HTTP {error.code}.") from None
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        raise ProbeError(f"Could not reach the site ({reason}).") from None
    except TimeoutError:
        raise ProbeError("The site took too long to answer.") from None
    except OSError as error:
        raise ProbeError(f"Could not reach the site ({error}).") from None


def parse(page: str, base: str) -> dict:
    """Extract tile metadata from already-fetched HTML (pure, testable)."""
    title = clean_text((_TITLE.search(page).group(1)
                        if _TITLE.search(page) else ""))
    if not title:
        title = clean_text(_meta_content(_OG_SITE, page))
    if not title:
        title = clean_text(_meta_content(_OG_TITLE, page))
    description = clean_text(_meta_content(_DESCRIPTION, page), limit=140)
    return {
        "title": title,
        "icon": _pick_icon(page, base),
        "description": description,
    }


def probe(raw_url, timeout: float = TIMEOUT, fetch=None) -> dict:
    """Look up the friendly name and icon for a URL.

    ``fetch`` is injectable so tests never touch the network. The result is
    advisory: ``ok`` is False with an ``error`` message, and the caller should
    still let the user add the app by hand.
    """
    try:
        url = storage.normalize_url(raw_url)
    except ValueError as error:
        return {"ok": False, "url": str(raw_url or ""), "error": str(error)}
    fetcher = fetch or (lambda target: _fetch(target, timeout))
    try:
        page, _charset = fetcher(url)
    except ProbeError as error:
        return {"ok": False, "url": url, "error": str(error)}
    except Exception as error:                    # never break the dialog
        return {"ok": False, "url": url,
                "error": f"Could not read the page ({error})."}
    base = url
    found = _BASE.search(page)
    if found:
        base = _absolute(found.group(1), url) or url
    info = parse(page, base)
    return {"ok": True, "url": url, **info}
