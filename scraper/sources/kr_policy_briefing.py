"""MND-labeled releases republished by Korea Policy Briefing; not an MND wire.

The government portal's own robots policy governs this separate host. No
request is made to mnd.go.kr. HWPX attachments are read as bounded ZIP/XML;
iframe shells and metadata summaries are never used as release bodies.
"""
import hashlib
import io
import re
import sys
import zipfile
import zlib
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

from core.collection import status as st
from core.collection.contract import ExtractedDocument
from processing.pdf_text import (KOREAN_PDF_TEXT_RULE, MAGIC as PDF_MAGIC,
                                  MALFORMED as PDF_MALFORMED, PdfExtraction,
                                  extract_korean_pdf_text, pypdf_version)
from scraper.sources.desk_shadow_http import (DOCUMENT_TYPES, ListingShadowAdapter, Page,
                                              Refused)
from scraper.sources.id_kemhan import one
from scraper.sources.iso39 import date_py39

HOST = "www.korea.kr"
LISTING = "https://" + HOST + "/briefing/pressReleaseList.do"
ISSUER = "국방부"
MULTIPLE_HWPX_ATTACHMENTS = "multiple_hwpx_attachments"
NO_HWPX_ATTACHMENT = "no_hwpx_attachment"
# Founder decision 2 (7 December 2026): an MND release that publishes no HWPX
# and exactly one PDF labelled as the MND press release may be collected from
# that PDF. A PDF fetched on this lane whose text fails extraction is held.
# The ministry sometimes types the label without its space (newsId 156795363,
# 24 December 2026), so spaces are ignored and every other character must match.
MND_PDF_LABEL_MARK = "[국방부 보도자료]"
PDF_ORIGINAL_TEXT_HELD = "pdf_original_text_held"
PDF_BODY_SCOPE = "published_pdf_text"
PDF_DOCUMENT_TYPES = DOCUMENT_TYPES + ("application/pdf",)


def mnd_pdf_original(links):
    """The single MND press-release PDF among a release's links, or None.

    ``links`` are (url, label) pairs of a release that published no HWPX.
    Exactly one link must name a PDF whose label carries the MND press-release
    mark; photo ZIPs and any other file are never selected. Zero or several
    matches return None, so the release keeps its existing no-HWPX hold.
    """
    matches = [(url, label) for url, label in links
               if label_format(label) == "pdf" and
               "".join(MND_PDF_LABEL_MARK.split()) in "".join(label.split())]
    if len(matches) != 1:
        return None
    url = document_link(matches[0][0])
    return url, matches[0][1]


class MultipleHwpxAttachments(ValueError):
    """A release page publishes more than one valid HWPX attachment.

    Which variant (for example ``_게시`` or ``_제공``) is the release body is
    an owner decision. Nothing is selected or downloaded: the release is
    reported for review with every attachment link it published.
    """

    def __init__(self, title, published, attachments):
        super().__init__("%d published HWPX attachments; no variant is selected "
                         "automatically (owner review required)" % len(attachments))
        self.title, self.published = title, published
        self.attachments = tuple(sorted(attachments))  # (url, label) pairs


class NoHwpxAttachment(ValueError):
    """A release page publishes download links, none of them an HWPX file.

    Other formats (for example PDF or ZIP) are not measured and are never
    requested: nothing is downloaded and no other format becomes a body. The
    release is reported for review with the links and labels it published.
    """

    def __init__(self, title, published, links):
        super().__init__("no published HWPX attachment; %d other download link(s) "
                         "not requested (formats unmeasured)" % len(links))
        self.title, self.published = title, published
        self.links = tuple(links)  # (url, label) pairs in page order


# File extensions a download label may name for a release to be held as
# publishing no HWPX. This only classifies a hold: none of these formats is
# requested, measured or read. A label naming anything else (or nothing, or a
# truncated/suffixed HWPX name) is unexplained markup and fails the batch.
RECOGNISED_NON_HWPX_FORMATS = frozenset((
    "hwp", "pdf", "zip", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt",
    "jpg", "jpeg", "png", "gif"))


def label_format(label):
    """The file extension a download label names, lowercased, or None."""
    match = re.search(r"\.([A-Za-z0-9]{1,8})\Z", label)
    return match[1].lower() if match else None


