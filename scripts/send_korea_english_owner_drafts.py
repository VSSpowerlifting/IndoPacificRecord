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
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

from core.korea_english_publication import public_registry, KoreaEnglishHold
from core.korea_published_originals import read_release_index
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


def read_receipts(path=RECEIPT_PATH):
    p=Path(path)
    need(p.is_file() and not p.is_symlink() and p.stat().st_size < 100000,
         "korea_english_owner_delivery_ledger_missing")
    try:
        d=json.loads(p.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        raise KoreaEnglishHold("korea_english_owner_delivery_ledger_invalid") from None
    need(type(d) is dict and set(d)=={"schema","delivered"}
         and d["schema"]==SCHEMA and type(d["delivered"]) is list
         and len(d["delivered"])<=150,"korea_english_owner_delivery_ledger_invalid")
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


def plan_run(ledger=RECEIPT_PATH):
    """Select eligible sources within the per-run spending envelope.

    The existing draft() source gate remains authoritative. A source that
    cannot fit its input budget is explicitly held, not silently admitted,
    removed from the published index, reflowed or marked delivered. A long
    original admitted for chunked translation has a larger worst case, so a
    run is filled oldest-first against the same worst-case call and
    output-token envelope that MAX_DRAFTS within-bound sources already had,
    and stops at the first eligible source that does not fit (it is never
    skipped, so it heads the next run, where it always fits alone). That
    source is deferred, not held. Returns already-public identities and
    fixed reason codes only.
    """
    receipts, known=read_receipts(ledger)
    originals=read_release_index()
    reviewed={r["source_identity"] for r,_,_ in public_registry()}
    selected, held, deferred=[],[],[]
    calls=tokens=0
    for row in sorted(originals,key=lambda r:(r["publisher_posted_date"],
                                               r["source_identity"])):
        key=(row["source_identity"],row["original_text_sha256"])
        if key in known or row["source_identity"] in reviewed:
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
    return selected, receipts, held, deferred


def pending_with_budget_holds(ledger=RECEIPT_PATH):
    selected, receipts, held, _ = plan_run(ledger)
    return selected, receipts, held


def pending(ledger=RECEIPT_PATH):
    selected, receipts, _ = pending_with_budget_holds(ledger)
    return selected, receipts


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
    body=(json.dumps(review,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode("utf-8")
    need(len(body)<=1_000_000,"korea_owner_draft_too_large")
    message.add_attachment(body,maintype="application",subtype="json",
                           filename="korea-"+row["source_identity"].split(":")[1]+"-UNREVIEWED.json")
    if send is not None:
        send(message)
    else:
        with smtplib.SMTP_SSL("smtp.gmail.com",465,
                             context=ssl.create_default_context(),timeout=30) as smtp:
            smtp.login(sender,password)
            smtp.send_message(message)


def run(*, ledger=RECEIPT_PATH, client, sender, recipient, password, send=None):
    need(type(sender) is str and type(recipient) is str
         and sender and recipient,
         "korea_owner_delivery_addresses_invalid")
    rows,data,holds,deferred=plan_run(ledger)
    sent=[]
    for row in rows:
        draft_packet,receipt=draft(row,client=client)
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
        sent.append(entry["source_identity"])
    # A hold must never look like a healthy quiet run: a run that delivered
    # nothing but has held sources reports a distinct status (main() exits 3).
    if sent:
        status="OWNER_PRIVATE_DRAFTS_DELIVERED"
    elif holds:
        status=HELD_ONLY_STATUS
    else:
        status="NO_NEW_ENGLISH_DRAFTS"
    return {"status":status,
            "count":len(sent),"ids":sent,"public_writes":0,
            "held_source_budget":holds,"held_count":len(holds),
            "deferred_run_budget":deferred}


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
        import anthropic
        result=run(client=anthropic.Anthropic(),sender=sender,
                   recipient=recipient,password=password)
        print(json.dumps(result,sort_keys=True))
        return HELD_ONLY_EXIT if result["status"]==HELD_ONLY_STATUS else 0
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
