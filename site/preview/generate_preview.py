"""
Indo-Pacific Record — the candidate renderer.

Renders to an explicit disposable directory; never to production `output/`.

WHY THIS IS NOT A FLAG ON site/generator.py
-------------------------------------------
The production generator renders the *current* product: a China-only daily brief
plus the weekly. This renders a *different information architecture* — the
umbrella record, a desk directory, a source universe, coverage health — for a
product that is not public yet. Those are different page sets, not different
settings, and threading a `--regional` flag through `generate_site()` would put
unshipped IA inside the function that writes production output on every CI run.
The constraint that matters more than code reuse is that `output/` cannot
change; a separate entry point makes that structural rather than careful.

What IS shared, deliberately: the database (read-only), the real corpus, the
desk registry, the evidence vocabulary. Nothing is duplicated that could be
imported.

WHAT IS DERIVED RATHER THAN DECLARED
------------------------------------
The desk roster comes from `desks/registry.json` through
`core.desk_registry`, and every desk figure comes from `core.viewmodel`. There
is no presentation constant listing desks any more, because there is no honest
way to keep two such lists in agreement. A desk that does not collect has
`record_count is None` — an absence with an explanation — never a zero.

SAFETY
------
  * The database is read through `reconcile_db._read_only`, which works on a
    scratch copy. The tracked `pla_watch.db` cannot be modified by this script
    even by accident — it is WAL-mode, so a plain connect() would be a write
    (DECISION_LOG 2026-08-14).
  * The output directory defaults to `preview/`, which is gitignored. Writing
    into `output/` is refused outright.
  * No network. No model calls. No collection.
  * Deterministic: two consecutive builds produce byte-identical files. There is
    no wall-clock timestamp anywhere in the rendered output — a "generated at"
    line would make determinism untestable, and the corpus date is the honest
    thing to show anyway.

USAGE
-----
    .venv/bin/python site/preview/generate_preview.py
    .venv/bin/python site/preview/generate_preview.py --serve      # localhost:8770
    .venv/bin/python site/preview/generate_preview.py --snapshot-from-corpus

`--snapshot-from-corpus` is the local-inspection affordance, not a way around
the release guard: the default remains the declared snapshot and a corpus that
does not match it fails the build. The flag states plainly which corpus is being
described instead of mislabelling one as another.

NOTHING HERE IS DEPLOYED. The public site continues to build under
`DEFAULT_SITE_MODE = LEGACY` until a separately authorized launch.
"""

from __future__ import annotations

import argparse
import hashlib
import html as _html
import json
import os
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config import SITE_ORIGIN                                    # noqa: E402

from jinja2 import Environment, FileSystemLoader                    # noqa: E402
from core.viewmodel import PublicView                               # noqa: E402
from core.archive_research import as_held_citation                   # noqa: E402
from core.collection import status as collection_status              # noqa: E402
from core.collection import unread_pages                             # noqa: E402
from core.title_translation import english_title, receipts, processing_note  # noqa: E402
from core.china_discovery import build_focus                        # noqa: E402
from core.daily_machine_records import SELECTED_POINTS_FAMILIES     # noqa: E402
from core.record_corrections import (apply_to_article, load_article_corrections,  # noqa: E402
                                     not_withdrawn, publishing_withdrawals)
from scripts.reconcile_db import _read_only                         # noqa: E402
from core.korea_corpus_bridge import (  # noqa: E402,F401
    ENGLISH_STATUS_DEFINITIONS as LEDGER_ENGLISH_DEFINITIONS,
    ENGLISH_STATUS_LABELS as LEDGER_ENGLISH_LABELS, ENGLISH_WITHHELD_NOTE,
    publication_gate, publication_gate_detail, hidden_predicate)
from core.mindef_permissions import mindef_metadata_label, source_link_approved  # noqa: E402
from core.china_public_projection import body_withheld_notice as china_body_withheld_notice  # noqa: E402
KOREA_MANIFEST = "desks/korea/manifest.json"

TEMPLATES = Path(__file__).parent / "templates"
DEFAULT_OUT = REPO_ROOT / "preview"
PRODUCTION_OUT = (REPO_ROOT / "output").resolve()
TRACKED_DB = REPO_ROOT / "pla_watch.db"
# Phase 4A: the public Desks chart uses the licensed country flags as paper
# tabs. Publish only the eight mapped/declared desk flags plus the MIT notice,
# never a whole asset folder or gallery-only sprite.
DESKS_PUBLIC_FLAG_ASSETS = tuple("assets/flags/%s.svg" % iso
                                 for iso in ("cn", "id", "jp", "kr", "ph", "sg", "us", "vn")) + (
                                     "assets/flags/LICENSE",)
# The Archive's desk markers (archive.css masks), one outline per country
# desk. Named one by one; the folder's receipt stays out of a production tree.
ARCHIVE_MARK_ASSETS = tuple("assets/desk-marks/%s.svg" % s
                            for s in ("china", "japan", "singapore", "vietnam"))
# The Briefs catalogue's Editorial-plate art: the region outlines the cards
# draw (analysis.html). Named, not a folder; the admitted photograph
# derivatives travel separately, one by one, from the admission record
# (core/catalogue_media.py) and only when a card actually shows one.
CATALOGUE_STATIC_ASSETS = ("assets/geo/region.svg",)
# The regional atlas (scripts/build_atlas.py): one waterlined Natural Earth
# drawing, cropped by CSS for the Desks page and for each desk's locator.
ATLAS_ASSETS = ("assets/geo/atlas.svg",)
# The homepage's desk emblems (October 11 Expressive Frontend, restored
# 2026-12-14): one Natural Earth silhouette per desk that has one, drawn from
# the generated sprite and always aria-hidden. Named, not a folder. Desks with
# no symbol in the sprite (South Korea, the Philippines, Indonesia) draw none;
# no emblem is invented for them.
HOME_GEO_ASSETS = ("assets/geo/emblems.svg",)
#: Desk slug -> emblem symbol in emblems.svg. The US Indo-Pacific desk is drawn
#: as Hawaii, seat of the command its sources speak for.
HOME_EMBLEM_IDS = {"china": "china", "singapore": "singapore", "japan": "japan",
                   "vietnam": "vietnam", "us-indopacific": "hawaii"}


def home_emblem_boxes(repo_root=None):
    """Desk slug -> (symbol id, viewBox) for the emblems the sprite holds.

    The viewBoxes are the builder's own (assets/geo/geo.receipt.json,
    `symbols`); a symbol the receipt does not list is left out rather than
    drawn with an empty viewBox."""
    root = Path(repo_root) if repo_root else REPO_ROOT
    receipt = json.loads((root / "site/assets/geo/geo.receipt.json").read_text(encoding="utf-8"))
    boxes = receipt.get("symbols") or {}
    return {slug: {"id": sym, "box": boxes[sym]}
            for slug, sym in HOME_EMBLEM_IDS.items() if boxes.get(sym)}

#: The public name. Owner-directed 2026-08-25; the governing record is
#: docs/INDO_PACIFIC_RECORD_EVOLUTION.md §1. "The Declared Record" and
#: "Western Pacific Record" were prototype codenames and are retired.
#:
#: Trademark screening, domain, handles and organization naming are owner
#: actions and none has been performed. None of them is required to build this
#: candidate locally, and this constant asserts none of them.
PUBLIC_TITLE = "Indo-Pacific Record"

#: Approved 2026-08-15. US spelling ("defense") is the ruling; the prototype's
#: earlier British spelling is corrected throughout to match.
TAGLINE = ("Official defense and security texts, preserved as published and "
           "analyzed in context.")

#: Used ONLY as an eyebrow above corpus and record surfaces. It is not the
#: tagline, not a subtitle, and never appears in the masthead.
CORPUS_EYEBROW = "As published."

#: The name this record was published under before the umbrella changed, and
#: the name of the weekly series published under it. Both are historical fact
#: and appear ONLY in archival context — a legacy series label, a historical
#: issue, a note explaining the change. Neither is ever a masthead, a page
#: title, or a description of what the project is now.
# Stdlib-only: no network, no config, no model. The single authority on which
# publication an edition was published under.
from core.edition_identity import (                                  # noqa: E402
    COLLECTION_NAME, IdentityError, resolve_identity)
# The collection the existing issues belong to and every brief joins. Stdlib
# and core only; it reads sidecars and holds them to the brief contract.
from core.brief_collection import (                                  # noqa: E402
    FEED_ROUTE as BRIEFS_FEED_ROUTE, MEDIA_DIRNAME as BRIEFS_MEDIA,
    ROUTE_DIR as BRIEFS_ROUTE_DIR, brief_citation, brief_veil, brief_view,
    build_briefs_feed, load_collection, Collection, brief_entry, order_rows, linked_prose,
    adjacent_items, catalogue_rows, load_publication_dates)
from core.article_media import native_article_media                  # noqa: E402
from core.brief_photography import article_cover                    # noqa: E402
from core.brief_social_card import (                             # noqa: E402
    render_brief_social_card, social_preview_granted)
from core.brief_contract import validate_readiness
from core.catalogue_media import (                                   # noqa: E402
    load_admissions as load_catalogue_admissions,
    resolve_catalogue_media)
from core.timelines import load_timelines
from core.dossiers import load_dossiers, validate_review_destination
from core.collection.status import is_success                      # noqa: E402
from core.desk_availability import COMPONENTS, current_refusal, desk_availability  # noqa: E402
from core.desk_registry import load_registry                         # noqa: E402
from core.source_scope import SOURCE_SCOPE                           # noqa: E402
from scripts.build_atlas import atlas_view, locator_view              # noqa: E402
from core.reviewed_source_links import load_public_desk_references    # noqa: E402
from core.public_editorial_research import load_catalog as load_editorial_catalog, published_for_desk
from core.indonesia_official_index import load as load_indonesia_official_index  # noqa: E402
from core.indonesia_press_index import load as load_indonesia_press_index  # noqa: E402
from core.domain import DESK_STATUSES, DESK_STATUS_LABELS            # noqa: E402

#: Where brief sidecars are kept: source at the repository root, never under
#: `output/`. None exist yet; an absent directory is an empty collection.
BRIEFS_SOURCE = REPO_ROOT / "briefs"

PREDECESSOR_NAME = "China Mil Watch"
PREDECESSOR_SERIES = "The PLA Watch"

#: Names the build that produced a page. Carried into the footer and a meta
#: tag because a candidate build and the published site are both static HTML in
#: a directory, and a reader — or a future maintainer finding a stray copy —
#: must be able to tell which one they are holding.
BUILD_MODE = "indo-pacific-record"

#: Maintainer. Name, role, contact and biography are owner-approved
#: (2026-08-15); the last sentence of the bio was updated on the owner's
#: direction (PR #72) so that it no longer says he writes The PLA Watch, and
#: says nothing of a brief. The historical sidecar `author_bio` and `author_title` values
#: are NOT changed by this — they are the canonical record of what each
#: published edition said at the time.
MAINTAINER = {
    "name": "Benjamin Yang",
    "role": "Founder & Executive Director",
    "bio": ("Benjamin Yang studies International Affairs at George Washington "
            "University’s Elliott School, with interests in U.S.–China "
            "relations, public diplomacy, and security affairs. He founded "
            "Indo-Pacific Record, writes source-linked security and policy "
            "analysis, and maintains the project’s collection pipeline."),
    "email": "ben.yang@gwmail.gwu.edu",
    "linkedin": "https://www.linkedin.com/in/benjamin-w-yang/",
}

#: The desk roster is NOT a constant here any more. It is loaded from
#: `desks/registry.json` through `core.desk_registry`, joined to the database by
#: `core.viewmodel.PublicView.desk_directory()`, and every figure on it is
#: derived. Two lists of desks — one for collection, one for display — is the
#: exact configuration that lets a page promote a desk no source supports.
#: The Japan research block — source families, observed publication volume and
#: the blockers — is registry configuration (`desks/registry.json`, desk
#: `japan`, key `research`), not a constant here. It describes what the
#: ministry published and what stops collection; it is not a record count and
#: the desk holds no records.
#: Plain-language explanations of the stored status vocabulary
#: (core/collection/status.py). Wording is reader-facing, meaning is not
#: reinterpreted.
#: Short note for the per-run results table. Kept separate from STATUS_PROSE so
#: the run table stays terse while the meanings table can be fuller. The stored
#: `error_detail` is only shown for genuine failures — for `not_implemented` it
#: carries an internal phrase ("adapter is a documented stub") that is
#: repository language, not reader language.
STATUS_RUN_NOTE = {
    "ok_all_filtered": "Collected fine; nothing met the topic filter.",
    "not_implemented": "Configured, but no working collector exists.",
}

#: Reader-facing labels for the stored `sources.source_type` enum. The stored
#: values are never changed — this is display only, and an unknown value falls
#: back to its raw form rather than being silently dropped.
SOURCE_TYPE_LABELS = {
    "armed_forces_newspaper": "Armed forces newspaper",
    "ministry_website": "Ministry website",
    "state_news_agency": "State news agency",
    "state_linked_newspaper": "State-linked newspaper",
    "armed_forces_english_portal": "Armed forces English-language portal",
}

#: Every stored collection status, in plain reader-facing language.
#:
#: The map covers `core.collection.status.ALL_STATUSES` exhaustively and a test
#: proves it: a status with no entry would render as its raw stored token, which
#: is repository language leaking onto a reader surface. The distinctions are
#: translated, never collapsed — "nothing published" and "could not reach" both
#: produce zero records and mean opposite things, and merging them into "no
#: results" is the single failure this whole page exists to prevent.
STATUS_PROSE = {
    "ok": ("Collected", "Reached the listing and stored new items."),
    "ok_no_publications": ("Nothing published",
                           "Reached the listing; it carried nothing new. "
                           "This is healthy."),
    "ok_all_duplicates": ("Nothing new",
                          "Reached the listing; what it found for the dates it "
                          "checked was already held."),
    "ok_all_filtered": ("Nothing added",
                        "Collection worked, but nothing new was added. Either "
                        "nothing met the topic filter, or IPR's checks held "
                        "what arrived. The note beside the result says which."),
    "not_implemented": ("Not implemented",
                        "Configured, but no working collector exists yet. It "
                        "contributes nothing by design — and is reported every "
                        "run so it cannot be mistaken for a healthy source."),
    "skipped_disabled": ("Disabled", "Configured but switched off."),
    "listing_failure": ("Could not reach",
                        "The listing could not be retrieved or parsed. The "
                        "empty result is a fault, not silence."),
    "auth_failure": ("Access refused",
                     "The source refused access — a login wall, or a refusal "
                     "returned to an honestly identified collector. Nothing "
                     "was collected, and nothing was done to defeat it."),
    "access_challenged": ("Challenge required",
                          "The publisher's edge asked for a browser challenge "
                          "instead of serving the document. The site is up and "
                          "the request was well formed — this collector simply "
                          "is not being served that page. The item is recorded "
                          "so the gap is visible; the challenge is not solved "
                          "or worked around. IPR asks the publisher again at its "
                          "next scheduled collection, although not always for "
                          "the same page."),
    "timeout": ("Timed out",
                "The request ran past its time limit. Whether the source had "
                "anything to offer is unknown."),
    "disallowed_redirect": ("Address not followed",
                            "A request led, or would have led, to an address "
                            "that IPR does not follow for this source."),
    "unexpected_content_type": ("Unexpected format",
                                "The response was not the document type the "
                                "source declares. A challenge page served in "
                                "place of a listing arrives this way."),
    "oversized_response": ("Refused as oversized",
                           "The response exceeded the size ceiling and was "
                           "refused unread. No partial content was kept."),
    "fetch_failure": ("Could not retrieve documents",
                      "The listing was reached, but the documents it named "
                      "could not be fetched. Items exist that we do not hold. "
                      "For a source with its own collector, the note beside "
                      "it says what was missing."),
    "extraction_failure": ("Could not read",
                           "Pages were fetched but nothing usable was parsed — "
                           "usually the source changed its markup."),
    "analysis_failure": ("Collected, not analyzed",
                         "Collection succeeded and the records are stored; the "
                         "analysis step failed for them. The record is intact."),
    "adapter_error": ("Collector error",
                      "The collector raised an unexpected error. Deliberately "
                      "kept distinct from the specific failures above so an "
                      "unclassified crash is never absorbed as one of them."),
    "unknown_source": ("Unknown source",
                       "A source was requested that no desk manifest "
                       "declares. This is a configuration fault, not silence."),
    "storage_failure": ("Storage transaction failure",
                        "The collected batch could not be committed to "
                        "storage as a single transaction, so the attempt was "
                        "rolled back in full. Nothing from it was partially "
                        "saved, and any previously stored records for this "
                        "source are unaffected."),
}

#: The daily run never reads these sources' listings itself. Each has its own
#: collector, and the run takes only what that collector passes on, so a result
#: here says what was delivered, not what the publisher offered.
GOVERNED_PROSE = {
    "ok": "This source has its own collector, which passed new items to this "
          "run.",
    "ok_no_publications":
        "This source has its own collector, which passed nothing new to this "
        "run. Releases it holds but has not passed on are not counted here.",
    "ok_all_duplicates":
        "This source has its own collector. Everything it passed to this run "
        "was already here. Releases it holds but has not passed on are not "
        "counted here.",
    "ok_all_filtered":
        "This source has its own collector. Nothing new from it was added by "
        "this run.",
    "fetch_failure":
        "This source has its own collector, and this run could not confirm a "
        "complete result from it.",
    "adapter_error":
        "This run could not accept the results delivered for this source, so "
        "it added nothing from them.",
    "analysis_failure":
        "The step that checks this source's releases before publication did "
        "not complete.",
}

_DAY = r"(\d{4}-\d{2}-\d{2})"
_NOT_CURRENT = "Collection not current"
_NOT_CONFIRMED = "Collection not confirmed"
_NOT_DELIVERED = "Nothing delivered"
_NOT_NEWER = "Nothing newer delivered"
#: The closed forms the pipeline stores for a governed source
#: (`pipeline.py`, `core/collection/attempts.py`), each with the label and the
#: sentence a reader gets. Dates are the only stored values quoted.
_RECORDED_CAUSES = (
    (re.compile(r"collection stale: last healthy target %s \([^)]*\); "
                r"expected slot %s" % (_DAY, _DAY)), _NOT_CURRENT,
     "This source's own collector last completed a healthy collection for {0}. "
     "One was expected for {1}. Anything published since may be missing here."),
    (re.compile(r"collection stale: last healthy target none \([^)]*\); "
                r"expected slot %s" % _DAY), _NOT_CURRENT,
     "No healthy collection is on record for this source. One was expected for "
     "{0}."),
    (re.compile(r"collection_not_attested"), _NOT_CONFIRMED,
     "This run received no confirmation that the source's own collector had "
     "run, so it makes no claim about what the publisher released."),
    (re.compile(r"collector exited \S+ without a ledger"), _NOT_CONFIRMED,
     "The source's own collector stopped without recording a result, so this "
     "run makes no claim about what the publisher released."),
    (re.compile(r"no signed envelope delivered this run"), _NOT_DELIVERED,
     "Nothing was delivered to this run for this source. That says nothing "
     "about what the publisher released."),
    (re.compile(r"signed handoff not refreshed since %sT" % _DAY),
     _NOT_NEWER,
     "The newest results available for this source were prepared on {0}. "
     "Nothing newer was delivered to this run."),
    (re.compile(r"signed handoff \(run [^)]*\) carried no report for this family"),
     _NOT_DELIVERED,
     "The results delivered to this run did not report on this source."),
)
#: A failed run that still added something. One part of a source's results can
#: arrive, such as its official links, while another does not.
_PARTLY_DELIVERED = "Partly delivered"
#: Labels only a source with its own collector can get, for the Coverage key.
GOVERNED_LABELS = {
    _NOT_CURRENT:
        "The source's own collector has no healthy collection on record for the "
        "latest day expected. Anything published since may be missing here.",
    _NOT_CONFIRMED:
        "Nothing confirms that the source's own collector ran, or it stopped "
        "without recording a result. Nothing is claimed about the publisher.",
    _NOT_DELIVERED:
        "The results delivered to the run had nothing for this source. That says "
        "nothing about what the publisher released.",
    _NOT_NEWER:
        "The newest results available to the run were prepared earlier, on the "
        "date in the note.",
    _PARTLY_DELIVERED:
        "New items were added, but another part of the source's results was not "
        "delivered or could not be accepted.",
    "Links not updated":
        "The step that adds the source's official links failed. Newer links may "
        "be missing here.",
    "Held by checks":
        "Nothing new was added, because IPR's checks held what arrived.",
    "Nothing relevant":
        "Nothing new was added, because nothing new met the topic filter.",
}
#: A refusal the source's own collector recorded under another run status.
_REFUSED_FOR = re.compile(r"collection (auth_failure|access_challenged|disallowed_redirect) \(")
#: Why the machine-explanation step was off for a source (`pipeline.py`).
_RECORDS_OFF = re.compile(r"governed admission awaiting owner activation"
                          r"|attended pilot gate closed"
                          r"|source-use policy withholds unattended release"
                          r"|owner public switch is off")
_COLLECTED_FOR = re.compile(r"collection [a-z_]+ (?:\(result [a-z_]+\) )?"
                            r"\(run [^)]*, target %s\)" % _DAY)
_SIGNED_HELD = re.compile(r"(?:\A|; )signed_held: (\d+)(?=;|\Z)")
#: Listed items the source's collector knows of and does not hold (`pipeline.py`).
_NOT_RETRIEVED = re.compile(r"(?:\A|; )not_retrieved: ([^;]*)")
_NOT_RETRIEVED_COUNTS = re.compile(
    r"(\d+) blocked(?:, newest %s)?, (\d+) other, as of %s(, stale)?" % (_DAY, _DAY))
#: What the separate official-link step recorded; it says nothing about the
#: source's other results, so it is read apart from them.
_LINK_STEP = re.compile(r"(?:\A|; )official_links: ([^;]*)")
_LINKS_HELD = re.compile(r"(\d+) held \((?!source_version_changed)")
_LINKS_WITHDRAWN = re.compile(r"(\d+) held \(source_version_changed\)")
_LINKS_COUNTED = re.compile(r"\d+ (?:new\Z|new, |held \()")
#: Codes for items this run's own checks refused, and for an empty topic filter.
_CHECKS_HELD = re.compile(r"(?:\A|; |: )held: ([^;]+)")
_OFF_TOPIC = re.compile(r"collection_all_filtered|\d+ first seen outside the subject index")
_BRIDGE_HELD = re.compile(r"(\d+) held_[a-z]+")
#: The longer form is stored in runs up to 24 December 2026 and does not say
#: which of the two reasons applies.
_NOT_PASSED_ON = re.compile(r"(\d+) published not delivered"
                            r"( \(owner-withheld or deferred\))?")
_WITHHELD = re.compile(r"(\d+) owner_withheld")
_NOT_A_FAULT = re.compile(r"(?:[a-z_]+: )?(?:signed_held: |held: |private bridge: "
                          r"|\d+ first seen outside|%s)" % _RECORDS_OFF.pattern)


def _counted(n, one, many) -> str:
    return (one if n == 1 else many).format(n)


def not_retrieved(error_detail):
    """{"blocked": n or None, "text": ...} for a result that reports it, else None.

    Anything but the exact stored form reads as unknown, never as zero. Only
    `jp_mod_news_ja` reports it, and the sentence about web pages is its
    collector's rule: most blocked items were never requested, so the text must
    not say that each request was refused.
    """
    stored = _NOT_RETRIEVED.search(error_detail or "")
    if not stored:
        return None
    counts = _NOT_RETRIEVED_COUNTS.fullmatch(stored.group(1))
    if not counts:
        return {"blocked": None, "text": "How many listed items IPR could not "
                "retrieve is not known from this run."}
    blocked, newest, other, as_of, stale = counts.groups()
    blocked, other = int(blocked), int(other)
    text = "As of the collection for %s, " % reader_date(as_of)
    if blocked:
        text += _counted(blocked, "{} listed item", "{} listed items")
        if newest:
            text += (", dated %s," if blocked == 1 else ", the newest dated %s,") % reader_date(newest)
        text += (" had not been collected because the publisher's site blocks automated access to "
                 "%s. The site puts its web pages behind a challenge that IPR does not try to pass, "
                 "so IPR does not request them." % ("it" if blocked == 1 else "them"))
        if other:
            text += _counted(other, " {} more was not collected for another reason.",
                             " {} more were not collected for other reasons.")
    elif other:
        text += _counted(other, "{} listed item was not collected. The collector recorded no block "
                         "by the site.",
                         "{} listed items were not collected. The collector recorded no block "
                         "by the site.")
    else:
        text += "the collector recorded no listed item that it could not retrieve."
    if stale:
        text += " A later collection was expected, so this may be out of date."
    return {"blocked": blocked, "text": text}


def _governed_reading(status, detail, label, note, new) -> tuple:
    """(label, note) for a source with its own collector."""
    link = _LINK_STEP.search(detail)
    records = _LINK_STEP.sub("", detail).removeprefix("; ")
    links_failed = link and not _LINKS_COUNTED.match(link.group(1))
    codes = {code for found in _CHECKS_HELD.findall(records) for code in found.split(", ")}
    held = bool(codes - {"collection_all_filtered"})
    off_topic = _OFF_TOPIC.search(records)
    refused = _REFUSED_FOR.search(records)
    if refused:
        label, note = STATUS_PROSE[refused.group(1)]
    else:
        note = GOVERNED_PROSE.get(status, note)
    if status == "ok_no_publications":
        label = STATUS_PROSE["ok_all_duplicates"][0]
    for pattern, cause_label, sentence in _RECORDED_CAUSES:
        cause = pattern.search(records)
        if cause:
            label = cause_label
            note = sentence.format(*(reader_date(d) for d in cause.groups()))
            break
    else:
        target = _COLLECTED_FOR.search(records)
        if target:
            note += " Recorded for the collection of %s." % reader_date(target.group(1))
        elif links_failed and all(map(_NOT_A_FAULT.match, filter(None, records.split("; ")))):
            # Only the link step failed. Nothing is said against the rest.
            label, note = "Links not updated", "This source has its own collector."
            if _RECORDS_OFF.search(records):
                note += " Machine explanations are switched off for it."
    if (new and status in collection_status.FAILURE_STATUSES
            and label not in (_NOT_CURRENT, _NOT_CONFIRMED, _NOT_NEWER, "Links not updated")
            and not note.startswith((GOVERNED_PROSE["fetch_failure"],
                                     GOVERNED_PROSE["analysis_failure"]))):
        refusal = (" The publisher's site refused its collector." if
                   {"auth_failure", "access_challenged"} &
                   {status, refused and refused.group(1)} else "")
        label = _PARTLY_DELIVERED
        note = (_counted(new, "{} new item from this source was added by this run.",
                         "{} new items from this source were added by this run.")
                + " Another part of its results was not delivered or could not be "
                  "accepted, so something may be missing here." + refusal)
    notes = [note]
    if off_topic:
        notes.append("Its collector found nothing new that met the topic filter.")
    if held:
        notes.append("IPR's checks held some of what arrived.")
    bridge = sum(map(int, _BRIDGE_HELD.findall(records)))
    if bridge:
        notes.append(_counted(bridge, "{} release it processed is held back.",
                              "{} releases it processed are held back."))
    withheld = _WITHHELD.search(records)
    if withheld:
        notes.append(_counted(
            int(withheld.group(1)),
            "{} finished machine explanation is withheld by IPR's own decision.",
            "{} finished machine explanations are withheld by IPR's own decision."))
    waiting = _NOT_PASSED_ON.search(records)
    if waiting and not waiting.group(2):
        notes.append(_counted(
            int(waiting.group(1)),
            "{} finished machine explanation was not passed on and waits for a later run.",
            "{} finished machine explanations were not passed on and wait for a later run."))
    elif waiting:
        notes.append(_counted(
            int(waiting.group(1)),
            "{} finished machine explanation was not passed on: it is withheld or "
            "waits for a later run.",
            "{} finished machine explanations were not passed on: they are withheld "
            "or wait for a later run."))
    if links_failed:
        notes.append("Its official links were not updated by this run, so newer "
                     "links may be missing here.")
    elif link:
        links_held = sum(map(int, _LINKS_HELD.findall(link.group(1))))
        withdrawn = sum(map(int, _LINKS_WITHDRAWN.findall(link.group(1))))
        held = held or bool(links_held or withdrawn)
        if links_held:
            notes.append(_counted(
                links_held, "{} official link did not pass this run's checks and was not added.",
                "{} official links did not pass this run's checks and were not added."))
        if withdrawn:
            notes.append(_counted(
                withdrawn, "{} official link is withdrawn because its release changed "
                "after it was listed here.",
                "{} official links are withdrawn because their releases changed "
                "after they were listed here."))
    missing = not_retrieved(records)
    if missing:
        notes.append(missing["text"])
    if status == "ok_all_filtered":
        label = ("Held by checks" if held else
                 "Nothing relevant" if off_topic else label)
    return label, " ".join(notes)


#: A directly collected source that was read, but not all of it.
PARTLY_READ = ("Partly read",
               "The source was reached, but part of its listing, or an item on it, "
               "could not be read by this run or for a time before it, so some items "
               "may be missing here. The note beside the result says which.")


def _partly_read_note(detail) -> str:
    """The reader's note when a stored success left part of a listing, or an
    item on it, unread, or "". Page addresses stay out of it."""
    notes = []
    unread = len(unread_pages.named(detail, unread_pages.LISTINGS))
    if unread:
        notes.append(_counted(
            unread, "One of this source's listing pages could not be read by this run.",
            "{} of this source's listing pages could not be read by this run.")
            + " Items listed only there may be missing here.")
    if unread_pages.SHORT in detail or unread_pages.CLOSED in detail:
        notes.append("Part of its listing had gone unread for a time, and older items "
                     "from then may be missing here.")
    items = sum(len(unread_pages.named(detail, label))
                for label in (unread_pages.ARTICLES, unread_pages.LOST))
    if items:
        notes.append(_counted(
            items, "One item this source listed could not be read, so it may be "
            "missing here.",
            "{} items this source listed could not be read, so they may be missing "
            "here."))
    return " ".join(notes)


def stored_new(result) -> int:
    """How many items a run stored from a source.

    The stored `new_documents` leaves out items that failed the topic filter,
    but `pipeline.py` stores those too and each has a page. Only a rolled-back
    batch stores none of them.
    """
    off_topic = 0 if result.status == "storage_failure" else result.relevance_rejected or 0
    return (result.new_documents or 0) + off_topic


