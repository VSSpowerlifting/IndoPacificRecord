"""Offline tests for the inert Japan MOD human-attested policy slot.

Every record, capture and attester here is SYNTHETIC. Nothing is read from or
written to the private evidence repository, and nothing touches the network.
"""
import hashlib
import json
import socket
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from core import japan_mod_policy_attestation as att
from core.standing_source_rights import (
    POLICIES, StandingLicenseHold, qualify_standing_text,
)

ROOT = att.ATTESTATION_ROOT
RECORD_PATH = ROOT + "2026-12-05/record.json"
CAPTURE_PATH = ROOT + "2026-12-05/contents.html"
NOW = "2026-12-05T12:00:00Z"
ATTESTER = "synthetic-test-attester"
CAPTURE = ("<!doctype html><html lang=\"ja\"><head><meta charset=\"utf-8\">"
           "<title>SYNTHETIC test capture</title></head><body><p>"
           "SYNTHETIC FICTIONAL capture for offline tests only. It is not a "
           "Ministry of Defense page and contains no ministry words. "
           "公共データ利用規約（第1.0版） appears here only as the licence name."
           "</p>" + "<p>padding</p>" * 40 + "</body></html>").encode("utf-8")


def record(capture=CAPTURE, **overrides):
    value = {
        "schema": att.RECORD_SCHEMA,
        "family": "jp_mod_news_ja",
        "policy_url": "https://www.mod.go.jp/j/info/contents.html",
        "attester": ATTESTER,
        "attested_at_utc": "2026-12-04T10:05:00Z",
        "observed_at_utc": "2026-12-04T10:00:00Z",
        "browser": "synthetic-browser 1.0",
        "capture_method": att.CAPTURE_METHOD,
        "capture_path": CAPTURE_PATH,
        "capture_sha256": hashlib.sha256(capture).hexdigest(),
        "capture_bytes": len(capture),
        "pdl_version_cited": "1.0",
        "important_information_notes": "",
        "confirmations": {key: True for key in att.CONFIRMATIONS},
    }
    value.update(overrides)
    return value


def private_repo(tmp_path, rec, capture=CAPTURE, *, capture_path=CAPTURE_PATH,
                 record_path=RECORD_PATH):
    repo = tmp_path / "synthetic-private"
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True,
                                    capture_output=True)
    git("init", "-q")
    git("config", "user.email", "synthetic@example.invalid")
    git("config", "user.name", "synthetic")
    for rel, data in ((capture_path, capture),
                      (record_path, json.dumps(rec).encode("utf-8"))):
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    git("add", "-A")
    git("commit", "-q", "-m", "synthetic")
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                            check=True, capture_output=True, text=True).stdout.strip()
    return repo, commit


def hold(code, fn, *args, **kwargs):
    with pytest.raises(att.JapanModPolicyHold) as caught:
        fn(*args, **kwargs)
    assert str(caught.value) == code


def test_founder_decisions_are_not_recorded_on_main():
    # Flipping either value is founder decision (a); it must change this test
    # in a reviewed PR that cites the recorded decision.
    assert att.HUMAN_ATTESTED_POLICY_ADOPTED is False
    assert att.AUTHORIZED_ATTESTERS == frozenset()


def test_valid_synthetic_record_inspects_but_returns_no_policy_verdict(tmp_path):
    repo, commit = private_repo(tmp_path, record())
    receipt = att.inspect_attestation(repo, commit, RECORD_PATH, now_utc=NOW)
    assert receipt["record_checks_passed"] is True
    assert receipt["policy_verdict_returned"] is False
    assert receipt["attester_authorized"] is False
    assert receipt["human_attested_policy_adopted"] is False
    # The inspection receipt must never satisfy the gate's eight-key contract.
    gate_keys = {"policy_id", "official_policy_url", "observed_at_utc",
                 "publisher_policy_sha256", "text_reproduction_permitted",
                 "derivatives_permitted", "third_party_exclusions_preserved",
                 "policy_changed_or_withdrawn"}
    assert set(receipt) != gate_keys
    assert ATTESTER not in json.dumps(receipt)


def test_policy_replay_holds_until_adopted(tmp_path):
    repo, commit = private_repo(tmp_path, record())
    replay = att.HumanAttestedPolicyReplay(
        repo, commit, RECORD_PATH,
        clock=lambda: att._instant(NOW, "x"))
    hold("japan_mod_policy_human_attestation_not_adopted",
         replay, POLICIES["jp_mod_news_ja"])


