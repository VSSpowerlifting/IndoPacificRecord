"""
The source adapter contract.

Every source — an HTML scraper, an RSS feed, a Telegram channel, a manual
deposit — presents the same four operations to the pipeline:

    discover(window)  -> DiscoveryResult   (candidate references)
    fetch(reference)  -> CaptureResult     (bytes + provenance)
    extract(capture)  -> ExtractionResult  (normalized document)
    healthcheck()     -> SourceHealthResult

Two constraints shaped the design:

  * **Python 3.9 at the time of writing** (CI now pins 3.13). An abstract base
    class rather than `typing.Protocol` with `runtime_checkable` generics, and
    `Optional[...]` rather than `X | None`.

  * **No network in unit tests.** Nothing here performs I/O. Adapters are
    constructed with their dependencies and every result type is a plain
    dataclass, so a contract test can hand an adapter saved fixture HTML and
    assert on the structured outcome without touching an official website.

The existing China scrapers are NOT rewritten to this shape. `adapters/legacy.py`
wraps them, which is what makes Phase 2 safe: the parsers that currently work
keep working, byte for byte, and only the reporting around them changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from core.collection import status as st
from core.collection.unread_pages import CATCHUP_MAX_LOOKBACK_DAYS


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ── Value types ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class CollectionWindow:
    """The period a run is collecting for. Dates are in the SOURCE's timezone."""

    target_date: date
    lookback_days: int = 0
    # `max_listing_pages` is set only by an explicit recovery window (pipeline
    # --lookback-days) and read only by a scraper that declares
    # ACCEPTS_RECOVERY_OPTIONS. `skip_url(url)` true means the URL is already
    # stored, so it is not fetched again. Recoveries set it, and so does a
    # widened production window of a source with its own catch-up bound; that
    # one also sets `ordinary_from`, the first date an ordinary day reads, and
    # items listed from then on are read again as on any day, so the batch
    # duplicate rules see them.
    max_listing_pages: Optional[int] = field(default=None, compare=False)
    skip_url: Optional[Callable[[str], bool]] = field(default=None,
                                                      compare=False)
    ordinary_from: Optional[date] = field(default=None, compare=False)
    # Set for a source that posts items under an earlier date: the first listing
    # date accepted besides the window. An item listed before `ordinary_from` is
    # requested only if `skip_url` and `skip_copy(slug, listing texts, date)` are
    # both false for it.
    late_from: Optional[date] = field(default=None, compare=False)
    skip_copy: Optional[Callable[[str, Iterable[str], date], bool]] = field(
        default=None, compare=False)

    @property
    def is_single_day(self) -> bool:
        return self.lookback_days == 0


@dataclass(frozen=True)
class CandidateReference:
    """A URL the adapter believes may be a publication in the window."""

    url: str
    source_slug: str
    discovered_via: Optional[str] = None     # which listing endpoint produced it
    hint_published_date: Optional[str] = None


@dataclass
class CaptureResult:
    """
    The raw retrieval of one reference.

    The provenance fields are deliberately WARC-compatible (requested vs final
    URL, status, headers, payload hash) so that moving to real WARC storage in
    Phase 3 is a change of writer, not a change of what we know about a capture.
    Nothing here is persisted yet — Phase 3 owns capture storage.
    """

    reference: CandidateReference
    status: str
    requested_url: str
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    content_type: Optional[str] = None
    payload_bytes: Optional[int] = None
    payload_sha256: Optional[str] = None
    retrieved_at: Optional[str] = None
    body: Optional[str] = None               # decoded text, not persisted
    error_detail: Optional[str] = None

    @property
    def ok(self) -> bool:
        return st.is_success(self.status)


@dataclass
class ExtractedDocument:
    """
    Normalized document. Field names match what `storage.db.insert_article`
    already expects, so the legacy path consumes this unchanged.
    """

    url: str
    source_slug: str
    title_original: str
    text_original: str
    published_date: Optional[str] = None
    language_tag: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    #: The exact dict the legacy parser returned, when this document came from a
    #: legacy adapter. Preserved verbatim so `as_article_dict()` can hand
    #: downstream stages byte-identical input to what they receive today —
    #: including which keys are absent, which is not the same as present-and-None
    #: to code that uses `in` or `.get(k, default)`.
    raw: Optional[Dict[str, Any]] = None

    @property
    def has_usable_text(self) -> bool:
        """
        Whether this document actually yielded readable text.

        A parser that returns a structure has not necessarily read anything.
        `parse_article()` reports success whenever it can build a dict, and an
        empty body arrives here as `""` — indistinguishable, by type, from a
        document that was read in full. The corpus holds 44 records with a
        complete title, canonical URL, date and content hash and a
        zero-character body: real items whose text was never captured.

        Whitespace counts as nothing, because a body of newlines is not text a
        reader or a model can use. Shortness is NOT emptiness: genuine short
        bulletins exist and a length threshold here would discard them.
        """
        return bool((self.text_original or "").strip())

    def as_article_dict(self) -> Dict[str, Any]:
        """
        Render to the dict shape the existing pipeline and storage layer use.

        When a raw parser dict is present it is returned as-is (copied). Building
        a fresh dict here would silently add `published_date: None` keys that the
        parser never emitted, changing what normalization and dedup see.
        """
        if self.raw is not None:
            return dict(self.raw)
        out = {
            "url": self.url,
            "source_slug": self.source_slug,
            "title_original": self.title_original,
            "text_original": self.text_original,
            "published_date": self.published_date,
        }
        out.update(self.extra)
        return out


