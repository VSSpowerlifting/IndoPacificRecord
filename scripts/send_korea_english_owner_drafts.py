"""Send each verified Korean source's English draft to owner ONCE, privately.

Reads only already published government text. Makes two source-bounded drafting stages, each allowing one JSON-only
format retry per selected source. Never emails editor/Dylan or publishes generated
translation/analysis; a successful owner-only SMTP send earns a hash receipt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from core.korea_english_publication import public_registry, KoreaEnglishHold
from core.korea_published_originals import is_pdf_derived, read_release_index
from core.record_corrections import load_withdrawals
from scripts.draft_korea_english_analysis import (
    RUN_CALL_CEILING, RUN_OUTPUT_TOKEN_CEILING, RUN_SOURCES,
    copy_disclosure, draft, footer_disclosure, source_paragraphs,
    translation_call_count,
    worst_case_calls, worst_case_output_tokens,
)

ROOT = Path(__file__).resolve().parents[1]
RECEIPT_PATH = ROOT / "research/korea_english_draft_handoff_receipts.json"
SCHEMA = "ipr-korea-private-english-editorial-handoff/1"
MAX_DRAFTS = 2
if MAX_DRAFTS != RUN_SOURCES:  # the run envelope is sized from RUN_SOURCES
    raise RuntimeError("korea_owner_draft_run_envelope_mismatch")
HELD_ONLY_STATUS = "HELD_ONLY_SOURCE_BUDGET"
HELD_ONLY_EXIT = 3
ITEM_HOLD_STATUS = "ITEM_MODEL_OUTPUT_HOLD_RECORDED"
ITEM_HOLD_EXIT = 4
# Owner email and receipt succeeded but the optional private reviewer copy
# could not be written: visible failure, no re-draft.
REVIEW_COPY_HOLD_EXIT = 5
# Per-source backoff after a draft that failed on model output (a fixed
# KoreaEnglishHold from draft()). Each recorded failure doubles the wait
# before the same exact source version is tried again: 24h, 48h, 96h, ...
# capped at 16 days. Failure rows are append-only evidence; they are never
# reset, and a backed-off source never blocks the sources behind it.
BACKOFF_BASE_HOURS = 24
BACKOFF_MAX_HOURS = 16 * 24
# Bounded so a full ledger (150 deliveries + 150 failures) stays under the
# 100,000-byte read_receipts limit even with 128-character reason codes.
MAX_FAILED_ATTEMPT_ROWS = 150
REASON = re.compile(r"[a-z][a-z0-9_]{2,127}\Z")
STAMP = "%Y-%m-%dT%H:%M:%SZ"


def need(ok, reason):
    if not ok:
        raise KoreaEnglishHold(reason)


def address(text):
    from email.utils import getaddresses
    need(type(text) is str and "\r" not in text and "\n" not in text,
         "korea_owner_email_address_invalid")
    parsed = getaddresses([text])
    need(len(parsed) == 1 and parsed[0][1].count("@") == 1,
         "korea_owner_email_address_invalid")
    return parsed[0][1]


def _utc(value):
    if type(value) is not str:
        return None
    try:
        return datetime.strptime(value,STAMP).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def backoff_until(failures):
    """Earliest UTC retry time after ``failures`` (their timestamps)."""
    hours=min(BACKOFF_BASE_HOURS*2**(len(failures)-1),BACKOFF_MAX_HOURS)
    return max(failures)+timedelta(hours=hours)


def read_receipts(path=RECEIPT_PATH):
    p=Path(path)
    need(p.is_file() and not p.is_symlink() and p.stat().st_size < 100000,
         "korea_english_owner_delivery_ledger_missing")
    try:
        d=json.loads(p.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        raise KoreaEnglishHold("korea_english_owner_delivery_ledger_invalid") from None
    need(type(d) is dict and set(d) in ({"schema","delivered"},
                                        {"schema","delivered","failed_attempts"})
         and d["schema"]==SCHEMA and type(d["delivered"]) is list
         and len(d["delivered"])<=150,"korea_english_owner_delivery_ledger_invalid")
    failed=d.get("failed_attempts",[])
    need(type(failed) is list and len(failed)<=MAX_FAILED_ATTEMPT_ROWS,
         "korea_english_owner_failure_ledger_invalid")
    for item in failed:
        need(type(item) is dict and set(item)=={
             "source_identity","source_sha256","reason_code","failed_at_utc"}
             and type(item["source_identity"]) is str
             and type(item["source_sha256"]) is str
             and re.fullmatch(r"[0-9a-f]{64}",item["source_sha256"])
             and type(item["reason_code"]) is str
             and REASON.fullmatch(item["reason_code"])
             and _utc(item["failed_at_utc"]) is not None,
             "korea_english_owner_failure_row_invalid")
    known=set()
    for item in d["delivered"]:
        need(type(item) is dict and set(item)=={
             "source_identity","source_sha256","draft_sha256",
             "model_id","delivered_at_utc"},
             "korea_english_owner_delivery_row_invalid")
        key=(item["source_identity"],item["source_sha256"])
        need(key not in known and
             all(type(item[k]) is str and re.fullmatch(r"[0-9a-f]{64}",item[k])
                 for k in ("source_sha256","draft_sha256")),
             "korea_english_owner_delivery_duplicate_or_digest_invalid")
        known.add(key)
    return d, known


def plan_run(ledger=RECEIPT_PATH, *, now=None):
    selected, receipts, held, deferred, _ = plan_run_with_backoff(
        ledger, now=now)
    return selected, receipts, held, deferred


def model_output_backoff(ledger=RECEIPT_PATH, *, now=None):
    return plan_run_with_backoff(ledger, now=now)[4]


def plan_run_with_backoff(ledger=RECEIPT_PATH, *, now=None):
    """Select eligible sources within the per-run spending envelope.

    The existing draft() source gate remains authoritative. A source that
    cannot fit its input budget is explicitly held, not silently admitted,
    removed from the published index, reflowed or marked delivered. A long
    original admitted for chunked translation has a larger worst case, so a
    run is filled oldest-first against the same worst-case call and
    output-token envelope that MAX_DRAFTS within-bound sources already had,
    and stops at the first eligible source that does not fit (it is never
    skipped, so it heads the next run, where it always fits alone). That
    source is deferred, not held. A source version whose recorded model-
    output failures put it inside its backoff window (backoff_until) is
    skipped for this run and reported, so a repeatedly failing head item
    neither pays again on every run nor blocks the queue behind it.
    Returns already-public identities and fixed reason codes only.
    """
    receipts, known=read_receipts(ledger)
    now=now or datetime.now(timezone.utc)
    # Pre-spend: a run must always be able to record the failure of every
    # source it pays for, or that source would pay again next run.
    need(len(receipts.get("failed_attempts",[]))
         <= MAX_FAILED_ATTEMPT_ROWS-MAX_DRAFTS,
         "korea_english_owner_failure_ledger_full")
    failures={}
    for item in receipts.get("failed_attempts",[]):
        failures.setdefault((item["source_identity"],item["source_sha256"]),
                            []).append(_utc(item["failed_at_utc"]))
    originals=read_release_index()
    withdrawn=load_withdrawals()
    reviewed={r["source_identity"] for r,_,_ in public_registry()}
    selected, held, deferred, backoff=[],[],[],[]
    calls=tokens=0
    for row in sorted(originals,key=lambda r:(r["publisher_posted_date"],
                                               r["source_identity"])):
        key=(row["source_identity"],row["original_text_sha256"])
        if key in known or row["source_identity"] in reviewed:
            continue
        # Founder decision 2: PDF-derived originals never reach a model.
        if is_pdf_derived(row):
            continue
        if row["official_url"] in withdrawn:
            continue
        if key in failures and now < backoff_until(failures[key]):
            backoff.append({
                "source_identity":row["source_identity"],
                "failed_attempts":len(failures[key]),
                "retry_after_utc":backoff_until(failures[key]).strftime(STAMP)})
            continue
        try:
            source_paragraphs(row)
            chunks=translation_call_count(row)
        except KoreaEnglishHold as exc:
            if str(exc) != "korea_model_input_over_bounded_budget":
                raise
            held.append({"source_identity": row["source_identity"],
                         "reason_code": "korea_model_input_over_bounded_budget"})
            continue
        if deferred:
            deferred.append(row["source_identity"])
            continue
        fits=(len(selected) < MAX_DRAFTS
              and calls+worst_case_calls(chunks) <= RUN_CALL_CEILING
              and tokens+worst_case_output_tokens(chunks)
              <= RUN_OUTPUT_TOKEN_CEILING)
        if fits:
            selected.append(row)
            calls+=worst_case_calls(chunks)
            tokens+=worst_case_output_tokens(chunks)
        else:
            deferred.append(row["source_identity"])
    return selected, receipts, held, deferred, backoff


def pending_with_budget_holds(ledger=RECEIPT_PATH):
    selected, receipts, held, _ = plan_run(ledger)
    return selected, receipts, held


def pending(ledger=RECEIPT_PATH):
    selected, receipts, _ = pending_with_budget_holds(ledger)
    return selected, receipts


def attachment_bytes(review):
    """Exact bytes of the owner email attachment (and of any private review
    copy): indented JSON. The ledger hash is of the canonical form instead."""
    body=(json.dumps(review,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode("utf-8")
    need(len(body)<=1_000_000,"korea_owner_draft_too_large")
    return body


def review_outbox(path):
    """Optional private outbox for founder-designated reviewer delivery.

    Unset means disabled, exactly the previous behaviour. A set path must be
    an existing owner-only (0700) directory outside this public repository;
    anything else holds before any model call.
    """
    if not path:
        return None
    p=Path(path)
    need(p.is_absolute() and p.is_dir() and not p.is_symlink()
         and ROOT != p.resolve() and ROOT not in p.resolve().parents
         and os.stat(p).st_mode & 0o077 == 0,
         "korea_owner_review_outbox_invalid")
    return p


def _write_review_copy(outbox, row, review):
    flags=os.O_CREAT|os.O_EXCL|os.O_WRONLY
    if hasattr(os,"O_NOFOLLOW"): flags|=os.O_NOFOLLOW
    dest=outbox/(row["source_identity"].split(":")[1]+".json")
    with os.fdopen(os.open(dest,flags,0o600),"wb") as f:
        f.write(attachment_bytes(review))


def send_owner(row, review, receipt, *, sender, recipient, password,
               send=None):
    message=EmailMessage()
    message["From"]=sender
    message["To"]=recipient
    message["Reply-To"]=sender
    message["Subject"]="IPR Korea | PRIVATE translation and analysis review | "+row["source_identity"].split(":")[1]
    footer=footer_disclosure(row)
    excluded=""
    if footer is not None:
        excluded=(
            "Publisher contact block excluded from the model input: rule "
            +footer["rule_id"]+", original lines "+str(footer["first_index"])
            +"-"+str(footer["last_index"])+" ("+str(footer["line_count"])
            +" lines). SHA-256 of those exact lines joined with a newline "
            "(UTF-8): "+footer["removed_sha256"]+". In the attachment those "
            "lines carry a fixed placeholder, not a translation.\n\n"
        )
    copies=copy_disclosure(row)
    if copies is not None:
        excluded+=(
            "Translated in "+str(len(copies["calls"]))+" consecutive model "
            "calls of at most 50 source lines each: "
            +"; ".join("original lines %d-%d (%d lines)" % call
                       for call in copies["calls"])+". "
            "Lines filled by Python, not the model (check them too): rule "
            +copies["numeric_rule"]+" copied these numeric-only lines "
            "verbatim: "+(", ".join(map(str,copies["numeric_indices"]))
                          or "none")+". Rule "+copies["repeat_rule"]
            +" reused the model translation of an identical earlier line "
            "(line <- first occurrence): "
            +(", ".join("%d<-%d" % pair for pair in copies["repeat_pairs"])
              or "none")+".\n\n"
        )
    message.set_content(
        "PRIVATE / UNREVIEWED — DO NOT PUBLISH\n\n"
        "Attached is a machine-generated English translation and analytical "
        "source note package for the exact published Korean official original.\n"
        "Original government URL: "+row["official_url"]+"\n"
        "Original text SHA-256: "+row["original_text_sha256"]+"\n"
        "Draft canonical SHA-256: "+receipt["review_sha256"]+"\n\n"
        +excluded+
        "Check every Korean-to-English segment, institutional names and "
        "chronology; confirm factual interpretation and original-Korean "
        "passage quotations. Source quotes do NOT independently corroborate "
        "the government's claims. To publish, change the JSON review fields "
        "only after a real editorial check, submit the reviewed packet as "
        "research/korea_english_reviewed/<newsId>.json in a reviewed PR, then "
        "use the separate owner-only exact-packet release workflow.\n"
        "No content in this email has been approved for the public site.\n"
    )
    body=attachment_bytes(review)
    message.add_attachment(body,maintype="application",subtype="json",
                           filename="korea-"+row["source_identity"].split(":")[1]+"-UNREVIEWED.json")
    if send is not None:
        send(message)
    else:
        with smtplib.SMTP_SSL("smtp.gmail.com",465,
                             context=ssl.create_default_context(),timeout=30) as smtp:
            smtp.login(sender,password)
            smtp.send_message(message)


def _write_ledger(ledger, data):
    p=Path(ledger)
    temp=p.with_name(p.name+".new-delivery")
    need(not temp.exists() and not temp.is_symlink(),
         "korea_delivery_ledger_temp_path_exists")
    flags=os.O_CREAT|os.O_EXCL|os.O_WRONLY
    if hasattr(os,"O_NOFOLLOW"): flags|=os.O_NOFOLLOW
    with os.fdopen(os.open(temp,flags,0o644),"w",encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False,sort_keys=True,separators=(",",":"))
        f.write("\n")
    os.replace(temp,p)


def run(*, ledger=RECEIPT_PATH, client, sender, recipient, password, send=None,
        now=None, outbox=None):
    need(type(sender) is str and type(recipient) is str
         and sender and recipient,
         "korea_owner_delivery_addresses_invalid")
    outbox=review_outbox(outbox)
    rows,data,holds,deferred,backoff=plan_run_with_backoff(ledger,now=now)
    sent,failed,copied,copy_failed=[],[],[],[]
    for row in rows:
        try:
            draft_packet,receipt=draft(row,client=client)
        except KoreaEnglishHold as exc:
            # A fixed draft hold is this source's model output failing its
            # contract after calls were paid. Record it (append-only) so the
            # source backs off, then continue with the next source already
            # inside this run's envelope. Provider, network and other errors
            # are not item-specific and still stop the run unrecorded.
            reason=safe_hold_reason(exc)
            data.setdefault("failed_attempts",[]).append({
                "source_identity":row["source_identity"],
                "source_sha256":row["original_text_sha256"],
                "reason_code":reason,
                "failed_at_utc":datetime.now(timezone.utc).strftime(STAMP),
            })
            need(len(data["failed_attempts"])<=MAX_FAILED_ATTEMPT_ROWS,
                 "korea_english_owner_failure_ledger_full")
            _write_ledger(ledger,data)
            failed.append({"source_identity":row["source_identity"],
                           "reason_code":reason})
            continue
        need(receipt["machine_only"] and
             draft_packet["review"]["status"]=="machine_unreviewed",
             "korea_owner_mail_model_not_unreviewed")
        send_owner(row,draft_packet,receipt,
                   sender=sender,recipient=recipient,password=password,send=send)
        now=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        entry={
            "source_identity":row["source_identity"],
            "source_sha256":row["original_text_sha256"],
            "draft_sha256":receipt["review_sha256"],
            "model_id":draft_packet["model_id"],
            "delivered_at_utc":now,
        }
        data["delivered"].append(entry)
        # After a successful send, commit the receipt even if a later
        # candidate fails, so retry does not duplicate an earlier email.
        _write_ledger(ledger,data)
        sent.append(entry["source_identity"])
        if outbox is not None:
            # The email and its receipt are authoritative and already
            # committed; a failed private copy is reported (main exits 5),
            # never retried by re-drafting. The founder deposit tool is the
            # recovery path from the emailed attachment.
            try:
                _write_review_copy(outbox,row,draft_packet)
                copied.append(entry["source_identity"])
            except (OSError,KoreaEnglishHold):
                copy_failed.append(entry["source_identity"])
    # A hold must never look like a healthy quiet run: a run with a recorded
    # model-output failure (main() exits 4) or that delivered nothing but
    # has held sources (main() exits 3) reports a distinct status.
    if failed:
        status=ITEM_HOLD_STATUS
    elif sent:
        status="OWNER_PRIVATE_DRAFTS_DELIVERED"
    elif holds:
        status=HELD_ONLY_STATUS
    else:
        status="NO_NEW_ENGLISH_DRAFTS"
    return {"status":status,
            "count":len(sent),"ids":sent,"public_writes":0,
            "held_source_budget":holds,"held_count":len(holds),
            "deferred_run_budget":deferred,
            "model_output_failed":failed,
            "model_output_backoff":backoff,
            "private_review_copies":copied,
            "private_review_copy_failed":copy_failed}


def safe_hold_reason(error):
    """Static machine reasons only; never serialize arbitrary exception text."""
    if type(error) is KoreaEnglishHold:
        candidate=str(error)
        if re.fullmatch(r"[a-z][a-z0-9_]{2,127}",candidate):
            return candidate
    if isinstance(error,smtplib.SMTPException):
        return "korea_owner_private_smtp_delivery_failed"
    if type(error).__module__.split(".")[0]=="anthropic":
        return "korea_owner_model_api_request_failed"
    return "korea_owner_draft_processing_failed"


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--send-owner-only-unreviewed",action="store_true")
    args=p.parse_args(argv)
    try:
        need(args.send_owner_only_unreviewed,"korea_owner_draft_delivery_not_approved")
        from scripts.sunday_editorial_handoff import single_address
        sender=single_address(os.environ.get("IPR_SMTP_USER",""),"IPR_SMTP_USER")
        recipient=single_address(os.environ.get("IPR_PREVIEW_TO",""),"IPR_PREVIEW_TO")
        need(sender!=os.environ.get("IPR_EDITOR_TO","") and
             recipient!=os.environ.get("IPR_EDITOR_TO",""),
             "korea_owner_delivery_editor_recipient_forbidden")
        password="".join(os.environ.get("IPR_SMTP_APP_PASSWORD","").split())
        need(len(password)==16 and password.isascii() and password.isalnum(),
             "korea_owner_draft_smtp_credential_unavailable")
        need(bool(os.environ.get("ANTHROPIC_API_KEY")),
             "korea_owner_draft_anthropic_credential_unavailable")
        outbox=review_outbox(os.environ.get("IPR_KOREA_DRAFT_REVIEW_OUTBOX",""))
        import anthropic
        result=run(ledger=RECEIPT_PATH,client=anthropic.Anthropic(),sender=sender,
                   recipient=recipient,password=password,outbox=outbox)
        print(json.dumps(result,sort_keys=True))
        code={HELD_ONLY_STATUS:HELD_ONLY_EXIT,
              ITEM_HOLD_STATUS:ITEM_HOLD_EXIT}.get(result["status"],0)
        if code==0 and result["private_review_copy_failed"]:
            return REVIEW_COPY_HOLD_EXIT
        return code
    except Exception as exc:
        # Provider and SMTP exceptions may include private Korean source text.
        # Only predefined reason codes can enter the Actions log.
        print(json.dumps({"status":"HOLD",
                          "reason_code":safe_hold_reason(exc),
                          "unreviewed_content_logged":False,
                          "public_writes":0},sort_keys=True))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
