"""Shared private-source Daily lane. Originals stay in private Git custody.

The queue is a small processing ledger, not another article corpus. Private
collectors supply immutable Git snapshots; this module never collects a URL.
The public projection contains only separately permitted machine explanations.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import subprocess
import tempfile
import traceback
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Optional

from core import daily_record_originals, processing_state
from core.crossdesk_official_metadata_candidates import canonical
from core.daily_sources import SOURCES, attended_only, source_for
from processing.screening import profile_for_source

ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = ROOT / "config/philippines_daily_policy.json"
ATTEMPT_GRANTS_PATH = ROOT / "config/daily_attempt_grants.json"
PRIVATE_REPO = "VSSpowerlifting/ipr-source-evidence-private"
# Derived view of the source definitions. The private signer and its tests read
# REFS from this module; it is not an independent registry.
REFS = {family: s.custody_ref for family, s in SOURCES.items()}
SHA = re.compile(r"[a-f0-9]{64}\Z")
COMMIT = re.compile(r"[a-f0-9]{40}\Z")
DOMAIN = b"ipr-shared-daily-machine-output/1\n"
# Schema /2 adds one signed `collection` block (see core/collection/attempts.py).
# It is MACed under its own domain so a /2 body can never verify as a /1 one.
DOMAIN_V2 = b"ipr-shared-daily-machine-output/2\n"
SCHEMA_V1 = "ipr-shared-daily-machine-output/1"
SCHEMA_V2 = "ipr-shared-daily-machine-output/2"
SCHEMA_V3 = "ipr-shared-daily-machine-output/3"
DOMAIN_V3 = (SCHEMA_V3 + "\n").encode()
_BASE_KEYS = {"schema", "family", "source_repository", "source_ref", "processor_commit",
              "records", "held"}
PACKET_FIELDS = {
    SCHEMA_V1: _BASE_KEYS,
    SCHEMA_V2: _BASE_KEYS | {"collection"},
    SCHEMA_V3: _BASE_KEYS | {"collection", "originals"},
}
PACKET_DOMAINS = {SCHEMA_V1: DOMAIN, SCHEMA_V2: DOMAIN_V2, SCHEMA_V3: DOMAIN_V3}
PUBLIC_FIELDS = (
    "source_family", "source_identity", "metadata_version_sha256",
    "content_sha256", "capture_sha256", "source_git_commit", "source_run",
    "summary", "categories", "model_flagged", "flag_reason", "model_id",
    "prompt_version", "quality_sha256", "policy_sha256",
)


# Hard ceiling for any family's per-run record count. The binding bound is the
# family's unchanged max_estimated_cost_usd_per_run reservation, not this number.
MAX_RECORDS_PER_RUN = 8
# Request framing reserved per call when deciding whether another record fits.
CALL_FRAMING_BYTES = 8192


class IntakeHold(ValueError):
    """Fixed diagnostic only: no originals or model responses in logs."""


class ClaimHold(IntakeHold):
    """Too few candidate claims passed (processing.claim_grounding).

    ``claim_holds`` is [{claim_id, code}] with fixed codes only; the candidate
    text stays in the private reading written before QA.
    """

    def __init__(self, reason, claim_holds, prompt_version=None):
        super().__init__(reason)
        self.claim_holds = claim_holds
        self.prompt_version = prompt_version


# Queue code of a counted attempt that ended in an exception nobody expected.
UNEXPECTED_ERROR = "daily_unexpected_processing_error"


class UnexpectedRecordFailure(RuntimeError):
    """process() finished its bookkeeping, but a record raised unexpectedly.

    The message holds fixed codes and code locations only. `state` and `usage`
    are what process() would have returned. `cost_known` is False when a model
    call may have been billed without being recorded. `unchecked` lists the
    queue keys whose free checks raised; they must not be released in this run.
    """

    def __init__(self, places, state, usage, *, cost_known, unchecked):
        super().__init__(UNEXPECTED_ERROR + ": " + "; ".join(places))
        self.state, self.usage = state, usage
        self.cost_known, self.unchecked = cost_known, unchecked


def error_place(exc):
    """Exception class and last repository line. Its text may be private."""
    if isinstance(exc, IntakeHold):
        return str(exc)  # already a fixed diagnostic
    lines = [(Path(f.filename).relative_to(ROOT), f.lineno)
             for f in traceback.extract_tb(exc.__traceback__)
             if ROOT in Path(f.filename).parents]
    return type(exc).__name__ + (" at %s:%s" % lines[-1] if lines else "")


def need(ok, reason):
    if not ok:
        raise IntakeHold(reason)


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def policy_binding(p):
    """Hash binding a released Record to the source-use policy it was made under.

    Covers every rights, exclusion, spend and input field. The per-run record
    count is throughput only (bounded by the validator and the unchanged cost
    ceiling), so it is hashed at its original value: a capacity decision does
    not withdraw already-released Records, while any other drift still does.
    """
    return digest({**p, "max_records_per_run": 1})


def load_policy(path=POLICY_PATH):
    value = json.loads(Path(path).read_text())
    need(set(value) == {"schema", "sources"}
         and value["schema"] == "ipr-daily-source-policy/1"
         and set(value["sources"]) == set(SOURCES), "daily_policy_invalid")
    for family, p in value["sources"].items():
        need(set(p) == {"private_model_processing", "public_machine_explanation",
                       "unattended_release", "owner_decision",
                       "max_records_per_run", "max_input_characters",
                       "max_estimated_cost_usd_per_run", "excluded_source_identities"}, "daily_policy_invalid")
        need(all(type(p[k]) is bool for k in (
            "private_model_processing", "public_machine_explanation", "unattended_release")),
            "daily_policy_invalid")
        need(type(p["max_records_per_run"]) is int
             and 1 <= p["max_records_per_run"] <= MAX_RECORDS_PER_RUN
             and type(p["max_input_characters"]) is int
             and 100 <= p["max_input_characters"] <= 16000, "daily_spend_bound_invalid")
        need(type(p["max_estimated_cost_usd_per_run"]) in (int, float)
             and 0 < p["max_estimated_cost_usd_per_run"] <= 0.35,
             "daily_spend_bound_invalid")
        excluded = p["excluded_source_identities"]
        need(type(excluded) is list and len(excluded) <= 100
             and all(type(v) is str and 0 < len(v) < SOURCES[family].identity_max_length for v in excluded)
             and len(set(excluded)) == len(excluded), "daily_policy_invalid")
        need(not any(p[k] for k in ("private_model_processing", "public_machine_explanation",
                                   "unattended_release"))
             or (type(p["owner_decision"]) is str and len(p["owner_decision"].strip()) >= 10),
             "daily_owner_decision_missing")
    return value


# A dated owner grant may raise the retry budget of one queued version by at
# most this many attempts. It never resets the stored count or spend history.
MAX_GRANTED_ATTEMPTS = 2
DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
GRANT_FIELDS = {"family", "source_identity", "version", "base_budget", "extra_attempts",
                "ceiling", "requires_prompt_version", "decided", "owner_decision"}


def valid_repoint(g):
    """Optional history of re-pointing a grant to a repaired prompt version.

    Only requires_prompt_version moves; the budget, ceiling, decision and
    version stay as the founder set them. Each entry records the date, the
    previous prompt version and the authority, in order; the last entry's
    previous version must differ from the current one.
    """
    r = g["repointed"]
    return (type(r) is list and bool(r)
            and all(type(e) is dict and set(e) == {"date", "previous_prompt_version", "authority"}
                    and all(type(v) is str and v for v in e.values())
                    and bool(DATE.fullmatch(e["date"])) for e in r)
            and r[-1]["previous_prompt_version"] != g["requires_prompt_version"])


def load_attempt_grants(path=ATTEMPT_GRANTS_PATH):
    """Owner attempt grants, keyed by (family, source_identity).

    Each grant names one exact queued version and raises its budget from
    processing_state.RETRY_BUDGET to a fixed ceiling, only while the family
    emits the named prompt version. One grant per identity: grants cannot stack.
    Counts must be real ints: floats, strings and bools (an int subclass) are
    rejected, as is any extra_attempts below 1; every failure is a closed
    IntakeHold("daily_attempt_grants_invalid").
    """
    value = json.loads(Path(path).read_text())
    need(type(value) is dict and set(value) == {"schema", "grants"}
         and value["schema"] == "ipr-daily-attempt-grants/1"
         and type(value["grants"]) is list, "daily_attempt_grants_invalid")
    grants = {}
    for g in value["grants"]:
        need(type(g) is dict and GRANT_FIELDS <= set(g) <= GRANT_FIELDS | {"repointed"}
             and ("repointed" not in g or valid_repoint(g))
             and g["family"] in SOURCES
             and type(g["source_identity"]) is str
             and 0 < len(g["source_identity"]) < SOURCES[g["family"]].identity_max_length
             and type(g["version"]) is str and bool(SHA.fullmatch(g["version"]))
             and type(g["base_budget"]) is int
             and g["base_budget"] == processing_state.RETRY_BUDGET
             and type(g["extra_attempts"]) is int
             and 1 <= g["extra_attempts"] <= MAX_GRANTED_ATTEMPTS
             and type(g["ceiling"]) is int
             and g["ceiling"] == g["base_budget"] + g["extra_attempts"]
             and type(g["requires_prompt_version"]) is str and bool(g["requires_prompt_version"])
             and type(g["decided"]) is str and bool(DATE.fullmatch(g["decided"]))
             and type(g["owner_decision"]) is str
             and g["owner_decision"].startswith(g["decided"])
             and len(g["owner_decision"].strip()) >= 20, "daily_attempt_grants_invalid")
        key = (g["family"], g["source_identity"])
        need(key not in grants, "daily_attempt_grants_invalid")
        grants[key] = g
    return grants


def attempt_grant(grants, family, identity, version):
    """The grant that applies to this exact version now, or None."""
    g = grants.get((family, identity))
    if g is None or g["version"] != version:
        return None
    if g["requires_prompt_version"] != emitted_prompt_version(family):
        return None
    return g


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True).stdout


def verified_source(repo, commit, family):
    """Reuses capture/history validators; returns private in-memory originals."""
    source = source_for(family)
    need(source is not None and type(commit) is str and bool(COMMIT.fullmatch(commit)),
         "daily_source_pin_invalid")
    remote = git(repo, "remote", "get-url", "origin").decode().strip()
    remote = remote[:-4] if remote.endswith(".git") else remote
    need(remote in ("https://github.com/" + PRIVATE_REPO,
                    "git@github.com:" + PRIVATE_REPO), "daily_custody_mismatch")
    need(git(repo, "cat-file", "-t", commit).strip() == b"commit", "daily_source_pin_invalid")
    # The pin must be on the source's actual custody branch, not another family.
    subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", commit,
                    source.custody_ref], check=True, capture_output=True)
    links = source.verified_links(repo, commit)
    with tempfile.TemporaryDirectory(prefix="ipr-private-daily-") as tmp:
        path = Path(tmp) / "shadow.db"
        path.write_bytes(git(repo, "show", commit + ":state/shadow.db"))
        with sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True) as conn:
            conn.row_factory = sqlite3.Row
            rows = {r["source_identity"]: dict(r) for r in conn.execute(
                "SELECT * FROM shadow_records WHERE source_slug=?", (family,))}
    result = []
    for link in links:
        # Underscore keys carry builder-selected private prose; never persisted.
        private = {k: link.pop(k) for k in [k for k in link if k.startswith("_")]}
        r = rows[link["source_identity"]]
        need(r["url"] == link["canonical_official_url"]
             and r["published_date"] == link["publisher_posted_date"]
             and r["language_tag"] == source.language
             and hashlib.sha256(r["text_original"].encode()).hexdigest() == r["content_sha256"],
             "daily_source_version_mismatch")
        result.append({**link, "source_family": family, "source_git_commit": commit,
                       "content_sha256": r["content_sha256"],
                       "capture_sha256": r["capture_sha256"],
                       "source_run": r["first_seen_run"],
                       "title": r["title_original"], "body": source.model_input(private, r)})
    return sorted(result, key=lambda r: (r["publisher_posted_date"], r["source_identity"]), reverse=True)


class PrivateCallBudget:
    """One run's reservation: two fixed calls per record, one cost ceiling."""

    def __init__(self, remaining, max_records, summary_tokens=2200):
        self.remaining, self.max_records = remaining, max_records
        self.summary_tokens = summary_tokens
        self.records, self.calls = 0, 0

    def fits(self, input_bytes):
        """Whether both calls for another record fit the unreserved budget."""
        from config import ANALYSIS_MODEL, RELEVANCE_MODEL
        from analysis.pricing import estimate_usage_cost_usd
        size = input_bytes + CALL_FRAMING_BYTES
        costs = [estimate_usage_cost_usd(RELEVANCE_MODEL, 0, 500, size, 0),
                 estimate_usage_cost_usd(ANALYSIS_MODEL, 0, self.summary_tokens, size, 0)]
        return (self.records < self.max_records and None not in costs
                and sum(costs) <= self.remaining)

    def begin_record(self):
        need(self.records < self.max_records, "daily_private_call_bound")
        self.records += 1
        self.calls = 0


