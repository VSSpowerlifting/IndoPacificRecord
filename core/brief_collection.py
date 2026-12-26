"""
The Indo-Pacific Record Briefs collection: every issue, one ordered list.

Why this module exists
----------------------
DECISION_LOG 2026-09-23 makes *Indo-Pacific Record Briefs* one continuing
collection that includes the fourteen existing issues and every later one.
`core/brief_contract.py` says what a brief is; `core/edition_identity.py` says
who published an issue. Neither gives a brief an address. This module is the
seam between them and the site builder (`site/preview/generate_preview.py`):

  * `load_collection` reads brief sidecars, holds every one to the contract,
    and returns the existing issues and the briefs as one list, newest
    publication first, each row carrying where it was published. The existing issues are
    the earlier part of the same publication (DECISION_LOG 2026-09-30): the
    list is the one the site presents, with no separate legacy section, and
    "from the former series The PLA Watch" is provenance on a row, not a
    second collection;
  * `brief_view` prepares one brief for its page: everything displayed is
    derived from the sidecar, and nothing is composed;
  * `brief_veil` resolves a brief's Signal Veil under the same provenance rule
    the existing issues use;
  * `build_briefs_feed` writes the collection's Atom feed of briefs.

What it never does
------------------
It never rewrites an existing issue. Historical rows hold the very dicts
`load_editions` produced, unchanged, and they link to the addresses those
issues were published at. The briefs feed carries briefs only: the existing
issues keep their entries, IDs and addresses in `the-pla-watch/feed.xml`,
which this module does not read, write or restate.

It never publishes a draft. A sidecar whose `editorial_status` is `draft` is
recorded as withheld and produces no page, row, feed entry or sitemap entry.

It fails closed. A sidecar that cannot be parsed, names a slug the site cannot
address, or is `approved` and breaks the contract stops the build with every
problem listed, rather than vanishing from the collection.

It assigns no number. A brief arrives carrying the number `approve()` gave it,
and while `UNRECONCILED_ISSUES` is non-empty (No. 14: DECISION_LOG 2026-09-23
point 9) no numbered brief is published at all: the next number is not known,
and a hand-written sidecar must not bypass the gate `approve()` enforces.

Where briefs live
-----------------
Source sidecars live in `briefs/<slug>.json` at the repository root: source,
not output. `output/` is generated and replaced at publish time, so a sidecar
left in it would be deleted by the build that reads it. The slug is the file
stem and becomes the address, `briefs/<slug>.html`. No real brief exists yet.

Synthetic fixtures
------------------
A sidecar with `"synthetic": true` exists to test rendering. The loader refuses
it unless the caller passes `allow_synthetic=True`, and the site builder
refuses that flag whenever a site origin is set, so a fixture can never be
built into an indexable tree or a sitemap. A fixture is not a real issue and
consumes no real number, so the unreconciled-number gate does not apply to it,
and only when that flag is passed: a real brief is refused while
`UNRECONCILED_ISSUES` is non-empty and whenever it takes a number an existing
issue holds. The flag is a test argument. `site/render.py` and the command line
never set it, and the site builder refuses it with a site origin.
"""

from __future__ import annotations

import json
import re
from html import escape
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Mapping, Optional
from xml.sax.saxutils import escape as xml_escape

from core.cited_source_records import reference_detail, reference_tag
from core.brief_contract import (
    BASIS_COMPARISON, BASIS_STATED, STATUS_APPROVED, STATUS_DRAFT,
    UNRECONCILED_ISSUES, assigned_number, check_numbering, validate_brief)
from core.edition_identity import (
    AUTHOR_NAME, COLLECTION_NAME, ERA_HISTORICAL, IdentityError, resolve_identity)

#: Public routes, relative to the site root. There is no `briefs/index.html`:
#: the Analysis page is the collection's landing page, and a second index of
#: the same issues would be a duplicate to keep in step.
ROUTE_DIR = "briefs"
FEED_ROUTE = "briefs/feed.xml"
MEDIA_DIRNAME = "media"
LANDING_ROUTE = "analysis.html"

#: A slug is the address: lowercase words joined by single hyphens, safe as a
#: path segment, a fragment and a feed ID without escaping.
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
#: `index` would claim the directory's index, which is deliberately unused;
#: `feed` would sit beside the feed and read as it.
RESERVED_SLUGS = frozenset({"index", "feed"})

BASIS_LABELS = {
    BASIS_COMPARISON: "Compared side by side",
    BASIS_STATED: "Stated in a cited record",
}

