"""Same-day and missed U.S. listing observations converge without loss.

The preservation steps are executed exactly as written in the workflows, against
a local bare repository. Identities, dates and listing digests of 16 December
2026 are the public ones; no publisher is contacted.
"""
import copy
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest import mock

from core import us_treasury_official_metadata as treasury_core
from core import uscc_official_metadata as uscc_core
from core.us_bis_authenticated_metadata import load_public_links
from scripts import admit_us_bis_scheduled_metadata as bis_cli
from scripts import admit_us_treasury_official_metadata as treasury_cli
from scripts import admit_uscc_official_metadata as uscc_cli
from scripts import attest_us_bis_scheduled_receipt as attestation
from scripts import us_listing_observations as listings
from tests.test_us_bis_homepage_metadata import DOTTED
from tests.test_us_bis_homepage_receipt import packet as bis_packet
from tests.test_us_bis_scheduled_receipt_attestation import run_metadata
from tests.test_us_treasury_official_metadata_admission import packet as treasury_packet
from tests.test_uscc_official_metadata_admission import packet as uscc_packet

ROOT = Path(__file__).resolve().parents[1]
SLUG = "VSSpowerlifting/IndoPacificRecord"
TOKEN = "synthetic"


def step_script(workflow, step):
    """The literal shell of one named workflow step."""
    lines = (ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8").splitlines()
    at = next(i for i, line in enumerate(lines) if line.strip() == "- name: " + step)
    at = next(i for i in range(at, len(lines)) if lines[i].strip() == "run: |")
    indent = len(lines[at]) - len(lines[at].lstrip())
    body = []
    for line in lines[at + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line)
    return textwrap.dedent("\n".join(body))


def git(path, *args, **env):
    return subprocess.check_output(
        ["git", "-C", str(path), "-c", "user.name=test", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        stderr=subprocess.DEVNULL, env={**os.environ, **env}).decode()


def rows(template, identities):
    out = []
    for slug, day in identities:
        row = copy.deepcopy(template)
        row["source_identity"] = row["source_identity"].split(":")[0] + ":" + slug
        row["canonical_official_url"] = row["canonical_official_url"].rsplit("/", 1)[0] + "/" + slug
        row["publisher_posted_date"] = day
        out.append(row)
    return sorted(out, key=lambda r: (r["publisher_posted_date"], r["source_identity"]), reverse=True)


def observation(base, day, digest, identities):
    made = copy.deepcopy(base())
    made.update(observed_on_utc=day, official_listing_sha256=digest,
                rows=rows(made["rows"][0], identities))
    made["visible_dated_rows"] = len(made["rows"])
    return made


def encoded(made):
    return json.dumps(made, sort_keys=True, separators=(",", ":")) + "\n"


# 16 December 2026, as published. The digest rejected at 21:01Z (run
# 49903532053) is the digest preserved on 17 and 18 December.
TREASURY_MORNING = ("c07310b592099f02d404b44410a93879e543f2995262f024320efddd85ea8a76", [
    ("sb0713", "2026-12-15"), ("sb0712", "2026-12-15"), ("sb0711", "2026-12-15"),
    ("sb0710", "2026-12-10"), ("sb0709", "2026-12-09"), ("sb0708", "2026-12-09"),
    ("sb0707", "2026-12-08"), ("sb0706", "2026-12-08"), ("sb0705", "2026-12-07"),
    ("sb0704", "2026-12-04")])
TREASURY_EVENING = ("5894a83aa66e340d977e5f45b5a6e4a94a165f2b46b64ebff7dce3d3145e8624", [
    ("sb0717", "2026-12-16"), ("sb0716", "2026-12-16"), ("sb0715", "2026-12-16"),
    ("sb0714", "2026-12-16")] + TREASURY_MORNING[1][:6])
# USCC serves different bytes on every read of an unchanged list (run 49895339527).
USCC_LIST = [("press-release-example-appointment", "2026-12-10"),
             ("press-release-example-report", "2026-09-22")]
USCC_MORNING = ("b2fb5b72a47f9a9922e84ee8771830f753b64713ad125996e7a9d29b2ea754d8", USCC_LIST)
USCC_EVENING = ("314d0f81030e7d7f47228936ca152ba1d7aa2f88e145bdc51bdf887b29f9077c", USCC_LIST)

FAMILIES = {
    "uscc": dict(workflow="uscc_press_metadata_shadow.yml", branch="shadow/uscc-press",
                 step="Preserve each actual UTC listing observation as append-only Git state",
                 capture="uscc-new.json", base=uscc_packet,
                 cli=uscc_cli, hold=uscc_core.USCCAdmissionHold,
                 table="uscc_official_source_records"),
    "treasury": dict(workflow="us_treasury_press_metadata_shadow.yml",
                     branch="shadow/us-treasury-press",
                     step="Append genuine daily UTC metadata observation in Git history",
                     capture="treasury-today.json",
                     base=treasury_packet, cli=treasury_cli,
                     hold=treasury_core.TreasuryAdmissionHold,
                     table="treasury_official_source_records"),
    "bis": dict(workflow="us_bis_homepage_metadata_shadow.yml",
                branch="shadow/us-bis-homepage",
                step="Append immutable genuine UTC scheduled observation to Git",
                capture="bis-today.json", base=bis_packet,
                table="bis_authenticated_official_source_records"),
}


class Shadow(unittest.TestCase):
    """One local 'GitHub' holding main and a shadow branch."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.bare = self.tmp / "remote.git"
        seed = self.tmp / "seed"
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        git(seed, "commit", "-q", "--allow-empty", "-m", "main")
        subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(self.bare)], check=True)
        self.workspace = self.tmp / "workspace"
        self.workspace.mkdir()
        (self.workspace / "repo").symlink_to(ROOT)
        tools = self.tmp / "bin"
        tools.mkdir()
        (tools / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)
        (tools / "python").chmod(0o755)
        self.runs = 0
        self.db = self.tmp / "production.db"
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("CREATE TABLE unrelated (kept TEXT)")

    def capture(self, family, made, *, run_id=None):
        """Run the real preservation step for one capture."""
        spec = FAMILIES[family]
        self.runs += 1
        temp = self.tmp / ("runner-%d" % self.runs)
        temp.mkdir()
        (temp / spec["capture"]).write_text(encoded(made), encoding="utf-8")
        (temp / "bis-utc-day").write_text(made["observed_on_utc"] + "\n")
        url = "https://x-access-token:%s@github.com/%s.git" % (TOKEN, SLUG)
        done = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c",
             step_script(spec["workflow"], spec["step"])],
            cwd=self.workspace, capture_output=True, text=True, env={
                **os.environ, "PATH": "%s:%s" % (self.tmp / "bin", os.environ["PATH"]),
                "PYTHONDONTWRITEBYTECODE": "1", "RUNNER_TEMP": str(temp),
                "GITHUB_WORKSPACE": str(self.workspace), "GITHUB_REPOSITORY": SLUG,
                "GH_TOKEN": TOKEN, "GITHUB_EVENT_NAME": "schedule",
                "GITHUB_RUN_ID": str(run_id or self.runs), "GITHUB_RUN_ATTEMPT": "1",
                "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.file://%s.insteadOf" % self.bare,
                "GIT_CONFIG_VALUE_0": url})
        return done

    def kept(self, family):
        ref = FAMILIES[family]["branch"]
        names = git(self.bare, "ls-tree", "-r", "--name-only", ref, "observations/").split()
        return {Path(n).name: git(self.bare, "show", ref + ":" + n) for n in names}

    def commits(self, family):
        return int(git(self.bare, "rev-list", "--count", FAMILIES[family]["branch"]))

    def checkout(self, family):
        self.runs += 1
        target = self.tmp / ("checkout-%d" % self.runs)
        subprocess.run(["git", "clone", "-q", "--single-branch", "--branch",
                        FAMILIES[family]["branch"], str(self.bare), str(target)], check=True)
        return target

    def admit(self, family):
        return FAMILIES[family]["cli"].run(self.checkout(family), self.db)

    def links(self, family):
        with closing(sqlite3.connect(self.db)) as con:
            return dict(con.execute("SELECT source_identity,publisher_posted_date FROM "
                                    + FAMILIES[family]["table"]))


class SameDayObservations(Shadow):
    def test_16_december_treasury_second_listing_keeps_four_new_releases(self):
        morning = observation(treasury_packet, "2026-12-16", *TREASURY_MORNING)
        evening = observation(treasury_packet, "2026-12-16", *TREASURY_EVENING)
        self.assertEqual(self.capture("treasury", morning).returncode, 0)
        done = self.capture("treasury", evening)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        kept = self.kept("treasury")
        self.assertEqual(kept["2026-12-16.json"], encoded(morning))
        self.assertEqual(sorted(kept.values()), sorted([encoded(morning), encoded(evening)]))
        self.assertEqual(self.admit("treasury")["new_official_metadata_records"], 14)
        self.assertIn("us-treasury-press:sb0714", self.links("treasury"))

    def test_16_december_uscc_volatile_page_bytes_do_not_fail_the_run(self):
        morning = observation(uscc_packet, "2026-12-16", *USCC_MORNING)
        evening = observation(uscc_packet, "2026-12-16", *USCC_EVENING)
        self.assertEqual(self.capture("uscc", morning).returncode, 0)
        done = self.capture("uscc", evening)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.kept("uscc")["2026-12-16.json"], encoded(morning))
        self.assertEqual(len(self.kept("uscc")), 2)
        self.assertEqual(self.admit("uscc")["new_official_metadata_records"], 2)
        self.assertEqual(self.admit("uscc")["new_official_metadata_records"], 0)

    def test_identical_second_listing_is_a_no_op(self):
        for family, spec in FAMILIES.items():
            with self.subTest(family=family):
                made = spec["base"]()
                self.assertEqual(self.capture(family, made).returncode, 0)
                before = (self.kept(family), self.commits(family))
                self.assertEqual(self.capture(family, made).returncode, 0)
                self.assertEqual((self.kept(family), self.commits(family)), before)

    def test_replaying_the_evening_listing_adds_nothing(self):
        for spec in (TREASURY_MORNING, TREASURY_EVENING, TREASURY_EVENING, TREASURY_MORNING):
            done = self.capture("treasury", observation(treasury_packet, "2026-12-16", *spec))
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((len(self.kept("treasury")), self.commits("treasury")), (2, 2))
        self.assertEqual(self.admit("treasury")["new_official_metadata_records"], 14)
        again = self.admit("treasury")
        self.assertEqual((again["new_official_metadata_records"], again["held_identities"]), (0, []))

    def test_no_news_day_and_missed_days_converge(self):
        self.capture("treasury", observation(treasury_packet, "2026-12-16", *TREASURY_MORNING))
        self.admit("treasury")
        self.capture("treasury", observation(treasury_packet, "2026-12-17", *TREASURY_MORNING))
        self.assertEqual(self.admit("treasury")["new_official_metadata_records"], 0)
        # 18 December is never captured; the next capture still carries its news.
        self.capture("treasury", observation(treasury_packet, "2026-12-19", *TREASURY_EVENING))
        self.assertEqual(self.admit("treasury")["new_official_metadata_records"], 4)


class ImporterOrderAndHolds(Shadow):
    def history(self, family, files):
        """A checkout whose observations/ holds exactly these names and bytes."""
        self.runs += 1
        root = self.tmp / ("history-%d" % self.runs)
        (root / "observations").mkdir(parents=True)
        for name, raw in files.items():
            (root / "observations" / name).write_text(raw, encoding="utf-8")
        git(root, "init", "-q")
        git(root, "add", "observations")
        git(root, "commit", "-q", "-m", "fixture")
        return root

    @staticmethod
    def later(made, stamp):
        raw = encoded(made)
        return {"%sT%sZ-%s.json" % (made["observed_on_utc"], stamp,
                                    hashlib.sha256(raw.encode()).hexdigest()[:16]): raw}

    def test_an_older_listing_arriving_late_retracts_nothing(self):
        for family in ("uscc", "treasury"):
            with self.subTest(family=family):
                spec = FAMILIES[family]
                slugs = [("sb0717", "2026-12-16"), ("sb0704", "2026-12-04"), ("sb0703", "2026-12-03")]
                if family == "uscc":
                    slugs = [("press-release-example-" + s, d) for s, d in slugs]
                newer = observation(spec["base"], "2026-12-17", "b" * 64, slugs[:2])
                older = observation(spec["base"], "2026-12-16", "a" * 64, slugs[1:])
                files = {"2026-12-17.json": encoded(newer)}
                spec["cli"].run(self.history(family, files), self.db)
                before = self.links(family)
                files.update({"2026-12-16.json": encoded(older)})
                receipt = spec["cli"].run(self.history(family, files), self.db)
                self.assertEqual(receipt["new_official_metadata_records"], 1)
                self.assertEqual({k: v for k, v in self.links(family).items() if k in before}, before)
                self.assertEqual(len(self.links(family)), 3)

    def test_a_changed_date_holds_that_link_alone(self):
        for family in ("uscc", "treasury"):
            with self.subTest(family=family):
                spec = FAMILIES[family]
                names = ["sb0716", "sb0717"] if family == "treasury" else [
                    "press-release-example-one", "press-release-example-two"]
                first = observation(spec["base"], "2026-12-16", "a" * 64, [(names[0], "2026-12-15")])
                second = observation(spec["base"], "2026-12-16", "b" * 64, [
                    (names[0], "2026-12-14"), (names[1], "2026-12-16")])
                root = self.history(family, {"2026-12-16.json": encoded(first),
                                             **self.later(second, "210112")})
                receipt = spec["cli"].run(root, self.db)
                self.assertEqual(receipt["new_official_metadata_records"], 2)
                self.assertEqual([i.split(":")[1] for i in receipt["held_identities"]], names[:1])
                self.assertEqual({k.split(":")[1]: v for k, v in self.links(family).items()},
                                 {names[0]: "2026-12-15", names[1]: "2026-12-16"})

    def test_misnamed_altered_or_rewritten_observations_still_hold(self):
        for family in ("uscc", "treasury"):
            spec = FAMILIES[family]
            made = spec["base"]()
            day = made["observed_on_utc"]
            other = {**made, "official_listing_sha256": "e" * 64}
            (name, raw), = self.later(other, "210112").items()
            base = {day + ".json": encoded(made)}
            for label, files in (("sequence name", {**base, day + ".2.json": raw}),
                                 ("altered bytes", {**base, name: raw.replace("e" * 64, "f" * 64)})):
                with self.subTest(family=family, case=label), \
                        self.assertRaisesRegex(spec["hold"], "invalid_observation_file"):
                    spec["cli"].run(self.history(family, files), self.db)
            spec["cli"].run(self.history(family, {**base, name: raw}), self.db)
            with self.subTest(family=family, case="first observation rewritten"), \
                    self.assertRaisesRegex(spec["hold"], "previous_daily_observation_changed"):
                spec["cli"].run(self.history(family, {day + ".json": raw}), self.db)

    def test_daily_reports_the_held_link_without_failing_the_family(self):
        import pipeline
        from core.collection import status
        for new, expected in ((0, status.OK_ALL_FILTERED), (2, status.OK)):
            root = self.history("uscc", {"2026-10-15.json": encoded(uscc_packet())})
            entry = pipeline._us_metadata_admission(
                "uscc_press_official_metadata", admit_metadata=lambda *a: {
                    "source_commit_sha": "a" * 40, "observations": 2,
                    "new_official_metadata_records": new,
                    "held_identities": ["uscc-press:press-release-example-one"]})
            with mock.patch.dict(os.environ, {"IPR_USCC_SOURCE_CHECKOUT": str(root)}), \
                    self.assertLogs("pipeline", level="WARNING"):
                outcome = entry.admit(None)
            self.assertEqual((outcome.status, outcome.new_documents), (expected, new))
            self.assertEqual(outcome.error_detail, "held: admitted_source_identity_changed (1); "
                                                   "capture as of 2026-10-15")


    def test_daily_says_when_a_history_names_no_capture_day(self):
        import pipeline
        root = self.history("uscc", {"note.txt": "no observation"})
        entry = pipeline._us_metadata_admission(
            "uscc_press_official_metadata", admit_metadata=lambda *a: {
                "source_commit_sha": "a" * 40, "observations": 0,
                "new_official_metadata_records": 0, "held_identities": []})
        with mock.patch.dict(os.environ, {"IPR_USCC_SOURCE_CHECKOUT": str(root)}):
            self.assertEqual(entry.admit(None).error_detail, "capture date unknown")


class NameOrder(unittest.TestCase):
    def test_names_sort_in_capture_order_across_midnight(self):
        with tempfile.TemporaryDirectory() as tmp:
            packet, kept = Path(tmp) / "packet.json", Path(tmp) / "observations"
            names = []
            for day, digest, now in (("2026-12-16", "a", "2026-12-16T05:53:00"),
                                     ("2026-12-16", "b", "2026-12-16T21:01:12"),
                                     ("2026-12-16", "c", "2026-12-17T00:00:30"),
                                     ("2026-12-17", "d", "2026-12-17T05:00:00")):
                packet.write_text(encoded(observation(uscc_packet, day, digest * 64, USCC_LIST)))
                names.append(listings.preserve(packet, kept, now=datetime.fromisoformat(now)).name)
            self.assertEqual(names, sorted(p.name for p in kept.iterdir()))
            self.assertEqual([names[0], names[3]], ["2026-12-16.json", "2026-12-17.json"])


class BISBacklog(Shadow):
    SLUGS = [("example-release-%d" % n, "2026-10-%02d" % (10 + n)) for n in range(1, 7)]

    def listing(self, day, first, digest):
        return observation(bis_packet, day, digest * 64, self.SLUGS[first:first + 4])

    def run_json(self, run_id, day, **changes):
        path = self.tmp / ("run-%d.json" % run_id)
        path.write_text(json.dumps({
            **run_metadata(), "id": run_id,
            "html_url": "https://github.com/%s/actions/runs/%d" % (SLUG, run_id),
            "created_at": day + "T12:35:00Z", "run_started_at": day + "T12:36:10Z", **changes}))
        return path

    def release(self, trigger, days, **changes):
        """The release workflow's admission step for one triggering run."""
        state = self.checkout("bis")
        temp = self.tmp / ("release-%d" % self.runs)
        (temp / "bis-earlier-runs").mkdir(parents=True)
        (temp / "bis-source").symlink_to(state)
        (temp / "bis-source-before.sha").write_text(git(state, "rev-parse", "HEAD"))
        pending = bis_cli.pending(state, self.db)
        (temp / "bis-pending-runs").write_text("".join("%s %s\n" % run for run in pending))
        for run_id, _ in pending:
            run = self.run_json(int(run_id), days[int(run_id)], **changes.get("run_" + run_id, {}))
            (temp / "bis-earlier-runs" / (run_id + ".json")).write_bytes(run.read_bytes())
        (temp / "bis-run.json").write_bytes(self.run_json(trigger, days[trigger]).read_bytes())
        script = step_script("us_bis_verified_official_links_release.yml",
                             "Admit only authenticated URL/date/issuer metadata, then render")
        script = script.split("python scripts/verify_db_current.py")[0]
        script = script.replace("$GITHUB_WORKSPACE/pla_watch.db", str(self.db))
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
            cwd=ROOT, capture_output=True, text=True, env={
                **os.environ, "PATH": "%s:%s" % (self.tmp / "bin", os.environ["PATH"]),
                "PYTHONDONTWRITEBYTECODE": "1", "RUNNER_TEMP": str(temp)})

    def test_a_link_seen_only_on_a_superseded_day_is_still_published(self):
        days = {101: "2026-10-16", 102: "2026-10-17", 103: "2026-10-18"}
        for (run_id, day), (first, digest) in zip(days.items(), ((0, "a"), (1, "b"), (2, "c"))):
            done = self.capture("bis", self.listing(day, first, digest), run_id=run_id)
            self.assertEqual(done.returncode, 0, done.stderr)
        # Releases 101 and 102 were cancelled while waiting; only 103 runs.
        done = self.release(103, days)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(self.links("bis")), 6)
        self.assertEqual(bis_cli.pending(self.checkout("bis"), self.db), [])
        again = self.release(103, days)
        self.assertEqual((again.returncode, len(self.links("bis"))), (0, 6))

    def test_an_unproven_earlier_receipt_is_held_without_blocking_the_rest(self):
        days = {101: "2026-10-16", 102: "2026-10-18"}
        self.capture("bis", self.listing("2026-10-16", 0, "a"), run_id=101)
        self.capture("bis", self.listing("2026-10-18", 2, "c"), run_id=102)
        done = self.release(102, days, run_101={"event": "workflow_dispatch"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("BIS receipt of run 101 held", done.stdout)
        self.assertEqual(len(self.links("bis")), 4)

    def test_second_same_day_listing_is_attested_and_admitted(self):
        day = "2026-10-16"
        days = {101: day, 102: day, 103: day}
        self.capture("bis", self.listing(day, 0, "a"), run_id=101)
        self.capture("bis", self.listing(day, 1, "b"), run_id=102)
        self.assertEqual(self.release(102, days).returncode, 0)
        self.assertEqual(len(self.links("bis")), 5)
        # An identical third capture commits nothing and its followers pass.
        before = self.commits("bis")
        self.capture("bis", self.listing(day, 1, "b"), run_id=103)
        self.assertEqual(self.commits("bis"), before)
        state = self.checkout("bis")
        report = attestation.attest(state, json.loads(self.run_json(103, day).read_text()),
                                    expected_remote_head=git(state, "rev-parse", "HEAD").strip())
        self.assertEqual(report["status"], attestation.IDENTICAL)
        done = self.release(103, days)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(self.links("bis")), 5)

    def test_two_releases_skipped_earlier_are_published_by_the_next_listing(self):
        """Four rows were recorded while the page showed six; both later shapes work."""
        four = self.SLUGS[2:]
        six = four + [(slug, iso) for slug, _, iso in DOTTED]
        new = {"us-bis-homepage-press:" + slug: iso for slug, _, iso in DOTTED}
        for label, day in (("same day", "2026-12-19"), ("next day", "2026-12-20")):
            with self.subTest(label):
                self.setUp()
                days = {101: "2026-12-19", 102: day, 103: day}
                self.capture("bis", observation(bis_packet, days[101], "a" * 64, four), run_id=101)
                self.assertEqual(self.release(101, days).returncode, 0)
                before = self.links("bis")
                self.assertEqual(len(before), 4)
                done = self.capture("bis", observation(bis_packet, day, "b" * 64, six), run_id=102)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                done = self.release(102, days)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn('"new_metadata_rows": 2', done.stdout)
                self.assertEqual(self.links("bis"), {**before, **new})
                public = {row["source_url"] for row in load_public_links(self.db)}
                self.assertLessEqual({"https://www.bis.gov/press-release/" + slug
                                      for slug, _, _ in DOTTED}, public)
                self.assertEqual(bis_cli.pending(self.checkout("bis"), self.db), [])
                stored = self.db.read_bytes()
                done = self.release(102, days)
                self.assertIn('"new_metadata_rows": 0', done.stdout)
                self.assertEqual(self.db.read_bytes(), stored)

    def test_a_listing_with_a_reported_card_is_still_released(self):
        made = self.listing("2026-10-16", 0, "a")
        made["unusable_release_cards"] = [
            {"listed_address": "/press-release/Example_Case", "publisher_posted_date": "2026-10-03"}]
        self.assertEqual(self.capture("bis", made, run_id=101).returncode, 0)
        done = self.release(101, {101: "2026-10-16"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(self.links("bis")), 4)

    def test_a_run_with_no_receipt_for_its_day_still_holds(self):
        self.capture("bis", self.listing("2026-10-16", 0, "a"), run_id=101)
        state = self.checkout("bis")
        with self.assertRaisesRegex(attestation.BISAttestationHold, "missing_or_replayed"):
            attestation.attest(state, json.loads(self.run_json(102, "2026-10-18").read_text()),
                               expected_remote_head=git(state, "rev-parse", "HEAD").strip())

    def test_a_changed_date_holds_that_bis_link_alone(self):
        days = {101: "2026-10-16", 102: "2026-10-17"}
        self.capture("bis", self.listing("2026-10-16", 0, "a"), run_id=101)
        self.assertEqual(self.release(101, days).returncode, 0)
        changed = observation(bis_packet, "2026-10-17", "b" * 64,
                              [(self.SLUGS[0][0], "2026-10-09"), self.SLUGS[4]])
        self.capture("bis", changed, run_id=102)
        done = self.release(102, days)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        links = self.links("bis")
        self.assertEqual(len(links), 5)
        self.assertEqual(links["us-bis-homepage-press:example-release-1"], "2026-10-11")


if __name__ == "__main__":
    unittest.main()