def test_adopted_slot_still_needs_an_authorized_attester(tmp_path):
    repo, commit = private_repo(tmp_path, record())
    replay = att.HumanAttestedPolicyReplay(
        repo, commit, RECORD_PATH, clock=lambda: att._instant(NOW, "x"))
    with patch.object(att, "HUMAN_ATTESTED_POLICY_ADOPTED", True):
        hold("japan_mod_policy_attester_not_authorized",
             replay, POLICIES["jp_mod_news_ja"])


def test_adopted_slot_shape_matches_gate_contract(tmp_path):
    """Mechanics only, under synthetic patched decisions; not an attestation."""
    repo, commit = private_repo(tmp_path, record())
    replay = att.HumanAttestedPolicyReplay(
        repo, commit, RECORD_PATH, clock=lambda: att._instant(NOW, "x"))
    with patch.object(att, "HUMAN_ATTESTED_POLICY_ADOPTED", True), \
            patch.object(att, "AUTHORIZED_ATTESTERS", frozenset({ATTESTER})):
        verdict = replay(POLICIES["jp_mod_news_ja"])
    assert verdict["policy_id"] == "jp-mod-public-data-terms-pdl1"
    assert verdict["publisher_policy_sha256"] == hashlib.sha256(CAPTURE).hexdigest()
    assert verdict["policy_changed_or_withdrawn"] is False


def test_policy_replay_alone_cannot_qualify_text(tmp_path):
    """Even an adopted policy verifier leaves the gate held with no exception
    verifier: the MSIP helper is not one and nothing supplies it today."""
    repo, commit = private_repo(tmp_path, record())
    replay = att.HumanAttestedPolicyReplay(
        repo, commit, RECORD_PATH, clock=lambda: att._instant(NOW, "x"))
    source = {
        "desk": "japan", "source_family": "jp_mod_news_ja",
        "source_identity": "jp_mod_news_ja:/j/press/news/2026/12/synthetic.pdf",
        "official_url": "https://www.mod.go.jp/j/press/news/2026/12/synthetic.pdf",
        "source_git_commit": "a" * 40, "source_capture_sha256": "b" * 64,
        "publisher_posted_date": "2026-12-04", "language": "ja",
    }
    with patch.object(att, "HUMAN_ATTESTED_POLICY_ADOPTED", True), \
            patch.object(att, "AUTHORIZED_ATTESTERS", frozenset({ATTESTER})):
        with pytest.raises(StandingLicenseHold) as caught:
            qualify_standing_text(
                source, kind="original_text", proposed_sha256="c" * 64,
                attribution="Original source: Japan Ministry of Defense ("
                            + source["official_url"] + "); PDL1.0",
                now_utc=NOW, source_replay=lambda s: {},
                policy_replay=replay, exception_replay=None)
    assert str(caught.value) == "trusted_source_policy_and_exception_verifiers_required"


def test_bridge_still_holds_with_policy_verifier_and_no_exception_verifier(tmp_path):
    from core.japan_mod_original_replay import qualify_private_pdf_text
    from tests.test_japan_mod_original_text_rights_bridge import (
        COMMIT, IDENTITY, TEXT, authentic_fake_receipt,
    )
    repo, commit = private_repo(tmp_path, record())
    replay = att.HumanAttestedPolicyReplay(
        repo, commit, RECORD_PATH, clock=lambda: att._instant(NOW, "x"))
    with patch("core.japan_mod_original_replay.replay_private_pdf",
               return_value=(authentic_fake_receipt(), TEXT)):
        with pytest.raises(StandingLicenseHold) as caught:
            qualify_private_pdf_text(
                Path("/isolated/source-mirror"), COMMIT, IDENTITY,
                Path("/isolated/private.pdf"), fetch_run=lambda _: {},
                now_utc=NOW, policy_replay=replay)
    assert str(caught.value) == "trusted_source_policy_and_exception_verifiers_required"


@pytest.mark.parametrize("value", [None, False, "yes", "unsure", 1])
def test_any_confirmation_other_than_true_holds(tmp_path, value):
    confirmations = {key: True for key in att.CONFIRMATIONS}
    confirmations[att.CONFIRMATIONS[3]] = value
    repo, commit = private_repo(tmp_path, record(confirmations=confirmations))
    hold("japan_mod_policy_confirmation_not_affirmed",
         att.inspect_attestation, repo, commit, RECORD_PATH, now_utc=NOW)


def test_capture_bytes_must_match_recorded_hash(tmp_path):
    rec = record(capture_sha256="0" * 64)
    repo, commit = private_repo(tmp_path, rec)
    hold("japan_mod_policy_capture_hash_mismatch",
         att.inspect_attestation, repo, commit, RECORD_PATH, now_utc=NOW)


def test_challenge_interstitial_is_not_terms(tmp_path):
    challenge = CAPTURE.replace(b"<p>padding</p>",
                                b"<p>Just a moment...</p>", 1)
    repo, commit = private_repo(tmp_path, record(challenge), challenge)
    hold("japan_mod_policy_capture_is_access_challenge",
         att.inspect_attestation, repo, commit, RECORD_PATH, now_utc=NOW)