#: The standing anatomy, in reading order: (sidecar field, anchor, heading).
#: The development and the cross-desk comparison are placed by the template;
#: an empty section renders nothing.
SECTIONS_BEFORE = (
    ("opening_note", "s-opening", "Opening note"),
    ("what_stood_out", "s-stood-out", "What stood out"),
)
SECTIONS_AFTER = (
    ("why_it_matters", "s-why", "Why it matters"),
    ("what_was_routine", "s-routine", "Routine baseline"),
)
WATCHING = ("what_im_watching_next", "s-watching", "What I'm watching next")


class CollectionError(ValueError):
    """The collection cannot be assembled. Carries every problem."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


def brief_route(slug: str) -> str:
    return "%s/%s.html" % (ROUTE_DIR, slug)


def credited_author_names(sidecar: Mapping, lead_name: str) -> tuple:
    """Keep distinct authors for metadata while displaying a readable joint byline."""
    contributor = sidecar.get("research_contributor")
    if (isinstance(contributor, dict) and contributor.get("credit_role") == "co-author"
            and isinstance(contributor.get("name"), str)
            and contributor["name"].strip()
            and contributor["name"].strip() != lead_name):
        return (lead_name, contributor["name"].strip())
    return (lead_name,)


def credited_author_name(sidecar: Mapping, lead_name: str) -> str:
    return " and ".join(credited_author_names(sidecar, lead_name))


#: The former series' masthead, as it opens an earlier issue's stored title.
#: The stored title keeps it (citations quote it); headings and navigation
#: show the title without it, since the masthead is stated in provenance.
SERIES_TITLE_PREFIXES = ("The PLA Watch: ", "The PLA Watch — ",
                         "The PLA Watch – ")


def display_title(title) -> str:
    """A stored title without the former series' masthead prefix."""
    text = str(title or "")
    for prefix in SERIES_TITLE_PREFIXES:
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def paragraphs(text) -> list:
    """Blank-line separated paragraphs of plain prose. Nothing is markup."""
    return [p.strip() for p in re.split(r"\n\s*\n", str(text or ""))
            if p.strip()]


def linked_prose(text) -> str:
    """Escape prose; link only strict production IDs and reviewed external IDs."""
    def links(match):
        ids = re.findall(r"\d+", match.group(1))
        return '<span class="brief-prose-cites">[' + ', '.join(
            '<a href="#r-%s" aria-label="Source record %s">%s</a>' % (rid, rid, rid)
            for rid in ids) + ']</span>'
    def external(match):
        ident = match.group(1)
        anchor = "ext-" + ident.replace(":", "-")
        return ('<span class="brief-prose-cites">[<a href="#%s" '
                'aria-label="Reviewed external official source %s">External %s</a>]</span>'
                % (anchor, ident, ident))
    escaped = escape(str(text))
    escaped = re.sub(r"\[Records? (\d+(?:,\s*\d+)*)\]", links, escaped)
    return re.sub(r"\[External (mps-vi:[1-9][0-9]{6,20})\]", external, escaped)


def _iso(value):
    try:
        return date.fromisoformat(str(value or "").strip())
    except ValueError:
        return None


def _norm_url(url) -> str:
    """Scheme, `www.` and a trailing slash do not make a different article."""
    url = re.sub(r"^https?://", "", str(url or "").strip().lower())
    url = re.sub(r"^www\.", "", url)
    return url.rstrip("/")


# ── Loading ───────────────────────────────────────────────────────────────────

