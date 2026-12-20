"""Official institution-level navigation on Japan and Vietnam research desks.

An official publisher section is external navigation only; it does not enable
shadow/corpus admission, imply full source retrieval, or approve an article.
"""
import unittest
from urllib.parse import urlsplit

from core.desk_registry import load_registry
from tests.test_desk_rollout_contract import DeskCase, TRACKED_DB
from core.regional_official_link_render import load_admitted_links
from scripts.guard_japan_official_reference_release import held_phrases


LINKS = {
    "japan": {
        "Ministry of Defense — news feed (Japanese)":
            "https://www.mod.go.jp/j/press/news/",
        "Ministry of Defense — site update feed (Japanese)":
            "https://www.mod.go.jp/j/update/index.html",
        "Japan Coast Guard — English press releases":
            "https://www.kaiho.mlit.go.jp/e/topics_archive/index.html",
    },
    "vietnam": {
        "Viet Nam Government News — defense tag page (English)":
            "https://en.baochinhphu.vn/defense.html",
        "Ministry of Public Security — foreign affairs (Vietnamese)":
            "https://bocongan.gov.vn/chuyen-muc/thong-tin-doi-ngoai-1751367399",
        "Ministry of Industry and Trade — energy (Vietnamese)":
            "https://moit.gov.vn/tin-tuc/phat-trien-nang-luong",
        "Ministry of Industry and Trade — foundational industry (Vietnamese)":
            "https://moit.gov.vn/tin-tuc/phat-trien-cong-nghiep/cong-nghiep-nen-tang",
        "Government Office of Vietnam — official documents (Vietnamese)":
            "https://vanban.chinhphu.vn/",
    },
}
ALLOWED_HOSTS = {
    "www.mod.go.jp", "www.kaiho.mlit.go.jp", "en.baochinhphu.vn",
    "bocongan.gov.vn", "moit.gov.vn", "vanban.chinhphu.vn",
}