def summary_tokens(family):
    """The reading call's output ceiling: larger for the claim-grounded contract."""
    if getattr(profile_for_source(family), "claims_contract", False):
        from analysis.analyzer import CLAIMS_MAX_TOKENS
        return CLAIMS_MAX_TOKENS
    return 2200


def bound_private_calls(analyzer, policy, summary_tokens=2200):
    """Reserve cost before the shared relevance and private reading calls.

    Each record gets at most the relevance call then the reading call. Every
    call reserves its worst-case cost from the single per-run ceiling before
    dispatch, so more records never raise what one run may spend.
    """
    from config import ANALYSIS_MODEL, RELEVANCE_MODEL, RELEVANCE_TOOL_OUTPUT_ENABLED
    from analysis.pricing import estimate_usage_cost_usd
    need(not RELEVANCE_TOOL_OUTPUT_ENABLED, "daily_private_tool_route_not_authorized")
    call = analyzer._call
    budget = PrivateCallBudget(policy["max_estimated_cost_usd_per_run"],
                               policy.get("max_records_per_run", 1), summary_tokens)
    expected = (("relevance", RELEVANCE_MODEL, 500),
                ("summary", ANALYSIS_MODEL, summary_tokens))

    def guarded(messages, *, model=None, max_tokens=1000, task=None, **kwargs):
        used_model = model or (analyzer.task_model(task) if callable(getattr(type(analyzer), "task_model", None)) else ANALYSIS_MODEL)
        need(budget.calls < 2 and (task, used_model, max_tokens) == expected[budget.calls],
             "daily_private_call_bound")
        # UTF-8 bytes bound text tokens; reserve request framing and the more
        # expensive cache-write rate, rather than guessing chars per token.
        size = len(json.dumps([messages, kwargs], ensure_ascii=False).encode()) + 2048
        cost = estimate_usage_cost_usd(used_model, 0, max_tokens, size, 0)
        need(cost is not None and cost <= budget.remaining, "daily_private_spend_bound")
        budget.remaining -= cost
        budget.calls += 1
        return call(messages, model=model, max_tokens=max_tokens, task=task, **kwargs)

    analyzer._call = guarded
    analyzer._client = analyzer._client.with_options(max_retries=0)
    return budget


def emitted_prompt_version(family):
    """The relevance+analysis pair the family's profile emits now."""
    profile = profile_for_source(family)
    return profile.prompt_version + "+" + profile.analysis_prompt_version


def profile_for_record(record):
    """The family's profile; a Philippine prompt also gets the publication date."""
    profile = profile_for_source(record["source_family"])
    if profile.desk_id != "philippines":
        return profile
    return replace(profile, build_analysis_messages=partial(
        profile.build_analysis_messages, published=record["publisher_posted_date"]))


def quality_check(record, reading):
    """Run the source definition's quality check; unknown sources hold."""
    source = source_for(record["source_family"])
    need(source is not None, "daily_processing_source_family_mismatch")
    return source.quality_check(record, reading)


# The shared English quality checks, extracted unchanged so that the
# claim-grounded verifier (processing.claim_grounding) CALLS the same code.
# english_official_quality calls them in its original order; the ph-quality-v1
# golden test pins its digests and first-hold codes.
NUMERIC = r"(?<!\w)[+-]?\d+(?:[.,:/-]\d+)*(?:%)?"
NAME_TOKEN = r"\b[A-Z][A-Za-z'-]+\b"
NAME_EXEMPT = frozenset({"The", "According", "It", "This"})
COMPLETION_WORDS = ("completed", "delivered", "signed", "acquired", "agreed", "deployed")
MODALITY = r"\b(will|plans?|planned|intends?|proposed|not|never|denied)\b"
# "P500 million", "P20/kilo" and "P500 per soldier" are peso amounts, not labels.
PASSAGE_LABEL = (r"\bP\d+\b(?![\s-]*(?:million|billion|trillion|thousand|per|a|each)\b|/|[.,]\d"
                 r"|\s+to\s+P?\d[\d.,]*\s+(?:million|billion|trillion|thousand)\b)"
                 r"|(?i:[(\[]\s*(?:p|passage)\s*\d+\s*[)\]])"
                 r"|(?i:\bpassages?\s+(?:p\s*)?\d+\b)")