def load_briefs(briefs_dir: Optional[Path], registry, *,
                historical_numbers: Iterable[int] = (),
                allow_synthetic: bool = False,
                unreconciled=UNRECONCILED_ISSUES):
    """
    Published briefs from `briefs_dir`, as `[(slug, sidecar)]`, and the slugs
    withheld as drafts. Raises `CollectionError` naming every problem.
    """
    if not briefs_dir or not Path(briefs_dir).is_dir():
        return [], []
    published, withheld, problems = [], [], []
    for path in sorted(Path(briefs_dir).glob("*.json")):
        slug = path.stem
        if not SLUG_RE.match(slug) or slug in RESERVED_SLUGS:
            problems.append(
                "%s: %r is not a usable address (lowercase words joined by "
                "hyphens, and not %s)"
                % (path.name, slug, " or ".join(sorted(RESERVED_SLUGS))))
            continue
        try:
            sidecar = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append("%s: cannot be read (%s)" % (path.name, exc))
            continue
        if not isinstance(sidecar, dict):
            problems.append("%s: is not a JSON object" % path.name)
            continue
        if sidecar.get("synthetic") and not allow_synthetic:
            problems.append("%s: is a synthetic rendering fixture and cannot "
                            "be published" % path.name)
            continue
        status = sidecar.get("editorial_status")
        if status == STATUS_DRAFT:
            withheld.append(slug)
            continue
        if status != STATUS_APPROVED:
            problems.append("%s: editorial_status must be %r or %r"
                            % (path.name, STATUS_DRAFT, STATUS_APPROVED))
            continue
        from core.mindef_public_boundary import editorial_hold
        if editorial_hold(sidecar):
            withheld.append(slug)
            continue
        # A real brief is held to the whole contract, including the refusal of
        # any number while an existing issue is unreconciled and of a number an
        # existing issue holds. Only a fixture, and only here, where the caller
        # has opted in with `allow_synthetic`, is exempt from the unreconciled
        # gate: it consumes no real number. It is not exempt from the rest.
        found = validate_brief(
            sidecar, registry,
            collection=[{"issue_number": n} for n in historical_numbers],
            unreconciled=() if sidecar.get("synthetic") else unreconciled)
        for field_name in ("week_start", "week_ending"):
            if _iso(sidecar.get(field_name)) is None:
                found.append("%s must be an ISO date" % field_name)
        problems += ["%s: %s" % (path.name, p) for p in found]
        if not found:
            published.append((slug, sidecar))

    real = [slug for slug, s in published if not s.get("synthetic")]
    if real and unreconciled:
        problems.append(
            "no numbered brief is published while No. %s has an unreconciled "
            "publication status (DECISION_LOG 2026-09-23 point 9); clearing it "
            "is the owner's ruling, never an edit made to unblock a build "
            "(refused: %s)"
            % (", ".join(str(n) for n in sorted(unreconciled)),
               ", ".join(real)))
    numbered = ([{"issue_number": n} for n in historical_numbers]
                + [s for _, s in published])
    problems += check_numbering(numbered)
    if problems:
        raise CollectionError(problems)
    return published, withheld


# ── Rows ──────────────────────────────────────────────────────────────────────

def brief_entry(slug: str, sidecar: Mapping, media_dir=None) -> dict:
    """
    A brief as the same kind of dict `load_editions` yields for an issue, so
    the templates that list issues list briefs without a second code path.

    `articles` and `flagged` are None on purpose. A brief's records are counted
    per desk, never pooled: desks differ in volume and in how far their records
    are screened, so a sum across them describes nothing.
    """
    identity = resolve_identity(sidecar)
    veil = brief_veil(slug, sidecar, media_dir)
    return {
        "slug": slug,
        "photo": brief_photo(slug, sidecar, media_dir),
        "date": sidecar["week_ending"],
        "issue": assigned_number(sidecar),
        "title": sidecar["title"],
        "dek": sidecar["dek"],
        "articles": None,
        "flagged": None,
        "label": (sidecar.get("edition_type") or "").strip(),
        "url": brief_route(slug),
        "rendered_locally": True,
        "cover": ({"route": "%s/%s" % (ROUTE_DIR, veil["route"]),
                   "alt": veil["alt"], "credit": veil["credit"],
                   "source_page": veil["source_page"]} if veil else None),
        "synthetic": bool(sidecar.get("synthetic")),
        "desks": list(sidecar["desks"]),
        "source_linked": sidecar.get("evidence_type") == "source-linked-editorial-v1",
        "approved_on": (sidecar.get("approval") or {}).get("approved_on"),
        "author_name": credited_author_name(sidecar, identity["author_name"]),
        "author_names": list(credited_author_names(sidecar, identity["author_name"])),
        "publication": identity["publication"],
        "publication_home_label": identity["publication_home_label"],
        "series_name": identity["series_name"],
        "era": identity["era"],
        "publication_timing": identity["publication_timing"],
        "is_retrospective": identity["is_retrospective"],
        "retrospective_label": identity["retrospective_label"],
    }


def provenance(entry: Mapping) -> str:
    """
    Where an issue was published, from the identity the entry resolved to. An
    existing issue says what it was published as, and by whom; a brief says it
    is one. Nothing here claims an approval the record does not hold.
    """
    if entry.get("series_name") == COLLECTION_NAME:
        text = "Published as an %s brief" % COLLECTION_NAME.replace(
            " Briefs", "")
    else:
        # An earlier issue belongs to the former series. The masthead is the
        # one the identity contract resolved for this entry (stored where the
        # sidecar states it), quoted rather than assumed per issue.
        text = "From the former series %s · published %s %s" % (
            entry.get("series_name"),
            "under" if entry.get("era") == ERA_HISTORICAL else "by",
            entry.get("publication"))
    if entry.get("is_retrospective"):
        text += " · " + entry["retrospective_label"]
    if entry.get("source_linked"):
        text += " · Source-linked editorial analysis"
    return text


