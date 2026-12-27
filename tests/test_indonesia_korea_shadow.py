"""Offline tests replay exact official captures; never connect to a source."""
import copy
import hashlib
import io
import re
import requests
import json
import socket
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from core.collection import status as st
from core.collection.contract import (
    CollectionWindow, CandidateReference, CaptureResult, DiscoveryResult)
from core.manifests import load_all_desks, load_manifest
from scraper.sources import desk_shadow_http as http
from scraper.sources.id_kemhan import KemhanAdapter, LISTING as ID_LISTING, article_url as id_url
from scraper.sources.kr_policy_briefing import KoreaPolicyAdapter, LISTING as KR_LISTING, article_url as kr_url, hwpx_text
from scraper.sources.kr_policy_briefing import MULTIPLE_HWPX_ATTACHMENTS, MultipleHwpxAttachments
from scraper.sources.kr_policy_briefing import NO_HWPX_ATTACHMENT, NoHwpxAttachment
from scraper.sources.kr_policy_briefing import PDF_ORIGINAL_TEXT_HELD
from scripts import shadow_collect_desk as runner
from scripts import review_desk_shadow as reviewer
from scripts import watch_korea_shadow_slots as watch

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures/indonesia_korea"
ROWS = json.loads((FIX / "requests.json").read_text())
TARGET = date(2026, 10, 6)


def fixture(name):
    return (FIX / name).read_bytes()


class Response:
    def __init__(self, url, payload, status=200, ctype="text/html; charset=UTF-8", headers=None):
        self.url, self.payload, self.status_code = url, payload, status
        self.headers = {"Content-Type": ctype, **(headers or {})}

    def iter_content(self, chunk_size):
        for pos in range(0, len(self.payload), chunk_size):
            yield self.payload[pos:pos + chunk_size]

    def close(self):
        pass


class Session:
    def __init__(self, mutations=None):
        self.calls, self.mutations = [], mutations or {}
        self.timeouts = []

    def request(self, method, url, data, headers, **kwargs):
        assert self.trust_env is False
        assert headers["User-Agent"] == http.USER_AGENT
        assert headers["Accept-Encoding"] == "identity"
        assert kwargs["allow_redirects"] is False
        self.calls.append((method, url, data))
        self.timeouts.append((url, kwargs["timeout"]))
        if url in self.mutations:
            value = self.mutations[url]
            if isinstance(value, Exception):
                raise value
            return value
        for row in ROWS:
            original_url = row["url"]
            if "pressReleaseView.do" in original_url:
                original_url = kr_url(original_url)
            if original_url != url:
                continue
            if "pressReleaseList.do" in url and row.get("form") != data:
                continue
            if "capture" in row:
                headers = row.get("headers", {})
                ctype = next((v for k, v in headers.items() if k.lower() == "content-type"), "text/html")
                return Response(url, fixture(row["capture"]), row["status"], ctype)
        raise AssertionError("unrecorded request: " + repr((method, url, data)))


def adapter(desk, mutations=None):
    name, cls, _ = runner.DESKS[desk]
    source = load_manifest(ROOT / "shadow" / name / "manifest.json").sources[0]
    session = Session(mutations)
    return cls(source, session=session, sleeper=lambda _: None), session


def two_release_listing():
    """The real filtered listing cut to its first two MND releases."""
    soup = BeautifulSoup(fixture("korea-filtered.bin"), "html.parser")
    links = soup.select('a[href*="pressReleaseView.do"][href*="pageIndex="]')
    for link in links[2:]:
        link.parent.decompose()
    soup.select_one('#mainForm input[name="startDate"]')["value"] = "2026-10-02"
    soup.select_one(".result strong").string = "2"
    for link in soup.select(".paging a[onclick]"):
        if "pageLink(" in link["onclick"]:
            link.parent.decompose()
    return Response(KR_LISTING, str(soup).encode())


def korea_pair():
    """Those two releases in listing order: (release URL, HWPX URL, page bytes)."""
    probe, _ = adapter("korea", {KR_LISTING: two_release_listing()})
    pair = []
    for ref in probe.discover(CollectionWindow(TARGET, 4)).references:
        row = next(r for r in ROWS if "pressReleaseView.do" in r["url"]
                   and kr_url(r["url"]) == ref.url)
        page = fixture(row["capture"])
        pair.append((ref.url, probe.metadata(page.decode("utf-8"), ref.url)[2], page))
    assert len(pair) == 2
    return pair


# The MND adapter's own attachment cap; HTML and every other desk keep MAX_BYTES.
KR_ATTACHMENT_CAP = KoreaPolicyAdapter.ATTACHMENT_MAX_BYTES


def oversized(url, ctype="application/x-download", status=200, size=None):
    """One byte past the MND attachment cap (or size), with an honest length."""
    size = KR_ATTACHMENT_CAP + 1 if size is None else size
    return Response(url, b"x" * size, status, ctype, {"Content-Length": str(size)})


def padded_hwpx(payload, total):
    """A valid HWPX grown to exactly `total` bytes by one stored BinData member."""
    def build(pad):
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(payload)) as src, zipfile.ZipFile(out, "w") as dst:
            for info in src.infolist():
                dst.writestr(info, src.read(info))
            dst.writestr(zipfile.ZipInfo("BinData/padding.bin"), b"\0" * pad)
        return out.getvalue()
    pad = total - len(payload)
    body = build(pad)
    body = build(pad - (len(body) - total))
    assert len(body) == total
    return body


def two_hwpx(page, file_id="198599999", title=None, labels=True):
    """A real release page that publishes a second, differently named HWPX.

    Mirrors the observed 156790542 pattern (``..._게시.hwpx`` beside
    ``..._제공.hwpx``) on public fixture markup; no private capture is used.
    ``labels=False`` instead renames every attachment away from ``.hwpx``.
    """
    soup = BeautifulSoup(page, "html.parser")
    anchor = soup.select('a[href*="/common/download.do"]')[0]
    block = anchor.find_parent("p")
    original = parse_qs(urlsplit(anchor["href"]).query)["fileId"][0]
    if not labels:
        for text in soup.find_all(string=lambda s: s.strip().endswith(".hwpx")):
            text.replace_with(text.replace(".hwpx", ".pdf"))
        return str(soup).encode()
    second = copy.copy(block)
    for link in second.select("a[href]"):
        link["href"] = link["href"].replace("fileId=" + original, "fileId=" + file_id)
    for text in second.find_all(string=lambda s: s.strip().endswith(".hwpx")):
        text.replace_with(re.sub(r"(_게시)?\.hwpx(\s*)\Z", r"_제공.hwpx\2", text))
    block.insert_after(second)
    if title is not None:
        soup.select_one(".view_title h1").string = title
    return str(soup).encode()


def pdf_zip_only(page, file_id="198599998", title=None, links=True):
    """A real release page whose attachments are a PDF and a ZIP, no HWPX.

    Mirrors the observed 156791056 / 156791221 pattern (``..._게시.pdf`` beside
    a ``....zip`` photo archive) with synthetic labels on public fixture
    markup; no private capture is used. ``links=False`` removes every
    download link instead, leaving a page that publishes no attachment.
    """
    soup = BeautifulSoup(page, "html.parser")
    anchor = soup.select('a[href*="/common/download.do"]')[0]
    block = anchor.find_parent("p")
    if not links:
        for link in soup.select('a[href*="/common/download.do"]'):
            link.decompose()
        return str(soup).encode()
    original = parse_qs(urlsplit(anchor["href"]).query)["fileId"][0]
    for text in block.find_all(string=lambda s: s.strip().endswith(".hwpx")):
        text.replace_with("synthetic release_게시.pdf")
    second = copy.copy(block)
    for link in second.select("a[href]"):
        link["href"] = link["href"].replace("fileId=" + original, "fileId=" + file_id)
    for text in second.find_all(string=lambda s: s.strip().endswith(".pdf")):
        text.replace_with("synthetic release photos.zip")
    block.insert_after(second)
    if title is not None:
        soup.select_one(".view_title h1").string = title
    return str(soup).encode()


def download_links(page):
    """Each distinct download link the page publishes, in page order."""
    soup = BeautifulSoup(page, "html.parser")
    return list(dict.fromkeys("https://www.korea.kr" + a["href"]
                              for a in soup.select('a[href*="/common/download.do"]')))


def relabel(page, text):
    """Replace the first download anchor's file name (keeping its icon).

    ``text=""`` leaves only the icon, as lost or changed markup would.
    """
    soup = BeautifulSoup(page, "html.parser")
    anchor = soup.select('a[href*="/common/download.do"]')[0]
    names = [t for t in anchor.find_all(string=True) if t.strip()]
    assert len(names) == 1, names
    if text:
        names[0].replace_with(text)
    else:
        names[0].extract()
    return str(soup).encode()


def generic_button_first(page):
    """Move the first generic '내려받기' button before its file-name anchor."""
    soup = BeautifulSoup(page, "html.parser")
    anchor = soup.select('a[href*="/common/download.do"]')[0]
    button = soup.select_one("a.down")
    assert button["href"] == anchor["href"] and button.get_text(strip=True) == "내려받기"
    anchor.insert_before(button.extract())
    return str(soup).encode()


def hwpx_links(page):
    """Each distinct HWPX download link the page publishes, in sorted order."""
    soup = BeautifulSoup(page, "html.parser")
    return sorted({"https://www.korea.kr" + a["href"]
                   for a in soup.select('a[href*="/common/download.do"]')
                   if a.get_text(strip=True).lower().endswith(".hwpx")})


class Case(unittest.TestCase):
    def setUp(self):
        guard = mock.patch.object(socket.socket, "connect", side_effect=AssertionError("real network forbidden"))
        guard.start()
        self.addCleanup(guard.stop)


class Evidence(Case):
    def test_all_capture_bytes_match_the_native_request_ledger(self):
        for row in ROWS:
            if "capture" in row:
                data = fixture(row["capture"])
                self.assertEqual(hashlib.sha256(data).hexdigest(), row["sha256"])
                self.assertEqual(len(data), row["bytes"])

    def test_indonesia_manifest_is_absent_from_production_despite_public_directory(self):
        # Korea left this shadow pair through the owner activation
        # (scripts/korea_daily_activation.py); Indonesia remains shadow.
        # Indonesia's Kemhan family is a manual production registration
        # (runtime migration 3): the desk stays shadow and fetches nothing.
        indonesia = load_all_desks()["indonesia"]
        self.assertFalse(indonesia.desk.active)
        self.assertEqual({s.access_method for s in indonesia.sources}, {"manual"})
        entries = {d["slug"]: d for d in json.loads(
            (ROOT / "desks/registry.json").read_text())["desks"]}
        for slug in ("indonesia",):
            entry = entries[slug]
            self.assertTrue(entry["public"])
            self.assertEqual(entry["status"], "shadow")
            self.assertEqual(entry["manifest"], "desks/indonesia/manifest.json")
            self.assertFalse(entry["has_production_records"])

    def test_korean_ministry_policy_blocks_the_publication_paths(self):
        rules, _ = http.robots_policy(fixture("mnd-robots.bin").decode())
        self.assertFalse(http.robots_allows(rules, "https://www.mnd.go.kr/mnd/167/subview.do"))
        self.assertTrue(http.robots_allows(rules, "https://www.mnd.go.kr/mnd/index.do"))

    def test_portal_and_kemhan_policies_allow_the_declared_routes(self):
        for name, url in [("kemhan-robots.bin", ID_LISTING), ("korea-policy.bin", KR_LISTING)]:
            rules, delay = http.robots_policy(fixture(name).decode())
            self.assertTrue(http.robots_allows(rules, url))
            self.assertEqual(delay, 2)

    def test_longest_rule_allow_tie_named_group_and_crawl_delay(self):
        rules, delay = http.robots_policy("User-agent: *\nDisallow: /\nUser-agent: IndoPacificRecord\nDisallow: /secret*\nAllow: /secret/public$\nCrawl-delay: 4.5\n")
        self.assertTrue(http.robots_allows(rules, "https://www.korea.kr/briefing/"))
        self.assertFalse(http.robots_allows(rules, "https://www.korea.kr/secret/file"))
        self.assertTrue(http.robots_allows(rules, "https://www.korea.kr/secret/public"))
        self.assertEqual(delay, 4.5)


