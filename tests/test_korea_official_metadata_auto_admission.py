"""Standing-scope synthetic MND metadata checks. No publisher, live DB or HWPX."""
import copy
import hashlib
import io
import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from core import korea_official_metadata_admission as admission
from core.korea_official_live_links import load_live_korea_official_links
from migrations.versions import m0008_korea_official_source_metadata as schema
from migrations.versions import m0011_korea_dapa_metadata_source_separation as dapa_schema
from migrations.versions import m0027_korea_official_link_original_format as format_schema
from migrations.versions import m0028_korea_official_link_text_not_captured as held_schema
from scripts import admit_korea_official_source_metadata as lane


def migrate(conn):
    """The Korea link table exactly as the production migrations leave it."""
    for step in (schema, dapa_schema, format_schema, held_schema):
        step.up(conn)


def packet(ids=None):
    ids = ids or [str(999999901 + n) for n in range(5)]
    result = {
        "schema": "ipr-korea-versioned-production-candidates/1",
        "source_original_count": len(ids), "candidate_count": len(ids),
        "source_git_commit": "b" * 40, "source_db_sha256": "a" * 64,
        "production_import_enabled": False, "approved_count": 0,
        "public_body_count": 0, "model_email_or_publication_authorized": False,
        "reviewer_identity_authenticated": False, "per_source_rights_granted": False,
        "records": [],
    }
    for article_id in ids:
        identity = "korea-policy:" + article_id
        link = admission.PREFIX + article_id
        pins = {
            "original_title_sha256": "1" * 64,
            "original_text_sha256": "2" * 64,
            "publisher_html_sha256": "3" * 64,
            "original_hwpx_sha256": "4" * 64,
        }
        version = hashlib.sha256(admission.canon({
            "source_identity": identity, "source_url": link,
            "published_date": "2026-10-15",
            "original_text_sha256": pins["original_text_sha256"],
            "publisher_html_sha256": pins["publisher_html_sha256"],
            "original_hwpx_sha256": pins["original_hwpx_sha256"],
        })).hexdigest()
        result["records"].append(dict(
            source_identity=identity, canonical_source_url=link,
            publisher_posted_date="2026-10-15", source_slug="kr_policy_mnd_releases",
            institution_id="kr_mnd", publisher_institution_id="kr_policy_briefing",
            authority_tier="B", originality="syndicated", language_tag="ko",
            approved_for_production=False, approved_for_publication=False,
            approved_for_model_or_email=False,
            original_text_included=False, original_title_included=False,
            original_media_included=False, candidate_version_sha256=version,
            editorial_exception=("year_dispute" if article_id == "156785161"
                                 else None), **pins
        ))
    return result


def page_only(article_id, day="2026-10-15", **change):
    """A verified packet item for a release whose text IPR could not capture."""
    identity, link = "korea-policy:" + article_id, admission.PREFIX + article_id
    version = hashlib.sha256(admission.canon({
        "source_identity": identity, "source_url": link, "published_date": day,
        "publisher_html_sha256": "6" * 64, "original_document_format": "not_captured",
    })).hexdigest()
    return dict(dict(
        source_identity=identity, canonical_source_url=link,
        publisher_posted_date=day, source_slug="kr_policy_mnd_releases",
        institution_id="kr_mnd", publisher_institution_id="kr_policy_briefing",
        authority_tier="B", originality="syndicated", language_tag="ko",
        approved_for_production=False, approved_for_publication=False,
        approved_for_model_or_email=False, original_text_included=False,
        original_title_included=False, original_media_included=False,
        publisher_html_sha256="6" * 64, original_document_format="not_captured",
        hold_reason="no_hwpx_attachment", candidate_version_sha256=version), **change)


def korea_index_markers(site):
    """Auto-official rows across the Korea hub and month pages."""
    from core import official_link_index as link_index
    hub = site / link_index.hub_route("korea")
    pages = ([hub] + sorted((site / link_index.month_dir("korea")).glob("*.html"))
             if hub.exists() else [])
    return "".join(p.read_text(encoding="utf-8") for p in pages).count(
        'data-korea-auto-official-link=')


def korea_index_identities(site):
    """Auto-official identities in full-index order: month pages newest first.

    The month pages partition every indexed row in the renderer's canonical
    newest-first order, so their concatenation is the order the desk page's
    bounded list must take its prefix from.
    """
    from core import official_link_index as link_index
    pages = sorted((site / link_index.month_dir("korea")).glob("*.html"),
                   reverse=True)
    return [ident for p in pages for ident in re.findall(
        r'data-korea-auto-official-link="([^"]+)"', p.read_text(encoding="utf-8"))]


class KoreaStandingLinkAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "scratch.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        migrate(self.db)
        self.policy = admission.read_policy()
        self.packet = packet()
        self.stamp = "2026-10-15T20:00:00Z"

    def go(self, p=None):
        result = admission.admit(self.db, p or self.packet, self.policy,
                                 as_of_utc=self.stamp)
        self.db.commit()
        return result

    def test_owner_policy_is_limited_to_five_factual_public_fields(self):
        self.assertEqual(self.policy["public_fields"], admission.FIELDS)
        self.assertTrue(self.policy["automatic_public_official_link_only"])
        for excluded in admission.FLAGS:
            self.assertIs(self.policy[excluded], False)
        self.assertFalse(
            self.policy["independent_human_signoff_required_for_links_only"])

    def test_idempotent_new_links_in_live_metadata_not_articles(self):
        result = self.go()
        self.assertEqual(result["new_official_links_admitted"], 5)
        self.assertEqual(self.go()["unchanged_official_links"], 5)
        rows = load_live_korea_official_links(self.path)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["source_identity"], "korea-policy:999999905")
        self.assertNotIn("title_original", rows[0])
        self.assertNotIn("text_original", rows[0])
        self.assertNotIn("model_id", rows[0])
        self.assertEqual(len(load_live_korea_official_links(
            self.path, exclude={"korea-policy:999999905"})), 4)

    def test_source_version_change_is_held_without_overwrite(self):
        self.go()
        changed = copy.deepcopy(self.packet)
        changed["records"][0]["original_title_sha256"] = "5" * 64
        # Title change cannot change previous admitted source version silently:
        # compare all identity/provenance, including title pin in the live DB.
        with self.assertRaises(admission.MetadataHold):
            self.go(changed)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM korea_official_source_records"
        ).fetchone()[0], 5)

    def test_bad_official_url_and_issuer_refused_atomically(self):
        for field, bad in (("canonical_source_url", "https://bad.example/hi"),
                           ("institution_id", "kr_dapa"),
                           ("approved_for_publication", True),
                           ("original_title_included", True)):
            p = copy.deepcopy(self.packet)
            p["records"][-1][field] = bad
            with self.subTest(field=field), self.assertRaises(admission.MetadataHold):
                self.go(p)
            self.assertEqual(self.db.execute(
                "SELECT COUNT(*) FROM korea_official_source_records"
            ).fetchone()[0], 0)

    def test_false_public_policy_or_unreviewed_body_is_refused(self):
        for key in admission.FLAGS:
            policy = dict(self.policy, **{key: True})
            with self.subTest(key=key), self.assertRaises(admission.MetadataHold):
                admission.admit(self.db, self.packet, policy,
                                as_of_utc=self.stamp)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM korea_official_source_records"
        ).fetchone()[0], 0)

    def test_known_chronology_dispute_kept_off_site(self):
        p = packet(["156785161", "999999901", "999999902",
                    "999999903", "999999904"])
        result = self.go(p)
        self.assertEqual(result["explicit_exception_held"], 1)
        self.assertEqual(len(load_live_korea_official_links(self.path)), 4)
        self.assertNotIn("korea-policy:156785161", [
            x["source_identity"] for x in load_live_korea_official_links(self.path)])

    def test_a_held_release_is_linked_only_on_its_authenticated_page(self):
        for name, item in (
            ("unknown reason", page_only("999999906", hold_reason="something_new")),
            ("unbound page", page_only("999999906", publisher_html_sha256="7" * 64)),
            ("a text hash", page_only("999999906", original_text_sha256="2" * 64)),
            ("a document hash", page_only("999999906", original_pdf_sha256="4" * 64)),
            ("another format", page_only("999999906", original_document_format="pdf")),
            ("another issuer", page_only("999999906", institution_id="kr_dapa")),
            ("a release already staged with its text", page_only("999999905")),
        ):
            with self.subTest(name), self.assertRaises(admission.MetadataHold):
                self.go(dict(self.packet, page_only_links=[item]))
            self.assertEqual(load_live_korea_official_links(self.path), [])
        # The chronology hold stands, whatever its attachment.
        result = self.go(dict(self.packet, page_only_links=[
            page_only("156785161"), page_only("999999906")]))
        self.assertEqual((result["new_official_links_admitted"],
                          result["new_links_without_captured_text"],
                          result["explicit_exception_held"]), (6, 1, 0))
        rows = {r["source_identity"]: r for r in load_live_korea_official_links(self.path)}
        self.assertNotIn("korea-policy:156785161", rows)
        self.assertEqual([i for i, r in rows.items() if r.get("text_not_captured")],
                         ["korea-policy:999999906"])

    def test_text_upgrades_a_link_even_if_the_ministry_moved_the_date(self):
        self.go(dict(self.packet, page_only_links=[page_only("999999906", "2026-10-14")]))
        later = packet([str(999999901 + n) for n in range(6)])
        self.assertEqual(self.go(later)["links_upgraded_with_captured_text"], 1)
        row, = [r for r in load_live_korea_official_links(self.path)
                if r["source_identity"] == "korea-policy:999999906"]
        self.assertEqual(row["published_date"], "2026-10-15")
        self.assertNotIn("text_not_captured", row)

    def test_duplicate_identity_and_boolean_counter_never_publish(self):
        p = copy.deepcopy(self.packet)
        p["records"][1] = p["records"][0]
        with self.assertRaises(admission.MetadataHold):
            self.go(p)
        p = copy.deepcopy(self.packet)
        p["approved_count"] = False
        with self.assertRaises(admission.MetadataHold):
            self.go(p)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM korea_official_source_records"
        ).fetchone()[0], 0)

    def test_generated_real_korea_route_reads_only_live_link_metadata(self):
        # Full site render against a disposable copy of the actual production
        # corpus. This never changes pla_watch.db or tracked output.
        import sys
        from core.korea_reference_gate import ROOT
        sys.path.insert(0, str(ROOT / "site/preview"))
        import generate_preview as gp
        copied_db = Path(self.temp.name) / "production-copy.sqlite"
        from scripts.reconcile_db import read_only
        with read_only(ROOT / "pla_watch.db") as src, sqlite3.connect(copied_db) as out:
            src.backup(out)
        with sqlite3.connect(copied_db) as con:
            migrate(con)
            con.commit()
        # Compare rendered surfaces, not every admitted DB row: a live desk
        # can deliberately display only a bounded recent subset of old links.
        baseline = Path(self.temp.name) / "baseline-site"
        gp.build(baseline, "Korea automatic official metadata", copied_db,
                 snapshot=gp.snapshot_from_corpus(copied_db),
                 site_origin="https://indopacificrecord.org")
        baseline_page = (baseline / "korea.html").read_text(encoding="utf-8")
        existing = load_live_korea_official_links(copied_db)
        self.assertTrue({r["source_identity"] for r in existing}.isdisjoint(
            {r["source_identity"] for r in self.packet["records"]}))
        # One release without captured text, newest of all so the desk lists it.
        held_id = "korea-policy:999999906"
        day = max(r["published_date"] for r in existing)
        with sqlite3.connect(copied_db) as con:
            admission.admit(con, dict(self.packet, page_only_links=[
                page_only("999999906", day)]), self.policy, as_of_utc=self.stamp)
            con.commit()
        target = Path(self.temp.name) / "site"
        gp.build(target, "Korea automatic official metadata", copied_db,
                 snapshot=gp.snapshot_from_corpus(copied_db),
                 site_origin="https://indopacificrecord.org")
        page = (target / "korea.html").read_text(encoding="utf-8")
        self.assertEqual(page.count('data-korea-public-link='), 5)
        self.assertEqual(page.count('data-korea-additional-link='), 9)
        from core import official_link_index as link_index
        self.assertEqual(
            korea_index_markers(target) - korea_index_markers(baseline),
            len(self.packet["records"]) + 1,
            "new admitted metadata must add links to the real rendered index")
        self.assertEqual(
            page.count('data-korea-auto-official-link='),
            min(korea_index_markers(target), link_index.desk_limit("korea")))
        self.assertEqual(
            baseline_page.count('data-korea-auto-official-link='),
            min(korea_index_markers(baseline), link_index.desk_limit("korea")))
        # The desk lists exactly the newest DESK_LINK_LIMIT indexed rows, in
        # index order. Whether a synthetic row dated 2026-10-15 is among them
        # depends on how many real links are newer, so its own rendering is
        # checked where it must always appear: the full index month page.
        indexed = korea_index_identities(target)
        listed = re.findall(r'data-korea-auto-official-link="([^"]+)"', page)
        self.assertEqual(listed, indexed[:link_index.desk_limit("korea")])
        month = (target / link_index.month_route("korea", "2026-10")).read_text(
            encoding="utf-8")
        for record in self.packet["records"]:
            identity = record["source_identity"]
            article_id = identity.rsplit(":", 1)[1]
            with self.subTest(identity=identity):
                self.assertEqual(indexed.count(identity), 1)
                marker = 'data-korea-auto-official-link="%s"' % identity
                self.assertEqual(month.count(marker), 1)
                self.assertIn(admission.PREFIX + article_id, month)
                self.assertIn("MND official press release " + article_id, month)
                if identity in listed:
                    self.assertEqual(page.count(marker), 1)
                    self.assertIn("MND official press release " + article_id, page)
                else:
                    self.assertNotIn(marker, page)
        self.assertIn("Portal posted:", page)
        # The release without text is linked and says so, everywhere it appears.
        held_row = r'<li data-korea-auto-official-link="%s">.*?</li>' % held_id
        held_month = (target / link_index.month_route("korea", day[:7])).read_text("utf-8")
        for name, surface in (("desk", page), ("month", held_month)):
            with self.subTest(surface=name):
                row, = re.findall(held_row, surface, re.S)
                self.assertIn(admission.PREFIX + "999999906", row)
                self.assertIn("Official link only · Text not captured</p>", row)
                self.assertNotIn("record/", row)
                self.assertNotIn("korea-originals/", row)
        for record in self.packet["records"]:
            row, = re.findall(held_row.replace(held_id, record["source_identity"]), month, re.S)
            self.assertNotIn("Text not captured", row)
        self.assertNotIn('data-korea-original-text="%s"' % held_id, page)
        self.assertFalse((target / "korea-originals/999999906.html").exists())
        uncaptured = sum(bool(r.get("text_not_captured"))
                         for r in load_live_korea_official_links(copied_db))
        for name in ("korea.html", "coverage.html"):
            before, after = (int(re.search(r'data-korea-text-missing="(\d+)"', (
                site / name).read_text("utf-8")).group(1)) for site in (baseline, target))
            self.assertEqual(after - before, len(self.packet["records"]) + 1)
            self.assertIn("IPR has not captured the text of %d linked" % uncaptured,
                          (target / name).read_text("utf-8"))
        research = (target / "archive-research-index.json").read_text("utf-8")
        self.assertIn("official:" + held_id, research)
        self.assertIn("IPR has not captured the text of this release", research)
        self.assertNotIn(held_id, (target / "korea.html").read_text("utf-8").split(
            "korea-automatically-admitted-official-links")[0])
        from scripts.verify_korea_official_link_index import verify as verify_index
        verify_index(str(copied_db), str(target))
        for forbidden in ("summary_english", "text_original", "source_git_commit",
                          "original_title_sha256", "original_hwpx_sha256"):
            self.assertNotIn(forbidden, page)

    def test_existing_old_style_database_fails_publication_closed(self):
        old = Path(self.temp.name) / "legacy.sqlite"
        with sqlite3.connect(old) as conn:
            conn.execute("CREATE TABLE articles (id INTEGER)")
        self.assertEqual(load_live_korea_official_links(old), [])