@dataclass(frozen=True)
class Collection:
    """`rows` newest publication first; `briefs` the brief entries; `withheld` drafts."""
    rows: tuple
    briefs: tuple
    withheld: tuple
    sidecars: dict

    @property
    def lead(self):
        """
        The most recently published item of the one collection, whichever
        series it first appeared in. It leads the Analysis page and the home
        band as the "Latest Brief", and the "in development" state is shown
        only when this is None.
        """
        row = self.lead_row
        return row["entry"] if row else None

    @property
    def lead_row(self):
        """`lead` with its kind and provenance, for a surface that states them."""
        return latest_row(self.rows)


def _neg_date(value) -> int:
    """Newer weeks sort first; an unreadable date sorts last."""
    day = _iso(value)
    return -day.toordinal() if day else 0


def _order_key(entry) -> tuple:
    """Newest week first; then higher number (unnumbered last); then slug."""
    return (_neg_date(entry.get("date")), -(entry.get("issue") or 0),
            entry["slug"])


def order_rows(rows) -> list:
    """The collection order: newest week first, then number, then slug."""
    return sorted(rows, key=lambda r: _order_key(r["entry"]))


def _publication_key(entry) -> tuple:
    """A private review candidate first, then the latest-assigned number."""
    return (bool(entry.get("is_review")), entry.get("issue") or 0)


def latest_row(rows):
    """
    The row the collection designates "Latest Brief": the one published last
    (founder decision, 14 December 2026). Approval assigns numbers in
    publication order and only an approved item is published, so the highest
    number is the latest publication. A private review candidate leads its own
    preview. The collection itself stays in reporting-period order, so a Brief
    published after one that covers a later week leads while the list keeps
    its chronology. Ties (no numbers at all) keep the first row of that order.
    """
    rows = list(rows)
    if not rows:
        return None
    return max(rows, key=lambda r: _publication_key(r["entry"]))


def catalogue_rows(rows) -> list:
    """
    The order of the All Briefs catalogue (founder decision, 14 December
    2026): a private review candidate first, then the highest issue number
    down, then any unnumbered item in collection order. Only the catalogue
    takes this order. `collection.rows`, the feed and the Archive keep their
    own chronology.
    """
    rows = list(rows)
    place = {id(r): i for i, r in enumerate(rows)}

    def key(row):
        number = _number(row)
        return (not row["entry"].get("is_review"), number is None,
                -(number or 0), place[id(row)])
    return sorted(rows, key=key)


PUBLICATION_DATES = (Path(__file__).resolve().parents[1]
                     / "research" / "brief_publication_dates.json")
PUBLICATION_SCHEMA = "ipr-brief-publication-dates/1"
PUBLICATION_ZONE = "America/New_York"
PUBLICATION_RULE = (
    "A Brief's publication date is the America/New_York calendar date of the "
    "gh-pages commit that first added its page to the public site. The commit "
    "and its exact UTC time are kept as evidence. Approval dates are not "
    "publication dates. Entries are added by scripts/record_brief_publication.py "
    "after each release is deployed.")
_DEPLOY_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def publication_day(stamp: str) -> str:
    """The America/New_York calendar date of a UTC deployment stamp."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return moment.astimezone(ZoneInfo(PUBLICATION_ZONE)).date().isoformat()


def load_publication_dates(path=PUBLICATION_DATES) -> dict:
    """
    Each Brief's verified publication date, by slug (founder decision,
    14 December 2026): the America/New_York date its page first reached the
    public site, from the gh-pages commit that added it. An approval date is
    not a publication date: a Brief the record does not yet date shows its
    reporting period alone.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != PUBLICATION_SCHEMA:
        raise CollectionError(["%s: schema must be %s" % (path, PUBLICATION_SCHEMA)])
    dates, problems = {}, []
    for row in data.get("published") or []:
        stamp = row.get("first_deploy_utc") or ""
        if (not _DEPLOY_STAMP.fullmatch(stamp)
                or row.get("published_on") != publication_day(stamp)
                or not re.fullmatch(r"[0-9a-f]{40}", row.get("first_deploy_commit") or "")):
            problems.append("%s: a publication date must be the %s date of a "
                            "recorded first deployment" % (row.get("slug"), PUBLICATION_ZONE))
        if row.get("slug") in dates:
            problems.append("%s is dated twice" % row.get("slug"))
        dates[row.get("slug")] = row.get("published_on")
    if problems:
        raise CollectionError(problems)
    return dates