class CountryPublisherNavigationTests(DeskCase):
    def test_exact_verified_indices_and_separate_moit_clocks(self):
        for slug, expected in LINKS.items():
            desk = load_registry().get(slug)
            self.assertEqual(desk.status, "live" if slug == "vietnam" else "shadow")
            self.assertEqual(desk.has_production_records, slug == "vietnam")
            actual = {s["name"]: s["publisher_url"]
                      for s in desk.research["source_families"]
                      if s.get("publisher_url")}
            self.assertEqual(actual, expected)
            for name, url in actual.items():
                with self.subTest(desk=slug, source=name):
                    parts = urlsplit(url)
                    self.assertEqual(parts.scheme, "https")
                    self.assertIn(parts.hostname, ALLOWED_HOSTS)
                    self.assertIsNone(parts.username)
                    self.assertIsNone(parts.password)
                    self.assertFalse(parts.query or parts.fragment)
        vietnam_sources = load_registry().get("vietnam").research["source_families"]
        self.assertEqual(len([s for s in vietnam_sources if "Ministry of Industry and Trade — " in s["name"]]), 2)
        self.assertIn("own isolated source family and reliability clock",
                      next(s["note"] for s in vietnam_sources if s["name"] == "Ministry of Industry and Trade — foundational industry (Vietnamese)"))

    def test_official_index_links_render_only_on_their_own_desks(self):
        for slug, expected in LINKS.items():
            html = self.page(slug + ".html")
            for url in expected.values():
                with self.subTest(desk=slug, url=url):
                    self.assertIn('href="' + url + '" rel="noopener noreferrer"', html)
            self.assertEqual(html.count("Open official publisher index"), len(expected))
            other = "vietnam" if slug == "japan" else "japan"
            for url in LINKS[other].values():
                self.assertNotIn(url, html)
            if slug == "japan":
                self.assertNotIn('href="archive.html?desk=' + slug + '"', html)
            # Vietnam may acquire genuine MPS article links after the Daily cycle.
            self.assertNotIn("data-reference-list", html)
            self.assertNotIn("state/shadow.db", html)
            self.assertNotIn("text_original", html)

    def test_jcg_manual_day_zero_is_distinct_from_mod_source_and_rights(self):
        desk = load_registry().get("japan")
        jcg = next(s for s in desk.research["source_families"]
                   if s["name"] == "Japan Coast Guard — English press releases")
        self.assertIn("manual October 8 Day 0", jcg["note"])
        # The row denied AI use and admission while the desk published both.
        for denial in ("AI use", "public-record admission"):
            self.assertNotIn(denial, jcg["note"])
        self.assertIn("Signed official links are admitted and published here", jcg["note"])
        self.assertIn("An AI model writes", jcg["note"])
        self.assertIn("unset or unavailable on October 12, before any link was admitted", jcg["note"])
        self.assertIn("No daily qualification or human source signoff is recorded", jcg["note"])
        self.assertNotIn("remains in shadow status", desk.status_explanation)
        self.assertIn("formal status is still shadow. That means that no Japanese source text "
                      "enters the archive as a record", desk.status_explanation)
        self.assertIn("per-version rights review", jcg["note"])
        # The JCG Day 0 history lives in the research note above; the desk
        # limit no longer frames JCG as unadmitted now that it publishes.
        self.assertIn("confers no Ministry of Defense original-text publication authority",
                      desk.limits[-1])
        self.assertNotIn("JCG's separate manual Day 0", desk.limits[-1])
        self.assertIn("30 scheduled MOD collection slots", desk.limits[-1])
        self.assertIn("8 of 142 news-feed items (6 percent) were PDF-format candidates",
                      desk.limits[1])
        self.assertNotIn("carried full text", desk.limits[1])
        self.assertIn("some PDF-published originals yield extractable text",
                      desk.status_explanation)

        self.assertIn("five text-bearing originals and 158 unretrieved URLs",
                      desk.research["volume_caveat"])
        self.assertIn("PDF source completeness and qualification remain unresolved",
                      desk.research["blockers"][1][0])
        self.assertIn("30 verified scheduled MOD collection slots",
                      desk.research["blockers"][1][1])
        self.assertIn("repository gate was observed unset or unavailable",
                      self.page("japan.html"))
        self.assertIn("30 scheduled MOD collection slots",
                      self.page("japan.html"))
        self.assertEqual(desk.status, "shadow")
        self.assertFalse(desk.has_production_records)
        self.assertNotIn("data-reference-list", self.page("japan.html"))

    def test_japan_link_only_six_originals_render_with_source_gates(self):
        """Check generated, publishable HTML, not just template literals."""
        from html.parser import HTMLParser

        from core.daily_machine_records import load as load_machine_records

        class OfficialArticleLinks(HTMLParser):
            """Every JCG article link, with the aria-label of its enclosing list."""
            def __init__(self):
                super().__init__()
                self.lists = []
                self.targets = []
            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if tag == "ol":
                    self.lists.append(values.get("aria-label"))
                if tag != "a":
                    return
                url = values.get("href", "")
                if url.startswith("https://www.kaiho.mlit.go.jp/e/topics_archive/article"):
                    self.targets.append((url, values.get("rel", ""),
                                         self.lists[-1] if self.lists else None))
            def handle_endtag(self, tag):
                if tag == "ol" and self.lists:
                    self.lists.pop()

        html = self.page("japan.html")
        parser = OfficialArticleLinks()
        parser.feed(html)
        fixed_list = "Six official Japan Coast Guard publication links"
        machine_list = "Machine explanations"
        identifiers = ("9399", "9424", "9436", "9453", "9455", "9465")
        # The six fixed link-only references stay exactly pinned.
        self.assertEqual(
            [url for url, _, where in parser.targets if where == fixed_list],
            ["https://www.kaiho.mlit.go.jp/e/topics_archive/article"
             + ident + ".html" for ident in identifiers],
        )
        # Admitted machine explanations each carry their own official-source
        # link; that set is derived from the admitted released Records (the
        # desk shows the latest five), never pinned, so valid corpus growth
        # passes and an unadmitted JCG link does not.
        admitted = [r["url"] for r in load_machine_records(TRACKED_DB)
                    if r["desk_id"] == "japan"][:5]
        self.assertEqual(
            [url for url, _, where in parser.targets if where == machine_list],
            admitted,
        )
        # D3: admitted link-only parents still awaiting an explanation, newest
        # ten, also derived (never pinned) and reconciled by the Japan guard.
        from core.daily_machine_records import load_all as load_record_pages
        metadata_list = "Official-link metadata Records"
        awaiting = [r["url"] for r in load_record_pages(TRACKED_DB)
                    if r["desk_id"] == "japan" and r.get("metadata_only")][:10]
        self.assertEqual(
            [url for url, _, where in parser.targets if where == metadata_list],
            awaiting,
        )
        # No JCG article link appears anywhere else on the page.
        self.assertEqual(
            [url for url, _, where in parser.targets
             if where not in (fixed_list, machine_list, metadata_list)],
            [],
        )
        self.assertTrue(all("noopener" in rel and "noreferrer" in rel
                            for _, rel, _ in parser.targets))
        for phrase in (
            "external official-source links only",
            "not archived IPR records",
            "rights-approved by IPR",
            held_phrases(bool(load_admitted_links(TRACKED_DB, "japan")), bool(admitted)).get(
                "All Japan production records remain held", "All Japan production records remain held"),
            "repository gate was observed unset or unavailable",
            "October 8 shadow capture is HTML text only",
            "Post-Day-0 source candidate; not a qualifying collecting day",
        ):
            self.assertIn(phrase, html)
        self.assertIn("https://www.kaiho.mlit.go.jp/questions/post-1.html", html)
        self.assertNotIn('href="archive.html?desk=japan"', html)
        self.assertNotIn("data-reference-list", html)
        self.assertNotIn("text_original", html)
        for slug in ("vietnam", "philippines", "indonesia", "korea"):
            other_html = self.page(slug + ".html")
            for ident in identifiers:
                self.assertNotIn("e/topics_archive/article" + ident + ".html",
                                 other_html)

    def test_japan_seven_mod_original_pdfs_render_only_on_japan(self):
        """Verify page output, not merely template source or a collector row."""
        from html.parser import HTMLParser

        class OfficialPDFLinks(HTMLParser):
            def __init__(self):
                super().__init__()
                self.links = []
            def handle_starttag(self, tag, attrs):
                if tag != "a":
                    return
                a = dict(attrs)
                url = a.get("href", "")
                if url.startswith("https://www.mod.go.jp/j/press/news/2026/") and url.endswith(".pdf"):
                    self.links.append((url, a.get("rel", "")))

        html = self.page("japan.html")
        parser = OfficialPDFLinks()
        # The seven reviewed historical notices are a separate directory from
        # live, admitted news-feed metadata, which may contain newer PDFs.
        historical = html.split('aria-labelledby="japan-mod-original-pdfs-title">', 1)[1].split('</section>', 1)[0]
        parser.feed(historical)
        expected = (
            "08/27b.pdf",
            "08/28a.pdf",
            "08/28b.pdf",
            "08/28f.pdf",
            "09/17a.pdf",
            "09/29d.pdf",
            "10/05b.pdf",
        )
        prefix = "https://www.mod.go.jp/j/press/news/2026/"
        self.assertEqual([url for url, _ in parser.links],
                         [prefix + suffix for suffix in expected])
        self.assertTrue(all("noopener" in rel and "noreferrer" in rel
                            for _, rel in parser.links))
        for phrase in (
            "Seven official Japan Ministry of Defense PDF links",
            "no extractable PDF text layer",
            "not machine-extracted records",
            "oversized October 2 original remains intentionally excluded",
            "not production IPR records",
            "conflicting with the later October 5 original",
            "not proof the activity occurred",
            "archived-text extraction parity",
            ("original-text and model use remain held" if load_admitted_links(TRACKED_DB, "japan")
             else "no production or model use is authorized"),
            "repository gate was observed unset or unavailable",
        ):
            self.assertIn(phrase, html)
        for forbidden in ('href="archive.html?desk=japan"', "data-reference-list",
                          "state/shadow.db", "text_original", "body_original"):
            self.assertNotIn(forbidden, html)
        for slug in ("vietnam", "philippines", "indonesia", "korea"):
            other = self.page(slug + ".html")
            for suffix in expected:
                self.assertNotIn(prefix + suffix, other)

    def test_blocked_institutions_not_made_clickable_by_accident(self):
        for slug in ("japan", "vietnam"):
            sources = load_registry().get(slug).research["source_families"]
            for source in sources:
                if ("Not reached" in source["format"]
                        or "challenged" in source["format"]
                        or "disabled source candidate" in source["format"]):
                    with self.subTest(desk=slug, source=source["name"]):
                        self.assertNotIn("publisher_url", source)

    def test_live_desk_and_philippines_counts_are_unaffected(self):
        self.assertEqual(
            sorted(d.slug for d in load_registry() if d.is_collecting),
            ["china", "korea", "singapore", "vietnam"])
        philippines = self.page("philippines.html")
        self.assertEqual(philippines.count("Open official publisher index"), 2)
        for slug in LINKS:
            self.assertNotIn(list(LINKS[slug].values())[0], philippines)


if __name__ == "__main__":
    unittest.main()