class Indonesia(Case):
    def test_discovery_retains_every_current_day_news_item(self):
        a, session = adapter("indonesia")
        result = a.discover(CollectionWindow(TARGET, 0))
        self.assertEqual(result.status, st.OK)
        self.assertEqual(len(result.references), 1)
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(a.listing_report["pages_walked"], 1)

    def test_pagination_walks_only_the_published_next_link(self):
        a, session = adapter("indonesia")
        result = a.discover(CollectionWindow(TARGET, 6))
        self.assertEqual(result.status, st.OK)
        self.assertGreater(len(result.references), 1)
        self.assertEqual(a.listing_report["pages_walked"], 2)
        self.assertEqual(session.calls[-1][1], ID_LISTING + "/page/2")

    def test_original_body_keeps_prose_wrapped_by_malformed_image_markup(self):
        a, _ = adapter("indonesia")
        ref = a.discover(CollectionWindow(TARGET, 0)).references[0]
        result = a.extract(a.fetch(ref))
        self.assertEqual(result.status, st.OK)
        doc = result.documents[0]
        self.assertTrue(doc.text_original.startswith("Jakarta –"))
        self.assertTrue(doc.text_original.endswith("(Biro Infohan Setjen Kemhan)"))
        self.assertNotIn("Statistik Pengunjung", doc.text_original)
        self.assertEqual(doc.published_date, "2026-10-06")
        self.assertEqual(doc.extra["date_precision"], "day")
        self.assertIsNone(doc.extra["issuer"])

    def test_second_real_article_extracts_by_the_same_body_rule(self):
        a, _ = adapter("indonesia")
        url = next(r["url"] for r in ROWS if r.get("capture") == "kemhan-article-2.bin")
        doc = a.parse_article(fixture("kemhan-article-2.bin").decode(), url)
        self.assertTrue(doc.has_usable_text)
        self.assertEqual(doc.published_date, id_url(url)[1])

    def test_future_window_is_healthy_empty(self):
        a, _ = adapter("indonesia")
        self.assertEqual(a.discover(CollectionWindow(date(2026, 10, 7), 0)).status, st.OK_NO_PUBLICATIONS)

    def test_markup_loss_is_failure_not_silence(self):
        a, _ = adapter("indonesia", {ID_LISTING: Response(ID_LISTING, b"<html></html>")})
        self.assertEqual(a.discover(CollectionWindow(TARGET)).status, st.LISTING_FAILURE)

    def test_missing_next_page_is_failure(self):
        soup = BeautifulSoup(fixture("kemhan-news.bin"), "html.parser")
        for anchor in soup.select('a[href="' + ID_LISTING + '/page/2"]'):
            anchor.decompose()
        a, _ = adapter("indonesia", {ID_LISTING: Response(ID_LISTING, str(soup).encode())})
        self.assertEqual(a.discover(CollectionWindow(TARGET, 6)).status, st.LISTING_FAILURE)

    def test_repeated_page_fails_without_partial_candidates(self):
        url = ID_LISTING + "/page/2"
        payload = fixture("kemhan-news.bin").replace(b'>1</a>', b'>2</a>')
        a, _ = adapter("indonesia", {url: Response(url, payload)})
        result = a.discover(CollectionWindow(TARGET, 6))
        self.assertFalse(result.ok)
        self.assertEqual(result.references, [])

    def test_date_mismatch_and_foreign_url_are_refused(self):
        a, _ = adapter("indonesia")
        row = next(r for r in ROWS if r.get("capture") == "kemhan-article.bin")
        with self.assertRaises(ValueError):
            a.parse_article(fixture("kemhan-article.bin").decode().replace("6 Oktober 2026", "5 Oktober 2026"), row["url"])
        with self.assertRaises(ValueError):
            id_url(row["url"].replace("www.kemhan.go.id", "tni.mil.id"))