def _refuse_duplicates(rows) -> None:
    """
    One issue appears once. Combining the two sources must not list an issue
    twice, whether it arrived as a sidecar brief and an existing edition or as
    the same edition twice: the number, the address and the slug are each
    unique across the collection.
    """
    problems = []
    for field_name in ("issue", "url", "slug"):
        seen = {}
        for r in rows:
            value = r["entry"].get(field_name)
            if value is None:
                continue
            if value in seen:
                problems.append("%s %r appears twice in the collection "
                                "(%s and %s)" % (field_name, value,
                                                 seen[value], r["kind"]))
            seen[value] = r["kind"]
    if problems:
        raise CollectionError(problems)


def load_collection(editions: list, registry, *,
                    briefs_dir: Optional[Path] = None,
                    allow_synthetic: bool = False,
                    unreconciled=UNRECONCILED_ISSUES) -> Collection:
    """
    The existing issues plus every published brief, one list.

    `editions` is `load_editions()`'s list and is not modified: the historical
    rows hold those same dict objects, in the order given.
    """
    published, withheld = load_briefs(
        briefs_dir, registry,
        historical_numbers=[e["issue"] for e in editions
                            if isinstance(e.get("issue"), int)],
        allow_synthetic=allow_synthetic, unreconciled=unreconciled)
    try:
        briefs = [brief_entry(slug, sc, Path(briefs_dir) / MEDIA_DIRNAME)
                  for slug, sc in published]
    except IdentityError as exc:
        raise CollectionError([str(exc)])
    briefs.sort(key=_order_key)
    rows = ([{"entry": e, "kind": "brief", "provenance": provenance(e)}
             for e in briefs]
            + [{"entry": e, "kind": "issue", "provenance": provenance(e)}
               for e in editions])
    # Publication chronology decides the order and so the lead: newest week
    # first, whatever the item's number. A brief may be unnumbered, and an
    # issue number cannot be assigned while one is unreconciled, so a number
    # says nothing safe about recency. Number then slug only break ties, which
    # makes the order total: the same inputs always give the same list.
    rows = order_rows(rows)
    _refuse_duplicates(rows)
    return Collection(rows=tuple(rows), briefs=tuple(briefs),
                      withheld=tuple(withheld),
                      sidecars={slug: sc for slug, sc in published})


def _number(row):
    """A row's issue number, or None when it has none."""
    value = row["entry"].get("issue")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _numbered_neighbours(rows, at):
    """
    The rows either side of `rows[at]` in issue-number order: the highest
    number below it and the lowest above it. Previous/next navigation follows
    issue numbering (founder decision, 14 December 2026), while the catalogue
    keeps reporting-period order. An unnumbered row keeps its neighbours in
    the collection order, since a missing number places it nowhere.
    """
    number = _number(rows[at])
    if number is None:
        return (rows[at + 1] if at + 1 < len(rows) else None,
                rows[at - 1] if at > 0 else None)
    lower = [r for r in rows if _number(r) is not None and _number(r) < number]
    higher = [r for r in rows if _number(r) is not None and _number(r) > number]
    return (max(lower, key=_number) if lower else None,
            min(higher, key=_number) if higher else None)


def adjacent_items(collection: Collection, slug: str) -> dict:
    """
    The items either side of a brief by issue number, for its previous/next
    navigation: `previous` is the next lower number and `next` the next
    higher one, whichever series each first appeared in; None at an end. Each
    `href` is relative to `briefs/`: a brief links its sibling page, an
    earlier issue its rendered page under `the-pla-watch/posts/` (or its live
    address when no page was rendered locally).
    """
    rows = collection.rows
    at = next((i for i, r in enumerate(rows)
               if r["kind"] == "brief" and r["entry"]["slug"] == slug), None)
    if at is None:
        return {"previous": None, "next": None}

    def link(row):
        if row is None:
            return None
        e = row["entry"]
        if row["kind"] == "brief":
            href = "%s.html" % e["slug"]
        elif e.get("rendered_locally"):
            href = "../the-pla-watch/posts/%s.html" % e["slug"]
        else:
            href = e["url"]
        return {"href": href, "number": e.get("issue"), "date": e.get("date"),
                "title": display_title(e.get("title"))}

    previous, following = _numbered_neighbours(rows, at)
    return {"previous": link(previous), "next": link(following)}


