"""Verify exact reviewed external Japan references before country-page release.

This is a public-presentation contract, never an original-body admission gate.
It inspects generated HTML, so a template-only green test cannot authorize a
release that accidentally omits an approved source link.

Two rendered sections are outside the static human-reviewed link list and are
reconciled separately against the tracked SQLite instead (never skipped):

* ``section.regional-official-live-links`` -- MOD news official-link metadata,
  verified by ``scripts.verify_japan_mod_official_links``.
* ``section[data-japan-machine-explanations]`` -- shared-Daily machine
  explanations of Japan Coast Guard English releases. Every entry must be a
  released ``jp_jcg_press_en`` machine record whose ``japan_jcg_source_records``
  parent is admitted ``official_link_only`` with the same source binding, and
  its single "Official source" link must be that parent's canonical URL.
* ``section[data-official-metadata-records]`` -- metadata-only Records of
  admitted JCG parents still awaiting an explanation (founder decision D3).
  Every entry must be an admitted ``official_link_only`` parent that is not a
  released explanation and not policy-excluded; its single "Official source"
  link is that parent's canonical URL and its Record link is the identity's
  own Record path. Showing fewer entries (or none) is allowed: an omission
  publishes nothing, while an unreconciled link never passes.

Standard library only: the release workflow runs these tests before it
installs the render dependencies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.corpus_store import ensure  # noqa: E402


JCG_PREFIX = "https://www.kaiho.mlit.go.jp/e/topics_archive/article"
MOD_PREFIX = "https://www.mod.go.jp/j/press/news/2026/"
JCG_LINKS = tuple(JCG_PREFIX + str(n) + ".html" for n in
                  (9399, 9424, 9436, 9453, 9455, 9465))
MOD_LINKS = tuple(MOD_PREFIX + name for name in
                  ("08/27b.pdf", "08/28a.pdf", "08/28b.pdf",
                   "08/28f.pdf", "09/17a.pdf", "09/29d.pdf", "10/05b.pdf"))
REVIEWED_LINKS = frozenset(JCG_LINKS + MOD_LINKS)
REQUIRED_TEXT = (
    "Six official Japan Coast Guard publication links",
    "Seven official Japan Ministry of Defense PDF links",
    "external official-source links only",
    "not production IPR records",
    "All Japan production records remain held",
    "Japan remains shadow-only; no production or model use is authorized",
    "repository gate was observed unset or unavailable",
    "Visual original review only: no extractable PDF text layer",
    "No extractable text layer; not eight independent archive originals",
    "The oversized October 2 original remains intentionally excluded.",
)

LIVE_SECTION_CLASS = "regional-official-live-links"
MACHINE_SECTION_ATTR = "data-japan-machine-explanations"
MACHINE_ENTRY_ATTR = "data-machine-source"
MACHINE_FAMILY = "jp_jcg_press_en"
MACHINE_ISSUER = "jp_coast_guard"
# The desk template renders ``daily_machine_records[:5]``.
MACHINE_DISPLAY_LIMIT = 5
MACHINE_LINK_TEXT = "Official source"
# Inside the machine section any link to these official hosts counts, whatever
# its path, query or fragment: the narrow static-list prefix match is not
# enough to prove no unreconciled official link is present there.
OFFICIAL_HOSTS = ("kaiho.mlit.go.jp", "mod.go.jp")
DEFAULT_DB = Path(__file__).resolve().parents[1] / "pla_watch.db"
METADATA_SECTION_ATTR = "data-official-metadata-records"
METADATA_ENTRY_ATTR = "data-metadata-source"
# The desk template's ``metadata_shown`` for Japan.
METADATA_DISPLAY_LIMIT = 10
# The shared Daily source policy (processing.daily_intake.POLICY_PATH).
DAILY_POLICY = Path(__file__).resolve().parents[1] / "config" / "philippines_daily_policy.json"


def _official_host(href: str) -> bool:
    try:
        host = (urlsplit(href.strip()).hostname or "").lower()
    except ValueError:
        return True  # An unparseable link inside the section is never accepted.
    return any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS)


def _static_official(href: str) -> bool:
    return ((href.startswith(JCG_PREFIX) and href.endswith(".html"))
            or (href.startswith(MOD_PREFIX) and href.endswith(".pdf")))


class _Section:
    """One SQLite-reconciled section kind: its entries and structural errors."""

    def __init__(self, label, section_attr, entry_attr):
        self.label, self.section_attr, self.entry_attr = label, section_attr, entry_attr
        self.depth = 0
        self.sections = 0
        self.entries = []   # [{"id": str, "links": [[href, rel, text]], "record": [href]}]
        self.errors = []


class _JapanLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.official_links = []
        self.live_section_depth = 0
        self.has_live_feed = False
        self.machine = _Section("machine", MACHINE_SECTION_ATTR, MACHINE_ENTRY_ATTR)
        self.metadata = _Section("metadata", METADATA_SECTION_ATTR, METADATA_ENTRY_ATTR)
        self._li_depth = 0
        self._entry = None
        self._anchor = None

    # The machine section's long-standing names, used by the reconciliation.
    machine_sections = property(lambda self: self.machine.sections)
    machine_entries = property(lambda self: self.machine.entries)
    machine_errors = property(lambda self: self.machine.errors)

    def _open(self):
        return next((s for s in (self.machine, self.metadata) if s.depth), None)

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "section":
            is_live = LIVE_SECTION_CLASS in (d.get("class") or "").split()
            starting = next((s for s in (self.machine, self.metadata)
                             if s.section_attr in d), None)
            current = self._open()
            if starting is not None and self.live_section_depth:
                starting.errors.append(
                    "Japan " + starting.label + " section nested inside the live-links section")
            if is_live and current is not None:
                current.errors.append(
                    "Japan live-links section nested inside the " + current.label + " section")
            if starting is not None and current is not None and starting is not current:
                current.errors.append("Japan " + starting.label + " section nested inside the "
                                      + current.label + " section")
            if current is not None or starting is not None:
                target = current or starting
                if starting is target:
                    target.sections += 1
                target.depth += 1
            elif self.live_section_depth or is_live:
                self.live_section_depth += 1
                self.has_live_feed = True
        current = self._open()
        if current is not None:
            self._section_starttag(current, tag, d)
            return  # Separately reconciled against admitted SQLite, below.
        if self.live_section_depth:
            return  # Separately reconciled against admitted SQLite, below.
        if tag != "a":
            return
        href = d.get("href") or ""
        if _static_official(href):
            self.official_links.append((href, set((d.get("rel") or "").split())))

    def _section_starttag(self, section, tag, d):
        if tag == "li":
            if section.entry_attr in d:
                ident = (d.get(section.entry_attr) or "").strip()
                if self._li_depth:
                    section.errors.append("Japan " + section.label
                                          + " entry nested inside another list item: " + ident)
                elif not ident:
                    section.errors.append("Japan " + section.label
                                          + " entry without a source identity")
                else:
                    self._entry = {"id": ident, "links": [], "record": []}
                    section.entries.append(self._entry)
            self._li_depth += 1
            return
        if tag != "a":
            return
        href = d.get("href") or ""
        if not _official_host(href):
            if self._entry is not None:
                self._entry["record"].append(href)
            return
        if self._entry is None:
            section.errors.append("Official Japan link outside a " + section.label
                                  + " entry in the " + section.label + " section: " + href)
            return
        self._anchor = [href, set((d.get("rel") or "").split()), ""]
        self._entry["links"].append(self._anchor)

    def handle_data(self, data):
        if self._anchor is not None:
            self._anchor[2] += data

    def handle_endtag(self, tag):
        if tag == "a":
            self._anchor = None
        current = self._open()
        if current is not None and tag == "li" and self._li_depth:
            self._li_depth -= 1
            if not self._li_depth:
                self._entry = None
        if tag == "section":
            if current is not None:
                current.depth -= 1
                if not current.depth:
                    self._li_depth, self._entry, self._anchor = 0, None, None
            elif self.live_section_depth:
                self.live_section_depth -= 1


def admitted_jcg_machine_records(db) -> list:
    """Released JCG machine records with an admitted link-only parent.

    Ordered as the renderer orders them (official date, then identity, newest
    first). The parent must carry the same version, text and page hashes the
    record was made from, which is the renderer's own source binding.
    """
    ensure(db)
    uri = Path(db).resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"daily_machine_records", "japan_jcg_source_records"} <= tables:
            return []
        rows = conn.execute(
            "SELECT d.source_identity, j.canonical_official_url, j.publisher_posted_date "
            "FROM daily_machine_records d JOIN japan_jcg_source_records j "
            "ON j.source_identity = d.source_identity "
            "WHERE d.source_family = ? AND d.publication_state = 'released' "
            "AND j.public_scope = 'official_link_only' AND j.official_issuer = ? "
            "AND j.metadata_version_sha256 = d.metadata_version_sha256 "
            "AND j.content_sha256 = d.content_sha256 "
            "AND j.capture_sha256 = d.capture_sha256",
            (MACHINE_FAMILY, MACHINE_ISSUER)).fetchall()
    finally:
        conn.close()
    return sorted(({"source_identity": r[0], "canonical_official_url": r[1],
                    "publisher_posted_date": r[2]} for r in rows),
                  key=lambda r: (r["publisher_posted_date"], r["source_identity"]),
                  reverse=True)


def _reconcile_machine_section(p, admitted) -> list:
    errors = list(p.machine_errors)
    if p.machine_sections > 1:
        errors.append("Expected at most one Japan machine section; found "
                      + str(p.machine_sections))
    by_id = {r["source_identity"]: r for r in admitted}
    ids = [e["id"] for e in p.machine_entries]
    for ident, n in sorted(Counter(ids).items()):
        if n > 1:
            errors.append("Duplicate Japan machine entry: " + ident + " (" + str(n) + ")")
    expected = admitted[:MACHINE_DISPLAY_LIMIT]
    if len(ids) != len(expected):
        errors.append("Japan machine entries: expected " + str(len(expected))
                      + " (min(" + str(MACHINE_DISPLAY_LIMIT) + ", " + str(len(admitted))
                      + " admitted released JCG records)); found " + str(len(ids)))
    if p.machine_sections and not ids:
        errors.append("Japan machine section rendered without any entry")
    for entry in p.machine_entries:
        ident, parent = entry["id"], by_id.get(entry["id"])
        if parent is None:
            errors.append("Unadmitted or held Japan machine record in machine section: " + ident)
            continue
        links = entry["links"]
        if len(links) != 1:
            errors.append("Japan machine entry " + ident + ": expected exactly one official "
                          "link; found " + str(len(links)))
            continue
        href, rel, text = links[0]
        if href != parent["canonical_official_url"]:
            errors.append("Japan machine entry " + ident + ": official link " + href
                          + " differs from admitted canonical "
                          + parent["canonical_official_url"])
        if not {"noopener", "noreferrer"} <= rel:
            errors.append("Missing external-link protection: " + href)
        if " ".join(text.split()) != MACHINE_LINK_TEXT:
            errors.append("Japan machine entry " + ident + ": official link text is not '"
                          + MACHINE_LINK_TEXT + "'")
    if not errors and ids != [r["source_identity"] for r in expected]:
        errors.append("Japan machine entries are not the latest admitted records in "
                      "renderer order: " + ", ".join(ids))
    return errors


def jcg_metadata_parents(db, policy_path=DAILY_POLICY) -> list:
    """Admitted JCG link-only parents eligible for a metadata-only Record.

    The reader ``core.daily_machine_records.load_metadata`` applies the same
    conditions: an ``official_link_only`` parent of the coast guard issuer,
    not excluded by the Daily policy and without a released explanation (the
    guard's own released-record reconciliation, ``admitted_jcg_machine_records``).
    Ordered as the renderer orders them, newest first.
    """
    policy = json.loads(Path(policy_path).read_text(encoding="utf-8"))
    excluded = set(policy["sources"][MACHINE_FAMILY]["excluded_source_identities"])
    explained = {r["source_identity"] for r in admitted_jcg_machine_records(db)}
    ensure(db)
    uri = Path(db).resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                            "AND name='japan_jcg_source_records'").fetchone():
            return []
        rows = conn.execute(
            "SELECT source_identity, canonical_official_url, publisher_posted_date "
            "FROM japan_jcg_source_records WHERE public_scope = 'official_link_only' "
            "AND official_issuer = ?", (MACHINE_ISSUER,)).fetchall()
    finally:
        conn.close()
    return sorted(({"source_identity": r[0], "canonical_official_url": r[1],
                    "publisher_posted_date": r[2]} for r in rows
                   if r[0] not in excluded and r[0] not in explained),
                  key=lambda r: (r["publisher_posted_date"], r["source_identity"]),
                  reverse=True)


def metadata_record_path(identity) -> str:
    """The identity's Record path (core.daily_machine_records.record_path)."""
    return ("record/source-" + hashlib.sha256(
        (MACHINE_FAMILY + ":" + identity).encode()).hexdigest()[:24] + ".html")


def _reconcile_metadata_section(p, eligible) -> list:
    errors = list(p.metadata.errors)
    if p.metadata.sections > 1:
        errors.append("Expected at most one Japan metadata section; found "
                      + str(p.metadata.sections))
    ids = [e["id"] for e in p.metadata.entries]
    if p.metadata.sections and not ids:
        errors.append("Japan metadata section rendered without any entry")
    for ident, n in sorted(Counter(ids).items()):
        if n > 1:
            errors.append("Duplicate Japan metadata entry: " + ident + " (" + str(n) + ")")
    if len(ids) > METADATA_DISPLAY_LIMIT:
        errors.append("Japan metadata entries: at most " + str(METADATA_DISPLAY_LIMIT)
                      + "; found " + str(len(ids)))
    for ident in sorted(set(ids) & {e["id"] for e in p.machine.entries}):
        errors.append("Japan metadata entry also listed as a machine explanation: " + ident)
    by_id = {r["source_identity"]: r for r in eligible}
    for entry in p.metadata.entries:
        ident, parent = entry["id"], by_id.get(entry["id"])
        if parent is None:
            errors.append("Unadmitted, explained or excluded Japan parent in metadata section: "
                          + ident)
            continue
        links = entry["links"]
        if len(links) != 1:
            errors.append("Japan metadata entry " + ident + ": expected exactly one official "
                          "link; found " + str(len(links)))
            continue
        href, rel, text = links[0]
        if href != parent["canonical_official_url"]:
            errors.append("Japan metadata entry " + ident + ": official link " + href
                          + " differs from admitted canonical "
                          + parent["canonical_official_url"])
        if not {"noopener", "noreferrer"} <= rel:
            errors.append("Missing external-link protection: " + href)
        if " ".join(text.split()) != MACHINE_LINK_TEXT:
            errors.append("Japan metadata entry " + ident + ": official link text is not '"
                          + MACHINE_LINK_TEXT + "'")
        if entry["record"] != [metadata_record_path(ident)]:
            errors.append("Japan metadata entry " + ident + ": Record link is not "
                          + metadata_record_path(ident))
    order = [r["source_identity"] for r in eligible if r["source_identity"] in set(ids)]
    if not errors and ids != order:
        errors.append("Japan metadata entries are not in renderer order: " + ", ".join(ids))
    return errors


# Admitted MOD news-feed links are a separate metadata service from the fixed
# reference directories; a live-feed page must say so in every state.
LIVE_FEED_SEPARATE = "The news-feed official-link metadata service is separate"


def held_phrases(live_feed: bool, machine: bool) -> dict:
    """The hold sentences the desk must carry for what it actually publishes.

    Every state still requires an explicit hold: released JCG machine
    explanations replace the all-records hold with the JCG original-text hold,
    and admitted MOD links scope the remaining hold to MOD original text and
    model use. A page that publishes neither keeps the original sentences.
    """
    mapping = {}
    if machine:
        mapping["All Japan production records remain held"] = (
            "Japan Coast Guard original release text remains held")
    elif live_feed:
        mapping["All Japan production records remain held"] = (
            "Japan original-text production records remain held")
    if live_feed:
        mapping["Japan remains shadow-only; no production or model use is authorized"] = (
            "Ministry of Defense original-text and model use remain held")
    elif machine:
        mapping["Japan remains shadow-only; no production or model use is authorized"] = (
            "No Ministry of Defense production or model use is authorized")
    return mapping


def _validate(html: str, db=None):
    errors = []
    p = _JapanLinks()
    p.feed(html)
    p.close()
    counts = Counter(url for url, _ in p.official_links)
    for url in sorted(REVIEWED_LINKS):
        if counts[url] != 1:
            errors.append("Expected exactly one link for " + url
                          + "; found " + str(counts[url]))
    for url in sorted(set(counts) - REVIEWED_LINKS):
        errors.append("Unreviewed official Japan link: " + url)
    for url, rel in p.official_links:
        if not {"noopener", "noreferrer"} <= rel:
            errors.append("Missing external-link protection: " + url)
    for phrase in REQUIRED_TEXT:
        phrase = held_phrases(p.has_live_feed, bool(p.machine_entries)).get(phrase, phrase)
        if phrase not in html:
            errors.append("Missing Japan release qualification: " + phrase)
    if p.has_live_feed and LIVE_FEED_SEPARATE not in html:
        errors.append("Missing Japan release qualification: " + LIVE_FEED_SEPARATE)
    for forbidden in ("state/shadow.db", "text_original", "body_original",
                      'href="archive.html?desk=japan"', "data-reference-list"):
        if forbidden in html:
            errors.append("Japan shadow corpus boundary violated: " + forbidden)
    if db is not None:
        errors.extend(_reconcile_machine_section(p, admitted_jcg_machine_records(db)))
        errors.extend(_reconcile_metadata_section(p, jcg_metadata_parents(db)))
    else:
        if p.machine_sections or p.machine_entries or p.machine_errors:
            errors.append("Japan machine section requires SQLite reconciliation; no database given")
        if p.metadata.sections or p.metadata.entries or p.metadata.errors:
            errors.append("Japan metadata section requires SQLite reconciliation; "
                          "no database given")
    return errors, len(p.machine_entries)


def validate_japan_release_html(html: str, db=None) -> list[str]:
    """Errors for a rendered Japan page; ``db`` reconciles the machine section.

    Without ``db`` a page carrying the machine section is always blocked, so the
    section can never pass merely by being excluded from the static count.
    """
    return _validate(html, db)[0]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--page", type=Path, default=Path("output/japan.html"))
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args(argv)
    machine = 0
    try:
        html = args.page.read_text(encoding="utf-8")
        ensure(args.db)
        if not args.db.is_file():
            raise ValueError("Japan release database not found: " + str(args.db))
        errors, machine = _validate(html, args.db)
        if not errors and LIVE_SECTION_CLASS in html:
            from scripts.verify_japan_mod_official_links import verify
            verify(args.db, args.page)
    except (OSError, UnicodeDecodeError, ValueError, sqlite3.Error) as exc:
        errors = [str(exc)]
    for error in errors:
        print("BLOCKED: " + error)
    if errors:
        return 1
    print("Japan release: 6 JCG + 7 MOD original links, " + str(machine)
          + " admitted JCG machine explanation link(s), boundaries and qualifications verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
