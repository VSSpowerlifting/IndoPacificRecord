"""Editorial narrative pathway; fixtures never constitute human approval."""
import copy
import io
import contextlib
from datetime import date, timedelta
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
from urllib.parse import urlsplit
import tempfile
from types import SimpleNamespace
import unittest
from collections import Counter
from unittest import mock

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape
from core import brief_collection, brief_contract
from core.brief_source_linked import (CHANGED_PREDATES, CHECKS, PREDATES, fingerprint, manuscript_html_errors,
                                      safe_publisher_url, validate_source_linked)
from core.brief_presentation import CHECKS as PRESENTATION_CHECKS, presentation_fingerprint
from core.desk_registry import load_registry
from scripts import author_brief, brief_presentation

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "briefs/what-is-being-built-in-laos.json"


class ReferenceList(HTMLParser):
    """The reference note, each entry's byline line, and its links as (class, href, text)."""

    def __init__(self, page):
        super().__init__()
        self.entries, self.metas, self.note = {}, {}, ""
        self.entry = self.link = self.meta = None
        self.in_note = False
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "li" and (attrs.get("id") or "").startswith("publisher-"):
            self.current = attrs["id"][len("publisher-"):]
            self.entry = self.entries[self.current] = []
        elif attrs.get("class") == "brief-record-meta" and self.entry is not None:
            self.meta = self.current
            self.metas[self.meta] = ""
        elif tag == "a" and self.entry is not None:
            self.link = [attrs.get("class"), attrs.get("href"), ""]
            self.entry.append(self.link)
        elif tag == "p" and attrs.get("class") == "section-note":
            self.in_note = True

    def handle_endtag(self, tag):
        if tag == "li":
            self.entry = self.meta = None
        elif tag == "a":
            self.link = None
        elif tag == "p":
            self.in_note = False

    def handle_data(self, data):
        if self.link is not None:
            self.link[2] += data
        if self.in_note:
            self.note += data
        if self.meta is not None:
            self.metas[self.meta] += data


