"""The single site publisher converges after interruptions and lost races.

Every case runs real git against a local bare remote. The site is a stand-in
renderer (one page per row of a stand-in database plus an index), so a page and
the index that lists it can be compared without building the real site.
"""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from core.workflow_day import workflow_day  # loaded before MissedDaily freezes the clock
from scripts import publish_site as ps

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"

RENDERER = '''
import json, os, shutil
from pathlib import Path
# "b:held" is row b with the status "held"; "b:date=2" gives its date another
# value, and "b:cited" is a link that the index names only as a citation. The
# file "unlisted" names rows that the desk pages leave out.
rows = [row.partition(":")[::2] for row in Path("pla_watch.db").read_text().split()]
out = Path("output")
shutil.rmtree(out / "record", ignore_errors=True)
(out / "record").mkdir(parents=True)
for row, _ in rows:
    (out / "record" / (row + ".html")).write_text("record " + row)
(out / "archive-research-index.json").write_text(json.dumps({"records": [
    {"id": "cited:" + row if status == "cited" else row,
     "ipr_url": "https://indopacificrecord.org/record/%s.html" % row,
     "source_url": "https://ministry.invalid/" + row, "title": "Title " + row,
     "original_title": None, "date": None, "summary": None, "text": None,
     "processing": "" if "=" in status else status,
     **dict([status.split("=")] if "=" in status else [])} for row, status in rows]}))
if Path("unlisted").exists():
    rows = [row for row in rows if row[0] not in Path("unlisted").read_text().split()]
# The desk page links each row's own page; its month links only the ministry.
(out / "korea.html").write_text("<h1>Korea</h1>\\n<ul>%s</ul>" % "\\n".join(
    '<li><a href="record/%s.html">%s</a></li>' % (row, row) for row, _ in rows))
(out / "korea-official-links").mkdir(exist_ok=True)
(out / "korea-official-links/2026-12.html").write_text("<ul>%s</ul>" % "\\n".join(
    '<li><a href="https://ministry.invalid/%s">%s</a></li>' % (row, row) for row, _ in rows))
date = os.environ.get("PLA_WATCH_DAILY_RUN_DATE", "none")
(out / "index.html").write_text("<dt>Last full update</dt>\\n  <dd>%s</dd>" % date)
'''
GATE = '''
from pathlib import Path
raise SystemExit("bad" in Path("pla_watch.db").read_text())
'''

DESK_GATE = '''
from pathlib import Path
raise SystemExit("wrongdesk" in Path("output/korea.html").read_text())
'''


# Stands in for scripts/corpus_commit.py: Git holds corpus/rows, never the database.
CORPUS = '''
import sys
from pathlib import Path
stored, db = Path("corpus/rows").read_text(), Path("pla_watch.db")
if sys.argv[1] == "open":
    if stored == "damaged":
        raise SystemExit(1)
    db.write_text(stored)
raise SystemExit(db.read_text() != stored)
'''


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