# A model's doubt about the document it was given or about itself. News may be
# uncertain, so "casualty figures remain unconfirmed" is not one, and a news
# release, document, passage or body is not the one the model was given. No word
# list is complete: the prompt still asks for source facts only, and every
# number, name and claim is checked against its own passage separately.
_DOCUMENT = r"(?:documents?|articles?|text|releases?)"
_SEEMS = r"(?:is|are|was|were|appears?|seems?|looks?)(?: to (?:be|have been))?"
_BROKEN = r"(?:unreadable|illegible|garbled|corrupted|truncated|unintelligible)"
DOCUMENT_DOUBT = (
    r"\bfuture-dated\b|(?<!\bon a )(?<!\bat a )(?<!\bto a )(?<!\bfor a )(?<!\buntil a )\bfuture dates?\b"
    r"|\bdated\b[^.]{0,30}\bfuture date\b|\bdate[ds]? in the future\b"
    r"|\bdate[ds]?\b[^.]{0,40}\b(?:is|are|lies?|falls?|be) in the future\b"
    r"|\b(?:20\d\d|dates?|years?),? (?:which|that) (?:has|have) not yet (?:occurred|happened|arrived|passed)\b"
    r"|\bafter the current date\b|\bmy knowledge\b"
    r"|\b(?:knowledge|my|model(?:'s)?)(?: \w+)? cut-?off\b"
    r"|\b(?:my|model(?:'s)?) training data\b"
    r"|\b(?:" + _DOCUMENT + r"|source)['’]s (?:in)?authenticity\b"
    r"|(?<!['’] )(?<!['’]s )\b(?:in)?authenticity\b(?! of\b)"
    r"|\b(?:in)?authenticity of (?:this|the|its) (?:\w+ )?" + _DOCUMENT + r"\b"
    r"|\binauthentic\b|\bbe (?:fabricated|fictional|fictitious)\b"
    r"|\btypos?\b|\btypographical\b|\bmisdated\b|\b(?:two different|conflicting|inconsistent) dates\b"
    r"|\b(?:incorrect|wrong|erroneous|inaccurate) (?:dates?|years?)\b"
    r"|\berrors? in (?:the|this|its) (?:source|original|headline|title|passages?|" + _DOCUMENT + r")\b(?! of\b)"
    r"|\b(?:timeline|chronology) " + _SEEMS + r" (?:internally )?"
    r"(?:inconsistent|implausible|impossible|incorrect|wrong|contradictory)\b(?! with\b)"
    r"|\b(?:inconsistent|implausible|impossible|contradictory) (?:timeline|chronology)\b"
    r"|\((?:unverified|unconfirmed)\)"
    r"|\bpassages (?:contradict|conflict with|disagree with) (?:each other|one another)\b"
    r"|\b(?:unrelated|mismatched) " + _DOCUMENT + r"\b"
    r"|\b(?:is|be|are|seems?|appears?|from|describes?) (?:an? |the )?(?:wrong|incorrect|different) " + _DOCUMENT + r"\b"
    r"|\b(?:wrong|incorrect|different) " + _DOCUMENT + r" (?:is|was|were|has been) (?:supplied|provided|given|attached)\b"
    r"|\b" + _BROKEN + r" (?:\w+ )?(?:" + _DOCUMENT + r"|passages?)\b"
    r"|\b(?:" + _DOCUMENT + r"|passages?)\b(?! (?:of|to|through)\b)[^.]{0,30}\b" + _BROKEN + r"\b"
    r"|\b(?:" + _DOCUMENT + r"|passages) " + _SEEMS + r" (?:\w+ )?(?:cut off|incomplete|mismatched)\b"
    r"|\b(?:title|headline)\b[^.]{0,30}(?:\bnot |n't |\bmis)match\w*"
    r"|(?:\bnot |n't |\bmis)match\w*[^.]{0,20}\b(?:title|headline)\b"
    r"|(?:\bnot|n't) match (?:the|its) text\b")
_WRONG = (r"\b(?:wrong|incorrect|inaccurate|in error|an error|mistake\w*|erroneous\w*|suspicious"
          r"|impossible|questionable|implausib\w*|anomal\w*|discrepan\w*)\b|(?:\bnot|n't) match\b")
_UNVERIFIED = (r"\b(?:unverif\w*|(?:independent(?:ly)?|needs?|requires?|requiring|lacks?|pending|without"
               r"|warrants?|further|not|be) verif\w*|unconfirmed|(?:cannot|can not|could not) be confirmed)\b")
_UNCERTAIN = _UNVERIFIED + r"|\b(?:inconsisten\w*|contradict\w*|conflicting)\b"
# What the doubt has to be about, within 40 characters of the doubting word.
_YEAR = (r"(?<!\bof )(?<!\bin )(?<!\bfor )(?<!\bby )\b(?:the|stated|release|publication) year\b"
         r"(?! (?:of|for|when)\b)")
_ITS_DATE = r"(?<!to )\bdate[ds]?\b(?! (?:of|for|when)\b)|" + _YEAR
_ITSELF = (r"\b(?:this|the|its|stated|source|official) (?!(?:wrong|incorrect|inaccurate|suspicious|questionable)\b)"
           r"(?:\w+ )?" + _DOCUMENT + r"\b(?! of\b)|\b(?:the|these|its|source|stated) passages\b(?! (?:of|to|through)\b)"
           r"|\b(?:this|the) (?:title|headline)\b(?! of\b)|\bmy\b|\bmodel(?:'s)\b"
           r"|\bstated (?:dates?|figures?|totals?|numbers?)\b")
_THIS = r"\bthis (?:information|claim|content|figure|is|was|remains|could|cannot|can)\b"


def check_summary_and_facts(reading, min_facts=2):
    """Relevance, 5-90 word summary, min_facts-3 facts that exactly compose it.

    The legacy ph-quality-v1 verifier keeps two; claim-grounded readings
    (ipr-claims-v3) pass min_facts=1 under founder decision D2.
    """
    need(type(reading) is dict and reading.get("passed_relevance") is True
         and reading.get("requires_translation") is False, "daily_analysis_incomplete")
    summary = reading.get("summary_english")
    need(type(summary) is str and 5 <= len(summary.split()) <= 90,
         "daily_summary_invalid")
    facts = reading.get("facts")
    need(type(facts) is list and min_facts <= len(facts) <= 3, "daily_evidence_incomplete")
    need(all(type(f) is dict and type(f.get("sentence")) is str for f in facts),
         "daily_evidence_invalid")
    need(" ".join(f["sentence"] for f in facts) == summary,
         "daily_summary_coverage_incomplete")
    return summary, facts


def check_explanation_word_limit(summary, flag_reason):
    need(type(flag_reason) is str and len((summary + " " + flag_reason).split()) <= 90,
         "daily_explanation_word_limit")


def check_evidence_span(evidence, source):
    need(type(evidence) is str and 20 <= len(evidence) <= 500 and evidence in source,
         "daily_evidence_not_in_original")


def check_attribution(sentence, daily):
    need(daily.label in sentence or daily.publisher in sentence,
         "daily_attribution_missing")


def check_numbers(sentence, evidence):
    """Every number token in the sentence is a number token of the evidence."""
    source_numbers = set(re.findall(NUMERIC, evidence))
    for number in re.findall(NUMERIC, sentence):
        need(number in source_numbers, "daily_quantity_or_date_unsupported")


def publisher_compounds(publisher):
    """Publisher parts joined inside by a hyphen or period ("U.S.-China").

    check_names exempts the publisher's whitespace-split words, but such a
    part is never one NAME_TOKEN, so it never matched. It is exempt only where
    it occurs whole; its pieces ("China") alone still need evidence.
    """
    return tuple(part.strip(",;:") for part in publisher.split()
                 if re.search(r"\w[.-]\w", part))


def check_names(name_text, evidence, daily, exempt=frozenset()):
    """Exact proper-name/office/rank components must occur in the evidence."""
    allowed = NAME_EXEMPT | {daily.label} | set(daily.publisher.split()) | set(exempt)
    for compound in publisher_compounds(daily.publisher):
        name_text = re.sub(r"(?<![\w'.-])" + re.escape(compound) + r"(?![\w'-])", " ",
                           name_text)
    for token in re.findall(NAME_TOKEN, name_text):
        if token not in allowed:
            need(token in evidence, "daily_name_or_office_unsupported")


