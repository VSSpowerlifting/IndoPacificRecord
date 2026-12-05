# Japan MOD: what the founder would need to attest or decide (D5)

**Status:** request for a founder decision. The 5 December 2026 directive
deferred D5 (human-attested terms capture and the MSIP allowlist). This page
lists exactly what is needed when the founder takes it up. Nothing here is an
attestation, and `jp_mod_news_ja` stays links-only.

Engineering has prepared and tested inert code: `core/japan_mod_policy_attestation.py`
(the policy-evidence slot) and `core/japan_mod_msip_screen.py` (the MSIP hold).
Neither is wired to a collector, workflow or processor. Background:
[JAPAN_MOD_SOURCE_USE_RESOLUTION_2026-12.md](JAPAN_MOD_SOURCE_USE_RESOLUTION_2026-12.md) §4–5.

## (a) Adopt a human-attested capture as MOD's policy evidence

MOD's terms page (`https://www.mod.go.jp/j/info/contents.html`) returns 403
with a JavaScript challenge to automated clients. IPR will not evade it. The
decision is whether a named person's own browser capture counts as the
trusted `policy_replay` for **`jp_mod_news_ja` only**. If yes, record:

1. **Adoption.** Engineering then sets `HUMAN_ATTESTED_POLICY_ADOPTED = True`
   in a reviewed PR citing the decision.
2. **Who may attest.** The named people go into `AUTHORIZED_ATTESTERS`. Their
   attestations are founder-delegated rights judgments.
3. **Freshness.** The standing gate's existing 7-day `MAX_POLICY_AGE` applies.
   That means one human capture a week while MOD text is processed. A lapse
   holds every MOD version with `japan_mod_policy_evidence_expired`. A longer
   window would be a separate decision.

## Each capture: what the attester does and confirms

1. In their own normal browser session, open the terms page and save the raw
   response body of the document request from the developer tools Network
   panel. Do not use "Save Page As", an archive or a cache copy.
2. Commit the bytes and a JSON record to `ipr-source-evidence-private` under
   `attestations/jp_mod_news_ja/policy/`. Never commit them to this
   repository. `draft_record()` fills the hash and size and leaves every
   judgment null.
3. Complete the record (`ipr-japan-mod-human-policy-attestation/1`):
   - attester name;
   - browser and version;
   - UTC observation time and UTC attestation time (within one day of each
     other);
   - PDL version cited (`1.0`);
   - any additions in MOD's important-information notice.
4. Answer four confirmations. Anything other than an explicit `true` holds.
   - (i) The page still applies PDL1.0 to ministry-owned content.
   - (ii) It permits reproduction and translation.
   - (iii) It keeps the third-party, separate-terms and statutory exclusions.
   - (iv) It is not withdrawn or materially changed.

The code checks the record shape, the hash and size at a pinned private
commit, that the bytes are not a challenge page, that they name PDL1.0, and
the observation age. It holds no list of MOD's clauses, because nobody has
been able to read the current page. The substance rests on the four
confirmations.

## (b) MSIP sensitivity-label allowlist

The archived MOD PDF carries Microsoft MSIP sensitivity-label metadata. Until
there are entries, every labelled PDF holds with
`japan_mod_msip_label_not_allowlisted`. For each label to allow, the founder
records:

- the label GUID and its exact display name, read from the document
  properties of private blob `1e4322192baa2e046ceab4210439ea558798593a`;
- a determination that the label imposes no restriction on reuse of
  first-party text.

The label values have deliberately not been read by engineering.

## (c) First activation and spending

The 5 December spending table has no Japan MOD line. First activation needs a
founder allocation (one-time and monthly) and per-run ceiling, or an explicit
assignment from the unallocated reserve.

## Still engineering work after (a)–(c)

Clearing a version also needs work that the decisions above do not supply:

- **Japanese text-layer exception screen.** This is hold-only. MSIP is one
  input to it, but the screen also covers third-party text, separate terms,
  privacy and secrecy markers, and media.
- **Japanese-language processing profile.**
- **Wiring** into the private-first lane.

Without an exception verifier, the standing gate holds with
`trusted_source_policy_and_exception_verifiers_required`, even after (a).
