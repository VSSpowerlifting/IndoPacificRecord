"""Owner holds left by the finished MPS recovery of November and December 2026.

Ten exact Foreign Affairs versions were held only for E_NUMBER_MISMATCH by a
date-reading defect. The first six were processed once more; the two whose
output the sources did not support then had their 5 December repair attempts.
The last four (1792371761, 1792511119, 1792566483, 1793249662) were never
attempted and stay withheld. No code here processes any of them again; the
private Daily ledger keeps every attempt and its cost.
"""
DECISION = 'DECISION_LOG.md#2026-11-02--owner-one-mps-number-only-recovery-attempt'
# identity -> (content_sha256, run that recorded the hold)
RECORDS = {
    'mps-vi:1791803388': ('2fc8d711881ea1125d9825ecd3150f2c6a4e346315a682fdda5ca6ec67e4c3f9', '39806266450-1'),
    'mps-vi:1791881212': ('dd1c2144e9c74e2754fd8229c32d2e69b14f5e20d55c8acb2afc365dfc5e90b6', '39806266450-1'),
    'mps-vi:1791882878': ('a65fb441e41d0cc521e4c709b2fb251b29c12a82aef3e348550a57ef3eaa087e', '39806266450-1'),
    'mps-vi:1791960707': ('e05c9b1890f77bebe812536aa3c121bb66b6c8c7ccdd62a283d0443b2f18c7c1', '39806266450-1'),
    'mps-vi:1792026540': ('020b852fb882384b0b991290e08dc86d8df3fffd1821664a2b0155f55b530ecd', '39806266450-1'),
    'mps-vi:1792227611': ('9c5a6271a347b9fd6e3d371335f7151ef8099d49490530495489d980f541e379', '39806266450-1'),
    'mps-vi:1792371761': ('575a473af394bc387a2cfb6c633e0652a0b8cf9d3de23e14888a32b77feff988', '39806266450-1'),
    'mps-vi:1792511119': ('08bb04b90325af92ed797a3a214a350907f7ccdb1ac96e8212fb0fd60a99faac', '40037837163-1'),
    'mps-vi:1792566483': ('70fa877a5d13827901c92dc36433787cdfc9369871479db24afad4a88dcda471', '40037837163-1'),
    'mps-vi:1793249662': ('675f3880fd802b06be671228c0a7da0db9f4cf2a228b40138c9d96b25f1caaf4', '41166873695-1'),
}
# Accepted recoveries the owner has released to the public handoff (5 December
# direction, after a claim-by-claim reconciliation against the preserved
# original). mps-vi:1791803388 and mps-vi:1791881212 stay withheld: the
# reconciliation found claims the original does not support. mps-vi:1792026540
# is never released (owner, 3 November).
RELEASED = frozenset({'mps-vi:1791960707'})


def withheld(identity, item):
    return bool(item.get('recovery_exception')) and identity not in RELEASED


def link_withheld(identity, item=None):
    """No official link either: an owner withhold covers the whole item.

    Covers every pinned identity not in RELEASED, attempted or not, so the
    public side can refuse one by identity alone, without the private ledger.
    """
    return ((identity in RECORDS or bool((item or {}).get('recovery_exception')))
            and identity not in RELEASED)
