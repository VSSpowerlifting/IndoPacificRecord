"""Read permitted shared Daily Record components."""
import hashlib
import json

from scripts.reconcile_db import read_only
from core import daily_record_originals
from core.daily_sources import SOURCES, source_for
from core.record_corrections import (apply as apply_correction, load_corrections,
                                     load_withdrawals, publishing_withdrawals)
from core.mindef_permissions import MINDEF_SOURCE_SLUG
from processing.daily_intake import load_policy, policy_binding, validate_output


def _released_visibility_policy(family, policy):
    """Permitted presentation policy for a previously *released* machine Record.

    Singapore's first one-item pilot can stop new model attempts and unattended
    admission while retaining separately authorized public display. The row
    must still carry the hash of the EXACT full-release policy: normalize only
    those two stopped switches and change no owner decision, source exclusion,
    or limit. Any other policy drift fails the usual digest validation.

    Public explanation permission is always an explicit visibility gate;
    source integrity, parent holds, and per-identity exclusions still apply.
    Other desks retain their existing all-three-switch contract.
    """
    if not policy["public_machine_explanation"]:
        return None
    if policy["private_model_processing"] and policy["unattended_release"]:
        return policy
    if (family == "sg_mindef_releases"
            and not policy["private_model_processing"]
            and not policy["unattended_release"]):
        return {**policy, "private_model_processing": True,
                "unattended_release": True}
    return None


