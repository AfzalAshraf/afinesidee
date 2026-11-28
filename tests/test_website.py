"""The install site must stay honest and self-consistent."""

import html.parser
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "website" / "index.html"


class _Structure(html.parser.HTMLParser):
    void = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.errors = []
        self.ids = set()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values:
            self.ids.add(values["id"])
        if tag == "a" and "href" in values:
            self.hrefs.append(values["href"])
        if tag not in self.void:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.void:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}>")
        elif self.stack[-1] == tag:
            self.stack.pop()
        else:
            self.errors.append(f"unexpected </{tag}>")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass


class TestInstallSite(unittest.TestCase):
    def setUp(self):
        self.source = PAGE.read_text(encoding="utf-8")
        self.parse = _Structure()
        self.parse.feed(self.source)

    def test_page_exists_and_is_self_contained(self):
        self.assertGreater(len(self.source), 10_000)
        # No external CSS/JS/font dependencies: the page must work offline.
        self.assertNotRegex(self.source, r'<script[^>]+src=')
        self.assertNotRegex(self.source, r'<link[^>]+rel="stylesheet"')

    def test_markup_is_balanced_and_anchors_resolve(self):
        self.assertEqual(self.parse.stack, [])
        self.assertEqual(self.parse.errors, [])
        anchors = {h[1:] for h in self.parse.hrefs if h.startswith("#")}
        self.assertEqual(anchors - self.parse.ids, set())

    def test_no_unfilled_placeholders(self):
        self.assertNotIn("@SHA256@", self.source)
        self.assertNotRegex(self.source, r"\b(TODO|FIXME|Lorem ipsum)\b")

    def test_download_links_are_absolute_and_point_at_this_repo(self):
        downloads = [h for h in self.parse.hrefs if h.endswith(".zip")]
        self.assertEqual(len(downloads), 2)          # hero + install card
        for href in downloads:
            self.assertTrue(href.startswith("https://github.com/"), href)
            self.assertIn("/archive/refs/tags/v", href)

    def test_css_colours_are_valid_hex(self):
        """Catches typos like `border-color:#3a4consider`, which silently
        disable a whole declaration."""
        style = re.search(r"<style>(.*?)</style>", self.source, re.S).group(1)
        colours = re.findall(r"(?:color|background|border|fill|stroke|shadow)"
                             r"[a-zA-Z-]*\s*:\s*([^;{}]*#[0-9a-zA-Z]+)", style)
        checked = 0
        for declaration in colours:
            for token in re.findall(r"#[0-9a-zA-Z]+", declaration):
                self.assertRegex(
                    token,
                    r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$",
                    f"invalid CSS colour {token}")
                checked += 1
        self.assertGreater(checked, 20)

    def test_documented_numbers_match_the_catalog(self):
        from core import catalog
        apps = len(catalog.APPS)
        categories = len(catalog.by_category())
        self.assertIn(f"<b>{apps}</b> curated apps", self.source)
        self.assertIn(f"{apps} catalog apps", self.source)
        self.assertIn(f"{categories} categories", self.source)

    def test_the_windows_signed_script_warning_is_present(self):
        self.assertIn("start-windows.bat", self.source)
        self.assertIn("not digitally signed", self.source)

    def test_no_tracking_scripts(self):
        lowered = self.source.lower()
        for tracker in ("google-analytics", "googletagmanager", "gtag(",
                        "plausible.io", "posthog", "segment.com", "hotjar",
                        "facebook.net", "doubleclick"):
            self.assertNotIn(tracker, lowered)


class TestPublishedCopy(unittest.TestCase):
    """GitHub Pages serves docs/, so the published copy must not drift."""

    def test_published_copy_matches_the_source(self):
        source = PAGE.read_bytes()
        published = ROOT / "docs" / "index.html"
        self.assertTrue(published.is_file(), "run python3 tools/build_website.py")
        self.assertEqual(published.read_bytes(), source)

    def test_jekyll_is_disabled_so_files_are_served_verbatim(self):
        self.assertTrue((ROOT / "docs" / ".nojekyll").is_file())


if __name__ == "__main__":
    unittest.main()