class SourceLinkedTests(unittest.TestCase):
    def setUp(self):
        self.value = json.loads(SOURCE.read_text())
        self.registry = load_registry()

    def reviewed_fixture(self):
        value = copy.deepcopy(self.value)
        value.update(editorial_status="draft", issue_number=None, approval=None)
        attestation = {"reviewed_by": "Human fixture (simulated only)",
                       "reviewed_on": "2026-10-12", "reference": "test-only attestation",
                       "fingerprint": fingerprint(value)}
        value["policy_ruling"] = dict(attestation)
        value["editorial_review"] = dict(attestation, checks={k: True for k in CHECKS})
        return value

    def render(self, value=None, reference_records=None):
        value = value or self.value
        view = brief_collection.brief_view("fixture", value, desk_names={},
                    state_labels={}, state_order=[], language_label=str)
        view["citation"] = brief_collection.brief_citation(view)
        if reference_records is not None:
            view["reference_records"] = reference_records
        env = Environment(loader=ChoiceLoader([
            DictLoader({"base.html": "{% block hero %}{% endblock %}{% block content %}{% endblock %}",
                        "_atlas.html": "{% macro breadcrumb(items) %}{% endmacro %}"}),
            FileSystemLoader(ROOT / "site/preview/templates")]),
            autoescape=select_autoescape(["html"]))
        env.filters["reader_date"] = str
        env.filters["brief_prose"] = brief_collection.linked_prose
        return env.get_template("brief.html").render(brief=view)

    def test_reference_note_is_true_of_every_entry_it_stands_over(self):
        value = copy.deepcopy(self.value)
        refs = value["publisher_references"]
        # A page fragment is part of the citation: it names the cited page.
        refs[1]["url"] += "#page=141"
        routes = {refs[0]["id"]: "record/cited-fixture.html"}
        page = self.render(value, reference_records=routes)
        self.assertIn('<p class="brief-trail-key"><span>Title</span>'
                      '<span>Who issued and published it</span></p>', page)
        listed = ReferenceList(page)
        self.assertEqual(
            listed.note,
            "Each title links to the cited page. Where a reference also has an IPR "
            "Record link, that link opens IPR's page for the publication. A reference "
            "without one links only to the cited page. Citing a publisher here does "
            "not mean a desk covers it. Where the details for a title begin with "
            "Issuer, the work is that issuer's own account, not independent "
            "confirmation of it.")
        self.assertEqual(list(listed.entries), [ref["id"] for ref in refs])
        for ref in refs:
            expected = [("brief-record-title", ref["url"])]
            if ref["id"] in routes:
                expected.append((None, "../" + routes[ref["id"]]))
            links = listed.entries[ref["id"]]
            self.assertEqual([(kind, href) for kind, href, _ in links], expected, ref["id"])
            self.assertEqual(links[0][2], ref["original_title"] or ref["publisher"], ref["id"])
            self.assertEqual([text for _, _, text in links[1:]],
                             ["IPR Record"] * (len(expected) - 1), ref["id"])
        # A held publisher can have a collected Record that the Brief does not
        # link, so the page never says that none exists.
        for claim in ("without a separate Record", "holds the citation only",
                      "part of IPR's collected records"):
            self.assertNotIn(claim, page)

    def test_every_published_reference_names_issuer_and_publisher_truthfully(self):
        seen = Counter()
        published = 0
        for path in sorted((ROOT / "briefs").glob("*.json")):
            value = json.loads(path.read_text(encoding="utf-8"))
            refs = value.get("publisher_references")
            if value.get("editorial_status") != "approved" or not refs:
                continue
            published += 1
            listed = ReferenceList(self.render(value))
            self.assertEqual(list(listed.metas), [ref["id"] for ref in refs], path.stem)
            for ref in refs:
                line = " ".join(listed.metas[ref["id"]].split())
                issuer, publisher = (" ".join(ref[k].split()) for k in ("issuer", "publisher"))
                parties = (["Issuer and publisher: %s" % issuer] if issuer == publisher
                           else ["Issuer: %s" % issuer, "Publisher: %s" % publisher])
                if urlsplit(ref["url"]).hostname == "indopacificrecord.org":
                    kind, start = "ipr", ["IPR publication " + parties[0]] + parties[1:]
                elif ref["independence"] == "official":
                    kind, start = "issuer", parties
                else:
                    kind, start = "independent", (["Independent publication " + parties[0]]
                                                  + parties[1:])
                if kind == "issuer":  # the tag is followed by a space, not a dot
                    start = " ".join([start[0], *[p + " ·" for p in start[1:]]]) + " "
                else:
                    start = " · ".join(start) + " · "
                with self.subTest(brief=path.stem, reference=ref["id"]):
                    self.assertTrue(line.startswith(start), line)
                    self.assertEqual(line.count(publisher),
                                     start.count(publisher), line)
                    for claim in ("Official source", "Official account",
                                  "Official issuer", "Independent reporting"):
                        self.assertNotIn(claim, line)
                seen[kind] += 1
        self.assertGreaterEqual(published, 14)
        self.assertEqual(set(seen), {"ipr", "issuer", "independent"})

    def test_role_specific_credits_keep_a_single_author(self):
        draft = copy.deepcopy(self.value)
        draft["editorial_status"] = "draft"
        draft["issue_number"] = None
        draft.pop("approval", None)
        draft.pop("editorial_review", None)
        draft.pop("policy_ruling", None)
        draft.pop("research_contributor", None)
        draft["editorial_credits"] = [
            {"role": "Editing", "name": "Dylan Tanzi"},
            {"role": "Research and analysis", "name": "Peter"},
        ]
        self.assertEqual(brief_contract.validate_brief(draft, self.registry), [])
        self.assertEqual(brief_collection.credited_author_names(
            draft, "Benjamin Yang"), ("Benjamin Yang",))
        page = self.render(draft)
        self.assertIn("Edited by", page)
        self.assertIn("Dylan Tanzi", page)
        self.assertIn("Research and analysis by", page)
        self.assertIn("Peter", page)
        self.assertNotIn("By <span class=\"byline-name\">Benjamin Yang and", page)

        bad = copy.deepcopy(draft)
        bad["editorial_credits"][1]["role"] = "Co-author"
        self.assertTrue(any("editorial credit" in p for p in
                            brief_contract.validate_brief(bad, self.registry)))
        duplicate = copy.deepcopy(draft)
        duplicate["editorial_credits"][1]["role"] = "Editing"
        self.assertTrue(any("editorial credit" in p for p in
                            brief_contract.validate_brief(duplicate, self.registry)))

    def test_western_pacific_candidate_has_valid_release_evidence(self):
        candidate = json.loads((ROOT / "briefs/china-western-pacific-deployment-coordination-2026.json").read_text())
        self.assertEqual(candidate["editorial_status"], "approved")
        self.assertEqual(candidate["issue_number"], 23)
        self.assertEqual(candidate["author_name"], "Benjamin Yang")
        self.assertEqual(candidate["editorial_credits"][0]["role"], "Editing")
        self.assertEqual(candidate["editorial_credits"][1]["role"], "Research and analysis")
        self.assertEqual(candidate["editorial_credits"][1]["name"], "Peter Nguyen")
        rendered = self.render(candidate)
        self.assertIn("Research and analysis by Peter Nguyen", rendered)
        self.assertIn('By <span class="byline-name">Benjamin Yang</span>', rendered)
        self.assertNotIn('class="byline-title"', rendered)
        self.assertEqual(validate_source_linked(candidate), [])
        self.assertEqual(brief_contract.validate_brief(candidate, self.registry), [])
        self.assertEqual(validate_source_linked(candidate, release=True), [])
        self.assertEqual(manuscript_html_errors(candidate, self.render(candidate)), [])

    def test_frozen_manuscript_and_seven_associations(self):
        fields = {k: self.value[k] for k in ("title", "dek", "body_paragraphs", "manuscript_sha256")}
        fields["publisher_references"] = [{k: s[k] for k in ("id", "url")}
                                          for s in self.value["publisher_references"]]
        digest = hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True,
                                          separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(digest, "234abf080980e675931ef1b0222e56d1ce8965275a2e5cb3428992aa541fad73")
        self.assertIn("The available sources do not establish any coordination among these events.",
                      self.value["body_paragraphs"][0][0]["text"])
        self.assertNotIn("These events were not coordinated, and the evidence does not suggest otherwise.",
                         self.value["body_paragraphs"][0][0]["text"])
        self.assertEqual(self.value["manuscript_sha256"],
                         "43ec5cc44ba724401235d976c73af6485566026d24114146878e0152cce3d0c1")
        self.assertEqual(len(self.value["body_paragraphs"]), 11)
        self.assertEqual(len(self.value["publisher_references"]), 7)
        self.assertEqual(manuscript_html_errors(self.value, self.render()), [])

    def test_altered_omitted_reordered_duplicated_and_relinked_html_rejected(self):
        html = self.render()
        for broken in (html.replace("On October 8,", "On October 9,"),
                       html.replace('data-manuscript-paragraph="2"', 'data-omitted="2"'),
                       html.replace('aria-label="Article text">',
                                    'aria-label="Article text"><p>Unmarked extra paragraph</p>'),
                       html.replace(self.value["publisher_references"][0]["url"], "https://example.org/other")):
            self.assertTrue(manuscript_html_errors(self.value, broken))
        changed = copy.deepcopy(self.value)
        changed["body_paragraphs"].reverse()
        self.assertTrue(manuscript_html_errors(self.value, self.render(changed)))
        changed = copy.deepcopy(self.value)
        changed["body_paragraphs"].append(changed["body_paragraphs"][0])
        self.assertTrue(manuscript_html_errors(self.value, self.render(changed)))

    def test_owner_signed_exact_release_is_approved_in_the_existing_collection(self):
        self.assertEqual(brief_contract.validate_brief(self.value, self.registry), [])
        self.assertEqual(brief_contract.validate_readiness(self.value, self.registry), [])
        self.assertEqual(self.value["editorial_status"], "approved")
        self.assertEqual(self.value["issue_number"], 18)
        self.assertEqual(self.value["approval"], {
            "approved_by": "Benjamin Yang", "approved_on": "2026-10-13",
            "reference": "https://github.com/VSSpowerlifting/China-Mil-Watch/pull/485#issuecomment-6138538619"})
        collection = author_brief.existing_issues(SOURCE.resolve())
        self.assertNotIn(self.value["issue_number"], [v["issue_number"] for v in collection])
        self.assertEqual(brief_contract.validate_brief(self.value, self.registry,
                                                      collection=collection), [])
        self.assertEqual(self.value["policy_ruling"]["fingerprint"], fingerprint(self.value))
        self.assertEqual(self.value["policy_ruling"]["reviewed_by"], "Benjamin Yang")
        self.assertEqual(self.value["editorial_review"]["fingerprint"], fingerprint(self.value))
        self.assertEqual(self.value["editorial_review"]["reviewed_by"], "Benjamin Yang")
        self.assertEqual(set(self.value["editorial_review"]["checks"]), CHECKS)
        self.assertTrue(all(v is True for v in self.value["editorial_review"]["checks"].values()))
        for field in ("editorial_review", "policy_ruling"):
            changed = copy.deepcopy(self.value)
            changed[field] = None
            self.assertTrue(brief_contract.validate_readiness(changed, self.registry))
        revised = copy.deepcopy(self.value)
        revised["body_paragraphs"][0][0]["text"] += " Unreviewed change."
        self.assertTrue(brief_contract.validate_readiness(revised, self.registry))
        problems = brief_contract.validate_brief(revised, self.registry)
        # No. 18 predates the fingerprint, so no new reply can be recorded for it.
        self.assertEqual([p for p in problems if "changed after it was" in p], [CHANGED_PREDATES])
        # A Brief still awaiting approval can take a new one.
        revised.update(editorial_status="draft", issue_number=None, approval=None)
        told = [p for p in brief_contract.validate_readiness(revised, self.registry)
                if "the text changed after it was reviewed" in p]
        self.assertEqual(told, [
            "the text changed after it was reviewed (recorded %s, current %s); restore the "
            "reviewed text, or prepare a new preview and obtain a new reply"
            % (fingerprint(self.value)[:12], fingerprint(revised)[:12])])

    def test_reviewed_fixture_uses_existing_numbering_not_desk_quotas(self):
        value = self.reviewed_fixture()
        self.assertEqual(brief_contract.validate_readiness(value, self.registry), [])
        approved = brief_contract.approve(value, collection=[{"issue_number": 15}],
                       registry=self.registry, approved_by="Fixture", approved_on="2026-10-12")
        self.assertEqual(approved["issue_number"], 16)
        self.assertEqual(approved["desks"], [])
        self.assertEqual(approved["source_trail"], [])
        with mock.patch.object(author_brief, "read_only", side_effect=AssertionError("no corpus read")):
            self.assertEqual(author_brief.readiness_problems(value, [], ROOT / "pla_watch.db"), [])

    def test_a_new_approval_binds_who_approved_when_and_the_number(self):
        value = brief_contract.approve(self.reviewed_fixture(), collection=[{"issue_number": 15}],
                                       registry=self.registry, approved_by="Owner",
                                       approved_on="2026-10-12")
        self.assertEqual(brief_contract.approval_binding_problems(value), [])
        for changed in (dict(value, issue_number=40),
                        dict(value, approval=dict(value["approval"], approved_by="Other")),
                        dict(value, approval=dict(value["approval"], approved_on="2026-10-13"))):
            self.assertIn("changed after it was approved",
                          " ".join(brief_contract.validate_brief(changed, self.registry)))

    def correction_workspace(self):
        """A fictional approved source-linked Brief with its approved presentation."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp = tmp.name
        briefs = Path(tmp).resolve() / "briefs"
        path, manifest = briefs / "fixture.json", briefs / "presentation" / "fixture.json"
        manifest.parent.mkdir(parents=True)
        posts = Path(tmp) / "posts"
        posts.mkdir()
        (posts / "historical.json").write_text('{"issue_number": 15}', encoding="utf-8")

        def write(target, value):
            target.write_text(json.dumps(value), encoding="utf-8")

        def read(target):
            return json.loads(target.read_text(encoding="utf-8"))

        def run(module, *argv):
            said = io.StringIO()
            with mock.patch.object(author_brief, "BRIEFS_DIR", briefs), \
                 mock.patch.object(author_brief, "POSTS_DIR", posts), \
                 mock.patch.object(author_brief, "number_conflicts", return_value=[]), \
                 mock.patch.object(brief_presentation, "ROOT", briefs.parent), \
                 contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                return module.main(list(argv)), said.getvalue()

        def presentation(command, *options):
            return run(brief_presentation, command, str(manifest), *options)

        def approve(reference, day):
            return run(author_brief, "approve", str(path), "--approved-by", "Owner (fictional)",
                       "--approved-on", day, "--approval-reference", reference)

        def sign_off(day):
            brief, layout = read(path), read(manifest)
            for field in ("editorial_review", "policy_ruling"):
                brief[field].update(fingerprint=fingerprint(brief), reviewed_on=day)
            layout.update(status="approved", approval={
                "reviewed_by": "Owner (fictional)", "reviewed_on": day,
                "reference": "test only", "checks": {k: True for k in PRESENTATION_CHECKS},
                "fingerprint": presentation_fingerprint(layout)})
            write(path, brief)
            write(manifest, layout)

        first = self.reviewed_fixture()
        write(path, first)
        write(manifest, brief_presentation.scaffold(first, "fixture", [
            {"id": "reading-all", "heading": "All of it", "start": 1,
             "end": len(first["body_paragraphs"])}]))
        sign_off("2026-10-12")
        self.assertEqual(approve("first reply", "2026-10-12")[0], 0)
        return SimpleNamespace(briefs=briefs, path=path, manifest=manifest, write=write, read=read,
                               run=run, presentation=presentation, approve=approve, sign_off=sign_off)

    def test_check_gives_a_source_linked_correction_every_refusal_approve_would(self):
        w = self.correction_workspace()
        approved, layout = w.read(w.path), w.read(w.manifest)
        revised = copy.deepcopy(approved)
        revised["body_paragraphs"][0][0]["text"] += " Corrected."
        revised["publisher_references"][0]["verification"]["method"] = "unresolved"
        w.write(w.path, revised)
        self.assertEqual(w.presentation("rebind")[0], 0)
        for command in ("check", "ready"):
            code, said = w.run(author_brief, command, str(w.path))
            self.assertNotEqual(code, 0, said)
            self.assertIn("release requires verified original reference metadata: s1", said)
        # A review recorded for this text is judged as recorded, not stood in for.
        revised["publisher_references"][0]["verification"]["method"] = "publisher"
        revised["editorial_review"].update(fingerprint=fingerprint(revised))
        revised["editorial_review"]["checks"]["rendered_review"] = False
        w.write(w.path, revised)
        w.write(w.manifest, dict(w.read(w.manifest), manuscript_fingerprint=fingerprint(revised)))
        code, said = w.run(author_brief, "check", str(w.path))
        self.assertEqual(code, 1, said)
        self.assertIn("exact-version human editorial/source/rights review", said)
        # A layout that was not moved to the new text.
        w.write(w.manifest, layout)
        del revised["editorial_review"]
        w.write(w.path, revised)
        code, said = w.run(author_brief, "check", str(w.path))
        self.assertEqual(code, 1, said)
        self.assertIn("brief_presentation.py rebind", said)

    def test_an_earlier_source_linked_approval_is_never_sent_for_a_new_reply(self):
        w = self.correction_workspace()
        earlier = w.read(w.path)
        del earlier["approval"]["fingerprint"], earlier["approval"]["cover"]
        w.write(w.path, earlier)
        code, said = w.run(author_brief, "check", str(w.path))
        self.assertEqual(code, 0, said)
        self.assertIn(PREDATES, said)
        code, said = w.approve("cover reply", "2026-10-13")
        self.assertEqual(code, 2, said)
        self.assertIn(PREDATES, said)

        revised = copy.deepcopy(earlier)
        revised["body_paragraphs"][0][0]["text"] += " Corrected."
        w.write(w.path, revised)
        saved = w.path.read_bytes(), w.manifest.read_bytes()
        with self.assertRaises(brief_collection.CollectionError) as caught:
            brief_collection.load_briefs(w.briefs, self.registry)
        messages = [str(caught.exception)]
        for code, said in (w.run(author_brief, "check", str(w.path)),
                           w.run(author_brief, "ready", str(w.path)),
                           w.approve("second reply", "2026-10-13"),
                           w.presentation("rebind"), w.presentation("check"),
                           w.presentation("check", "--release"), w.presentation("digest")):
            self.assertNotEqual(code, 0, said)
            messages.append(said)
        for said in messages:
            self.assertIn(PREDATES, said)
            self.assertNotIn("new reply", said)
            self.assertNotIn("new preview", said)
        self.assertEqual((w.path.read_bytes(), w.manifest.read_bytes()), saved)

    def test_a_correction_starts_from_the_old_presentation_and_needs_a_new_approval(self):
        w = self.correction_workspace()
        briefs, path, manifest = w.briefs, w.path, w.manifest
        write, read, run = w.write, w.read, w.run
        presentation, approve, sign_off = w.presentation, w.approve, w.sign_off
        old, old_layout = read(path), read(manifest)
        code, said = presentation("rebind")
        self.assertEqual(code, 2, said)
        self.assertIn("text has not changed", said)

        # A layout that no longer fits the new text is refused and left alone.
        longer = copy.deepcopy(old)
        longer["body_paragraphs"].append(copy.deepcopy(longer["body_paragraphs"][-1]))
        longer["paragraph_support"].append(copy.deepcopy(longer["paragraph_support"][-1]))
        write(path, longer)
        code, said = presentation("rebind")
        self.assertEqual(code, 2, said)
        self.assertIn("sections omit manuscript paragraphs", said)
        self.assertEqual(read(manifest), old_layout)

        revised = copy.deepcopy(old)
        revised["body_paragraphs"][0][0]["text"] += " Corrected."
        write(path, revised)
        code, said = presentation("check")
        self.assertEqual(code, 2, said)
        self.assertIn("brief_presentation.py rebind briefs/presentation/fixture.json", said)

        def refused():
            with self.assertRaises(brief_collection.CollectionError):
                brief_collection.load_briefs(briefs, self.registry)
            self.assertEqual(presentation("check", "--release")[0], 2)
            saved = path.read_bytes()
            self.assertNotEqual(approve("second reply", "2026-10-13")[0], 0)
            self.assertEqual(path.read_bytes(), saved)

        refused()
        code, said = presentation("rebind")
        self.assertEqual(code, 0, said)
        layout = read(manifest)
        self.assertEqual(layout, dict(old_layout, status="draft", approval=None,
                                      manuscript_fingerprint=fingerprint(revised)))
        self.assertEqual(presentation("check")[0], 0)
        self.assertEqual(presentation("digest")[0], 0)
        self.assertEqual(run(author_brief, "check", str(path))[0], 0)
        refused()
        sign_off("2026-10-13")
        self.assertEqual(presentation("check")[0], 0)
        with self.assertRaises(brief_collection.CollectionError):
            brief_collection.load_briefs(briefs, self.registry)
        code, said = approve("second reply", "2026-10-13")
        self.assertEqual(code, 0, said)
        again = read(path)
        self.assertEqual(again["issue_number"], old["issue_number"])
        self.assertEqual(again["approval"]["replaces"], old["approval"])
        self.assertEqual(len(brief_collection.load_briefs(briefs, self.registry)[0]), 1)
        self.assertEqual(presentation("check", "--release")[0], 0)

        # An approved, unchanged Brief keeps its approved presentation.
        write(manifest, dict(old_layout))
        code, said = presentation("rebind")
        self.assertEqual(code, 2, said)
        self.assertIn("restore this presentation file", said)
        self.assertEqual(read(manifest), old_layout)

    def test_exact_version_review_and_chronology(self):
        for mutate in (
            lambda v: v["body_paragraphs"][0][0].update(text="Different prose"),
            lambda v: v.update(author_name="Different author"),
            lambda v: v["research_contributor"].update(title="Different credit"),
            lambda v: v["publisher_references"][0].update(date="2026-10-13"),
            lambda v: v["publisher_references"][3].update(temporal_role="in-window"),
            lambda v: v.update(week_ending="2026-10-11"),
            lambda v: v["editorial_review"]["checks"].update(original_language=False),
            lambda v: v["policy_ruling"].update(reviewed_on="2026-10-01"),
        ):
            value = self.reviewed_fixture()
            mutate(value)
            self.assertTrue(brief_contract.validate_readiness(value, self.registry))

    def test_reporting_period_may_end_on_any_date_but_stays_seven_days(self):
        def shifted(days):
            value = self.reviewed_fixture()
            for key in ("week_start", "week_ending"):
                value[key] = (date.fromisoformat(value[key]) + timedelta(days=days)).isoformat()
            for source in value["publisher_references"]:
                if source["temporal_role"] == "in-window" and source["date"]:
                    source["date"] = (date.fromisoformat(source["date"]) + timedelta(days=days)).isoformat()
            return value

        for days in range(7):  # every weekday as the final day
            value = shifted(days)
            self.assertEqual(validate_source_linked(value), [], days)
        # A period ending Wednesday, reviewed and ruled that same day, is releasable.
        value = shifted(4)
        for key in ("policy_ruling", "editorial_review"):
            value[key].update(reviewed_on=value["week_ending"], fingerprint=fingerprint(value))
        self.assertEqual(validate_source_linked(value, release=True), [])
        # Review before the period has ended is still refused.
        value["editorial_review"]["reviewed_on"] = value["week_start"]
        self.assertIn("human review/ruling dates conflict with reporting or approval",
                      validate_source_linked(value, release=True))
        for start, end in (("2026-10-04", "2026-10-09"), ("2026-10-04", "2026-10-11"),
                           ("2026-10-10", "2026-10-04"), ("2026-10-04", None)):
            value = copy.deepcopy(self.value)
            value.update(week_start=start, week_ending=end)
            self.assertIn("source-linked reporting period must be seven consecutive days",
                          validate_source_linked(value))

    def test_corpus_briefs_keep_the_saturday_reporting_week(self):
        problems = brief_contract.validate_readiness(
            {"week_start": "2026-10-05", "week_ending": "2026-10-11"}, self.registry)
        self.assertIn("release readiness: use an ordered ISO reporting window ending Saturday",
                      problems)

    def test_missing_malformed_and_synthetic_evidence(self):
        for field, wrong in (("publisher_references", []), ("desks", ["vietnam"]),
                             ("source_trail", [{"record_id": 999999}]),
                             ("coverage_by_desk", {"vietnam": {"records": 1}}),
                             ("synthetic", True), ("body_paragraphs", "not paragraphs"),
                             ("paragraph_support", []), ("title", None),
                             ("evidence_type", "unreviewed-other-type")):
            value = copy.deepcopy(self.value)
            value[field] = wrong
            self.assertTrue(brief_contract.validate_brief(value, self.registry))
        value = copy.deepcopy(self.value)
        value["publisher_references"][0]["record_id"] = 5039
        self.assertTrue(validate_source_linked(value))
        value = copy.deepcopy(self.value)
        value["body_paragraphs"][1][1]["source"] = "missing"
        self.assertTrue(validate_source_linked(value))

    def test_undated_background_is_explicit_and_cannot_supply_an_event_date(self):
        value = copy.deepcopy(self.value)
        source = value["publisher_references"][3]
        source.update(date=None, temporal_role="background")
        self.assertEqual(validate_source_linked(value), [])
        html = self.render(value)
        self.assertIn("Undated", html)
        self.assertIn("Background reference", html)
        self.assertNotIn('datetime="None"', html)
        source["temporal_role"] = "in-window"
        self.assertIn("publisher reference has incorrect chronology", validate_source_linked(value))
        source["temporal_role"] = "background"
        for invalid in ("", "unknown", "2026-02-30", False):
            source["date"] = invalid
            self.assertIn("publisher reference has incorrect chronology", validate_source_linked(value))

    def test_many_publisher_references_and_page_locators_survive_production_template(self):
        draft = copy.deepcopy(self.value)
        draft.update(editorial_status="draft", issue_number=None, approval=None)
        refs = draft["publisher_references"]
        while len(refs) < 32:
            ident = "s%d" % (len(refs) + 1)
            source = copy.deepcopy(refs[0])
            source.update(id=ident,
                          url="https://example.org/download?id=%s#page=4" % ident,
                          original_title="Synthetic fixture " + ident)
            refs.append(source)
            draft["body_paragraphs"][0].append({"text": " Fixture reference.", "source": ident})
            draft["paragraph_support"][0]["sources"].append(ident)
        self.assertEqual(validate_source_linked(draft), [])
        self.assertEqual(brief_contract.validate_brief(draft, self.registry), [])
        rendered = self.render(draft)
        self.assertEqual(manuscript_html_errors(draft, rendered), [])
        self.assertIn("https://example.org/download?id=s32#page=4", rendered)

    def test_safe_urls_and_escaped_prose(self):
        for url in ("javascript:alert(1)", "data:text/html,x", "https://user:pw@example.org/x",
                    "https://example.org:443/x", "https://example.org/\" onmouseover=\"x",
                    "https://example.org\\evil/x", "//example.org/x", "http://example.org/x"):
            self.assertFalse(safe_publisher_url(url), url)
            value = copy.deepcopy(self.value)
            value["publisher_references"][0]["url"] = url
            self.assertTrue(validate_source_linked(value))
        value = copy.deepcopy(self.value)
        value["body_paragraphs"][0][0]["text"] = '<script>alert(1)</script> & "text"'
        html = self.render(value)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_laos_coauthor_byline_cards_and_citation(self):
        html = self.render()
        self.assertIn("By <span class=\"byline-name\">Benjamin Yang and Dylan Tanzi</span></p>", html)
        self.assertEqual(html.count('aria-label="Co-author"'), 2)
        self.assertIn('<p class="brief-author-name">Benjamin Yang</p>', html)
        self.assertIn('<p class="brief-author-name">Dylan Tanzi</p>', html)
        self.assertIn("Founder &amp; Director of Research and Editorial", html)
        self.assertIn("defense, geopolitical risk, and economic security", html)
        self.assertIn("Lead Research Analyst", html)
        self.assertIn("Vietnam Research Desk", html)
        self.assertIn('href="mailto:dt822@georgetown.edu"', html)
        self.assertIn("Benjamin Yang and Dylan Tanzi, “What Is Being Built in Laos?,”", html)
        entry = brief_collection.brief_entry("fixture", self.value)
        self.assertEqual(entry["author_name"], "Benjamin Yang and Dylan Tanzi")
        self.assertEqual(entry["author_names"], ["Benjamin Yang", "Dylan Tanzi"])
        self.assertNotIn("0 cited records", html)
        self.assertNotIn("EDITORIAL STATUS", html)

    def test_source_linked_coauthor_credit_is_validated_narrowly(self):
        # A longer co-author biography is valid only with the explicit,
        # owner-reviewed source-linked credit role; no other free-form keys.
        self.assertEqual(brief_contract.validate_brief(self.value, self.registry), [])
        for field, value in (("email", "javascript:alert(1)"),
                             ("credit_role", "authorish"),
                             ("bio", "x" * 701)):
            changed = copy.deepcopy(self.value)
            changed["research_contributor"][field] = value
            self.assertTrue(brief_contract.validate_brief(changed, self.registry))
        changed = copy.deepcopy(self.value)
        changed["research_contributor"]["unexpected"] = "not allowed"
        self.assertTrue(brief_contract.validate_brief(changed, self.registry))
        changed = copy.deepcopy(self.value)
        changed.pop("evidence_type")
        self.assertTrue(brief_contract.validate_brief(changed, self.registry))

    def test_other_briefs_keep_single_author_presentation(self):
        value = copy.deepcopy(self.value)
        value["research_contributor"]["credit_role"] = "research"
        view = brief_collection.brief_view("fixture", value, desk_names={},
                    state_labels={}, state_order=[], language_label=str)
        self.assertEqual(view["author_name"], "Benjamin Yang")
        self.assertEqual(brief_collection.brief_entry("fixture", value)["author_name"], "Benjamin Yang")
        self.assertEqual(brief_collection.brief_entry("fixture", value)["author_names"], ["Benjamin Yang"])
        html = self.render(value)
        self.assertIn('aria-label="Research contributor"', html)
        self.assertIn('aria-label="Author"', html)
        self.assertNotIn('aria-label="Co-author"', html)

    def test_ordinary_collection_withholds_candidate(self):
        value = copy.deepcopy(self.value)
        value.update(editorial_status="draft", issue_number=None, approval=None)
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "fixture.json").write_text(json.dumps(value))
            published, withheld = brief_collection.load_briefs(Path(directory), self.registry)
            self.assertEqual(published, [])
            self.assertEqual(withheld, ["fixture"])

    def test_approved_fixture_joins_the_existing_catalog_and_feed(self):
        value = brief_contract.approve(self.reviewed_fixture(), collection=[{"issue_number": 15}],
                    registry=self.registry, approved_by="Fixture", approved_on="2026-10-12")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "fixture.json")
            path.write_text(json.dumps(value))
            catalog = brief_collection.load_collection([], self.registry, briefs_dir=Path(directory))
            self.assertEqual(len(catalog.briefs), 1)
            row = catalog.briefs[0]
            self.assertEqual(row["url"], "briefs/fixture.html")
            self.assertEqual(row["issue"], 16)
            self.assertTrue(row["source_linked"])
            self.assertIn("Source-linked editorial analysis", catalog.rows[0]["provenance"])
            feed = brief_collection.build_briefs_feed(catalog.briefs, origin="https://example.org")
            self.assertIn("https://example.org/briefs/fixture.html", feed)
            self.assertIn("    <author><name>Benjamin Yang</name></author>\n"
                          "    <author><name>Dylan Tanzi</name></author>", feed)
            self.assertNotIn("<name>Benjamin Yang and Dylan Tanzi</name>", feed)
            self.assertEqual(manuscript_html_errors(value, self.render(value)), [])
            value["editorial_review"] = None
            path.write_text(json.dumps(value))
            with self.assertRaises(brief_collection.CollectionError):
                brief_collection.load_collection([], self.registry, briefs_dir=Path(directory))

    def test_catalog_describes_publisher_evidence_and_keeps_review_counts_honest(self):
        row = brief_collection.brief_entry("fixture", self.value)
        catalog = brief_collection.Collection(
            rows=({"entry": row, "kind": "brief", "provenance": "Fixture"},),
            briefs=(row,), withheld=(), sidecars={})
        env = Environment(loader=ChoiceLoader([
            DictLoader({"base.html": "{% block hero %}{% endblock %}{% block content %}{% endblock %}{% block after_content %}{% endblock %}",
                        "_plate.html": "{% macro edition_plate(a,b,c) %}{% endmacro %}",
                        "_terrain.html": "{% macro terrain(a,reveal=false) %}{% endmacro %}",
                        "_relief.html": "{% macro region_plate(a) %}{% endmacro %}",
                        "_catalogue_credit.html": "{% macro photo_credit(a) %}{% endmacro %}"}),
            FileSystemLoader(ROOT / "site/preview/templates")]), autoescape=True)
        env.filters["reader_date"] = str
        template = env.get_template("analysis.html")
        def render():
            return template.render(collection=catalog, editions=[], desks={},
                    catalogue_media={}, review_mode=True, collection_name="Indo-Pacific Record Briefs")
        row["is_review"] = True
        html = render()
        # With a source-linked Brief in the collection the catalogue claims
        # only what holds for every Brief: a named author and links to the
        # cited pages. It never says every Brief rests on kept records, names
        # an editor, or cites only a publisher's own site.
        linked = "Each Brief names its author and links to the pages it cites."
        records_only = "Each Brief cites the records it rests on and names its editor."
        boundary = ("A link to a publisher's page belongs to the Brief that cites it. "
                    "It adds no record to a desk and does not change what a desk collects.")
        self.assertIn('<p class="evidence evidence--analysis">Human-controlled analysis</p>', html)
        self.assertIn('<p class="lede">%s</p>' % linked, html)
        self.assertIn(boundary, html)
        self.assertIn("0 published · 1 unapproved review candidate", html)
        self.assertNotIn(records_only, html)
        row["source_linked"] = False
        plain = render()
        self.assertIn('<p class="evidence evidence--analysis">Human-controlled analysis</p>', plain)
        self.assertIn('<p class="lede">%s</p>' % records_only, plain)
        self.assertNotIn(linked, plain)
        self.assertNotIn(boundary, plain)


if __name__ == "__main__":
    unittest.main()