@dataclass
class DiscoveryResult:
    """Outcome of listing traversal. `status` distinguishes silence from failure."""

    source_slug: str
    status: str
    references: List[CandidateReference] = field(default_factory=list)
    failed_endpoints: List[str] = field(default_factory=list)
    error_detail: Optional[str] = None
    #: Listed in the window, but left out because they are stored already.
    already_stored: List[CandidateReference] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return st.is_success(self.status)


@dataclass
class ExtractionResult:
    """Outcome of parsing captures into documents."""

    source_slug: str
    status: str
    documents: List[ExtractedDocument] = field(default_factory=list)
    error_detail: Optional[str] = None


@dataclass
class SourceHealthResult:
    """A cheap, offline-answerable statement about whether a source is usable."""

    source_slug: str
    status: str
    detail: Optional[str] = None


@dataclass
class SourceRunResult:
    """
    Everything one source did in one run.

    This is the record the aggregate run is built from, and the row written to
    `source_run_results`. It answers, per source: discovered, fetched,
    extracted, duplicates, new, rejected — and whether zero meant silence or
    breakage.
    """

    source_slug: str
    status: str
    desk_id: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    references_discovered: int = 0
    fetched: int = 0
    extracted: int = 0
    duplicates: int = 0
    new_documents: int = 0
    relevance_rejected: int = 0
    failed_fetches: int = 0
    #: Documents that PARSED but carried no usable text — the metadata-only
    #: shells. `None` means the run predates this measurement, which is not the
    #: same claim as zero: an old row observed nothing, and reporting a
    #: confident 0 for it would invent a fact the data cannot support.
    text_unavailable: Optional[int] = None
    error_detail: Optional[str] = None

    @property
    def usable_text(self) -> Optional[int]:
        """
        Documents that parsed AND yielded text. `None` when unmeasured.

        This is the number a reader means by "read". `extracted` is the number
        of documents the parser returned a structure for, and the two differ
        exactly when a page was reachable but unreadable.
        """
        if self.text_unavailable is None:
            return None
        return self.extracted - self.text_unavailable

    def __post_init__(self) -> None:
        st.validate(self.status)
        if self.text_unavailable is None:
            return
        if self.text_unavailable < 0:
            raise ValueError(
                "text_unavailable cannot be negative (got %r)"
                % (self.text_unavailable,))
        if self.text_unavailable > self.extracted:
            raise ValueError(
                "text_unavailable (%d) exceeds extracted (%d): a document "
                "cannot lack text without having parsed"
                % (self.text_unavailable, self.extracted))

    @property
    def is_failure(self) -> bool:
        return st.is_failure(self.status)

    @property
    def is_success(self) -> bool:
        return st.is_success(self.status)

    def summary_line(self) -> str:
        """One human-readable line. No secrets, no stack traces."""
        counts = (
            "discovered=%d fetched=%d extracted=%d dup=%d new=%d rejected=%d"
            % (self.references_discovered, self.fetched, self.extracted,
               self.duplicates, self.new_documents, self.relevance_rejected)
        )
        if self.text_unavailable:
            counts += " no-text=%d" % self.text_unavailable
        line = "%-18s %-22s %s" % (self.source_slug, self.status, counts)
        if self.error_detail:
            line += "  | %s" % self.error_detail
        return line


# ── The adapter interface ─────────────────────────────────────────────────────

