"""
A native Brief's cover photograph: the gate in `core.brief_cover`.

The rule tests run against a scratch repository, so no real record is touched.
The committed-record tests read the real manifest and derivatives. Rendered
pages are covered in `tests/test_article_media.py`, which already builds the
site once.
"""
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import brief_cover as bcv                              # noqa: E402
from core.mindef_public_boundary import editorial_hold          # noqa: E402
from core.source_terms import required_notice                   # noqa: E402
from scripts.author_brief import shown_cover                    # noqa: E402

SLUG = "trident-resolve-regional-scale-specific-chinese-tasks"
ENTRY_ID = "trident-resolve-basarnas-drone"


class GateRuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="brief-cover-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        ed = self.tmp / bcv.EDITORIAL_ROOT
        (ed / "derivatives").mkdir(parents=True)
        (ed / "x.jpg").write_bytes(b"retained source bytes")
        derivs = []
        for suffix in bcv._DERIVATIVES:
            rel = "derivatives/x" + suffix
            (ed / rel).write_bytes(b"derivative " + suffix.encode())
            derivs.append({"file": rel, "width": 1600, "height": 1067,
                           "sha256": bcv.sha256_file(ed / rel)})
        self.entry = {
            "id": "x", "file": "x.jpg", "sha256": bcv.sha256_file(ed / "x.jpg"),
            "alt": "alt", "caption": "caption", "credit": "c · Public domain · via DVIDS",
            "creator": "c", "license": "Public domain",
            "source_page": "https://www.dvidshub.net/image/1", "source_label": "DVIDS",
            "cover_treatment": "gradient", "derivative_builder": bcv.BUILDER,
            "surfaces": ["article"], "depicts": "event",
            "notice": required_notice({"source_label": "DVIDS"}),
            "derivatives": derivs,
            "match": {"article_urls": [], "categories": [], "threads": [], "editions": [],
                      "routes": [], "briefs": ["s"]}}

    def grant(self, *entries):
        return bcv.brief_cover("s", self.tmp, manifest=list(entries) or [self.entry])

    def changed(self, **over):
        e = copy.deepcopy(self.entry)
        e.update(over)
        return e

    def test_a_complete_entry_is_granted_with_its_three_files(self):
        cover = self.grant()
        self.assertEqual([f["route"] for f in cover["files"]],
                         ["assets/editorial/derivatives/x" + s for s in bcv._DERIVATIVES])
        self.assertTrue(cover["src"]["route"].endswith("-1600.jpg"))
        self.assertEqual(len(cover["webp"]), 2)

    def test_only_the_named_brief_is_granted(self):
        self.assertIsNone(bcv.brief_cover("other", self.tmp, manifest=[self.entry]))

    def test_two_entries_naming_one_brief_are_a_conflict(self):
        self.assertIsNone(self.grant(self.entry, self.changed(id="y")))

    def test_only_public_domain_and_cc_by_are_allowed(self):
        for licence in ("CC BY-SA 4.0", "All rights reserved", ""):
            with self.subTest(licence=licence):
                self.assertIsNone(self.grant(self.changed(license=licence)))
        self.assertEqual(bcv.problem(self.changed(license="CC BY 4.0"), self.tmp),
                         "licence-link-missing")

    def test_a_changed_source_or_derivative_grants_nothing(self):
        ed = self.tmp / bcv.EDITORIAL_ROOT
        (ed / "derivatives/x-800.webp").write_bytes(b"swapped")
        self.assertEqual(bcv.problem(self.entry, self.tmp), "derivative-hash-mismatch:-800.webp")
        (ed / "x.jpg").write_bytes(b"swapped")
        self.assertEqual(bcv.problem(self.entry, self.tmp), "source-hash-mismatch")
        self.assertIsNone(self.grant())

    def test_an_unrecorded_derivative_grants_nothing(self):
        e = self.changed(derivatives=self.entry["derivatives"][:2])
        self.assertEqual(bcv.problem(e, self.tmp), "derivative-unrecorded:-1600.webp")

    def test_a_cover_never_serves_another_surface(self):
        for key in bcv._EXCLUSIVE:
            with self.subTest(match=key):
                e = copy.deepcopy(self.entry)
                e["match"][key] = ["anything"]
                self.assertEqual(bcv.problem(e, self.tmp), "matches-another-surface")
        self.assertEqual(bcv.problem(self.changed(placement="home"), self.tmp),
                         "matches-another-surface")

    def test_a_cover_names_exactly_one_well_formed_brief_slug(self):
        for briefs in (["s", "t"], ["s", "s"], [], [""], ["S"], ["s t"], ["s/../t"],
                       ["-s"], ["s-"], [1], "s", None):
            with self.subTest(briefs=briefs):
                e = copy.deepcopy(self.entry)
                e["match"]["briefs"] = briefs
                self.assertEqual(bcv.problem(e, self.tmp), "brief-slug-invalid")
        e = copy.deepcopy(self.entry)
        e["match"]["briefs"] = ["s", "t"]
        for slug in ("s", "t"):
            with self.subTest(granted_to=slug):
                self.assertIsNone(bcv.brief_cover(slug, self.tmp, manifest=[e]))
        self.assertEqual(bcv.problem(self.changed(match={"briefs": ["s-30"]}), self.tmp), None)

    def test_unknown_treatment_other_builder_and_http_source_grant_nothing(self):
        self.assertEqual(bcv.problem(self.changed(cover_treatment="duotone"), self.tmp),
                         "unknown-treatment")
        self.assertEqual(bcv.problem(self.changed(derivative_builder="scripts/x.py"), self.tmp),
                         "not-a-cover-build")
        self.assertEqual(bcv.problem(self.changed(source_page="http://x.invalid/1"), self.tmp),
                         "source-page-not-https")

    def test_an_incomplete_credit_grants_nothing(self):
        for key in ("alt", "caption", "credit", "creator", "source_page", "source_label"):
            with self.subTest(missing=key):
                self.assertEqual(bcv.problem(self.changed(**{key: ""}), self.tmp),
                                 "incomplete-record:" + key)

    def test_every_treatment_has_a_change_note(self):
        self.assertEqual(set(bcv.TREATMENT_NOTES), {"photograph", "gradient"})
        for note in bcv.TREATMENT_NOTES.values():
            self.assertTrue(note.startswith("Cropped and resized by IPR"))


