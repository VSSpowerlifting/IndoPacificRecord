"""Governed admissions share one WAL database inside one Daily process.

Daily 2026-12-05 recorded `treasury_official_metadata: OperationalError` and
`uscc_official_metadata: OperationalError`, on the first Daily to run on
Python 3.13 (#943; it was 3.9). Offline replay showed why. A
`with sqlite3.connect(...)` block commits but never closes the connection, on
any Python version. On 3.9 and 3.10 reference counting closed it as soon as
the block's function returned; from 3.11 the connection sits in a reference
cycle and stays open until cyclic GC runs.
The Daily intake connections (id_kemhan, jp_jcg, ph_afp, ph_nsc, sg_mindef)
and the Japan importer's were still open when the U.S. importers ran
`PRAGMA journal_mode=DELETE`, which on a WAL database fails at once with
SQLITE_BUSY while any other connection is open, whatever the busy timeout.

These tests do not depend on GC timing: garbage collection is disabled while
the code under test runs, so a connection that is not explicitly closed is
still open when the next check looks for it. No network, git remote or model
call is made; every database is a temporary file.
"""
from __future__ import annotations

import gc
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pipeline                                                   # noqa: E402
from core.collection import status as st                          # noqa: E402
from scripts import admit_japan_mod_official_links as japan        # noqa: E402
from scripts import admit_us_treasury_official_metadata as treasury  # noqa: E402
from scripts import admit_uscc_official_metadata as uscc           # noqa: E402
from tests.test_us_treasury_official_metadata_admission import (   # noqa: E402
    packet as treasury_packet,
)
from tests.test_uscc_official_metadata_admission import (          # noqa: E402
    packet as uscc_packet,
)

IMPORTERS = (("treasury", treasury, treasury_packet),
             ("uscc", uscc, uscc_packet))


def wal_database(path: Path) -> Path:
    con = sqlite3.connect(str(path))
    try:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        con.execute("CREATE TABLE unrelated (kept TEXT)")
        con.execute("INSERT INTO unrelated VALUES ('kept')")
        con.commit()
    finally:
        con.close()
    return path


def source_checkout(root: Path, observation: dict) -> Path:
    """A local git history with one preserved observation file."""
    (root / "observations").mkdir(parents=True)
    (root / "observations" / "2026-10-15.json").write_text(json.dumps(observation))
    for args in (["init", "-q"], ["add", "observations"],
                 ["-c", "user.name=test", "-c", "user.email=test@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", "-C", str(root)] + args, check=True,
                       capture_output=True)
    return root


def journal_mode(path: Path) -> str:
    con = sqlite3.connect(str(path))
    try:
        return con.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        con.close()