def run_reading(status, error_detail, governed, new=0, off_topic=0) -> dict:
    """What one source's stored result says, in a reader's words.

    `new` is how many items the run added, so a failed run that still added some
    is never said to have added nothing. `held` is how many releases the private
    side reports as held or paused. A directly collected source keeps its status
    prose, or the collector's own message when it failed, or says that part of
    its listing, or an item on it, could not be read. `off_topic` is how many
    items it stored that did not meet the topic filter.
    """
    detail = error_detail or ""
    held = _SIGNED_HELD.search(detail)
    label, prose = STATUS_PROSE.get(status, (status, status))
    note = STATUS_RUN_NOTE.get(status, prose)
    if not governed:
        failed = status in collection_status.FAILURE_STATUSES
        note = detail if failed and detail else note
        partly = "" if failed else _partly_read_note(detail)
        if off_topic and not failed:
            label, note = STATUS_PROSE["ok"]
            # Screening comes after collection, so this count is not the final one.
            note += (_counted(off_topic, " One of them did not meet the topic filter, so "
                              "IPR will not analyze it.", " {} of them did not meet the topic "
                              "filter, so IPR will not analyze them.")
                     + " Later screening can rule out more." if new else
                     " None of them met the topic filter, so IPR will not analyze them.")
        if partly:
            label, note = PARTLY_READ[0], partly
    else:
        label, note = _governed_reading(status, detail, label, note, new)
    return {"label": label, "note": note, "held": int(held.group(1)) if held else 0}


#: Declared snapshot identity. Ruled 2026-08-16: this is *editorial metadata*,
#: deliberately declared — NOT inferred from `MAX(published_date)`, which is how
#: an earlier draft derived it. Inferring it means a changed corpus silently
#: republishes under an unchanged snapshot date.
#:
#: `expected_records` is asserted against the database at build time. A real
#: build against a database holding a different number of records FAILS rather
#: than retaining this date. Advancing either field is a deliberate act that
#: requires a changelog entry.
#:
#: Tests pass their own `Snapshot(...)` for fixtures. The default below is the
#: production-preview assertion and is never relaxed to accommodate a fixture.
#: Stored and joined values that can affect the reader-facing snapshot. The
#: fingerprint covers all of them, so a corpus cannot change while keeping the
#: same identity. Derived display labels, record paths and week groupings are
#: deliberately excluded — they are functions of these values, and hashing them
#: would make a presentation change look like a corpus change.
#:
#: `content_hash` is included but never relied on alone: it is computed once at
#: insert and never recomputed, so a corrected body would leave it stale. The
#: raw `text_original` and titles are hashed alongside it for that reason.
LOGICAL_FIELDS = (
    "id", "url", "title_original", "title_english", "published_date",
    "summary_english", "analyzed_at", "model_id", "prompt_version",
    "is_significant", "content_hash", "scraped_at", "scrape_run_id",
    "text_original", "passed_relevance", "source_slug", "source_name",
    "language_tag", "institution_id", "institution",
    "title_translation_source_sha256", "title_translation_value_sha256", "title_translation_model",
    "title_translation_prompt", "title_translated_at",
)


def corpus_fingerprint(corpus) -> str:
    """SHA-256 over a canonical serialization of the whole corpus.

    Records are sorted by database id ascending, so display order cannot move
    the result. Keys are sorted, separators are fixed, `ensure_ascii` is off and
    the blob is encoded UTF-8, so Chinese text hashes identically everywhere.
    Missing values serialize as JSON `null`, which is distinct from `""`.
    """
    rows = [{field: record.get(field) for field in LOGICAL_FIELDS}
            for record in sorted(corpus, key=lambda r: r["id"])]
    blob = json.dumps(rows, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


#: Declared snapshot identity. Ruled 2026-08-16: editorial metadata, declared
#: rather than inferred.
#:
#: `logical_sha256` binds the identity to the corpus CONTENT. Date and row count
#: alone cannot: a record could be replaced, or a body corrected, while the
#: count stayed at 3,250 and the snapshot silently kept its name. This is an
#: INTERNAL BUILD-INTEGRITY GUARD only — it is not a DOI, not a public version,
#: and never appears in a citation.
#:
#: A fixture may set `logical_sha256` to None to opt out explicitly; the real
#: default carries a literal digest and is never relaxed.
#: Accepted 2026-08-27 for the Indo-Pacific Record launch, derived from the
#: tracked corpus in one operation rather than assembled from three separate
#: readings: date, count and logical digest describe the same corpus or the
#: build refuses to publish. Previous value was 2026-08-19 / 3,388 /
#: cab9b24c…, the last candidate-era snapshot, which was deliberately never
#: advanced on the launch branch so that a stale corpus could not be frozen
#: into it early.
DECLARED_SNAPSHOT = {
    "date": "2026-08-26",
    "expected_records": 3574,
    "logical_sha256":
        "d5b897cd48029650df66f968e525d9fb4bc198fd84b11266e9360f87e444fe9c",
}

#: Procurement-agency releases among the admitted Korean links.
KOREA_DAPA_PREFIX = "korea-dapa-policy:"
#: The Korean ledger's reason for a release over the translation length limit.
KOREA_TOO_LONG_REASON = "korea_source_too_large"
#: The ledger's English states, plus the one it files as a hold.
ENGLISH_STATUS_LABELS = {**LEDGER_ENGLISH_LABELS, "too_long": "Too long to translate"}
ENGLISH_STATUS_DEFINITIONS = {
    **LEDGER_ENGLISH_DEFINITIONS,
    "too_long": "The Korean release is longer than IPR's translation step accepts, "
                "so no translation has been attempted. No summary or analysis is "
                "published for this record.",
}

#: The reader-facing processing states (DECISION_LOG 2026-08-16 §2): four
#: derived from the stored columns, two for an unfinished record that will not
#: be analyzed as it stands, then one per state of the Korean English
#: ledger. A released Korean original whose English has not passed IPR's checks
#: is in its ledger state and no other, so every page gives it one label.
#: Mutually exclusive and exhaustive over `articles`, in reader-facing order.
#: Codes are internal; labels are the only strings a reader sees.
#:
#: `model_flagged` marks the ONE state in which the article-level machine flag
#: (`is_significant`) carries meaning. That column is NOT NULL DEFAULT 0, so its
#: zero conflates "assessed and not flagged" with "never assessed" — exposing it
#: outside the analyzed set would assert a judgement that was never made.
PROCESSING_STATES = [
    {"code": "analyzed", "label": "Analyzed", "model_flagged": True,
     "definition": "Passed relevance screening and completed analysis. "
                   "The summary is machine-generated."},
    {"code": "not_selected", "label": "Not selected for analysis",
     "model_flagged": False,
     "definition": "Screened and not selected for analysis. The original "
                   "record is stored; no analysis summary was produced."},
    {"code": "awaiting_screening", "label": "Awaiting screening",
     "model_flagged": False,
     "definition": "Stored but not yet screened for machine relevance. No machine screening judgment "
                   "has been made about this record."},
    {"code": "analysis_incomplete", "label": "Analysis incomplete",
     "model_flagged": False,
     "definition": "Passed relevance screening, but analysis did not "
                   "complete. The original record remains stored; no "
                   "completed analysis is claimed."},
    # Listed only while a record is in them (`corpus_state_counts`).
    {"code": "no_text", "label": "Text not captured", "model_flagged": False,
     "definition": "Stored without readable source text, so it has not been "
                   "analyzed. The title, date and link are kept."},
    {"code": "stopped", "label": "Processing stopped", "model_flagged": False,
     "definition": "Automatic processing has stopped for this record without "
                   "a completed analysis. The original record remains stored; "
                   "no completed analysis is claimed."},
] + [
    {"code": "english_" + code, "label": label, "model_flagged": False,
     "definition": ENGLISH_STATUS_DEFINITIONS[code]}
    for code, label in ENGLISH_STATUS_LABELS.items()
]

STATE_LABELS = {s["code"]: s["label"] for s in PROCESSING_STATES}
STATE_ORDER = [s["code"] for s in PROCESSING_STATES]

#: Single source of truth for the state derivation. Used identically by the
#: query layer and by the tests, so the two cannot drift apart.
STATE_CASE_SQL = (
    "CASE WHEN a.passed_relevance IS NULL      THEN 'awaiting_screening' "
    "     WHEN a.passed_relevance = 0          THEN 'not_selected' "
    "     WHEN a.analyzed_at IS NOT NULL       THEN 'analyzed' "
    "     ELSE 'analysis_incomplete' END"
)


def unfinished_state(rec) -> str:
    """The state of a corpus row once its source's text hold has applied.

    A row with no captured text, or one that processing has given up on, is not
    waiting for a machine. Nor was a row with no captured text screened on what
    it said, so a stored "not selected" is not its label. Text IPR withholds is
    None, not blank, and is not called uncaptured.
    """
    if rec["state"] not in ("awaiting_screening", "analysis_incomplete", "not_selected"):
        return rec["state"]
    if rec["text_original"] is not None and not rec["text_original"].strip():
        return "no_text"
    if rec["state"] == "not_selected":
        return rec["state"]
    if rec["processing_state"] in ("paused", "terminal"):
        return "stopped"
    return rec["state"]


def korea_too_long(con, held) -> set:
    """Held Korean records whose release was too long for a translation attempt.

    The ledger files them under the same hold as a translation that failed a
    check. Only a row with that exact reason and no attempt is told apart.
    """
    columns = {r["name"] for r in con.execute(
        "PRAGMA table_info(korea_corpus_admissions)").fetchall()}
    if not held or not {"processing_reason", "processing_attempts"} <= columns:
        return set()
    return {r["article_id"] for r in con.execute(
        "SELECT article_id FROM korea_corpus_admissions "
        " WHERE processing_state = 'qa_held' AND processing_attempts = 0 "
        "   AND processing_reason = ?", (KOREA_TOO_LONG_REASON,)).fetchall()} & set(held)


class SnapshotMismatch(SystemExit):
    """The corpus does not match the declared snapshot.

    Raised when any governed value disagrees with the database: the record
    count, or the logical fingerprint over the corpus content. Also raised when
    a snapshot declaration is itself incomplete — an omitted `logical_sha256`
    is a malformed declaration, not a request to skip the content check.
    """


def assert_snapshot(corpus, snapshot: dict) -> None:
    """Fail loudly when the corpus is not the declared snapshot.

    Two independent checks. The count catches records added or removed; the
    logical fingerprint catches everything the count cannot — a record replaced
    one-for-one, a corrected body, a re-analysis, a changed source name.
    Silently publishing a changed corpus under an unchanged snapshot date is
    the failure this exists to prevent, so it raises rather than warns.
    """
    actual_records = len(corpus)
    expected = snapshot["expected_records"]
    if actual_records != expected:
        raise SnapshotMismatch(
            "snapshot mismatch: declared '%s' expects %d records, database "
            "holds %d.\nThe build is refusing to publish a changed corpus "
            "under an unchanged snapshot date. Advance the declared snapshot "
            "deliberately — date, record count AND logical fingerprint — and "
            "record it in the changelog."
            % (snapshot["date"], expected, actual_records))

    # Opting out of the content check must be a deliberate, visible act. A
    # missing key is a malformed declaration: `.get()` would have turned every
    # typo and every forgotten field into a silent bypass of the one guard that
    # catches a changed corpus at a stable count.
    if "logical_sha256" not in snapshot:
        raise SnapshotMismatch(
            "snapshot declaration '%s' omits 'logical_sha256'.\nThe key is "
            "required. Declare the 64-character digest, or set it explicitly "
            "to None in a controlled test fixture. An omitted key is a "
            "malformed declaration, not an opt-out."
            % snapshot.get("date", "<no date>"))

    declared = snapshot["logical_sha256"]
    if declared is None:
        return
    actual = corpus_fingerprint(corpus)
    if actual != declared:
        raise SnapshotMismatch(
            "snapshot mismatch: declared '%s' expects logical fingerprint\n"
            "  %s\nbut the corpus hashes to\n  %s\n"
            "The record count is unchanged, so content changed underneath a "
            "stable count — a replaced record, a corrected body, a "
            "re-analysis, or changed source metadata. Advance the declared "
            "snapshot deliberately and record it in the changelog."
            % (snapshot["date"], declared, actual))


# ── Data (read-only, from a scratch copy) ─────────────────────────────────────

def vietnam_publication(con) -> dict:
    """Vietnam Desk provenance by article id; empty when none is held.

    The rows come from core.vietnam_corpus_bridge, which writes them only under
    a sealed source-use decision and a promoted registry entry. The renderer
    re-checks the registry: Vietnam records under a desk the registry still
    declares shadow (or without production records) refuse the build rather
    than publish under a desk page that says nothing is admitted.
    """
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                   "AND name='vietnam_article_provenance'").fetchone() is None:
        return {}
    rows = con.execute(
        "SELECT p.*, a.text_english FROM vietnam_article_provenance p "
        "  JOIN articles a ON a.id = p.article_id ORDER BY p.article_id").fetchall()
    if not rows:
        return {}
    entry = load_registry().get("vietnam")
    if entry is None or not (entry.is_collecting and entry.has_production_records):
        raise ValueError("Vietnam records require a live registry entry with production records")
    out = {}
    for row in rows:
        row["permissions"] = json.loads(row.pop("permissions_json"))
        row["qa"] = json.loads(row.pop("qa_json"))
        out[row["article_id"]] = row
    return out


def record_removals(con) -> list:
    """Records IPR took out of the corpus, by day and desk, newest day first.

    Read from `retired_article_urls`, which also keeps each address from being
    collected again. The table gives no reason, so none is stated.
    """
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                       "AND name='retired_article_urls'").fetchone():
        return []
    removals = {}
    for row in con.execute(
            "SELECT substr(t.retired_at,1,10) AS date, s.desk_id AS desk_id, "
            "       t.source_slug AS slug, "
            "       COALESCE(s.display_name, t.source_slug) AS name, COUNT(*) AS n "
            "  FROM retired_article_urls t LEFT JOIN sources s ON s.slug = t.source_slug "
            " GROUP BY 1, 2, 3 ORDER BY date DESC, desk_id, n DESC, slug").fetchall():
        removal = removals.setdefault((row["date"], row["desk_id"]), {
            "date": row["date"], "desk_id": row["desk_id"], "total": 0, "sources": []})
        removal["total"] += row["n"]
        removal["sources"].append({"slug": row["slug"], "name": row["name"],
                                   "count": row["n"]})
    return list(removals.values())


def removal_text(removal: dict) -> str:
    """One removal in a reader's words: the day, the total and each source."""
    parts = ["{:,} from {}".format(s["count"], s["name"]) for s in removal["sources"]]
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    one = removal["total"] == 1
    return ("On {} IPR removed {} from its archive: {}. {}".format(
        reader_date(removal["date"]), removal_subject(removal), listed,
        "Its record page is gone, and its address is not collected again." if one else
        "Their record pages are gone, and their addresses are not collected again."))


def removal_subject(removal: dict) -> str:
    """What was removed, as a counted noun: "4,400 China Desk records"."""
    desk = load_registry().get(removal["desk_id"])
    return "{:,} {}{}".format(removal["total"], desk.name + " " if desk else "",
                              "record" if removal["total"] == 1 else "records")


def source_result_history(con) -> dict:
    """The first run day with per-source results, and with a target date in one.

    A target is the day a collection was for, the last of the publication dates
    it reads. The run's own start dates both: a result can lack a start time. A
    stale collection names its last healthy target, which is not its own.
    """
    row = con.execute(
        "SELECT MIN(substr(r.started_at,1,10)) AS since, "
        "       MIN(CASE WHEN x.error_detail GLOB "
        "           '*, target 20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]*' "
        "           THEN substr(r.started_at,1,10) END) AS targets_since "
        "  FROM source_run_results x JOIN scrape_runs r ON r.id = x.scrape_run_id"
    ).fetchone()
    return {"since": row["since"], "targets_since": row["targets_since"]}


def load_corpus(db_path: Path) -> dict:
    """Everything the prototype renders. One pass, read-only, no mutation."""
    with _read_only(str(db_path)) as con:
        con.row_factory = _dict_row
        # Korea rows render only once the governed bridge admitted them and
        # processing finished; every query below applies the same predicate.
        korea_publishable, korea_hidden, korea_english_held = (
            publication_gate_detail(con))
        korea_english_held = {
            **korea_english_held,
            **dict.fromkeys(korea_too_long(con, korea_english_held), "too_long")}
        visible = hidden_predicate(korea_hidden)
        # A Korean row shown only for its released original has no
        # publishable machine output: it is never "analyzed" in any count.
        machine_ok = hidden_predicate(set(korea_english_held))

        sources = con.execute(
            "SELECT s.slug, s.display_name, s.language, s.language_tag, "
            "       s.desk_id, s.institution_id, s.authority_tier, "
            "       s.source_type, s.base_url, s.enabled, "
            "       i.display_name AS institution, i.name_original "
            "  FROM sources s "
            "  LEFT JOIN institutions i ON i.institution_id = s.institution_id "
            " ORDER BY s.id"
        ).fetchall()

        counts = {r["source_slug"]: r["n"] for r in con.execute(
            "SELECT sr.slug AS source_slug, COUNT(a.id) AS n "
            "  FROM sources sr LEFT JOIN articles a ON a.source_id = sr.id "
            "   AND " + visible + " GROUP BY sr.slug").fetchall()}

        last_pub = {r["source_slug"]: r["d"] for r in con.execute(
            "SELECT sr.slug AS source_slug, MAX(a.published_date) AS d "
            "  FROM sources sr LEFT JOIN articles a ON a.source_id = sr.id "
            "   AND " + visible + " GROUP BY sr.slug").fetchall()}

        latest_run = con.execute(
            "SELECT id, started_at, completed_at, status, articles_scraped, "
            "       articles_new, articles_analyzed "
            "  FROM scrape_runs ORDER BY id DESC LIMIT 1").fetchone()

        run_results = con.execute(
            "SELECT source_slug, status, is_failure, references_discovered, "
            "       fetched, extracted, duplicates, new_documents, "
            "       relevance_rejected, error_detail "
            "  FROM source_run_results WHERE scrape_run_id = ? "
            " ORDER BY source_slug", (latest_run["id"],)).fetchall()

        # Desks that actually collected in this run, derived from the persisted
        # source -> desk mapping rather than from the desk registry.
        # `not_implemented` / `skipped_disabled` are never counted: a
        # configured source that did not run is not a collecting desk.
        collecting_desks = [r["desk_id"] for r in con.execute(
            "SELECT DISTINCT s.desk_id AS desk_id "
            "  FROM source_run_results r "
            "  JOIN sources s ON s.slug = r.source_slug "
            " WHERE r.scrape_run_id = ? "
            "   AND r.status NOT IN ('not_implemented','skipped_disabled') "
            "   AND s.desk_id IS NOT NULL "
            " ORDER BY s.desk_id", (latest_run["id"],)).fetchall()]

        # Executed sources whose desk cannot be established from stored data.
        # If this is non-zero the desk count is withheld rather than guessed.
        unmapped_executed = con.execute(
            "SELECT COUNT(*) AS n FROM source_run_results r "
            "  LEFT JOIN sources s ON s.slug = r.source_slug "
            " WHERE r.scrape_run_id = ? "
            "   AND r.status NOT IN ('not_implemented','skipped_disabled') "
            "   AND (s.slug IS NULL OR s.desk_id IS NULL)",
            (latest_run["id"],)).fetchone()["n"]

        institutions = con.execute(
            "SELECT COUNT(DISTINCT institution_id) AS n FROM sources "
            " WHERE institution_id IS NOT NULL").fetchone()["n"]

        totals = con.execute(
            "SELECT (SELECT COUNT(*) FROM articles a WHERE " + visible + ") AS articles, "
            "       (SELECT COUNT(*) FROM articles a WHERE analyzed_at IS NOT NULL AND " + visible + " AND " + machine_ok + ") AS analyzed, "
            "       (SELECT COUNT(*) FROM scrape_runs) AS runs, "
            "       (SELECT MIN(published_date) FROM articles a WHERE " + visible + ") AS first_date, "
            "       (SELECT MAX(published_date) FROM articles a WHERE " + visible + ") AS last_date"
        ).fetchone()

        # Recent analyzed articles for the archive surface. Bounded: the
        # prototype is a design artifact, not the production archive.
        # "Analyzed" is the state derivation every label uses, so the home
        # page's "latest analyzed records" is true of every row by
        # construction, not merely because `analyzed_at` implies screening.
        recent = con.execute(
            "SELECT a.id, a.url, a.title_original, a.title_english, "
            "       a.published_date, a.summary_english, a.analyzed_at, "
            "       a.model_id, a.prompt_version, a.is_significant, "
            "       a.content_hash, a.scraped_at, a.scrape_run_id, "
            "       s.slug AS source_slug, s.display_name AS source_name, "
            "       s.language_tag, i.display_name AS institution "
            "  FROM articles a "
            "  JOIN sources s ON s.id = a.source_id "
            "  LEFT JOIN institutions i ON i.institution_id = s.institution_id "
            " WHERE " + STATE_CASE_SQL + " = 'analyzed' AND " + visible + " AND " + machine_ok + " "
            " ORDER BY a.published_date DESC, a.id DESC LIMIT 60").fetchall()

        # Collection continuity: which calendar days have a run. The published
        # gap record, not a marketing number.
        #
        # NOTE (2026-08-16 trace): `started_at` is UTC — `start_scrape_run()`
        # inserts only `status`, so the value is the schema default
        # `datetime('now')`. Publication dates are Beijing-stated. These are
        # DIFFERENT CALENDARS and this list is never used as a denominator for
        # publication-date buckets.
        run_days = [r["d"] for r in con.execute(
            "SELECT DISTINCT substr(started_at,1,10) AS d FROM scrape_runs "
            " ORDER BY d").fetchall()]

        # ── Full corpus ──────────────────────────────────────────────────────
        # Every stored record, not only the analyzed ones. Ordering is
        # deterministic and total: publication date descending, then record id
        # descending as a stable tiebreak. Ids are read as stored — the six
        # gaps between COUNT(*) and MAX(id) are preserved by never enumerating
        # a range and never synthesising a missing row.
        corpus = con.execute(
            "SELECT a.id, a.url, a.title_original, a.title_english, "
            "       a.published_date, a.summary_english, a.analyzed_at, "
            "       a.model_id, a.prompt_version, a.is_significant, "
            "       a.content_hash, a.scraped_at, a.scrape_run_id, "
            "       a.text_original, a.passed_relevance, a.processing_state, "
            "       s.slug AS source_slug, s.display_name AS source_name, "
            "       s.language_tag, s.institution_id, s.desk_id AS desk_id, "
            "       i.display_name AS institution, "
            "       " + STATE_CASE_SQL + " AS state "
            "  FROM articles a "
            "  JOIN sources s ON s.id = a.source_id "
            "  LEFT JOIN institutions i ON i.institution_id = s.institution_id "
            " WHERE " + visible + " "
            " ORDER BY a.published_date DESC, a.id DESC").fetchall()

        removals = record_removals(con)
        source_results = source_result_history(con)
        title_receipts = receipts(con, metadata=True)
        vietnam = vietnam_publication(con)
        desk_by_source = {s["slug"]: s.get("desk_id") for s in sources}
        article_corrections = load_article_corrections()
        for rec in corpus + recent:
            rec["desk_id"] = desk_by_source.get(rec["source_slug"])
            rec.update(title_receipts.get(rec["id"], {}))
            if rec["source_slug"] == "sg_mindef_releases":
                # This is a metadata label, never a substitute publisher title.
                rec["title_original"] = mindef_metadata_label(rec["id"])
                rec["title_english"] = None
                rec["text_original"] = None
                rec["summary_english"] = None
            else:
                rec["title_english"] = english_title(rec)
                # Publisher-restricted China families: the stored body is not
                # rendered on any public surface (core.china_public_projection).
                # A blank capture has no body to withhold; it stays an
                # ordinary empty capture so it is disclosed and counted as one.
                # (`recent` rows select no body at all and keep the flag.)
                notice = china_body_withheld_notice(rec["source_slug"],
                                                    rec.get("scraped_at"))
                if notice and ("text_original" not in rec
                               or (rec["text_original"] or "").strip()):
                    rec["text_original"] = None
                    rec["china_text_withheld"] = notice
            value_hash = rec.get("title_translation_value_sha256")
            if value_hash and rec["title_english"] and value_hash != hashlib.sha256(rec["title_english"].encode("utf-8")).hexdigest():
                # The stored title was edited after this receipt. Preserve it
                # without attributing the changed value to the old model run.
                for key in ("title_translation_model", "title_translation_prompt", "title_translated_at"):
                    rec.pop(key, None)
            # An owner-approved correction replaces the printed summary only;
            # the stored row is not altered (core/record_corrections.py).
            apply_to_article(rec, article_corrections)
            # Read from the shaped record, after every source hold above has
            # applied, so a withheld summary can never reach a list row.
            rec["summary_lead"] = summary_lead(rec.get("summary_english"))

        # The line-aligned machine translation is read only for gated Korean
        # records; no other desk's record carries or renders this field.
        korea_english = {}
        if korea_publishable:
            korea_english = {r["id"]: r["text_english"] for r in con.execute(
                "SELECT id, text_english FROM articles WHERE id IN (%s)"
                % ",".join(str(int(i)) for i in sorted(korea_publishable)))}
        # The gate already proved this digest equals the released, re-hashed
        # original's digest; the record shows it beside the exhibit link.
        korea_original_digests = {}
        if korea_english_held:
            korea_original_digests = {
                r["source_identity"]: r["original_text_sha256"]
                for r in con.execute(
                    "SELECT source_identity, original_text_sha256 "
                    "FROM korea_corpus_admissions WHERE article_id IN (%s)"
                    % ",".join(str(int(i)) for i in sorted(korea_english_held)))}
        # Every English machine field of an original-only row is withheld
        # before anything below can read it (titles, summaries, receipts).
        for rec in corpus:
            if rec["id"] in korea_english_held:
                for key in ("title_english", "summary_english", "analyzed_at",
                            "model_id", "prompt_version", "is_significant",
                            "title_translation_model", "title_translation_prompt",
                            "title_translated_at",
                            "title_translation_value_sha256"):
                    rec[key] = None
                rec["summary_lead"] = None
                korea_english[rec["id"]] = None
                rec["state"] = "english_" + korea_english_held[rec["id"]]

    for rec in corpus:
        rec["state"] = unfinished_state(rec)
        rec["state_label"] = STATE_LABELS[rec["state"]]
        if rec["id"] in korea_english_held:
            rec["korea_english_state"] = korea_english_held[rec["id"]]
            rec["korea_english_status"] = ENGLISH_STATUS_LABELS[
                korea_english_held[rec["id"]]]
            rec["korea_original_sha256"] = korea_original_digests[
                korea_publishable[rec["id"]]]
        # The machine flag is surfaced ONLY where it was actually computed.
        # Everywhere else it is None — not False, which would read as
        # "assessed and not flagged".
        rec["model_flagged"] = (bool(rec["is_significant"])
                                if rec["state"] == "analyzed" else None)
        rec["has_text"] = bool((rec["text_original"] or "").strip())
        rec["record_path"] = "record/%d.html" % rec["id"]
        # Official-host outbound-link safety check, not source-text reuse.
        # Derived presentation field; never changes raw corpus custody or fingerprint.
        rec["mindef_link_allowed"] = source_link_approved(rec["source_slug"], rec["url"])
        if rec["id"] in vietnam:
            # Vietnam Desk rows only; every other record dict is unchanged.
            rec["vietnam"] = vietnam[rec["id"]]
        rec["korea_identity"] = korea_publishable.get(rec["id"])
        if rec["korea_identity"]:
            rec["korea_news_id"] = rec["korea_identity"].split(":", 1)[1]
            rec["text_english"] = korea_english.get(rec["id"])
        rec["title_kind"] = title_kind(rec)

    for s in sources:
        s["article_count"] = counts.get(s["slug"], 0)
        s["last_published"] = last_pub.get(s["slug"])

    return {
        "sources": sources, "latest_run": latest_run,
        "run_results": run_results, "totals": totals,
        "recent": recent, "run_days": run_days,
        "removals": removals, "source_results": source_results,
        "collecting_desks": collecting_desks,
        "unmapped_executed": unmapped_executed,
        "institutions": institutions,
        "corpus": corpus,
        "korea_publishable": korea_publishable,
        "korea_english_held": korea_english_held,
        "state_counts": corpus_state_counts(corpus),
        "facets": corpus_facets(corpus),
        "weeks": corpus_weeks(corpus, run_days),
    }


def corpus_state_counts(corpus: list) -> list:
    """The processing states with counts, in reader-facing order.

    The four general states are reported even at zero, so none silently
    vanishes from the vocabulary because this snapshot happens not to contain
    one. Every other state is listed only while a record is in it.
    """
    seen = Counter(r["state"] for r in corpus)
    return [{"code": s["code"], "label": s["label"],
             "definition": s["definition"], "count": seen.get(s["code"], 0)}
            for s in PROCESSING_STATES
            if seen.get(s["code"]) or s in PROCESSING_STATES[:4]]


def processing_state_bars(states: list, total: int) -> list:
    """Chart-ready shares of this stored corpus, never source output rates."""
    if sum(state["count"] for state in states) != total:
        raise ValueError("processing states do not sum to the stored corpus")
    bars = []
    for state in states:
        share = 100 * state["count"] / total if total else 0
        bars.append({**state, "percent": round(share, 3),
                     "share_label": ("under 0.1%" if 0 < share < 0.1 else
                                     f"{share:.1f}%")})
    return bars


def corpus_facets(corpus: list) -> dict:
    """Facet values that actually have records. Nothing else is offered.

    A facet value with zero records is an invitation to an empty result and,
    worse, implies coverage that does not exist — `xinhua_mil` is configured
    and holds nothing, so it must not appear here.

    Source and institution stay SEPARATE dimensions. They are not
    interchangeable: two sources share `cn_cmc_political_work`, so selecting
    that institution returns records from more than one outlet.
    """
    def tally(key_field, label_field):
        pairs = {}
        for r in corpus:
            key = r.get(key_field)
            if key is None:
                continue
            label = r.get(label_field) or key
            entry = pairs.setdefault(key, {"key": key, "label": label,
                                           "count": 0})
            entry["count"] += 1
        return sorted(pairs.values(), key=lambda e: (-e["count"], e["key"]))

    return {
        "source": tally("source_slug", "source_name"),
        "institution": tally("institution_id", "institution"),
        "language": tally("language_tag", "language_tag"),
        "state": [s for s in corpus_state_counts(corpus) if s["count"]],
    }


