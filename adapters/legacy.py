"""
Compatibility wrapper: existing `BaseScraper` subclasses behind the neutral
adapter contract.

This is the load-bearing decision of Phase 2. The five China scrapers work.
Their selectors, date matching and encoding handling represent months of
accumulated corrections against real sites, and rewriting them to a new
interface would risk all of it for no collection benefit. So they are not
rewritten: this adapter calls exactly the same methods, in exactly the same
order, as `BaseScraper.scrape()` does today.

    urls = get_article_urls()
    for url in urls:
        html = fetch(url)
        if not html: continue
        article = parse_article(url, html)
        if article: keep it

What changes is only what is *recorded* around that loop. Where `scrape()`
returns a bare list — which is why "MOD published nothing" and "MOD was
unreachable" have been indistinguishable for four weeks at a time — this
returns a structured `SourceRunResult` naming which happened.
"""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from typing import Iterator, List, Optional, Tuple

from core.collection import status as st
from core.collection import unread_pages
from core.collection.contract import (
    CandidateReference,
    CaptureResult,
    CollectionWindow,
    DiscoveryResult,
    ExtractedDocument,
    ExtractionResult,
    SourceAdapter,
    SourceHealthResult,
    SourceRunResult,
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def load_scraper_class(dotted: str):
    """
    Resolve "package.module:ClassName" from a desk manifest.

    Import errors are raised, not swallowed: a manifest naming an adapter that
    does not exist is a configuration defect, and a registry that quietly
    skipped it would recreate the silent-inert-source problem this phase exists
    to remove.
    """
    if not dotted or ":" not in dotted:
        raise ValueError(
            "adapter must be 'module.path:ClassName', got %r" % (dotted,)
        )
    module_path, class_name = dotted.split(":", 1)
    module = importlib.import_module(module_path)
    try:
        return getattr(module, class_name)
    except AttributeError:
        raise ImportError(
            "module %s has no attribute %r" % (module_path, class_name)
        )


#: Stored items a run may read to tell a dead article page from a dead site.
STORED_CHECKS = 3


class LegacyScraperAdapter(SourceAdapter):
    """Wraps one `BaseScraper` subclass."""

    #: Pages this source's earlier runs could not read, and whether this run
    #: looks at other dates than the next ordinary run would. Both are set by
    #: `pipeline.run` for a catch-up source; see `_unread_notes`.
    unread_before: Tuple[unread_pages.UnreadPage, ...] = ()
    other_dates: bool = False

    def __init__(self, source, scraper_class=None) -> None:
        super().__init__(source)
        self._scraper_class = scraper_class or load_scraper_class(source.adapter)
        self._scraper = None
        # A stub adapter declares itself. Xinhua Military's scraper returns []
        # by design because its listing is JS-rendered; without this flag it is
        # indistinguishable from a healthy source that published nothing, which
        # is precisely how it contributed zero rows for the life of the project
        # while every run reported success.
        self.implemented = not getattr(self._scraper_class, "IS_STUB", False)
        # A scraper that discovers by its own acquisition window declares it on
        # the class; `pipeline.production_window()` reads it from this adapter.
        # Every scraper that declares nothing keeps the single-day window.
        self.production_lookback_days = int(
            getattr(self._scraper_class, "PRODUCTION_LOOKBACK_DAYS", 0))
        # A scraper that can widen its window after a missed day declares it;
        # `pipeline.production_window()` then derives the lookback from this
        # source's last successful collection. Undeclared means unchanged.
        self.production_catchup = (
            getattr(self._scraper_class, "PRODUCTION_CATCHUP", False) is True)
        # How far back that may reach, when the scraper declares its own bound.
        self.production_catchup_max_days = int(
            getattr(self._scraper_class, "PRODUCTION_CATCHUP_MAX_DAYS",
                    unread_pages.CATCHUP_MAX_LOOKBACK_DAYS))
        # How old a listing date may be on an item posted late (0: not asked).
        self.production_late_days = int(
            getattr(self._scraper_class, "PRODUCTION_LATE_DAYS", 0))

    # ── construction ─────────────────────────────────────────────────────────

    def _get(self, window: Optional[CollectionWindow] = None):
        """Instantiate lazily so constructing the registry performs no I/O."""
        if self._scraper is None:
            kwargs = {}
            if window is not None:
                kwargs["target_date"] = window.target_date
                # Only scrapers that declare a window receive its lookback, so
                # the other constructors are called exactly as before.
                if getattr(self._scraper_class, "ACCEPTS_LOOKBACK", False):
                    kwargs["lookback_days"] = window.lookback_days
                # Recovery options go only to a scraper that declares them,
                # and only when the window carries them.
                if getattr(self._scraper_class, "ACCEPTS_RECOVERY_OPTIONS",
                           False):
                    if window.max_listing_pages is not None:
                        kwargs["max_listing_pages"] = window.max_listing_pages
                    if window.skip_url is not None and window.late_from is None:
                        kwargs["skip_url"] = window.skip_url
                if self.production_late_days:
                    kwargs["late_from"] = window.late_from
            self._scraper = self._scraper_class(**kwargs)
        return self._scraper

    @property
    def failed_fetches(self) -> List[str]:
        if self._scraper is None:
            return []
        return list(getattr(self._scraper, "failed_fetches", []))

    # ── contract ─────────────────────────────────────────────────────────────

    def discover(self, window: CollectionWindow) -> DiscoveryResult:
        scraper = self._get(window)
        try:
            urls = scraper.get_article_urls()
        except Exception as exc:
            return DiscoveryResult(
                self.slug, st.LISTING_FAILURE, [],
                error_detail="listing traversal raised: %s" % _brief(exc),
            )

        # True when some listing was read although nothing is left to request:
        # the unread ones are then named in the result (`_unread_notes`).
        listing_read = bool(urls) or getattr(scraper, "listings_read", 0) > 0
        refs, stored = [], []
        for url in urls:
            (stored if self._skips(window, url) else refs).append(
                CandidateReference(url=url, source_slug=self.slug))

        if refs:
            return DiscoveryResult(self.slug, st.OK, refs,
                                   already_stored=stored)

        # Zero references. The whole point of this phase is to say which zero.
        if self.failed_fetches and not listing_read:
            return DiscoveryResult(
                self.slug, st.LISTING_FAILURE, [],
                failed_endpoints=self.failed_fetches,
                error_detail=(
                    "%d listing fetch(es) exhausted all retries"
                    % len(self.failed_fetches)
                ),
            )
        if not self.implemented:
            return DiscoveryResult(
                self.slug, st.NOT_IMPLEMENTED, [],
                error_detail="adapter is a documented stub",
            )
        return DiscoveryResult(self.slug, st.OK_NO_PUBLICATIONS, [])

    def _skips(self, window: CollectionWindow, url: str) -> bool:
        """Whether a listed URL, or a late-listed copy, is already stored and need
        not be read."""
        # A scraper that takes recovery options skips stored URLs itself in a
        # recovery, the only window of its that sets `skip_url` alone.
        if window.skip_url is None or (window.late_from is None and getattr(
                self._scraper_class, "ACCEPTS_RECOVERY_OPTIONS", False)):
            return False
        if self._ordinary(window, url):
            return False
        listed = self._scraper._listing_dates.get(url)
        return window.skip_url(url) or (
            window.skip_copy is not None and listed is not None
            and window.skip_copy(
                self.slug, self._scraper.listing_texts.get(url, ()), listed))

    def _ordinary(self, window: CollectionWindow, url: str) -> bool:
        """Whether a widened production window lists this URL under a date that
        an ordinary day reads too."""
        if window.ordinary_from is None:
            return False
        if url in getattr(self._scraper, "undated", ()):
            return False
        listed = getattr(self._scraper, "_listing_dates", {}).get(url)
        return listed is None or listed >= window.ordinary_from

    def fetch(self, reference: CandidateReference) -> CaptureResult:
        scraper = self._get()
        try:
            html = scraper.fetch(reference.url)
        except Exception as exc:
            return CaptureResult(
                reference, st.FETCH_FAILURE, reference.url,
                error_detail="fetch raised: %s" % _brief(exc),
            )

        if not html:
            return CaptureResult(
                reference, st.FETCH_FAILURE, reference.url,
                error_detail="fetch returned no body (retries exhausted)",
            )

        import hashlib
        payload = html.encode("utf-8", "replace")
        return CaptureResult(
            reference=reference,
            status=st.OK,
            requested_url=reference.url,
            final_url=reference.url,
            content_type="text/html",
            payload_bytes=len(payload),
            payload_sha256=hashlib.sha256(payload).hexdigest(),
            retrieved_at=_now(),
            body=html,
        )

    def extract(self, capture: CaptureResult) -> ExtractionResult:
        if not capture.ok or capture.body is None:
            return ExtractionResult(
                self.slug, st.EXTRACTION_FAILURE, [],
                error_detail="no capture body to extract from",
            )
        scraper = self._get()
        try:
            article = scraper.parse_article(capture.requested_url, capture.body)
        except Exception as exc:
            return ExtractionResult(
                self.slug, st.EXTRACTION_FAILURE, [],
                error_detail="parser raised: %s" % _brief(exc),
            )

        if not article:
            return ExtractionResult(
                self.slug, st.EXTRACTION_FAILURE, [],
                error_detail="parser returned nothing for %s"
                             % capture.requested_url,
            )

        doc = ExtractedDocument(
            url=article.get("url", capture.requested_url),
            source_slug=article.get("source_slug", self.slug),
            title_original=article.get("title_original", "") or "",
            text_original=article.get("text_original", "") or "",
            published_date=article.get("published_date"),
            language_tag=getattr(self.source, "language_tag", None),
            extra={
                k: v for k, v in article.items()
                if k not in ("url", "source_slug", "title_original",
                             "text_original", "published_date")
            },
            # Verbatim parser output. Downstream normalization, dedup and the
            # keyword filter must receive exactly what they receive today.
            raw=dict(article),
        )
        return ExtractionResult(self.slug, st.OK, [doc])

    def healthcheck(self) -> SourceHealthResult:
        if not self.implemented:
            return SourceHealthResult(
                self.slug, st.NOT_IMPLEMENTED,
                "documented stub — no working collection path",
            )
        if not getattr(self.source, "enabled", True):
            return SourceHealthResult(
                self.slug, st.SKIPPED_DISABLED, "disabled in desk manifest",
            )
        try:
            load_scraper_class(self.source.adapter)
        except Exception as exc:
            return SourceHealthResult(
                self.slug, st.ADAPTER_ERROR,
                "adapter not importable: %s" % _brief(exc),
            )
        return SourceHealthResult(self.slug, st.OK, "configured and importable")

    # ── whole-source collection ──────────────────────────────────────────────

    def collect(
        self, window: CollectionWindow
    ) -> Tuple[SourceRunResult, List[ExtractedDocument]]:
        """
        Run discover → fetch → extract for this source.

        Mirrors `BaseScraper.scrape()` exactly, including the `if not html:
        continue` and `if article:` skips, so the documents produced here are
        the same documents the legacy path produces. Only the bookkeeping is new.
        """
        started = _now()
        result = SourceRunResult(
            source_slug=self.slug,
            status=st.OK,
            desk_id=getattr(self.source, "desk_id", None),
            started_at=started,
        )

        if not getattr(self.source, "enabled", True):
            result.status = st.SKIPPED_DISABLED
            result.completed_at = _now()
            return result, []

        discovery = self.discover(window)

        if not discovery.ok or not discovery.references:
            result.status = discovery.status
            result.error_detail = discovery.error_detail
            if discovery.ok:
                result.error_detail = "; ".join(
                    self._unread_notes(set(), []) + self._short_notes(window)
                ) or discovery.error_detail
            result.failed_fetches = len(self.failed_fetches)
            result.completed_at = _now()
            return result, []

        documents: List[ExtractedDocument] = []
        extraction_failures = 0
        raised = 0
        requested: List[CandidateReference] = []
        unread: List[str] = []
        for ref in self._to_request(window, discovery, documents):
            requested.append(ref)
            capture = self.fetch(ref)
            if not capture.ok:
                unread.append(ref.url)
                raised += ref.url not in self.failed_fetches
                continue
            result.fetched += 1
            extracted = self.extract(capture)
            if extracted.status == st.OK and extracted.documents:
                documents.extend(extracted.documents)
            else:
                extraction_failures += 1
                unread.append(ref.url)

        result.references_discovered = len(requested)
        # `extracted` counts documents the parser returned a structure for.
        # It is NOT the number of documents that yielded text — those differ
        # exactly when a page was reachable but unreadable, and conflating them
        # is what let a source report "34 read" while one of the 34 was an
        # empty shell.
        result.extracted = len(documents)
        # A body a parser withheld on purpose (it marks `text_held`, e.g. a
        # page republishing another agency's text) was read, not lost.
        held = [d for d in documents if (d.extra or {}).get("text_held")]
        held_ids = {id(d) for d in held}
        unusable = [d for d in documents
                    if not d.has_usable_text and id(d) not in held_ids]
        result.text_unavailable = len(held) + len(unusable)
        # A fetch that raised is not in the scraper's own list.
        result.failed_fetches = len(self.failed_fetches) + raised
        result.completed_at = _now()

        notes = []
        if extraction_failures:
            notes.append("%d of %d fetched page(s) failed extraction"
                         % (extraction_failures, result.fetched))

        if documents and len(unusable) < len(documents):
            # At least one document was actually read. A single unreadable page
            # is a gap in an otherwise working source, not an outage — calling
            # it one would hide the working majority behind a failure status.
            result.status = st.OK
            if held:
                notes.append(
                    "%d of %d parsed page(s) had their body held by the "
                    "parser (%s); titles, URLs and dates were kept"
                    % (len(held), len(documents), ", ".join(sorted(
                        {str(d.extra["text_held"]) for d in held}))))
            if unusable:
                notes.append(
                    "%d of %d parsed page(s) carried no usable text; their "
                    "titles, URLs and dates were kept"
                    % (len(unusable), len(documents)))
            if unread or self.unread_before or self.failed_fetches:
                notes.extend(self._unread_notes({r.url for r in requested}, unread))
            notes.extend(self._short_notes(window))
        elif documents:
            # Every document parsed and none carried text. Nothing readable was
            # obtained, so this is a failure — but not `ok_no_publications`,
            # which would claim the source had nothing to offer.
            result.status = st.EXTRACTION_FAILURE
            notes.append(
                "%d page(s) parsed, none carried usable text — check for "
                "source markup drift" % len(documents))
        elif result.fetched == 0:
            result.status = st.FETCH_FAILURE
            result.error_detail = (
                "%d reference(s) discovered, none could be fetched"
                % result.references_discovered
            )
        else:
            result.status = st.EXTRACTION_FAILURE
            notes.append(
                "%d page(s) fetched, none could be parsed — check for source "
                "markup drift" % result.fetched)

        if notes:
            result.error_detail = "; ".join(notes)
        return result, documents

    def _to_request(self, window: CollectionWindow, discovery: DiscoveryResult,
                    documents: List[ExtractedDocument],
                    ) -> Iterator[CandidateReference]:
        """The references, then, while none was read, a few of the stored items
        a widened production window left out. Without those, one dead article
        page can be all there is to request; a stored item that still loads
        shows that the source works, and one that does not, that it is down.
        `documents` is the caller's growing list.

        An old page cannot vouch for several recent ones: when an ordinary day
        would also find more than one page and read none, the run failed."""
        yield from discovery.references
        if window is None or window.ordinary_from is None or sum(
                self._ordinary(window, r.url) for r in discovery.references) > 1:
            return
        for ref in discovery.already_stored[:STORED_CHECKS]:
            # A stored page can be a heading with no text, which settles nothing.
            if any(d.has_usable_text or (d.extra or {}).get("text_held")
                   for d in documents):
                return
            yield ref

    def _unread_notes(self, requested: set, unread: List[str]) -> List[str]:
        """Name the pages this run could not read, and the listed ones an
        earlier run could not read that no later run will ask for.

        An ordinary run reaches back to every page still owed, so one it did
        not request has left the listing or the catch-up window: it is recorded
        as lost, once. It stays owed instead if a listing page failed, because
        that page may list it, or if this run looked at other dates. A listing
        page read again only after its bound had passed is recorded once too.
        """
        listings = [url for url in dict.fromkeys(self.failed_fetches)
                    if url not in requested]
        keep = self.other_dates or bool(listings)
        unread, lost, closed = list(unread), [], []
        for page in self.unread_before:
            if page.address in requested or page.address in listings:
                continue
            if page.is_listing:
                if page.owed and self.other_dates:
                    listings.append(page.address)
                elif not page.owed and not self.other_dates:
                    closed.append(page.address)
            elif page.owed and keep:
                unread.append(page.address)
            else:
                lost.append(page.address)
        notes = []
        if lost:
            notes.append(unread_pages.note(unread_pages.LOST, lost))
        if closed:
            notes.append(unread_pages.note(unread_pages.CLOSED, closed))
        if listings:
            notes.append(unread_pages.note(unread_pages.LISTINGS, listings))
        if unread:
            notes.append(unread_pages.note(unread_pages.ARTICLES, unread))
        return notes

    def _short_notes(self, window: CollectionWindow) -> List[str]:
        """Name the listings that end inside a widened window. While some page
        is owed, only one that was itself unread can have lost items."""
        listings = getattr(self._scraper, "short_listings", [])
        if not listings or window.lookback_days <= self.production_lookback_days:
            return []
        before = {p.address for p in self.unread_before if p.is_listing}
        short = [u for u in listings if not self.unread_before or u in before]
        return [unread_pages.note(unread_pages.SHORT, short)] if short else []


def _brief(exc: Exception, limit: int = 200) -> str:
    """
    One-line, length-capped exception text.

    Scraped sites are untrusted input; their content can reach exception
    messages. Logs get a bounded single line, never an unbounded blob of
    hostile page content and never a stack trace on a public surface.
    """
    text = "%s: %s" % (type(exc).__name__, exc)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