def brief_after_issue(collection: Collection, issue_slug: str):
    """
    The published brief that follows an earlier issue by issue number, for
    that issue's "Next" link; None when the next item is not a brief, or there
    is none. Read only: the collection already holds approved briefs alone
    (`load_briefs` withholds every draft). The `href` is relative to
    `the-pla-watch/posts/`, where issue pages live.
    """
    rows = collection.rows
    at = next((i for i, r in enumerate(rows)
               if r["kind"] == "issue" and r["entry"]["slug"] == issue_slug), None)
    if at is None:
        return None
    _, following = _numbered_neighbours(rows, at)
    if following is None or following["kind"] != "brief":
        return None
    e = following["entry"]
    return {"href": "../../%s/%s.html" % (ROUTE_DIR, e["slug"]),
            "number": e.get("issue"), "date": e.get("date"),
            "title": display_title(e.get("title"))}


# ── Signal Veil ───────────────────────────────────────────────────────────────

def source_image_name(slug: str) -> str:
    return "%s-source-image.json" % slug


def veil_name(slug: str) -> str:
    return "%s-veil.jpg" % slug


def brief_veil(slug: str, sidecar: Mapping, media_dir: Optional[Path]):
    """
    A brief's Signal Veil: the photograph published inside one of the brief's
    own cited source articles, as a duotone derivative.

    Its own rule, independent of the code that renders the existing issues'
    veils (`scripts/pw_env.py`): fetch metadata, a local derivative, and an
    exact article-URL match into this brief's own source trail. A file in the media directory is not provenance on its own. Any miss
    returns None, which leaves the designed text-led hero.
    """
    if not media_dir:
        return None
    media_dir = Path(media_dir)
    meta_path = media_dir / source_image_name(slug)
    derivative = media_dir / veil_name(slug)
    if not meta_path.is_file() or not derivative.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    article_url = str(meta.get("article_url") or "").strip()
    if not article_url:
        return None
    hit = next((e for e in sidecar.get("source_trail") or []
                if isinstance(e, dict)
                and _norm_url(e.get("url")) == _norm_url(article_url)), None)
    if hit is None:
        return None

    title = (hit.get("title") or hit.get("title_original") or "").strip()
    subject = title if len(title) <= 64 else title[:63].rstrip() + "…"
    source = (hit.get("source") or "").strip() or \
        _norm_url(article_url).split("/")[0]
    alt = ("Photograph published with the cited source article “%s”, "
           "rendered as a duotone background." % title if title else
           "Photograph from one of this brief's cited source articles, "
           "rendered as a duotone background.")
    return {
        "id": "brief-%s" % slug,
        "file": derivative,
        "route": "%s/%s" % (MEDIA_DIRNAME, veil_name(slug)),
        "alt": str(meta.get("alt") or "").strip() or alt,
        # Centre-weighted, as for the existing issues: the mask fades rather
        # than crops, and an off-centre focus on an uncurated news photograph
        # risks a misleading crop.
        "mask_focus": "50% 42%",
        "source": source,
        "subject": subject,
        "record_id": hit.get("record_id"),
        "anchor": ("r-%d" % hit["record_id"]
                   if isinstance(hit.get("record_id"), int) else ""),
        "source_page": hit.get("url") or article_url,
        "credit": str(meta.get("note") or "").strip(),
    }