#: Approvals recorded before an approval stored its own cover and fingerprint.
#: The list is closed: a later approval records both in the Brief itself.
BEFORE = ROOT / "tests" / "fixtures" / "brief_approvals_before_binding.json"
CLOSED_ON = "2026-12-25"
APPROVAL_FIELDS = ("approved_by", "approved_on", "reference")


def approval_record_problems(briefs, before, manifest):
    """Briefs ({slug: sidecar}) that differ from what their approval recorded."""
    problems = []
    for slug in sorted(set(before) - set(briefs)):
        problems.append("%s was approved and is now missing or no longer approved" % slug)
    for slug, sidecar in sorted(briefs.items()):
        approval, pinned = sidecar["approval"], before.get(slug)
        if "fingerprint" in approval:
            record = approval                  # the loader binds this to the text
        elif pinned:
            record = pinned
            if (sidecar["issue_number"] != pinned["issue_number"]
                    or any(approval.get(k) != pinned[k] for k in APPROVAL_FIELDS)):
                problems.append("%s: the number or approval details differ from what was "
                                "recorded" % slug)
        else:
            problems.append("%s: the approval stores no fingerprint; record it with "
                            "scripts/author_brief.py approve" % slug)
            continue
        if editorial_hold(sidecar):
            continue                           # held for rights: no cover is shown
        if "cover" not in record:
            problems.append("%s: the approval records no cover" % slug)
        elif shown_cover(manifest, slug) != record["cover"]:
            problems.append("%s: the cover image, words, licence, or source link differs from "
                            "what its approval recorded. Get the owner's approval for the "
                            "exact image and words, then %s" % (slug, (
                                "run scripts/author_brief.py approve with that reply as the "
                                "reference") if record is approval else (
                                "update this Brief in %s in the same pull request and cite "
                                "the reply there" % BEFORE.relative_to(ROOT))))
    return problems


def approved_briefs():
    found = {}
    for path in (ROOT / "briefs").glob("*.json"):
        sidecar = json.loads(path.read_text(encoding="utf-8"))
        if sidecar.get("editorial_status") == "approved":
            found[path.stem] = sidecar
    return found