class Publisher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        self.writer = self.clone("writer")
        for name, text in {"corpus/rows": "a b", ".gitignore": "/pla_watch.db*\n",
                           "scripts/corpus_commit.py": CORPUS, "site/render.py": RENDERER, "gate.py": GATE,
                           "desk.py": DESK_GATE, "output/korea.html": "",
                           ps.MARKER: "2026-12-17\n", "output/CNAME": ps.DOMAIN + "\n",
                           "output/.nojekyll": ""}.items():
            path = self.writer / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.commit("start")
        git(self.writer, "push", "-q", "origin", "HEAD:main")
        # An older published site, unrelated history, as gh-pages really is.
        git(self.writer, "checkout", "-q", "--orphan", "pages")
        git(self.writer, "rm", "-rqf", ".")
        (self.writer / "index.html").write_text("old")
        self.commit("pages")
        git(self.writer, "push", "-q", "origin", "HEAD:gh-pages")
        git(self.writer, "checkout", "-q", "-B", "main", "origin/main")
        self.repo = self.clone("runner")
        for target, value in (("GATES", [["gate.py"]]), ("LIVE_TRIES", 3),
                              ("DESK_GATES", {"korea": ["desk.py"]})):
            patcher = mock.patch.object(ps, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def clone(self, name):
        path = self.root / name
        subprocess.run(["git", "clone", "-q", str(self.remote), str(path)], check=True,
                       capture_output=True)
        git(path, "config", "user.name", "t")
        git(path, "config", "user.email", "t@example.invalid")
        return path

    def commit(self, message):
        git(self.writer, "add", "-A")
        git(self.writer, "commit", "-q", "-m", message)

    def admit(self, rows, **files):
        (self.writer / "corpus/rows").write_text(rows)
        for name, text in files.items():
            (self.writer / name).write_text(text)
        self.commit("rows " + rows)
        git(self.writer, "push", "-q", "origin", "HEAD:main")

    def pages(self):
        return git(self.remote, "rev-parse", "refs/heads/gh-pages")

    def published(self, path):
        return git(self.remote, "show", "gh-pages:" + path)

    def indexed(self):
        records = json.loads(self.published("archive-research-index.json"))["records"]
        return " ".join(record["id"] for record in records)

    def desk(self, path="korea.html"):
        return " ".join(re.findall(r'<li><a href="[^"]*">(\w+)</a></li>', self.published(path)))

    def serve(self, url):
        """The host: whatever the Pages branch holds now."""
        return self.host_at("gh-pages")(url)

    def host_at(self, commit):
        """A host still serving the build of `commit`."""
        def get(url):
            run = subprocess.run(["git", "-C", str(self.remote), "show",
                                  commit + ":" + url[len(ps.LIVE_ORIGIN) + 1:]], capture_output=True)
            if run.returncode:
                raise HTTPError(url, 404, "gone", {}, None)
            return run.stdout
        return get

    def publish(self, get=None, repo=None, tree="site"):
        return ps.publish(repo or self.repo, self.root / tree, get=get or self.serve,
                          sleep=lambda seconds: None)

    def test_a_row_its_page_and_the_index_are_released_together(self):
        """Main carries rows whose pages were never rendered or committed."""
        self.admit("a b c")
        result = self.publish()
        self.assertEqual(result["state"], "live")
        self.assertEqual(self.indexed(), "a b c")
        self.assertEqual(self.published("record/c.html"), "record c")
        self.assertEqual(self.published("CNAME"), ps.DOMAIN)

    def test_a_replay_publishes_nothing_new(self):
        self.publish()
        before = self.pages()
        result = self.publish()
        self.assertFalse(result["published"])
        self.assertEqual((result["state"], self.pages()), ("live", before))

    def test_a_shallow_checkout_publishes_too(self):
        shallow = self.root / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth=1", "file://" + str(self.remote),
                        str(shallow)], check=True, capture_output=True)
        self.admit("a b c")
        self.assertTrue(self.publish(repo=shallow)["published"])
        self.assertEqual(self.indexed(), "a b c")

    def test_a_run_that_loses_the_race_never_puts_an_older_site_back(self):
        """Rendered from old main; a newer main is published before its push."""
        other = self.clone("other")
        real, raced = ps.output_tree, []

        def slow(worktree):
            tree = real(worktree)
            if not raced:
                raced.append(1)
                self.admit("a b c")
                self.publish(repo=other, tree="other-site")
            return tree

        with mock.patch.object(ps, "output_tree", side_effect=slow):
            result = self.publish()
        self.assertEqual(result["attempt"], 2)
        self.assertEqual(self.indexed(), "a b c")

    def test_a_failed_check_keeps_the_last_good_site_and_the_next_run_recovers(self):
        self.publish()
        good = self.pages()
        self.admit("a b bad")
        with self.assertRaises(ps.PublishHold):
            self.publish()
        self.assertEqual(self.pages(), good)
        self.admit("a b c")
        self.publish()
        self.assertEqual(self.indexed(), "a b c")

    def test_one_wrong_desk_keeps_its_pages_and_stops_nothing_else(self):
        self.publish()
        self.admit("a b wrongdesk")
        result = self.publish()
        self.assertEqual((result["held_desks"], result["state"]), (["korea"], "live"))
        self.assertEqual(self.desk(), "a b")
        self.assertEqual(self.published("record/wrongdesk.html"), "record wrongdesk")
        self.admit("a b c")
        self.assertEqual(self.publish()["held_desks"], [])
        self.assertEqual(self.desk(), "a b c")

    def test_a_held_desk_does_not_bring_back_what_the_site_withdrew(self):
        """b is retired and c is put on hold in the same run that holds the desk."""
        self.admit("a b c d")
        self.publish()
        month = "korea-official-links/2026-12.html"
        self.assertEqual((self.desk(), self.desk(month)), ("a b c d", "a b c d"))
        for rows in ("a c:held d wrongdesk", "a c:held d wrongdesk e"):
            self.admit(rows)
            result = self.publish()
            self.assertEqual((result["held_desks"], result["state"]), (["korea"], "live"))
            self.assertEqual((self.desk(), self.desk(month)), ("a d", "a d"))
            self.assertTrue(self.published("korea.html").startswith("<h1>Korea</h1>"))
        self.admit("a c:held d")
        self.publish()
        self.assertEqual((self.desk(), self.desk(month)), ("a c d", "a c d"))

    def test_a_held_desk_drops_a_row_that_was_corrected(self):
        """Its old page would still show the wrong value."""
        for field in ("title", "original_title", "date", "summary", "text"):
            with self.subTest(field=field):
                self.admit("a b c")
                self.publish()
                self.admit("a b:%s=corrected c wrongdesk" % field)
                result = self.publish()
                self.assertEqual(result["held_rows_left_out"], {"korea": 2})
                self.assertEqual((self.desk(), self.desk("korea-official-links/2026-12.html")),
                                 ("a c", "a c"))

    def test_a_held_desk_drops_a_cited_link_that_its_register_withdrew(self):
        """The index does not change: a Brief still cites b."""
        self.admit("a b:cited c")
        self.publish()
        self.admit("a b:cited c wrongdesk", unlisted="b")
        self.assertEqual(self.publish()["held_rows_left_out"], {"korea": 2})
        self.assertEqual(self.desk(), "a c")

    def test_a_held_desk_keeps_a_row_that_only_its_failed_pages_lost(self):
        """The site still publishes b, so its absence there is the fault."""
        self.admit("a b c")
        self.publish()
        self.admit("a b c wrongdesk", unlisted="b")
        self.assertEqual(self.publish()["held_rows_left_out"], {"korea": 0})
        self.assertEqual(self.desk(), "a b c")

    def test_a_withdrawn_item_named_outside_a_list_row_holds_the_site(self):
        """Only whole rows are taken out; anything else needs a person."""
        (self.writer / "site/render.py").write_text(RENDERER + '''
page = out / "korea.html"
if "b" in dict(rows):
    page.write_text(page.read_text() + '<p>Latest: <a href="record/b.html#text">b</a></p>')
''')
        self.admit("a b")
        self.publish()
        before = self.pages()
        self.admit("a wrongdesk")
        with self.assertRaisesRegex(ps.PublishHold, "korea.html still links .*/record/b.html"):
            self.publish()
        self.assertEqual(self.pages(), before)

    def test_only_the_withdrawn_row_is_taken_out(self):
        page = ('<ul>\n<li>Kept <a href="../record/ab.html">1</a>\n'
                '<ul><li>é <a href="../record/a.html?x=1&amp;y=2">2</a></li></ul></li>\n'
                '<li><a href="https://ministry.invalid/a">3</a><ol><li>'
                '<a href="https://ministry.invalid/a">4</a></li></ol></li></ul>')
        gone = {ps.LIVE_ORIGIN + "/record/a.html?x=1&y=2", "https://ministry.invalid/a"}
        self.assertEqual(ps.without_rows(page, "korea-official-links/2026-12.html", gone),
                         '<ul>\n<li>Kept <a href="../record/ab.html">1</a>\n<ul></ul></li>\n</ul>')

    def test_a_change_the_host_missed_is_read_back_until_it_is_served(self):
        """The change touched no page that every run reads, so a later run with
        nothing to publish could call the stale site live."""
        self.admit("a b", **{"output/about.html": "old"})
        self.publish()
        stuck = self.pages()
        self.admit("a b", **{"output/about.html": "new"})
        for run in ("publishes", "has nothing to publish", "is a fresh shallow checkout"):
            repo = self.repo
            if "shallow" in run:
                repo = self.root / "shallow"
                subprocess.run(["git", "clone", "-q", "--depth=1", "file://" + str(self.remote),
                                str(repo)], check=True, capture_output=True)
            with self.subTest(run), self.assertRaisesRegex(ps.PublishHold, "live.*about.html"):
                self.publish(repo=repo, tree=run, get=self.host_at(stuck))
        self.assertEqual(self.publish()["state"], "live")

    def test_a_later_publication_also_reads_back_the_one_before_it(self):
        """c is withdrawn by a run that is stopped; the next one publishes d."""
        self.admit("a b c")
        self.publish()
        old = self.host_at(self.pages())
        self.admit("a b")
        with mock.patch.object(ps, "confirm", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.publish()
        self.admit("a b d")
        with self.assertRaisesRegex(ps.PublishHold, "live after a rebuild: record/c.html$"):
            self.publish(get=lambda url: (old if url.endswith("/c.html") else self.serve)(url))
        self.admit("a b c d")   # the newest state decides: c is expected again
        self.assertEqual(self.publish()["state"], "live")

    def test_an_interruption_after_the_push_is_finished_by_the_next_run(self):
        with mock.patch.object(ps, "confirm", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.publish()
        pushed = self.pages()
        result = self.publish()
        self.assertEqual((result["state"], result["pages"]), ("live", pushed))

    def test_a_withdrawn_record_leaves_the_site(self):
        self.publish()
        self.admit("a")
        seen = []
        self.publish(get=lambda url: seen.append(url) or self.serve(url))
        self.assertIn(ps.LIVE_ORIGIN + "/record/b.html", seen)
        with self.assertRaises(subprocess.CalledProcessError):
            self.published("record/b.html")

    def test_a_build_the_host_never_served_is_asked_for_once(self):
        """The branch is right, the host is stale: one rebuild, then report."""
        self.publish()
        stuck = self.pages()

        def after_rebuild(url):
            return b"stale" if self.pages() == stuck else self.serve(url)

        result = self.publish(get=after_rebuild)
        self.assertEqual(result["state"], "live")
        self.assertEqual(git(self.remote, "rev-parse", "gh-pages^"), stuck)
        tip = self.pages()
        with self.assertRaisesRegex(ps.PublishHold, "not live after a rebuild"):
            self.publish(get=lambda url: b"stale")
        self.assertEqual(git(self.remote, "rev-parse", "gh-pages^"), tip)

    def test_waiting_stops_when_a_newer_publication_takes_over(self):
        other = self.clone("other")
        done = []

        def get(url):
            if not done:
                done.append(1)
                self.admit("a b c")
                self.publish(repo=other, tree="other-site")
            return b"stale"

        self.assertEqual(self.publish(get=get)["state"], "superseded")
        self.assertEqual(self.indexed(), "a b c")

    def test_the_update_date_never_steps_back_before_the_marker_is_written(self):
        """Daily has pushed its dated pages but not yet its success marker."""
        self.admit("a b", **{"output/index.html":
                             "<dt>Last full update</dt>\n  <dd>2026-12-18</dd>"})
        self.publish()
        self.assertIn("2026-12-18", self.published("index.html"))
        self.admit("a b c", **{ps.MARKER: "2026-12-19\n"})
        self.publish()
        self.assertIn("2026-12-19", self.published("index.html"))

    def test_a_render_that_changes_the_database_is_held(self):
        (self.writer / "site/render.py").write_text(
            RENDERER + '\nPath("pla_watch.db").write_text("changed")\n')
        self.admit("a b")
        before = self.pages()
        with self.assertRaises(ps.PublishHold):
            self.publish()
        self.assertEqual(self.pages(), before)


    def test_a_damaged_corpus_leaves_the_site_as_it_was(self):
        before = self.pages()
        self.admit("damaged")
        with self.assertRaisesRegex(ps.PublishHold, "does not open"):
            self.publish()
        self.assertEqual(self.pages(), before)
        self.admit("a b c")
        self.assertEqual(self.publish()["state"], "live")


class MissedDaily(unittest.TestCase):
    """The publisher's last step, run as written with a frozen clock and a
    stand-in answer from the Actions API."""

    def setUp(self):
        step = (WORKFLOWS / "publish_site.yml").read_text("utf-8").split(
            "- name: Check that a Daily ran\n")[1]
        self.body = textwrap.dedent(step.split("python - <<'PY'\n")[1].split("\n          PY")[0])
        crons = re.findall(r"^    - cron: '(\d+) (\d+) \* \* \*'$",
                           (WORKFLOWS / "daily_update.yml").read_text("utf-8"), re.M)
        self.assertEqual(len(crons), 5)
        minute, hour = max(crons, key=lambda cron: (int(cron[1]), int(cron[0])))
        self.last_slot = datetime(2026, 12, 21, int(hour), int(minute), tzinfo=timezone.utc)

    def missed(self, now, *runs, marker="2026-12-19"):
        """The New York date reported at `now`, or None. A run is its start, or
        (start, conclusion); one that is waiting or running has no conclusion."""
        runs = [run if isinstance(run, tuple) else (run, "success") for run in runs]
        listed = json.dumps({"workflow_runs": [
            {"run_started_at": start, "conclusion": end} for start, end in runs
            if datetime.fromisoformat(start.replace("Z", "+00:00")) <= now]})

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now.astimezone(tz)

        said = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), \
                mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/site"}), \
                mock.patch.dict(sys.modules, {"datetime": types.SimpleNamespace(
                    datetime=Clock, timedelta=timedelta, timezone=timezone)}), \
                mock.patch("subprocess.run", return_value=mock.Mock(stdout=listed)) as gh, \
                contextlib.redirect_stdout(said):
            Path(".github/state").mkdir(parents=True)
            Path(".github/state/last_daily_run_date.txt").write_text(marker + "\n")
            try:
                exec(compile(self.body, "publish_site.yml::daily", "exec"), {"__name__": "step"})
                code = 0
            except SystemExit as stop:
                code = stop.code
        self.assertIn("daily_update.yml/runs?event=schedule", gh.call_args.args[0][2])
        self.assertTrue(gh.call_args.kwargs["check"])   # no answer is not a verdict
        errors = re.findall(r"^::error title=No Daily has run on (\S+)", said.getvalue(), re.M)
        self.assertEqual((code, len(errors)), (1, 1) if errors else (0, 0), said.getvalue())
        return errors[0] if errors else None

    def at(self, hours):
        return self.last_slot + timedelta(hours=hours)

    def test_a_date_without_a_run_is_reported_until_a_daily_runs(self):
        runs = ["2026-12-20T17:25:00Z", "2026-12-20T18:40:00Z", "2026-12-22T19:28:00Z"]
        for hours, expected in ((-1, None), (14.9, None), (15.1, "2026-12-21"),
                                (24, "2026-12-21"), (29, "2026-12-21"), (30, None), (40, None)):
            with self.subTest(hours):
                self.assertEqual(self.missed(self.at(hours), *runs), expected)

    def test_a_date_with_a_run_is_never_reported(self):
        for name, run in (("late", "2026-12-21T21:10:39Z"),
                          ("failed", ("2026-12-21T21:10:39Z", "failure")),
                          ("still running", ("2026-12-21T22:08:00Z", None)),
                          ("a slot of the day before", "2026-12-21T05:10:00Z")):
            for hours in (6.9, 15.1, 20, 38.9):
                with self.subTest(name, hours=hours):
                    self.assertIsNone(self.missed(self.at(hours), "2026-12-20T18:40:00Z", run))

    def test_a_date_is_not_judged_before_it_has_ended_in_new_york(self):
        for month, day in ((12, 21), (7, 21)):   # standard and daylight time
            slot = datetime(2026, month, day, 14, 23, tzinfo=timezone.utc)
            with self.subTest(month):
                self.assertEqual(workflow_day(slot + timedelta(hours=15)).day, day + 1)

    def test_a_run_before_midnight_in_new_york_is_not_the_next_date(self):
        self.assertEqual(self.missed(self.at(15.1), "2026-12-21T04:50:00Z"), "2026-12-21")

    def test_runs_that_were_all_cancelled_are_no_run(self):
        replaced = [("2026-12-21T%d:00:00Z" % hour, "cancelled") for hour in (18, 19, 20)]
        self.assertEqual(self.missed(self.at(15.1), *replaced), "2026-12-21")
        self.assertIsNone(self.missed(self.at(15.1), *replaced, "2026-12-21T21:00:00Z"))

    def test_a_complete_run_started_by_hand_counts(self):
        run = "2026-12-20T18:40:00Z"
        self.assertEqual(self.missed(self.at(16), run, marker="2026-12-20"), "2026-12-21")
        self.assertIsNone(self.missed(self.at(16), run, marker="2026-12-21"))

    def test_it_cannot_stop_or_be_hidden_by_a_publication(self):
        steps = (WORKFLOWS / "publish_site.yml").read_text("utf-8").split("steps:\n")[1]
        publish, check = (steps.index(name) for name in
                          ("scripts/publish_site.py", "- name: Check that a Daily ran"))
        self.assertLess(publish, check)
        self.assertEqual(re.findall(r"^        if: (.*)$", steps, re.M), ["${{ !cancelled() }}"])


