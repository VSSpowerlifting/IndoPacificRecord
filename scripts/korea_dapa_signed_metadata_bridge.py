"""Private export / public import CLI for DAPA's signed metadata-only bridge.

No network. Source originals stay in the restricted repository. No operation
performs a website publish; the existing serialized Korea publisher owns that.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from core.corpus_store import ensure
from core import korea_dapa_private_to_production as b

ROOT = Path(__file__).resolve().parents[1]


def safe_new(path, contents):
    path = Path(path)
    b.need(path.is_absolute() and not path.exists()
           and not path.is_symlink() and path.parent.is_dir()
           and not path.parent.is_symlink(),
           "dapa_private_packet_output_not_new")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(contents)


def export(args):
    # Private producer refuses to sign an empty result; no dummy new source.
    checkout = Path(args.private_checkout)
    attempt = args.run_attempt
    ledgers = list((checkout / "state/ledger").glob("*-" + attempt + ".json"))
    b.need(len(ledgers) == 1, "dapa_private_ledger_missing")
    ledger = b._json(ledgers[0])
    if ledger.get("result") in ("ok_no_publications", "ok_all_duplicates") and (
            ledger.get("inserted") == 0):
        print("DAPA_NO_NEW_RELEASE_NO_DISPATCH")
        return 0
    packet = b.export_from_private_checkout(checkout, attempt)
    key = os.getenv("DAPA_BRIDGE_KEY", "")
    mac = b.sign(packet, key)
    safe_new(args.packet_output, base64.b64encode(b.canonical(packet)))
    safe_new(args.mac_output, mac.encode("ascii"))
    print("DAPA_PRIVATE_BOUNDED_BATCH_SIGNED; sanitized_records=%d; "
          "no original content exported" % len(packet["records"]))
    return 0


def unpublished_attempts(checkout, production_db):
    """{source attempt: [public URLs]} stored privately but absent from the public table.

    Reads both databases read-only. Oldest attempt first.
    """
    def read(path, query):
        with closing(sqlite3.connect(path.resolve(strict=True).as_uri()
                                     + "?mode=ro&immutable=1", uri=True)) as conn:
            return conn.execute(query).fetchall()
    public = {ident for ident, in read(
        production_db, "SELECT source_identity FROM korea_official_source_records")}
    attempts = {}
    for ident, url, attempt in read(
            checkout / "state/shadow.db",
            "SELECT source_identity,url,first_seen_run FROM shadow_records"
            " ORDER BY first_seen_run,source_identity"):
        if ident not in public:
            attempts.setdefault(attempt, []).append(url)
    return dict(sorted(attempts.items(), key=lambda item: int(item[0].split("-")[0])))


def export_unpublished(args, production_db=ROOT / "pla_watch.db", today=None):
    """Sign one earlier attempt whose links never reached public main.

    The attempt is replayed at its own exact commit in a throwaway clone, by
    the same checks as a manual retry. One packet a run: the public workflow
    keeps a single waiting dispatch. The starting attempt changes with the day,
    so one that is signed but refused on the public side cannot block the rest.
    An attempt that cannot be signed is reported by public URL and the next one
    is tried. If nothing is signed, the command fails unless every waiting
    attempt is from a collector run that failed: that refusal is final, and the
    run was red when it happened.
    """
    checkout = Path(args.private_checkout).resolve(strict=True)
    ensure(production_db)  # Git stores it in parts; a fresh checkout has none.
    attempts = unpublished_attempts(checkout, Path(production_db))
    attempts.pop(args.skip_attempt, None)
    waiting = list(attempts.items())
    start = (today or datetime.now(timezone.utc).date()).toordinal() % max(1, len(waiting))
    failed_runs = 0
    for attempt, urls in waiting[start:] + waiting[:start]:
        failed_run = False
        try:
            b.need(b.valid_run(attempt), "dapa_private_checkout_or_run_invalid")
            receipt = "state/private_attempts/" + attempt + ".json"
            commit = b._git(checkout, "log", "-n", "1", "--format=%H", "--", receipt)
            b.need(b.valid_commit(commit), "dapa_private_source_commit_not_exact_attempt")
            with tempfile.TemporaryDirectory() as scratch:
                replay = Path(scratch).resolve() / "attempt"
                b._git(checkout, "clone", "--quiet", "--shared", "--branch", b.REF,
                       str(checkout), str(replay))
                b._git(replay, "reset", "--quiet", "--hard", commit)
                stored = b._json(replay / receipt)
                status = stored.get("collector_exit_status")
                # Only the attempt's own preserved receipt can make it final.
                failed_run = (
                    type(status) is int and status != 0
                    and stored.get("run_attempt") == attempt
                    and b._git(replay, "log", "-1", "--format=%s")
                    == "private-dapa: preserve source attempt " + attempt)
                collector = stored.get("collector_commit")
                # The collector that stored it must be in this exporter's history.
                b.need(not failed_run and b.valid_commit(collector),
                       "dapa_private_run_attempt_not_eligible")
                b._git(ROOT, "merge-base", "--is-ancestor", collector, "HEAD")
                packet = b.export_from_private_checkout(replay, attempt)
        except (b.DAPABridgeHold, subprocess.TimeoutExpired) as exc:
            reason = str(exc) if isinstance(exc, b.DAPABridgeHold) else "dapa_bridge_io_hold"
            print("::warning::stored DAPA release not published: %s (%s)"
                  % ("; ".join(urls), reason))
            failed_runs += failed_run
            continue
        mac = b.sign(packet, os.getenv("DAPA_BRIDGE_KEY", ""))
        safe_new(args.packet_output, base64.b64encode(b.canonical(packet)))
        safe_new(args.mac_output, mac.encode("ascii"))
        print("DAPA_UNPUBLISHED_ATTEMPT_SIGNED; attempt=%s; attempts_waiting=%d"
              % (attempt, len(attempts)))
        return 0
    print("DAPA_NO_UNPUBLISHED_ATTEMPT_SIGNED; attempts_waiting=%d; failed_run_holds=%d"
          % (len(attempts), failed_runs))
    return 1 if len(attempts) > failed_runs else 0


def export_historical(args):
    # A distinct signed type and a separately reviewed/private Git source.
    # No government network access and no retrospective green collector run.
    from core.korea_dapa_historical_owner import export_from_private_checkout
    packet = export_from_private_checkout(Path(args.private_checkout))
    key = os.getenv("DAPA_BRIDGE_KEY", "")
    mac = b.sign(packet, key)
    safe_new(args.packet_output, base64.b64encode(b.canonical(packet)))
    safe_new(args.mac_output, mac.encode("ascii"))
    print("DAPA_OWNER_HISTORICAL_METADATA_ONLY_SIGNED; records=1; originals_held")
    return 0


def admit(args):
    packet_encoded = os.getenv("DAPA_PACKET_B64", "")
    mac = os.getenv("DAPA_PACKET_MAC", "")
    key = os.getenv("DAPA_BRIDGE_KEY", "")
    b.need(type(packet_encoded) is str and 0 < len(packet_encoded) <= 18000,
           "dapa_dispatch_packet_missing_or_oversized")
    try:
        raw = base64.b64decode(packet_encoded, validate=True)
        b.need(len(raw) <= 12000, "dapa_dispatch_decoded_packet_oversized")
        packet = json.loads(raw)
    except (ValueError, binascii.Error, UnicodeError):
        raise b.DAPABridgeHold("dapa_dispatch_packet_cannot_be_decoded") from None
    b.verify_signed_packet(packet, mac, key)  # Before touching production.
    ensure(args.production_db)
    db = Path(args.production_db).expanduser().resolve(strict=True)
    b.need(db == ROOT / "pla_watch.db" and not db.is_symlink(),
           "dapa_only_canonical_production_database_allowed")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with sqlite3.connect(str(db)) as conn:
            # The MND publisher already applies the shared migrations before
            # this stage; silently creating an unexpected schema is forbidden.
            receipt = b.admit(conn, packet, mac, key, as_of_utc=now)
            b.need(conn.execute("PRAGMA quick_check").fetchone() == ("ok",),
                   "dapa_metadata_sqlite_integrity_failed")
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("PRAGMA journal_mode=DELETE")
    except sqlite3.Error:
        raise b.DAPABridgeHold("dapa_production_sqlite_write_failed") from None
    print(json.dumps(receipt, sort_keys=True))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="mode", required=True)
    exp = sub.add_parser("export-private")
    exp.add_argument("--private-checkout", required=True)
    exp.add_argument("--run-attempt", required=True)
    exp.add_argument("--packet-output", required=True)
    exp.add_argument("--mac-output", required=True)
    late = sub.add_parser("export-unpublished")
    late.add_argument("--private-checkout", required=True)
    late.add_argument("--skip-attempt", required=True,
                      help="this run's own attempt, which export-private handles")
    late.add_argument("--packet-output", required=True)
    late.add_argument("--mac-output", required=True)
    hist = sub.add_parser("export-owner-historical")
    hist.add_argument("--private-checkout", required=True)
    hist.add_argument("--packet-output", required=True)
    hist.add_argument("--mac-output", required=True)
    imp = sub.add_parser("admit-public")
    imp.add_argument("--production-db", required=True)
    args = p.parse_args(argv)
    try:
        if args.mode == "export-private":
            return export(args)
        if args.mode == "export-unpublished":
            return export_unpublished(args)
        if args.mode == "export-owner-historical":
            return export_historical(args)
        return admit(args)
    except (b.DAPABridgeHold, OSError, ValueError, sqlite3.Error) as exc:
        reason = str(exc) if isinstance(exc, b.DAPABridgeHold) else "dapa_bridge_io_hold"
        print(json.dumps({"status": "HOLD", "reason": reason,
                          "production_rows_written": 0,
                          "public_original_content_exported": False},
                         sort_keys=True))
        return 2


if __name__ == "__main__":
    sys.exit(main())