#: Published items that are not a desk component, for the Source filter.
OTHER_PUBLICATION_KINDS = (
    ("independent_link", "independent link", "independent links"),
    ("ipr_link", "IPR publication", "IPR publications"),
    ("reviewed_translation", "reviewed translation", "reviewed translations"),
    ("reviewed_analysis", "reviewed analysis", "reviewed analyses"),
    ("living_dossier", "dossier", "dossiers"),
    ("human_analysis", "human-controlled analysis", "human-controlled analyses"),
)


def public_source_options(records) -> list:
    """Source filter values outside the archive records, each with what it holds.

    One publisher can have archive records, links and explanations under
    different names, so the counts say which part a choice opens.
    """
    kinds = defaultdict(Counter)
    for r in records:
        if r["record_type"] != "archive_record" and r["source"]:
            kinds[r["source"]][r["record_type"]] += 1
    named = COMPONENTS + OTHER_PUBLICATION_KINDS
    options = []
    for source, found in sorted(kinds.items()):
        parts = ["{:,} {}".format(found[kind], one if found[kind] == 1 else many)
                 for kind, one, many in named if found[kind]]
        if set(found) - {kind for kind, _one, _many in named}:
            parts.append("other published material" if parts else "published material")
        options.append({"source": source, "holds": ", ".join(parts)})
    return options


#: Reader-facing names for the stored BCP 47 tags. ONE controlled mapping: the
#: label is resolved here, shipped once per language in the index dictionary,
#: and never re-derived in the browser or repeated per record. Stored and index
#: CODES are unchanged — `zh-Hans` and `en` remain the filter values — because
#: the code is the datum and the label is presentation.
#:
#: Record-page provenance deliberately keeps the raw tag alongside its
#: methodological note; that surface is about precision, this one is about
#: reading.
LANGUAGE_LABELS = {
    "zh-Hans": "Simplified Chinese",
    "en": "English",
    "ko": "Korean",
    "vi": "Vietnamese",
}


def language_label(tag):
    """Editorial name for a stored language tag.

    An unmapped tag falls back to the tag itself rather than to a guess — a
    wrong language name is worse than a technical one, and a test asserts every
    tag the corpus actually holds is mapped.
    """
    return LANGUAGE_LABELS.get(tag, tag)


#: Fields the compact index may never carry. The index exists to drive search,
#: result rows, routing and the approved facets — nothing else. Stored bodies,
#: model output, URLs, hashes and timestamps belong on the record page, where
#: they are labelled; shipping them to every reader as a bulk download would
#: turn a browse aid into an undeclared corpus export.
INDEX_FORBIDDEN_FIELDS = (
    "text_original", "summary_english", "url", "content_hash", "model_id",
    "prompt_version", "scraped_at", "analyzed_at", "scrape_run_id",
    "is_significant", "passed_relevance", "relevance_score",
)


def corpus_index(corpus, sources, snapshot: dict, desks=None, focus=None) -> dict:
    """The compact external index behind the browser.

    Two economies, both structural rather than lossy:

    * Records are positional arrays, so 3,250 rows do not repeat six key names.
    * Institution and language are attributes OF THE SOURCE, so a record stores
      one source index and the reader resolves the rest. Repeating an
      institution label on every record would be duplicating a join.

    No title is truncated and no methodological field is dropped to hit a size
    target. What is absent is absent by rule, not by squeeze.
    """
    src_order = [s["slug"] for s in sources
                 if any(r["source_slug"] == s["slug"] for r in corpus)]
    src_pos = {slug: i for i, slug in enumerate(src_order)}
    by_slug = {s["slug"]: s for s in sources}
    desk_by_slug = {d.slug: d for d in desks} if desks else {}

    inst_order, lang_order = [], []
    for slug in src_order:
        source = by_slug[slug]
        if source.get("institution_id") and source["institution_id"] not in inst_order:
            inst_order.append(source["institution_id"])
        if source.get("language_tag") and source["language_tag"] not in lang_order:
            lang_order.append(source["language_tag"])
    inst_pos = {code: i for i, code in enumerate(inst_order)}
    lang_pos = {code: i for i, code in enumerate(lang_order)}
    state_pos = {code: i for i, code in enumerate(STATE_ORDER)}

    counts = {"source": Counter(), "institution": Counter(),
              "language": Counter(), "state": Counter()}
    rows = []
    for record in corpus:
        source = by_slug[record["source_slug"]]
        counts["source"][record["source_slug"]] += 1
        counts["state"][record["state"]] += 1
        if source.get("institution_id"):
            counts["institution"][source["institution_id"]] += 1
        if source.get("language_tag"):
            counts["language"][source["language_tag"]] += 1
        rows.append([
            record["id"],
            record["published_date"],
            src_pos[record["source_slug"]],
            state_pos[record["state"]],
            record["title_english"] or "",
            record["title_original"] or "",
        ])

    inst_label = {s["institution_id"]: s.get("institution")
                  for s in sources if s.get("institution_id")}
    return {
        # The PUBLIC snapshot facts only. The logical fingerprint is an
        # internal build-integrity guard and is never shipped to a reader.
        "snapshot": {"date": snapshot["date"], "records": len(corpus)},
        "fields": ["id", "date", "source", "state", "title_en", "title_orig"],
        "sources": [
            {"code": slug,
             "label": by_slug[slug]["display_name"],
             "desk": ({"code": by_slug[slug]["desk_id"],
                       "label": desk_by_slug[by_slug[slug]["desk_id"]].name,
                       "route": desk_by_slug[by_slug[slug]["desk_id"]].route}
                      if by_slug[slug]["desk_id"] in desk_by_slug else None),
             "institution": inst_pos.get(by_slug[slug].get("institution_id")),
             "language": lang_pos.get(by_slug[slug].get("language_tag")),
             "count": counts["source"][slug]}
            for slug in src_order],
        "institutions": [
            {"code": code, "label": inst_label.get(code) or code,
             "count": counts["institution"][code]} for code in inst_order],
        "languages": [
            {"code": code, "label": language_label(code),
             "count": counts["language"][code]} for code in lang_order],
        # Every state, in STATE_ORDER, zero counts included: a record's state
        # is stored as its position in STATE_ORDER, so dropping an empty state
        # from this list would shift every later state onto the wrong label.
        # The finder offers only states with records; that is a display rule.
        "states": [
            {"code": code, "label": STATE_LABELS[code],
             "count": counts["state"][code]}
            for code in STATE_ORDER],
        "records": rows,
        # Ids of records listed in a published issue's source trail, matched on
        # the exact stored URL at build time. A public fact about published
        # issues, shipped as ids only; the URLs themselves never enter the
        # index (INDEX_FORBIDDEN_FIELDS).
        "trail_ids": sorted(r["id"] for r in corpus if r.get("in_trails")),
        "focus_ids": focus["ids"] if focus else sorted(r["id"] for r in corpus),
        "focus_policy": (focus["policy"] if focus else "full_corpus_legacy"),
    }


def week_start(iso_date: str) -> str:
    """Monday of the publication week containing `iso_date`."""
    from datetime import date, timedelta
    y, m, d = (int(p) for p in iso_date.split("-"))
    day = date(y, m, d)
    return (day - timedelta(days=day.weekday())).isoformat()


#: The one governed collection outage (PROJECT_STATE.md). Publication weeks
#: overlapping it may carry a named annotation. Nothing else may.
OUTAGE_START, OUTAGE_END = "2026-07-17", "2026-07-24"

#: Shard budget, DESIGN_SYSTEM §8's "≤ 120 KB per page" read strictly as
#: 120,000 bytes rather than 120 KiB. The stricter reading is deliberate: the
#: largest week measures 121,779 bytes unpaginated, which passes on the binary
#: reading and fails on the decimal one, and a budget that depends on which
#: kilobyte you mean is not a budget. Shards carry external CSS, never inlined,
#: so this measures markup alone.
#:
#: A week exceeding this is paginated deterministically — never truncated.
SHARD_BUDGET_BYTES = 120_000

#: Usability ceiling, independent of bytes. The byte budget alone let a 266-record
#: week render 59,196px tall on a 320px viewport — inside the budget and still
#: unusable. Both limits must hold.
SHARD_MAX_RECORDS = 50


def week_annotation(week: dict, first_start: str, last_start: str):
    """The only two annotations a week may carry.

    Ruled 2026-08-16 §6a: no generic "Partial" label, and run-date counts are
    never a coverage denominator. A week is annotated only when the reason is
    independently governed — it is the edge of the snapshot, or it overlaps the
    recorded outage.

    The note says what the interruption did — nothing was collected on those
    dates at the time — and not that no record from them exists: a desk whose
    collection began later can hold records its sources dated inside the
    window (owner ruling 2026-09-27). The week page states those holdings
    after this note, from `outage_holdings_note()`.
    """
    if week["start"] <= OUTAGE_END and week["end"] >= OUTAGE_START:
        return ("Known collection interruption",
                "This week overlaps the recorded collection interruption of "
                "17–24 July 2026. Records published on those dates were not "
                "collected at the time, and a missing record is not evidence "
                "that nothing was published.")
    if week["start"] in (first_start, last_start):
        return ("Snapshot boundary",
                "This week sits at the edge of the snapshot, so it covers only "
                "part of its seven days.")
    return None


def outage_holdings(corpus: list, desk_of_source: dict, desk_names: dict) -> list:
    """What this snapshot holds from inside the recorded interruption, by desk.

    One entry per desk holding any record whose source-stated publication date
    falls inside the window, in desk-name order: the desk's registry name, the
    count, the first and last dates, and whether every one was retrieved after
    the window closed. A record whose source maps to no declared desk is never
    attributed to one, so it is left out rather than named.
    """
    held = defaultdict(list)
    for record in corpus:
        if OUTAGE_START <= record["published_date"][:10] <= OUTAGE_END:
            name = desk_names.get(desk_of_source.get(record["source_slug"]))
            if name:
                held[name].append(record)
    return [{"desk": name,
             "count": len(records),
             "first": min(r["published_date"][:10] for r in records),
             "last": max(r["published_date"][:10] for r in records),
             "later": all((r.get("scraped_at") or "")[:10] > OUTAGE_END
                          for r in records)}
            for name, records in sorted(held.items())]


def outage_holdings_note(holdings: list):
    """The sentence a week page adds after the interruption note, or None.

    "Later collection added" is said only when every record it counts was
    retrieved after the window closed. Otherwise the sentence states what is
    held and makes no claim about when it was collected.
    """
    if not holdings:
        return None

    def span(first, last):
        if first == last:
            return reader_date(first)
        if first[:7] == last[:7]:
            return "%d–%s" % (int(first[8:10]), reader_date(last))
        return "%s–%s" % (reader_date(first), reader_date(last))

    parts = ["{:,} {} record{} dated {}".format(
                 h["count"], h["desk"], "" if h["count"] == 1 else "s",
                 span(h["first"], h["last"]))
             for h in holdings]
    held = (parts[0] if len(parts) == 1
            else ", ".join(parts[:-1]) + " and " + parts[-1])
    if all(h["later"] for h in holdings):
        return "Later collection added %s to this snapshot." % held
    return "This snapshot holds %s." % held


def corpus_weeks(corpus: list, run_days: list) -> list:
    """Monday-starting publication weeks, newest first.

    `run_dates` counts UTC calendar dates carrying at least one recorded
    pipeline run whose date falls inside the week. Ruled 2026-08-16 §6a: this
    is OPERATIONAL CONTEXT, never a coverage denominator. Run records preserve
    no target publication date and no historical source-level outcome, so a run
    date proves that the pipeline ran — not that any source was observed.
    """
    from datetime import date, timedelta
    buckets = defaultdict(list)
    for r in corpus:
        buckets[week_start(r["published_date"])].append(r)

    run_day_set = set(run_days)
    weeks = []
    for start in sorted(buckets, reverse=True):
        y, m, d = (int(p) for p in start.split("-"))
        first = date(y, m, d)
        days = [(first + timedelta(days=i)).isoformat() for i in range(7)]
        # Records arrive already ordered (published_date DESC, id DESC) and
        # bucketing preserves that order, so within-week ordering is
        # deterministic without a second sort.
        weeks.append({
            "start": start,
            "end": days[-1],
            "records": buckets[start],
            "count": len(buckets[start]),
            "run_dates": sum(1 for day in days if day in run_day_set),
            "path": "week-%s.html" % start,
        })

    if weeks:
        first_start, last_start = weeks[-1]["start"], weeks[0]["start"]
        for week in weeks:
            annotation = week_annotation(week, first_start, last_start)
            week["annotation"] = annotation[0] if annotation else None
            week["annotation_note"] = annotation[1] if annotation else None
    return weeks


def _dict_row(cursor, row):
    return {d[0]: row[i] for i, d in enumerate(cursor.description)}


#: The published site. Editions are linked, never copied: the sidecars under
#: `output/the-pla-watch/posts/` are the canonical edition record, and a second
#: rendered copy inside a prototype would be a second source of truth that
#: silently drifts.
#:
#: Since the launch this is the same origin the rest of the site is served
#: from — the weekly series was carried across the rename at its own addresses,
#: so linking it through the predecessor's domain would send a reader out to a
#: redirect and back for a page sitting in the same tree.
LIVE_BASE = SITE_ORIGIN