def check_completion_and_modality(sentence, evidence):
    for word in COMPLETION_WORDS:
        if re.search(r"\b" + word + r"\b", sentence, re.I):
            need(re.search(r"\b" + word + r"\b", evidence, re.I) is not None,
                 "daily_completed_action_unsupported")
            if re.search(MODALITY, evidence, re.I):
                need(re.search(MODALITY, sentence, re.I) is not None,
                     "daily_modality_or_contradiction_hold")


def check_no_excerpt(sentence, source):
    """No run of 12 consecutive casefolded \\w+ words of title plus body."""
    words = re.findall(r"\w+", sentence.casefold())
    source_words = " " + " ".join(re.findall(r"\w+", source.casefold())) + " "
    need(all(" " + " ".join(words[i:i+12]) + " " not in source_words
             for i in range(max(0, len(words) - 11))), "daily_original_excerpt_prohibited")


def check_no_original_sentence(sentence, body):
    """No whole original body sentence of 6 or more words."""
    normalized = " " + " ".join(re.findall(r"\w+", sentence.casefold())) + " "
    for original_sentence in re.split(r"(?<=[.!?])\s+", body):
        original_words = re.findall(r"\w+", original_sentence.casefold())
        if len(original_words) >= 6:
            need(" " + " ".join(original_words) + " " not in normalized,
                 "daily_original_sentence_prohibited")


def check_no_passage_label(sentence, evidence):
    """No prompt passage ID ("P2") in a summary, unless the source prints it."""
    printed = re.findall(PASSAGE_LABEL, evidence)       # "P2 billion" does not print a P2
    need(all(label in printed for label in re.findall(PASSAGE_LABEL, sentence)),
         "daily_passage_label_in_summary")


def check_no_document_doubt(text, evidence, code):
    """Hold a sentence in which the model doubts its document, not the news.

    A summary sentence is printed. A flag sentence is not, but a model that
    calls the release misdated, unreadable or the wrong one has not read a
    sound source. Wording the cited original evidence itself uses is the source's;
    wording found only in the model's own translation is not.
    """
    need(not document_doubts(text, evidence), code)


def document_doubts(text, evidence):
    text, printed = text.casefold(), evidence.casefold()
    doubts = [m.group() for m in re.finditer(DOCUMENT_DOUBT, text)]
    for words, about in ((_WRONG, _ITS_DATE + "|" + _ITSELF), (_UNCERTAIN, _ITSELF + "|" + _YEAR),
                         (_UNVERIFIED, _THIS)):
        doubts += [m.group() for m in re.finditer(words, text)
                   if re.search(about, text[max(0, m.start() - 40):m.end() + 40])]
    return [doubt for doubt in doubts if doubt not in printed]


def check_categories_and_provenance(reading, daily, profile, source):
    cats, flagged = reading.get("categories"), reading.get("is_significant")
    need(type(cats) is list and cats and all(c in profile.categories for c in cats)
         and type(flagged) is bool and (not flagged or
             (type(reading.get("significance_reasoning")) is str
              and reading["significance_reasoning"].strip())), "daily_analysis_incomplete")
    if "south_china_sea" in cats:
        need(re.search(r"\b(?:South China Sea|West Philippine Sea)\b", source, re.I) is not None,
             "daily_topic_unsupported")
    need(type(reading.get("model_id")) is str and bool(reading["model_id"])
         and reading.get("prompt_version") in daily.prompt_versions,
         "daily_model_provenance_incomplete")


def check_english_fact(fact, record, daily, source):
    """The ph-quality-v1 checks of one sentence against its own evidence."""
    need(type(fact) is dict and set(fact) == {"sentence", "evidence"},
         "daily_evidence_invalid")
    sentence, evidence = fact["sentence"], fact["evidence"]
    need(type(sentence) is str, "daily_evidence_not_in_original")
    check_evidence_span(evidence, source)
    check_attribution(sentence, daily)
    check_numbers(sentence, evidence)
    name_text = sentence
    # AFP sometimes prints a place in all caps at the start of a dateline.
    # Normalize only the exact place span, keeping the surrounding name check.
    if daily.family == "ph_afp_articles":
        dateline = re.match(r"[A-Z]+(?: [A-Z]+)+(?=,)", evidence)
        if dateline:
            place = re.escape(dateline.group().title())
            name_text = re.sub(r"(?<![\w'-])" + place + r"(?![\w'-])",
                               dateline.group(), name_text)
    check_names(name_text, evidence, daily)
    check_completion_and_modality(sentence, evidence)
    # No copied sentence or long excerpt in the output, even with attribution.
    check_no_excerpt(sentence, source)
    check_no_original_sentence(sentence, record["body"])


def english_official_quality(record, reading):
    """Conservative exact-fact checks; no model confidence is accepted as proof.

    These checks cannot certify arbitrary paraphrase semantics. Each sentence
    must carry a verbatim evidence span; novel numerical/name/rank tokens and
    unsupported completion language hold. Evidence spans stay private.
    """
    daily = source_for(record["source_family"])
    profile = profile_for_source(daily.family)
    summary, facts = check_summary_and_facts(reading)
    source = record["title"] + "\n" + record["body"]
    flagged = reading.get("is_significant")
    flag_reason = reading.get("significance_reasoning") if flagged else ""
    check_explanation_word_limit(summary, flag_reason)
    checked_facts = list(facts)
    if flagged:
        checked_facts.append({"sentence": reading.get("significance_reasoning"),
                              "evidence": reading.get("flag_evidence")})
    for fact in checked_facts:
        check_english_fact(fact, record, daily, source)
    for fact in facts:
        check_no_passage_label(fact["sentence"], fact["evidence"])
        check_no_document_doubt(fact["sentence"], fact["evidence"], "daily_summary_states_model_doubt")
    if flagged:
        check_no_document_doubt(flag_reason, reading["flag_evidence"], "daily_flag_states_model_doubt")
    check_categories_and_provenance(reading, daily, profile, source)
    return digest({"source": record["content_sha256"], "facts": facts, "version": "ph-quality-v1"})


# AFP alone: when the first fact (the lede) passes and a later one does not, the
# lede is published by itself under this version (founder decision D2). Readings
# whose facts all pass stay ph-quality-v1, with unchanged digests.
AFP_LEDE_VERSION = "ph-quality-v2"
# The attribution a lone lede may carry at either end of the sentence.
_LEDE_SOURCE = (r"according to (?:the |an )?(?:{0})(?: public[- ]affairs)?"
                r"(?: (?:release|website|office|report))?")
_LEDE_ATTRIBUTION = (r"^\s*" + _LEDE_SOURCE + r"\s*,", r",\s*" + _LEDE_SOURCE + r"(?=\s*\.?\s*$)",
                     r"^\s*(?:The )?(?:{0}) (?:said|says|states|stated|reports|reported)(?: that)?\b")
_LEDE_DATELINE = r"\s*([A-Z][^.!?\n]{2,80}?)\s+(?:--|[-\u2013\u2014])\s+"
_LEDE_SUBJECT = (r"\s*(?:The )?(?:{0})(?: \((?:{0})\))? "
                 r"(?=(?:formally )?(?:conducted|conducts|concluded|concludes)\b)")
# Said anywhere in the release, these undo an action; in the cited passage, the
# second list makes it doubtful, planned or partial. The third does too, except
# in a purpose: a drill "to test the response to simulated unrest" was still held.
_LEDE_UNDONE = (r"\b(?:cancel|postpone|suspend|abort|terminat|call(?:ed|s|ing)? off|retract"
                r"|erroneous|incorrect)")
_LEDE_DOUBTFUL = (r"\b(?:without|fail|den(?:y|ie)|dismiss|reject|refut|debunk|belie|false|disput"
                  r"|contradict|refus|report(?:ed)?ly|alleg|claim|purport|suppos|probab|likely"
                  r"|perhaps|partial|partly|nearly|almost|tentative|propos|expect|schedul|intend|plan(?:s|ned|ning)?\b"
                  r"|(?:will|would|could|should|might|unless|except|but|if)\b)")
_LEDE_UNREAL = r"\b(?:simulat|notional|potential|possib)"
_LEDE_PURPOSE = r"\bto [a-z]+[^,.;]*"