def document_link(url):
    """Return the validated Policy Briefing HWPX download URL, or refuse."""
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    if (parts.netloc != HOST or parts.scheme != "https" or parts.path != "/common/download.do" or
            set(query) != {"fileId", "tblKey"} or query["tblKey"] != ["GMN"] or
            len(query["fileId"]) != 1 or not query["fileId"][0].isdigit()):
        raise ValueError("unexpected document link")
    return url


def article_url(url):
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    ids = query.get("newsId", [])
    if (parts.scheme != "https" or parts.netloc != HOST or parts.fragment or
            parts.path != "/briefing/pressReleaseView.do" or len(ids) != 1 or
            not re.fullmatch(r"[0-9]+", ids[0])):
        raise ValueError("not a Policy Briefing release URL")
    return "https://" + HOST + parts.path + "?newsId=" + ids[0]


# An archive a few times larger than any real release is refused, not read.
# Stored MND files expand by less than 1 MB over their packed size, so this
# leaves room above KoreaPolicyAdapter.ATTACHMENT_MAX_BYTES.
HWPX_EXPANDED_MAX_BYTES = 15_000_000


def hwpx_text(payload):
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            if len(entries) > 200 or len({i.filename for i in entries}) != len(entries):
                raise ValueError("oversized or duplicate-member HWPX archive")
            if sum(i.file_size for i in entries) > HWPX_EXPANDED_MAX_BYTES:
                raise ValueError("expanded HWPX archive exceeds limit")
            sections = sorted((i for i in entries if re.fullmatch(r"Contents/section[0-9]+\.xml", i.filename)),
                              key=lambda i: int(re.search(r"[0-9]+", i.filename)[0]))
            if not sections:
                raise ValueError("no HWPX document sections")
            paragraphs = []
            for section in sections:
                raw = archive.read(section)
                xml = raw.decode("utf-8", "strict")
                if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
                    raise ValueError("XML declarations refused")
                root = ET.fromstring(xml)
                for p in root.iter():
                    if p.tag.rsplit("}", 1)[-1] == "p":
                        # Direct runs only: table-cell paragraphs are visited in
                        # their own turn, never duplicated inside their parent.
                        strings = ["".join(t.itertext()) for run in p
                                   if run.tag.rsplit("}", 1)[-1] == "run" for t in run
                                   if t.tag.rsplit("}", 1)[-1] == "t"]
                        line = "".join(strings).strip()
                        if line:
                            paragraphs.append(line)
            if not paragraphs:
                raise ValueError("HWPX carries no original text")
            return "\n".join(paragraphs)
    except (zipfile.BadZipFile, zlib.error, ET.ParseError, RuntimeError, KeyError) as exc:
        raise ValueError("invalid HWPX document: " + type(exc).__name__)