class Korea(Case):
    def test_native_current_day_discovery_fetch_and_document_extraction(self):
        a, session = adapter("korea")
        result = a.discover(CollectionWindow(TARGET))
        self.assertEqual(result.status, st.OK)
        self.assertEqual(len(result.references), 1)
        capture = a.fetch(result.references[0])
        extracted = a.extract(capture)
        self.assertEqual(extracted.status, st.OK)
        self.assertEqual(extracted.documents[0].published_date, "2026-10-06")
        self.assertEqual(len(session.calls), 4)
        self.assertFalse(any("mnd.go.kr" in c[1] for c in session.calls))

    def test_filtered_listing_preserves_all_listed_mnd_identities(self):
        a, session = adapter("korea")
        page = a.parse_listing(fixture("korea-filtered.bin").decode(),
                               (KR_LISTING, {"repCode": "A00005", "pageIndex": "1",
                                             "startDate": "2026-09-01", "endDate": "2026-10-06"}), 1)
        self.assertEqual(len(page.items), 20)
        self.assertEqual(page.next_request[1]["pageIndex"], "2")
        self.assertTrue(all(urlsplit(i["url"]).netloc == "www.korea.kr" for i in page.items))
        self.assertEqual(session.calls, [])

    def test_real_hwpx_documents_extract_as_original_korean(self):
        a, _ = adapter("korea")
        for n in (1, 2):
            row = next(r for r in ROWS if r.get("capture") == "korea-article-%d.bin" % n)
            url = kr_url(row["url"])
            body = fixture("korea-document-%d.bin" % n)
            a.documents[url] = (body, {"capture_sha256": hashlib.sha256(body).hexdigest(), "retrieved_at": row["retrieved_at"]})
            doc = a.parse_article(fixture("korea-article-%d.bin" % n).decode(), url)
            self.assertEqual(doc.text_original, hwpx_text(body))
            self.assertIn(doc.title_original, doc.text_original)
            self.assertEqual(doc.extra["issuer"], "국방부")
            self.assertEqual(doc.extra["publisher"], "대한민국 정책브리핑")
            self.assertEqual(doc.extra["body_scope"], "published_hwpx_text")
            self.assertNotIn("이 자료는 국방부의 보도자료를 전재", doc.text_original)

    def test_iframe_html_cannot_become_a_body_without_its_document(self):
        a, _ = adapter("korea")
        row = next(r for r in ROWS if r.get("capture") == "korea-article-1.bin")
        with self.assertRaisesRegex(ValueError, "not retrieved"):
            a.parse_article(fixture("korea-article-1.bin").decode(), kr_url(row["url"]))

    def test_two_published_hwpx_attachments_are_reported_never_chosen(self):
        a, _ = adapter("korea")
        row = next(r for r in ROWS if r.get("capture") == "korea-article-2.bin")
        url, page = kr_url(row["url"]), fixture("korea-article-2.bin")
        single = a.metadata(page.decode(), url)
        # One HWPX: unchanged result, the one published document link.
        self.assertEqual([single[2]], hwpx_links(page))
        doubled = two_hwpx(page)
        with self.assertRaises(MultipleHwpxAttachments) as caught:
            a.metadata(doubled.decode(), url)
        held = caught.exception
        self.assertIsInstance(held, ValueError)
        self.assertEqual((held.title, held.published), single[:2])
        self.assertEqual([link for link, _ in held.attachments], hwpx_links(doubled))
        self.assertEqual(len(held.attachments), 2)
        self.assertTrue(any(label.endswith("_게시.hwpx") for _, label in held.attachments))
        self.assertTrue(any(label.endswith("_제공.hwpx") for _, label in held.attachments))
        self.assertIn("no variant is selected", str(held))
        # Every link must still meet the document contract: one bad link is an
        # ordinary refusal, never an owner-review hold.
        with self.assertRaisesRegex(ValueError, "unexpected document link") as bad:
            a.metadata(two_hwpx(page, file_id="x1").decode(), url)
        self.assertNotIsInstance(bad.exception, MultipleHwpxAttachments)
        with self.assertRaisesRegex(ValueError, "exactly one published HWPX attachment required"):
            a.metadata(pdf_zip_only(page, links=False).decode(), url)

    def test_release_with_no_hwpx_attachment_is_reported_never_read(self):
        a, _ = adapter("korea")
        row = next(r for r in ROWS if r.get("capture") == "korea-article-2.bin")
        url, page = kr_url(row["url"]), fixture("korea-article-2.bin")
        single = a.metadata(page.decode(), url)
        other = pdf_zip_only(page)
        with self.assertRaises(NoHwpxAttachment) as caught:
            a.metadata(other.decode(), url)
        missing = caught.exception
        self.assertIsInstance(missing, ValueError)
        self.assertNotIsInstance(missing, MultipleHwpxAttachments)
        self.assertEqual((missing.title, missing.published), single[:2])
        self.assertEqual([link for link, _ in missing.links], download_links(other))
        self.assertEqual([label for _, label in missing.links],
                         ["synthetic release_게시.pdf", "synthetic release photos.zip"])
        self.assertIn("no published HWPX attachment", str(missing))
        # Every observed link must still meet the document contract.
        with self.assertRaisesRegex(ValueError, "unexpected document link") as bad:
            a.metadata(pdf_zip_only(page, file_id="x1").decode(), url)
        self.assertNotIsInstance(bad.exception, NoHwpxAttachment)
        # A page with no download link at all keeps the original refusal.
        with self.assertRaisesRegex(ValueError, "exactly one published HWPX attachment required") as gone:
            a.metadata(pdf_zip_only(page, links=False).decode(), url)
        self.assertNotIsInstance(gone.exception, NoHwpxAttachment)

    def test_no_hwpx_hold_needs_every_label_to_name_another_format(self):
        a, _ = adapter("korea")
        row = next(r for r in ROWS if r.get("capture") == "korea-article-2.bin")
        url, page = kr_url(row["url"]), fixture("korea-article-2.bin")
        hwpx_name = next(t.strip() for t in BeautifulSoup(page, "html.parser").find_all(string=True)
                         if t.strip().endswith(".hwpx"))
        refused = "download link label names no recognised non-HWPX format"
        # A label that names no recognised format does not prove the page
        # publishes zero HWPX files: the release fails the batch, never held.
        for name, changed in (
            ("size-suffixed HWPX name", relabel(page, hwpx_name + " (35KB)")),
            ("icon only, empty label", relabel(page, "")),
            ("digit-only suffix", relabel(page, "synthetic release 2026.12.01")),
            ("unrecognised extension", relabel(page, "synthetic release.hwpx1")),
            ("generic button first on a PDF/ZIP page", generic_button_first(pdf_zip_only(page))),
            ("one empty label beside a PDF", relabel(pdf_zip_only(page), "")),
        ):
            with self.subTest(name):
                with self.assertRaisesRegex(ValueError, refused) as caught:
                    a.metadata(changed.decode(), url)
                self.assertNotIsInstance(caught.exception, NoHwpxAttachment)
                self.assertNotIsInstance(caught.exception, MultipleHwpxAttachments)
        # The generic button never hides a real HWPX file name.
        self.assertEqual(a.metadata(generic_button_first(page).decode(), url),
                         a.metadata(page.decode(), url))
        # An HWP-only page is a hold: the format is recorded, nothing requested.
        with self.assertRaises(NoHwpxAttachment) as hwp:
            a.metadata(relabel(page, "synthetic release_게시.hwp").decode(), url)
        self.assertEqual([label for _, label in hwp.exception.links],
                         ["synthetic release_게시.hwp"])

    def test_real_empty_search_is_healthy_without_a_pagination_block(self):
        a, _ = adapter("korea")
        self.assertEqual(a.discover(CollectionWindow(date(2026, 10, 5))).status, st.OK_NO_PUBLICATIONS)

    def test_filter_loss_and_missing_empty_marker_are_failures(self):
        a, _ = adapter("korea")
        form = {"repCode": "A00005", "pageIndex": "1", "startDate": "2026-10-05", "endDate": "2026-10-05"}
        text = fixture("korea-empty.bin").decode()
        for bad in (text.replace('class="no_data"', 'class=""'), text.replace('value="A00005"', 'value=""')):
            with self.assertRaises(ValueError):
                a.parse_listing(bad, (KR_LISTING, form), 1)

    def test_malformed_or_entity_xml_is_refused(self):
        with self.assertRaises(ValueError):
            hwpx_text(b"<html>not a document</html>")
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("Contents/section0.xml", '<!DOCTYPE x [<!ENTITY y "z">]><x/>')
        with self.assertRaises(ValueError):
            hwpx_text(stream.getvalue())

    def test_an_archive_that_expands_past_its_limit_is_refused_before_it_is_read(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Contents/section0.xml", "<x/>")
            archive.writestr("BinData/padding.bin", b"\0" * 15_000_001)
        self.assertLess(len(stream.getvalue()), KR_ATTACHMENT_CAP)
        with self.assertRaisesRegex(ValueError, "expanded HWPX archive exceeds limit"):
            hwpx_text(stream.getvalue())


class Access(Case):
    def test_mnd_article_connection_failure_recovers_exact_original_once(self):
        korean, session = adapter("korea")
        ref = korean.discover(CollectionWindow(TARGET, 0)).references[0]
        original_request = session.request
        failures = [ref.url]

        def once(method, url, **kwargs):
            if failures and url == failures[0]:
                failures.pop()
                session.calls.append((method, url, kwargs["data"]))
                raise requests.ConnectionError("synthetic connection reset")
            return original_request(method, url, **kwargs)

        session.request = once
        result = korean.extract(korean.fetch(ref))
        self.assertEqual(result.status, st.OK)
        self.assertEqual(korean.transport_retries, 1)
        self.assertEqual([url for _, url, _ in session.calls].count(ref.url), 2)
        self.assertEqual([e["requested_url"] for e in korean.evidence].count(ref.url), 1)
        # The budget is collection-wide, not multiplied by the number of sources.
        session.mutations[ref.url] = requests.ConnectionError("still unavailable")
        self.assertEqual(korean.fetch(ref).status, st.FETCH_FAILURE)
        self.assertEqual([url for _, url, _ in session.calls].count(ref.url), 3)

    def test_mnd_attachment_timeout_can_recover_without_refetching_article(self):
        korean, session = adapter("korea")
        ref = korean.discover(CollectionWindow(TARGET, 0)).references[0]
        original_request = session.request
        failed = []

        def once(method, url, **kwargs):
            if "/common/download.do" in url and not failed:
                failed.append(url)
                session.calls.append((method, url, kwargs["data"]))
                raise requests.Timeout("synthetic document timeout")
            return original_request(method, url, **kwargs)

        session.request = once
        self.assertEqual(korean.extract(korean.fetch(ref)).status, st.OK)
        self.assertEqual(korean.transport_retries, 1)
        self.assertEqual([url for _, url, _ in session.calls].count(ref.url), 1)

    def test_mnd_access_tls_and_malformed_body_failures_never_retry(self):
        for failure in (
            requests.exceptions.SSLError("synthetic invalid TLS certificate"),
            Response(KR_LISTING, b"forbidden", 403),
            Response(KR_LISTING, b"unavailable", 503),
            Response(KR_LISTING, b"", 302),
            Response(KR_LISTING, b'<html><title>Just a moment</title></html>'),
            Response(KR_LISTING, b"<html>truncated"),
        ):
            with self.subTest(failure=type(failure).__name__):
                korean, session = adapter("korea", {KR_LISTING: failure})
                self.assertFalse(korean.discover(CollectionWindow(TARGET, 0)).ok)
                self.assertEqual(korean.transport_retries, 0)
                self.assertEqual([url for _, url, _ in session.calls].count(KR_LISTING), 1)

    def test_mnd_oversized_attachment_is_refused_once_unrecorded_with_header_facts(self):
        korean, session = adapter("korea")
        ref = korean.discover(CollectionWindow(TARGET, 0)).references[0]
        row = next(r for r in ROWS if "pressReleaseView.do" in r["url"]
                   and kr_url(r["url"]) == ref.url)
        document = korean.metadata(fixture(row["capture"]).decode("utf-8"), ref.url)[2]
        session.mutations[document] = oversized(document)
        capture = korean.fetch(ref)
        self.assertEqual(capture.status, st.OVERSIZED_RESPONSE)
        self.assertEqual(capture.error_detail, "response exceeds byte cap")
        # The release page itself is captured; only the attachment is refused.
        self.assertEqual(capture.payload_sha256,
                         hashlib.sha256(fixture(row["capture"])).hexdigest())
        self.assertEqual([url for _, url, _ in session.calls].count(document), 1)
        self.assertEqual(korean.transport_retries, 0)
        self.assertNotIn(document, [e["requested_url"] for e in korean.evidence])
        self.assertNotIn(ref.url, korean.documents)
        self.assertEqual(korean.attachment_refusals, {ref.url: {
            "status": st.OVERSIZED_RESPONSE, "http_status": 200,
            "content_type": "application/x-download",
            "declared_content_length": KR_ATTACHMENT_CAP + 1}})
        # Any other attachment refusal is recorded by status alone.
        session.mutations[document] = Response(document, b"<html>unavailable</html>")
        self.assertEqual(korean.fetch(ref).status, st.UNEXPECTED_CONTENT_TYPE)
        self.assertEqual(korean.attachment_refusals,
                         {ref.url: {"status": st.UNEXPECTED_CONTENT_TYPE}})
        # A refusal never survives into the next collection.
        korean.discover(CollectionWindow(TARGET, 0))
        self.assertEqual(korean.attachment_refusals, {})

    def test_korea_robots_timeout_is_extended_for_only_one_request(self):
        korean, korean_session = adapter("korea")
        self.assertEqual(korean.discover(CollectionWindow(TARGET, 0)).status, st.OK)
        self.assertEqual(korean_session.timeouts[0],
                         ("https://www.korea.kr/robots.txt", 45))
        self.assertTrue(all(timeout == 30 for _, timeout in korean_session.timeouts[1:]))
        indonesia, indonesia_session = adapter("indonesia")
        self.assertEqual(indonesia.discover(CollectionWindow(TARGET, 0)).status, st.OK)
        self.assertTrue(all(timeout == 30 for _, timeout in indonesia_session.timeouts))

    def test_korea_robots_first_timeout_retries_once_then_discovers(self):
        robots = "https://www.korea.kr/robots.txt"
        korean, session = adapter("korea")
        original_request = session.request
        first = [True]

        def once(method, url, data, headers, **kwargs):
            if first[0] and url == robots:
                first[0] = False
                session.calls.append((method, url, data))
                session.timeouts.append((url, kwargs["timeout"]))
                raise requests.Timeout("transient synthetic robots timeout")
            return original_request(method, url, data, headers, **kwargs)

        session.request = once
        outcome = korean.discover(CollectionWindow(TARGET, 0))
        self.assertEqual(outcome.status, st.OK)
        self.assertEqual(korean.robots_status, "read")
        self.assertEqual(korean.robots_timeout_retries, 1)
        self.assertEqual([url for _, url, _ in session.calls].count(robots), 2)
        self.assertEqual(session.timeouts[:2], [(robots, 45), (robots, 45)])
        self.assertEqual([x["requested_url"] for x in korean.evidence].count(robots), 1)
        self.assertEqual(session.calls[-1][1], KR_LISTING)

    def test_korea_robots_timeout_twice_fails_closed_with_no_listing(self):
        robots = "https://www.korea.kr/robots.txt"
        korean, session = adapter("korea", {robots: requests.Timeout("synthetic")})
        outcome = korean.discover(CollectionWindow(TARGET, 0))
        self.assertEqual(outcome.status, st.TIMEOUT)
        self.assertEqual(outcome.references, [])
        self.assertIsNone(korean.robots_status)
        self.assertEqual(korean.robots_timeout_retries, 1)
        self.assertIn("after one bounded retry", outcome.error_detail)
        self.assertEqual(session.calls, [("GET", robots, None)] * 2)
        self.assertEqual(session.timeouts, [(robots, 45)] * 2)
        self.assertEqual(korean.evidence, [])

    def test_korea_robots_permission_denial_is_never_retried(self):
        robots = "https://www.korea.kr/robots.txt"
        korean, session = adapter(
            "korea", {robots: Response(robots, b"forbidden", 403, "text/plain")})
        result = korean.discover(CollectionWindow(TARGET, 0))
        self.assertEqual(result.status, st.AUTH_FAILURE)
        self.assertEqual(korean.robots_timeout_retries, 0)
        self.assertEqual(session.calls, [("GET", robots, None)])
        self.assertEqual([e["requested_url"] for e in korean.evidence], [robots])

    def test_korea_listing_timeout_retries_once_then_fails_closed(self):
        korean, session = adapter(
            "korea", {KR_LISTING: requests.Timeout("synthetic listing timeout")})
        outcome = korean.discover(CollectionWindow(TARGET, 0))
        self.assertEqual(outcome.status, st.TIMEOUT)
        self.assertEqual(korean.robots_timeout_retries, 0)
        self.assertEqual(korean.transport_retries, 1)
        self.assertEqual([url for _, url, _ in session.calls].count(KR_LISTING), 2)
        self.assertEqual(len(session.calls), 3)

    def test_indonesia_robots_timeout_remains_single_attempt(self):
        robots = "https://www.kemhan.go.id/robots.txt"
        ind, session = adapter("indonesia", {robots: requests.Timeout("synthetic")})
        outcome = ind.discover(CollectionWindow(TARGET, 0))
        self.assertEqual(outcome.status, st.TIMEOUT)
        self.assertEqual(session.calls, [("GET", robots, None)])
        self.assertEqual(session.timeouts, [(robots, 30)])

    def test_policy_refusal_causes_no_listing_request(self):
        url = "https://www.kemhan.go.id/robots.txt"
        a, session = adapter("indonesia", {url: Response(url, b"User-agent: *\nDisallow: /", ctype="text/plain")})
        result = a.discover(CollectionWindow(TARGET))
        self.assertEqual(result.status, st.AUTH_FAILURE)
        self.assertEqual(len(session.calls), 1)

    def test_unreadable_or_html_robots_is_never_permission(self):
        url = "https://www.kemhan.go.id/robots.txt"
        for response in (Response(url, b"denied", 403, "text/plain"), Response(url, b"<html></html>")):
            a, session = adapter("indonesia", {url: response})
            self.assertFalse(a.discover(CollectionWindow(TARGET)).ok)
            self.assertEqual(len(session.calls), 1)

    def test_redirect_and_http_200_challenge_are_refused(self):
        for response, status in [(Response(ID_LISTING, b"", 302), st.DISALLOWED_REDIRECT),
                                 (Response(ID_LISTING, b'<html><title>Just a moment</title></html>'), st.ACCESS_CHALLENGED)]:
            a, _ = adapter("indonesia", {ID_LISTING: response})
            self.assertEqual(a.discover(CollectionWindow(TARGET)).status, status)

    def test_fetch_cannot_bypass_discovery(self):
        a, session = adapter("indonesia")
        result = a.fetch(CandidateReference(ID_LISTING, a.slug))
        self.assertEqual(result.status, st.AUTH_FAILURE)
        self.assertEqual(session.calls, [])


class Runner(Case):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"

    def go(self, run_id="r1", mutations=None, cap=40):
        a, _ = adapter("indonesia", mutations)
        return runner.run("indonesia", self.state, TARGET, 0, cap, run_id, "collector-sha", adapter=a)

    def test_original_records_captures_clock_and_append_only_ledger(self):
        entry = self.go()
        self.assertEqual(entry["result"], st.OK)
        self.assertEqual(entry["inserted"], 1)
        self.assertEqual(len(entry["requests"]), 3)
        before = {p: p.read_bytes() for p in (self.state / "ledger").glob("*.json")}
        clock = (self.state / "clock.json").read_bytes()
        second = self.go("r2")
        self.assertEqual(second["result"], st.OK_ALL_DUPLICATES)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(second["duplicates"], 1)
        self.assertEqual(clock, (self.state / "clock.json").read_bytes())
        self.assertEqual(len(list((self.state / "ledger").glob("*.json"))), 2)
        for p, body in before.items():
            self.assertEqual(p.read_bytes(), body)
        for p in (self.state / "captures").glob("*.bin"):
            self.assertEqual(p.stem, hashlib.sha256(p.read_bytes()).hexdigest())

    def test_failure_preserves_evidence_without_starting_clock_or_corpus(self):
        entry = self.go(mutations={ID_LISTING: Response(ID_LISTING, b"denied", 403)})
        self.assertEqual(entry["result"], st.AUTH_FAILURE)
        self.assertFalse((self.state / "clock.json").exists())
        self.assertFalse((self.state / "shadow.db").exists())
        self.assertEqual(len(entry["requests"]), 2)

    def test_extraction_failure_does_not_store_a_partial_batch(self):
        row = next(r for r in ROWS if r.get("capture") == "kemhan-article.bin")
        payload = fixture(row["capture"]).replace(b"6 Oktober 2026", b"5 Oktober 2026")
        entry = self.go(mutations={row["url"]: Response(row["url"], payload)})
        self.assertEqual(entry["result"], st.EXTRACTION_FAILURE)
        self.assertEqual(entry["inserted"], 0)
        self.assertFalse((self.state / "shadow.db").exists())

    def test_failure_after_one_complete_release_rolls_back_the_whole_batch(self):
        soup = BeautifulSoup(fixture("korea-filtered.bin"), "html.parser")
        links = soup.select('a[href*="pressReleaseView.do"][href*="pageIndex="]')
        for link in links[2:]:
            link.parent.decompose()
        soup.select_one('#mainForm input[name="startDate"]')["value"] = "2026-10-02"
        soup.select_one(".result strong").string = "2"
        for link in soup.select(".paging a[onclick]"):
            if "pageLink(" in link["onclick"]:
                link.parent.decompose()
        document = next(r["url"] for r in ROWS if r.get("capture") == "korea-document-2.bin")
        a, _ = adapter("korea", {KR_LISTING: Response(KR_LISTING, str(soup).encode()),
                                  document: Response(document, b"<html>unavailable</html>")})
        entry = runner.run("korea", self.state, TARGET, 4, adapter=a)
        self.assertEqual(entry["selected"], 2)
        self.assertEqual(entry["extracted"], 1)
        self.assertEqual(entry["inserted"], 0)
        self.assertFalse((self.state / "shadow.db").exists())
        self.assertFalse((self.state / "clock.json").exists())

    def korea(self, run_id, mutations=None, lookback=4):
        a, session = adapter("korea", dict({KR_LISTING: two_release_listing()},
                                           **(mutations or {})))
        return runner.run("korea", self.state, TARGET, lookback, run_id=run_id,
                          commit="collector-sha", adapter=a), session

    def stored_urls(self):
        with sqlite3.connect(self.state / "shadow.db") as db:
            return [row[0] for row in db.execute("SELECT url FROM shadow_records ORDER BY url")]

    def test_mnd_oversized_attachment_is_held_while_the_complete_release_is_stored(self):
        (kept, _, _), (held, held_document, held_page) = korea_pair()
        entry, session = self.korea("hold-1", {held_document: oversized(held_document)})
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "extracted", "inserted",
                                             "duplicates", "attachment_holds", "stored_total")],
                         [2, 1, 1, 1, 0, 1, 1])
        # A hold is neither retrieved nor a failure.
        self.assertEqual(entry["failures"], [])
        self.assertEqual([entry[k] for k in ("fetch_failures", "extraction_failures",
                                             "access_failures")], [0, 0, 0])
        self.assertNotIn("error_detail", entry)
        item, = entry["attachment_hold_items"]
        self.assertRegex(item.pop("published_date"), r"\A2026-10-0[2-6]\Z")
        self.assertEqual(item, {
            "url": held, "component": "hwpx_attachment",
            "status": st.OVERSIZED_RESPONSE, "detail": "response exceeds byte cap",
            "article_capture_sha256": hashlib.sha256(held_page).hexdigest(),
            "refused_response_recorded": False, "refused_http_status": 200,
            "refused_content_type": "application/x-download",
            "refused_declared_content_length": KR_ATTACHMENT_CAP + 1})
        # Custody holds only the complete release; the refused response left no
        # request row and no capture, and was requested exactly once.
        self.assertEqual(self.stored_urls(), [kept])
        requested = [r["requested_url"] for r in entry["requests"]]
        self.assertIn(held, requested)
        self.assertNotIn(held_document, requested)
        self.assertEqual([url for _, url, _ in session.calls].count(held_document), 1)
        self.assertTrue(all(p.stat().st_size <= http.MAX_BYTES
                            for p in (self.state / "captures").glob("*.bin")))
        self.assertTrue((self.state / "clock.json").exists())
        ledger, = (self.state / "ledger").glob("*.json")
        self.assertEqual(json.loads(ledger.read_text())["attachment_holds"], 1)

    def test_mnd_hold_with_nothing_new_fails_and_leaves_custody_byte_identical(self):
        (kept, _, _), (_, held_document, _) = korea_pair()
        self.korea("hold-1", {held_document: oversized(held_document)})
        before = {name: (self.state / name).read_bytes() for name in ("shadow.db", "clock.json")}
        entry, _ = self.korea("hold-2", {held_document: oversized(held_document)})
        # Never "all duplicates": that result means everything listed is stored.
        self.assertEqual((entry["result"], entry["health"]), (st.OVERSIZED_RESPONSE, "fail"))
        self.assertEqual(entry["error_detail"],
                         "size-held releases and no new release; no corpus write")
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "inserted",
                                             "duplicates", "attachment_holds")], [2, 1, 0, 1, 1])
        self.assertEqual(entry["failures"], [])
        self.assertNotIn("stored_total", entry)
        self.assertIsNone(entry["shadow_day"])
        self.assertEqual(entry["state_sha256_before"], entry["state_sha256_after"])
        for name, body in before.items():
            self.assertEqual((self.state / name).read_bytes(), body)
        self.assertEqual(self.stored_urls(), [kept])

    def test_mnd_batch_of_only_held_releases_fails_before_any_custody_is_created(self):
        (_, first_document, _), (_, second_document, _) = korea_pair()
        entry, _ = self.korea("hold-1", {first_document: oversized(first_document),
                                         second_document: oversized(second_document)})
        self.assertEqual((entry["result"], entry["health"]), (st.OVERSIZED_RESPONSE, "fail"))
        self.assertEqual(entry["error_detail"],
                         "only size-held releases remained; no corpus write")
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "extracted",
                                             "inserted", "attachment_holds")], [2, 0, 0, 0, 2])
        self.assertEqual(entry["failures"], [])
        self.assertNotIn("stored_total", entry)
        self.assertFalse((self.state / "shadow.db").exists())
        self.assertFalse((self.state / "clock.json").exists())

    def test_mnd_hold_never_rescues_a_batch_with_any_other_failure(self):
        (first, first_document, _), (second, second_document, _) = korea_pair()
        for label, mutations, status, counter in (
            ("unreadable sibling attachment",
             {first_document: oversized(first_document),
              second_document: Response(second_document, b"<html>unavailable</html>")},
             st.UNEXPECTED_CONTENT_TYPE, "fetch_failures"),
            ("sibling refused by the institution",
             {first_document: oversized(first_document),
              second: Response(second, b"forbidden", 403)},
             st.AUTH_FAILURE, "access_failures"),
            ("sibling extraction failure",
             {second_document: oversized(second_document),
              first_document: Response(first_document, b"not a zip archive",
                                       ctype="application/x-download")},
             st.EXTRACTION_FAILURE, "extraction_failures"),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "state"
                entry, _ = self.korea("mixed", mutations)
                self.assertEqual((entry["result"], entry["health"]), (status, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual(entry[counter], 1)
                self.assertEqual(len(entry["failures"]), 1)
                # The hold stays on the record, but nothing is stored.
                self.assertEqual(entry["attachment_holds"], 1)
                self.assertEqual(entry["inserted"], 0)
                self.assertFalse((self.state / "shadow.db").exists())
                self.assertFalse((self.state / "clock.json").exists())

    def test_mnd_only_an_ordinary_oversized_document_response_is_held(self):
        (_, _, _), (held, held_document, _) = korea_pair()
        for label, mutations in (
            ("oversized release page", {held: oversized(held, "text/html; charset=UTF-8",
                                                         size=http.MAX_BYTES + 1)}),
            ("oversized non-document body", {held_document: oversized(held_document, "text/html")}),
            ("oversized refusal body", {held_document: oversized(held_document, status=403)}),
            ("oversized error body", {held_document: oversized(held_document, status=503)}),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "state"
                entry, _ = self.korea("not-held", mutations)
                self.assertEqual((entry["result"], entry["health"]),
                                 (st.OVERSIZED_RESPONSE, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual((entry["attachment_holds"], entry["attachment_hold_items"]),
                                 (0, []))
                self.assertEqual([f["status"] for f in entry["failures"]],
                                 [st.OVERSIZED_RESPONSE])
                self.assertEqual(entry["fetch_failures"], 1)
                self.assertFalse((self.state / "shadow.db").exists())

    def test_mnd_release_already_in_custody_is_never_held(self):
        (_, _, _), (_, held_document, _) = korea_pair()
        first, _ = self.korea("clean-1")
        self.assertEqual((first["result"], first["inserted"], first["attachment_holds"]),
                         (st.OK, 2, 0))
        before = (self.state / "shadow.db").read_bytes()
        entry, _ = self.korea("hold-2", {held_document: oversized(held_document)})
        # Failing to re-verify a stored record is named and costs only itself.
        self.assertEqual((entry["result"], entry["health"]), (st.OK_ALL_DUPLICATES, "ok"))
        self.assertEqual([item["status"] for item in entry["nonblocking_failures"]],
                         [st.OVERSIZED_RESPONSE])
        self.assertEqual((entry["attachment_holds"], entry["fetch_failures"]), (0, 0))
        self.assertEqual((self.state / "shadow.db").read_bytes(), before)

    def test_mnd_held_release_is_stored_normally_once_it_can_be_retrieved(self):
        (kept, _, _), (held, held_document, _) = korea_pair()
        self.korea("hold-1", {held_document: oversized(held_document)})
        entry, _ = self.korea("clean-2")
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertEqual([entry[k] for k in ("retrieved", "inserted", "duplicates",
                                             "attachment_holds", "stored_total")],
                         [2, 1, 1, 0, 2])
        self.assertEqual(entry["attachment_hold_items"], [])
        self.assertEqual(self.stored_urls(), sorted([kept, held]))

    def document_fixture(self, document):
        row = next(r for r in ROWS if r["url"] == document and "capture" in r)
        return fixture(row["capture"])

    def test_mnd_hwpx_at_the_largest_observed_size_is_stored_without_a_hold(self):
        # 8,619,677 bytes: the largest MND HWPX refused so far (newsId
        # 156793054). Valid, stored padding.
        (kept, _, _), (held, held_document, _) = korea_pair()
        body = padded_hwpx(self.document_fixture(held_document), 8_619_677)
        self.assertGreater(len(body), http.MAX_BYTES)
        self.assertLessEqual(len(body), KR_ATTACHMENT_CAP)
        entry, session = self.korea("large-1", {held_document: Response(
            held_document, body, 200, "application/x-download",
            {"Content-Length": str(len(body))})})
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertEqual([entry[k] for k in ("retrieved", "extracted", "inserted",
                                             "attachment_holds", "stored_total")],
                         [2, 2, 2, 0, 2])
        self.assertEqual((entry["attachment_hold_items"], entry["failures"]), ([], []))
        self.assertEqual(self.stored_urls(), sorted([kept, held]))
        self.assertEqual([url for _, url, _ in session.calls].count(held_document), 1)
        self.assertIn(hashlib.sha256(body).hexdigest(),
                      [p.stem for p in (self.state / "captures").glob("*.bin")])

    def test_mnd_attachment_one_byte_past_its_own_cap_is_still_a_per_item_hold(self):
        (kept, _, _), (held, held_document, _) = korea_pair()
        entry, _ = self.korea("over-1", {held_document: oversized(
            held_document, size=KR_ATTACHMENT_CAP + 1)})
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        item, = entry["attachment_hold_items"]
        self.assertEqual((item["url"], item["status"], item["refused_http_status"],
                          item["refused_declared_content_length"]),
                         (held, st.OVERSIZED_RESPONSE, 200, 10_000_001))
        self.assertEqual(self.stored_urls(), [kept])

    def test_mnd_release_page_html_keeps_the_shared_cap(self):
        (_, _, _), (held, _, _) = korea_pair()
        entry, _ = self.korea("page-1", {held: oversized(
            held, "text/html; charset=UTF-8", size=http.MAX_BYTES + 1)})
        self.assertEqual((entry["result"], entry["health"]), (st.OVERSIZED_RESPONSE, "fail"))
        self.assertEqual((entry["attachment_holds"], entry["fetch_failures"]), (0, 1))
        self.assertFalse((self.state / "shadow.db").exists())

    def test_attachment_cap_is_raised_for_mnd_alone(self):
        from scraper.sources.jp_jcg_en import JCGEnglishAdapter
        from scraper.sources.kr_dapa_policy_briefing import KoreaDapaPolicyAdapter
        self.assertEqual(http.MAX_BYTES, 2_000_000)
        self.assertEqual(KoreaPolicyAdapter.ATTACHMENT_MAX_BYTES, 10_000_000)
        for cls in (http.ListingShadowAdapter, KemhanAdapter, JCGEnglishAdapter,
                    KoreaDapaPolicyAdapter):
            with self.subTest(cls.__name__):
                self.assertEqual(cls.ATTACHMENT_MAX_BYTES, http.MAX_BYTES)

    def test_attachment_hold_is_scoped_to_the_mnd_desk_by_exact_name(self):
        class Stub:
            """The same held-release adapter state, presented to every desk."""
            robots_status, listing_report, evidence, listed = "read", {}, [], {}
            url = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=1"
            attachment_refusals = {url: {
                "status": st.OVERSIZED_RESPONSE, "http_status": 200,
                "content_type": "application/x-download",
                "declared_content_length": http.MAX_BYTES + 1}}

            def discover(self, window):
                return DiscoveryResult("stub", st.OK, [CandidateReference(
                    self.url, "stub", None, window.target_date.isoformat())])

            def fetch(self, reference):
                return CaptureResult(reference, st.OVERSIZED_RESPONSE, reference.url,
                                     payload_sha256="0" * 64,
                                     error_detail="response exceeds byte cap")

        for desk, extra in (("indonesia", {}), ("japan_jcg", {}),
                            ("korea_dapa", {"dapa_original_access_authorized": True})):
            with self.subTest(desk), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "state"
                entry = runner.run(desk, state, TARGET, 0, 4, adapter=Stub(), **extra)
                self.assertEqual((entry["result"], entry["health"]),
                                 (st.OVERSIZED_RESPONSE, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual((entry["fetch_failures"], len(entry["failures"])), (1, 1))
                self.assertNotIn("attachment_holds", entry)
                self.assertNotIn("attachment_hold_items", entry)
                self.assertFalse((state / "shadow.db").exists())
        entry = runner.run("korea", self.state, TARGET, 0, 4, adapter=Stub())
        self.assertEqual((entry["attachment_holds"], entry["failures"]), (1, []))
        self.assertEqual(entry["error_detail"],
                         "only size-held releases remained; no corpus write")
        self.assertEqual(runner.ATTACHMENT_HOLD_DESKS, frozenset(("korea",)))
        self.assertEqual(runner.ATTACHMENT_HOLD_STATUSES, frozenset((st.OVERSIZED_RESPONSE,)))
        self.assertEqual(http.MAX_BYTES, 2_000_000)

    def test_mnd_hold_needs_the_captured_page_and_the_adapters_own_matching_refusal(self):
        url = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=1"
        ordinary = {"status": st.OVERSIZED_RESPONSE, "http_status": 200,
                    "content_type": "application/x-download",
                    "declared_content_length": http.MAX_BYTES + 1}

        def stub(refusals, page_sha256):
            class Stub:
                robots_status, listing_report, evidence, listed = "read", {}, [], {}
                attachment_refusals = refusals

                def discover(self, window):
                    return DiscoveryResult("stub", st.OK, [CandidateReference(
                        url, "stub", None, window.target_date.isoformat())])

                def fetch(self, reference):
                    return CaptureResult(reference, st.OVERSIZED_RESPONSE, reference.url,
                                         payload_sha256=page_sha256,
                                         error_detail="response exceeds byte cap")
            return Stub()

        cases = (("release page was never captured", {url: ordinary}, None),
                 ("adapter recorded no attachment refusal", {}, "0" * 64),
                 ("refusal recorded for another release", {url + "0": ordinary}, "0" * 64),
                 ("recorded refusal has a different status",
                  {url: dict(ordinary, status=st.FETCH_FAILURE)}, "0" * 64))
        for name, refusals, page_sha256 in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "state"
                entry = runner.run("korea", state, TARGET, 0, 4,
                                   adapter=stub(refusals, page_sha256))
                self.assertEqual((entry["result"], entry["health"]),
                                 (st.OVERSIZED_RESPONSE, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual((entry["attachment_holds"], entry["attachment_hold_items"]),
                                 (0, []))
                self.assertEqual((entry["fetch_failures"], len(entry["failures"])), (1, 1))
                self.assertFalse((state / "shadow.db").exists())

    def test_reviewer_reports_releases_a_healthy_attempt_left_out_of_custody(self):
        (_, _, _), (held, held_document, _) = korea_pair()
        self.korea("hold-1", {held_document: oversized(held_document)})
        report = reviewer.review(self.state, "korea", Path(self.tmp.name) / "packet", TARGET)
        self.assertEqual(report["records"], 1)
        self.assertEqual(report["findings"],
                         ["Size-held releases not in custody in attempt: hold-1",
                          "Listed release not in custody: " + held])

    def test_reviewer_reports_holds_on_a_failed_attempt_too(self):
        # The accepted "held, nothing new" day is a failed attempt; it must
        # still be reported (Fable review T5).
        (_, _, _), (_, held_document, _) = korea_pair()
        self.korea("hold-1", {held_document: oversized(held_document)})
        failed, _ = self.korea("hold-2", {held_document: oversized(held_document)})
        self.assertEqual((failed["health"], failed["attachment_holds"]), ("fail", 1))
        report = reviewer.review(self.state, "korea", Path(self.tmp.name) / "packet", TARGET)
        self.assertIn("Size-held releases not in custody in attempt: hold-2",
                      report["findings"])

    def run_main_korea(self, run_id, mutations):
        """Drive runner.main() as the private workflow does, adapter patched."""
        from contextlib import redirect_stderr, redirect_stdout
        original = runner.run
        a, _ = adapter("korea", dict({KR_LISTING: two_release_listing()}, **mutations))

        def patched(*args, **kwargs):
            return original(*args, adapter=a, **kwargs)
        with mock.patch.object(runner, "run", side_effect=patched), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return runner.main(["--desk", "korea", "--state-dir", str(self.state),
                                "--target-date", TARGET.isoformat(), "--lookback-days", "4",
                                "--run-id", run_id, "--commit", "collector-sha",
                                "--event-name", "workflow_dispatch"])

    def test_mnd_hold_exit_codes_match_recorded_health(self):
        # The private commit step asserts (health == "ok") == (exit == 0);
        # pin it for every hold outcome through main() (Fable review T12).
        (_, first_document, _), (_, held_document, _) = korea_pair()
        hold = {held_document: oversized(held_document)}
        self.assertEqual(self.run_main_korea("hold-1", hold), 0)
        before = {n: (self.state / n).read_bytes() for n in ("shadow.db", "clock.json")}
        self.assertEqual(self.run_main_korea("hold-2", hold), 1)
        for name, body in before.items():
            self.assertEqual((self.state / name).read_bytes(), body)
        with tempfile.TemporaryDirectory() as folder:
            self.state = Path(folder) / "state"
            both = {first_document: oversized(first_document),
                    held_document: oversized(held_document)}
            self.assertEqual(self.run_main_korea("hold-3", both), 1)
            self.assertFalse((self.state / "shadow.db").exists())
            self.assertFalse((self.state / "clock.json").exists())
        healths = []
        for ledger in sorted((Path(self.tmp.name) / "state" / "ledger").glob("*.json")):
            data = json.loads(ledger.read_text())
            healths.append((data["run_id"], data["health"]))
        self.assertEqual(sorted(healths), [("hold-1", "ok"), ("hold-2", "fail")])

    def test_mnd_hold_predicate_edges(self):
        # Fable review T2/T3/T4: only an HTTP 200 document response is held,
        # whatever the case of its type and whether or not it declares a length.
        (kept, _, _), (held, held_document, _) = korea_pair()

        def response(status=200, ctype="application/x-download", length="keep"):
            r = oversized(held_document, ctype, status)
            if ctype is None:
                del r.headers["Content-Type"]
            if length is None:
                del r.headers["Content-Length"]
            elif length != "keep":
                r.headers["Content-Length"] = length
            return r

        for label, r, is_held in (
            ("206 partial content", response(206), False),
            ("302 redirect body", response(302), False),
            ("no content type", response(ctype=None), False),
            ("upper-case document type", response(ctype="Application/ZIP"), True),
            ("no declared length", response(length=None), True),
            ("non-numeric declared length", response(length="abc"), True),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "state"
                entry, _ = self.korea("edge", {held_document: r})
                if is_held:
                    self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
                    item, = entry["attachment_hold_items"]
                    self.assertEqual(item["url"], held)
                    if label.startswith("no declared") or label.startswith("non-numeric"):
                        self.assertIsNone(item["refused_declared_content_length"])
                    self.assertEqual(self.stored_urls(), [kept])
                else:
                    self.assertEqual(entry["health"], "fail")
                    self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                    self.assertEqual(entry["attachment_holds"], 0)
                    self.assertEqual(len(entry["failures"]), 1)
                    self.assertFalse((self.state / "shadow.db").exists())

    def test_mnd_hold_requires_an_oversized_capture_status(self):
        # Fable review T1: a matching refusal record cannot turn another
        # capture failure into a hold.
        url = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=1"

        class Stub:
            robots_status, listing_report, evidence, listed = "read", {}, [], {}
            attachment_refusals = {url: {"status": st.EXTRACTION_FAILURE, "http_status": 200,
                                         "content_type": "application/zip",
                                         "declared_content_length": 10}}

            def discover(self, window):
                return DiscoveryResult("stub", st.OK, [CandidateReference(
                    url, "stub", None, window.target_date.isoformat())])

            def fetch(self, reference):
                return CaptureResult(reference, st.EXTRACTION_FAILURE, reference.url,
                                     payload_sha256="0" * 64, error_detail="bad archive")

        entry = runner.run("korea", self.state, TARGET, 0, 4, adapter=Stub())
        self.assertEqual((entry["attachment_holds"], entry["health"]), (0, "fail"))
        self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
        self.assertFalse((self.state / "shadow.db").exists())

    # --- Multiple published HWPX attachments (observed: newsId=156790542) ---

    def test_mnd_release_with_two_hwpx_attachments_is_held_and_the_rest_is_stored(self):
        (kept, kept_document, _), (held, held_document, held_page) = korea_pair()
        page = two_hwpx(held_page)
        links = hwpx_links(page)
        self.assertIn(held_document, links)
        entry, session = self.korea("multi-1", {held: Response(held, page)})
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertNotEqual(entry["result"], st.EXTRACTION_FAILURE)
        self.assertNotIn("error_detail", entry)
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "extracted", "inserted",
                                             "duplicates", "attachment_holds", "stored_total")],
                         [2, 1, 1, 1, 0, 1, 1])
        self.assertEqual(entry["failures"], [])
        self.assertEqual([entry[k] for k in ("fetch_failures", "extraction_failures",
                                             "access_failures")], [0, 0, 0])
        item, = entry["attachment_hold_items"]
        self.assertRegex(item.pop("published_date"), r"\A2026-10-0[2-6]\Z")
        labels = item.pop("attachment_labels")
        self.assertEqual(len(labels), 2)
        self.assertTrue(labels[0].endswith(".hwpx") and labels[1].endswith(".hwpx"))
        self.assertEqual(item, {
            "url": held, "component": "hwpx_attachment",
            "status": st.EXTRACTION_FAILURE, "hold_reason": MULTIPLE_HWPX_ATTACHMENTS,
            "detail": "2 published HWPX attachments; no variant is selected "
                      "automatically (owner review required)",
            "source_identity": "korea-policy:" + parse_qs(urlsplit(held).query)["newsId"][0],
            "article_capture_sha256": hashlib.sha256(page).hexdigest(),
            "attachment_urls": links,
            "attachments_requested": False, "variant_selected": None})
        # Neither variant was requested or stored; the kept release was.
        called = [url for _, url, _ in session.calls]
        self.assertEqual(called.count(kept_document), 1)
        for link in links:
            self.assertNotIn(link, called)
        self.assertEqual(self.stored_urls(), [kept])
        self.assertTrue((self.state / "clock.json").exists())
        # The persisted receipt carries the hold, and the slot watcher reads it.
        ledger, = (self.state / "ledger").glob("*.json")
        receipt = json.loads(ledger.read_text())
        self.assertEqual(receipt["attachment_holds"], 1)
        self.assertEqual(receipt["attachment_hold_items"][0]["hold_reason"],
                         MULTIPLE_HWPX_ATTACHMENTS)
        self.assertEqual(watch.attachment_holds(receipt), (1, {held}))
        report = reviewer.review(self.state, "korea", Path(self.tmp.name) / "packet", TARGET)
        self.assertTrue(any(f.endswith("attempt: multi-1") for f in report["findings"]))

    def test_mnd_size_hold_and_multi_hwpx_hold_together_store_nothing(self):
        (_, first_document, _), (held, _, held_page) = korea_pair()
        entry, _ = self.korea("mixed-holds", {first_document: oversized(first_document),
                                              held: Response(held, two_hwpx(held_page))})
        self.assertEqual((entry["result"], entry["health"]), (st.OVERSIZED_RESPONSE, "fail"))
        self.assertEqual(entry["error_detail"], "only held releases remained; no corpus write")
        self.assertEqual(sorted(i.get("hold_reason", i["status"]) for i in entry["attachment_hold_items"]),
                         [MULTIPLE_HWPX_ATTACHMENTS, st.OVERSIZED_RESPONSE])
        self.assertEqual((entry["attachment_holds"], entry["failures"]), (2, []))
        self.assertFalse((self.state / "shadow.db").exists())
        self.assertFalse((self.state / "clock.json").exists())

    def test_mnd_batch_of_only_multi_hwpx_releases_fails_before_any_custody(self):
        (first, _, first_page), (second, _, second_page) = korea_pair()
        entry, _ = self.korea("multi-only", {first: Response(first, two_hwpx(first_page)),
                                             second: Response(second, two_hwpx(second_page))})
        self.assertEqual((entry["result"], entry["health"]), (st.EXTRACTION_FAILURE, "fail"))
        self.assertEqual(entry["error_detail"], "only held releases remained; no corpus write")
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "inserted",
                                             "attachment_holds")], [2, 0, 0, 2])
        self.assertEqual(entry["failures"], [])
        self.assertFalse((self.state / "shadow.db").exists())
        self.assertFalse((self.state / "clock.json").exists())

    def test_mnd_multi_hwpx_hold_never_rescues_a_genuine_extraction_failure(self):
        (_, kept_document, _), (held, _, held_page) = korea_pair()
        entry, _ = self.korea("multi-mixed", {
            held: Response(held, two_hwpx(held_page)),
            kept_document: Response(kept_document, b"not a zip archive",
                                    ctype="application/x-download")})
        self.assertEqual((entry["result"], entry["health"]), (st.EXTRACTION_FAILURE, "fail"))
        self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
        self.assertEqual((entry["extraction_failures"], len(entry["failures"])), (1, 1))
        self.assertEqual(entry["attachment_holds"], 1)
        self.assertEqual(entry["inserted"], 0)
        self.assertFalse((self.state / "shadow.db").exists())
        self.assertFalse((self.state / "clock.json").exists())

    def test_mnd_other_attachment_defects_still_fail_the_whole_batch(self):
        (_, _, _), (held, _, held_page) = korea_pair()
        for label, page, detail in (
            ("second HWPX link breaks the document contract",
             two_hwpx(held_page, file_id="x1"), "unexpected document link"),
            ("two HWPX links on a page that disagrees with the listing",
             two_hwpx(held_page, title="다른 제목"), "release metadata disagrees with listing"),
            ("no download link at all", pdf_zip_only(held_page, links=False),
             "exactly one published HWPX attachment required; other formats unmeasured"),
            ("PDF/ZIP links on a page that disagrees with the listing",
             pdf_zip_only(held_page, title="다른 제목"), "release metadata disagrees with listing"),
            ("PDF/ZIP links, one breaking the document contract",
             pdf_zip_only(held_page, file_id="x1"), "unexpected document link"),
            ("size-suffixed HWPX label", relabel(held_page, "synthetic_게시.hwpx (35KB)"),
             "download link label names no recognised non-HWPX format; HWPX absence unproven"),
            ("icon-only download link", relabel(held_page, ""),
             "download link label names no recognised non-HWPX format; HWPX absence unproven"),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "state"
                entry, _ = self.korea("not-held", {held: Response(held, page)})
                self.assertEqual((entry["result"], entry["health"]),
                                 (st.EXTRACTION_FAILURE, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual((entry["attachment_holds"], entry["attachment_hold_items"]),
                                 (0, []))
                self.assertEqual(entry["failures"], [{"url": held, "stage": "fetch",
                                                      "status": st.EXTRACTION_FAILURE,
                                                      "detail": detail}])
                self.assertFalse((self.state / "shadow.db").exists())

    def test_mnd_multi_hwpx_release_already_in_custody_is_never_held(self):
        (_, _, _), (held, _, held_page) = korea_pair()
        first, _ = self.korea("clean-1")
        self.assertEqual((first["result"], first["inserted"]), (st.OK, 2))
        before = (self.state / "shadow.db").read_bytes()
        entry, _ = self.korea("multi-2", {held: Response(held, two_hwpx(held_page))})
        self.assertEqual((entry["result"], entry["health"]), (st.OK_ALL_DUPLICATES, "ok"))
        self.assertEqual([item["status"] for item in entry["nonblocking_failures"]],
                         [st.EXTRACTION_FAILURE])
        self.assertEqual((entry["attachment_holds"], entry["extraction_failures"]), (0, 0))
        self.assertEqual((self.state / "shadow.db").read_bytes(), before)

    def test_mnd_multi_hwpx_hold_exit_code_matches_recorded_health(self):
        (_, _, _), (held, _, held_page) = korea_pair()
        self.assertEqual(self.run_main_korea("multi-1", {held: Response(held, two_hwpx(held_page))}), 0)
        ledger, = (self.state / "ledger").glob("*.json")
        self.assertEqual(json.loads(ledger.read_text())["health"], "ok")

    def test_mnd_multi_hwpx_hold_needs_the_adapters_own_matching_record(self):
        url = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=1"
        detail = ("2 published HWPX attachments; no variant is selected "
                  "automatically (owner review required)")
        links = ["https://www.korea.kr/common/download.do?fileId=1&tblKey=GMN",
                 "https://www.korea.kr/common/download.do?fileId=2&tblKey=GMN"]
        ordinary = {"reason": MULTIPLE_HWPX_ATTACHMENTS, "detail": detail,
                    "attachment_urls": links, "attachment_labels": ["a_게시.hwpx", "a_제공.hwpx"]}

        def stub(records, page_sha256="0" * 64, status=st.EXTRACTION_FAILURE):
            class Stub:
                robots_status, listing_report, evidence, listed = "read", {}, [], {}
                attachment_ambiguities = records

                def discover(self, window):
                    return DiscoveryResult("stub", st.OK, [CandidateReference(
                        url, "stub", None, window.target_date.isoformat())])

                def fetch(self, reference):
                    return CaptureResult(reference, status, reference.url,
                                         payload_sha256=page_sha256, error_detail=detail)
            return Stub()

        cases = (("error text alone, no adapter record", {}, {}),
                 ("record for another release", {url + "0": ordinary}, {}),
                 ("record detail differs", {url: dict(ordinary, detail="other")}, {}),
                 ("unknown hold reason", {url: dict(ordinary, reason="other")}, {}),
                 ("only one attachment", {url: dict(ordinary, attachment_urls=links[:1],
                                                    attachment_labels=["a.hwpx"])}, {}),
                 ("duplicate attachment links", {url: dict(ordinary, attachment_urls=links[:1] * 2)}, {}),
                 ("labels do not match links", {url: dict(ordinary, attachment_labels=["a.hwpx"])}, {}),
                 ("release page was never captured", {url: ordinary}, {"page_sha256": None}),
                 ("not an extraction failure", {url: ordinary}, {"status": st.FETCH_FAILURE}))
        for name, records, options in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "state"
                entry = runner.run("korea", state, TARGET, 0, 4, adapter=stub(records, **options))
                self.assertEqual(entry["health"], "fail")
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual((entry["attachment_holds"], entry["attachment_hold_items"]),
                                 (0, []))
                self.assertEqual(len(entry["failures"]), 1)
                self.assertFalse((state / "shadow.db").exists())
        # The same record is held on the MND desk only, by exact desk name.
        for desk, extra in (("indonesia", {}), ("japan_jcg", {}),
                            ("korea_dapa", {"dapa_original_access_authorized": True})):
            with self.subTest(desk), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "state"
                entry = runner.run(desk, state, TARGET, 0, 4, adapter=stub({url: ordinary}), **extra)
                self.assertEqual((entry["result"], entry["health"]), (st.EXTRACTION_FAILURE, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertNotIn("attachment_holds", entry)
                self.assertFalse((state / "shadow.db").exists())
        entry = runner.run("korea", self.state, TARGET, 0, 4, adapter=stub({url: ordinary}))
        self.assertEqual((entry["attachment_holds"], entry["failures"]), (1, []))
        self.assertEqual(entry["attachment_hold_items"][0]["source_identity"], "korea-policy:1")
        self.assertEqual(entry["error_detail"], "only held releases remained; no corpus write")
        self.assertEqual(runner.ATTACHMENT_HOLD_REASONS,
                         frozenset((MULTIPLE_HWPX_ATTACHMENTS, NO_HWPX_ATTACHMENT,
                                    PDF_ORIGINAL_TEXT_HELD)))

    # --- No published HWPX attachment (observed: newsId=156791056, 156791221) ---

    def test_mnd_release_with_no_hwpx_attachment_is_held_and_the_rest_is_stored(self):
        (kept, kept_document, _), (held, _, held_page) = korea_pair()
        page = pdf_zip_only(held_page)
        links = download_links(page)
        self.assertEqual(len(links), 2)
        entry, session = self.korea("nohwpx-1", {held: Response(held, page)})
        self.assertEqual((entry["result"], entry["health"]), (st.OK, "ok"))
        self.assertNotIn("error_detail", entry)
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "extracted", "inserted",
                                             "duplicates", "attachment_holds", "stored_total")],
                         [2, 1, 1, 1, 0, 1, 1])
        self.assertEqual(entry["failures"], [])
        self.assertEqual([entry[k] for k in ("fetch_failures", "extraction_failures",
                                             "access_failures")], [0, 0, 0])
        item, = entry["attachment_hold_items"]
        self.assertRegex(item.pop("published_date"), r"\A2026-10-0[2-6]\Z")
        self.assertEqual(item, {
            "url": held, "component": "hwpx_attachment",
            "status": st.EXTRACTION_FAILURE, "hold_reason": NO_HWPX_ATTACHMENT,
            "detail": "no published HWPX attachment; 2 other download link(s) "
                      "not requested (formats unmeasured)",
            "source_identity": "korea-policy:" + parse_qs(urlsplit(held).query)["newsId"][0],
            "article_capture_sha256": hashlib.sha256(page).hexdigest(),
            "run_id": "nohwpx-1",
            "observed_download_urls": links,
            "observed_download_labels": ["synthetic release_게시.pdf",
                                         "synthetic release photos.zip"],
            "observed_download_formats": ["pdf", "zip"],
            "attachments_requested": False, "body_stored": False})
        # No observed link was requested; only the complete release is stored.
        called = [url for _, url, _ in session.calls]
        self.assertEqual(called.count(kept_document), 1)
        self.assertEqual(called.count(held), 1)
        for link in links:
            self.assertNotIn(link, called)
        self.assertEqual(self.stored_urls(), [kept])
        with sqlite3.connect(self.state / "shadow.db") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shadow_records WHERE url=?",
                                        (held,)).fetchone()[0], 0)
        self.assertTrue((self.state / "clock.json").exists())
        ledger, = (self.state / "ledger").glob("*.json")
        receipt = json.loads(ledger.read_text())
        self.assertEqual(receipt["attachment_hold_items"][0]["hold_reason"], NO_HWPX_ATTACHMENT)
        self.assertEqual(watch.attachment_holds(receipt), (1, {held}))
        report = reviewer.review(self.state, "korea", Path(self.tmp.name) / "packet", TARGET)
        self.assertTrue(any(f.endswith("attempt: nohwpx-1") for f in report["findings"]))
        # Once the release publishes its HWPX it is stored normally.
        later, _ = self.korea("nohwpx-2")
        self.assertEqual((later["result"], later["inserted"], later["duplicates"],
                          later["attachment_holds"]), (st.OK, 1, 1, 0))
        self.assertEqual(self.stored_urls(), sorted([kept, held]))

    def test_mnd_batch_of_only_no_hwpx_releases_fails_before_any_custody(self):
        (first, _, first_page), (second, _, second_page) = korea_pair()
        entry, _ = self.korea("nohwpx-only", {first: Response(first, pdf_zip_only(first_page)),
                                              second: Response(second, pdf_zip_only(second_page))})
        self.assertEqual((entry["result"], entry["health"]), (st.EXTRACTION_FAILURE, "fail"))
        self.assertEqual(entry["error_detail"], "only held releases remained; no corpus write")
        self.assertEqual([entry[k] for k in ("selected", "retrieved", "inserted",
                                             "attachment_holds")], [2, 0, 0, 2])
        self.assertEqual(entry["failures"], [])
        self.assertFalse((self.state / "shadow.db").exists())
        self.assertFalse((self.state / "clock.json").exists())

    def test_mnd_no_hwpx_hold_never_rescues_a_batch_with_any_other_failure(self):
        (_, kept_document, _), (held, _, held_page) = korea_pair()
        page = pdf_zip_only(held_page)
        for label, mutations, status, counter in (
            ("sibling integrity failure",
             {kept_document: Response(kept_document, b"not a zip archive",
                                      ctype="application/x-download")},
             st.EXTRACTION_FAILURE, "extraction_failures"),
            ("sibling transient transport failure after its one retry",
             {kept_document: requests.ConnectionError("reset")},
             st.FETCH_FAILURE, "fetch_failures"),
            ("sibling unreadable attachment",
             {kept_document: Response(kept_document, b"<html>unavailable</html>")},
             st.UNEXPECTED_CONTENT_TYPE, "fetch_failures"),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                self.state = Path(folder) / "state"
                entry, _ = self.korea("nohwpx-mixed", dict(mutations, **{held: Response(held, page)}))
                self.assertEqual((entry["result"], entry["health"]), (status, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual((entry[counter], len(entry["failures"])), (1, 1))
                self.assertEqual(entry["attachment_holds"], 1)
                self.assertEqual(entry["inserted"], 0)
                self.assertFalse((self.state / "shadow.db").exists())
                self.assertFalse((self.state / "clock.json").exists())

    def test_mnd_no_hwpx_release_already_in_custody_is_never_held(self):
        (_, _, _), (held, _, held_page) = korea_pair()
        first, _ = self.korea("clean-1")
        self.assertEqual((first["result"], first["inserted"]), (st.OK, 2))
        before = (self.state / "shadow.db").read_bytes()
        entry, _ = self.korea("nohwpx-2", {held: Response(held, pdf_zip_only(held_page))})
        self.assertEqual((entry["result"], entry["health"]), (st.OK_ALL_DUPLICATES, "ok"))
        self.assertEqual([item["status"] for item in entry["nonblocking_failures"]],
                         [st.EXTRACTION_FAILURE])
        self.assertEqual((entry["attachment_holds"], entry["extraction_failures"]), (0, 0))
        self.assertEqual((self.state / "shadow.db").read_bytes(), before)

    def test_mnd_multi_and_no_hwpx_holds_are_unchanged_together(self):
        (first, _, first_page), (second, _, second_page) = korea_pair()
        entry, _ = self.korea("both-kinds", {first: Response(first, two_hwpx(first_page)),
                                             second: Response(second, pdf_zip_only(second_page))})
        self.assertEqual((entry["health"], entry["attachment_holds"], entry["failures"]),
                         ("fail", 2, []))
        self.assertEqual(sorted(i["hold_reason"] for i in entry["attachment_hold_items"]),
                         sorted([MULTIPLE_HWPX_ATTACHMENTS, NO_HWPX_ATTACHMENT]))
        multi = next(i for i in entry["attachment_hold_items"]
                     if i["hold_reason"] == MULTIPLE_HWPX_ATTACHMENTS)
        # The multi-HWPX item keeps its exact shape: no fields from this hold.
        self.assertEqual(sorted(multi), sorted([
            "url", "component", "status", "hold_reason", "detail", "source_identity",
            "published_date", "article_capture_sha256", "attachment_urls",
            "attachment_labels", "attachments_requested", "variant_selected"]))
        self.assertFalse((self.state / "shadow.db").exists())

    def test_mnd_no_hwpx_hold_exit_code_matches_recorded_health(self):
        (_, _, _), (held, _, held_page) = korea_pair()
        self.assertEqual(self.run_main_korea("nohwpx-1",
                                             {held: Response(held, pdf_zip_only(held_page))}), 0)
        ledger, = (self.state / "ledger").glob("*.json")
        self.assertEqual(json.loads(ledger.read_text())["health"], "ok")

    def test_mnd_no_hwpx_hold_needs_the_adapters_own_matching_record(self):
        url = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=1"
        detail = ("no published HWPX attachment; 2 other download link(s) "
                  "not requested (formats unmeasured)")
        links = ["https://www.korea.kr/common/download.do?fileId=1&tblKey=GMN",
                 "https://www.korea.kr/common/download.do?fileId=2&tblKey=GMN"]
        ordinary = {"reason": NO_HWPX_ATTACHMENT, "detail": detail,
                    "observed_download_urls": links,
                    "observed_download_labels": ["a.pdf", "a.zip"],
                    "observed_download_formats": ["pdf", "zip"]}

        def stub(records, page_sha256="0" * 64, status=st.EXTRACTION_FAILURE):
            class Stub:
                robots_status, listing_report, evidence, listed = "read", {}, [], {}
                attachment_ambiguities = records

                def discover(self, window):
                    return DiscoveryResult("stub", st.OK, [CandidateReference(
                        url, "stub", None, window.target_date.isoformat())])

                def fetch(self, reference):
                    return CaptureResult(reference, status, reference.url,
                                         payload_sha256=page_sha256, error_detail=detail)
            return Stub()

        cases = (("error text alone, no adapter record", {}, {}),
                 ("record for another release", {url + "0": ordinary}, {}),
                 ("record detail differs", {url: dict(ordinary, detail="other")}, {}),
                 ("no observed link", {url: dict(ordinary, observed_download_urls=[],
                                                 observed_download_labels=[],
                                                 observed_download_formats=[])}, {}),
                 ("duplicate observed links",
                  {url: dict(ordinary, observed_download_urls=links[:1] * 2)}, {}),
                 ("labels do not match links",
                  {url: dict(ordinary, observed_download_labels=["a.pdf"])}, {}),
                 ("formats do not match links",
                  {url: dict(ordinary, observed_download_formats=["pdf"])}, {}),
                 ("an observed label is an HWPX file",
                  {url: dict(ordinary, observed_download_labels=["a.pdf", "a.HWPX"])}, {}),
                 ("an observed format is HWPX",
                  {url: dict(ordinary, observed_download_formats=["pdf", "hwpx"])}, {}),
                 ("an observed format is unnamed",
                  {url: dict(ordinary, observed_download_formats=["pdf", None])}, {}),
                 ("an observed format is empty",
                  {url: dict(ordinary, observed_download_formats=["", "zip"])}, {}),
                 ("an observed label is empty",
                  {url: dict(ordinary, observed_download_labels=["", "a.zip"],
                             observed_download_formats=[None, "zip"])}, {}),
                 ("an observed label is whitespace",
                  {url: dict(ordinary, observed_download_labels=[" ", "a.zip"])}, {}),
                 ("a format disagrees with its label",
                  {url: dict(ordinary, observed_download_formats=["zip", "zip"])}, {}),
                 ("a format is not a recognised non-HWPX format",
                  {url: dict(ordinary, observed_download_labels=["a.pdf", "a.hwpx1"],
                             observed_download_formats=["pdf", "hwpx1"])}, {}),
                 ("an uppercase format",
                  {url: dict(ordinary, observed_download_formats=["PDF", "zip"])}, {}),
                 ("release page was never captured", {url: ordinary}, {"page_sha256": None}),
                 ("not an extraction failure", {url: ordinary}, {"status": st.FETCH_FAILURE}))
        for name, records, options in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "state"
                entry = runner.run("korea", state, TARGET, 0, 4, adapter=stub(records, **options))
                self.assertEqual(entry["health"], "fail")
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertEqual((entry["attachment_holds"], entry["attachment_hold_items"]),
                                 (0, []))
                self.assertEqual(len(entry["failures"]), 1)
                self.assertFalse((state / "shadow.db").exists())
        # The same record is held on the MND desk only, by exact desk name.
        for desk, extra in (("indonesia", {}), ("japan_jcg", {}),
                            ("korea_dapa", {"dapa_original_access_authorized": True})):
            with self.subTest(desk), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "state"
                entry = runner.run(desk, state, TARGET, 0, 4, adapter=stub({url: ordinary}), **extra)
                self.assertEqual((entry["result"], entry["health"]), (st.EXTRACTION_FAILURE, "fail"))
                self.assertEqual(entry["error_detail"], "incomplete batch; no corpus write")
                self.assertNotIn("attachment_holds", entry)
                self.assertFalse((state / "shadow.db").exists())
        entry = runner.run("korea", self.state, TARGET, 0, 4, run_id="stub-run",
                           adapter=stub({url: ordinary}))
        self.assertEqual((entry["attachment_holds"], entry["failures"]), (1, []))
        item, = entry["attachment_hold_items"]
        self.assertEqual((item["source_identity"], item["run_id"], item["hold_reason"]),
                         ("korea-policy:1", "stub-run", NO_HWPX_ATTACHMENT))
        self.assertEqual(entry["error_detail"], "only held releases remained; no corpus write")

    def test_ambiguous_rerun_is_refused_before_state_creation(self):
        from contextlib import redirect_stderr
        with redirect_stderr(io.StringIO()):
            code = runner.main(["--desk", "indonesia", "--state-dir", str(self.state),
                                "--event-name", "schedule", "--cron-utc", "07:10", "--run-attempt", "2"])
        self.assertEqual(code, 2)
        self.assertFalse(self.state.exists())

    def test_wrong_desk_cannot_reuse_an_existing_corpus(self):
        self.go()
        with self.assertRaisesRegex(ValueError, "another desk"):
            runner.run("korea", self.state, TARGET)

    def test_korea_stores_both_capture_types_and_explicit_republication_metadata(self):
        a, _ = adapter("korea")
        entry = runner.run("korea", self.state, TARGET, 0, adapter=a)
        self.assertEqual(entry["result"], st.OK)
        self.assertEqual(len(entry["requests"]), 4)
        with sqlite3.connect(self.state / "shadow.db") as db:
            metadata = json.loads(db.execute("SELECT metadata_json FROM shadow_records").fetchone()[0])
        self.assertEqual(metadata["issuer"], "국방부")
        self.assertEqual(metadata["body_scope"], "published_hwpx_text")
        path = self.state / "captures" / (metadata["document_capture_sha256"] + ".bin")
        self.assertEqual(hwpx_text(path.read_bytes()), hwpx_text(fixture("korea-document-1.bin")))

    def test_window_over_cap_fails_before_body_fetch(self):
        # Korea only: Indonesia and JCG carry the excess forward by name.
        a, session = adapter("korea", {KR_LISTING: two_release_listing()})
        entry = runner.run("korea", self.state, TARGET, 4, 1, adapter=a)
        self.assertEqual(entry["result"], st.LISTING_FAILURE)
        self.assertEqual(entry["error_detail"], "window exceeds cap; no bodies fetched")
        self.assertEqual(entry["selected"], 0)
        self.assertFalse([c for c in session.calls if "pressReleaseView.do" in c[1]])
        self.assertFalse((self.state / "clock.json").exists())

    def test_reviewer_exports_originals_read_only_without_human_sign_off(self):
        self.go()
        before = reviewer.hash_files(self.state)
        report = reviewer.review(self.state, "indonesia", Path(self.tmp.name) / "packet", TARGET)
        self.assertEqual(report["records"], 1)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["mode"], "rehearsal")
        self.assertFalse(report["human_review_completed"])
        self.assertFalse(report["promotion_authorized"])
        self.assertEqual(reviewer.hash_files(self.state), before)
        protected = Path(self.tmp.name) / "other-checkout"
        with mock.patch.object(reviewer, "git", return_value=("worktree " + str(protected) + "\n").encode()):
            with self.assertRaisesRegex(ValueError, "outside collector"):
                reviewer.review(self.state, "indonesia", protected / "packet", TARGET)

    def test_reviewer_reports_capture_corruption_and_a_missing_logical_day(self):
        self.go()
        capture = next((self.state / "captures").glob("*.bin"))
        capture.write_bytes(b"")
        report = reviewer.review(self.state, "indonesia", Path(self.tmp.name) / "packet", date(2026, 10, 7))
        self.assertTrue(report["findings"])
        self.assertEqual(report["missing_successful_days"], ["2026-10-07"])

    def test_formal_review_reads_pinned_git_objects_and_refuses_foreign_branches(self):
        import subprocess
        self.go()
        repo = Path(self.tmp.name) / "git-state"
        repo.mkdir()
        import shutil
        shutil.copytree(self.state, repo / "state")
        def git(*args):
            return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL)
        git("init")
        git("checkout", "--orphan", reviewer.BRANCHES["indonesia"])
        git("add", "state")
        git("-c", "user.name=Fixture rehearsal", "-c", "user.email=fixture@example.invalid", "commit", "-m", "Fixture state only")
        commit = git("rev-parse", "HEAD").decode().strip()
        (repo / "state/clock.json").write_text("uncommitted fixture corruption")
        export = Path(self.tmp.name) / "export"
        tree = reviewer.export_commit(repo, commit, "indonesia", export)
        report = reviewer.review(export / "state", "indonesia", Path(self.tmp.name) / "packet", TARGET, commit, tree)
        self.assertEqual(report["mode"], "formal_commit_snapshot")
        self.assertEqual(report["findings"], [])
        with self.assertRaises(subprocess.CalledProcessError):
            reviewer.export_commit(repo, commit, "korea", Path(self.tmp.name) / "wrong")
        (repo / "unexpected").write_text("fixture contamination")
        git("add", "unexpected")
        git("-c", "user.name=Fixture rehearsal", "-c", "user.email=fixture@example.invalid", "commit", "-m", "Fixture contamination")
        bad_commit = git("rev-parse", "HEAD").decode().strip()
        with self.assertRaisesRegex(ValueError, "outside state"):
            reviewer.export_commit(repo, bad_commit, "indonesia", Path(self.tmp.name) / "contaminated")

    def test_legacy_public_workflow_is_a_retired_no_source_tombstone(self):
        raw = (ROOT / ".github/workflows/indonesia_korea_shadow.yml").read_text()
        self.assertIn("workflow_dispatch:", raw)
        self.assertNotIn("  schedule:", raw)
        self.assertNotIn("shadow/korea-policy-briefing", raw)
        self.assertNotIn("scripts/shadow_collect_desk.py", raw)
        self.assertNotIn("git push", raw)
        self.assertNotIn("git clone", raw)

    def test_repository_paths_and_symlink_state_are_refused(self):
        with self.assertRaises(ValueError):
            runner.assert_isolated(ROOT / "shadow/test-state")
        link = Path(self.tmp.name) / "link"
        link.symlink_to(self.state)
        with self.assertRaises(ValueError):
            runner.assert_isolated(link)
        protected = Path(self.tmp.name) / "other-collector-checkout"
        with mock.patch.object(runner.subprocess, "check_output", return_value="worktree " + str(protected) + "\n"):
            with self.assertRaises(ValueError):
                runner.assert_isolated(protected / "state")

    def test_no_relevance_translation_or_production_storage_in_runner(self):
        import ast
        source = (ROOT / "scripts/shadow_collect_desk.py").read_text()
        tree = ast.parse(source)
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        self.assertFalse(any("pla_watch.db" in s or "output/" in s for s in strings))


class RetiredPublicWorkflow(unittest.TestCase):
    def test_no_live_korea_collection_route_survives(self):
        raw = (ROOT / ".github/workflows/indonesia_korea_shadow.yml").read_text()
        self.assertEqual(raw.count("workflow_dispatch:"), 1)
        self.assertNotIn("schedule:", raw)
        self.assertNotIn("--state-dir", raw)
        self.assertNotIn("shadow/korea-policy-briefing", raw)



if __name__ == "__main__":
    unittest.main()
