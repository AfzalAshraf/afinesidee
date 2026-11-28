"""Sidee Enhanced: turning a pasted URL into a named tile."""

import json
import unittest
from unittest import mock

from tests.test_enhanced import ServerCase
from core import probe


PAGE = """<!doctype html><html><head>
<title>  Flicx: films to watch tonight </title>
<meta name="description" content="Watch films, TV shows and anime online.">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="icon" href="/favicon-32.png" sizes="32x32">
</head><body><h1>Flicx</h1></body></html>"""


def fetcher(page, seen=None):
    def _fetch(url):
        if seen is not None:
            seen.append(url)
        return page, "utf-8"
    return _fetch


class TestProbeParse(unittest.TestCase):
    def test_title_and_icon_are_extracted(self):
        info = probe.parse(PAGE, "https://fli.cx/")
        self.assertEqual(info["title"], "Flicx: films to watch tonight")
        self.assertEqual(info["icon"], "https://fli.cx/apple-touch-icon.png")
        self.assertIn("Watch films", info["description"])

    def test_title_entities_and_whitespace_are_cleaned(self):
        page = "<title>\n  Fish &amp; Chips   TV \n</title>"
        self.assertEqual(probe.parse(page, "https://x.example/")["title"],
                         "Fish & Chips TV")

    def test_long_titles_are_shortened_at_a_word_boundary(self):
        page = "<title>" + ("A very long marketing headline " * 6) + "</title>"
        title = probe.parse(page, "https://x.example/")["title"]
        self.assertLessEqual(len(title), 61)
        self.assertTrue(title.endswith("…"))

    def test_missing_title_falls_back_to_og_site_name(self):
        page = ('<meta property="og:site_name" content="FMHY">'
                '<meta property="og:image" content="https://fmhy.net/og.png">')
        info = probe.parse(page, "https://fmhy.net/video")
        self.assertEqual(info["title"], "FMHY")
        self.assertEqual(info["icon"], "https://fmhy.net/og.png")

    def test_relative_icon_follows_the_page_base(self):
        page = ('<base href="https://cdn.example/app/">'
                '<link rel="icon" href="icon.png">')
        result = probe.probe("https://x.example/", fetch=fetcher(page))
        self.assertEqual(result["icon"], "https://cdn.example/app/icon.png")

    def test_relative_icon_uses_the_requested_url_without_base(self):
        page = '<link rel="icon" href="icon.png">'
        result = probe.probe("https://x.example/app/", fetch=fetcher(page))
        self.assertEqual(result["icon"], "https://x.example/app/icon.png")

    def test_falls_back_to_favicon_when_none_declared(self):
        info = probe.parse("<title>Plain</title>", "https://fli.cx/watch/x")
        self.assertEqual(info["icon"], "https://fli.cx/favicon.ico")

    def test_script_and_data_icons_are_ignored(self):
        page = ('<link rel="icon" href="javascript:alert(1)">'
                '<link rel="icon" href="data:image/png;base64,AAA">')
        self.assertEqual(probe.parse(page, "https://x.example/")["icon"],
                         "https://x.example/favicon.ico")

    def test_prefers_apple_touch_icon_over_plain_icon(self):
        page = ('<link rel="icon" href="/small.png">'
                '<link rel="apple-touch-icon" href="/big.png">')
        self.assertEqual(probe.parse(page, "https://x.example/")["icon"],
                         "https://x.example/big.png")


class TestProbeFetch(unittest.TestCase):
    def test_probe_returns_metadata(self):
        result = probe.probe("https://fli.cx", fetch=fetcher(PAGE))
        self.assertTrue(result["ok"])
        self.assertEqual(result["url"], "https://fli.cx")
        self.assertEqual(result["title"], "Flicx: films to watch tonight")

    def test_probe_rejects_unsafe_schemes_without_fetching(self):
        seen = []
        for bad in ("javascript:alert(1)", "file:///etc/passwd",
                    "data:text/html,<h1>x", "not a url"):
            result = probe.probe(bad, fetch=fetcher(PAGE, seen))
            self.assertFalse(result["ok"], bad)
            self.assertTrue(result["error"])
        self.assertEqual(seen, [])

    def test_probe_accepts_any_domain(self):
        for url in ("https://fli.cx/", "https://fmhy.net/video",
                    "http://192.168.1.50:8096/web/index.html"):
            self.assertTrue(probe.probe(url, fetch=fetcher(PAGE))["ok"], url)

    def test_network_failure_is_reported_not_raised(self):
        def boom(url):
            raise probe.ProbeError("Could not reach the site (timed out).")
        result = probe.probe("https://offline.example", fetch=boom)
        self.assertFalse(result["ok"])
        self.assertIn("Could not reach", result["error"])

    def test_unexpected_exception_does_not_break_the_dialog(self):
        def boom(url):
            raise RuntimeError("kaboom")
        result = probe.probe("https://x.example", fetch=boom)
        self.assertFalse(result["ok"])
        self.assertIn("kaboom", result["error"])

    def test_clean_text_strips_markup(self):
        self.assertEqual(probe.clean_text("<b>Hi</b>  <i>there</i>"), "Hi there")


class TestProbeEndpoint(ServerCase):
    """The /api/apps/probe route is keyed like every other API."""

    def test_probe_endpoint_requires_the_access_key(self):
        status, _, body = self.request("/api/apps/probe", "POST",
                                       json.dumps({"url": "https://fli.cx"}),
                                       with_key=False)
        self.assertEqual(status, 403)
        self.assertIn(b"unauthorized", body)

    def test_probe_endpoint_returns_site_metadata(self):
        with mock.patch.object(probe, "_fetch", return_value=(PAGE, "utf-8")):
            status, _, body = self.post("/api/apps/probe", {"url": "https://fli.cx"})
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["title"], "Flicx: films to watch tonight")
        self.assertEqual(data["icon"], "https://fli.cx/apple-touch-icon.png")

    def test_bad_url_returns_ok_false_rather_than_an_error_status(self):
        status, _, body = self.post("/api/apps/probe", {"url": "javascript:x"})
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["ok"])

    def test_probed_metadata_can_be_saved_as_a_tile(self):
        with mock.patch.object(probe, "_fetch", return_value=(PAGE, "utf-8")):
            meta = json.loads(self.post("/api/apps/probe",
                                        {"url": "https://fli.cx"})[2])
        status, _, body = self.post("/api/apps/add", {
            "name": meta["title"], "url": meta["url"], "image": meta["icon"]})
        self.assertEqual(status, 200)
        app = json.loads(body)["app"]
        self.assertEqual(app["name"], "Flicx: films to watch tonight")
        self.assertEqual(app["url"], "https://fli.cx")


if __name__ == "__main__":
    unittest.main()