def brief_photo(slug: str, sidecar: Mapping, media_dir: Optional[Path]):
    """The unchanged full-color source frame, through the existing provenance gate.

    Responsive derivatives are build assets, never canonical editorial records.
    A missing or changed original leaves a text-led opening.
    """
    import hashlib
    veil = brief_veil(slug, sidecar, media_dir)
    if not veil:
        return None
    media_dir = Path(media_dir)
    original = media_dir / (slug + "-source-image.jpg")
    meta = json.loads((media_dir / source_image_name(slug)).read_text(encoding="utf-8"))
    if not original.is_file() or hashlib.sha256(original.read_bytes()).hexdigest() != meta.get("source_sha256"):
        return None
    variants = []
    assets = Path(__file__).resolve().parent.parent / "site/assets/frontend"
    try:
        delivery = json.loads((assets / "DELIVERY.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        delivery = {}
    receipts = {e["file"]: e for e in delivery.get("images", [])}
    for width in (600, 1200):
        asset = assets / (slug + "-%s.webp" % width)
        receipt = receipts.get(asset.name, {})
        if (asset.is_file() and receipt.get("source_sha256") == meta.get("source_sha256")
                and hashlib.sha256(asset.read_bytes()).hexdigest() == receipt.get("sha256")):
            variants.append({"file": asset, "route": "media/" + asset.name, "width": width})
    return dict(veil, file=original, route="media/" + original.name,
                width=meta["original_width"], height=meta["original_height"],
                alt=veil["alt"].replace("; rendered as a duotone source photograph.", "."),
                variants=variants,
                srcset=", ".join("%s %sw" % (v["route"], v["width"]) for v in variants))


# ── One brief, ready to render ────────────────────────────────────────────────

def brief_view(slug: str, sidecar: Mapping, *, desk_names: Mapping,
               state_labels: Mapping, state_order, language_label,
               veil=None) -> dict:
    """
    Everything a brief's page displays, derived from the sidecar. Text is
    passed through as written; what is absent is absent.
    """
    def name(desk):
        return desk_names.get(desk) or desk

    trail = {}
    for e in sidecar["source_trail"]:
        original = (e.get("title_original") or "").strip()
        english = (e.get("title") or "").strip()
        lang = (e.get("lang") or "").strip()
        display = english or original
        trail[e["record_id"]] = {
            "record_id": e["record_id"],
            "anchor": "r-%d" % e["record_id"],
            "desk": e["desk"],
            "desk_name": name(e["desk"]),
            "source": e.get("source") or e.get("source_id") or "",
            "lang": lang,
            "lang_label": language_label(lang),
            "display_title": display,
            # The language of the text shown, from the record's own tag and
            # never from a key name: the China Desk stores English titles from
            # its two English-language sources too (DECISION_LOG 2026-09-23).
            "display_lang": lang if display == original else "en",
            "original": original if original and original != display else "",
            "url": e["url"],
            "date": e.get("date") or "",
            "screening_label": state_labels.get(e.get("screening"), ""),
            # Only an analyzed record carries a model flag; elsewhere it is
            # None and says nothing.
            "model_flagged": e.get("is_significant") is True,
        }

    def cite(ids):
        return [trail[i] for i in ids or [] if i in trail]

    def section(field_name, anchor, heading):
        paras = paragraphs(sidecar.get(field_name))
        return ({"id": anchor, "heading": heading, "paragraphs": paras}
                if paras else None)

    development = sidecar.get("development") or {}
    coverage = sidecar.get("coverage_by_desk") or {}
    term = None
    if (sidecar.get("term_to_know_term") or "").strip():
        term = {"term": sidecar["term_to_know_term"].strip(),
                "lang": (sidecar.get("term_to_know_lang") or "").strip(),
                "paragraphs": paragraphs(sidecar.get("term_to_know_explanation"))}

    identity = resolve_identity(sidecar)
    # Edition defaults contain the founder's personal contacts. Never attach
    # those contacts to a different named author when a new Brief omits links.
    # The site template uses the verified staff roster for known authors.
    links = dict(identity["author_links"])
    if not sidecar.get("author_links"):
        if identity["author_name"] != AUTHOR_NAME:
            links.clear()
        links[identity["publication_home_label"]] = "../index.html"

    claims = [{
        "paragraphs": paragraphs(c.get("claim")),
        "desks": [name(d) for d in c.get("desks") or []],
        "basis": c.get("basis"),
        "basis_label": BASIS_LABELS.get(c.get("basis"), ""),
        "citations": cite(c.get("citations")),
        "stated_in": cite(c.get("stated_in")),
    } for c in sidecar.get("cross_desk_claims") or []]

    return {
        "slug": slug,
        "route": brief_route(slug),
        "synthetic": bool(sidecar.get("synthetic")),
        "title": sidecar["title"],
        "dek": sidecar["dek"],
        "signal": (sidecar.get("signal") or "").strip(),
        "number": assigned_number(sidecar),
        "week_start": sidecar["week_start"],
        "week_ending": sidecar["week_ending"],
        "edition_type": (sidecar.get("edition_type") or "").strip(),
        "is_retrospective": identity["is_retrospective"],
        "timing_label": identity["retrospective_label"],
        "series_name": identity["series_name"],
        "publication": identity["publication"],
        "desks": [{"slug": d, "name": name(d)} for d in sidecar["desks"]],
        "single_desk_exception": sidecar.get("single_desk_exception"),
        "approval": sidecar.get("approval") or {},
        "is_review": sidecar.get("editorial_status") == STATUS_DRAFT,
        "development": {"paragraphs": paragraphs(development.get("summary")),
                        "citations": cite(development.get("citations"))},
        "claims": claims,
        "sections_before": [s for s in (section(*f) for f in SECTIONS_BEFORE)
                            if s],
        "sections_after": [s for s in (section(*f) for f in SECTIONS_AFTER)
                           if s],
        "term": term,
        "watching": section(*WATCHING),
        "coverage": [{
            "desk": d, "name": name(d),
            "records": coverage[d].get("records"),
            "model_flagged": coverage[d].get("model_flagged"),
            "days": coverage[d].get("days_with_records"),
            "sources": coverage[d].get("sources") or [],
            "languages": [language_label(t)
                          for t in coverage[d].get("languages") or []],
            "screening": [(state_labels[c], coverage[d]["by_screening"][c])
                          for c in state_order
                          if c in (coverage[d].get("by_screening") or {})],
        } for d in sidecar["desks"] if isinstance(coverage.get(d), dict)],
        "trail_groups": [{
            "desk": d, "name": name(d),
            "entries": [t for t in trail.values() if t["desk"] == d],
        } for d in sidecar["desks"]],
        "trail_count": len(trail),
        "source_linked": sidecar.get("evidence_type") == "source-linked-editorial-v1",
        "body_paragraphs": sidecar.get("body_paragraphs") or [],
        "publisher_references": [dict(s, reference_tag=reference_tag(s),
                                      reference_detail=reference_detail(s))
                                 for s in sidecar.get("publisher_references") or []],
        "publisher_urls": {s["id"]: s["url"] for s in sidecar.get("publisher_references") or []},
        # Additional *publisher-linked* references: never count these as
        # archived corpus rows, production desk coverage or source-trail IDs.
        "external_evidence": [{
            "anchor": "ext-" + e["source_identity"].replace(":", "-"),
            "source_identity": e["source_identity"],
            "source_name": e["source_name"],
            "desk_name": name(e["desk"]),
            "original_title": e["original_title"],
            "lang": e["lang"],
            "url": e["url"],
            "date": e["date"],
            "original_summary": e["original_summary"],
            "reviewed_on": e["human_review"]["reviewed_on"],
        } for e in sidecar.get("external_evidence") or []],
        "author_name": credited_author_name(sidecar, identity["author_name"]),
        "author_card_name": identity["author_name"],
        "author_title": identity["author_title"],
        "author_bio": identity["author_bio"],
        "author_links": links,
        "research_contributor": sidecar.get("research_contributor"),
        "editorial_credits": list(sidecar.get("editorial_credits") or []),
        "publication_home_label": identity["publication_home_label"],
        "veil": veil,
    }


def brief_citation(view: Mapping, *, origin: str = "") -> str:
    """The citation a brief is cited by, from its own recorded values."""
    number = (" No. %d" % view["number"]) if view.get("number") else ""
    where = ("%s/%s" % (origin, view["route"])) if origin else view["route"]
    return "%s, “%s,” %s%s, %s, week ending %s. %s" % (
        view["author_name"], view["title"], view["series_name"], number,
        view["publication"], view["week_ending"], where)


# ── Feed ──────────────────────────────────────────────────────────────────────

def build_briefs_feed(briefs: Iterable[Mapping], *, origin: str) -> str:
    """
    Atom feed in the collection's coverage-date order. Deterministic: every
    timestamp comes from a sidecar, never the clock.

    Briefs only. The existing issues are in `the-pla-watch/feed.xml` under the
    entry IDs they were published with, and that feed is neither read nor
    restated here: carrying them again would put each one in front of a reader
    subscribed to both feeds twice. A brief's ID is its own address.
    """
    briefs = sorted(briefs, key=_order_key)
    if not briefs:
        raise CollectionError(["a feed of briefs needs at least one brief"])
    stamps = ["%sT00:00:00Z" % b["approved_on"] for b in briefs]
    feed_url = "%s/%s" % (origin, FEED_ROUTE)
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<feed xmlns="http://www.w3.org/2005/Atom">',
        "  <title>%s</title>" % xml_escape(COLLECTION_NAME),
        '  <link href="%s" rel="self" type="application/atom+xml"/>'
        % xml_escape(feed_url),
        '  <link href="%s/%s" rel="alternate" type="text/html"/>'
        % (xml_escape(origin), LANDING_ROUTE),
        "  <id>%s</id>" % xml_escape(feed_url),
        "  <updated>%s</updated>" % max(stamps),
    ]
    for b, stamp in zip(briefs, stamps):
        url = xml_escape("%s/%s" % (origin, b["url"]))
        lines += [
            "  <entry>",
            "    <title>%s</title>" % xml_escape(b["title"]),
            '    <link href="%s" rel="alternate" type="text/html"/>' % url,
            "    <id>%s</id>" % url,
            "    <updated>%s</updated>" % stamp,
            "    <published>%s</published>" % stamp,
        ]
        for author_name in b.get("author_names") or [b["author_name"]]:
            lines.append("    <author><name>%s</name></author>" % xml_escape(author_name))
        if (b.get("dek") or "").strip():
            lines.append("    <summary>%s</summary>"
                         % xml_escape(b["dek"].strip()))
        lines.append("  </entry>")
    lines.append("</feed>")
    return "\n".join(lines) + "\n"