class ApprovalRecordTests(unittest.TestCase):
    def test_every_brief_and_cover_matches_its_approval(self):
        before = json.loads(BEFORE.read_text(encoding="utf-8"))
        self.assertEqual([s for s, r in before.items() if r["approved_on"] > CLOSED_ON], [],
                         "This list is closed. Record a new approval with "
                         "scripts/author_brief.py approve.")
        self.assertEqual(approval_record_problems(approved_briefs(), before,
                                                  bcv.load_manifest(ROOT)), [])

    def test_a_difference_from_the_approval_record_is_reported(self):
        manifest = [{"match": {"briefs": ["a"]}, "sha256": "1", "credit": "c", "alt": "x"}]
        cover = shown_cover(manifest, "a")
        approval = {"approved_by": "O", "approved_on": "2026-01-01", "reference": "r"}
        new = {"a": {"issue_number": 2, "approval": dict(approval, fingerprint="f", cover=cover)}}
        old = {"a": {"issue_number": 2, "approval": approval}}
        pinned = {"a": dict(approval, issue_number=2, cover=cover)}
        self.assertEqual(approval_record_problems(new, {}, manifest), [])
        self.assertEqual(approval_record_problems(old, pinned, manifest), [])
        # Every field the page or card prints, or that changes a label. The crop
        # position (`focal`) and the catalogue card's own crop are left out.
        self.assertEqual(shown_cover([dict(manifest[0], focal="0% 0%")], "a"), cover)
        for key in ("sha256", "alt", "caption", "credit", "license", "license_url",
                    "source_page", "notice", "cover_treatment", "date_note", "depicts",
                    "source_label", "creator", "creator_native"):
            swapped = [dict(manifest[0], **{key: "other"})]
            for briefs, before in ((new, {}), (old, pinned)):
                with self.subTest(changed=key, pinned=bool(before)):
                    self.assertIn("cover", approval_record_problems(briefs, before, swapped)[0])
        for field, value in (("approved_by", "Someone"), ("approved_on", "2026-01-02")):
            changed = {"a": {"issue_number": 2, "approval": dict(approval, **{field: value})}}
            with self.subTest(changed=field):
                self.assertTrue(approval_record_problems(changed, pinned, manifest))
        self.assertTrue(approval_record_problems(
            {"a": dict(old["a"], issue_number=3)}, pinned, manifest))
        self.assertIn("no fingerprint", approval_record_problems(old, {}, manifest)[0])
        self.assertIn("missing", approval_record_problems({}, pinned, manifest)[0])
        # A Brief held for rights reasons shows no cover, so none is compared.
        held = {"a": dict(new["a"], source_trail=[{"source_id": "sg_mindef_releases"}])}
        self.assertEqual(approval_record_problems(held, {}, []), [])


class CommittedCoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = bcv.load_manifest(ROOT)
        cls.entry = next(e for e in cls.manifest if e["id"] == ENTRY_ID)

    def test_every_brief_named_by_a_committed_photograph_gets_that_cover(self):
        named = [(slug, e) for e in self.manifest
                 for slug in (e.get("match") or {}).get("briefs") or ()]
        self.assertIn((SLUG, self.entry), named)
        for slug, entry in named:
            with self.subTest(brief=slug, photograph=entry["id"]):
                self.assertIsNone(bcv.problem(entry, ROOT))
                self.assertIsNotNone(bcv.brief_cover(slug, ROOT))

    def test_the_record_carries_its_rights_and_restrictions(self):
        e = self.entry
        self.assertEqual(e["license"], "Public domain")
        self.assertEqual(e["source_page"], "https://www.dvidshub.net/image/9957254")
        self.assertEqual(e["dod_id"], "260921-A-XH946-9505")
        self.assertIn("does not imply or constitute DoW endorsement", e["notice"])
        self.assertIn("G3", e["license_basis"])
        self.assertIn("No Chinese or Singaporean personnel are shown or implied", e["note"])

    def test_g3_covers_editorial_use_and_the_date_conflict_stays_open(self):
        e = self.entry
        # G3 (DECISION_LOG 2026-10-12): editorial and news publication only,
        # without claiming every commercial use is prohibited.
        self.assertIn("editorial and news publication", e["license_basis"])
        self.assertIn("promote IPR is a different use", e["license_basis"])
        self.assertNotIn("not cleared", e["license_basis"])
        # DVIDS gives two dates; both are stated and neither is asserted.
        self.assertIn("21 September 2026 (caption)", e["date_note"])
        self.assertIn("20 September 2026 (date-taken field)", e["date_note"])
        self.assertNotIn("Photographed", e["date_note"])

    def test_the_card_admission_agrees_with_the_cover(self):
        record = json.loads((ROOT / "site/assets/catalogue/admissions.json").read_text())
        card = [r for r in record["entries"] if r.get("source_manifest_id") == ENTRY_ID]
        self.assertEqual(len(card), 1)
        card = card[0]
        for key in ("alt", "caption", "credit", "creator", "license", "license_url",
                    "source_page", "source_label", "date_note", "notice", "cover_treatment"):
            with self.subTest(field=key):
                self.assertEqual(card[key], self.entry[key])
        self.assertEqual(card["change_note"], bcv.TREATMENT_NOTES[self.entry["cover_treatment"]])
        self.assertEqual(card["source_file"],
                         "site/assets/editorial/derivatives/%s-1600.jpg" % ENTRY_ID)

    def test_the_derivatives_match_their_record(self):
        out = subprocess.run([sys.executable, str(ROOT / "scripts/build_brief_cover.py"),
                              "--check"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        expected = sum(len(e.get("derivatives", [])) for e in self.manifest
                       if e.get("derivative_builder") == bcv.BUILDER)
        self.assertEqual(out.stdout.count("ok  "), expected)


if __name__ == "__main__":
    unittest.main()