def load(db_path, withdrawn=None):
    """Released explanations, less ``withdrawn`` (default: what this run leaves off)."""
    withdrawn = publishing_withdrawals() if withdrawn is None else withdrawn
    policy = load_policy()
    result = []
    pins = daily_record_originals.load_pins()
    corrections = load_corrections()
    with read_only(str(db_path)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='daily_machine_records'").fetchone():
            return []
        has_originals = daily_record_originals.is_already_applied(conn)
        from processing.daily_intake import PUBLIC_FIELDS
        columns = ["categories_json" if k == "categories" else k for k in PUBLIC_FIELDS]
        for values in conn.execute("SELECT " + ",".join(columns) + " FROM daily_machine_records WHERE publication_state='released'"):
            r = dict(zip(PUBLIC_FIELDS, values))
            family = r["source_family"]
            source = source_for(family)
            if source is None:
                continue
            p = policy["sources"][family]
            if r["source_identity"] in p["excluded_source_identities"]:
                continue
            display_policy = _released_visibility_policy(family, p)
            if display_policy is None:
                continue
            if (family == "sg_mindef_releases" and display_policy is not p
                    and r["policy_sha256"] != policy_binding(display_policy)):
                # A policy change outside the exact processing-pause transition
                # is a withdrawal from the reader, never a site-render crash.
                continue
            r["categories"] = json.loads(r["categories"])
            r["model_flagged"] = bool(r["model_flagged"])
            validate_output(r, family, display_policy, released=True)  # published record: historical pairs stay readable
            if source.parent:
                # Source-owned parent (DAPA: Korea official link); same version
                # by candidate, text and page hashes, else the record is withheld.
                parent = source.parent_link(conn, r["source_identity"])
                link = parent and (parent["canonical_official_url"], parent["publisher_posted_date"],
                                   parent["metadata_version_sha256"])
                if not parent or any(parent[k] != r[k] for k in ("content_sha256", "capture_sha256")):
                    continue
            else:
                link = conn.execute("SELECT canonical_official_url,publisher_posted_date,"
                    "metadata_version_sha256,official_publisher FROM regional_official_source_links "
                    "WHERE source_family=? AND source_identity=?", (family, r["source_identity"])).fetchone()
            if (not link or link[2] != r["metadata_version_sha256"]
                    or link[0] in withdrawn):
                continue
            if source.release_hold():
                continue
            # An owner-approved correction replaces the explanation only while
            # it matches this signed row; on any drift the Record is withheld
            # and falls back to its metadata page (core/record_corrections.py).
            r = apply_correction(r, corrections, lambda row: validate_output(
                row, family, display_policy, released=True))
            if r is None:
                continue
            path = record_path(family, r["source_identity"])
            original = None
            if has_originals and family == daily_record_originals.AFP:
                component = daily_record_originals.stored_component(conn, family, r["source_identity"])
                if component:
                    parent = daily_record_originals.released_parent(conn, family, r["source_identity"])
                    if parent and daily_record_originals.permitted(component, parent, pins):
                        original = component
            result.append({**r, "original_title": original["title_original"] if original else None,
                           "original_text": original["text_original"] if original else None,
                           "record_path": path, "source_label": source.label,
                           "url": link[0], "published_date": link[1],
                           "publisher": source.publisher,
                           "issuer": source.public_issuer, "desk_id": source.desk_id,
                           "machine_only": True})
    return sorted(result, key=lambda r: (r["published_date"], r["source_identity"]), reverse=True)


# Admitted parent stores. The regional families share a table, but its
# reader verifies the fields and canonical URL under each source's contract.
_PARENT_TABLES = {"sg_mindef_releases": "singapore_mindef_source_records",
                  "jp_jcg_press_en": "japan_jcg_source_records",
                  "us_uscc_press_en": "uscc_press_source_records"}
_REGIONAL_DESKS = ("philippines", "indonesia")
METADATA_FAMILIES = (*_PARENT_TABLES, "ph_afp_articles", "ph_nsc_official_statements",
                     "id_kemhan_news")


def record_path(family, identity):
    return ("record/source-" + hashlib.sha256((family + ":" + identity).encode()).hexdigest()[:24]
            + ".html")


def metadata_label(family, identity, day):
    """Neutral IPR heading, never the publisher's headline (parents hold only its hash)."""
    if family == MINDEF_SOURCE_SLUG:
        from core.mindef_permissions import mindef_metadata_label
        return mindef_metadata_label(identity)
    if family == "jp_jcg_press_en":
        return "Source metadata — Japan Coast Guard record %s" % identity.split(":", 1)[-1]
    if family == "ph_afp_articles":
        return "Source metadata — AFP release %s" % identity.split(":", 1)[-1]
    return "Source metadata — %s release of %s" % (source_for(family).label, day)


def _metadata_parents(conn):
    from core.regional_official_link_render import read_daily_metadata_parents
    from core.regional_official_link_release import TABLE
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for family, table in _PARENT_TABLES.items():
        if table in tables:
            source = source_for(family)
            for (identity,) in conn.execute("SELECT source_identity FROM " + table):
                parent = source.parent_link(conn, identity)
                if parent:
                    yield family, identity, parent
    if TABLE in tables:
        for desk in _REGIONAL_DESKS:
            for parent in read_daily_metadata_parents(conn, desk):
                yield parent["source_family"], parent["source_identity"], parent


def load_metadata(db_path, explained=(), withdrawn=None):
    """One metadata-only Record per admitted link-only parent with no released explanation.

    Source-specific readers verify the official-link scope and provenance.
    AFP’s machine-publication exclusion does not withdraw admitted metadata.
    Nothing but the canonical URL, the publisher-stated date and source labels
    leaves the database: no title, text, summary or category.
    """
    from core.mindef_public_boundary import HELD_IDENTITIES
    from core.mindef_permissions import source_link_approved
    withdrawn = publishing_withdrawals() if withdrawn is None else withdrawn
    policy = load_policy()
    explained = set(explained)
    result = []
    with read_only(str(db_path)) as conn:
        for family, identity, parent in _metadata_parents(conn):
            source = source_for(family)
            machine_excluded = identity in policy["sources"][family]["excluded_source_identities"]
            if ((family != "ph_afp_articles" and machine_excluded)
                    or (family, identity) in explained or source.release_hold()
                    or (family == MINDEF_SOURCE_SLUG and identity in HELD_IDENTITIES)):
                continue
            url = parent["canonical_official_url"]
            if url in withdrawn or not source_link_approved(family, url):
                continue
            day = parent["publisher_posted_date"]
            result.append({
                "source_family": family, "source_identity": identity,
                "record_path": record_path(family, identity),
                "source_label": source.label, "url": url,
                "published_date": day, "publisher": source.publisher,
                "issuer": source.public_issuer, "desk_id": source.desk_id,
                "metadata_label": metadata_label(family, identity, day),
                "metadata_version_sha256": parent["metadata_version_sha256"],
                "metadata_only": True, "machine_only": False})
    return sorted(result, key=lambda r: (r["published_date"], r["source_identity"]), reverse=True)


def load_all(db_path, withdrawn=None):
    """Every Daily Record page: released explanations, then metadata-only parents.

    Exactly one entry per Record path. An identity whose explanation is held,
    withdrawn or stale falls back to its metadata page at the same URL.
    """
    machine = load(db_path) if withdrawn is None else load(db_path, withdrawn)
    metadata = load_metadata(db_path, {(r["source_family"], r["source_identity"]) for r in machine},
                             withdrawn)
    records = machine + metadata
    paths = [r["record_path"] for r in records]
    if len(paths) != len(set(paths)):
        raise ValueError("daily_record_path_collision")
    return sorted(records, key=lambda r: (r["published_date"], r["source_identity"]), reverse=True)


#: Families whose explanation covers points chosen from a release: two facts the
#: model selects, or the claims that pass every check. Their explanation pages,
#: cards and lists say so.
SELECTED_POINTS_FAMILIES = frozenset(
    family for family, source in SOURCES.items() if source.quality in (
        "processing.claim_grounding:claims_quality",
        "processing.daily_intake:english_official_quality",
        "processing.indonesia_quality:quality_check",
        "processing.korea_dapa_quality:quality_check"))
#: Said on such a family's Archive rows. scripts/publish_site.py ignores it when
#: it compares rows.
SELECTED_POINTS_ROW = " Covers selected points only."


def archive_rows(records):
    from core.archive_research import projection, ORIGIN
    for r in records:
        ipr_url = ORIGIN + "/" + r["record_path"]
        if r.get("metadata_only"):
            # Link metadata only: no summary or text may cross this boundary, and
            # a MINDEF official URL never appears inside prose.
            citation = ("Indo-Pacific Record source metadata for " + r["source_identity"]
                        + " (source published " + r["published_date"] + "). " + ipr_url)
            yield projection(id="metadata:" + r["source_family"] + ":" + r["source_identity"],
                title=r["metadata_label"], original_title=None, summary=None,
                date=r["published_date"], date_kind="source-stated publication",
                desks=[r["desk_id"]], source=r["source_label"],
                # Kemhan's news is its own institutional writing, so the Archive
                # lists the ministry as issuer or author, as it does for Kemhan's
                # explained Records. No other family borrows its publisher here.
                issuer=r["issuer"] or (r["publisher"] if r["source_family"] == "id_kemhan_news"
                                       else None),
                record_type="official_link",
                processing="Official-link metadata only; no source text or machine explanation. Not independent verification.",
                ipr_url=ipr_url, source_url=r["url"], citation=citation)
            continue
        official_title = r.get("original_title")
        citation = ("Indo-Pacific Record machine explanation of " + r["source_identity"] + ". " + r["url"])
        if official_title:
            citation = (f'{r["publisher"]}. “{official_title}.” {r["published_date"]}. '
                        f'Indo-Pacific Record, {ipr_url}. Official source {r["url"]}.')
        if r["source_family"] == MINDEF_SOURCE_SLUG:
            # MINDEF official URLs are published only as exact link values
            # (source_url here, the anchor on the Record page), never inside
            # prose: the release boundary rejects embedded URLs wholesale.
            citation = ("Indo-Pacific Record machine explanation of MINDEF release "
                        + r["source_identity"] + ". " + ipr_url)
        correction = r.get("correction")
        processing = "Machine-generated; not human-reviewed. Official account, not independent verification."
        if correction:
            citation = ("Indo-Pacific Record corrected explanation of " + r["source_identity"]
                        + " (corrected " + correction["date"] + "). " + r["url"])
            processing = ("Machine explanation corrected against the original source by IPR's editor on "
                          + correction["date"] + " (AI-assisted, human-approved). "
                          "Official account, not independent verification.")
        if r["source_family"] in SELECTED_POINTS_FAMILIES:
            processing += SELECTED_POINTS_ROW
        yield projection(id="machine:" + r["source_identity"],
            title=official_title or r["source_label"] + (" official source — corrected explanation"
                                                         if correction else " official source — machine explanation"),
            original_title=official_title,
            summary=r["summary"], date=r["published_date"], date_kind="source-stated publication",
            desks=[r["desk_id"]], source=r["source_label"], issuer=r["publisher"],
            record_type="machine_explanation", processing=processing,
            ipr_url=ipr_url, source_url=r["url"], citation=citation)


def editorial_candidates(db_path, start, cutoff, *, limit=2):
    """Existing Sunday supplemental contract, machine-labeled, no originals.

    These are leads for human source verification, never a human source review
    receipt or an automatically approved Brief citation.

    A withdrawn Record is never offered. The configured list is read directly,
    because drafting does not run as the publisher.
    """
    if limit <= 0:
        return []
    limit = min(2, limit)
    result = []
    for r in load(db_path, load_withdrawals()):
        if r["desk_id"] != "philippines" or not start <= r["published_date"] <= cutoff:
            continue
        ident = "PH-DAILY-" + r["source_label"] + "-" + r["content_sha256"][:24]
        result.append(dict(id=ident, desk="philippines", source_name=r["source_label"],
            source_url=r["url"], published_date=r["published_date"], language="en",
            title_original="", source_kind="published-machine-explanation",
            state_commit=r["source_git_commit"], source_content_sha256=r["content_sha256"],
            hash_rule="sha256-utf8-original-body", summary=r["summary"],
            caveats=["Machine-generated reading; verify the official original before human Brief approval.",
                     "An institutional account is not independent validation of events."],
            topics=r["categories"], status="unapproved-source-linked-editorial-candidate",
            copy_scope="private-model-drafting-only-no-source-body"))
        if len(result) >= limit:
            break
    return result