class KoreaPolicyAdapter(ListingShadowAdapter):
    host, listing = HOST, LISTING
    # The Oct 12 2026 scheduled run timed out before robots completed.
    # Allow one extra, identically scoped robots GET after a transient timeout.
    # One additional transport retry TOTAL across listing/article/HWPX requests
    # per collection addresses the Oct 18 ConnectionError without replaying a
    # whole batch. Denials, TLS errors, redirects and invalid bodies never retry.
    # Parent transport still checks robots and enforces delay on every request.
    ROBOTS_TIMEOUT = 45
    # MND HWPX attachments only (binary requests). Five ordinary 200
    # application/x-download HWPX responses were refused at the shared
    # 2,000,000-byte cap, declaring 3,290,935-3,924,648 bytes (largest:
    # newsId 156791068), and a sixth, declaring 8,619,677, at 5,000,000
    # (newsId 156793054). 10,000,000 is also the largest capture that
    # audit_korea_source_fidelity reads; hwpx_text() still bounds the expanded
    # archive. HTML pages, robots and every other desk keep 2,000,000.
    ATTACHMENT_MAX_BYTES = 10_000_000
    # The PDF lane is for MND (kr_policy_mnd_releases) only. Subclasses for
    # other issuers must keep it off.
    PDF_ORIGINALS = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.documents = {}
        self.pdf_documents = {}
        self._pdf_request = False
        self.attachment_refusals = {}
        self.attachment_ambiguities = {}
        self.robots_timeout_retries = 0
        self.transport_retries = 0

    def _request(self, url, form=None, robots=False, binary=False):
        if not robots:
            try:
                return super()._request(url, form=form, binary=binary)
            except Refused as exc:
                cause = exc.__cause__
                if (self.transport_retries >= 1 or
                        not isinstance(cause, (requests.Timeout, requests.ConnectionError)) or
                        isinstance(cause, requests.exceptions.SSLError)):
                    raise
                self.transport_retries += 1
                print("Korea MND transient transport failure; one bounded retry after crawl delay",
                      file=sys.stderr)
                return super()._request(url, form=form, binary=binary)
        try:
            return super()._request(url, form=form, robots=True, binary=False)
        except Refused as exc:
            if exc.status != st.TIMEOUT or self.robots_timeout_retries >= 1:
                raise
            self.robots_timeout_retries += 1
            # No document requests can occur without a fresh, valid robots
            # response; the parent records last_request and enforces delay.
            print("Korea robots GET timed out; one bounded retry after crawl delay",
                  file=sys.stderr)
            try:
                return super()._request(url, form=form, robots=True, binary=False)
            except Refused as last:
                if last.status == st.TIMEOUT:
                    raise Refused(st.TIMEOUT,
                                  "robots request timed out after one bounded retry") from last
                raise

    def discover(self, window):
        self.robots_timeout_retries = 0
        self.transport_retries = 0
        self.attachment_refusals = {}
        self.attachment_ambiguities = {}
        return super().discover(window)

    def first_request(self, window):
        from datetime import timedelta
        self.documents = {}
        self.pdf_documents = {}
        return self.listing, {"repCode": "A00005", "pageIndex": "1",
                              "startDate": (window.target_date - timedelta(days=window.lookback_days)).isoformat(),
                              "endDate": window.target_date.isoformat()}

    def parse_listing(self, text, request, number):
        soup = BeautifulSoup(text, "html.parser")
        form = one(soup.select("form#mainForm"), "published search form")
        if form.get("action") != "/briefing/pressReleaseList.do" or form.get("method", "").lower() != "post":
            raise ValueError("search-form contract changed")
        for key, value in request[1].items():
            if one(form.select('input[name="' + key + '"]'), key).get("value") != value:
                raise ValueError("server did not retain requested search filter")
        if one(soup.select('label[for="A00005"]'), "ministry filter").get_text(strip=True) != ISSUER:
            raise ValueError("ministry code changed")
        items = []
        total_text = one(soup.select(".result strong"), "search-result count").get_text(strip=True).replace(",", "")
        if not total_text.isdigit():
            raise ValueError("unknown search-result count")
        total = int(total_text)
        for anchor in soup.select('a[href*="pressReleaseView.do"][href*="pageIndex="]'):
            source = one(anchor.select(".source"), "listing source").find_all("span", recursive=False)
            if len(source) != 2 or source[1].get_text(strip=True) != ISSUER:
                raise ValueError("ministry filter returned another issuer")
            published = date_py39(source[0].get_text(strip=True).replace(".", "-")).isoformat()
            if not request[1]["startDate"] <= published <= request[1]["endDate"]:
                raise ValueError("search returned a date outside the requested window")
            title = one(anchor.select("strong"), "release title").get_text(" ", strip=True)
            items.append({"url": article_url(urljoin(self.listing, anchor["href"])),
                          "date": published, "title": title})
        if not items:
            # A missing list alone is a failure; the site's explicit empty-state
            # marker is required (checked against the captured empty response).
            if (not soup.select(".list_type .no_data") or
                    one(soup.select(".result strong"), "result count").get_text(strip=True) != "0"):
                raise ValueError("missing release list without explicit empty marker")
            return Page([], declared_total=0)
        paging = one(soup.select(".paging"), "pagination")
        current = paging.select("a.on")
        if current and (len(current) != 1 or current[0].get_text(strip=True) != str(number)):
            raise ValueError("wrong search-page number")
        pages = [int(m[1]) for a in paging.select("a[onclick]")
                 for m in [re.fullmatch(r"pageLink\(([0-9]+)\); return false;", a["onclick"])] if m]
        if any(n > number for n in pages) and number + 1 not in pages:
            raise ValueError("search pagination omits next page")
        form_data = dict(request[1], pageIndex=str(number + 1))
        return Page(items, (self.listing, form_data) if number + 1 in pages else None, total)

    def metadata(self, text, url):
        soup = BeautifulSoup(text, "html.parser")
        canonical = one(soup.select('link[rel="canonical"]'), "canonical release link").get("href")
        if canonical != article_url(url):
            raise ValueError("canonical release identity disagrees")
        title = one(soup.select(".view_title h1"), "release title").get_text(" ", strip=True)
        info = one(soup.select(".variety .info"), "release provenance")
        published = date_py39(one(info.select("span:first-child"), "release date").get_text(strip=True).replace(".", "-")).isoformat()
        issuer = one(info.select('a.gotosite[href="/news/ministryNewsList.do?repCode=A00005"]'), "release issuer")
        if not issuer.get_text(strip=True).startswith(ISSUER):
            raise ValueError("release issuer changed")
        labels, published_links = {}, {}
        for a in soup.select('a[href*="/common/download.do"]'):
            label = a.get_text(strip=True)
            # The first anchor of each link carries its file name; a following
            # generic "download" button for the same link is not a label.
            published_links.setdefault(urljoin(url, a["href"]), label)
            if label.lower().endswith(".hwpx"):
                labels.setdefault(urljoin(url, a["href"]), label)
        if not labels:
            if not published_links:
                # No download link at all may be lost markup: never a hold.
                raise ValueError("exactly one published HWPX attachment required; other formats unmeasured")
            # Every observed link must still meet the document contract. None
            # is requested; no other format is read as a body.
            for link in published_links:
                document_link(link)
            # A hold claims the page published zero HWPX files, so every link
            # must name a recognised other format. An empty label (icon only),
            # a generic button label, a size-suffixed or unknown file name may
            # be an HWPX release in changed markup: fail loudly, never hold.
            for label in published_links.values():
                if label_format(label) not in RECOGNISED_NON_HWPX_FORMATS:
                    raise ValueError("download link label names no recognised non-HWPX "
                                     "format; HWPX absence unproven")
            raise NoHwpxAttachment(title, published, published_links.items())
        # Every published HWPX link must meet the document contract before
        # anything else is decided; one invalid link refuses the release.
        for link in labels:
            document_link(link)
        if len(labels) > 1:
            raise MultipleHwpxAttachments(title, published, labels.items())
        return title, published, next(iter(labels))

    def titles_match(self, listed, collected):
        # The portal detail heading can repeat ASCII spaces from the listing.
        # Compare only; keep original titles and every other character intact.
        return re.sub(r" {2,}", " ", listed) == re.sub(r" {2,}", " ", collected)

    def fetch(self, reference):
        self.attachment_ambiguities.pop(reference.url, None)
        capture = super().fetch(reference)
        if capture.status == st.OK:
            try:
                hint = self.references[reference.url]
                try:
                    title, published, url = self.metadata(capture.body, reference.url)
                except MultipleHwpxAttachments as ambiguous:
                    # Held for owner review only when the captured page is the
                    # listed release; a disagreeing page is an ordinary failure.
                    if (not self.titles_match(hint["title"], ambiguous.title) or
                            ambiguous.published != hint["date"]):
                        raise ValueError("release metadata disagrees with listing")
                    # No attachment is requested and no variant is chosen.
                    self.attachment_ambiguities[reference.url] = {
                        "reason": MULTIPLE_HWPX_ATTACHMENTS, "detail": str(ambiguous),
                        "attachment_urls": [link for link, _ in ambiguous.attachments],
                        "attachment_labels": [label for _, label in ambiguous.attachments]}
                    raise
                except NoHwpxAttachment as missing:
                    # Same rule: held only when the captured page is the listed
                    # release. No link is requested and no format is read.
                    if (not self.titles_match(hint["title"], missing.title) or
                            missing.published != hint["date"]):
                        raise ValueError("release metadata disagrees with listing")
                    chosen = (mnd_pdf_original(missing.links)
                              if self.PDF_ORIGINALS else None)
                    if chosen is not None:
                        # Founder decision 2: the one MND press-release PDF.
                        self._fetch_pdf_original(reference.url, missing, chosen)
                        return capture
                    self.attachment_ambiguities[reference.url] = {
                        "reason": NO_HWPX_ATTACHMENT, "detail": str(missing),
                        "observed_download_urls": [link for link, _ in missing.links],
                        "observed_download_labels": [label for _, label in missing.links],
                        "observed_download_formats": [label_format(label)
                                                      for _, label in missing.links]}
                    raise
                if not self.titles_match(hint["title"], title) or published != hint["date"]:
                    raise ValueError("release metadata disagrees with listing")
                try:
                    payload = self._request(url, binary=True)
                except Refused as exc:
                    # The release page is captured and agrees with the listing;
                    # only its attachment request was refused. Record which
                    # component failed. The runner alone decides what follows.
                    self.attachment_refusals[reference.url] = dict(
                        getattr(exc, "response_facts", {}), status=exc.status)
                    raise
                self.documents[reference.url] = (payload, dict(self.evidence[-1]))
            except (Refused, ValueError) as exc:
                capture.status = exc.status if isinstance(exc, Refused) else st.EXTRACTION_FAILURE
                capture.error_detail = str(exc)
        return capture

    def accepted_document_types(self):
        # application/pdf is accepted only while the MND PDF lane's own
        # request is in flight; every HWPX request keeps the shared set.
        if getattr(self, "_pdf_request", False):
            return PDF_DOCUMENT_TYPES
        return super().accepted_document_types()

    def _fetch_pdf_original(self, release_url, missing, chosen):
        """Fetch, verify and extract the single MND press-release PDF.

        Any refusal or unreliable extraction leaves the release out of
        custody. A refused request is recorded like an HWPX refusal; text that
        fails extraction is a typed hold carrying the archived PDF hash.
        """
        pdf_url, label = chosen
        self._pdf_request = True
        try:
            payload = self._request(pdf_url, binary=True)
        except Refused as exc:
            self.attachment_refusals[release_url] = dict(
                getattr(exc, "response_facts", {}), status=exc.status,
                component="pdf_attachment")
            raise
        finally:
            self._pdf_request = False
        evidence = dict(self.evidence[-1])
        # A document-typed response without the %PDF- signature is never
        # parsed: the extractor refuses it first as "malformed", which holds
        # the release below with the response's hash and no text.
        if payload.startswith(PDF_MAGIC):
            result = extract_korean_pdf_text(payload, title=missing.title)
        else:
            result = PdfExtraction(PDF_MALFORMED,
                                   detail="response lacks the %PDF- signature")
        if not result.ok:
            detail = ("MND PDF original held: %s; no partial text accepted"
                      % result.status)
            self.attachment_ambiguities[release_url] = {
                "reason": PDF_ORIGINAL_TEXT_HELD, "detail": detail,
                "extraction_status": result.status,
                "extraction_detail": result.detail[:300],
                "extraction_rule": KOREAN_PDF_TEXT_RULE,
                "document_url": pdf_url, "document_label": label,
                "document_capture_sha256": evidence["capture_sha256"],
                "observed_download_urls": [link for link, _ in missing.links],
                "observed_download_labels": [text for _, text in missing.links]}
            raise ValueError(detail)
        self.pdf_documents[release_url] = (payload, evidence, pdf_url, result)

    def parse_pdf_article(self, text, url):
        try:
            self.metadata(text, url)
        except NoHwpxAttachment as missing:
            chosen = mnd_pdf_original(missing.links)
            title, published = missing.title, missing.published
        else:
            raise ValueError("release now publishes an HWPX attachment")
        payload, evidence, pdf_url, result = self.pdf_documents[url]
        if chosen is None or chosen[0] != pdf_url:
            raise ValueError("MND PDF selection changed between fetch and parse")
        return ExtractedDocument(url, self.slug, title, result.text, published, "ko", {
            "source_identity": "korea-policy:" + parse_qs(urlsplit(url).query)["newsId"][0],
            "publisher": "대한민국 정책브리핑", "issuer": ISSUER,
            "publication_kind": "syndicated_press_release", "body_scope": PDF_BODY_SCOPE,
            "attachments_collected": True, "document_url": pdf_url,
            "document_label": chosen[1],
            "document_capture_sha256": evidence["capture_sha256"],
            "document_retrieved_at": evidence["retrieved_at"],
            "pdf_text_rule": KOREAN_PDF_TEXT_RULE,
            "pdf_library": "pypdf " + pypdf_version(),
            "pdf_page_count": result.page_count,
        })

    def parse_article(self, text, url):
        if url in self.pdf_documents:
            return self.parse_pdf_article(text, url)
        title, published, document_url = self.metadata(text, url)
        if url not in self.documents:
            raise ValueError("release attachment not retrieved; iframe is not body text")
        payload, evidence = self.documents[url]
        prose = hwpx_text(payload)
        return ExtractedDocument(url, self.slug, title, prose, published, "ko", {
            "source_identity": "korea-policy:" + parse_qs(urlsplit(url).query)["newsId"][0],
            "publisher": "대한민국 정책브리핑", "issuer": ISSUER,
            "publication_kind": "syndicated_press_release", "body_scope": "published_hwpx_text",
            "attachments_collected": True, "document_url": document_url,
            "document_capture_sha256": evidence["capture_sha256"],
            "document_retrieved_at": evidence["retrieved_at"],
        })