def _lede_words(text):
    """The words, numbers and marks of a text in order, without articles or quotation marks."""
    text = re.sub("[\u2018\u2019]", "'", re.sub("[\u2013\u2014]", "-", text)).casefold()
    return [w for w in re.findall(r"\w+(?:[.,]\d+)*(?:['-]\w+)*|[^\w\s\"\u201c\u201d]", text)
            if w not in ("the", "a", "an")]


def check_lede_repeats_opening(sentence, evidence, daily):
    """A lone lede is its passage's opening statement, word for word and in order.

    It may stop early, but only at a comma, at a purpose ("to test ...") or at the
    end of the sentence. So no number, date, place, name, rank or qualifier can be
    swapped, dropped, or joined to another action. Only articles, quotation marks,
    an acronym in brackets and "here" (the dateline place) may differ.
    """
    names = "|".join(re.escape(n) for n in (daily.publisher, daily.label))
    for phrase in _LEDE_ATTRIBUTION:
        sentence = re.sub(phrase.format(names), " ", sentence, flags=re.I)
    dateline = re.match(_LEDE_DATELINE, evidence)
    passage = evidence[dateline.end():] if dateline else evidence
    said, printed = (re.match(_LEDE_SUBJECT.format(names), text, re.I) for text in (sentence, passage))
    need(said and printed, "daily_lede_not_in_opening_statement")
    lede = _lede_words(sentence[said.end():].rstrip(" ."))
    passage = re.sub(r"\([A-Z][A-Z0-9-]*\)", " ", passage[printed.end():])
    if dateline:
        passage = re.sub(r",?\s+here\b", lambda _: " at " + dateline.group(1), passage)
    opening = _lede_words(passage)
    after = (opening[len(lede):] + ["", ""])[:2]
    # A full stop after a short word may only close an abbreviation ("Camp Gen.").
    stops = (after[0] in ("", ",") or after[0] == "to" and after[1].isalpha()
             or after[0] in (".", ";") and (len(lede[-1]) > 4 or lede[-1].isdigit()))
    need(len(lede) > 1 and opening[:len(lede)] == lede and stops,
         "daily_lede_not_in_opening_statement")


def afp_lede_select(record, reading):
    """The reading reduced to its lede, when only a later fact fails its checks.

    Any other reading comes back unchanged, so it passes or holds as before: both
    facts passing, a failing lede, or a later fact in which the model doubts the
    document it was given (that doubt covers the lede too). afp_quality then
    checks the flag, as for any reading.
    """
    daily = source_for(record["source_family"])
    source = record["title"] + "\n" + record["body"]
    try:
        _summary, facts = check_summary_and_facts(reading)
        check_english_fact(facts[0], record, daily, source)
    except IntakeHold:
        return reading
    failed = False
    for fact in facts[1:]:
        evidence = fact.get("evidence")
        if document_doubts(fact["sentence"], evidence if type(evidence) is str else ""):
            return reading
        try:
            check_english_fact(fact, record, daily, source)
            check_no_passage_label(fact["sentence"], fact["evidence"])
        except IntakeHold:
            failed = True
    if not failed:
        return reading
    return dict(reading, summary_english=facts[0]["sentence"], facts=[facts[0]], lede_only=True)


def afp_quality(record, reading):
    """english_official_quality; a lede selected alone meets it and more."""
    if type(reading) is not dict or reading.get("lede_only") is not True:
        return english_official_quality(record, reading)
    from processing.claim_grounding import _NEGATION
    daily = source_for(record["source_family"])
    profile = profile_for_source(daily.family)
    summary, facts = check_summary_and_facts(reading, min_facts=1)
    need(len(facts) == 1, "daily_evidence_invalid")
    source = record["title"] + "\n" + record["body"]
    flagged = reading.get("is_significant")
    flag_reason = reading.get("significance_reasoning") if flagged else ""
    check_explanation_word_limit(summary, flag_reason)
    check_english_fact(facts[0], record, daily, source)
    sentence, evidence = facts[0]["sentence"], facts[0]["evidence"]
    # Any passage ID holds here, even one the evidence also prints.
    need(re.search(PASSAGE_LABEL, sentence) is None, "daily_passage_label_in_summary")
    check_no_document_doubt(sentence, evidence, "daily_summary_states_model_doubt")
    if flagged:
        check_english_fact({"sentence": flag_reason, "evidence": reading.get("flag_evidence")},
                           record, daily, source)
        check_no_document_doubt(flag_reason, reading["flag_evidence"], "daily_flag_states_model_doubt")
    check_categories_and_provenance(reading, daily, profile, source)
    need(re.search(_LEDE_UNDONE, source, re.I) is None
         and re.search(_NEGATION, evidence, re.I) is None
         and re.search(_LEDE_DOUBTFUL, evidence, re.I) is None
         and re.search(_LEDE_UNREAL, re.sub(_LEDE_PURPOSE, " ", evidence), re.I) is None,
         "daily_modality_or_contradiction_hold")
    check_lede_repeats_opening(sentence, evidence, daily)
    return digest({"source": record["content_sha256"], "facts": facts, "version": AFP_LEDE_VERSION})


def bind_admitted_metadata(records, conn, *, source_repo):
    """Bind a later private custody pin to an unchanged public link version.

    AFP's metadata digest includes the snapshot commit. Recollection alone is
    not a changed article; compare actual identity/date/attribution before using
    the already-released metadata version. No new link authority is created.
    """
    bound, snapshots = [], {}
    fields = ("canonical_official_url", "publisher_posted_date", "official_issuer",
              "official_publisher", "official_republisher", "first_seen_run")
    source = source_for(records[0]["source_family"]) if records else None
    if source is not None and source.parent:
        # Family-owned parent (DAPA: korea_official_source_records). It keeps
        # no run; the exact title/text/page hashes and candidate version bind.
        for r in records:
            link = source.parent_link(conn, r["source_identity"])
            if (link and link["canonical_official_url"] == r["canonical_official_url"]
                    and link["publisher_posted_date"] == r["publisher_posted_date"]
                    and link["content_sha256"] == r["content_sha256"]
                    and link["capture_sha256"] == r["capture_sha256"]
                    and link["title_sha256"] == hashlib.sha256(r["title"].encode()).hexdigest()):
                bound.append({**r, "metadata_version_sha256": link["metadata_version_sha256"]})
        return bound
    for r in records:
        link = conn.execute("SELECT " + ",".join(fields) + ",metadata_version_sha256,source_git_commit "
            "FROM regional_official_source_links WHERE source_family=? AND source_identity=?",
            (r["source_family"], r["source_identity"])).fetchone()
        if link and tuple(link[:6]) == tuple(r[k] for k in fields):
            commit = link[7]
            if commit not in snapshots:
                with tempfile.TemporaryDirectory(prefix="ipr-private-version-") as tmp:
                    path = Path(tmp) / "shadow.db"
                    path.write_bytes(git(source_repo, "show", commit + ":state/shadow.db"))
                    with sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True) as original:
                        snapshots[commit] = {row[0]: row[1:] for row in original.execute(
                            "SELECT source_identity,title_original,content_sha256,capture_sha256 FROM shadow_records")}
            if snapshots[commit].get(r["source_identity"]) != (r["title"], r["content_sha256"], r["capture_sha256"]):
                continue  # changed original stays out of paid processing
            bound.append({**r, "metadata_version_sha256": link[6]})
    return bound