def test_capture_must_name_pdl1(tmp_path):
    plain = CAPTURE.replace("公共データ利用規約（第1.0版）".encode(), b"licence")
    repo, commit = private_repo(tmp_path, record(plain), plain)
    hold("japan_mod_policy_capture_does_not_cite_pdl1",
         att.inspect_attestation, repo, commit, RECORD_PATH, now_utc=NOW)


def test_cp932_capture_naming_pdl1_is_recognized():
    assert att.cites_pdl1("公共データ利用規約".encode("cp932") + b" " * 10)
    assert not att.cites_pdl1("利用規約".encode("cp932"))


def test_expired_capture_has_its_own_code(tmp_path):
    repo, commit = private_repo(tmp_path, record())
    hold("japan_mod_policy_evidence_expired",
         att.inspect_attestation, repo, commit, RECORD_PATH,
         now_utc="2026-12-11T10:00:01Z")


def test_future_or_inverted_times_hold(tmp_path):
    repo, commit = private_repo(tmp_path, record(
        attested_at_utc="2026-12-04T09:00:00Z"))
    hold("japan_mod_policy_observation_time_invalid",
         att.inspect_attestation, repo, commit, RECORD_PATH, now_utc=NOW)


def test_record_must_be_at_pinned_commit_inside_root(tmp_path):
    repo, commit = private_repo(tmp_path, record())
    hold("japan_mod_policy_private_commit_not_pinned",
         att.inspect_attestation, repo, "HEAD", RECORD_PATH, now_utc=NOW)
    hold("japan_mod_policy_record_path_outside_attestation_root",
         att.inspect_attestation, repo, commit, "record.json", now_utc=NOW)
    hold("japan_mod_policy_record_path_outside_attestation_root",
         att.inspect_attestation, repo, commit,
         ROOT + "../escape.json", now_utc=NOW)
    hold("japan_mod_policy_private_object_not_regular",
         att.inspect_attestation, repo, commit, ROOT + "missing.json", now_utc=NOW)


def test_capture_path_outside_root_holds(tmp_path):
    repo, commit = private_repo(tmp_path, record(capture_path="contents.html"),
                                capture_path="contents.html")
    hold("japan_mod_policy_capture_path_outside_attestation_root",
         att.inspect_attestation, repo, commit, RECORD_PATH, now_utc=NOW)


def test_capture_method_must_be_browser_response_body(tmp_path):
    repo, commit = private_repo(tmp_path, record(capture_method="save_page_as"))
    hold("japan_mod_policy_capture_method_not_browser_response_body",
         att.inspect_attestation, repo, commit, RECORD_PATH, now_utc=NOW)


def test_wrong_family_policy_is_refused(tmp_path):
    repo, commit = private_repo(tmp_path, record())
    replay = att.HumanAttestedPolicyReplay(
        repo, commit, RECORD_PATH, clock=lambda: att._instant(NOW, "x"))
    hold("japan_mod_policy_family_mismatch", replay, POLICIES["jp_mod_press_en"])


def test_draft_record_asserts_nothing_and_always_holds(tmp_path):
    draft = att.draft_record(CAPTURE, CAPTURE_PATH)
    assert draft["attester"] is None
    assert all(v is None for v in draft["confirmations"].values())
    repo, commit = private_repo(tmp_path, draft)
    with pytest.raises(att.JapanModPolicyHold):
        att.inspect_attestation(repo, commit, RECORD_PATH, now_utc=NOW)


def test_slot_never_opens_a_network_socket(tmp_path):
    repo, commit = private_repo(tmp_path, record())

    def refuse(*_a, **_k):
        raise AssertionError("network access attempted")

    with patch.object(socket.socket, "connect", refuse), \
            patch.object(socket, "create_connection", refuse):
        att.inspect_attestation(repo, commit, RECORD_PATH, now_utc=NOW)
    source = Path(att.__file__).read_text(encoding="utf-8")
    assert "import requests" not in source and "urllib.request" not in source


def test_slot_is_not_wired_into_any_runtime_path():
    root = Path(att.__file__).resolve().parents[1]
    users = []
    for folder in ("core", "processing", "scripts", "collectors", "site",
                   ".github"):
        base = root / folder
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if path.suffix not in (".py", ".yml", ".yaml") or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if path.name in ("japan_mod_policy_attestation.py",
                             "japan_mod_msip_screen.py"):
                continue
            if "japan_mod_policy_attestation" in text or "japan_mod_msip_screen" in text:
                users.append(str(path.relative_to(root)))
    assert users == []