class OnePublisher(unittest.TestCase):
    """No second path to the public site, and no writer the publisher misses."""

    def flows(self):
        return {p.name: p.read_text(encoding="utf-8") for p in WORKFLOWS.glob("*.yml")}

    def test_no_workflow_pushes_pages_itself(self):
        for name, text in self.flows().items():
            with self.subTest(name):
                self.assertNotIn("actions-gh-pages", text)
                self.assertIsNone(re.search(r"push[^\n]*gh-pages", text))
                self.assertNotIn("pages: write", text)
        callers = {n for n, t in self.flows().items() if "scripts/publish_site.py --" in t}
        self.assertEqual(callers, {"publish_site.yml", "daily_update.yml"})

    def test_every_writer_of_published_rows_starts_the_publisher(self):
        publisher = self.flows()["publish_site.yml"]
        for name, text in self.flows().items():
            if not re.search(r"git add [^\n]*(pla_watch\.db|output|research/)", text) \
                    or not re.search(r"git push origin (main|HEAD:(refs/heads/)?main)\b", text):
                continue
            if name == "korea_english_owner_draft_handoff.yml":
                continue  # commits a private-email receipt, which no page reads
            title = re.search(r"^name: (.+)$", text, re.M).group(1)
            with self.subTest(name):
                self.assertIn("      - " + title + "\n", publisher)

    def test_the_publisher_recovers_without_a_trigger_and_never_holds_a_writer(self):
        publisher = self.flows()["publish_site.yml"]
        self.assertIn("schedule:", publisher)
        self.assertIn("group: publish-site", publisher)
        self.assertNotIn("group: daily-update", publisher)
        self.assertNotIn("conclusion", publisher.split("jobs:")[1].split("steps:")[0])

    def test_the_push_is_never_forced(self):
        source = (ROOT / "scripts/publish_site.py").read_text(encoding="utf-8")
        self.assertIn('commit + ":refs/heads/gh-pages"', source)
        for forced in ('"+" + commit', "--force-with-lease", '"push", "--force"', '"-f"'):
            self.assertNotIn(forced, source)

    def test_the_real_gates_exist(self):
        for command in [ps.RENDER, *ps.GATES, *ps.DESK_GATES.values()]:
            path = (command[1].replace(".", "/") + ".py" if command[0] == "-m" else command[0])
            self.assertTrue((ROOT / path).is_file(), path)


class RewordedStatus(unittest.TestCase):
    def shown(self, processing):
        return ps.published_items(json.dumps({"records": [
            {"ipr_url": "https://indopacificrecord.org/record/a.html", "title": "A",
             "processing": processing}]}))

    def test_a_reworded_status_keeps_the_row_and_a_changed_one_does_not(self):
        for old, new in (
                ("Official-link metadata only; no source text or machine explanation yet. N.",
                 "Official-link metadata only; no source text or machine explanation. N."),
                ("Machine-generated. Official account.",
                 "Machine-generated. Official account. Covers selected points only.")):
            self.assertEqual(self.shown(old), self.shown(new))
        self.assertNotEqual(self.shown("Machine-generated."), self.shown("Summary withheld."))


if __name__ == "__main__":
    unittest.main()