class UnreadableRunExitTests(unittest.TestCase):
    """The lane admits what passed, then fails when the format looks changed."""

    def run_lane(self, unreadable):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db = root / "pla_watch.db"
            sqlite3.connect(db).close()
            output, errors = io.StringIO(), io.StringIO()
            with patch.object(admission, "ROOT", root), \
                    patch.object(lane, "ensure"), patch.object(lane, "apply_all"), \
                    patch.object(lane.stage, "build",
                                 return_value={"unreadable_since": unreadable}), \
                    patch.object(admission, "admit", return_value={"status": "OK"}), \
                    redirect_stdout(output), redirect_stderr(errors):
                code = lane.main(["--source-checkout", tmp, "--production-db", str(db),
                                  "--standing-official-links-approval"])
        return code, json.loads(output.getvalue()), errors.getvalue()

    def test_every_new_release_failing_exits_nonzero_and_names_the_check(self):
        code, receipt, errors = self.run_lane(
            {"reasons": ["korea_original_hwpx_replay_failed",
                         "korea_original_pdf_replay_failed"], "releases": 9})
        self.assertEqual((code, receipt["status"]), (lane.UNREADABLE_EXIT, "OK"))
        self.assertIn("::error::", errors)
        self.assertIn("9 releases", errors)
        self.assertIn("(korea_original_hwpx_replay_failed, "
                      "korea_original_pdf_replay_failed)", errors)
        flow = (Path(__file__).resolve().parents[1] / ".github/workflows"
                / "korea_verified_official_link_production.yml").read_text(encoding="utf-8")
        self.assertIn('if [ "$status" = %d ]; then' % lane.UNREADABLE_EXIT, flow)
        self.assertIn('echo "unreadable=true" >> "$GITHUB_OUTPUT"', flow)
        published, final = flow.split("if: steps.admit.outputs.unreadable == 'true'")
        self.assertIn("git push origin HEAD:main", published)
        self.assertEqual(final.split(), ["run:", "exit", "1"])

    def test_an_ordinary_run_exits_zero(self):
        self.assertEqual(self.run_lane(None),
                         (0, {"status": "OK", "unreadable_since": None}, ""))


if __name__ == "__main__":
    unittest.main()
