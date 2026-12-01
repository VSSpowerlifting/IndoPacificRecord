"""Corpus-growth canary: tests that read the tracked database must survive growth.

Several test classes copy the tracked ``pla_watch.db`` and read it under a
synthetic policy. The first genuine released ``daily_machine_records`` row of a
desk family is bound to the *real* policy, so such a test can start raising
``IntakeHold('daily_output_schema_or_policy_invalid')`` the day the corpus
grows, long after the PR that introduced it. This canary finds that fragility at
PR time:

1. copy the tracked database to a temp dir (the tracked file is never opened for
   writing; its sha256 is asserted unchanged);
2. insert one validate_output-valid released row per family that
   ``core.daily_machine_records.load`` would show under the real policy (its
   own eligibility and release holds), and confirm load() shows each. A visible
   family that cannot be grown is a gap, reported but never a failure; code
   defects that cause gaps fail independently of data in
   ``code_gaps()`` (see FAILING_GAP_CODES);
3. run the test modules that name the tracked database in a subprocess where
   ``shutil.copy/copy2/copyfile`` of the tracked path (and so
   ``scripts.reconcile_db.read_only``) and ``sqlite3.connect`` of it (a path or
   a ``file:`` URI) are redirected to the grown copy. No production code and no
   other test is changed;
4. rerun any failing module on a plain, ungrown copy and fail only on tests
   that pass ungrown and fail grown, so a test already broken by ordinary data
   is not blamed on growth.

Target selection is deterministic (see _COPY_RE, _TRACKED_RE, _DAILY_RE and the
exclusions). Readers import the daily-record loader lazily, so import-time
reachability cannot narrow the set.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRACKED = ROOT / "pla_watch.db"
SELF = Path(__file__).name
# grow()'s own unit tests live apart so this module is one slow unit that
# scripts.parallel_unittest schedules first (MEASURED_SECONDS).
HELPER_TESTS = "test_corpus_growth_canary_helpers.py"
# A module is a target when a shutil.copy* or scripts.reconcile_db.read_only
# call's argument names the tracked database (a copy through an alias such as
# `prod = ROOT / "pla_watch.db"` is not matched), or it names it and touches the
# daily-record machinery (policy, loader, sources) however it opens it. A run
# over every module naming the tracked database (144, ~24 min) found no other
# growth-sensitive reader on 24 Nov 2026; this set keeps the run near 3 min.
_COPY_RE = re.compile(
    r"(?:shutil\.copy(?:2|file)?|read_only)\(\s*([^,\n)]*(?:TRACKED|tracked|pla_watch\.db)[^,\n)]*)[,)]")
_TRACKED_RE = re.compile(r"pla_watch\.db|\bTRACKED(?:_DB)?\b")
_DAILY_RE = re.compile(r"daily_machine_records|daily_intake|load_policy|daily_policy|"
                       r"machine_record|release_hold|daily_sources")

# A parent-bearing family's candidate identities are enumerated from the table
# its own parent resolver reads (derived from code, never duplicated here), and
# every candidate is then resolved through source.parent_link exactly as load()
# does, so issuer and scope filters stay the resolver's own.
_TABLE_LITERAL = re.compile(r"\bFROM\s+([a-z_][a-z0-9_]*)\b")  # SQL keyword case only
_IMPORTED = re.compile(r"\bfrom\s+core\s+import\s+([a-z_][a-z0-9_]*)")


def parent_table(src):
    """The table source.parent's resolver reads, or None if not derivable:
    the TABLE of a core link module the resolver delegates to, or the single
    table its own SQL names."""
    import importlib
    import inspect
    from core import daily_sources
    resolver = daily_sources._call(src.parent)
    text = inspect.getsource(resolver)
    tables = set()
    for name in _IMPORTED.findall(text):
        mod = importlib.import_module(f"core.{name}")
        if isinstance(getattr(mod, "TABLE", None), str) and f"{name}.read_parent" in text:
            tables.add(mod.TABLE)
    sql_text = "\n".join(l for l in text.splitlines()
                         if not re.match(r"\s*(from\s+\S+\s+)?import\b", l))
    tables |= {t for t in _TABLE_LITERAL.findall(sql_text) if t != "sqlite_master"}
    return tables.pop() if len(tables) == 1 else None


# A visible family the canary cannot grow is a *gap*. Gaps are reported, never
# a failure of the canary run itself: which families are growable depends on the
# tracked data and the committed policy, and the Daily commits data unattended,
# so a gap-based failure would let a data-only change (or a policy-only pause,
# hold or activation) turn main red, the very failure class this canary exists
# to prevent. In every gap load() shows either no row of the family yet or only
# genuine released rows that already exercise every reader.
#
# Code defects that would *cause* gaps are caught independently of data and
# policy, at code-PR time, by tests/test_corpus_growth_canary_helpers.py
# (CannedRowsCoverEveryFamily): every policy family must have a source
# definition, a parent table derivable from its resolver and created by a migration,
# and a canned row its output check accepts under a forced-eligible policy.
# The canary run fails only when a reader breaks on the grown copy, or when an
# inserted row is not visible through load() (canary/load() disagreement).
FAILING_GAP_CODES = frozenset({"not_visible_after_insert"})
# Resolvable parents tried per family before reporting no_buildable_row.
MAX_BUILD_ATTEMPTS = 5
# Every canned summary carries the characters HTML escaping changes (an
# apostrophe, an ampersand, double quotes and "<"), so a reader that compares a
# raw database string with page source fails here at PR time, not on the first
# genuine Record that contains one (Daily run 46567300056, afp:1458,
# "leadership's"). Readers must compare in the renderer's own escaping
# (tests/rendered_text.py).
HOSTILE = ' It cited the partner\'s "Sea & Shore" plan for <5 vessels.'
SUMMARY = (
    "The publisher announced a routine cooperation activity with a regional "
    "partner this week, according to its release." + HOSTILE
)
# Family-specific wording where a family's output check (attribution, topic
# gates) rejects the generic sentence above.
_FAMILY_WORDING = {
    "id_kemhan_news": "Kemhan announced a defence cooperation meeting with a regional partner "
                      "to strengthen bilateral military ties.",
    "ph_afp_articles": "The Armed Forces of the Philippines announced a joint maritime "
                       "cooperative activity with partners in the West Philippine Sea this week.",
    "ph_nsc_official_statements": "The National Security Council of the Philippines issued a "
                                  "statement on maritime incidents in the West Philippine Sea "
                                  "this week.",
    "sg_mindef_releases": "MINDEF announced that the Republic of Singapore Navy conducted a "
                          "bilateral exercise with a partner navy in the South China Sea this week.",
    "us_uscc_press_en": "The USCC announced the release of its annual report to Congress on "
                        "China and security.",
    "kr_policy_dapa_releases": "DAPA announced a defence acquisition programme meeting with "
                               "a partner to strengthen cooperation this week.",
    "jp_jcg_press_en": "The JCG announced that it conducted a joint training exercise with a "
                       "partner coast guard agency to strengthen maritime law enforcement "
                       "cooperation.",
}
FAMILY_SUMMARY = {f: text + HOSTILE for f, text in _FAMILY_WORDING.items()}
# Runtime bound (~4 min alone, 18 modules otherwise finish in ~80 s with 4
# workers). It copies the tracked database for generic site rendering, passed
# on a grown copy when this canary was built, and is not a daily-record reader
# under a synthetic policy. Re-include it if its runtime drops.
SLOW_EXCLUDED = {"test_preview_prototype"}
# Compares committed output/ with the database. A grown copy without
# re-rendered output always differs; a genuine Daily commits both together.
OUTPUT_CONSISTENCY_EXCLUDED = {
    "test_briefs_enrichment",
    # Reconciles committed output/japan.html's JCG machine section against the
    # tracked DB (Daily commits both together); its fixture tests cover growth.
    "test_guard_japan_official_reference_release",
}
NEVER_PARENT = {"15aug26-speech", "16sep26-speech"}


def is_target(text):
    return bool(_COPY_RE.search(text) or (_TRACKED_RE.search(text) and _DAILY_RE.search(text)))


def target_modules():
    mods = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if (path.name in (SELF, HELPER_TESTS) or path.stem in SLOW_EXCLUDED
                or path.stem in OUTPUT_CONSISTENCY_EXCLUDED):
            continue
        if is_target(path.read_text(encoding="utf-8", errors="replace")):
            mods.append(f"tests.{path.stem}")
    return mods


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _tracked_schema():
    """table -> columns of the tracked database's schema, read through a
    scratch copy (scripts.reconcile_db.read_only); empty if it is absent."""
    if not TRACKED.exists():
        return {}
    from scripts.reconcile_db import read_only
    with read_only(str(TRACKED)) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")} for t in tables}


def _parent_identities(conn, family, src):
    """Candidate parent identities, newest first, or None if not enumerable."""
    if not src.parent:
        sql = ("SELECT source_identity FROM regional_official_source_links "
               "WHERE source_family=? ORDER BY publisher_posted_date DESC")
        return [r[0] for r in conn.execute(sql, (family,))]
    table = parent_table(src)
    if table is None:
        return None
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    order = "publisher_posted_date DESC" if "publisher_posted_date" in cols else "rowid DESC"
    return [r[0] for r in conn.execute(f"SELECT source_identity FROM {table} ORDER BY {order}")]


def _parent_row(conn, family, src, identity):
    """The parent exactly as load() resolves it (source.parent_link), plus raw
    provenance columns the normalized dict may omit."""
    if src.parent:
        return src.parent_link(conn, identity)
    row = conn.execute(
        "SELECT * FROM regional_official_source_links WHERE source_family=? AND source_identity=?",
        (family, identity)).fetchone()
    return dict(row) if row else None


def build_record(family, identity, par, src, display):
    """A validate_output-valid released row bound to ``display`` (the policy
    load() compares against), or raise the last validation error."""
    from processing import daily_intake as di
    last = None
    for version in (list(src.released_prompt_versions) + list(reversed(src.prompt_versions))):
        rec = {
            "source_family": family, "source_identity": identity,
            "metadata_version_sha256": par["metadata_version_sha256"],
            "content_sha256": par.get("content_sha256")
            or hashlib.sha256(b"c" + family.encode()).hexdigest(),
            "capture_sha256": par.get("capture_sha256")
            or hashlib.sha256(b"k" + family.encode()).hexdigest(),
            "source_git_commit": par.get("source_git_commit") or "0" * 40,
            "source_run": "99999999999-1",
            "summary": FAMILY_SUMMARY.get(family, SUMMARY),
            "categories": list(di.profile_for_source(family).categories)[:2],
            "model_flagged": False, "flag_reason": None,
            "model_id": "claude-sonnet-4-6", "prompt_version": version,
            "quality_sha256": hashlib.sha256(b"q" + family.encode()).hexdigest(),
            "policy_sha256": di.policy_binding(display),
        }
        try:
            di.validate_output(rec, family, display)
            return rec
        except Exception as exc:  # try the next accepted prompt version
            last = exc
    raise last if last else ValueError("no prompt versions")


def code_gaps():
    """Data- and policy-independent coverage defects, family -> reason.

    For every family in the committed policy (whatever its switches), the canary
    must be able to grow it the day data and policy allow: a source definition,
    a parent table derivable from its resolver that a migration creates, and a canned row
    the family's output check accepts under a forced-eligible policy. Checked on
    every code PR so a defect fails there, never on a later data-only commit."""
    from core.daily_sources import source_for
    from processing import daily_intake as di
    migrations = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((ROOT / "migrations").rglob("*.py")))
    out, schema = {}, None
    for family, pol in sorted(di.load_policy()["sources"].items()):
        src = source_for(family)
        if src is None:
            out[family] = "no source definition"
            continue
        if src.parent:
            table = parent_table(src)
            if table is None:
                out[family] = "parent table not derivable from source.parent's resolver"
                continue
            if not re.search(rf"\b{re.escape(table)}\b", migrations):
                out[family] = f"parent table {table!r} is created by no migration"
                continue
            if schema is None:
                schema = _tracked_schema()
            cols = schema.get(table)
            if cols and "source_identity" not in cols:
                out[family] = f"parent table {table!r} has no source_identity column"
                continue
        forced = {**pol, "excluded_source_identities": [], "public_machine_explanation": True,
                  "private_model_processing": True, "unattended_release": True}
        try:
            build_record(family, "canary-static-identity",
                         {"metadata_version_sha256": hashlib.sha256(family.encode()).hexdigest()},
                         src, forced)
        except Exception as exc:
            out[family] = f"canned row rejected by the output check: {exc!r}"
    return out


def grow(db):
    """Insert one valid released row per family that load() would show.

    Returns (inserted, skipped, gaps). ``skipped`` maps family -> reason for
    families legitimately not visible (not eligible, paused, held). ``gaps``
    maps family -> (code, reason) for families that ARE visible under the real
    policy but could not be grown (reported; only FAILING_GAP_CODES fail).
    """
    from core import daily_machine_records as dmr
    from core.daily_sources import source_for
    from processing import daily_intake as di

    policy = di.load_policy()
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    inserted, skipped, gaps = {}, {}, {}
    before = {(r["source_family"], r["source_identity"]) for r in dmr.load(str(db))}
    try:
        for family, pol in sorted(policy["sources"].items()):
            # Eligibility is load()'s own, not a re-implementation.
            display = dmr._released_visibility_policy(family, pol)
            if display is None:
                skipped[family] = "not visible: public explanation off or switches not permitted"
                continue
            src = source_for(family)
            if src is None:
                gaps[family] = ("no_source_definition", "policy family has no source definition")
                continue
            hold = src.release_hold()
            if hold:
                skipped[family] = f"release hold: {hold}"
                continue
            try:
                identities = _parent_identities(conn, family, src)
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc):
                    raise
                gaps[family] = ("parent_table_missing", str(exc))
                continue
            if identities is None:
                gaps[family] = ("parent_not_enumerable",
                                "parent table not derivable from source.parent's resolver")
                continue
            if not identities:
                gaps[family] = ("no_parent_rows", "no parent rows exist in the tracked database")
                continue
            existing = {r[0] for r in conn.execute(
                "SELECT source_identity FROM daily_machine_records WHERE source_family=?",
                (family,))}
            spare = [i for i in identities if i not in existing
                     and i not in pol["excluded_source_identities"] and i not in NEVER_PARENT]
            if not spare:
                gaps[family] = ("all_parents_released",
                                "every parent row already has a released Record or is excluded")
                continue
            rec_ok, last_err, chosen, tried = None, None, None, 0
            for identity in spare:
                if tried >= MAX_BUILD_ATTEMPTS:
                    break
                par = _parent_row(conn, family, src, identity)
                if not par:
                    # Held or otherwise unresolvable: load() would not show a
                    # Record on it either. It does not count as an attempt.
                    continue
                tried += 1
                try:
                    rec_ok, chosen = build_record(family, identity, par, src, display), identity
                except Exception as exc:
                    last_err = repr(exc)
                if rec_ok:
                    break
            if rec_ok is None and not tried:
                gaps[family] = ("no_resolvable_parent",
                                "no spare parent resolves through source.parent_link")
                continue
            if rec_ok is None:
                gaps[family] = ("no_buildable_row", f"no valid canary row buildable: {last_err}")
                continue
            vals = dict(rec_ok)
            vals["categories_json"] = json.dumps(vals.pop("categories"))
            vals["model_flagged"] = 0
            with conn:
                conn.execute(
                    f"INSERT INTO daily_machine_records ({','.join(vals)},publication_state) "
                    f"VALUES ({','.join('?' * len(vals))},'released')", list(vals.values()))
            inserted[family] = chosen
    finally:
        conn.close()
    after = {(r["source_family"], r["source_identity"]) for r in dmr.load(str(db))}
    for family, identity in inserted.items():
        if (family, identity) not in after or (family, identity) in before:
            gaps[family] = ("not_visible_after_insert",
                            "inserted row not visible through load() under the real policy")
    return inserted, skipped, gaps


def unexpected_gaps(gaps):
    return {f: v for f, v in gaps.items() if v[0] in FAILING_GAP_CODES}


_BOOTSTRAP = r"""
import os, shutil, sys, unittest
from pathlib import Path
tracked = Path(sys.argv[1]).resolve()
grown = sys.argv[2]
def _wrap(orig):
    def inner(src, dst, *a, **k):
        try:
            if Path(src).resolve() == tracked:
                src = grown
        except (OSError, TypeError):
            pass
        return orig(src, dst, *a, **k)
    return inner