class SourceAdapter(ABC):
    """
    Base for every source adapter.

    Implementations must not raise for expected failure modes. A timeout, a
    404 listing, a parser that finds nothing — all of those are *results*, with
    a status naming them. Raising is reserved for genuine programming errors,
    and even then the registry converts it to ADAPTER_ERROR rather than letting
    one source abort the run.
    """

    #: Set False by adapters that are documented stubs.
    implemented: bool = True

    #: Days before the target date that the scheduled production pipeline
    #: asks this adapter to discover, as `CollectionWindow.lookback_days`.
    #: Zero, a single-day window, is the default and is what every China
    #: source is handed; their legacy scrapers keep any window they need
    #: themselves (MOD China's seven dates, Xinhua's three). An adapter that
    #: discovers strictly by the window it is given must set this, or a day
    #: with no successful production run, and any document listed after the
    #: date it is stamped with, is never collected at all.
    production_lookback_days: int = 0

    #: Opt-in only. When True, `pipeline.production_window()` widens this
    #: adapter's lookback to the number of days since its last successful
    #: collection (bounded by `production_catchup_max_days`), so a day on
    #: which the scheduled run did not collect it is still reachable on the
    #: next run. False keeps exactly `production_lookback_days`.
    production_catchup: bool = False

    #: The most days a catch-up looks back, and the most days an unread page
    #: of this source stays owed (`core.collection.unread_pages`).
    production_catchup_max_days: int = CATCHUP_MAX_LOOKBACK_DAYS

    def __init__(self, source) -> None:
        self.source = source            # core.domain.Source
        self.slug = source.slug

    @abstractmethod
    def discover(self, window: CollectionWindow) -> DiscoveryResult:
        """Find candidate references published in the window."""

    @abstractmethod
    def fetch(self, reference: CandidateReference) -> CaptureResult:
        """Retrieve one reference."""

    @abstractmethod
    def extract(self, capture: CaptureResult) -> ExtractionResult:
        """Parse one capture into zero or more normalized documents."""

    def healthcheck(self) -> SourceHealthResult:
        """
        Default: report configuration state only. Deliberately offline — a
        healthcheck that hits the network cannot run in the test suite, and a
        healthcheck that cannot run in the test suite does not get run.
        """
        if not self.implemented:
            return SourceHealthResult(
                self.slug, st.NOT_IMPLEMENTED,
                "adapter is a documented stub",
            )
        if not getattr(self.source, "enabled", True):
            return SourceHealthResult(
                self.slug, st.SKIPPED_DISABLED, "disabled in desk manifest",
            )
        return SourceHealthResult(self.slug, st.OK, "configured")

    # ── generic whole-source collection ──────────────────────────────────────
    #
    # No `failed_fetches` property is declared here on purpose: at least one
    # existing direct-contract adapter (`scraper.sources.jp_mod.JPModAdapter`)
    # assigns `self.failed_fetches = [...]` as a plain writable instance
    # attribute in `__init__`, which a read-only property on this base class
    # would break (`AttributeError: can't set attribute`). `collect()` below
    # reads it defensively instead, so every shape keeps working: a plain
    # instance attribute, a subclass `@property` (`LegacyScraperAdapter`), or
    # its absence (`SGMindefAdapter`, which reports failure only through
    # `DiscoveryResult`/`CaptureResult` status).

    def collect(
        self, window: CollectionWindow
    ) -> Tuple[SourceRunResult, List[ExtractedDocument]]:
        """
        Run discover -> fetch -> extract for this source.

        Generic implementation for any adapter that implements only the three
        abstract methods above. Mirrors
        `adapters.legacy.LegacyScraperAdapter.collect` exactly, so a source's
        collection semantics do not depend on which adapter shape it uses.
        `LegacyScraperAdapter` defines its own `collect()` and is unaffected
        by this method existing here.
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
        result.references_discovered = len(discovery.references)

        if not discovery.ok or not discovery.references:
            result.status = discovery.status
            result.error_detail = discovery.error_detail
            result.failed_fetches = len(getattr(self, "failed_fetches", []))
            result.completed_at = _now()
            return result, []

        documents: List[ExtractedDocument] = []
        extraction_failures = 0
        for ref in discovery.references:
            capture = self.fetch(ref)
            if not capture.ok:
                continue
            result.fetched += 1
            extracted = self.extract(capture)
            if extracted.status == st.OK and extracted.documents:
                documents.extend(extracted.documents)
            else:
                extraction_failures += 1

        result.extracted = len(documents)
        unusable = [d for d in documents if not d.has_usable_text]
        result.text_unavailable = len(unusable)
        result.failed_fetches = len(getattr(self, "failed_fetches", []))
        result.completed_at = _now()

        notes = []
        if extraction_failures:
            notes.append("%d of %d fetched page(s) failed extraction"
                         % (extraction_failures, result.fetched))

        if documents and len(unusable) < len(documents):
            result.status = st.OK
            if unusable:
                notes.append(
                    "%d of %d parsed page(s) carried no usable text; their "
                    "titles, URLs and dates were kept"
                    % (len(unusable), len(documents)))
        elif documents:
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