def process(records, state, *, family, policy, analyzer_factory=None, reading_observer=None,
            attempt_grants=None, checkpoint=None):
    """Bounded shared Analyzer dispatch, reversible retries, isolated item holds.

    `state` is a private JSON processing ledger persisted by the private runner.
    No originals are serialized. A new immutable version holds for review.
    `attempt_grants` defaults to the committed config/daily_attempt_grants.json.
    `checkpoint` receives the ledger before every paid record after the first,
    so an interrupted run keeps what it has already paid for.

    An unexpected exception raises UnexpectedRecordFailure, which carries the
    finished ledger. After dispatch it is one counted attempt, like any other
    failed analysis, and ends this run's paid calls. In the free checks before
    dispatch it counts no attempt: nothing was sent, and the next run repeats
    only the free check. KeyboardInterrupt and SystemExit are not a record's
    failure: they propagate at once and count nothing.
    """
    from analysis.analyzer import Analyzer, AnalysisError, FatalAPIError
    grants = load_attempt_grants() if attempt_grants is None else attempt_grants
    source = source_for(family)
    need(source is not None and all(type(r) is dict and r.get("source_family") == family for r in records),
         "daily_processing_source_family_mismatch")
    p = policy["sources"][family]
    result = json.loads(json.dumps(state))
    used, analyzer, budget, exhausted = 0, None, None, False
    present = {family + ":" + r["source_identity"] for r in records}
    if source.first_attempts_first:
        # Stable sort: never-attempted entries first, input order within groups.
        records = sorted(records, key=lambda r: bool(
            result.get(family + ":" + r["source_identity"], {}).get("attempts")))
    # An unexpected failure ends a run's paid calls, so a record that had one
    # goes last (fewest attempts first) and cannot hold up the others.
    def unexpected_attempts(r):
        prior = result.get(family + ":" + r["source_identity"], {})
        return prior.get("attempts", 0) if prior.get("quality_hold") == UNEXPECTED_ERROR else 0
    records = sorted(records, key=unexpected_attempts)
    places, unchecked, cost_known = [], [], True
    for key, entry in result.items():
        if key.startswith(family + ":") and key not in present:
            entry.update(status="held", reason="source_missing_or_metadata_changed")

    def free_checks(r):
        """(prior, grant, entry) of a record to dispatch; None when it is settled."""
        key = family + ":" + r["source_identity"]
        version = digest({k: r[k] for k in ("metadata_version_sha256", "content_sha256",
                                           "capture_sha256")})
        prior = result.get(key, {})
        resumable = source.resumable_holds
        transient = prior.get("status") == "held" and prior.get("reason") in resumable
        reason = source.held_source_reason(r)
        if reason in resumable:
            # Source-wide evidence lapse: keep attempts, output and the state to
            # restore. An entry already held for any other reason stays as it is.
            if prior.get("status") in ("held", "paused", "terminal") and not transient:
                return None
            result[key] = {**prior, "status": "held", "reason": reason,
                           "held_from": prior.get("held_from") if transient else prior.get("status")}
            return None
        if reason is not None:
            result[key] = {**{k: v for k, v in prior.items() if k != "held_from"},
                           "status": "held", "reason": reason}
            return None
        if r["source_identity"] in p["excluded_source_identities"]:
            result[key] = {**prior, "status": "held", "reason": "owner_excluded_source_identity"}
            return None
        if transient:
            # The evidence is valid again: resume exactly where the item was.
            prior = {k: v for k, v in prior.items() if k not in ("status", "reason", "held_from")}
            if result[key].get("held_from"):
                prior["status"] = result[key]["held_from"]
            result[key] = prior
        if prior.get("version") not in (None, version):
            result[key] = {**prior, "status": "held", "reason": "source_version_changed"}
            return None
        pause = prior.get("pause")
        if (prior.get("status") == "paused" and type(pause) is dict
                and pause.get("kind") == "deterministic"
                and (pause.get("prompt_version"), pause.get("quality_version"))
                != (emitted_prompt_version(family), source.quality_version)):
            # A repeated identical claim failure paused the item without a
            # model call. A new prompt or verifier version is a changed input:
            # it resumes, keeping every attempt already counted.
            prior = {k: v for k, v in prior.items() if k not in (
                "status", "reason", "pause", "failure_signature", "claim_holds", "quality_hold")}
        grant = attempt_grant(grants, family, r["source_identity"], version)
        if (grant is not None and prior.get("status") == "paused" and "pause" not in prior
                and prior.get("reason") == "analysis_or_quality_failed"
                and grant["base_budget"] <= prior.get("attempts", 0) < grant["ceiling"]):
            # A dated owner grant for this exact version: back in the queue with
            # its attempt count unchanged; the raised ceiling pauses it again.
            prior = {k: v for k, v in prior.items() if k not in ("status", "reason")}
        if prior.get("status") == "complete" and p["private_model_processing"]:
            prior["output"]["policy_sha256"] = policy_binding(p)
        if prior.get("status") in ("complete", "not_selected", "paused", "held", "terminal"):
            # Rights holds can resume automatically after an actual policy change.
            if not (prior.get("reason") == "model_rights_held" and p["private_model_processing"]):
                return None
        entry = {"version": version, "attempts": prior.get("attempts", 0)}
        if grant is not None:
            entry["attempt_grant"] = {"decided": grant["decided"], "ceiling": grant["ceiling"],
                                      "grant_sha256": digest(grant)}
        result[key] = entry
        if not p["private_model_processing"]:
            entry.update(status="held", reason="model_rights_held")
            return None
        hold = source.rights_hold(r) or source.release_hold()
        if hold:
            entry.update(status="held", reason=hold)
            return None
        if not r["body"].strip():
            # A release published without extractable prose (for example a
            # statement issued only as an image) has nothing to explain. The
            # hold is the same; the reason no longer reads as an oversize input.
            entry.update(status="held", reason="original_text_absent")
            return None
        if len((r["title"] + r["body"]).encode("utf-8")) > p["max_input_characters"]:
            entry.update(status="held", reason="original_input_bound")
            return None
        return prior, grant, entry

    for r in records:
        key = family + ":" + r["source_identity"]
        try:
            ready = free_checks(r)
        except Exception as exc:
            # Nothing was sent. Keep the entry as it was and go on.
            places.append(error_place(exc))
            unchecked.append(key)
            result.pop(key, None)
            if key in state:
                result[key] = json.loads(json.dumps(state[key]))
            continue
        if ready is None:
            continue
        prior, grant, entry = ready

        def defer():
            # Deferral is not a new attempt. Keep the last failure/QA
            # disposition intact when another record takes this run's slot.
            if prior.get("status") in ("pending", "retriable"):
                result[key] = prior
            else:
                entry.update(status="pending")

        if exhausted or used >= p["max_records_per_run"]:
            defer()
            continue
        if analyzer is None:
            analyzer = (analyzer_factory or Analyzer)()
            if analyzer_factory is None:
                # Queue attempts, not hidden SDK retries, govern private spend.
                budget = bound_private_calls(analyzer, p, summary_tokens(family))
        if budget is not None:
            # A later record that no longer fits the run's reservation waits
            # for the next run. The first record keeps the in-call spend hold.
            if used and not budget.fits(len((r["title"] + r["body"]).encode("utf-8"))):
                exhausted = True
                defer()
                continue
            budget.begin_record()
        if used and checkpoint is not None:
            # This record is still as the last run left it.
            saved = {k: v for k, v in result.items() if k != key}
            checkpoint({**saved, key: state[key]} if key in state else saved)
        used += 1
        returned = False
        try:
            reading = analyzer.analyze_record(r["title"], r["body"], profile_for_record(r))
            returned = True
            if reading_observer is not None:
                reading_observer(r["source_identity"], reading)
            if reading and reading.get("passed_relevance") is False:
                entry.update(status="not_selected")
                continue
            if type(reading) is dict and "claims" in reading:
                # Claim-grounded contract: deterministic verification and
                # selection; the family's quality check re-verifies the result.
                from processing.claim_grounding import select
                reading = select(r, reading)
            elif (type(reading) is dict and reading.get("passed_relevance") is True
                  and "summary_english" not in reading
                  and getattr(profile_for_source(family), "claims_contract", False)):
                # The analyzer returns only its relevance partial when the
                # claims call fails (unparseable reply, invalid contract or
                # fidelity failure). Name that failure instead of letting the
                # legacy verifier report daily_summary_invalid. Same hold,
                # same counted attempt; a legacy-shaped reading is unaffected.
                raise IntakeHold("daily_claims_analysis_failed")
            reading = source.select_reading(r, reading)
            quality = quality_check(r, reading)
            output = {
                **{k: r[k] for k in PUBLIC_FIELDS[:7]},
                "summary": reading["summary_english"], "categories": reading["categories"],
                "model_flagged": reading["is_significant"],
                # Explanation must pass the same output non-disclosure gate.
                "flag_reason": reading.get("significance_reasoning") if reading["is_significant"] else None,
                "model_id": reading["model_id"], "prompt_version": reading["prompt_version"],
                "quality_sha256": quality, "policy_sha256": policy_binding(p),
            }
            # For a family that opts in, its public attribution check is applied
            # before signing. Public admission runs the same check
            # (validate_output). An output it would hold for attribution is then
            # a QA failure, not signed "complete" here, where it would use the
            # item's completion and never publish. A model flag stays a public
            # editorial disposition: it completes here and admission holds it.
            if source.output_check_before_signing:
                attribution_hold = source.output_hold(dict(output, model_flagged=False,
                                                           flag_reason=None))
                if attribution_hold:
                    raise IntakeHold(attribution_hold)
            entry.update(status="complete", output=output)
        except FatalAPIError:
            entry.update(status="pending", reason="account_blocked")
            break
        except Exception as exc:
            expected = isinstance(exc, (AnalysisError, IntakeHold))
            if expected and used > 1 and str(exc) == "daily_private_spend_bound":
                # The run's reservation ran out mid-record: not a QA attempt.
                exhausted = True
                defer()
                continue
            disposition = processing_state.classify(
                attempts_before=entry["attempts"], has_body=True,
                failure=processing_state.ANALYSIS_INCOMPLETE,
                budget=grant["ceiling"] if grant is not None else processing_state.RETRY_BUDGET)
            entry.update(status=disposition.state, attempts=disposition.attempts,
                         reason="analysis_or_quality_failed")
            if isinstance(exc, IntakeHold):
                entry["quality_hold"] = str(exc)  # fixed diagnostic, never source text
            if not expected:
                # The defect may affect every record: make no further call in
                # this run. A call that did not return may still be billed.
                entry["quality_hold"] = UNEXPECTED_ERROR
                places.append(error_place(exc))
                cost_known, exhausted = returned, True
            if isinstance(exc, ClaimHold):
                # Fixed per-claim codes only. The same codes under the same
                # prompt and verifier versions twice in a row cannot change on
                # a third paid call: pause without one. The attempt counts.
                entry["claim_holds"] = exc.claim_holds
                signature = digest({"prompt_version": exc.prompt_version,
                                    "quality_version": source.quality_version,
                                    "codes": sorted(h["code"] for h in exc.claim_holds)})
                if prior.get("failure_signature") == signature and entry["status"] == "retriable":
                    entry.update(status="paused", reason="deterministic_failure_repeated",
                                 pause={"kind": "deterministic",
                                        "prompt_version": exc.prompt_version,
                                        "quality_version": source.quality_version})
                entry["failure_signature"] = signature
    usage_record = None
    if analyzer is not None:
        from analysis.usage import build_run_record
        from config import ANALYSIS_MODEL, RELEVANCE_MODEL
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        usage_record = build_run_record(analyzer.usage, run_date=now.date().isoformat(),
            recorded_at=now.isoformat(), run_status="private_source_processing",
            analysis_model=ANALYSIS_MODEL, relevance_model=RELEVANCE_MODEL,
            articles_queued=used,
            articles_fully_analyzed=sum(1 for k, v in result.items()
                if k.startswith(family + ":") and v.get("status") == "complete"
                and state.get(k, {}).get("status") != "complete"))
    if places:
        raise UnexpectedRecordFailure(places, result, usage_record or [],
                                      cost_known=cost_known, unchecked=unchecked)
    return result, usage_record or []