def catalogue_date_view(repo_root: Path, collection) -> dict:
    """
    The dates the All Briefs catalogue shows for each row, by slug.

    `published_on` holds only verified publication dates: a Brief's from
    `research/brief_publication_dates.json`, an earlier issue's from the
    `published_date` its own sidecar records. Nothing falls back to an
    approval date or a week ending. `reporting_start` is a Brief's
    `week_start`; an earlier issue states only the week it ends.
    """
    record = load_publication_dates()
    published_on, reporting_start = {}, {}
    for row in collection.rows:
        slug = row["entry"]["slug"]
        if row["kind"] == "brief":
            sidecar = collection.sidecars.get(slug) or {}
            if sidecar.get("week_start"):
                reporting_start[slug] = sidecar["week_start"]
            if slug in record and not row["entry"].get("is_review"):
                published_on[slug] = record[slug]
            continue
        path = repo_root / "output" / "the-pla-watch" / "posts" / (slug + ".json")
        try:
            stated = json.loads(path.read_text(encoding="utf-8")).get("published_date")
        except (OSError, ValueError):
            stated = None
        if isinstance(stated, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", stated):
            published_on[slug] = stated
    return {"published_on": published_on, "reporting_start": reporting_start}


def load_editions(repo_root: Path):
    """
    The real PLA Watch editions, read from their canonical sidecars.

    Only fields the sidecar actually carries are used — nothing is synthesised,
    and an edition missing a field renders without it rather than acquiring an
    invented one.
    """
    posts = repo_root / "output" / "the-pla-watch" / "posts"
    if not posts.is_dir():
        return []
    editions = []
    for sidecar in sorted(posts.glob("*.json"), reverse=True):
        try:
            data = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        slug = sidecar.stem
        rendered = posts / (slug + ".html")
        editions.append({
            "slug": slug,
            "date": data.get("date") or slug,
            "issue": data.get("issue_number"),
            "title": data.get("title") or "",
            "dek": data.get("dek") or "",
            "articles": data.get("n_articles"),
            "flagged": data.get("n_significant"),
            "label": data.get("edition_label") or "",
            "url": "%s/the-pla-watch/posts/%s.html" % (LIVE_BASE, slug),
            "rendered_locally": rendered.is_file(),
            "cover": edition_cover(repo_root, slug, data),
            # Publication identity, resolved from the edition itself. The
            # preview states which masthead an edition was published under, so
            # it must not restate names or a boundary of its own: editions 1-13
            # are China Mil Watch and 14 onward are Indo-Pacific Record, and
            # `core.edition_identity` is the only thing that decides which.
            # An unreadable sidecar fails the build rather than rendering a
            # page that names the wrong publisher.
            **_edition_identity_fields(sidecar, data),
        })
    return editions


def trail_citations(repo_root: Path, editions: list, collection=None) -> tuple:
    """
    Which stored records appear in a published issue's source trail.

    Read from the canonical sidecars, matched on the EXACT stored URL and
    nothing else — no normalisation, no title matching, no fuzzy join. A trail
    entry whose URL is not held verbatim in the corpus simply links nowhere.
    Returns two maps:

    * url -> the issues whose trail lists it, oldest first, each with the
      entry's position in that trail. A record page states the record's own
      stored flag; it does not repeat the flag the sidecar froze, which can
      disagree with it when a record was rescored after the issue;
    * edition slug -> that trail's flags in trail order, for the edition plate
      (one tick per trail entry; the plate draws what the trail holds).

    The wording on the page is "in the source trail of", never "cited for":
    a trail lists the records an issue drew on, and which claim rests on which
    record is stated in the issue, not inferred here.
    """
    posts = repo_root / "output" / "the-pla-watch" / "posts"
    by_slug = {e["slug"]: e for e in editions}
    by_url, flags = {}, {}
    for sidecar in sorted(posts.glob("*.json")):
        edition = by_slug.get(sidecar.stem)
        if edition is None:
            continue
        try:
            data = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        marks = []
        for position, entry in enumerate(data.get("source_trail") or [], 1):
            flagged = bool(entry.get("is_significant"))
            marks.append(flagged)
            url = entry.get("url")
            if not url:
                continue
            refs = by_url.setdefault(url, [])
            if any(ref["slug"] == edition["slug"] for ref in refs):
                continue
            refs.append({
                "slug": edition["slug"], "issue": edition["issue"],
                "date": edition["date"], "title": edition["title"],
                "url": edition["url"], "series_name": edition["series_name"],
                "publication": edition["publication"],
                "position": position,
            })
        flags[edition["slug"]] = marks
    if collection is not None:
        for brief in collection.briefs:
            if brief.get("is_review"):
                continue
            sidecar = collection.sidecars[brief["slug"]]
            for position, entry in enumerate(sidecar.get("source_trail") or [], 1):
                url = entry.get("url")
                if not url:
                    continue
                refs = by_url.setdefault(url, [])
                if any(ref["slug"] == brief["slug"] for ref in refs):
                    continue
                refs.append({"slug": brief["slug"], "issue": brief["issue"],
                             "date": brief["date"], "title": brief["title"],
                             "url": brief["url"], "series_name": brief["series_name"],
                             "publication": brief["publication"], "position": position,
                             "kind": "brief", "anchor": "r-%s" % entry["record_id"]})
    return by_url, flags


def desk_week_counts(corpus: list, weeks: list, desk_of_source: dict) -> dict:
    """
    Stored records per publication week, per desk, aligned to `weeks`.

    The same bucketing as `corpus_weeks` (Monday-starting, source-stated
    publication date), so a desk's bars always sum to that desk's record count
    and never to anything else. Collection volume, not activity: the chart
    that draws these says so beside it.

    A desk's weeks begin at the week of its own first record. Before that the
    desk holds nothing because its record had not begun, and a bar reading
    "0 records" would say the week was checked and found empty.

    The outage annotation is the corpus's, and it is carried onto a desk only
    if that desk was already collecting when the interruption happened: its
    first stored record was retrieved on or before the window's last day. A
    desk that began collecting later was not interrupted. Its records for
    those dates, where it holds any, were retrieved afterwards, so hatching
    them as a collection interruption would be false for that desk.
    """
    per_desk = defaultdict(Counter)
    first_retrieved = {}
    for record in corpus:
        desk = desk_of_source.get(record["source_slug"])
        if desk is not None:
            per_desk[desk][week_start(record["published_date"])] += 1
            retrieved = (record.get("scraped_at") or "")[:10]
            if retrieved and retrieved < first_retrieved.get(desk, "9999"):
                first_retrieved[desk] = retrieved
    out = {}
    for desk, counts in per_desk.items():
        first_week = min(counts)
        interrupted = first_retrieved.get(desk, "9999") <= OUTAGE_END
        out[desk] = [
            {"start": w["start"], "end": w["end"], "path": w["path"],
             "annotation": (None if w.get("annotation") == "Known collection interruption"
                            and not interrupted else w.get("annotation")),
             "count": counts.get(w["start"], 0)}
            for w in weeks if w["start"] >= first_week]
    return out


def edition_plate(edition: dict, marks: list) -> dict:
    """
    The typographic plate for one issue, in place of its cover photograph.

    Everything drawn comes from the issue's own sidecar: its number, the week
    it covers, and one tick per source-trail entry, in trail order, flagged
    where the entry carries the model's `is_significant` flag — machine
    output, so the plate draws it in the machine layer's rust, never in the
    analysis crimson. Deterministic — the same sidecar always draws the same
    plate — and nothing is invented: an issue with no trail draws no ticks,
    one with no number draws no numeral.
    """
    return {
        "issue": edition.get("issue"),
        "date": edition.get("date"),
        "ticks": list(marks or []),
        "flagged": sum(1 for m in (marks or []) if m),
        "series_name": edition.get("series_name"),
    }


#: The Records page renders its first page of results on the server, so the
#: newest records are readable before — and without — the search index. The
#: same size as a page of client-side results, so enhancing the page never
#: changes how many rows a reader is looking at.
ARCHIVE_FIRST_PAGE = 50


def _edition_identity_fields(sidecar_path: Path, data: dict) -> dict:
    try:
        identity = resolve_identity(data)
    except IdentityError as exc:
        raise IdentityError("sidecar %s: %s" % (sidecar_path.name, exc))
    return {
        # Catalogue bylines follow the original edition, not today's staff role.
        "author_name": identity["author_name"],
        "author_title": identity["author_title"],
        "publication": identity["publication"],
        "publication_home_label": identity["publication_home_label"],
        "series_name": identity["series_name"],
        "era": identity["era"],
        "publication_timing": identity["publication_timing"],
        "is_retrospective": identity["is_retrospective"],
        "retrospective_label": identity["retrospective_label"],
    }


def edition_cover(repo_root: Path, slug: str, sidecar: dict):
    """
    The published cover for one edition, with the credit it was published with.

    Rights basis, which is the only reason this function is careful: the cover
    PNG is generated by this repository from HTML and CSS
    (`scripts/generate_pla_watch_cover.py` — deterministic, no AI images), and
    it has been public on the edition page since that edition shipped. It is a
    project-owned asset carrying its own recorded credit, which is why it may
    be reused here and why the source-article photograph it was composed over
    may not be used on its own: that photograph's reuse basis is not
    documented anywhere, and an undocumented basis is a no.

    Returns None when no cover exists. A missing cover renders nothing at all —
    never an empty frame, which would advertise an absence as a design element.
    """
    covers = repo_root / "output" / "the-pla-watch" / "covers"
    full = covers / (slug + ".png")
    if not full.is_file():
        return None
    credit = ""
    for item in sidecar.get("media_items") or []:
        if item.get("type") == "image" and item.get("caption"):
            credit = item["caption"]
            break
    # What the caption line SAYS, as distinct from what the sidecar RECORDS.
    #
    # The sidecar's caption is the edition's own published wording — "Cover
    # background image sourced from the lead source article" — and it is the
    # canonical record, so it is neither edited nor overwritten; it stays on
    # `credit` below. But rendered under the cover on this site it described
    # the wrong object. The image shown here is not the source photograph: it
    # is the edition's own generated cover, a project-owned artifact preserved
    # as it was published, which happens to have that photograph composed into
    # its background. The line now says which of the two the reader is looking
    # at, and attributes the embedded photograph only when the edition actually
    # recorded a credit for it.
    note = "Original PLA Watch edition cover, preserved as published."
    if credit:
        note += (" Its embedded background image was credited to the lead"
                 " source article.")
    return {
        "slug": slug,
        "source": full,
        "route": "cover/%s.png" % slug,
        "sha256": hashlib.sha256(full.read_bytes()).hexdigest(),
        "bytes": full.stat().st_size,
        "credit": credit,
        "credit_note": note,
        "alt": ("Cover of The PLA Watch No. %s, week ending %s"
                % (sidecar.get("issue_number"), sidecar.get("week_ending")
                   or sidecar.get("date") or slug)),
    }


DESK_NEWEST_ROWS = 5

#: The longest summary sentence a list row carries. A longer first sentence is
#: not shortened: the row simply carries no line, and the record page keeps
#: the whole summary. Measured over the stored summaries on 2026-11-16: about
#: two thirds of first sentences fit.
SUMMARY_LEAD_MAX = 400

#: Words that end in a period without ending a sentence. A boundary after one
#: of them is never guessed: the record gets no line instead.
_ABBREVIATIONS = frozenset((
    "u.s", "u.n", "u.k", "lt", "gen", "col", "maj", "capt", "no", "nos", "mr",
    "mrs", "ms", "dr", "st", "jr", "sr", "rep", "sen", "adm", "cmdr", "sgt",
    "gov", "prof", "inc", "co", "corp", "ltd", "vs", "etc", "e.g", "i.e",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct",
    "nov", "dec", "dept", "vol", "art", "para", "fig", "approx", "est", "p.m",
    "a.m", "mt", "ft", "rd", "ave", "pres", "v"))
_SENTENCE_END = re.compile(r'[.!?]["”’)\]]*(?=\s)')
_TERMINAL = re.compile(r'[.!?]["”’)\]]*$')


def summary_lead(summary):
    """The first complete sentence of a stored machine summary, verbatim.

    Returns an exact prefix of the stripped summary, or None. Nothing is
    rewritten, normalised or shortened: when the first boundary is ambiguous
    (an abbreviation, an initial, a figure such as "3.5%." followed by a
    capital) or the sentence is longer than SUMMARY_LEAD_MAX, there is no
    line at all rather than a guessed one.
    """
    if not summary or not summary.strip():
        return None
    text = summary.strip()
    # With no internal boundary, the whole summary is one sentence — if it
    # ends like one.
    lead = text if _TERMINAL.search(text) else None
    for match in _SENTENCE_END.finditer(text):
        before = text[:match.start()].split()
        token = before[-1].lstrip('("“‘[').lower() if before else ""
        following = text[match.end():].lstrip()[0]
        abbreviated = (token in _ABBREVIATIONS
                       or (len(token) == 1 and token.isalpha())
                       or ("." in token and match.group(0)[0] == "."))
        if abbreviated and following.islower():
            continue
        if abbreviated:
            return None
        if not (following.isupper() or following.isdigit()
                or following in '"“‘('):
            return None
        lead = text[:match.end()]
        break
    if lead is None or len(lead) > SUMMARY_LEAD_MAX:
        return None
    return lead


def title_kind(record):
    """What the English heading of a list row is, so a list can state the
    common case once and mark only the rows that differ.

    * ``machine_translation`` — a model's translation of the published title.
    * ``machine_headline`` — a model-written headline that is not a
      translation (Vietnam records without a translated title).
    * ``published_english`` — the title as published in English.
    * ``metadata`` — a governed metadata label standing in for a title that
      is not republished (Singapore MINDEF).
    * ``original`` — no English; the heading is the published title.
    """
    if record.get("source_slug") == "sg_mindef_releases":
        return "metadata"
    if not record.get("title_english"):
        return "original"
    if (record.get("language_tag") or "").split("-")[0] == "en":
        return "published_english"
    vietnam = record.get("vietnam")
    if vietnam and not vietnam.get("translation_prompt_version"):
        return "machine_headline"
    return "machine_translation"


def vietnam_published_rows(corpus):
    """Vietnam records published after factual QA, newest first: the rows the
    Vietnam desk page lists and the home page's Vietnam row."""
    return sorted((r for r in corpus
                   if r.get("vietnam") and r["state"] == "analyzed"
                   and r["vietnam"]["qa"]["outcome"] == "published"),
                  key=lambda r: (r["published_date"], r["id"]), reverse=True)


def desk_official_rows(slug, db_path, machine_records, corpus):
    """Every admitted official row one desk publishes, and its Archive groups.

    Gathered before any page is rendered, so the desk page, the Archive and
    the pages that describe all desks together read one set of rows. Returns
    (rows by name, the groups `archive_research.build_index` takes).
    """
    references = not_withdrawn(load_public_desk_references(slug))
    # A separate first-party link index is NOT an independently reviewed
    # reference, production record, publisher-content copy or source feed.
    indonesia_official_links = not_withdrawn(load_indonesia_official_index()
                                             if slug == "indonesia" else [])
    indonesia_press_links = not_withdrawn(load_indonesia_press_index()
                                          if slug == "indonesia" else [])
    from core.us_pacom_official_links import load_us_pacom_official_links
    us_pacom_links = not_withdrawn(load_us_pacom_official_links()
                                   if slug == "us-indopacific" else [])
    # Only actually admitted congressional commission metadata are shown.
    # PACOM's static index and blocked collector remain distinct.
    from core.uscc_official_metadata import load_public_links as load_uscc_live_links
    uscc_links = not_withdrawn(load_uscc_live_links(db_path)
                               if slug == "us-indopacific" else [])
    # Executive-branch Treasury links are a distinct admitted source family.
    # No headline, article body, media or topic inference enters this view.
    from core.us_treasury_official_metadata import load_public_links as load_treasury_live_links
    treasury_links = not_withdrawn(load_treasury_live_links(db_path)
                                   if slug == "us-indopacific" else [])
    # BIS belongs to Commerce, not Treasury, USCC, PACOM or DVIDS.
    # Only the separately authenticated scheduled-run metadata table can
    # appear here; unauthenticated scratch receipts remain inaccessible.
    from core.us_bis_authenticated_metadata import load_public_links as load_bis_live_links
    bis_links = (load_bis_live_links(db_path)
                 if slug == "us-indopacific" else [])
    bis_links = not_withdrawn(bis_links)
    # Only already-admitted database metadata, never archived bodies.
    from core.regional_official_link_render import load_admitted_links
    from core.daily_machine_records import load as load_daily_machine_records
    daily_machine_records = ([r for r in load_daily_machine_records(db_path)
                              if r["desk_id"] == slug]
                             if slug in ("philippines", "indonesia", "singapore", "japan",
                                              "us-indopacific") else [])
    # D3: admitted link-only parents still awaiting an explanation.
    daily_metadata_records = [r for r in machine_records
                              if r.get("metadata_only") and r["desk_id"] == slug]
    # Reuse the admitted corpus and its ordinary record rows. Private
    # captures and bibliographic references cannot enter this list.
    vietnam_records = (vietnam_published_rows(corpus)
                       if slug == "vietnam" else [])
    vietnam_explained = {r["vietnam"]["source_identity"]: r["record_path"]
                         for r in vietnam_records}
    regional_official_links = (
        load_admitted_links(db_path, slug)
        if slug in ("philippines", "indonesia", "vietnam", "japan") else [])
    japan_references = [{"source_url": r["canonical_official_url"],
        "source_identity": r["source_identity"],
        "neutral_label": r["label"], "source_name": r["publisher_label"],
        "published_date": r["publisher_posted_date"], "date_kind": r["date_kind"]}
        for r in regional_official_links if slug == "japan"]
    # Formal documents use the same public archive/search projection as
    # other official links. The subject is metadata, never a document body.
    document_references = [{"source_url": r["canonical_official_url"],
        "source_identity": r["source_identity"],
        "neutral_label": r["label"] + " · " + r["document"]["subject"]
            + " · " + r["issuer_label"] + " · " + r["document"]["signatory"]
            + " · " + " · ".join(r["topics"]),
        "published_date": r["publisher_posted_date"], "source_name": r["publisher_label"],
        "issuer_label": r["issuer_label"],
        "date_kind": "document issue date",
        "processing_note": "Bibliographic subject only; permitted machine explanations are separate published records."
        } for r in regional_official_links if r.get("document")]
    # A ministry link with neither a formal document nor a published Record is
    # still a published link: the desk's month pages list it, so the Archive does.
    vietnam_references = [{"source_url": r["canonical_official_url"],
        "source_identity": r["source_identity"],
        "neutral_label": r["label"], "source_name": r["publisher_label"],
        "published_date": r["publisher_posted_date"]}
        for r in regional_official_links if slug == "vietnam"
        and not r.get("document") and r["source_identity"] not in vietnam_explained]
    # Reuse the exact public results that render this build's desk pages.
    groups = [
        (japan_references, slug, "Japan MOD news RSS", "Japan Ministry of Defense"),
        (document_references, slug, None, None),
        (vietnam_references, slug, "Vietnam Ministry of Public Security", "Vietnam Ministry of Public Security"),
        (references, slug, None, None),
        (indonesia_official_links, slug, "Kemhan Berita", "Kementerian Pertahanan Republik Indonesia"),
        (indonesia_press_links, slug, "Kemhan Siaran Pers", "Kementerian Pertahanan Republik Indonesia"),
        (us_pacom_links, slug, "U.S. Pacific Command official site", "U.S. Pacific Command"),
        (uscc_links, slug, "USCC press releases", "U.S.-China Economic and Security Review Commission"),
        (treasury_links, slug, "Treasury press releases", "U.S. Department of the Treasury"),
        (bis_links, slug, "BIS press releases", "U.S. Department of Commerce · Bureau of Industry and Security"),
    ]
    # Where each admitted link has its own IPR Record, and whether that Record
    # holds an explanation yet.
    link_records = {r["source_identity"]: r for r in machine_records
                    if r["desk_id"] == slug}
    return {
        "references": references,
        "link_records": link_records,
        "indonesia_official_links": indonesia_official_links,
        "indonesia_press_links": indonesia_press_links,
        "us_pacom_links": us_pacom_links,
        "uscc_links": uscc_links,
        "treasury_links": treasury_links,
        "bis_links": bis_links,
        "daily_machine_records": daily_machine_records,
        "daily_metadata_records": daily_metadata_records,
        "vietnam_records": vietnam_records,
        "vietnam_explained": vietnam_explained,
        "vietnam_references": vietnam_references,
        "regional_official_links": regional_official_links,
    }, groups


#: How a desk's leading item is marked when it is not an archive record: on its
#: row, and as a heading. Only these kinds may lead; no other has a mark.
FRONT_KIND_LABELS = {
    "machine_explanation": ("Machine explanation, not human-reviewed",
                            "Newest machine explanation"),
    "preserved_original": ("Licensed original text", "Newest licensed original text"),
}


def published_links(desk_rows, machine_records, ministry_links) -> dict:
    """slug -> the official links published from one source, where it has any.

    Counted from the rows its desk page and month pages list. `explained` is
    how many have a machine explanation; `shared_with` names the source whose
    links are the same releases, so a reader does not add the two together.
    `undated` counts links with no stored date: they never set the range.
    """
    rows = defaultdict(list)
    for desk, name, slug in (
            ("us-indopacific", "treasury_links", "us_treasury_press_official_metadata"),
            ("us-indopacific", "uscc_links", "uscc_press_official_metadata")):
        rows[slug] = [(r["published_date"], False) for r in desk_rows.get(desk, {}).get(name, [])]
    rows["jp_mod_news_ja"] = [(r["publisher_posted_date"], False) for r in
                              desk_rows.get("japan", {}).get("regional_official_links", [])]
    rows["kr_policy_mnd_releases"] = [
        (r["published_date"], False) for r in ministry_links]
    vietnam = desk_rows.get("vietnam", {})
    for r in vietnam.get("regional_official_links", []):
        slug = ("vn_vpcp_official_documents_vi" if r.get("document")
                else "vn_mps_foreign_affairs_vi")
        rows[slug].append((r["publisher_posted_date"],
                           r["source_identity"] in vietnam["vietnam_explained"]))
    for r in machine_records:
        rows[r["source_family"]].append((r["published_date"], not r.get("metadata_only")))
    return {slug: {"count": len(found), "explained": sum(e for _, e in found),
                   "first": min(d for d, _ in found if d),
                   "last": max(d for d, _ in found if d),
                   "undated": sum(not d for d, _ in found),
                   "shared_with": ("uscc_press_official_metadata"
                                   if slug == "us_uscc_press_en" else None)}
            for slug, found in rows.items() if found}


def stored_results(db_path) -> dict:
    """source slug -> its recorded (status, run start) pairs, oldest first."""
    history = defaultdict(list)
    with _read_only(str(db_path)) as con:
        for slug, status, started in con.execute(
                "SELECT s.source_slug, s.status, r.started_at FROM source_run_results s "
                "JOIN scrape_runs r ON r.id = s.scrape_run_id ORDER BY r.id"):
            history[slug].append((status, started))
    return dict(history)


def publisher_refusals(history, source_views) -> dict:
    """desk slug -> its sources whose recorded results end in a refusal."""
    found = defaultdict(list)
    for source in source_views:
        refusal = current_refusal(history.get(source.slug, ()))
        if refusal:
            found[source.desk_slug].append(
                dict(refusal, slug=source.slug, name=source.institution))
    return dict(found)


def unlisted_publishers(db_path, desk_rows, korea_links) -> list:
    """Publishers whose links are published but that no declared source names."""
    found = []
    bis = desk_rows.get("us-indopacific", {}).get("bis_links", [])
    if bis:
        with _read_only(str(db_path)) as con:
            seen = con.execute("SELECT MAX(observed_on_utc) FROM "
                               "bis_authenticated_official_observations").fetchone()[0]
        found.append({"desk": "us-indopacific", "key": "bis",
                      "count": len(bis), "last": max(r["published_date"] for r in bis),
                      "listing": seen[:10] if seen else None})
    dapa = [r for r in korea_links if r["source_identity"].startswith(KOREA_DAPA_PREFIX)]
    if dapa:
        found.append({"desk": "korea", "key": "dapa", "count": len(dapa),
                      "last": max(r["published_date"] for r in dapa)})
    return found


def korea_ministry_links(fixed, collected) -> list:
    """Every ministry release the Korea desk links, once each.

    `fixed` are the desk's two historical lists. One of their releases is held
    out of the database, so the collected rows alone are one short.
    """
    listed = {r["source_identity"] for r in fixed}
    return list(fixed) + [r for r in collected if r["source_identity"] not in listed
                          and not r["source_identity"].startswith(KOREA_DAPA_PREFIX)]


#: A shorter wait for the next Korean text is ordinary and is not remarked on.
KOREA_TEXT_QUIET_DAYS = 3


def korea_text_gap(ministry_links, originals, last_run, historical=(), linked_at=None) -> dict:
    """Linked ministry releases, and how many have no Korean text published.

    `held` are those whose own row on the desk already gives the reason, and
    `uncaptured` those linked although IPR could not capture their text.
    `historical` counts the rest that are in the desk's fixed historical lists
    (`historical` identities), which the standing text writer excludes by
    design (scripts/admit_korea_standing_original_texts.py `baseline`).
    `waiting` counts the others linked (`linked_at`, identity to admission
    time) after the newest text was released. Each standing run confirms the
    official licence terms before it adds a text, so a text for these can come
    only from a later run whose check succeeds. A release linked earlier was
    passed over by a run that added texts, for a reason the page does not
    hold, so it is in none of these counts. Link time only approximates entry
    to private custody: a waiting release may already have been a candidate
    and been deferred by the four-per-run cap. If a run ever passes the check
    yet holds every candidate, this count would overstate; the run receipt
    does not reach the renderer to tell.
    `added` is the day the newest text was added, set only when texts are owed
    and that day is several days before the latest daily run (`last_run`).
    """
    from datetime import date
    if not ministry_links:
        return None
    shown = {r["source_identity"] for r in originals}
    missing = [r for r in ministry_links if r["source_identity"] not in shown]
    released = max((r["released_at_utc"] for r in originals), default=None)
    added = released[:10] if released else None
    if not (missing and added and last_run and
            (date.fromisoformat(last_run) - date.fromisoformat(added)).days
            > KOREA_TEXT_QUIET_DAYS):
        added = None
    fixed, linked_at = set(historical), linked_at or {}
    held = [r for r in missing if r.get("editorial_hold")]
    uncaptured = [r for r in missing
                  if r.get("text_not_captured") and not r.get("editorial_hold")]
    rest = [r for r in missing
            if not r.get("editorial_hold") and not r.get("text_not_captured")]
    old = [r for r in rest if r["source_identity"] in fixed]
    waiting = [r for r in rest if r["source_identity"] not in fixed
               and linked_at.get(r["source_identity"])
               and (released is None or linked_at[r["source_identity"]] > released)]
    return {"linked": len(ministry_links), "missing": len(missing),
            "held": len(held), "uncaptured": len(uncaptured), "historical": len(old),
            "waiting": len(waiting), "added": added,
            "newest": max((r["publisher_posted_date"] for r in originals), default=None)}


def us_link_counts(rows, archive_links) -> dict:
    """The US desk's two link totals and what makes them differ."""
    collected = rows["uscc_links"] + rows["treasury_links"] + rows["bis_links"]
    if not collected:
        return None
    explained = {r["source_identity"] for r in rows["daily_machine_records"]}
    return {"archive": archive_links, "collected": len(collected),
            "fixed": len(rows["us_pacom_links"]),
            "explained": sum(r["source_identity"] in explained for r in collected)}


def desk_reading(desks, collection, cited_records):
    """Related reading is navigation, never a source assignment or an approval.

    Resolve editorial selections against the public collection before review
    drafts are added. Only link to citation pages that this build actually
    admits, with exact publisher hosts and a citation by a selected Brief.
    """
    reading = {}
    for desk in desks:
        research = desk.research or {}
        selected = set(research.get("related_briefs", []))
        if not selected:
            continue
        briefs = [b for b in collection.briefs if b["slug"] in selected
                  and b.get("source_linked") and not b.get("synthetic")
                  and not b.get("is_review")]
        if not briefs:
            continue
        slugs = {b["slug"] for b in briefs}
        hosts = set(research.get("citation_hosts", []))
        citations = [r for r in cited_records
                     if r["independence"] == "official"
                     and urlsplit(r["url"]).hostname in hosts
                     and any(c["slug"] in slugs for c in r["cited_in"])]
        reading[desk.slug] = {"briefs": briefs, "citations": citations}
    return reading


def desk_front_rows(desks, desk_newest, corpus, machine_records=()):
    """Each publishing desk's newest material, in registry order; and the
    desks with nothing published.

    A desk leads with the newest item that has words to read: an archive
    record (the first row of its own desk page, unless that page lists a
    selection and a newer record is held), a machine explanation or a
    licensed original. When an official link is newer than that, the link is
    given as well, so a desk is never shown as older than what it holds.

    Deterministic: the newest date of each component in the Archive
    projection. Nothing is chosen for interest or importance.
    """
    vietnam = vietnam_published_rows(corpus)
    latest = {r["desk_id"]: r for r in reversed(corpus) if r.get("desk_id")}
    summaries = {r["record_path"]: r.get("summary") for r in machine_records}
    selected = {r["record_path"] for r in machine_records
                if r.get("source_family") in SELECTED_POINTS_FAMILIES}
    front, empty = [], []
    for desk in desks:
        if not desk.published_total:
            empty.append(desk)
            continue
        record = None
        if desk.record_count:
            if desk.slug == "vietnam" and vietnam:
                record = vietnam[0]
            else:
                rows = desk_newest.get(desk.slug) or []
                record = latest.get(desk.slug)
                # China's rows are a selection. One leads only while nothing
                # newer is held, so the desk is never shown as older than it is.
                if rows and not (record and record["published_date"]
                                 > rows[0]["published_date"]):
                    record = rows[0]
        newest = desk.availability.newest
        lead = max((newest[kind] for kind in FRONT_KIND_LABELS
                    if kind in newest), key=lambda r: (r["date"], r["id"]), default=None)
        item = None
        if lead and (record is None or lead["date"] > record["published_date"]):
            record = None
            route = front_route(lead)
            item = {
                "date": lead["date"], "route": route,
                "kind_label": FRONT_KIND_LABELS[lead["record_type"]][0],
                "kind_heading": FRONT_KIND_LABELS[lead["record_type"]][1],
                "title": (lead["title"] or lead["original_title"]
                          or "Original text of release " + lead["id"].rsplit(":", 1)[-1]),
                "issuer": lead["issuer"] or lead["source"],
                "summary_lead": summary_lead(summaries.get(route)),
                "selected_points": route in selected}
        shown = record["published_date"] if record else item["date"] if item else ""
        link = newest.get("official_link")
        front.append({
            "desk": desk, "record": record, "item": item,
            "link": {"date": link["date"], "route": front_route(link),
                     "issuer": link["issuer"] or link["source"]}
                    if link and link["date"] > shown else None})
    return {"rows": front, "empty": empty}


def front_route(record):
    """The projection record's page here, or the official page it links to."""
    if record["ipr_url"]:
        return record["ipr_url"].removeprefix(LIVE_BASE.rstrip("/") + "/")
    return record["source_url"]


#: The home opening's photograph (founder direction, 16 November): one stable
#: homepage asset, never the latest Brief's cover. The U.S. Navy photograph of
#: the Ronald Reagan Carrier Strike Group with Japan Maritime Self-Defense
#: Force ships that IPR's homepage carried before this redesign. Its manifest
#: entry is the rights anchor (public domain, 17 U.S.C. section 105, read from
#: the Commons file page), routed to `home`.
HOME_PHOTO_ID = "reagan-jmsdf-2015"
#: The resized derivatives `scripts/build_frontend_assets.py` builds from that
#: source and records in DELIVERY.json, with both hashes.
HOME_PHOTO_DELIVERY = Path("site") / "assets" / "frontend" / "DELIVERY.json"
#: The only licence the home opening may carry: its credit, change note and
#: CSS overlay are written for a public-domain photograph.
HOME_PHOTO_LICENCES = frozenset({"Public domain"})


def home_hero(repo_root=None):
    """The home page's photograph and its credit record, or None.

    Fails closed to a plain navy opening unless every link of the chain
    holds: the manifest entry exists and is routed to the home page, the
    committed source file matches the manifest's SHA-256, and each served
    derivative matches the hash DELIVERY.json records for it, built from that
    same source. Nothing is fetched, generated or written here. It is
    illustrative context for the publication, never a picture of a record.
    """
    root = Path(repo_root or REPO_ROOT)
    manifest_path = root / "site" / "assets" / "editorial" / "manifest.json"
    delivery_path = root / HOME_PHOTO_DELIVERY
    if not manifest_path.is_file() or not delivery_path.is_file():
        return None
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = raw if isinstance(raw, list) else (
        raw.get("assets") or raw.get("images") or [])
    if isinstance(entries, dict):
        entries = list(entries.values())
    entry = next((e for e in entries if e.get("id") == HOME_PHOTO_ID), None)
    if not entry or "home" not in ((entry.get("match") or {}).get("routes") or []):
        return None
    # The credit beneath the photograph is read from this entry, and its
    # source link is labelled "Wikimedia Commons": without every field, a
    # public-domain basis and a Commons file page, the page would show a
    # photograph it cannot credit truthfully.
    if any(not (entry.get(k) or "").strip() for k in
           ("caption", "creator", "license", "license_url", "source_page")):
        return None
    if entry["license"] not in HOME_PHOTO_LICENCES:
        return None
    if not entry["source_page"].startswith("https://commons.wikimedia.org/wiki/File:"):
        return None
    source = root / "site" / "assets" / "editorial" / entry.get("file", "")
    if not source.is_file() or not entry.get("sha256") or (
            hashlib.sha256(source.read_bytes()).hexdigest() != entry["sha256"]):
        return None
    source_route = "site/assets/editorial/" + entry["file"]
    variants = []
    for image in json.loads(delivery_path.read_text(encoding="utf-8")).get("images", []):
        if image.get("source") != source_route or image.get("source_sha256") != entry["sha256"]:
            continue
        served = root / "site" / "assets" / "frontend" / image["file"]
        if not served.is_file() or hashlib.sha256(served.read_bytes()).hexdigest() != image.get("sha256"):
            return None
        variants.append({"route": "assets/frontend/" + image["file"],
                         "width": image["width"], "height": image["height"]})
    if not variants:
        return None
    variants.sort(key=lambda v: v["width"])
    fallback = next((v for v in variants if v["width"] >= 1600), variants[-1])
    return {
        "id": entry["id"],
        "variants": variants,
        "src": fallback,
        "alt": entry.get("alt", ""),
        "caption": entry.get("caption", ""),
        "creator": entry.get("creator", ""),
        "institution": entry.get("institution", ""),
        "license": entry.get("license", ""),
        "license_url": entry.get("license_url", ""),
        "source_page": entry.get("source_page", ""),
        "dod_id": entry.get("dod_id", ""),
    }


def desk_newest_rows(rows, limit=DESK_NEWEST_ROWS):
    """The first `limit` rows of each desk, in the order the rows arrive.

    A pure grouping of rows that are already rendered and ordered newest
    first: nothing is selected, ranked or derived here.
    """
    newest = {}
    for row in rows:
        desk_id = row.get("desk_id")
        if not desk_id:
            continue
        held = newest.setdefault(desk_id, [])
        if len(held) < limit:
            held.append(row)
    return newest


#: The homepage atmospheric visual. One asset, chosen by the manifest's own
#: `placement` field rather than by name here, so swapping it is a manifest
#: edit and not a code edit.
#:
#: The home page no longer renders it: contrast measurement found eleven
#: failing text cells where live type crossed the photograph, and the approved
#: direction removes the image rather than re-tuning type over it. The entry,
#: the asset, the derivative and the published `atmosphere.json` licence record
#: are all left exactly as they are — "do not render it" is not "delete it",
#: and the CC BY-SA chain has to remain intact wherever the asset is used.
ATMOSPHERE_PLACEMENT = "homepage-atmosphere"

#: Where the veil derivative is published, and therefore what `styles.css`
#: references. A fixed route, because the stylesheet cannot carry an inline
#: background — `tests/test_palette_and_accessibility.py` forbids
#: `style="...background..."` on any built page, and it is right to: an inline
#: paint is a colour nobody measured and nobody can retune.
ATMOSPHERE_ROUTE = "atmosphere/chengdu-j20-duo-paper.jpg"


def home_atmosphere(repo_root: Path):
    """
    The homepage veil image, with the provenance that makes it usable.

    Rights basis: the manifest records a CC BY-SA 2.0 photograph by emperornie
    via Wikimedia Commons, with the source page, the licence URL and the date
    it was fetched. The duotone derivative is a modified adaptation and stays
    under the same licence including ShareAlike, which is why the credit is
    rendered visibly rather than buried in a manifest — attribution is a
    licence condition, not a courtesy.

    Nothing is generated and nothing is sourced afresh: this returns the asset
    already in the repository or nothing at all. A missing file renders no
    veil rather than a broken frame.
    """
    manifest_path = repo_root / "site" / "assets" / "editorial" / "manifest.json"
    if not manifest_path.is_file():
        return None
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = raw if isinstance(raw, list) else (
        raw.get("assets") or raw.get("images") or [])
    if isinstance(entries, dict):
        entries = list(entries.values())
    entry = next((e for e in entries
                  if e.get("placement") == ATMOSPHERE_PLACEMENT), None)
    if not entry:
        return None

    # The duotone derivative, not the source photograph. The source is the
    # rights anchor; the derivative is what is shown, keyed to the paper.
    deriv = (repo_root / "site" / "assets" / "editorial" / "derivatives"
             / "chengdu-j20-duo-paper.jpg")
    if not deriv.is_file():
        return None
    return {
        "id": entry.get("id"),
        "source_file": deriv,
        "route": ATMOSPHERE_ROUTE,
        "sha256": hashlib.sha256(deriv.read_bytes()).hexdigest(),
        "bytes": deriv.stat().st_size,
        "alt": entry.get("alt", ""),
        "caption": entry.get("caption", ""),
        "credit": entry.get("credit", ""),
        "creator": entry.get("creator", ""),
        "license": entry.get("license", ""),
        "license_url": entry.get("license_url", ""),
        "source_page": entry.get("source_page", ""),
        "original_url": entry.get("original_url", ""),
        "downloaded_at": entry.get("downloaded_at", ""),
        "source_id": entry.get("source_id", ""),
        "subject": entry.get("subject", ""),
        # The designation alone, for the narrow-viewport plate. The manifest's
        # `subject` is "J-20 · CHENGDU AIRCRAFT"; a metadata line that already
        # carries creator, licence and repository does not also need the
        # manufacturer.
        "subject_short": (entry.get("subject", "").split("·")[0].strip()
                          or entry.get("subject", "")),
        "note": entry.get("note", ""),
    }


def extraction_bars(results) -> list:
    """
    Per-source extraction completeness for the Coverage bar chart.

    `usable_text is None` means the run did not measure it, which is different
    from measuring zero — the bar is omitted and the row says "not measured"
    rather than drawing an empty bar that would read as a total failure. A
    source that returned nothing draws no bar at all: there is no denominator,
    and a zero-width bar would assert a completeness of zero it cannot support.

    The percentage floors rather than rounds. 99.6% displayed as 100% would say
    every document carried text when one did not.
    """
    bars = []
    for r in results:
        if not r.extracted:
            continue
        if r.usable_text is None:
            bars.append({"slug": r.source_slug, "measured": False,
                         "usable": None, "extracted": r.extracted,
                         "percent": None, "partial": False})
            continue
        percent = int(r.usable_text * 100 // r.extracted)
        bars.append({"slug": r.source_slug, "measured": True,
                     "usable": r.usable_text, "extracted": r.extracted,
                     "percent": percent, "partial": r.usable_text < r.extracted})
    return bars


def source_contribution_bars(source_views, corpus_total: int) -> list:
    """Stored, deduplicated records credited to each production source.

    A source with no production count is absent rather than assigned zero.
    These proportions describe the stored corpus, never institutional output.
    The unrounded value sets bar length; the view model's one-decimal value is
    only the printed label.
    """
    if not corpus_total:
        return []
    return [
        {"source": source,
         "percent": round(source.record_count * 100 / corpus_total, 3),
         "label": ("<0.1%" if source.record_count * 100 / corpus_total < 0.1
                   else "%.1f%%" % (source.record_count * 100 / corpus_total))}
        for source in sorted(
            (s for s in source_views if s.record_count is not None and
             s.record_count > 0),
            key=lambda s: (-s.record_count, s.slug))
    ]


def public_desk_limits(desk, source_views) -> list:
    """Do not publish a registry limitation disproved by this snapshot.

    The China registry carries a historical unimplemented-source note. The
    registry is left intact here; the public page omits that exact note once
    every configured source has demonstrably contributed a stored record.
    Per-run source outcomes remain available on Coverage.
    """
    configured = [s for s in source_views if s.desk_slug == desk.slug]
    all_contributed = (len(configured) == desk.configured_source_count and
                       all(s.record_count is not None and s.record_count > 0
                           for s in configured))
    stale_note = ("Not every Chinese official publication surface is "
                  "implemented. One configured source has no working "
                  "collector and is reported as such on every run rather "
                  "than hidden.")
    return [limit for limit in desk.limits
            if not (all_contributed and limit == stale_note)]


def run_status_summary(latest_run, run_results, collecting_desks,
                       unmapped_executed=0):
    """
    The four states the status strip must keep apart (revision brief §3):
    collectors executed, execution failures, unimplemented adapters, and desks
    that actually collected.

    PROVENANCE — the values do NOT all come from one place, and the earlier
    docstring was wrong to imply they did:

      * run id and run date        -> `scrape_runs`
      * executed / failed /
        unimplemented / disabled   -> `source_run_results` for that run
      * collecting desk count      -> `sources.desk_id` joined to the executed
                                      rows of that run. It is a persisted
                                      relationship, NOT the desk registry,
                                      and NOT a count of sources.

    No configured-source total is exposed as a collector denominator. When a
    configured source has no adapter, "N of M collectors" would assert that M
    collectors exist, which is false in this project's own vocabulary
    (`not_implemented` = "no working collector"). The denominator stays absent
    even when every source does have a collector, because the reason it was
    removed is about what the sentence claims, not about the current count.
    (As of run 141, 2026-09-17, all five configured sources execute: the
    Xinhua stub was implemented and `unimplemented` is now 0.)

    Returns None when there is no run, so the strip renders nothing rather than
    a zero that would read as "all clear". `desks` is None — and omitted by the
    template — when any executed source cannot be mapped to a desk from stored
    data, because a partial count would understate coverage silently.
    """
    if not latest_run or not run_results:
        return None

    not_run = ("not_implemented", "skipped_disabled")
    executed = [r for r in run_results if r["status"] not in not_run]
    failures = [r for r in executed if r["is_failure"]]
    unimplemented = [r for r in run_results if r["status"] == "not_implemented"]
    disabled = [r for r in run_results if r["status"] == "skipped_disabled"]

    return {
        "run_id": latest_run["id"],
        # The run's own date, not a wall clock — determinism, and the corpus
        # date is the honest thing to show anyway.
        "run_date": (latest_run["started_at"] or "")[:10] or None,
        "executed": len(executed),
        "failed": len(failures),
        "unimplemented": len(unimplemented),
        "disabled": len(disabled),
        "desks": None if unmapped_executed else len(collecting_desks),
        "desks_unmapped": unmapped_executed,
    }


def collection_gaps(run_days, min_gap=2):
    """
    Consecutive calendar days with no scrape run.

    Published rather than smoothed over. The 2026-07-17→24 outage is the single
    most credibility-relevant fact about this corpus and it has never appeared
    on a public surface (PROJECT_STATE.md, Known issues).
    """
    from datetime import date, timedelta
    days = sorted({d for d in run_days if d})
    gaps = []
    for a, b in zip(days, days[1:]):
        try:
            da = date.fromisoformat(a)
            db = date.fromisoformat(b)
        except ValueError:
            continue
        missing = (db - da).days - 1
        if missing >= min_gap:
            gaps.append({
                "from": (da + timedelta(days=1)).isoformat(),
                "to": (db - timedelta(days=1)).isoformat(),
                "days": missing,
            })
    return gaps


def held_back_rows(readings, corpus, links_only=(), gaps=()) -> list:
    """How many releases are held back or stuck, by source. Numbers only.

    A signer's count covers releases with no machine explanation published; the
    public data does not carry the reason. Korea's come from its own ledger,
    where the Korean original is published and only the English is held; a release
    too long to translate was never attempted, so it is a row of its own.
    `links_only` is {slug: n} for a source whose collector reports no number:
    its releases published as a link with no explanation. `gaps` is {slug:
    not_retrieved()}: items a publisher's site blocks, so never collected.
    """
    rows = [{"slug": slug, "count": reading["held"], "kind": "release"}
            for slug, reading in readings.items() if reading["held"]]
    english, too_long = {}, Counter()
    for rec in corpus:
        if rec.get("korea_english_state") == "too_long":
            too_long[rec["source_slug"]] += 1
        elif rec.get("korea_english_state"):
            english.setdefault(rec["source_slug"], Counter())[rec["korea_english_status"]] += 1
    rows.extend({"slug": slug, "count": sum(states.values()), "kind": "english",
                 "states": [(label, states[label]) for label in ENGLISH_STATUS_LABELS.values()
                            if states[label]]}
                for slug, states in english.items())
    rows.extend({"slug": slug, "count": n, "kind": "too_long"}
                for slug, n in too_long.items())
    stuck = {}
    for rec in corpus:
        if rec["state"] in ("no_text", "stopped"):
            stuck.setdefault(rec["source_slug"], Counter())[rec["state"]] += 1
    rows.extend({"slug": slug, "count": sum(states.values()), "kind": "stuck",
                 "no_text": states["no_text"], "stopped": states["stopped"]}
                for slug, states in stuck.items())
    rows.extend({"slug": slug, "count": n, "kind": "link"}
                for slug, n in dict(links_only).items() if n)
    rows.extend({"slug": slug, "count": gap["blocked"], "kind": "blocked", "text": gap["text"]}
                for slug, gap in dict(gaps).items() if gap["blocked"])
    return sorted(rows, key=lambda row: (-row["count"], row["slug"]))


def missed_run_days(run_days) -> dict:
    """Every day the daily run is missing: longer gaps, and single days apart."""
    gaps = collection_gaps(run_days, min_gap=1)
    return {"spans": [g for g in gaps if g["days"] > 1],
            "singles": [g["from"] for g in gaps if g["days"] == 1]}


def missed_days_text(run_days) -> str:
    """The missed days in two sentences, from the list Coverage prints in full."""
    gaps = collection_gaps(run_days, min_gap=1)
    if not gaps:
        return ""
    days = sorted({d for d in run_days if d})
    missed = sum(g["days"] for g in gaps)
    longest = max(gaps, key=lambda g: g["days"])
    text = _counted(missed, "{} UTC day between %s and %s has no recorded daily run."
                    % (reader_date(days[0]), reader_date(days[-1])),
                    "{} UTC days between %s and %s have no recorded daily run."
                    % (reader_date(days[0]), reader_date(days[-1])))
    if longest["days"] > 1:
        text += " The longest gap is {} to {}, {} days.".format(
            reader_date(longest["from"]), reader_date(longest["to"]), longest["days"])
    return text


def china_gap_limit(corpus, run_days) -> list:
    """The China Desk's collection gaps as one limit, computed at every build."""
    from markupsafe import Markup
    text = missed_days_text(run_days)
    if not text:
        return []
    longest = max(collection_gaps(run_days, min_gap=1), key=lambda g: g["days"])
    if longest["days"] > 1 and not any(
            r["desk_id"] == "china" and longest["from"] <= r["published_date"] <= longest["to"]
            for r in corpus):
        text += " No China Desk record carries a date inside it."
    return [Markup('%s A later run may have recovered some of what was published then, '
                   'but not reliably all of it. '
                   '<a href="coverage.html#collection-gaps">See every missed day</a>.') % text]


#: Corpus Guide data dictionary. Reader-facing labels are primary; `stored` is
#: the database column, shown in monospace as a secondary aid. Every entry maps
#: to a real column, and a test proves it.
#:
#: `absent` prose carries counts that are INJECTED from a direct query
#: (`corpus_guide_stats`), never typed in. A field whose prose claims it is
#: never absent is checked against the corpus, so the claim cannot rot.
#:
#: Machine assessment deliberately shows NO stored column name. The column is
#: called `is_significant`, and "significant" is the one word the public label
#: may never use (DECISION_LOG 2026-07-10); printing the raw name on a reader
#: surface would reintroduce it as prose.
DICTIONARY_FIELDS = [
    {
        "label": "Record ID", "stored": "id", "origin": "Stored",
        "check": "id",
        "meaning": "The identifier of a stored record inside this snapshot.",
        "absent": "Never absent.",
        "limitation": "A locator inside this snapshot, not a permanent public "
                      "identifier. Identifiers are not contiguous — the "
                      "highest is {max_id} across {total} records — so a range "
                      "of identifiers never describes the corpus.",
    },
    {
        "label": "Source-stated publication date", "stored": "published_date",
        "origin": "Stored", "check": "published_date",
        "meaning": "The publication date as the source itself stated it.",
        "absent": "Never absent.",
        "limitation": "Source-stated and collection-bounded. It records what "
                      "the source said, and it can only fall inside the window "
                      "collection actually reached. Nothing verifies it "
                      "against another authority.",
    },
    {
        "label": "Source outlet", "stored": "sources.display_name",
        "origin": "Stored", "check": "source_name",
        "meaning": "The outlet that published the item, taken from the "
                   "configured source that collected it.",
        "absent": "Never absent.",
        "limitation": "When matching copies from several outlets are "
                      "consolidated, one canonical source is assigned to the "
                      "stored record. Outlet totals count stored records "
                      "assigned to a source, not publication volume.",
    },
    {
        "label": "Publishing institution", "stored": "institutions.display_name",
        "origin": "Stored", "check": "institution",
        "meaning": "The institution behind the outlet.",
        "absent": "Never absent in this snapshot. A source configured without "
                  "an institution would leave it empty.",
        "limitation": "The corpus is heavily concentrated: {top_institution} "
                      "accounts for {top_institution_count} of {total} records "
                      "({top_institution_pct}%). Institution totals describe "
                      "this collection, not the wider field.",
    },
    {
        "label": "Original language", "stored": "sources.language_tag",
        "origin": "Stored", "check": "language_tag",
        "meaning": "The language of the original item. It is an attribute of "
                   "the source, inherited by every record collected from it.",
        "absent": "Never absent.",
        "limitation": "Inherited from the configured source and never detected "
                      "on the record itself. A source that published in a "
                      "second language would still report its configured one.",
    },
    {
        "label": "Original title", "stored": "title_original",
        "origin": "Stored", "check": "title_original",
        "meaning": "The item's title as published, stored as captured.",
        "absent": "Withheld for {withheld_original_titles} records under their "
                  "source-use decisions. Other absent titles are missing "
                  "capture data, not permission to substitute an English headline.",
        "limitation": "Held as captured and never edited, translated in place, "
                      "or normalized. It is the authoritative title for this "
                      "record.",
    },
    {
        "label": "Stored source text", "stored": "text_original",
        "origin": "Stored", "check": "text_original",
        "meaning": "Body text captured from the source page.",
        "absent": "Empty in {empty_text} records. Withheld from these pages in "
                  "{withheld_text} others, under a source-use decision or the "
                  "publisher's notice.",
        "limitation": "Extraction can omit material or pull in unrelated page "
                      "furniture, so no capture is a facsimile. An empty "
                      "capture is a stored defect, not evidence that the page "
                      "carried nothing.",
    },
    {
        "label": "Machine-translated English title", "stored": "title_english",
        "origin": "Stored", "check": "title_english",
        "meaning": "A model's English rendering of the original title.",
        "absent": "Absent for {no_english} records.",
        "limitation": "Unreviewed machine output. No human has checked it "
                      "against the original title.",
    },
    {
        "label": "Machine summary", "stored": "summary_english",
        "origin": "Stored", "check": "summary_english",
        "meaning": "A model's summary of the stored source text.",
        "absent": "Absent for {no_summary} records.",
        "limitation": "Unreviewed machine output, and a reading of what was "
                      "published rather than a verification of it.",
    },
    {
        "label": "Processing state",
        "stored": "passed_relevance, analyzed_at", "origin": "Derived",
        "check": None,
        "meaning": "How far a record traveled through screening and analysis. "
                   "Every record is in exactly one of the states above.",
        "absent": "Never absent; it is computed for every record.",
        "limitation": "Processing has several states, not two. Reading the corpus "
                      "as analyzed-or-not merges records that were screened "
                      "and set aside with records never screened at all.",
    },
    {
        "label": "Machine assessment", "stored": None, "origin": "Stored",
        "check": None,
        "meaning": "A software triage cue marking a record for closer review.",
        "absent": "Shown only for records in the Analyzed state.",
        "limitation": "Meaningful only inside the Analyzed state. The stored "
                      "column defaults to a negative value, so a negative "
                      "reading cannot tell an assessed record from one that "
                      "was never assessed — and must never be read as evidence "
                      "that an unscreened record was assessed and cleared.",
    },
    {
        "label": "Analysis model", "stored": "model_id", "origin": "Stored",
        "check": "model_id",
        "meaning": "The model that produced the English title and summary.",
        "absent": "Absent for {no_model} records.",
        "limitation": "Names the model only. It does not record the model's "
                      "configuration or how it behaved on this record.",
    },
    {
        "label": "Prompt version", "stored": "prompt_version",
        "origin": "Stored", "check": "prompt_version",
        "meaning": "The analysis prompt in force when the record was analyzed.",
        "absent": "Absent for {prompt_version_missing} of the {analyzed} "
                  "analyzed records.",
        "limitation": "Where it is absent, the exact prompt behind that "
                      "record's English output cannot be established "
                      "afterward.",
    },
    {
        "label": "Capture fingerprint", "stored": "content_hash",
        "origin": "Stored", "check": "content_hash",
        "meaning": "A hash taken once, at capture, over the stored original "
                   "title and text.",
        "absent": "Never absent.",
        "limitation": "A capture-time fingerprint that is never recomputed. It "
                      "records what arrived; it is not a continuing integrity "
                      "guarantee, and a later correction to the stored text "
                      "would leave it stale.",
    },
    {
        "label": "Collection run", "stored": "scrape_run_id",
        "origin": "Stored", "check": "scrape_run_id",
        "meaning": "The pipeline run that stored the record, for records "
                   "the daily pipeline collected.",
        "absent": "Absent for {without_run} records: {promoted_without_run} "
                  "Singapore records arrived through a governed promotion from trial collection; "
                  "{private_handoff_without_run} Vietnam records arrived through "
                  "an authenticated private handoff; {other_without_run} other "
                  "records have no run association.",
        "limitation": "{source_history} A run identifier alone does not "
                      "establish which sources were reached or which dates "
                      "were sought. A record with no run association was "
                      "not necessarily uncollected — its provenance may "
                      "instead be a promotion ledger entry, documented at the "
                      "record's own source, or authenticated private-handoff "
                      "provenance shown on the record page.",
    },
    {
        "label": "Collection timestamp", "stored": "scraped_at",
        "origin": "Stored", "check": "scraped_at",
        "meaning": "When the pipeline stored the record.",
        "absent": "Never absent.",
        "limitation": "A pipeline collection timestamp in UTC — not a reader "
                      "access date and not a publication time. Publication "
                      "dates are stated on the source's own calendar, so the "
                      "two do not align.",
    },
    {
        "label": "Original URL", "stored": "url", "origin": "Stored",
        "check": "url",
        "meaning": "The address the item was collected from.",
        "absent": "Never absent.",
        "limitation": "Recorded as collected. Whether it still resolves is not "
                      "checked when this page is built.",
    },
]


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def english_output_sets(corpus: list) -> dict:
    """The three machine-output fields, derived separately and then compared.

    Reporting one number for all three is only honest when the three are the
    same SET — not merely the same size. Three fields can each be empty on 2,140
    records while disagreeing about which 2,140, and a single count would hide
    that completely. Each is derived on its own here; `identical` is what earns
    the combined sentence, and when it is false the guide states three separate
    counts instead.

    The fourth set is the records outside the Analyzed state, because the claim
    the guide actually wants to make is that machine output tracks the
    processing state rather than appearing at random.
    """
    empty_title = {r["id"] for r in corpus if _blank(r.get("title_english"))}
    empty_summary = {r["id"] for r in corpus
                     if _blank(r.get("summary_english"))}
    empty_model = {r["id"] for r in corpus if _blank(r.get("model_id"))}
    non_analyzed = {r["id"] for r in corpus if r["state"] != "analyzed"}
    return {
        "empty_title": empty_title,
        "empty_summary": empty_summary,
        "empty_model": empty_model,
        "non_analyzed": non_analyzed,
        "identical": (empty_title == empty_summary == empty_model
                      == non_analyzed),
    }


def corpus_guide_stats(corpus: list, run_days: list, removals=(),
                       source_results=None) -> dict:
    """Every number the Corpus Guide and its changelog display.

    Derived here from the loaded corpus so that no figure is ever typed into
    prose. The changelog is editorial in its wording and arithmetical in its
    numbers: the sentences are written by hand, the counts are not.
    """
    def shown(record):
        return not _blank(record.get("text_original")) and not source_text_withheld(record)

    states = Counter(r["state"] for r in corpus)
    english_unfinished = sum(n for code, n in states.items()
                             if code.startswith("english_"))
    analyzed = [r for r in corpus if r["state"] == "analyzed"]
    institutions = Counter(r["institution"] for r in corpus
                           if r.get("institution"))
    top_institution, top_count = (institutions.most_common(1)[0]
                                  if institutions else ("—", 0))
    gaps = collection_gaps(run_days)
    total = len(corpus)
    english = english_output_sets(corpus)
    # China Desk records carrying a source-stated publication date inside the
    # recorded interruption. The changelog claims China Desk material from
    # that window is absent — that outage is a fact about China's own
    # pipeline, not a corpus-wide one — so this is scoped to China and is the
    # number that claim stands or falls on, measured rather than assumed.
    # Another desk with no pipeline-run history of its own — its corpus a
    # one-time governed promotion, not scrape_runs output — can hold
    # coincidentally-dated records in the same calendar window without that
    # bearing on China's claim at all.
    outage_records_china = sum(
        1 for r in corpus
        if r.get("desk_id") == "china"
        and OUTAGE_START <= r["published_date"] <= OUTAGE_END)
    return {
        "total": total,
        "max_id": max((r["id"] for r in corpus), default=0),
        "awaiting_screening": states.get("awaiting_screening", 0),
        "analysis_incomplete": states.get("analysis_incomplete", 0),
        "no_text": states.get("no_text", 0),
        "stopped": states.get("stopped", 0),
        "not_selected": states.get("not_selected", 0),
        "analyzed": len(analyzed),
        # Records that have not completed analysis and are not settled as
        # out of scope — the backlog, stated as its parts as well.
        "backlog": (states.get("awaiting_screening", 0)
                    + states.get("analysis_incomplete", 0)
                    + states.get("no_text", 0) + states.get("stopped", 0)
                    + english_unfinished),
        "english_unfinished": english_unfinished,
        # Three machine-output fields, each measured on its own. They are not
        # collapsed into one figure unless `english_sets_identical` proves the
        # three sets hold the same record ids.
        "no_english": len(english["empty_title"]),
        "no_summary": len(english["empty_summary"]),
        "no_model": len(english["empty_model"]),
        "non_analyzed": len(english["non_analyzed"]),
        "english_sets_identical": english["identical"],
        "outage_records_china": outage_records_china,
        "without_run": sum(1 for r in corpus if r.get("scrape_run_id") is None),
        "promoted_without_run": sum(
            1 for r in corpus if r.get("scrape_run_id") is None
            and r.get("desk_id") == "singapore"),
        "private_handoff_without_run": sum(
            1 for r in corpus if r.get("scrape_run_id") is None and r.get("vietnam")),
        "other_without_run": sum(
            1 for r in corpus if r.get("scrape_run_id") is None
            and r.get("desk_id") != "singapore" and not r.get("vietnam")),
        "withheld_original_titles": sum(map(original_title_withheld, corpus)),
        "withheld_text": sum(map(source_text_withheld, corpus)),
        # A Korean release links to its original, which has a page of its own.
        "text_on_page": sum(1 for r in corpus if shown(r) and not r.get("korea_identity")),
        "text_on_linked_page": sum(1 for r in corpus if shown(r) and r.get("korea_identity")),
        # A body withheld from the public site is held, not an empty capture.
        "empty_text": sum(1 for r in corpus if _blank(r.get("text_original"))
                          and not source_text_withheld(r)),
        "prompt_version_missing": sum(1 for r in analyzed
                                      if _blank(r.get("prompt_version"))),
        "top_institution": top_institution,
        "top_institution_count": top_count,
        "top_institution_pct": round(100.0 * top_count / total, 1) if total
                               else 0.0,
        "institutions": len(institutions),
        "outlets": len({r["source_name"] for r in corpus}),
        # The one governed interruption, read from the run record rather than
        # restated. `None` if it ever stops being derivable, so the changelog
        # cannot keep asserting an outage the data no longer shows.
        "outage": gaps[0] if gaps else None,
        "missed_days_text": missed_days_text(run_days),
        "missed_days": sum(g["days"] for g in collection_gaps(run_days, min_gap=1)),
        "removals": list(removals),
        "source_results_since": (source_results or {}).get("since"),
        "target_dates_since": (source_results or {}).get("targets_since"),
        "first_date": min((r["published_date"] for r in corpus), default=None),
        "last_date": max((r["published_date"] for r in corpus), default=None),
    }


def _display_stats(stats: dict) -> dict:
    """`stats` with integers rendered as reader-facing figures.

    Prose needs "3,250"; tests need 3250. Keeping the raw dict authoritative and
    formatting only at the point of substitution means a test can recompute
    every displayed number from the corpus without parsing separators back out.
    Identifiers are not counts, so `max_id` keeps its bare form.
    """
    out = {}
    for key, value in stats.items():
        if isinstance(value, int) and key != "max_id":
            out[key] = "{:,}".format(value)
        else:
            out[key] = value
    return out


def source_history_text(stats: dict) -> str:
    """What the stored runs say about each source, and since when."""
    since, targets = stats["source_results_since"], stats["target_dates_since"]
    if not since:
        return ("Run history preserves no target publication date and no "
                "per-source result.")
    text = ("Per-source results are kept for runs since %s. Earlier runs kept none."
            % reader_date(since))
    if targets:
        return text + (" Since %s some results also name the day the collection was for."
                       % reader_date(targets))
    return text + " No result names the day the collection was for."


def dictionary_rows(stats: dict) -> list:
    """The dictionary with its counts filled in from the stats."""
    display = _display_stats(stats)
    display["source_history"] = source_history_text(stats)
    rows = []
    for field in DICTIONARY_FIELDS:
        rows.append(dict(field,
                         absent=field["absent"].format(**display),
                         limitation=field["limitation"].format(**display)))
    return rows


#: What is missing from the current snapshot, stated at the head of the
#: changelog section. MANUALLY EDITORIAL in its wording. It carries the current
#: snapshot's date, so it is not a changelog entry: an entry keeps the day of
#: the change it records (`changelog_entries`).
#:
#: Limitations lead. Growth is subordinate, because a first entry that opened
#: with "3,250 records" would advertise size before disclosing what is missing
#: from it. Counts are injected from `corpus_guide_stats`; the sentences are
#: not generated.
def snapshot_limits(stats: dict) -> list:
    identical = stats["english_sets_identical"]
    outage_records_china = stats["outage_records_china"]
    since, missed_days = stats["source_results_since"], stats["missed_days"]
    stats = _display_stats(stats)
    outage = stats["outage"]
    run_records = "Run records preserve"
    if since and outage and outage["to"] < since:
        run_records = "Runs before %s preserve" % reader_date(since)
    if not outage:
        interruption = ("No collection interruption is derivable from the "
                        "stored run record.")
    else:
        window = {"from": outage["from"], "to": outage["to"]}
        # The outage is a fact about China Desk's own pipeline, not a
        # corpus-wide one, so the claim names China Desk explicitly rather
        # than "this snapshot" — a desk with no pipeline-run history of its
        # own can hold coincidentally-dated records in the same window
        # without that bearing on this claim. The absence claim is measured,
        # not assumed: if the window ever holds China Desk records, saying
        # they are absent would be false, so the sentence reports what is
        # actually there instead.
        interruption = (
            "No China Desk pipeline run is recorded on the UTC dates {from} "
            "through {to}, and no China Desk record in this snapshot "
            "carries a source-stated publication date inside that window."
            .format(**window)
            if outage_records_china == 0 else
            "No China Desk pipeline run is recorded on the UTC dates {from} "
            "through {to}. This snapshot nonetheless holds {n} China Desk "
            "records with source-stated publication dates inside that "
            "window, collected outside it."
            .format(n="{:,}".format(outage_records_china), **window))
        if missed_days > outage["days"]:
            interruption += " Coverage lists the other missed days too."

    # One number covers three fields only when the three hold the same record
    # ids. Otherwise each is stated separately rather than averaged into a
    # claim none of them supports.
    if identical:
        english = ("{no_english} of {total} records hold no machine-translated "
                   "title. The same records — the same identifiers, not merely "
                   "the same total — also hold no machine summary and no "
                   "analysis-model record, and they are exactly the records "
                   "outside the Analyzed state. English coverage is a property "
                   "of the analyzed subset, not of the corpus.".format(**stats))
    else:
        english = ("Of {total} records, {no_english} hold no "
                   "machine-translated title, {no_summary} hold no machine "
                   "summary, and {no_model} hold no analysis-model record. "
                   "These are not the same records, so no single figure "
                   "describes English coverage.".format(**stats))
    return [
        ("A recorded collection interruption", interruption),
        ("The interruption cannot be quantified",
         "What those dates would have held is not recoverable from stored "
         "data. " + run_records + " no target publication date and no "
         "source-level outcome, so the volume missed can be neither "
         "reconstructed nor estimated. It is not counted, and its absence "
         "is not evidence that nothing was published."),
        ("A processing backlog",
         "{backlog} records have no completed analysis and are not in the "
         "state “Not selected for analysis”: {awaiting_screening} are awaiting "
         "screening, {analysis_incomplete} passed screening without a "
         "completed analysis, {no_text} have no captured text, processing "
         "has stopped for {stopped}, and {english_unfinished} are Korean releases "
         "with no English that has passed IPR's checks.".format(**stats)),
        ("Most records carry no English rendering", english),
        ("Some captures stored no source text",
         "{empty_text} records hold an empty body capture. The original "
         "URL remains recorded for each; the empty value is a stored "
         "capture defect, not evidence that the page was "
         "blank.".format(**stats)),
        ("Repeats across outlets are held once",
         "Matching copies from more than one outlet may be consolidated "
         "into one stored record with a canonical source. Per-outlet "
         "totals count records assigned to a source in this corpus, "
         "not how often that outlet published."),
        ("Snapshot and size",
         "This snapshot is dated {last_date} and holds {total} records "
         "from {outlets} outlets and {institutions} institutions, with "
         "source-stated publication dates from {first_date} "
         "onward.".format(**stats)),
    ]


#: The corpus changelog. MANUALLY EDITORIAL: written by hand, entry by entry.
#: It is not generated from git history and it is not collection-health
#: history — Coverage carries the operational result vocabulary and the current
#: run evidence, and this does not duplicate or summarize it.
#:
#: Each entry keeps the day of its change. Removals are read from the record of
#: them. The documented snapshot's day and scope are those of the guide as first
#: published (bbf2699423, 27 August 2026), and the duplicates are those that
#: 41ce58b71d removed, before removals had a record of their own.
def changelog_entries(stats: dict) -> list:
    """Dated changes to the corpus, newest first."""
    entries = [{
        "id": "entry-%s%s" % (r["date"], "-" + r["desk_id"] if r["desk_id"] else ""),
        "title": "Records removed",
        "date": r["date"],
        "summary": removal_text(r),
    } for r in stats["removals"]]
    entries.append({
        "id": "entry-2026-08-19",
        "title": "Initial documented snapshot",
        "date": "2026-08-26",
        "summary": "The first snapshot of this corpus to be documented for readers, "
                   "published on 27 August 2026. The entry described the July 2026 collection interruption, the "
                   "records not yet analyzed, those with no English text, the empty "
                   "captures and the repeats across outlets. It changed no record.",
    })
    entries.append({
        "id": "entry-2026-05-10",
        "title": "Duplicate copies removed",
        "date": "2026-05-10",
        "summary": "Six PLA Daily records were removed. Each had the same title as "
                   "another PLA Daily record, which was kept at the time. Three of the "
                   "six kept records were among those removed on 16 October 2026.",
    })
    return sorted(entries, key=lambda entry: entry["date"], reverse=True)


# ── Citations ────────────────────────────────────────────────────────────────
#
# Three surfaces, all snapshot-scoped. A citation is the one place where a
# wrong value is copied out of the prototype and into someone else's work, so
# every input is a stored or governed value and an absent one stops the build.
#
# The record id is a locator INSIDE the declared snapshot. It is never called a
# permanent identifier, a DOI, an accession number or a public permalink, and
# the private preview route never appears in a citation.

# Reader date and count formats live in core.reader_format (standard library
# only) so bare-Jinja contract tests use the same functions.
from core.reader_format import MONTHS, reader_date, count as reader_count  # noqa: E402,F401


def script_lang(text) -> str:
    """
    A `lang` value for a stored original name, read from its own characters.

    Institution names are stored in whatever script the institution uses, and
    not all of them are Chinese — some are English. Marking every one
    `zh` told a screen reader to read English with a Chinese voice. Kana means
    Japanese; Han without kana is taken as Simplified Chinese, the only Han
    script this corpus's desks declare; anything else gets no tag and inherits
    the page's English.
    """
    text = text or ""
    if any("\u3040" <= ch <= "\u30ff" for ch in text):
        return "ja"
    if any("\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf"
           for ch in text):
        return "zh-Hans"
    return ""


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
            "Saturday", "Sunday")


def weekday(iso: str) -> str:
    """`2026-09-26` -> `Saturday`, from the calendar, never from a locale."""
    from datetime import date
    year, month, day = (int(part) for part in iso.split("-"))
    return WEEKDAYS[date(year, month, day).weekday()]


class CitationDataMissing(SystemExit):
    """A value a citation requires is absent.

    The build stops. The alternative is a citation that silently substitutes
    another field — an English title standing in for an original, a slug for an
    outlet — which is the one failure mode a citation must not have.
    """


def _require(value, field: str, subject: str):
    if value is None or (isinstance(value, str) and not value.strip()):
        raise CitationDataMissing(
            "cannot build a citation for %s: %s is absent.\n"
            "No other field is substituted and nothing is invented. Fix the "
            "stored record, or exclude it deliberately." % (subject, field))
    return value


def corpus_citation(title: str, snapshot: dict, maintainer=MAINTAINER) -> str:
    """The corpus snapshot citation.

    Date and count come from the declared snapshot object, which
    `assert_snapshot` has already proved against the database. Reading the
    count from the corpus as well would create a second source of truth for a
    value that is governed in exactly one place.
    """
    return ("{title}. Records archive, snapshot of {date}. "
            "{records:,} records. {name}, {role}.").format(
                title=title, date=snapshot["date"],
                records=snapshot["expected_records"],
                name=maintainer["name"], role=maintainer["role"])


#: One note per processing state. A single blanket machine-output sentence
#: applied to all of them would assert machine output for records that have none,
#: and would claim a screening judgment for records never screened.
CITATION_PROCESSING_NOTES = {
    "analyzed":
        "The English title and summary held for this record are "
        "machine-generated and have not been reviewed by a human.",
    "not_selected":
        "This record was screened and not selected for analysis. No "
        "analysis summary was produced.",
    "awaiting_screening":
        "This record has not been machine-screened. No machine screening judgment has been "
        "made about it.",
    "analysis_incomplete":
        "This record passed relevance screening, but analysis did not "
        "complete. No completed analysis is claimed for it.",
    "no_text":
        "No readable source text was captured for this record, so it has not "
        "been analyzed.",
    "stopped":
        "Automatic processing has stopped for this record without a completed "
        "result. No completed analysis is claimed for it.",
    **{"english_" + code: "%s. %s" % (label, ENGLISH_WITHHELD_NOTE)
       for code, label in LEDGER_ENGLISH_LABELS.items()},
    "english_too_long": ENGLISH_STATUS_DEFINITIONS["too_long"],
}


def original_title_withheld(record: dict) -> bool:
    """A source-use decision keeps this record's original title off the site.

    The approved Vietnam lanes deliberately cannot reproduce it. That is NOT a
    missing capture and NOT permission to substitute the independent
    machine-written headline in a citation to the source.
    """
    if record.get("source_slug") == "sg_mindef_releases":
        return True
    vietnam = record.get("vietnam")
    return bool(
        _blank(record.get("title_original"))
        and record.get("source_slug") in ("vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi")
        and isinstance(vietnam, dict)
        and vietnam.get("source_family") == record.get("source_slug")
        and vietnam.get("canonical_official_url") == record.get("url")
        and vietnam.get("source_identity")
        and vietnam.get("rights_decision_sha256")
        and isinstance(vietnam.get("permissions"), dict)
        and vietnam["permissions"].get("public_title_display") is False)


def source_text_withheld(record: dict) -> bool:
    """The Record page says the text is not reproduced, not that none was captured.

    The branches of `record.html`, in one place for the counts.
    """
    return bool((record.get("vietnam") or {}).get("original_withheld")
                or record.get("china_text_withheld")
                or record.get("source_slug") == "sg_mindef_releases")


def record_citation(record: dict, title: str) -> dict:
    """Two separate claims, kept separate.

    "Source text" cites the item as its publisher issued it; "As held" cites
    the record as this corpus holds it. They rest on different evidence and are
    rendered as two blocks so neither can be mistaken for the other.

    The source-text block uses the ORIGINAL title, always. The machine
    translation is never substituted for it — that is the substitution this
    function exists to make impossible.
    """
    subject = "record %s" % record.get("id")
    original = record.get("title_original")
    vietnam = record.get("vietnam") or {}
    withheld_mindef_title = record.get("source_slug") == "sg_mindef_releases"
    if withheld_mindef_title:
        # The public row carries IPR's neutral label, which is not MINDEF's
        # headline and must never be quoted as the publisher's title.
        source_prefix = "Official source."
        source_title = "Original title withheld under the source-use decision."
    elif original_title_withheld(record):
        # Explicitly disclose the omission; still require real issuer, outlet,
        # source-stated date and official URL below. Never insert a fake title.
        document = (vietnam.get("qa") or {}).get("details",{}).get("VPCP_DOCUMENT",{}).get("bibliographic",{})
        source_prefix = ("Official document %s (issue date)." % document["document_number"]
                         if record.get("source_slug") == "vn_vpcp_official_documents_vi" and document.get("document_number") else "Official source.")
        source_title = "Original title withheld under the source-use decision."
    else:
        source_prefix = "Source text."
        source_title = '"{original}."'.format(
            original=_require(original, "original title", subject))
    return {
        "source_text":
            '{prefix} {institution}. {source_title} {outlet}, {date}. {url}.'.format(
                prefix=source_prefix, source_title=source_title,
                institution=_require(record.get("institution"),
                                     "publishing institution", subject),
                outlet=_require(record.get("source_name"), "source outlet",
                                subject),
                date=_require(record.get("published_date"),
                              "source-stated publication date", subject),
                url=_require(record.get("url"), "original URL", subject)),
        "as_held": as_held_citation(
            title, _require(record.get("id"), "record id", subject),
            record.get("scraped_at"),
            record.get("analyzed_at") if record.get("state") == "analyzed" else None),
        "note": ("Historical processing status only. This record's title, source text, "
                 "translation, summary and reasoning are not published."
                 if withheld_mindef_title else
                 processing_note(record, CITATION_PROCESSING_NOTES)),
    }


def edition_citation(edition: dict, maintainer=MAINTAINER) -> str:
    """A published artifact's citation.

    Author named, NO role title appended (DECISION_LOG 2026-08-16). The
    citation identifies who wrote the edition; it does not retroactively
    rewrite the role under which the edition was originally published, and the
    historical sidecars are not edited to match a newer role.
    """
    subject = "edition %s" % (edition.get("slug") or "unknown")
    return ('{author}. "{title}." The PLA Watch, No. {issue}, week ending '
            '{date}. {url}.').format(
                author=maintainer["name"],
                title=_require(edition.get("title"), "edition title", subject),
                issue=_require(edition.get("issue"), "issue number", subject),
                date=reader_date(_require(edition.get("date"),
                                          "week ending date", subject)),
                url=_require(edition.get("url"), "canonical URL", subject))


def _week_page_path(week: dict, page_no: int, page_total: int) -> str:
    """Page 1 keeps the week's plain path so links stay stable when a week
    later grows past the budget and gains further pages."""
    if page_no == 1:
        return week["path"]
    return "week-%s-%d.html" % (week["start"], page_no)


def _render_week_pages(week: dict, tmpl, ctx: dict, per_page: int):
    chunks = [week["records"][i:i + per_page]
              for i in range(0, len(week["records"]), per_page)] or [[]]
    total = len(chunks)
    pages = []
    for index, chunk in enumerate(chunks, start=1):
        path = _week_page_path(week, index, total)
        pages.append((path, tmpl.render(
            page="corpus.html", week=week, records=chunk,
            page_count=len(chunk), paginated=total > 1,
            page_no=index, page_total=total,
            prev_path=(_week_page_path(week, index - 1, total)
                       if index > 1 else None),
            next_path=(_week_page_path(week, index + 1, total)
                       if index < total else None),
            **ctx)))
    return pages


def _paginate_week(week: dict, env, tmpl, ctx: dict):
    """Render a week, splitting it so BOTH limits hold.

    The record ceiling applies first, then the byte budget shrinks the page
    further if it still does not fit. Truncation is never an option. The split
    is a pure function of the record count, so two builds always agree.
    """
    per_page = min(len(week["records"]) or 1, SHARD_MAX_RECORDS)
    while True:
        pages = _render_week_pages(week, tmpl, ctx, per_page)
        largest = max(len(html.encode("utf-8")) for _, html in pages)
        if largest <= SHARD_BUDGET_BYTES or per_page <= 1:
            return pages
        per_page = max(1, per_page // 2)


# ── Rendering ────────────────────────────────────────────────────────────────

def snapshot_from_corpus(db_path) -> dict:
    """
    A declared snapshot describing the corpus as it actually is.

    `DECLARED_SNAPSHOT` is hand-advanced release metadata naming one frozen
    corpus, and `assert_snapshot` refuses to build any other under that name.
    Callers that legitimately want to render whatever corpus they are handed —
    tests, and anyone inspecting a build before advancing the release — pass the
    result of this instead. It is not a way around the guard: it states plainly
    which corpus is being described, rather than mislabelling one as another.
    """
    corpus = load_corpus(Path(db_path))["corpus"]
    return {
        "date": max(r["published_date"] for r in corpus),
        "expected_records": len(corpus),
        "logical_sha256": corpus_fingerprint(corpus),
    }


#: Legacy record redirect. A meta refresh plus a real link, and
#: `noindex` so the compatibility route never competes with the record page
#: it points at. Deterministic: no timestamp, no build id, no ordering.
#: The exact tag `base.html` emits. Declared once so the builder cannot fall
#: silently out of step with the template: if the template's wording changes,
#: `tests/test_candidate_indexability.py` fails rather than the builder quietly
#: leaving every page noindex on a real launch.
NOINDEX_TAG = '<meta name="robots" content="noindex, nofollow">'


class UnusableSiteOrigin(ValueError):
    """The supplied origin cannot be published under."""


#: Names that must never reach a published sitemap. RFC 2606 reserves the first
#: group for documentation and testing, so any of them appearing in a real
#: build means a stand-in was left behind.
PLACEHOLDER_HOSTS = (
    "example.com", "example.org", "example.net", "example.edu",
    "localhost", "yourdomain.com", "yourdomain.org", "domain.com",
    "changeme.com", "todo.com", "placeholder.com",
)
RESERVED_SUFFIXES = (".invalid", ".test", ".example", ".localhost", ".local")


def validate_site_origin(origin: str, allow_test_origin: bool = False) -> str:
    """
    Accept an origin only if a real site could be published under it.

    This fails closed on purpose. Every other part of the origin switch is
    permissive — omit it and you get a candidate build — but once an origin is
    *supplied*, it is written into every canonical and every sitemap entry. A
    malformed or stand-in origin there does not fail loudly; it ships, and the
    published site tells crawlers its canonical home is somewhere that does not
    exist.

    `allow_test_origin` is the single, named escape hatch, for tests that need a
    syntactically real origin without claiming a domain. Production never sets
    it, so a reserved or placeholder host cannot reach a published build by
    being forgotten — only by being asked for explicitly.
    """
    if origin is None:
        raise UnusableSiteOrigin("no site origin supplied")
    origin = origin.strip().rstrip("/")
    if not origin:
        raise UnusableSiteOrigin("site origin is empty")

    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https"):
        raise UnusableSiteOrigin(
            "site origin must be an absolute http(s) URL, got %r" % origin)
    if not parts.netloc:
        raise UnusableSiteOrigin("site origin has no host: %r" % origin)
    if parts.path or parts.query or parts.fragment:
        raise UnusableSiteOrigin(
            "site origin must be scheme and host only, got %r" % origin)

    host = parts.hostname or ""
    if "." not in host:
        raise UnusableSiteOrigin("site origin host is not a domain: %r" % host)

    lowered = host.lower()
    if not allow_test_origin:
        if lowered in PLACEHOLDER_HOSTS:
            raise UnusableSiteOrigin(
                "%r is a placeholder host and must never be published under. "
                "Supply the real domain, or pass allow_test_origin for a test "
                "build." % host)
        for suffix in RESERVED_SUFFIXES:
            if lowered.endswith(suffix):
                raise UnusableSiteOrigin(
                    "%r uses the reserved suffix %r and can never resolve. "
                    "Supply the real domain, or pass allow_test_origin for a "
                    "test build." % (host, suffix))
    return "%s://%s" % (parts.scheme, parts.netloc)


def canonical_route(rel: str) -> str:
    """
    The one address a page should be known by, given its path in the tree.

    `index.html` is the directory it sits in — `index.html` is `""` (the site
    root) and `desk/index.html` is `desk/`. Used by both the canonical tag and
    the sitemap so the two cannot disagree about what a page's URL is.
    """
    if rel == "index.html":
        return ""
    if rel.endswith("/index.html"):
        return rel[: -len("index.html")]
    return rel

#: Build route -> file under `site/assets/identity/`.
#:
#: `site/assets/identity/IDENTITY_ASSETS.md` is authoritative for which of
#: these is canonical artwork and which are derivatives; the short answer is
#: that `ipr-compass-logo.png` is canonical, is never served directly, and
#: every file below is produced from it by `scripts/build_identity_assets.py`.
IDENTITY_DIR = Path(__file__).resolve().parent.parent / "assets" / "identity"
#: The social card's fixed geometry, declared in `og:image:width/height`.
#: `site/assets/identity/IDENTITY_ASSETS.md` records the file itself, and
#: `tests/test_identity_assets.py` asserts the emitted numbers match it.
SOCIAL_CARD = (1200, 630)

#: Pages whose link preview is their own image rather than the publication's
#: lockup. Keyed by built path; each value is the served route (already
#: delivered by the `frontend` asset loop below, so nothing is copied twice)
#: and the alt text, which for these cards describes the image itself.
#: `site/assets/frontend/<card>.json` records each card's digest and the
#: provenance of the photograph on it. Every page not listed here keeps
#: `/social-card.png`, so adding a card is one entry and no behaviour change
#: anywhere else. The card's pixel size is the same 1200 x 630 as SOCIAL_CARD.
PAGE_SOCIAL_CARDS = {
    "briefs/japan-us-amraam-final-assembly-sm3-production.html": {
        "route": "assets/frontend/brief-21-amraam-final-assembly-social-1200x630.png",
        "alt": ("Indo-Pacific Record Briefs, No. 21, week ending 31 October "
                "2026: Japan and the United States Agree to Establish AMRAAM "
                "Final Assembly in Japan. Two AIM-120 AMRAAM missiles on a "
                "ground handling rack in front of an AV-8B Harrier II."),
    },
}

IDENTITY_ASSETS = {
    "mark.svg": "ipr-compass-mark-small.svg",
    "icon-16.png": "ipr-compass-icon-16.png",
    "icon-32.png": "ipr-compass-icon-32.png",
    "apple-touch-icon.png": "ipr-compass-touch-180.png",
    "masthead-mark.png": "ipr-compass-masthead-112.png",
    "social-card.png": "../frontend/ipr-social-card-1200x630.png",
}

LEGACY_REDIRECT = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Moved</title>
<meta name="robots" content="noindex">
<link rel="canonical" href="%(target)s">
<meta http-equiv="refresh" content="0; url=%(target)s">
</head>
<body>
<p>This record has moved to <a href="%(target)s">its record page</a>.</p>
</body>
</html>
"""


from core import official_link_index as official_link_index_mod

INDONESIA_ADMITTED_LIST = ('<ol class="desk-reference-list" '
                           'aria-label="Admitted official publisher references">')
INDONESIA_ADMITTED_ROW = r'<li data-regional-official-source-id="kemhan:[^"]+">[\s\S]*?</li>'


def compact_indonesia_admitted(page, expected):
    """Compact the admitted Kemhan rows of a desk or index month page.

    The admitted URL/date-only entries are repetitive; keep every source,
    publisher and date, but compact layout whitespace and omit the per-row
    "metadata only" refrain already explained above the list. Each row keeps
    its identity, official URL, rel="noopener noreferrer", "Kemhan Berita
    official source" label, publisher attribution and <time datetime>; it
    opens in the same tab and the repeated "Official date" label is stated
    once above the list. The desk lists only the newest
    official_link_index.DESK_LINK_LIMIT rows, so indonesia.html stays well
    under its 160 KB owner cap (DECISION_LOG 2026-11-13, raised 21 Nov 2026);
    month pages keep the default 120 KB route cap.
    """
    matches = re.findall(INDONESIA_ADMITTED_ROW, page)
    if len(matches) != expected:
        raise ValueError("Indonesia admitted-index markup/count mismatch")

    def compact(match):
        item = (re.sub(r'\s*\n\s*', ' ', match.group(0))
                .replace(' · Official-link metadata only', '')
                .replace(' target="_blank"', '')
                .replace(' · Official date <time', ' · <time'))
        return re.sub(r'>\s+<', '><', item)

    page = re.sub(INDONESIA_ADMITTED_ROW, compact, page)
    page = re.sub(
        r'(</li>)\s+(?=<li data-regional-official-source-id="kemhan:)',
        r'\1', page)
    if page.count(INDONESIA_ADMITTED_LIST) != 1:
        raise ValueError("Indonesia admitted-index list is not unique")
    page = page.replace(
        INDONESIA_ADMITTED_LIST,
        '<p class="meta">Each date below is the official date.</p>\n  '
        + INDONESIA_ADMITTED_LIST)
    # Drop indentation in the ordinary HTML flow. Keep newlines so adjacent
    # words and inline elements retain their spacing.
    return re.sub(r"(?m)^[ \t]+", "", page)


def strip_flow_indentation(page):
    """Drop leading indentation from every line; keep the newlines.

    Used for the bounded Philippines and U.S. desk pages, which have no <pre> or
    <textarea>; newlines remain, so adjacent words and inline elements keep
    their spacing and the rendered page is unchanged.
    """
    if re.search(r"<(pre|textarea)\b", page):
        raise ValueError("indentation is significant in this page")
    return re.sub(r"(?m)^[ \t]+", "", page)


# Each index's pages load the same support stylesheet as its desk page.
INDEX_SUPPORT_STYLESHEETS = {"indonesia": "indonesia-shell.css",
                             "korea": "korea-shell.css",
                             "philippines": "support.css",
                             "us-indopacific": "support.css",
                             "japan": "support.css",
                             "vietnam": "support.css",
                             "singapore": "support.css"}


def render_official_link_index(env, desk, rows, **ctx):
    """{route: html} for a desk's official-link hub and month pages.

    Every admitted row appears exactly once, on a page for the month of its
    official date, in the caller's newest-first order; a month with more rows
    than one page lists continues on further pages. No rows, no pages.
    """
    oli = official_link_index_mod
    months = oli.partition(desk.slug, rows)
    if not months:
        return {}
    tmpl = env.get_template("official_link_index.html")
    hub = oli.hub_route(desk.slug)
    entries = [{"month": month, "label": oli.month_label(month),
                "count": len(items), "route": oli.month_route(desk.slug, month),
                "month_total": sum(len(i) for m, i in months if m[:7] == month[:7])}
               for month, items in months]
    common = dict(ctx, desk=desk, index_desk=desk.slug, index_hub=hub,
                  index_total=len(rows),
                  index_shown=len(oli.desk_listing(desk.slug, rows)),
                  index_group_limit=oli.GROUP_LINK_LIMITS.get(desk.slug),
                  support_stylesheet=INDEX_SUPPORT_STYLESHEETS[desk.slug])
    pages = {hub: tmpl.render(page=hub, nested=False, index_kind="hub",
                              index_months=entries, **common)}
    for position, (month, items) in enumerate(months):
        entry = entries[position]
        html = tmpl.render(
            page=entry["route"], nested=True, index_kind="month",
            index_month=entry, index_rows=items,
            index_newer=entries[position - 1] if position else None,
            index_older=(entries[position + 1]
                         if position + 1 < len(entries) else None),
            **common)
        if desk.slug == "indonesia":
            html = compact_indonesia_admitted(html, len(items))
        pages[entry["route"]] = html
    return pages


def write_official_link_index(env, out_dir, desk, rows, **ctx):
    """Write the index routes and remove stale ones; return written routes.

    A month that no longer has admitted rows, or a whole index whose desk has
    none, is deleted so the published tree never keeps an orphan page.
    """
    oli = official_link_index_mod
    pages = render_official_link_index(env, desk, rows, **ctx)
    folder = out_dir / oli.month_dir(desk.slug)
    hub = out_dir / oli.hub_route(desk.slug)
    if folder.is_dir():
        for stale in folder.glob("*.html"):
            if oli.month_dir(desk.slug) + "/" + stale.name not in pages:
                stale.unlink()
    if not pages:
        if hub.exists():
            hub.unlink()
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        return []
    folder.mkdir(parents=True, exist_ok=True)
    for route, html in pages.items():
        (out_dir / route).write_text(html, encoding="utf-8")
    return list(pages)


def withdrawal_pages(db_path, withdrawn, collection, extra_routes=()) -> dict:
    """The addresses that show a withdrawal notice.

    ``pages``: {site-relative route: withdrawal entry}. ``article_ids``: stored
    articles that also had an /article/ address.
    """
    pages, article_ids = {}, []
    if not withdrawn:
        return {"pages": pages, "article_ids": article_ids}
    from core.cited_source_records import cited_path, url_key
    from core.daily_machine_records import load_all
    with _read_only(str(db_path)) as con:
        for article_id, url, analysed in con.execute(
                "SELECT id, url, analyzed_at IS NOT NULL AND passed_relevance = 1 "
                "FROM articles ORDER BY id"):
            if url in withdrawn:
                pages["record/%d.html" % article_id] = withdrawn[url]
                if analysed:
                    article_ids.append(article_id)
    for record in load_all(db_path, withdrawn={}):
        if record["url"] in withdrawn:
            pages[record["record_path"]] = withdrawn[record["url"]]
    keys = {url_key(url): entry for url, entry in withdrawn.items()}
    for brief in collection.briefs:
        for ref in collection.sidecars[brief["slug"]].get("publisher_references") or []:
            if url_key(ref["url"]) in keys:
                pages[cited_path(ref["url"])] = keys[url_key(ref["url"])]
    for url, route in extra_routes:
        pages[route] = withdrawn[url]
    return {"pages": pages, "article_ids": article_ids}


def build(out_dir: Path, title: str, db_path: Path,
          snapshot: dict = DECLARED_SNAPSHOT,
          legacy_routes: bool = False, mode: str = BUILD_MODE,
          site_origin: str = None, allow_test_origin: bool = False,
          daily_run_date: str = None, briefs_dir: Path = None,
          allow_synthetic_briefs: bool = False, gallery: bool = False,
          review_brief: Path = None, timelines_dir: Path = None,
          review_timeline: Path = None, review_presentation: Path = None,
          review_dossier: Path = None, dossiers_dir: Path = None,
          review_korea: bool = False,
          korea_review_packet: Path = None) -> dict:
    """
    Render the site into `out_dir`.

    `briefs_dir` is where brief sidecars are read from; the default is
    `briefs/` at the repository root. `allow_synthetic_briefs` admits the
    synthetic rendering fixtures under `tests/fixtures/briefs/`. It is a
    test-and-review switch only: no CLI flag reaches it, and it is refused
    together with a site origin, because an origin is what lifts `noindex` and
    writes the sitemap — a fixture must never be built into either.

    `daily_run_date` is the logical date of a daily-workflow run, when one is
    rendering. It reaches "Last full update" instead of the persisted marker,
    which is not written until after publication and therefore still names the
    previous run at render time. `None` — the default, and every local and
    manual build — reads the marker exactly as before.

    Deliberately a parameter and not an environment read: this builder stays a
    function of its arguments, so a variable left set in a shell cannot change
    what a local build publishes. `site/render.py` is the single seam that
    turns the workflow's environment into this argument.
    """
    # A preview of an internally declared desk must never be passed to the
    # ordinary public build/publish path, even accidentally. The preview has
    # its own noindex-only, new external output directory; it never changes
    # the desk roster, registry, site origin, RSS, sitemap or deployed output.
    # Public *bibliographic links* are explicitly distinct from full source
    # text, translations and production collection. A public Korea registry
    # declaration cannot activate ingestion, media, or arbitrary new links:
    # source IDs remain limited to a reviewed immutable five-record snapshot.
    korea_release_state = load_registry().get("korea")
    korea_public_rows = []
    korea_additional_rows = []
    korea_auto_official_rows = []
    korea_admitted_official_rows = []
    korea_link_times = {}
    korea_production_link_count = 0
    korea_dapa_production_link_count = 0
    korea_published_original_rows = []
    korea_english_publication_rows = []
    korea_withdrawn_routes = []
    if korea_release_state is not None:
        # Two states only. The shadow declaration, or the owner-activated
        # shared-Daily desk: live, its own production manifest, and corpus
        # rows that exist only through the governed bridge (and render only
        # through the publication gate in load_corpus). Anything in between
        # is a half-applied activation and refuses to build.
        korea_shadow = (korea_release_state.status == "shadow"
                        and korea_release_state.manifest_path is None
                        and not korea_release_state.has_production_records)
        korea_live = (korea_release_state.status == "live"
                      and korea_release_state.manifest_path == KOREA_MANIFEST
                      and korea_release_state.has_production_records)
        if not (korea_shadow or korea_live):
            raise ValueError("Korea production admission remains prohibited")
        if korea_release_state.public:
            from core.korea_public_bibliography import load_public_korea_links
            korea_public_rows = load_public_korea_links()
            if len(korea_public_rows) != 5:
                raise ValueError("Korea public bibliography requires the fixed five-source release")
            from core.korea_additional_public_links import load_additional_korea_official_links
            korea_additional_rows = load_additional_korea_official_links()
            if len(korea_additional_rows) != 9:
                raise ValueError("Korea additional official URLs require nine exact owner-approved identities")
            from core.korea_official_live_links import load_live_korea_official_links
            frozen_ids = {r["source_identity"] for r in (
                korea_public_rows + korea_additional_rows)}
            # A verified production metadata admission may overlap the
            # historic curated link directory. Count ALL authenticated DB
            # admissions, suppressing the overlap only in the new-link rail.
            # An empty rail is not evidence that the live feed is empty.
            korea_admitted_official_rows = load_live_korea_official_links(db_path)
            from core.korea_official_live_links import load_live_korea_link_times
            korea_link_times = load_live_korea_link_times(db_path)
            korea_production_link_count = len(korea_admitted_official_rows)
            korea_dapa_production_link_count = sum(
                row["source_identity"].startswith(KOREA_DAPA_PREFIX)
                for row in korea_admitted_official_rows
            )
            # The fixed list carries no dates. A link the collector has also
            # admitted has one in the database.
            posted = {r["source_identity"]: r["published_date"]
                      for r in korea_admitted_official_rows}
            korea_additional_rows = [
                dict(r, published_date=posted.get(r["source_identity"]))
                for r in korea_additional_rows]
            korea_auto_official_rows = [
                item for item in korea_admitted_official_rows
                if item["source_identity"] not in frozen_ids
            ]
            korea_public_rows = not_withdrawn(korea_public_rows)
            korea_additional_rows = not_withdrawn(korea_additional_rows)
            from core.korea_published_originals import read_release_index
            originals = read_release_index()
            korea_published_original_rows = not_withdrawn(originals, "official_url")
            from core.korea_english_publication import public_registry
            english = public_registry()
            withdrawn_urls = publishing_withdrawals()
            korea_english_publication_rows = [
                row for row in english if row[2]["official_url"] not in withdrawn_urls]
            # The addresses that now hold a withdrawal notice instead.
            for r in originals:
                if r["official_url"] in withdrawn_urls:
                    korea_withdrawn_routes.append((r["official_url"], r["route"]))
            for _release, _editorial, source in english:
                if source["official_url"] in withdrawn_urls:
                    number = source["source_identity"].split(":")[1]
                    korea_withdrawn_routes.extend(
                        (source["official_url"], "%s/%s.html" % (folder, number))
                        for folder in ("korea-translations", "korea-analysis"))
    if korea_review_packet is not None:
        if not review_korea:
            raise ValueError("Korean approval packet is allowed only in private review mode")
        packet = Path(korea_review_packet).expanduser()
        resolved_packet = packet.resolve()
        if (not packet.is_absolute() or packet.is_symlink()
                or not packet.is_file()
                or resolved_packet == REPO_ROOT or REPO_ROOT in resolved_packet.parents):
            raise ValueError("Korean approval packet must be an existing private file outside repository")
    requested_out = Path(out_dir).expanduser()
    if review_korea:
        resolved = requested_out.resolve()
        if (not requested_out.is_absolute() or requested_out.exists()
                or requested_out.is_symlink() or requested_out.parent.is_symlink()
                or resolved == REPO_ROOT or REPO_ROOT in resolved.parents
                or resolved in REPO_ROOT.parents
                or bool((site_origin or "").strip()) or allow_test_origin
                or review_brief is not None or review_timeline is not None or review_presentation is not None
                or review_dossier is not None
                or allow_synthetic_briefs or gallery):
            raise ValueError("private Korea preview requires a new external directory, "
                             "no origin, no public/synthetic/other review mode")
        korea_entry = load_registry().get("korea")
        if (korea_entry is None or
                korea_entry.status != "shadow" or
                korea_entry.has_production_records or
                korea_entry.manifest_path is not None):
            raise ValueError("Korea must remain a nonpublic, unconfigured shadow desk")
        # Validate every provided document/rights/owner decision BEFORE
        # creating any output directory. An invalid packet leaves no partial
        # website behind. This is structural QA, not identity authentication.
        from core.korea_reference_gate import approve, load_candidates
        korea_candidates = load_candidates()
        korea_prechecked_rows = approve(korea_candidates, korea_review_packet)
    if review_dossier:
        validate_review_destination(requested_out)
    out_dir = requested_out.resolve()
    if (review_brief or review_timeline or review_presentation or review_dossier) and site_origin:
        raise ValueError("a draft review is private: no site origin, feed or sitemap")
    if review_timeline and (out_dir == REPO_ROOT or REPO_ROOT in out_dir.parents or out_dir in REPO_ROOT.parents):
        raise ValueError("timeline review requires a disposable destination outside the repository")
    if review_presentation and (out_dir.exists() or out_dir == REPO_ROOT or REPO_ROOT in out_dir.parents
                                or out_dir in REPO_ROOT.parents):
        raise ValueError("presentation review requires a new destination outside the repository")
    if sum(bool(v) for v in (review_brief, review_timeline, review_presentation, review_dossier)) > 1:
        raise ValueError("review one editorial artifact at a time")
    if out_dir == PRODUCTION_OUT or PRODUCTION_OUT in out_dir.parents:
        raise SystemExit(
            "refusing to write inside production output/: %s\n"
            "The prototype must never alter the published site." % out_dir)
    if allow_synthetic_briefs and (site_origin or "").strip():
        raise SystemExit(
            "refusing to build synthetic brief fixtures with a site origin: "
            "an origin makes every page indexable and lists it in the "
            "sitemap, and a fixture is not a published brief.")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    if review_dossier:
        out_dir.chmod(0o700)

    data = load_corpus(db_path)

    # A Korean release that passed the publication gate is ONE reader record:
    # record/<id>.html. Its bare official link is then reached from that
    # record and is not repeated in the desk rail or the archive index. The
    # licensed original-text exhibit stays listed exactly as released (the
    # deployed-readback verifier pins that list and those page bytes) and is
    # cross-linked to the record, as the reviewed English pages already are.
    # The frozen baseline, the editor-reviewed English releases and the
    # research hold can never become a machine record (fail closed), and a
    # record must have its released original exhibit to link to.
    korea_record_routes = {ident: "record/%d.html" % aid
                           for aid, ident in data["korea_publishable"].items()}
    # Only these Records hold a full translation; the others say so.
    korea_translated = {rec["korea_identity"] for rec in data["corpus"]
                        if rec.get("text_english")}
    if korea_record_routes:
        from core.korea_corpus_bridge import excluded_identities
        if set(korea_record_routes) & set(excluded_identities()):
            raise ValueError("an excluded Korean identity reached the publication gate")
        if not set(korea_record_routes) <= {
                r["source_identity"] for r in korea_published_original_rows}:
            raise ValueError("a Korean record has no released original exhibit")
        korea_auto_official_rows = [
            r for r in korea_auto_official_rows
            if r["source_identity"] not in korea_record_routes]

    # Declared, not inferred. Fixtures pass their own snapshot; the default is
    # the production-preview assertion and is never relaxed for a fixture.
    assert_snapshot(data["corpus"], snapshot)
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)),
                      autoescape=True, trim_blocks=True, lstrip_blocks=True)
    env.filters["status_label"] = lambda s: STATUS_PROSE.get(s, (s, ""))[0]
    env.filters["status_prose"] = lambda s: STATUS_PROSE.get(s, ("", s))[1]
    # An unmapped type is shown as its own stored words, spaced and
    # capitalised ("official_news" -> "Official news"): nothing is renamed or
    # dropped, and a reader is not handed an identifier.
    env.filters["source_type_label"] = (
        lambda v: SOURCE_TYPE_LABELS.get(v)
        or (v.replace("_", " ").capitalize() if v else "—"))
    # Thousands separators for reader-facing counts. Never applied to ids,
    # dates, hashes, run numbers or source codes.
    env.filters["count"] = reader_count
    env.filters["reader_date"] = reader_date
    import calendar
    env.filters["month_name"] = lambda n: calendar.month_name[n]
    env.filters["language_label"] = language_label
    env.filters["script_lang"] = script_lang
    env.filters["weekday"] = weekday
    from markupsafe import Markup
    env.filters["brief_prose"] = lambda text: Markup(linked_prose(text))
    # Ship the opening layout with the HTML that uses it. A cached copy of
    # the previous home.css can otherwise leave the finder transparent.
    home_css = (TEMPLATES.parent / "home.css").read_text(encoding="utf-8")
    if "</style" in home_css.lower():
        raise ValueError("home.css cannot contain an HTML style end tag")
    env.globals["home_css"] = Markup(home_css)
    env.globals["home_emblems"] = home_emblem_boxes()

    gaps = missed_run_days(data["run_days"])
    editions = load_editions(REPO_ROOT)
    briefs_dir = BRIEFS_SOURCE if briefs_dir is None else Path(briefs_dir)
    collection = load_collection(editions, load_registry(), briefs_dir=briefs_dir,
                                 allow_synthetic=allow_synthetic_briefs)
    # Freeze the approved collection before any private review can add a draft.
    public_archive_collection = collection
    atmosphere = home_atmosphere(REPO_ROOT)

    # Record <-> analysis, both ways, on the exact stored URL only. A record
    # page names the issues whose source trail lists it; the Records search can
    # narrow to those records. Nothing here reads or changes an issue.
    trail_by_url, trail_marks = trail_citations(REPO_ROOT, editions, collection)
    # A list row's weekday and language name travel on the record, so the
    # `_records.html` macros need no custom filter (tests render them in a
    # bare Jinja environment). Both are derived, never stored.
    for rec in data["corpus"] + data["recent"]:
        rec["in_trails"] = trail_by_url.get(rec["url"], [])
        rec["weekday"] = weekday(rec["published_date"])
        rec["language_label"] = (language_label(rec["language_tag"])
                                 if rec["language_tag"] else "")
    # An approved Brief's official publisher references become Records: an
    # existing corpus or machine page when the exact URL is already held, a
    # link-metadata page otherwise. See core/cited_source_records.py.
    from core.daily_machine_records import load_all as load_daily_record_pages
    from core.cited_source_records import resolve as resolve_cited
    # Released explanations plus D3 metadata-only Records, one per page path.
    machine_records = load_daily_record_pages(db_path)
    cited_records, cited_links, _cited_omitted, cited_moved = resolve_cited(
        public_archive_collection,
        corpus_by_url={rec["url"]: rec for rec in data["corpus"]},
        machine_by_url={r["url"]: r for r in machine_records})

    # The desk roster, derived. `view` reads the same database the corpus above
    # came from, so a desk figure and a corpus figure cannot describe different
    # snapshots of it.
    view = PublicView(db_path)
    desks = view.desk_directory()
    coverage_view = view.coverage()
    identity = view.identity(
        title, TAGLINE, CORPUS_EYEBROW, MAINTAINER, mode,
        snapshot_date=snapshot["date"], predecessor_name=PREDECESSOR_NAME)
    metrics = view.methodology_metrics()
    source_views = view.source_directory()
    governed = {s.slug for s in source_views if s.access_method == "manual"}
    run_readings = {r.source_slug: run_reading(r.status, r.error_detail,
                                               r.source_slug in governed,
                                               r.new_documents,
                                               r.relevance_rejected or 0)
                    for r in coverage_view.results}
    gaps_by_source = {r.source_slug: gap for r in coverage_view.results
                      if (gap := not_retrieved(r.error_detail))}
    desk_of_source = {s.slug: s.desk_slug for s in source_views}
    desk_weeks = desk_week_counts(data["corpus"], data["weeks"], desk_of_source)
    outage_held_note = outage_holdings_note(outage_holdings(
        data["corpus"], desk_of_source, {d.slug: d.name for d in desks}))

    # Indo-Pacific Record Briefs: the existing issues, unchanged, plus every
    # approved brief. With no brief this is exactly `editions`, in the same
    # order, so every page that lists analysis renders as it did before. A
    # sidecar that breaks the contract fails the build here.
    if review_brief:
        path = Path(review_brief).resolve()
        if path.parent != briefs_dir.resolve():
            raise ValueError("review the canonical source in briefs/<slug>.json")
        draft = json.loads(path.read_text(encoding="utf-8"))
        if draft.get("editorial_status") != "draft":
            raise ValueError("--review-brief is for an unapproved draft only")
        from core.brief_source_linked import is_source_linked
        from core.brief_contract import validate_brief
        problems = (validate_brief(draft, load_registry()) if is_source_linked(draft)
                    else validate_readiness(draft, load_registry()))
        if problems:
            raise ValueError("draft review: " + "; ".join(problems))
        entry = brief_entry(path.stem, draft, briefs_dir / BRIEFS_MEDIA)
        entry["is_review"] = True
        rows = order_rows(list(collection.rows) + [{"entry": entry, "kind": "brief",
                                                    "provenance": "Unapproved review candidate"}])
        collection = Collection(rows=tuple(rows), briefs=collection.briefs + (entry,),
                                withheld=collection.withheld,
                                sidecars=dict(collection.sidecars, **{path.stem: draft}))
    from core.brief_presentation import load_presentation, presentation_view, presentation_html_errors
    presentation_slug = None
    if review_presentation:
        presentation_path = Path(review_presentation).resolve()
        presentation_slug = presentation_path.stem
        if (presentation_path.parent != (REPO_ROOT / "briefs/presentation").resolve()
                or presentation_path.suffix != ".json"):
            raise ValueError("review a canonical presentation for a Brief")
        if presentation_slug not in collection.sidecars:
            source = briefs_dir / (presentation_slug + ".json")
            draft = json.loads(source.read_text(encoding="utf-8"))
            from core.brief_contract import validate_brief
            problems = validate_brief(draft, load_registry())
            if draft.get("editorial_status") != "draft" or problems:
                raise ValueError("presentation manuscript review: " + "; ".join(problems or ["not a draft"]))
            entry = brief_entry(presentation_slug, draft, briefs_dir / BRIEFS_MEDIA)
            entry["is_review"] = True
            rows = order_rows(list(collection.rows) + [{"entry": entry, "kind": "brief",
                                                        "provenance": "Unapproved review candidate"}])
            collection = Collection(rows=tuple(rows), briefs=collection.briefs + (entry,),
                                    withheld=collection.withheld,
                                    sidecars=dict(collection.sidecars, **{presentation_slug: draft}))
        load_presentation(presentation_path, collection.sidecars[presentation_slug],
                          slug=presentation_slug, review=True)
    timeline_options = {"source_dir": Path(timelines_dir)} if timelines_dir is not None else {}
    timelines, timelines_withheld = load_timelines(
        db_path, {e["slug"]: e for e in collection.briefs},
        review_path=review_timeline, **timeline_options)
    dossier_options = {"source_dir": Path(dossiers_dir)} if dossiers_dir is not None else {}
    dossiers, dossiers_withheld = load_dossiers(
        db_path, {e["slug"]: e for e in collection.briefs},
        review_path=review_dossier, related_timelines={t["slug"]: t for t in timelines},
        briefs_dir=briefs_dir, **dossier_options)
    dossier_records, dossier_briefs = defaultdict(list), defaultdict(list)
    for item in dossiers:
        for rec in item["ledger"]:
            dossier_records[rec["id"]].append(item)
        for brief in item["related_briefs"]:
            dossier_briefs[brief].append(item)
    timeline_records = defaultdict(list)
    timeline_briefs = defaultdict(list)
    for item in timelines:
        for rec in item["ledger"]:
            timeline_records[rec["id"]].append(item)
        for brief in item["related_briefs"]:
            timeline_briefs[brief].append(item)
    briefs_feed = bool(collection.briefs) and bool((site_origin or "").strip())
    # One catalogue-media decision per row, from the admission record alone.
    # It reads neither a row's cover nor its Signal Veil: an image shown on an
    # article is never permission for this surface (Phase 3A ledger, gate 1).
    catalogue_admissions = load_catalogue_admissions(repo_root=REPO_ROOT)
    catalogue_media = {
        row["entry"]["slug"]: resolve_catalogue_media(
            row, catalogue_admissions, repo_root=REPO_ROOT)
        for row in collection.rows}
    catalogue_dates = catalogue_date_view(REPO_ROOT, collection)

    # Corpus Guide figures. Derived once, from the same loaded corpus the pages
    # render, so the guide cannot describe a different snapshot than the one
    # `assert_snapshot` just approved.
    guide_stats = corpus_guide_stats(data["corpus"], data["run_days"],
                                     data["removals"], data["source_results"])

    by_source = Counter(a["source_slug"] for a in data["recent"])

    # Snapshot identity is DECLARED editorial metadata, never a wall clock,
    # never a semantic version, and — since 2026-08-16 — never inferred from
    # `MAX(published_date)`. Inference lets a changed corpus republish under an
    # unchanged snapshot date; `assert_snapshot` above makes that a build
    # failure instead.
    snapshot_date = snapshot["date"]
    snapshot_label = "Snapshot — %s" % snapshot_date
    # Citation carries the snapshot date and the total record count. It must
    # never assert an id range: ids are not contiguous (3,250 records against a
    # max id of 3,256), so "records 1–3250" would be false. Both values come
    # from the declared snapshot, which is the single governed source.
    citation = corpus_citation(title, snapshot)

    # Editorial publication is independent of official-source ingestion.
    editorial_research = load_editorial_catalog()
    editorial_published_desks = sorted({row["desk"] for row in editorial_research})

    # Provisional, explicitly machine-organized discovery view. Preserved
    # record routes, full corpus index and cited issue links remain unchanged.
    focus = build_focus(data["corpus"])

    from core.archive_research import (analysis_records, build_index as build_archive_index,
                                       dossier_records as dossier_archive_records,
                                       digest as archive_digest, encoded as archive_encoded)
    index = corpus_index(data["corpus"], data["sources"], snapshot, desks, focus=focus)
    reading = desk_reading(desks, public_archive_collection, cited_records)
    brief_topics = {}
    for slug, group in reading.items():
        for brief in group["briefs"]:
            brief_topics.setdefault(brief["slug"], []).append(slug)
    public_analyses = list(analysis_records(
        public_archive_collection, editorial_research,
        {row["entry"]["slug"]: json.loads((REPO_ROOT / "output/the-pla-watch/posts" /
            (row["entry"]["slug"] + ".json")).read_text(encoding="utf-8"))
         for row in public_archive_collection.rows if row["kind"] == "issue"},
        brief_publication_dates=catalogue_dates["published_on"],
        brief_topics=brief_topics,
        edition_citation=edition_citation, state_labels=STATE_LABELS,
        state_order=STATE_ORDER, language_label=language_label))
    public_analyses.extend(dossier_archive_records(dossiers))
    from core.daily_machine_records import archive_rows as machine_archive_rows
    from core.cited_source_records import archive_rows as cited_archive_rows
    desk_rows, archive_official_groups = {}, []
    for desk in desks:
        desk_rows[desk.slug], groups = desk_official_rows(
            desk.slug, db_path, machine_records, data["corpus"])
        archive_official_groups.extend(groups)
    # The fixed lists hold ministry releases only. A collected row names its own
    # issuer, so the procurement agency's releases are not credited to the ministry.
    archive_official_groups += [
        (korea_public_rows + korea_additional_rows, "korea",
         "Republic of Korea Policy Briefing", "Republic of Korea Ministry of National Defense"),
        (korea_auto_official_rows, "korea", "Republic of Korea Policy Briefing", None)]
    research_index = build_archive_index(
        db_path, index, cite_record=record_citation, processing_notes=CITATION_PROCESSING_NOTES,
        official_groups=archive_official_groups, originals=korea_published_original_rows,
        machine_records=machine_archive_rows(machine_records),
        english_publications=korea_english_publication_rows, analyses=public_analyses,
        cited=cited_archive_rows(cited_records),
        title_kinds={rec["id"]: rec["title_kind"] for rec in data["corpus"]},
        addresses={rec["id"]: rec["url"] for rec in data["corpus"]
                   if rec["source_slug"] != "sg_mindef_releases"
                   or rec["mindef_link_allowed"]},
        korea_records={ident: aid for aid, ident in data["korea_publishable"].items()},
        english_withheld={aid: ENGLISH_STATUS_LABELS[state]
                          for aid, state in data["korea_english_held"].items()})
    # What each desk has actually published, counted from the projection the
    # Archive lists. Attached here, before any page renders, so no surface can
    # infer it from a desk's corpus status.
    availability = desk_availability(research_index["records"], [d.slug for d in desks])
    desks = desks.with_availability(availability)
    ministry_links = korea_ministry_links(
        korea_public_rows + korea_additional_rows, korea_admitted_official_rows)
    links_by_source = published_links(desk_rows, machine_records, ministry_links)
    run_history = stored_results(db_path)
    # How many published records of a source show its original text.
    text_shown = Counter(r["source_slug"] for r in data["corpus"] if r["has_text"])
    text_shown.update(r["source_family"] for r in machine_records if r.get("original_text"))
    from core.staff_directory import load_staff, credited_works
    team_members = load_staff(REPO_ROOT / "site/preview/staff.json")
    team_by_name = {member["name"]: member for member in team_members}

    ctx = {
        "archive_digest": archive_digest(archive_encoded(index)),
        "title": title,
        "focus": focus,
        "review_mode": bool(review_brief or review_timeline or review_presentation or review_dossier),
        "catalogue_media": catalogue_media,
        "catalogue": catalogue_rows(collection.rows),
        "published_on": catalogue_dates["published_on"],
        "reporting_start": catalogue_dates["reporting_start"],
        "has_dossiers": any(not d["is_review"] for d in dossiers),
        "dossiers": dossiers,
        "dossier_records": dossier_records,
        "dossier_briefs": dossier_briefs,
        "timelines": timelines,
        "timeline_records": timeline_records,
        "timeline_briefs": timeline_briefs,
        "tagline": TAGLINE,
        "corpus_eyebrow": CORPUS_EYEBROW,
        "identity": identity,
        "mode": mode,
        "predecessor_name": PREDECESSOR_NAME,
        "predecessor_series": PREDECESSOR_SERIES,
        "maintainer": MAINTAINER,
        "team": team_members,
        "team_by_name": team_by_name,
        "snapshot_label": snapshot_label,
        "citation": citation,
        "institutions": data["institutions"],
        "run_status": run_status_summary(
            data["latest_run"], data["run_results"],
            data["collecting_desks"], data["unmapped_executed"]),
        "lead_edition": editions[0] if editions else None,
        # The newest issue in the collection, brief or not. `lead_edition`
        # stays the newest issue published as The PLA Watch, for that series'
        # own page.
        "latest_analysis": collection.lead,
        "collection": collection,
        "photo_brief": next((e for e in collection.briefs if e.get("photo")), None),
        "collection_name": COLLECTION_NAME,
        "briefs_feed_route": BRIEFS_FEED_ROUTE if briefs_feed else None,
        "desks": desks,
        # Where each desk's publishing institutions are based, on the atlas.
        "atlas": atlas_view(desks),
        "editorial_published_desks": editorial_published_desks,
        "desk_reading": reading,
        "metrics": metrics,
        "source_views": source_views,
        "source_contributions": source_contribution_bars(
            source_views, len(data["corpus"])),
        # slug -> DeskView, for surfaces that name a source's desk. Built from
        # the source's declared desk rather than from `source_run_results.
        # desk_id`, which is NULL on the historical rows: a dash in every cell
        # is honest and useless, and the source's desk is the fact a reader is
        # actually asking for.
        "desk_by_source": {s.slug: desks.get(s.desk_slug)
                           for s in source_views},
        "sources": data["sources"],
        "totals": data["totals"],
        "latest_run": data["latest_run"],
        # The Coverage table renders the VIEW MODEL rows, not the raw dict
        # rows. The dicts carry only what the query selected, so a template
        # asking for a derived field — `usable_text` — got Jinja Undefined and
        # silently rendered an empty cell instead of "not measured". Local
        # visual QA caught it; nothing in the template layer could have.
        "run_results": coverage_view.results,
        "run_readings": run_readings,
        "published_links": links_by_source,
        # Their explanations say they cover selected points.
        "selected_points_families": sorted(SELECTED_POINTS_FAMILIES),
        "text_shown": text_shown,
        "publisher_refusals": publisher_refusals(run_history, source_views),
        "latest_run_read": {slug: is_success(results[-1][0])
                            for slug, results in run_history.items()},
        "unlisted_publishers": unlisted_publishers(
            db_path, desk_rows, korea_admitted_official_rows),
        "korea_text_gap": korea_text_gap(
            ministry_links, korea_published_original_rows,
            max(data["run_days"], default=None),
            {r["source_identity"] for r in korea_public_rows + korea_additional_rows},
            korea_link_times),
        "us_link_counts": us_link_counts(
            desk_rows["us-indopacific"],
            availability["us-indopacific"].counts.get("official_link", 0))
            if "us-indopacific" in desk_rows else None,
        "held_back": held_back_rows(run_readings, data["corpus"], {
            "vn_mps_foreign_affairs_vi": len(desk_rows["vietnam"]["vietnam_references"])}
            if "vietnam" in desk_rows else {}, gaps_by_source),
        "not_retrieved": gaps_by_source,
        # Every published Archive item, for the line that says the first list
        # is narrower.
        "archive_total": len(research_index["records"]),
        # Extraction completeness per source, derived here rather than in the
        # template. Two reasons, and the second is the one that bit.
        #
        # A template that computes is a template that can be wrong quietly.
        # And the arithmetic needed a literal 100 to turn a ratio into a
        # percent — which collided with `records from global_times_mil` the
        # day that source's corpus count reached exactly 100, tripping the
        # frozen-corpus-figure guard. The guard was right to be suspicious: a
        # bare number in a template is indistinguishable from a frozen count.
        # Derived values carry no literal, so the collision cannot recur.
        "extraction_bars": extraction_bars(coverage_view.results),
        "freshness": view.freshness(daily_run_date=daily_run_date),
        "articles": data["recent"],
        # The home page's six, with the provenance question already answered.
        # Derived here rather than in the template: whether a group summary is
        # truthful is a fact about the records, and a template that computes it
        # is a template that can be wrong quietly.
        # The newest held record on each desk, for the home page's desk index.
        # `data["corpus"]` is ordered newest first, so walking it backwards
        # leaves each desk holding its newest row. Derived, never stored.
        "desk_latest": {r["desk_id"]: r for r in reversed(data["corpus"])
                        if r.get("desk_id")},
        "gaps": gaps,
        "source_facets": sorted(by_source.items()),
        "status_prose": STATUS_PROSE,
        "governed_labels": GOVERNED_LABELS,
        "partly_read": PARTLY_READ,
        "source_scope": SOURCE_SCOPE,
        "stored_new": {r.source_slug: stored_new(r) for r in coverage_view.results},
        "editions": editions,
        # Every published edition, cited from its own sidecar values. Built
        # here rather than in the template so an absent title, issue, date or
        # canonical URL fails the build instead of rendering a gap.
        "edition_citations": [
            {"edition": edition, "citation": edition_citation(edition),
             "anchor": "cite-edition-%s" % edition["slug"]}
            for edition in editions],
        "atmosphere": atmosphere,
        "live_base": LIVE_BASE,
        "snapshot": snapshot,
        # Sources actually enabled for collection, summed from the desk
        # registry. Not "sources configured": a configured source that is
        # switched off collects nothing, and counting it on the front page
        # would overstate the reach of the record by exactly the sources that
        # are not working.
        "enabled_source_count": sum(d.enabled_source_count for d in desks),
        "corpus_total": len(data["corpus"]),
        "state_counts": data["state_counts"],
        "processing_bars": processing_state_bars(
            data["state_counts"], len(data["corpus"])),
        "corpus_facets": data["facets"],
        "weeks": data["weeks"],
        # Appended after the interruption note on the weeks that carry it,
        # rather than written into the shared week dicts.
        "outage_held_note": outage_held_note,
        "guide_stats": guide_stats,
        "dictionary": dictionary_rows(guide_stats),
        "dictionary_source_history": source_history_text(guide_stats),
        "snapshot_limits": snapshot_limits(guide_stats),
        "changelog": changelog_entries(guide_stats),
        "removals": [dict(r, text=removal_text(r), subject=removal_subject(r)) for r in data["removals"]],
        # Bars are scaled to the largest week's RECORD COUNT.
        # Never a run-date normalisation: that would render a
        # rate the data cannot support.
        "volume_max": max((w["count"] for w in data["weeks"]),
                          default=1),
        # The Records page's server-rendered first page: the newest stored
        # records, in the corpus's own order, readable with no script at all.
        "archive_first": focus["rows"][:ARCHIVE_FIRST_PAGE],
        # Each desk page opens on that desk's own newest records, taken from
        # the same ordered rows as the Records page so the two never disagree.
        "desk_newest": desk_newest_rows(focus["rows"]),
        # One row per desk with published material, and the desks without any.
        "home_desks": desk_front_rows(desks, desk_newest_rows(focus["rows"]),
                                      data["corpus"], machine_records),
        # The large home photograph: the latest Brief's admitted photograph.
        "home_hero": home_hero(),
        "archive_page_size": ARCHIVE_FIRST_PAGE,
        # Records listed in any published issue's source trail (exact URL).
        "trail_record_count": sum(1 for r in data["corpus"]
                                  if r["in_trails"]),
        "desk_weeks": desk_weeks,
        # One typographic plate per published issue, keyed by slug. Drawn only
        # from that issue's own sidecar; replaces the cover photograph in page.
        "edition_plates": {e["slug"]: edition_plate(e, trail_marks.get(e["slug"]))
                           for e in editions},
    }

    pages = {
        "index.html": "home.html",
        "desks.html": "desks.html",
        "archive.html": "archive.html",
        "corpus-guide.html": "corpus_guide.html",
        "coverage.html": "coverage.html",
        "sources.html": "sources.html",
        "analysis.html": "analysis.html",
        "pla-watch.html": "pla_watch.html",
        "methodology.html": "methodology.html",
        "about.html": "about.html",
        "team.html": "team.html",
    }
    written = []
    for target, template in pages.items():
        if target == "archive.html":
            continue  # Bind the complete current indexes before rendering the finder.
        page_html = env.get_template(template).render(page=target, **ctx)
        if target == "desks.html":
            # Trim only indentation at the start of lines whose next token
            # is a tag, to keep the long directory under its raw-size pin.
            # The newline remains intact, so text spacing is preserved, and
            # other pages are untouched.
            page_html = re.sub(r"(?m)^[ \t]+(?=<)", "", page_html)
        (out_dir / target).write_text(page_html, encoding="utf-8")
        written.append(target)

    # Static staff profiles use exact published credits; historical authorship
    # and the editorial release authority are unaffected.
    (out_dir / "authors").mkdir(exist_ok=True)
    profile_template = env.get_template("staff_profile.html")
    for member in team_members:
        schema = None
        if (site_origin or "").strip():
            profile_origin = site_origin.strip().rstrip("/")
            schema = {"@context": "https://schema.org", "@type": "Person",
                      "name": member["name"],
                      "url": profile_origin + "/" + member["route"],
                      "jobTitle": member["role"],
                      "worksFor": {"@type": "Organization", "name": title,
                                   "url": profile_origin + "/"}}
            # Person.sameAs describes equivalent profile pages, not emails.
            public_profiles = [href for href in member["links"].values()
                               if href.startswith("https://")]
            if public_profiles:
                schema["sameAs"] = public_profiles
        route = member["route"]
        (out_dir / route).write_text(profile_template.render(
            page=route, nested=True, member=member,
            works=credited_works(collection, member["name"]),
            staff_schema=schema, **ctx), encoding="utf-8")
        written.append(route)

    if dossiers:
        (out_dir / "dossier").mkdir()
        for dossier in dossiers:
            (out_dir / dossier["route"]).write_text(
                env.get_template("dossier.html").render(page="analysis.html", nested=True,
                    dossier=dossier, **ctx), encoding="utf-8")
            written.append(dossier["route"])
        for asset in ("dossier-shell.css", "dossiers.css", "dossiers-library.css"):
            (out_dir / asset).write_text(
                (Path(__file__).parent / asset).read_text(encoding="utf-8"), encoding="utf-8")
            written.append(asset)
        (out_dir / "dossier.js").write_text(
            (Path(__file__).parent / "dossier.js").read_text(encoding="utf-8"), encoding="utf-8")
        written.append("dossier.js")
        (out_dir / "dossiers.html").write_text(
            env.get_template("dossiers.html").render(page="analysis.html", **ctx), encoding="utf-8")
        written.append("dossiers.html")
    if timelines:
        (out_dir / "timeline").mkdir()
        (out_dir / "timelines.html").write_text(
            env.get_template("timelines.html").render(page="analysis.html", **ctx), encoding="utf-8")
        written.append("timelines.html")
        for timeline in timelines:
            (out_dir / timeline["route"]).write_text(
                env.get_template("timeline.html").render(page="analysis.html", nested=True,
                                                          timeline=timeline, **ctx), encoding="utf-8")
            written.append(timeline["route"])
        (out_dir / "timelines.css").write_text(
            (Path(__file__).parent / "timelines.css").read_text(encoding="utf-8"), encoding="utf-8")
        written.append("timelines.css")
    # Existing illustrative texture; no extra public asset for withheld drafts.
    if any(t["slug"] == "maritime-cooperation-2026" for t in timelines + dossiers):
        route = "assets/timelines/maritime-ocean-texture.webp"
        source = REPO_ROOT / "site" / route
        target = out_dir / route
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        written.append(route)

    # ── The component and state gallery (maintenance only) ────────────────
    # Off by default and never requested by `site/render.py`, so no published
    # tree carries it. It renders the production macros with real records so
    # every state can be reviewed without provoking it; see
    # docs/DESIGN_SYSTEM.md, "Component gallery".
    if gallery:
        by_id = {r["id"]: r for r in data["corpus"]}
        wanted = [next((r for r in data["corpus"] if r["in_trails"]), None),
                  next((r for r in data["corpus"]
                        if r["state"] == "not_selected"), None),
                  next((r for r in data["corpus"]
                        if r["language_tag"] == "en" and r["title_original"]), None),
                  next((r for r in data["corpus"]
                        if r["state"] == "awaiting_screening"), None)]
        specimens = sorted({r["id"]: r for r in wanted if r}.values(),
                           key=lambda r: (r["published_date"], r["id"]),
                           reverse=True)
        slugs = [e["slug"] for e in editions]
        (out_dir / "gallery.html").write_text(
            env.get_template("gallery.html").render(
                page="gallery.html",
                specimen_records=specimens,
                specimen_cite=record_citation(
                    specimens[0], title)["source_text"]
                    if specimens else "",
                states=data["state_counts"],
                desk_statuses=[(code, DESK_STATUS_LABELS[code])
                               for code in DESK_STATUSES],
                **ctx),
            encoding="utf-8")
        written.append("gallery.html")
        for folder in ("geo", "flags", "glyphs"):
            for asset in sorted((REPO_ROOT / "site/assets" / folder).iterdir()):
                if (not asset.is_file() or asset.name.endswith(".json")
                        or "assets/%s/%s" % (folder, asset.name) in ATLAS_ASSETS
                        or "assets/%s/%s" % (folder, asset.name) in DESKS_PUBLIC_FLAG_ASSETS
                        or "assets/%s/%s" % (folder, asset.name) in CATALOGUE_STATIC_ASSETS
                        or "assets/%s/%s" % (folder, asset.name) in HOME_GEO_ASSETS):
                    continue
                route = "assets/%s/%s" % (folder, asset.name)
                target = out_dir / route
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(asset.read_bytes())
                written.append(route)

    # Preserve all existing Brief cards. No.25 onward may receive an automatic
    # photographic card when the paired cover also carries an exact-image,
    # founder-approved grant for the social-link-preview surface.
    social_cards = dict(PAGE_SOCIAL_CARDS)

    # ── One page per published brief ─────────────────────────────────────────
    # `briefs/<slug>.html`, one level down, in the site's own shell: the
    # Analysis page is the collection's landing page and stays the current
    # navigation item. A brief's Signal Veil is copied beside it only when its
    # provenance resolves (`brief_veil`); otherwise the hero is text-led. The
    # stylesheet ships only when a brief does, so a site with no brief is
    # byte-for-byte the site it was.
    if collection.briefs:
        brief_tmpl = env.get_template("brief.html")
        desk_names = {d.slug: d.name for d in desks}
        corpus_ids = {rec["id"] for rec in data["corpus"]}
        (out_dir / BRIEFS_ROUTE_DIR).mkdir(parents=True, exist_ok=True)
        for entry in collection.briefs:
            slug = entry["slug"]
            sidecar = collection.sidecars[slug]
            veil_view = brief_veil(slug, sidecar, briefs_dir / BRIEFS_MEDIA)
            if veil_view:
                dest = out_dir / BRIEFS_ROUTE_DIR / veil_view["route"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(veil_view["file"].read_bytes())
                written.append("%s/%s" % (BRIEFS_ROUTE_DIR, veil_view["route"]))
            brief = brief_view(slug, sidecar, desk_names=desk_names,
                               state_labels=STATE_LABELS,
                               state_order=STATE_ORDER,
                               language_label=language_label, veil=veil_view)
            brief["photo"] = entry.get("photo")
            if brief["photo"]:
                for image in [brief["photo"]] + brief["photo"]["variants"]:
                    route = "%s/%s" % (BRIEFS_ROUTE_DIR, image["route"])
                    target = out_dir / route
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(image["file"].read_bytes())
                    written.append(route)
            # A cover photograph is granted only by `core.brief_cover`, and
            # only where the brief has no photograph of its own. A paired cover
            # also needs its catalogue card to pass (`core.brief_photography`).
            # Its files are copied exactly as recorded, never re-encoded.
            cover = None if brief["photo"] else article_cover(
                entry, REPO_ROOT, admissions=catalogue_admissions)
            for image in (cover or {}).get("files", ()):
                target = out_dir / image["route"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(image["file"].read_bytes())
                written.append(image["route"])
            brief["article_media"] = native_article_media(
                brief["photo"], sidecar["desks"],
                # A source-linked Brief without a granted image stays text-led.
                # Granted covers still need ../ from briefs/<slug>.html.
                root="../" if cover or not brief["source_linked"] else None,
                cover=cover)
            brief["presentation"] = None
            if brief["source_linked"]:
                manifest = load_presentation(briefs_dir / "presentation" / (slug + ".json"),
                                             sidecar, slug=slug,
                                             review=slug == presentation_slug)
                brief["presentation"] = presentation_view(manifest, sidecar,
                                                           media=brief["article_media"])
            brief["presentation_review"] = slug == presentation_slug
            brief["adjacent"] = adjacent_items(collection, slug)
            brief["reference_records"] = cited_links.get(slug, {})
            # A cited record this site preserves links to its record page; one
            # it does not hold links only to the source.
            for group in brief["trail_groups"]:
                for t in group["entries"]:
                    t["record_route"] = ("record/%d.html" % t["record_id"]
                                         if t["record_id"] in corpus_ids else "")
            # A fixture is cited by its relative route: it has no address on
            # the live site and must not print one.
            brief["citation"] = brief_citation(
                brief, origin="" if brief["synthetic"] or brief["is_review"] else LIVE_BASE)
            html = brief_tmpl.render(page="analysis.html", nested=True, brief=brief, **ctx)
            if brief["source_linked"]:
                from core.brief_source_linked import manuscript_html_errors
                errors = manuscript_html_errors(sidecar, html)
                errors += presentation_html_errors(manifest, html)
                if errors:
                    raise ValueError("rendered manuscript: " + "; ".join(errors))
            (out_dir / brief["route"]).write_text(html, encoding="utf-8")
            written.append(brief["route"])
            # A separately admitted photo is required for a photographic
            # social preview. Never substitute an AI image, an unlicensed
            # source photograph or an unrelated picture.
            if (not brief["synthetic"] and not brief["is_review"]
                    and brief["route"] not in social_cards and cover
                    and social_preview_granted(brief["number"], cover["entry"])):
                card_route = "assets/social/brief-%s.jpg" % slug
                card_alt = render_brief_social_card(
                    out_dir / card_route, title=brief["title"],
                    issue=brief["number"], week_ending=brief["week_ending"],
                    photo_file=cover["src"]["file"], photo=cover["entry"],
                    byline=brief.get("author_name", ""))
                social_cards[brief["route"]] = {"route": card_route, "alt": card_alt}
                written.append(card_route)
        (out_dir / "briefs.css").write_text(
            (Path(__file__).parent / "briefs.css").read_text(encoding="utf-8"),
            encoding="utf-8")
        written.append("briefs.css")

    # ── One page per declared desk, from the registry ────────────────────────
    # Every public desk gets a page, including the ones that collect nothing.
    # A declared desk with no page would be a desk a reader cannot check.
    desk_tmpl = env.get_template("desk.html")
    # Explicitly approved IPR-authored Briefs only; no shadow original content.
    # Individually approved official-source references are distinct from the
    # production corpus and never change a desk's collection status or counts.
    for desk in desks:
        published_research = published_for_desk(desk.slug, editorial_research)
        rows = desk_rows[desk.slug]
        references = rows["references"]
        indonesia_official_links = rows["indonesia_official_links"]
        indonesia_press_links = rows["indonesia_press_links"]
        us_pacom_links = rows["us_pacom_links"]
        uscc_links = rows["uscc_links"]
        treasury_links = rows["treasury_links"]
        bis_links = rows["bis_links"]
        daily_machine_records = rows["daily_machine_records"]
        daily_metadata_records = rows["daily_metadata_records"]
        vietnam_records = rows["vietnam_records"]
        vietnam_explained = rows["vietnam_explained"]
        regional_official_links = rows["regional_official_links"]
        source_options = sorted({(r["source_slug"], r["source_name"]) for r in references})
        languages = sorted({r["language"] for r in references})
        # Indonesia, Korea, Japan and Vietnam desk pages list only the newest
        # official_link_index.desk_limit() admitted links; the full set is
        # carried by the hub and month routes written below. Archive groups
        # and archive-research-index.json keep every row.
        desk_regional_links = regional_official_links
        desk_korea_auto_links = (korea_auto_official_rows
                                 if desk.slug == "korea" else [])
        index_rows = None
        if desk.slug in ("indonesia", "philippines", "japan", "vietnam"):
            index_rows = regional_official_links
        elif desk.slug == "singapore":
            # Each admitted release is one Daily Record, explained or not.
            index_rows = [r for r in machine_records if r["desk_id"] == desk.slug]
        elif desk.slug == "korea" and not review_korea:
            index_rows = korea_auto_official_rows
        elif desk.slug == "us-indopacific":
            # USCC, Treasury and BIS rows, tagged by publisher and interleaved
            # newest first for the month index. The desk lists only the newest
            # GROUP_LINK_LIMITS rows of each publisher (official_link_index
            # ["groups"]); its counts and the archive keep every row.
            index_rows = official_link_index_mod.merge_groups(
                desk.slug, (uscc_links, treasury_links, bis_links))
        official_link_index = official_link_index_mod.desk_context(desk.slug, index_rows)
        if official_link_index and desk.slug in ("indonesia", "korea",
                                                 "japan", "vietnam"):
            # Japan and Vietnam list the newest DESK_LINK_LIMITS rows.
            shown = official_link_index_mod.latest(desk.slug, index_rows)
            if desk.slug != "korea":
                desk_regional_links = shown
            else:
                desk_korea_auto_links = shown
        # Philippines and U.S.: the desk's counts stay totals
        # (regional_official_links; the three U.S. lists); the template lists
        # only the bounded rows in official_link_index["groups"].
        desk_page = desk_tmpl.render(page=desk.route, desk=desk, locator=locator_view(desk.slug),
                             support_stylesheet=("indonesia-shell.css"
                                 if desk.slug == "indonesia" else
                                 "korea-shell.css" if desk.slug == "korea" else "support.css"),
                             public_source_links=references,
                             published_research=published_research,
                             public_source_options=source_options,
                             public_reference_languages=languages,
                             indonesia_official_links=indonesia_official_links,
                             indonesia_press_links=indonesia_press_links,
                             regional_official_links=desk_regional_links,
                             official_link_index=official_link_index,
                             daily_machine_records=daily_machine_records,
                             daily_metadata_records=daily_metadata_records,
                             vietnam_records=vietnam_records,
                             vietnam_explained=vietnam_explained,
                             link_records=rows["link_records"],
                             us_pacom_official_links=us_pacom_links,
                             uscc_official_links=uscc_links,
                             us_treasury_official_links=treasury_links,
                             us_bis_authenticated_links=bis_links,
                             korea_public_links=(korea_public_rows if desk.slug == "korea" else []),
                             korea_additional_links=(korea_additional_rows if desk.slug == "korea" else []),
                             korea_auto_official_links=desk_korea_auto_links,
                             korea_production_link_count=(korea_production_link_count if desk.slug == "korea" else 0),
                             korea_dapa_production_link_count=(korea_dapa_production_link_count if desk.slug == "korea" else 0),
                             korea_published_originals=(korea_published_original_rows if desk.slug == "korea" else []),
                             korea_record_routes=(korea_record_routes if desk.slug == "korea" else {}),
                             korea_translated=(korea_translated if desk.slug == "korea" else ()),
                             korea_english_publications=(korea_english_publication_rows if desk.slug == "korea" else []),
                             display_limits=public_desk_limits(desk, source_views)
                             + (china_gap_limit(data["corpus"], data["run_days"])
                                if desk.slug == "china" else []), **ctx)
        if desk.slug == "indonesia" and desk_regional_links:
            desk_page = compact_indonesia_admitted(desk_page, len(desk_regional_links))
        elif desk.slug in ("philippines", "us-indopacific") and official_link_index:
            desk_page = strip_flow_indentation(desk_page)
        (out_dir / desk.route).write_text(desk_page, encoding="utf-8")
        written.append(desk.route)
        if desk.slug in official_link_index_mod.INDEX_DESKS and not (
                desk.slug == "korea" and review_korea):
            written.extend(write_official_link_index(
                env, out_dir, desk, index_rows or [],
                vietnam_explained=vietnam_explained,
                link_records=rows["link_records"], **ctx))

    # Reproducible original Korean source pages are emitted ONLY when an
    # independently owner-released, exact-text-hash-pinned registry exists.
    # With the default empty release index this writes no public source body.
    if korea_published_original_rows and not review_korea:
        from core.korea_published_originals import render_original_page
        for record in korea_published_original_rows:
            target = out_dir / record["route"]
            target.parent.mkdir(parents=True, exist_ok=True)
            # Render candidate-safe noindex markup first; the shared site-origin
            # pass below installs canonical and social URLs for actual release.
            target.write_text(render_original_page(
                record, site_origin=None,
                record_route=korea_record_routes.get(record["source_identity"])),
                encoding="utf-8")
            written.append(record["route"])

    # English pages are written only for explicitly registered, already
    # source-pinned originals with an editor-approved review pack. An empty
    # English index (the default) creates absolutely no new public pages.
    if korea_english_publication_rows and not review_korea:
        from core.korea_english_publication import render_translation, render_analysis
        for release, editorial, source in korea_english_publication_rows:
            number = source["source_identity"].split(":")[1]
            for folder, markup in (
                ("korea-translations", render_translation(
                    release, editorial, source, site_origin=None)),
                ("korea-analysis", render_analysis(
                    release, editorial, source, site_origin=None)),
            ):
                route = folder + "/" + number + ".html"
                target = out_dir / route
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(markup, encoding="utf-8")
                written.append(route)

    if review_korea:
        # This is a PRIVATE, unpublished rendering of the SAME site desk
        # template used by the real publication. It is not in public_entries,
        # desk navigation, corpus, coverage, sitemap, or deployed routes.
        # Candidate originals always remain HOLD unless a separate private
        # packet has all exact source, language, rights and owner fields. Even
        # then JSON is only STRUCTURAL; no human identity is authenticated
        # here, and the output remains inaccessible to public publication.
        from core.viewmodel import DeskView
        korea = DeskView(entry=korea_entry)
        candidates = korea_candidates
        preview_rows = korea_prechecked_rows
        private_review_by_identity = {
            x["source_identity"]: x for x in preview_rows
        }
        (out_dir / "korea.html").write_text(
            desk_tmpl.render(
                page="korea.html", desk=korea,
                korea_preview=True, korea_preview_candidates=candidates,
                korea_private_structural_refs=private_review_by_identity,
                public_source_links=[], published_research=[], public_source_options=[],
                public_reference_languages=[],
                display_limits=public_desk_limits(korea, source_views),
                **ctx),
            encoding="utf-8")
        written.append("korea.html")

    # ── One page per source ──────────────────────────────────────────────────
    # Including the shadow source, which is described from its manifest and
    # carries no record count at all — not a zero.
    (out_dir / "source").mkdir(parents=True)
    source_tmpl = env.get_template("source.html")
    for src in source_views:
        desk = desks.get(src.desk_slug)
        (out_dir / src.route).write_text(
            source_tmpl.render(page="sources.html", nested=True, source=src,
                               source_desk=desk, **ctx),
            encoding="utf-8")
        written.append(src.route)

    # ── record/{id}.html — one page per stored record ────────────────────────
    # `record/`, deliberately NOT `article/`: the production namespace holds
    # 1,110 analyzed articles and is live and canonical, while this holds all
    # every stored record and is a candidate path. Ids are taken as stored, so
    # the six gaps below MAX(id) stay absent rather than being enumerated.
    (out_dir / "record").mkdir(parents=True)
    record_tmpl = env.get_template("record.html")
    definitions = {s["code"]: s["definition"] for s in PROCESSING_STATES}
    # Desk association is resolved from the stored source→desk mapping, so a
    # record can never be attributed to a desk the registry does not declare.
    desk_by_source = {s.slug: desks.get(s.desk_slug) for s in source_views}
    for rec in data["corpus"]:
        (out_dir / "record" / ("%d.html" % rec["id"])).write_text(
            record_tmpl.render(page="archive.html", record=rec,
                               state_definition=definitions[rec["state"]],
                               record_desk=desk_by_source.get(rec["source_slug"]),
                               cite=record_citation(rec, title),
                               **ctx),
            encoding="utf-8")
        written.append("record/%d.html" % rec["id"])

    from core.cited_source_records import citation as cited_citation
    machine_paths = {r["record_path"] for r in machine_records}
    for stale in (out_dir / "record").glob("source-*.html"):
        if "record/" + stale.name not in machine_paths:
            stale.unlink()
    for rec in machine_records:
        (out_dir / rec["record_path"]).write_text(
            record_tmpl.render(page="archive.html", record=rec, **ctx), encoding="utf-8")
        written.append(rec["record_path"])
    for rec in cited_records:
        (out_dir / rec["record_path"]).write_text(
            record_tmpl.render(page="archive.html", record=rec,
                               cite=cited_citation(rec, LIVE_BASE), **ctx),
            encoding="utf-8")
        written.append(rec["record_path"])
    # A cited URL that has since been collected keeps its published route,
    # which now points at the record holding it.
    for route, target in sorted(cited_moved.items()):
        (out_dir / route).write_text(
            LEGACY_REDIRECT % {"target": Path(target).name}, encoding="utf-8")
        written.append(route)

    # ── Withdrawal notices ───────────────────────────────────────────────────
    # Each address a withdrawn Record had keeps answering, with the date and
    # the owner's notice only. The readers above have already left it out.
    notices = withdrawal_pages(
        db_path, publishing_withdrawals(), public_archive_collection,
        korea_withdrawn_routes)
    notice_tmpl = env.get_template("record_withdrawn.html")
    for route, entry in sorted(notices["pages"].items()):
        (out_dir / route).parent.mkdir(parents=True, exist_ok=True)
        (out_dir / route).write_text(
            notice_tmpl.render(page="archive.html", entry=entry, **ctx), encoding="utf-8")
        written.append(route)

    # ── Week shards ──────────────────────────────────────────────────────────
    # Ordinary static pages. Every record is reachable from corpus.html through
    # plain links with JavaScript disabled — no facets, no result-count script,
    # no compact index and no volume bars at this checkpoint.
    week_tmpl = env.get_template("corpus_week.html")
    shard_sizes = {}
    for week in data["weeks"]:
        pages = _paginate_week(week, env, week_tmpl, ctx)
        for path, html in pages:
            (out_dir / path).write_text(html, encoding="utf-8")
            written.append(path)
            shard_sizes[path] = len(html.encode("utf-8"))

    # ── Compact query index ──────────────────────────────────────────────────
    # External and fetched, never inlined: production's archive is 1.79 MB
    # precisely because it embeds the corpus twice. Emitted only after
    # assert_snapshot() has passed, so an index can never describe a corpus the
    # build refused to publish. Sorted keys and fixed separators keep it
    # byte-deterministic.
    (out_dir / "corpus-index.json").write_text(
        json.dumps(index, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")) + "\n",
        encoding="utf-8")
    written.append("corpus-index.json")
    (out_dir / "archive-research-index.json").write_bytes(archive_encoded(research_index))
    written.append("archive-research-index.json")
    ctx["archive_research_digest"] = archive_digest(archive_encoded(research_index))
    ctx["has_machine_explanations"] = any(not r.get("metadata_only") for r in machine_records)
    ctx["archive_public_sources"] = public_source_options(research_index["records"])
    ctx["archive_desk_totals"] = Counter(d for r in research_index["records"] for d in r["desks"])
    ctx["archive_issuers"] = sorted({r["issuer"] for r in research_index["records"] if r["issuer"]})
    (out_dir / "archive.html").write_text(
        env.get_template("archive.html").render(page="archive.html", **ctx), encoding="utf-8")
    if "archive.html" not in written:
        written.append("archive.html")

    (out_dir / "browse.js").write_text(
        (Path(__file__).parent / "browse.js").read_text(encoding="utf-8"),
        encoding="utf-8")
    written.append("browse.js")

    # Citation copy controls. Loaded only by the Corpus Guide, the record pages
    # and Analysis — never by Archive, where browse.js already sits close to
    # the 10 KB per-page script budget.
    (out_dir / "citation.js").write_text(
        (Path(__file__).parent / "citation.js").read_text(encoding="utf-8"),
        encoding="utf-8")
    written.append("citation.js")

    (out_dir / "corpus.html").write_text(
        env.get_template("corpus_weeks.html").render(page="corpus.html", **ctx),
        encoding="utf-8")
    written.append("corpus.html")

    (out_dir / "styles.css").write_text(
        (Path(__file__).parent / "styles.css").read_text(encoding="utf-8"),
        encoding="utf-8")
    written.append("styles.css")
    # Keep the original home.css URL available to previously cached HTML.
    for name in ("staff.css", "fonts.css", "support.css", "indonesia-shell.css", "korea-shell.css", "korea-reading.css", "korea-preview.css", "home.css", "archive.css", "record.css", "briefs-catalog.css", "shell.js", "surfaces.css", "desk-map.css", "desk-references.css", "desk-references.js"):
        (out_dir / name).write_bytes((Path(__file__).parent / name).read_bytes())
        written.append(name)
    # Explicit named assets only: the Desks flag tabs (including the MIT
    # notice). No unrelated glyphs or gallery art.
    for route in DESKS_PUBLIC_FLAG_ASSETS:
        target = out_dir / route
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO_ROOT / "site" / route).read_bytes())
        written.append(route)
    for route in ARCHIVE_MARK_ASSETS:
        target = out_dir / route
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO_ROOT / "site" / route).read_bytes())
        written.append(route)
    # The Briefs catalogue: the region plate art, then exactly the admitted
    # photograph derivatives a card shows (never a folder, never a veil).
    if collection.rows:
        catalogue_routes = list(CATALOGUE_STATIC_ASSETS) + sorted(
            m.photo["served"] for m in catalogue_media.values() if m.is_photograph)
        for route in catalogue_routes:
            target = out_dir / route
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((REPO_ROOT / "site" / route).read_bytes())
            written.append(route)
    for route in ATLAS_ASSETS + HOME_GEO_ASSETS:
        target = out_dir / route
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO_ROOT / "site" / route).read_bytes())
        written.append(route)
    for folder in ("fonts", "identity/selected-ipr", "frontend"):
        source = REPO_ROOT / "site/assets" / folder
        for asset in sorted(source.iterdir()):
            if not asset.is_file() or (folder == "frontend" and asset.suffix == ".webp" and not asset.name.startswith("pacific-fleet-")):
                continue
            route = "assets/%s/%s" % (folder, asset.name)
            target = out_dir / route
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(asset.read_bytes())
            written.append(route)
    # Decorative pilot assets are explicitly delivered from source. The review
    # master/receipt never becomes a browser dependency; other routes opt out.
    for name in ("chart-paper.png", "navy-paper.png", "contours-hero.svg", "contours-paper.svg", "coast-profile.svg", "reading-profile.svg", "chart-shelf.svg"):
        route = "assets/material/" + name
        target = out_dir / route
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO_ROOT / "site/assets/material" / name).read_bytes())
        written.append(route)

    # ── Identity assets ──────────────────────────────────────────────────
    # All derived from one owner-supplied compass, and copied rather than
    # re-drawn, so the masthead and the tab icon cannot drift apart.
    #
    # The route names describe the job, not the provenance; the source names
    # under `site/assets/identity/` describe the provenance, and
    # IDENTITY_ASSETS.md maps the two. `mark.svg` keeps the name it has always
    # had because published pages already reference it.
    #
    # The favicon routes carry the *simplified* mark. The canonical artwork's
    # two outer rings are 4 px strokes on a 500 px field, which is 0.13 device
    # px at 16 — the rings do not survive the downscale, and a mark that
    # dissolves at tab size is not an icon. The canonical file is used
    # unaltered everywhere there is room for it.
    for route, source in IDENTITY_ASSETS.items():
        src = IDENTITY_DIR / source
        if src.suffix == ".svg":
            (out_dir / route).write_text(src.read_text(encoding="utf-8"),
                                         encoding="utf-8")
        else:
            (out_dir / route).write_bytes(src.read_bytes())
        written.append(route)

    # ── Edition covers ───────────────────────────────────────────────────
    # Copied into this build's own namespace rather than referenced across
    # into `the-pla-watch/`, for two reasons. The renderer is forbidden from
    # writing into the predecessor namespace at all, so it cannot put anything
    # there; and a candidate built into an empty directory has no carried
    # tree behind it, so a cross-reference would render as a broken image
    # everywhere except production. A build that only looks right in one
    # environment is a build nobody can review.
    #
    # Each is a project-generated PNG with a recorded digest — see
    # `edition_cover()` for the rights basis. `covers.json` is the manifest:
    # what was copied, from where, at what size, and with which credit.
    covers = [e["cover"] for e in editions if e.get("cover")]
    if covers:
        (out_dir / "cover").mkdir(parents=True, exist_ok=True)
        for cover in covers:
            (out_dir / cover["route"]).write_bytes(cover["source"].read_bytes())
        (out_dir / "covers.json").write_text(json.dumps({
            "note": ("Editorial covers reused on this site. Each is generated "
                     "by scripts/generate_pla_watch_cover.py from HTML and CSS "
                     "and was published with the edition it belongs to."),
            "covers": [{
                "route": "/" + c["route"],
                "edition": c["slug"],
                "sha256": c["sha256"],
                "bytes": c["bytes"],
                "credit": c["credit"],
                "credit_note": c["credit_note"],
                "alt": c["alt"],
                "origin": "output/the-pla-watch/covers/%s.png" % c["slug"],
            } for c in covers],
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append("cover/*.png")
        written.append("covers.json")


    # ── Homepage atmosphere ──────────────────────────────────────────────
    # Copied in with a recorded digest and a provenance manifest of its own.
    # The licence is ShareAlike, so the credit is rendered on the page as well
    # as recorded here: attribution is a condition of use, not a footnote.
    if atmosphere:
        (out_dir / "atmosphere").mkdir(parents=True, exist_ok=True)
        (out_dir / atmosphere["route"]).write_bytes(
            atmosphere["source_file"].read_bytes())
        (out_dir / "atmosphere.json").write_text(json.dumps({
            "_comment": ("The homepage atmospheric visual. A duotone "
                         "derivative of a CC BY-SA 2.0 photograph, shown as a "
                         "masked veil rather than as an image card. It "
                         "illustrates no record and is not evidence of "
                         "anything; the page says so beside it."),
            "route": "/" + atmosphere["route"],
            "editorial_id": atmosphere["id"],
            "sha256": atmosphere["sha256"],
            "bytes": atmosphere["bytes"],
            "alt": atmosphere["alt"],
            "caption": atmosphere["caption"],
            "credit": atmosphere["credit"],
            "creator": atmosphere["creator"],
            "license": atmosphere["license"],
            "license_url": atmosphere["license_url"],
            "source_page": atmosphere["source_page"],
            "original_url": atmosphere["original_url"],
            "acquired_at": atmosphere["downloaded_at"],
            "derivative": ("downscaled, cropped and duotoned from the source "
                           "photograph; a modified adaptation, and therefore "
                           "subject to the same licence including ShareAlike"),
            "origin": "site/assets/editorial/derivatives/chengdu-j20-duo-paper.jpg",
            "note": atmosphere["note"],
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(atmosphere["route"])
        written.append("atmosphere.json")

    # ── Legacy route continuity ──────────────────────────────────────────
    # Off by default, so the prototype build keeps its guarantee of never
    # creating the production `article/` namespace — the preview is built
    # inside the repo and a collision there would be indistinguishable from
    # the published site.
    #
    # A production-capable Declared Record build turns it on, because
    # /article/<id>.html is a live URL today: 1,216 of them are public and
    # some are cited. Losing them at launch would break the one promise this
    # project makes about its own record. Each becomes a deterministic
    # redirect to the record page holding the same article, written from the
    # corpus rather than from a directory listing, so an id that is not in
    # this snapshot does not silently acquire a redirect to nothing.
    #
    # Only the analyzed records get a stub, because only they were ever public
    # there: the legacy renderer built `/article/` from
    # `analyzed_at IS NOT NULL AND passed_relevance = 1`, which is exactly the
    # `analyzed` state. A compatibility namespace is a promise about addresses
    # that existed, so inventing 2,239 more — one per record that was stored
    # but never published as an article — would make `/article/` mean something
    # it never meant, and would leave the deploy gate reporting thousands of
    # rendered pages with no analyzed article behind them.
    redirects = 0
    if legacy_routes:
        legacy_dir = out_dir / "article"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        published = [rec for rec in sorted(data["corpus"], key=lambda r: r["id"])
                     if rec["state"] == "analyzed"]
        for rec in published:
            target = "../record/%d.html" % rec["id"]
            (legacy_dir / ("%d.html" % rec["id"])).write_text(
                LEGACY_REDIRECT % {"target": target}, encoding="utf-8")
            redirects += 1
        for article_id in notices["article_ids"]:
            (legacy_dir / ("%d.html" % article_id)).write_text(
                LEGACY_REDIRECT % {"target": "../record/%d.html" % article_id},
                encoding="utf-8")
            redirects += 1
        written.append("article/*.html")

    # ── Crawl directives and the sitemap ─────────────────────────────────
    # The legacy site ships both. A candidate that ships neither is a
    # regression: search engines lose the map of every record page, and the
    # /article/<id> stubs have nothing pointing them at their records.
    #
    # A sitemap needs absolute URLs, and the domain is an owner decision that
    # has not been made. Rather than bake in a placeholder that would ship as
    # a real URL, the sitemap is written only when an origin is supplied, and
    # its absence is reported rather than passed over in silence.
    # An omitted origin is the candidate path and stays permissive. A supplied
    # one is validated, and an unusable value stops the build rather than being
    # written into every canonical on the site.
    origin = (validate_site_origin(site_origin, allow_test_origin)
              if (site_origin or "").strip() else "")
    robots = ["User-agent: *", "Allow: /"]
    if origin:
        robots.append("Sitemap: %s/sitemap.xml" % origin)
    (out_dir / "robots.txt").write_text("\n".join(robots) + "\n",
                                        encoding="utf-8")
    written.append("robots.txt")

    # ── The briefs feed ──────────────────────────────────────────────────
    # Briefs only, and only once one exists: an empty feed would advertise a
    # subscription with nothing in it. The existing issues stay in
    # `the-pla-watch/feed.xml` under the IDs they were published with; this
    # build neither reads nor rewrites that file. Absolute URLs need an origin,
    # so like the sitemap the feed is written only when one is supplied.
    if briefs_feed and origin:
        (out_dir / BRIEFS_FEED_ROUTE).write_text(
            build_briefs_feed(collection.briefs, origin=origin),
            encoding="utf-8")
        written.append(BRIEFS_FEED_ROUTE)

    # ── Indexability ─────────────────────────────────────────────────────
    # Every page carries `noindex, nofollow` from base.html, which is right for
    # a candidate: a preview tree that leaked must not be indexed. It is also
    # the single thing that would most damage a launch if it shipped unchanged,
    # because it tells every crawler to ignore the entire publication.
    #
    # Supplying an origin is what says "this build targets a real address", so
    # it is the same switch that lifts noindex, writes the canonical, and emits
    # the sitemap. Default stays noindex; you cannot get an indexable tree by
    # forgetting a flag, only by naming where it will live.
    #
    # Canonicals are written from each file's real path in the built tree, for
    # the same reason the sitemap routes are: a route derived from the output
    # cannot drift from the output. The /article/ stubs are skipped — they
    # already carry `noindex` and a canonical pointing at their record.
    indexable = 0
    if origin:
        for path in sorted(out_dir.rglob("*.html")):
            rel = path.relative_to(out_dir).as_posix()
            if rel.startswith("article/") or rel in notices["pages"]:
                continue
            page = path.read_text(encoding="utf-8")
            if NOINDEX_TAG not in page:
                continue
            loc = origin + "/" + canonical_route(rel)
            # The canonical and og:url are the same fact stated twice, so they
            # are derived from one value here rather than composed separately
            # in a template that does not know the origin. A social card that
            # disagrees with the canonical is a page that cannot be cited.
            # The card's dimensions and its alt text are known at build time —
            # it is one fixed asset — so they are stated rather than left for a
            # scraper to discover by fetching. They are written here, beside
            # og:image, so a page can never carry one without the other.
            #
            # The alt text is the publication's name because the card *is* the
            # publication's identity lockup. Describing it per page would mean
            # inventing a sentence about a document the renderer has not read,
            # which is the same rule that governs og:description.
            safe_origin = _html.escape(origin, True)
            page_card = social_cards.get(rel)
            if page_card:
                card = "%s/%s" % (safe_origin, page_card["route"])
                card_alt = page_card["alt"]
            else:
                card = "%s/social-card.png" % safe_origin
                card_alt = title
            head = "\n".join([
                '<link rel="canonical" href="%s">' % _html.escape(loc, True),
                '<meta property="og:url" content="%s">' % _html.escape(loc, True),
                '<meta property="og:image" content="%s">' % card,
                '<meta property="og:image:width" content="%d">' % SOCIAL_CARD[0],
                '<meta property="og:image:height" content="%d">' % SOCIAL_CARD[1],
                '<meta property="og:image:alt" content="%s">' % _html.escape(
                    card_alt, True),
                '<meta name="twitter:image" content="%s">' % card,
                '<meta name="twitter:image:alt" content="%s">' % _html.escape(
                    card_alt, True),
            ])
            path.write_text(page.replace(NOINDEX_TAG, head, 1),
                            encoding="utf-8")
            indexable += 1

    sitemap_urls = 0
    if origin:
        # Routes are read back off the built tree rather than accumulated by
        # hand, so a page added later cannot be forgotten here. The /article/
        # stubs are excluded on purpose: every one carries `noindex` and exists
        # to redirect, and listing them would invite indexing of the redirect
        # instead of the record it points at.
        # One rule, shared with the canonical above: `index.html` *is* the
        # directory URL. Listing both `/` and `/index.html` would advertise a
        # URL the canonical disavows, which is how a sitemap ends up arguing
        # with the pages it points at.
        locs, seen = [], set()
        for path in sorted(out_dir.rglob("*.html")):
            rel = path.relative_to(out_dir).as_posix()
            if (rel.startswith("article/") or rel in cited_moved
                    or rel in notices["pages"]):
                continue
            loc = "%s/%s" % (origin, canonical_route(rel))
            if loc not in seen:
                seen.add(loc)
                locs.append(loc)
        body = ["<?xml version=\"1.0\" encoding=\"UTF-8\"?>",
                "<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">"]
        for loc in locs:
            body.append("  <url>")
            body.append("    <loc>%s</loc>" % _html.escape(loc, quote=False))
            body.append("  </url>")
        body.append("</urlset>")
        (out_dir / "sitemap.xml").write_text("\n".join(body) + "\n",
                                             encoding="utf-8")
        written.append("sitemap.xml")
        sitemap_urls = len(locs)

    return {"out_dir": out_dir, "files": written, "mode": mode,
            "site_origin": origin or None,
            "sitemap_urls": sitemap_urls,
            "indexable_pages": indexable,
            "articles": len(data["recent"]), "editions": len(editions),
            "briefs": len(collection.briefs),
            "briefs_withheld": len(collection.withheld),
            "briefs_feed": bool(briefs_feed and origin),
            "dossiers": len(dossiers),
            "dossiers_withheld": len(dossiers_withheld),
            "timelines": len(timelines),
            "timelines_withheld": len(timelines_withheld),
            "records": len(data["corpus"]), "weeks": len(data["weeks"]),
            "desks": len(desks), "collecting_desks": desks.collecting_count,
            "sources": len(source_views),
            "korea_private_structural_preview_rows": (
                len(preview_rows) if review_korea else 0),
            "korea_public_bibliography_entries": len(korea_public_rows),
            "korea_additional_official_link_entries": len(korea_additional_rows),
            "legacy_redirects": redirects}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--title", default=PUBLIC_TITLE)
    ap.add_argument("--db", default=str(TRACKED_DB))
    ap.add_argument("--snapshot-from-corpus", action="store_true",
                    help="describe the corpus in the database rather than the "
                         "declared release snapshot. Local inspection only: it "
                         "states which corpus is being described instead of "
                         "mislabelling one as another, and it does not relax "
                         "the release guard.")
    ap.add_argument("--legacy-routes", action="store_true",
                    help="also emit the /article/<id> compatibility redirects")
    ap.add_argument("--site-origin", default=None,
                    help="absolute origin (e.g. https://example.org) used for "
                         "the sitemap and the robots Sitemap: line. Omitted by "
                         "default: a sitemap needs absolute URLs and the domain "
                         "is an owner decision, so no placeholder is invented.")
    ap.add_argument("--allow-test-origin", action="store_true",
                    help="permit a reserved or placeholder origin (example.com, "
                         "*.invalid, *.test). For test builds only; a real "
                         "publication must name a real domain.")
    ap.add_argument("--serve", action="store_true",
                    help="serve the result on localhost:8770")
    ap.add_argument("--gallery", action="store_true",
                    help="also render the component and state gallery "
                         "(gallery.html). Maintenance only; "
                         "never published.")
    args = ap.parse_args(argv)

    snapshot = (snapshot_from_corpus(Path(args.db))
                if args.snapshot_from_corpus else DECLARED_SNAPSHOT)

    result = build(Path(args.out), args.title, Path(args.db),
                   snapshot=snapshot, legacy_routes=args.legacy_routes,
                   site_origin=args.site_origin,
                   allow_test_origin=args.allow_test_origin,
                   gallery=args.gallery)
    print("build  : %d files -> %s" % (len(result["files"]), result["out_dir"]))
    print("mode   : %s (candidate; the public site builds under legacy)"
          % result["mode"])
    print("title  : %s" % args.title)
    print("desks  : %d declared, %d collecting"
          % (result["desks"], result["collecting_desks"]))
    print("corpus : %d record pages across %d publication weeks"
          % (result["records"], result["weeks"]))
    print("sources: %d source pages" % result["sources"])
    print("analysis: %d editions linked to the live archive (never copied)"
          % result["editions"])
    print("briefs : %d published, %d drafts withheld, feed %s"
          % (result["briefs"], result["briefs_withheld"],
             "written" if result["briefs_feed"] else "not written"))
    if result["site_origin"]:
        print("index  : %d pages made indexable with canonicals at %s"
              % (result["indexable_pages"], result["site_origin"]))
        print("sitemap: %d urls at %s/sitemap.xml"
              % (result["sitemap_urls"], result["site_origin"]))
    else:
        print("index  : noindex on every page (candidate build)")
        print("sitemap: NOT WRITTEN — pass --site-origin to emit one. A "
              "sitemap needs absolute URLs and no domain has been chosen.")
    if result["legacy_redirects"]:
        print("legacy : %d /article/<id> redirects"
              % result["legacy_redirects"])

    if args.serve:
        import http.server, socketserver, functools
        handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                    directory=str(result["out_dir"]))
        with socketserver.TCPServer(("127.0.0.1", 8770), handler) as httpd:
            print("serving http://127.0.0.1:8770/  (ctrl-c to stop)")
            httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