for name in ("copy", "copy2", "copyfile"):
    setattr(shutil, name, _wrap(getattr(shutil, name)))
import sqlite3
from urllib.parse import unquote
_connect = sqlite3.connect
def _is_tracked(p):
    try:
        return Path(p).resolve() == tracked
    except (OSError, TypeError, ValueError):
        return False
def connect(database, *a, **k):
    if isinstance(database, (str, os.PathLike)):
        db = os.fspath(database)
        if k.get("uri") and isinstance(db, str) and db.startswith("file:"):
            path, sep, query = db[5:].partition("?")
            if _is_tracked(unquote(path)):
                database = "file:" + grown + sep + query
        elif _is_tracked(db):
            database = grown
    return _connect(database, *a, **k)
sqlite3.connect = connect
suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[3:])
res = unittest.TextTestRunner(verbosity=1).run(suite)
sys.exit(0 if res.wasSuccessful() else 1)
"""


def _failed_ids(proc):
    # The whole line, so each subTest (its parameters follow the id) is
    # attributed separately; works for both 3.9 and 3.11+ id formats.
    return set(re.findall(r"^(?:FAIL|ERROR): (.+?)\s*$", proc.stderr, re.M))


class CorpusGrowthCanary(unittest.TestCase):
    def test_tracked_db_readers_survive_first_released_records(self):
        if not TRACKED.exists():
            self.skipTest("tracked database absent")
        if (os.environ.get("GITHUB_ACTIONS") == "true"
                and os.environ.get("GITHUB_EVENT_NAME") not in ("pull_request", "push")):
            # A PR/main-push check of code. Daily (schedule/dispatch) re-tests
            # a tree that already passed here; the canary would only spend its
            # ~5 CPU-minutes of a late scheduled slot without new coverage.
            self.skipTest("corpus-growth canary runs on pull_request and push only")
        before = _sha(TRACKED)
        mods = target_modules()
        self.assertTrue(mods, "no tracked-database test modules found; selection regex is stale")
        with tempfile.TemporaryDirectory(prefix="ipr-growth-canary-") as tmp:
            grown = Path(tmp) / "grown.db"
            shutil.copyfile(TRACKED, grown)
            inserted, skipped, gaps = grow(grown)
            bad = unexpected_gaps(gaps)
            self.assertFalse(
                bad, "inserted canary rows are not visible through load(): "
                + "; ".join(f"{f}: {c} - {r}" for f, (c, r) in bad.items()))
            if not inserted:
                # Nothing growable in this data/policy state. Code defects that
                # would cause this fail in CannedRowsCoverEveryFamily instead.
                self.skipTest(f"no family grown (skipped: {skipped}; gaps: {gaps})")
            print(f"\ncanary grew {sorted(inserted)}; skipped {skipped}; allowed gaps {gaps}; targets {len(mods)}",
                  file=sys.stderr)
            def run(mod, db):
                return mod, subprocess.run(
                    [sys.executable, "-c", _BOOTSTRAP, str(TRACKED), str(db), mod],
                    cwd=str(ROOT), env=dict(os.environ), capture_output=True, text=True,
                    timeout=900)

            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda m: run(m, grown), mods))
                failed = [(m, p) for m, p in results if p.returncode != 0]
                plain = Path(tmp) / "plain.db"
                shutil.copyfile(TRACKED, plain)
                baseline = dict(pool.map(lambda mp: run(mp[0], plain), failed))
        self.assertEqual(_sha(TRACKED), before, "tracked database changed")
        lines, already = [], []
        for mod, proc in failed:
            grown_ids = _failed_ids(proc)
            base = baseline[mod]
            base_ids = _failed_ids(base) if base.returncode != 0 else set()
            if base.returncode != 0 and not base_ids:
                base_ids = {"<whole module>"}  # unparsed: cannot attribute
                new = []
            else:
                new = sorted(grown_ids - base_ids) if grown_ids else (
                    [] if base.returncode != 0 else ["no test id parsed"])
            if base.returncode != 0:
                already.append(f"{mod}: {', '.join(sorted(base_ids))}")
            if new:
                lines.append(f"{mod}: {', '.join(new)}")
        if already:
            print("\ncanary: already failing on the ungrown database (not growth): "
                  + "; ".join(already), file=sys.stderr)
        if lines:
            self.fail(
                "tests that read the tracked database break once genuine released Records exist "
                f"for {sorted(inserted)}. Isolate the family's rows on the scratch copy "
                "(see tests/test_japan_jcg_daily.py). Failing:\n  " + "\n  ".join(lines)
                + "\n--- tail of first failure ---\n"
                + next(p for m, p in failed if any(l.startswith(m + ":") for l in lines)).stderr[-2500:])


if __name__ == "__main__":
    unittest.main()
