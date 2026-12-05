"""Inert slot for a human-attested Japan MOD terms capture (``jp_mod_news_ja``).

MOD's terms page (``https://www.mod.go.jp/j/info/contents.html``) answers
automated clients with HTTP 403 and a JavaScript challenge (7 November and
1 December 2026). Nothing here fetches it, solves or evades the challenge, or
substitutes an archive or cache copy. The recommended route
(``docs/engineering/JAPAN_MOD_SOURCE_USE_RESOLUTION_2026-12.md`` §5) is a named
human's own browser capture, committed with an attestation record to the
private evidence repository. The founder deferred that decision on
5 December 2026 (decision D5).

This module is the reader for such a record. It is **not wired** to any
collector, workflow, processor or ``core.japan_mod_original_replay``, and it
cannot return a policy verdict until two founder decisions are recorded in a
reviewed change:

* ``HUMAN_ATTESTED_POLICY_ADOPTED`` - the founder adopts a human-attested
  capture as the trusted ``policy_replay`` for this one family; and
* ``AUTHORIZED_ATTESTERS`` - the people whose attestation counts.

Both ship ``False``/empty. There is no environment or argument override.

What the code checks, and what it does not
------------------------------------------
Nobody has been able to read the current MOD terms page, so this module holds
no list of its clauses. It checks only necessary conditions that can *add*
holds: the record's shape, the exact bytes at a pinned private commit, their
hash and size, that the bytes are not a challenge interstitial, that they cite
the Public Data License 1.0 by name, and the observation age. The substantive
judgment (PDL1.0 still adopted for ministry-owned content, reproduction and
translation permitted, third-party, separate-terms and statutory exclusions
kept, nothing withdrawn or materially changed) rests on the attester's four
explicit confirmations. Any answer other than JSON ``true`` holds.

Hold codes are fixed strings prefixed ``japan_mod_policy_``; publisher bytes,
attester names and record values never appear in a code.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

from core.standing_source_rights import MAX_POLICY_AGE, POLICIES

FAMILY = "jp_mod_news_ja"
POLICY_URL = POLICIES[FAMILY]["policy_url"]
POLICY_ID = POLICIES[FAMILY]["policy_id"]
RECORD_SCHEMA = "ipr-japan-mod-human-policy-attestation/1"
INSPECTION_SCHEMA = "ipr-japan-mod-policy-attestation-inspection/1"
# Private evidence repository layout. Record and capture must both live here.
ATTESTATION_ROOT = "attestations/jp_mod_news_ja/policy/"
CAPTURE_METHOD = "browser_devtools_network_response_body"

# Founder decision (a), deferred 5 December 2026. Changing either value needs
# a reviewed PR that cites the recorded founder decision and updates the test
# that pins it.
HUMAN_ATTESTED_POLICY_ADOPTED = False
AUTHORIZED_ATTESTERS: frozenset = frozenset()

CONFIRMATIONS = (
    "adopts_pdl1_for_ministry_owned_content",
    "permits_reproduction_and_translation",
    "keeps_third_party_separate_terms_and_statutory_exclusions",
    "not_withdrawn_or_materially_changed",
)
RECORD_KEYS = frozenset((
    "schema", "family", "policy_url", "attester", "attested_at_utc",
    "observed_at_utc", "browser", "capture_method", "capture_path",
    "capture_sha256", "capture_bytes", "pdl_version_cited",
    "important_information_notes", "confirmations",
))
MIN_CAPTURE_BYTES = 500
MAX_CAPTURE_BYTES = 2_000_000
MAX_RECORD_BYTES = 64_000
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
TIME = re.compile(r"20\d{2}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
PATH = re.compile(r"[A-Za-z0-9_./-]{1,200}\Z")
# Generic challenge-interstitial markers (Cloudflare's own page furniture, not
# MOD text). A capture carrying any of them is the access control, not terms.
CHALLENGE_MARKERS = (
    b"challenge-platform", b"cf-chl", b"cf_chl_opt", b"Just a moment...",
    b"Attention Required! | Cloudflare",
    b"Enable JavaScript and cookies to continue",
)
# The licence's own name, in Japanese or as its abbreviation. Necessary, not
# sufficient: a page can name PDL1.0 and still restrict content.
PDL_NAMES = ("公共データ利用規約", "PDL1.0", "PDL 1.0")


class JapanModPolicyHold(ValueError):
    """Fixed hold code only; never publisher bytes or record values."""


def need(ok, code):
    if not ok:
        raise JapanModPolicyHold(code)


def _instant(value, code):
    need(type(value) is str and TIME.fullmatch(value) is not None, code)
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except ValueError:
        raise JapanModPolicyHold(code) from None


def _inside_root(path):
    return (type(path) is str and PATH.fullmatch(path) is not None
            and path.startswith(ATTESTATION_ROOT)
            and ".." not in path.split("/") and "//" not in path
            and not path.endswith("/"))


def _git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def _blob(repo, commit, path, limit):
    """Exact regular-file bytes at a pinned commit of a local checkout."""
    try:
        listing = _git(repo, "ls-tree", "-l", commit, "--", path).decode().split()
        need(len(listing) >= 5 and listing[:2] == ["100644", "blob"]
             and listing[4] == path,
             "japan_mod_policy_private_object_not_regular")
        need(listing[3].isdigit() and 0 < int(listing[3]) <= limit,
             "japan_mod_policy_private_object_out_of_bounds")
        raw = _git(repo, "cat-file", "blob", listing[2])
    except (OSError, UnicodeError, subprocess.CalledProcessError):
        raise JapanModPolicyHold("japan_mod_policy_private_object_unavailable") from None
    need(len(raw) == int(listing[3]), "japan_mod_policy_private_object_out_of_bounds")
    return raw


def cites_pdl1(raw):
    """True only if the bytes name PDL1.0; tries UTF-8, CP932 and EUC-JP."""
    for encoding in ("utf-8", "cp932", "euc_jp"):
        try:
            text = raw.decode(encoding, "strict")
        except UnicodeError:
            continue
        if any(name in text for name in PDL_NAMES):
            return True
    return False


def _record(raw):
    try:
        record = json.loads(raw.decode("utf-8", "strict"))
    except (UnicodeError, ValueError):
        raise JapanModPolicyHold("japan_mod_policy_record_not_json") from None
    need(type(record) is dict and set(record) == RECORD_KEYS,
         "japan_mod_policy_record_schema_mismatch")
    need(record["schema"] == RECORD_SCHEMA and record["family"] == FAMILY
         and record["policy_url"] == POLICY_URL,
         "japan_mod_policy_record_schema_mismatch")
    need(record["capture_method"] == CAPTURE_METHOD,
         "japan_mod_policy_capture_method_not_browser_response_body")
    need(all(type(record[k]) is str and 1 <= len(record[k].strip()) <= 200
             and record[k] == record[k].strip()
             and not any(ord(c) < 32 or ord(c) == 127 for c in record[k])
             for k in ("attester", "browser")),
         "japan_mod_policy_attester_or_browser_missing")
    need(type(record["important_information_notes"]) is str
         and len(record["important_information_notes"]) <= 4000,
         "japan_mod_policy_record_schema_mismatch")
    need(record["pdl_version_cited"] == "1.0",
         "japan_mod_policy_pdl_version_not_1_0")
    need(_inside_root(record["capture_path"]),
         "japan_mod_policy_capture_path_outside_attestation_root")
    need(type(record["capture_sha256"]) is str
         and HASH.fullmatch(record["capture_sha256"]) is not None
         and type(record["capture_bytes"]) is int
         and MIN_CAPTURE_BYTES <= record["capture_bytes"] <= MAX_CAPTURE_BYTES,
         "japan_mod_policy_capture_identity_invalid")
    confirmations = record["confirmations"]
    need(type(confirmations) is dict and set(confirmations) == set(CONFIRMATIONS),
         "japan_mod_policy_record_schema_mismatch")
    # Only an explicit JSON true counts. null, "yes", "unsure" and 1 all hold.
    need(all(confirmations[k] is True for k in CONFIRMATIONS),
         "japan_mod_policy_confirmation_not_affirmed")
    return record


def inspect_attestation(private_repo, commit, record_path, *, now_utc):
    """Validate a recorded attestation at a pinned private commit.

    Returns an inspection receipt that deliberately does NOT have the
    standing gate's policy shape, so it can never be passed off as a
    ``policy_replay`` result. Raises ``JapanModPolicyHold`` on any failure.
    """
    need(type(commit) is str and COMMIT.fullmatch(commit) is not None,
         "japan_mod_policy_private_commit_not_pinned")
    need(_inside_root(record_path) and record_path.endswith(".json"),
         "japan_mod_policy_record_path_outside_attestation_root")
    now = _instant(now_utc, "japan_mod_policy_clock_invalid")
    record = _record(_blob(private_repo, commit, record_path, MAX_RECORD_BYTES))
    raw = _blob(private_repo, commit, record["capture_path"], MAX_CAPTURE_BYTES)
    need(len(raw) == record["capture_bytes"]
         and hashlib.sha256(raw).hexdigest() == record["capture_sha256"],
         "japan_mod_policy_capture_hash_mismatch")
    need(not any(marker in raw for marker in CHALLENGE_MARKERS),
         "japan_mod_policy_capture_is_access_challenge")
    need(cites_pdl1(raw), "japan_mod_policy_capture_does_not_cite_pdl1")
    observed = _instant(record["observed_at_utc"],
                        "japan_mod_policy_observation_time_invalid")
    attested = _instant(record["attested_at_utc"],
                        "japan_mod_policy_observation_time_invalid")
    need(observed <= attested <= now and attested - observed <= timedelta(days=1),
         "japan_mod_policy_observation_time_invalid")
    # Same freshness rule as the standing gate. Its own code lets health
    # reporting show a lapse as expired evidence, not as a quiet day.
    need(now - observed <= MAX_POLICY_AGE, "japan_mod_policy_evidence_expired")
    return {
        "schema": INSPECTION_SCHEMA,
        "family": FAMILY,
        "private_commit": commit,
        "record_path": record_path,
        "capture_sha256": record["capture_sha256"],
        "observed_at_utc": record["observed_at_utc"],
        "record_checks_passed": True,
        "attester_authorized": record["attester"] in AUTHORIZED_ATTESTERS,
        "human_attested_policy_adopted": HUMAN_ATTESTED_POLICY_ADOPTED,
        "policy_verdict_returned": False,
    }


class HumanAttestedPolicyReplay:
    """``policy_replay`` callback for ``qualify_standing_text`` - inert today.

    Reads only a local private checkout at a pinned commit. Holds with
    ``japan_mod_policy_human_attestation_not_adopted`` until the founder's
    decision is recorded in ``HUMAN_ATTESTED_POLICY_ADOPTED``.
    """

    def __init__(self, private_repo, commit, record_path, *, clock=None):
        self._repo = private_repo
        self._commit = commit
        self._record_path = record_path
        self._clock = clock if clock is not None else (
            lambda: datetime.now(timezone.utc))

    def __call__(self, policy):
        need(policy is POLICIES[FAMILY]
             or (type(policy) is dict and policy == POLICIES[FAMILY]),
             "japan_mod_policy_family_mismatch")
        now = self._clock()
        need(isinstance(now, datetime) and now.tzinfo is not None
             and now.utcoffset() == timedelta(0),
             "japan_mod_policy_clock_invalid")
        inspection = inspect_attestation(
            self._repo, self._commit, self._record_path,
            now_utc=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
        need(HUMAN_ATTESTED_POLICY_ADOPTED is True,
             "japan_mod_policy_human_attestation_not_adopted")
        need(inspection["attester_authorized"] is True,
             "japan_mod_policy_attester_not_authorized")
        return {
            "policy_id": POLICY_ID,
            "official_policy_url": POLICY_URL,
            "observed_at_utc": inspection["observed_at_utc"],
            "publisher_policy_sha256": inspection["capture_sha256"],
            # Each value is an explicit human confirmation checked above.
            "text_reproduction_permitted": True,
            "derivatives_permitted": True,
            "third_party_exclusions_preserved": True,
            "policy_changed_or_withdrawn": False,
        }


def draft_record(capture_bytes, capture_path):
    """Unsigned record skeleton for a human to complete. Asserts nothing.

    Computes the capture hash and size only. Attester, browser, times and all
    four confirmations are left null, so the draft itself always holds.
    """
    need(type(capture_bytes) is bytes
         and MIN_CAPTURE_BYTES <= len(capture_bytes) <= MAX_CAPTURE_BYTES,
         "japan_mod_policy_capture_identity_invalid")
    need(_inside_root(capture_path),
         "japan_mod_policy_capture_path_outside_attestation_root")
    return {
        "schema": RECORD_SCHEMA,
        "family": FAMILY,
        "policy_url": POLICY_URL,
        "attester": None,
        "attested_at_utc": None,
        "observed_at_utc": None,
        "browser": None,
        "capture_method": CAPTURE_METHOD,
        "capture_path": capture_path,
        "capture_sha256": hashlib.sha256(capture_bytes).hexdigest(),
        "capture_bytes": len(capture_bytes),
        "pdl_version_cited": None,
        "important_information_notes": "",
        "confirmations": {key: None for key in CONFIRMATIONS},
    }