def sign_outputs(state, *, family, policy, key, selected_record=None, collection=None,
                 verified_records=()):
    """Sign the family's outputs. ``collection=None`` emits the exact /1 packet
    and MAC; a facts dict emits /2 with that block, MACed under DOMAIN_V2. A
    block that fails validation is replaced by a not-attested one, never
    dropped or signed as given. A packet with eligible optional title and text
    components uses /3 with a separate MAC domain."""
    p = policy["sources"][family]
    need(p["private_model_processing"] and p["public_machine_explanation"]
         and p["unattended_release"], "daily_output_rights_held")
    need(type(key) is str and len(key) >= 32, "daily_bridge_key_invalid")
    # The Singapore pilot selects one original in private_run. Do not re-sign
    # an older completed ledger row or withdraw unrelated held identities.
    # This selection is an optional boundary for other families and synthetic
    # direct-sign tests; private_run REQUIRES it for Singapore pilot execution.
    selected_identity = None
    if selected_record is not None:
        need(attended_only(family) and type(selected_record) is dict
             and selected_record.get("source_family") == family
             and type(selected_record.get("source_identity")) is str,
             "daily_singapore_pilot_selection_invalid")
        selected_identity = selected_record["source_identity"]
    outputs = [v["output"] for k, v in sorted(state.items())
               if k.startswith(family + ":") and v.get("status") == "complete"
               and (selected_identity is None or k == family + ":" + selected_identity)
               and v["output"]["source_identity"] not in p["excluded_source_identities"]
               and v["output"]["policy_sha256"] == policy_binding(p)]
    # A resumable source-wide hold neither releases nor withdraws: already
    # public records stay as they are until the evidence is valid again.
    resumable = source_for(family).resumable_holds
    held = [k[len(family)+1:] for k, v in sorted(state.items())
            if k.startswith(family + ":") and v.get("status") in ("held", "paused")
            and v.get("reason") not in resumable
            and (selected_identity is None or k == family + ":" + selected_identity)]
    if selected_record is not None:
        need(len(outputs) <= 1 and len(held) <= 1,
             "daily_singapore_pilot_envelope_exceeds_one")
        expected = ("source_identity", "source_git_commit", "source_run",
                    "metadata_version_sha256", "content_sha256", "capture_sha256")
        need(all(out.get(k) == selected_record.get(k) for out in outputs for k in expected),
             "daily_singapore_pilot_version_mismatch")
    packet = {"schema": SCHEMA_V1, "family": family,
              "source_repository": PRIVATE_REPO, "source_ref": REFS[family],
              "processor_commit": git(ROOT, "rev-parse", "HEAD").decode().strip(), "records": outputs,
              "held": held}
    domain = DOMAIN
    if collection is not None:
        from core.collection import attempts
        facts = attempts.validate(collection)
        if facts is None or facts["family"] != family:
            commit = collection.get("custody_commit") if isinstance(collection, dict) else None
            facts = attempts.unattested(
                family, commit if isinstance(commit, str) and COMMIT.fullmatch(commit)
                else "0" * 40, "collection_attestation_invalid")
        packet["schema"], packet["collection"], domain = SCHEMA_V2, facts, DOMAIN_V2
    if family == daily_record_originals.AFP and collection is not None and verified_records:
        publishable = {out["source_identity"] for out in outputs}
        originals = daily_record_originals.project(
            (r for r in verified_records if r["source_identity"] in publishable),
            state, family, daily_record_originals.load_pins())
        if originals:
            packet["schema"], packet["originals"], domain = SCHEMA_V3, originals, DOMAIN_V3
    raw = canonical(packet)
    need(len(raw) <= 512000, "daily_envelope_too_large")
    return {"packet": packet, "mac": hmac.new(key.encode(), domain + raw, hashlib.sha256).hexdigest()}