class GcDisabled(unittest.TestCase):
    """Unclosed connections stay open for the whole test, as under Daily."""

    def setUp(self):
        was_enabled = gc.isenabled()
        gc.disable()
        self.addCleanup(lambda: gc.enable() if was_enabled else None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.db = wal_database(self.tmp / "shared.db")

    def assertNoConnectionLeftOpen(self):
        """Only an exclusive lock can leave WAL; any other open connection,
        even an idle committed one, makes this fail with SQLITE_BUSY."""
        probe = sqlite3.connect(str(self.db), timeout=0)
        try:
            try:
                mode = probe.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            except sqlite3.OperationalError as exc:
                self.fail("a connection to the shared database was left open "
                          "(%s)" % getattr(exc, "sqlite_errorname", "OperationalError"))
            self.assertEqual(mode, "delete")
            probe.execute("PRAGMA journal_mode=WAL")
        finally:
            probe.close()


class USImporterOnSharedWalDatabase(GcDisabled):

    def test_admits_while_another_connection_is_open_and_keeps_wal(self):
        for name, module, observation in IMPORTERS:
            with self.subTest(importer=name):
                checkout = source_checkout(self.tmp / name, observation())
                other = sqlite3.connect(str(self.db))
                try:
                    # An idle, committed reader: what a prior admission leaves.
                    other.execute("SELECT COUNT(*) FROM unrelated").fetchone()
                    receipt = module.run(checkout, self.db)
                finally:
                    other.close()
                self.assertEqual(receipt["new_official_metadata_records"], 1)
                self.assertEqual(journal_mode(self.db), "wal")

    def test_closes_its_own_connection(self):
        for name, module, observation in IMPORTERS:
            with self.subTest(importer=name):
                checkout = source_checkout(self.tmp / name, observation())
                module.run(checkout, self.db)
                self.assertNoConnectionLeftOpen()

    def test_a_hold_rolls_back_and_still_closes(self):
        for name, module, observation in IMPORTERS:
            with self.subTest(importer=name):
                bad = observation()
                bad["bodies_copied"] = True
                checkout = source_checkout(self.tmp / name, bad)
                with self.assertRaises(Exception) as caught:
                    module.run(checkout, self.db)
                self.assertNotIsInstance(caught.exception, sqlite3.OperationalError)
                self.assertNoConnectionLeftOpen()
                con = sqlite3.connect(str(self.db))
                try:
                    tables = {r[0] for r in con.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                finally:
                    con.close()
                self.assertEqual(tables, {"unrelated"})


class EarlierAdmissionsCloseTheirConnections(GcDisabled):
    """The admissions Daily runs before the U.S. ones, in the same process."""

    def test_daily_intake_family(self):
        from processing.daily_runner import intake_family

        def admit(conn, envelope, *, family, policy, key):
            conn.execute("SELECT COUNT(*) FROM unrelated").fetchone()
            return {"admitted": 0, "holds": []}

        intake = self.tmp / "intake"
        intake.mkdir()
        (intake / "ph_afp_articles.json").write_text(
            json.dumps({"packet": {"records": [], "held": []}}))
        with mock.patch("processing.daily_runner.admit", new=admit):
            receipt = intake_family(self.db, intake, "ph_afp_articles",
                                    policy={"families": {}})
        self.assertEqual(receipt["admitted"], 0)
        self.assertNoConnectionLeftOpen()

    def test_japan_official_links(self):
        def admit(con, rows, evidence):
            con.execute("SELECT COUNT(*) FROM unrelated").fetchone()
            return {"new_official_links": 0}

        with mock.patch.object(japan, "require_authorization", new=lambda: None), \
                mock.patch.object(japan, "candidates",
                                  new=lambda repo, commit, fetch_run=None: ([], {})), \
                mock.patch.object(japan, "admit", new=admit):
            result = japan.run("owner/repo", "0" * 40, self.db,
                               fetch_run=lambda n: self.fail("fetched"))
        # No evidence to count from, so the count is unknown (None), not zero.
        self.assertEqual(result, {"new_official_links": 0, "not_retrieved": None})
        self.assertNoConnectionLeftOpen()


class FailureDiagnostic(unittest.TestCase):
    """A failed admission names the SQLite result code, never message text."""

    @staticmethod
    def busy_error() -> sqlite3.OperationalError:
        with tempfile.TemporaryDirectory() as tmp:
            db = wal_database(Path(tmp) / "busy.db")
            holder = sqlite3.connect(str(db))
            try:
                holder.execute("SELECT COUNT(*) FROM unrelated").fetchone()
                con = sqlite3.connect(str(db), timeout=0)
                try:
                    con.execute("PRAGMA journal_mode=DELETE")
                except sqlite3.OperationalError as exc:
                    return exc
                finally:
                    con.close()
            finally:
                holder.close()
        raise AssertionError("expected SQLITE_BUSY")

    def test_exception_kind(self):
        busy = self.busy_error()
        self.assertEqual(pipeline._exception_kind(busy), "OperationalError[SQLITE_BUSY]")
        self.assertEqual(pipeline._exception_kind(ValueError("source text")), "ValueError")
        forged = sqlite3.OperationalError("x")
        forged.sqlite_errorname = "Original title: restricted"
        self.assertEqual(pipeline._exception_kind(forged), "OperationalError")

    def test_dispatch_reports_the_fixed_code_only(self):
        busy = self.busy_error()
        slug = "us_treasury_press_official_metadata"

        def admit_metadata(checkout, db):
            raise busy

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            entry = pipeline._us_metadata_admission(slug, admit_metadata=admit_metadata)
            registry = SimpleNamespace(get_source=lambda s: SimpleNamespace(
                desk_id="us-indopacific", access_method="manual"))
            errors = []
            with mock.patch.dict("os.environ", {"IPR_US_TREASURY_SOURCE_CHECKOUT": tmp}), \
                    mock.patch.object(pipeline, "_governed_admissions",
                                      return_value={slug: entry}), \
                    self.assertLogs("pipeline", level="ERROR") as logs:
                [result] = pipeline.run_governed_manual_sources([slug], 7, registry, errors)
        self.assertEqual(result.status, st.ADAPTER_ERROR)
        self.assertEqual(result.error_detail,
                         "treasury_official_metadata: OperationalError[SQLITE_BUSY]")
        self.assertNotIn("locked", "".join(logs.output) + "".join(errors))


if __name__ == "__main__":
    unittest.main()