def admit(conn, envelope, *, family, policy, key):
    """Atomic public admission; pinned policy and existing source metadata win."""
    source = source_for(family)
    need(source is not None and type(key) is str and len(key) >= 32 and type(envelope) is dict
         and set(envelope) == {"packet", "mac"}, "daily_envelope_invalid")
    packet = envelope["packet"]
    need(type(packet) is dict, "daily_envelope_invalid")
    raw = canonical(packet)
    schema = packet.get("schema")
    need(type(schema) is str and schema in PACKET_DOMAINS, "daily_envelope_source_mismatch")
    domain = PACKET_DOMAINS[schema]
    need(len(raw) <= 512000 and type(envelope["mac"]) is str
         and hmac.compare_digest(hmac.new(key.encode(), domain + raw, hashlib.sha256).hexdigest(),
                                 envelope["mac"]), "daily_envelope_mac_invalid")
    p = policy["sources"][family]
    need(p["private_model_processing"] and p["public_machine_explanation"] and p["unattended_release"],
         "daily_output_rights_held")
    # The `collection` block is deliberately not read here: admission of the
    # records never depends on it. See collection_facts().
    need(set(packet) == PACKET_FIELDS[schema] and packet["family"] == family and packet["source_repository"] == PRIVATE_REPO
         and packet["source_ref"] == REFS[family] and type(packet["records"]) is list
         and type(packet["held"]) is list and all(type(s) is str for s in packet["held"]),
         "daily_envelope_source_mismatch")
    if schema == SCHEMA_V3:
        originals = packet["originals"]
        need(family == daily_record_originals.AFP and type(originals) is list
             and 0 < len(originals) <= len(packet["records"])
             and daily_record_originals.is_already_applied(conn),
             "daily_original_components_invalid")
    else:
        originals = ()
    if attended_only(family):
        # A one-item pilot is limited at public admission too. The MAC alone
        # authenticates the signer, but cannot compensate for an old multi-row
        # processor output or a mistakenly re-signed whole ledger.
        need(len(packet["records"]) <= 1 and len(packet["held"]) <= 1
             and not (packet["records"] and packet["held"]),
             "daily_singapore_pilot_envelope_exceeds_one")
    need(type(packet["processor_commit"]) is str and COMMIT.fullmatch(packet["processor_commit"]),
         "daily_processor_pin_invalid")
    need(_is_ancestor(ROOT, packet["processor_commit"], "HEAD"), "daily_processor_not_in_public_history")
    gate = source.release_hold()
    need(gate is None, gate)
    from migrations.versions.m0015_daily_machine_records import is_already_applied
    need(is_already_applied(conn) and source.admission_ready(conn), "daily_migration_required")
    accepted, held = 0, []
    accepted_identities = set()
    originals_admitted = originals_unchanged = 0
    with conn:
        for ident in packet["held"]:
            conn.execute("UPDATE daily_machine_records SET publication_state='held' "
                         "WHERE source_family=? AND source_identity=? AND publication_state!='held'", (family, ident))
        for r in packet["records"]:
            try:
                # The private signer re-sends every completed output each run.
                # One already stored here under this same pair is the released
                # record itself, not a new output: it keeps its historical pair
                # so its policy binding can still follow the pinned policy.
                # Nothing is inserted on that path (see `prior` below).
                stored = conn.execute(
                    "SELECT 1 FROM daily_machine_records WHERE source_family=? "
                    "AND source_identity=? AND prompt_version=?",
                    (family, r.get("source_identity") if type(r) is dict else None,
                     r.get("prompt_version") if type(r) is dict else None)).fetchone()
                validate_output(r, family, p, released=stored is not None)
                need(r["source_identity"] not in packet["held"], "daily_output_also_held")
                if source.parent:
                    link = source.parent_link(conn, r["source_identity"])
                    need(link is not None and link["metadata_version_sha256"] == r["metadata_version_sha256"]
                         and link["content_sha256"] == r["content_sha256"]
                         and link["capture_sha256"] == r["capture_sha256"],
                         "daily_admitted_source_version_mismatch")
                else:
                    link = conn.execute("SELECT metadata_version_sha256,first_seen_run FROM "
                        "regional_official_source_links WHERE source_family=? AND source_identity=?",
                        (family, r["source_identity"])).fetchone()
                    need(link is not None and link[0] == r["metadata_version_sha256"]
                         and link[1] == r["source_run"], "daily_admitted_source_version_mismatch")
                prior = conn.execute("SELECT summary,content_sha256,capture_sha256,metadata_version_sha256,policy_sha256 FROM daily_machine_records "
                    "WHERE source_family=? AND source_identity=?", (family, r["source_identity"])).fetchone()
                if prior:
                    need(tuple(prior[:4]) == (r["summary"], r["content_sha256"], r["capture_sha256"],
                                          r["metadata_version_sha256"]), "daily_released_version_changed")
                    if prior[4] != r["policy_sha256"]:
                        conn.execute("UPDATE daily_machine_records SET policy_sha256=? "
                                     "WHERE source_family=? AND source_identity=?",
                                     (r["policy_sha256"], family, r["source_identity"]))
                    accepted_identities.add(r["source_identity"])
                    continue
                values = [canonical(r[k]).decode() if k == "categories" else r[k] for k in PUBLIC_FIELDS]
                columns = ["categories_json" if k == "categories" else k for k in PUBLIC_FIELDS]
                conn.execute("INSERT INTO daily_machine_records (" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in values) + ")", values)
                accepted += 1
                accepted_identities.add(r["source_identity"])
            except IntakeHold as exc:
                held.append(str(exc))
        if family == daily_record_originals.AFP:
            pins = daily_record_originals.load_pins()
            daily_record_originals.prune(conn, pins)
            for component in originals:
                identity = component.get("source_identity") if type(component) is dict else None
                if (type(identity) is not str or identity not in accepted_identities
                        or component.get("source_family") != family):
                    held.append("daily_original_parent_unaccepted")
                    continue
                disposition = daily_record_originals.store(conn, component, pins)
                if disposition == "held":
                    held.append("daily_original_version_or_policy_held")
                elif disposition == "inserted":
                    originals_admitted += 1
                elif disposition == "duplicate":
                    # The signer re-sends every pinned component each run; an
                    # identical stored one is already public, not a new admission.
                    originals_unchanged += 1
    # Signed paused holds are applied above as withdrawals only. Report which
    # of them are not currently released (identities only), so the receipt
    # does not silently drop them. Status semantics are unchanged.
    still_held = []
    for ident in sorted(set(packet["held"])):
        if conn.execute("SELECT 1 FROM daily_machine_records WHERE source_family=? "
                        "AND source_identity=? AND publication_state='released'",
                        (family, ident)).fetchone() is None:
            still_held.append(ident)
    result = {"admitted": accepted, "holds": held}
    if still_held:
        # Present only when non-empty, so the receipt shape is otherwise unchanged.
        result["signed_held"] = still_held
    if originals:
        result["originals_admitted"] = originals_admitted
        result["originals_unchanged"] = originals_unchanged
    return result


def collection_facts(packet) -> Optional[dict]:
    """The packet's validated collection facts, from an already admitted packet.

    None for a /1 packet (no facts). For /2 or /3, the validated block, or a
    not-attested marker when the signed block is malformed: a defect in the
    attestation never blocks the records, it is reported instead.
    """
    if not (isinstance(packet, dict) and packet.get("schema") in (SCHEMA_V2, SCHEMA_V3)):
        return None
    from core.collection import attempts
    facts = attempts.validate(packet.get("collection"))
    if facts is None or facts["family"] != packet.get("family"):
        return {"attested": False, "reason": "collection_attestation_invalid"}
    return facts


def _is_ancestor(repo, older, newer):
    try:
        return subprocess.run(
            ["git", "-C", str(repo), "merge-base", "--is-ancestor", older, newer],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def resume(state, key, attempt_grants=None):
    """Explicit reversible exception recovery; changed versions require review.

    The attempt count is preserved, never reset. An item already at its
    ceiling is refused (`daily_resume_budget_exhausted`): otherwise every
    resume would buy one more paid attempt. The ceiling is RETRY_BUDGET, or
    the ceiling of a dated grant in config/daily_attempt_grants.json for this
    exact version, which process() already applies without a resume.
    """
    need(key in state and state[key].get("status") != "complete", "daily_resume_invalid")
    grants = load_attempt_grants() if attempt_grants is None else attempt_grants
    family, identity = key.split(":", 1)
    grant = attempt_grant(grants, family, identity, state[key].get("version"))
    try:
        disposition = processing_state.resume(
            state[key].get("attempts"),
            budget=grant["ceiling"] if grant is not None else processing_state.RETRY_BUDGET)
    except ValueError:
        raise IntakeHold("daily_resume_budget_exhausted") from None
    state[key].update(status="pending", attempts=disposition.attempts)
    state[key].pop("reason", None)
    return state


def validate_output(r, family, p, *, released=False):
    """Admission check by default. `released=True` is for reading a record that
    is already published: only the prompt-version allowlist widens, to that
    source's own released_prompt_versions; every other check is identical."""
    source = source_for(family)
    need(source is not None and type(r) is dict and set(r) == set(PUBLIC_FIELDS)
         and r["source_family"] == family and r["policy_sha256"] == policy_binding(p),
         "daily_output_schema_or_policy_invalid")
    need(not source.is_held_source(r), "daily_source_semantic_anomaly")
    need(r["source_identity"] not in p["excluded_source_identities"],
         "daily_owner_excluded_source_identity")
    need(all(type(r[k]) is str and SHA.fullmatch(r[k]) for k in (
        "metadata_version_sha256", "content_sha256", "capture_sha256", "quality_sha256", "policy_sha256"))
         and type(r["source_git_commit"]) is str and COMMIT.fullmatch(r["source_git_commit"]),
         "daily_output_provenance_invalid")
    need(type(r["summary"]) is str and 5 <= len(r["summary"].split()) <= 90
         and type(r["model_flagged"]) is bool
         and ((not r["model_flagged"] and r["flag_reason"] is None) or
              (r["model_flagged"] and type(r["flag_reason"]) is str and bool(r["flag_reason"].strip())))
         and type(r["categories"]) is list and r["categories"]
         and all(type(c) is str and c in profile_for_source(family).categories for c in r["categories"])
         and type(r["model_id"]) is str and bool(r["model_id"])
         and r["prompt_version"] in allowed_prompt_versions(family, released=released),
         "daily_output_incomplete")
    hold = source.output_hold(r)
    need(hold is None, hold)
    need(len((r["summary"] + " " + (r["flag_reason"] or "")).split()) <= 90,
         "daily_explanation_word_limit")


def allowed_prompt_versions(family, *, released=False):
    source = source_for(family)
    need(source is not None, "daily_processing_source_family_mismatch")
    return source.prompt_versions + source.released_prompt_versions if released else source.prompt_versions
