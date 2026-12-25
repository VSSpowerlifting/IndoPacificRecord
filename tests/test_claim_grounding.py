"""ipr-claims-v3 (v2 plus founder decision D2, one verified fact suffices): claim-grounded verification for MINDEF and USCC (synthetic only).

Every fixture below is invented text. No custody or publisher text is used.
The real-substitution cases (October vs Nov, a wrong day, a different name,
completed over has returned, a changed number) must keep holding.
"""
import copy
import unittest

from processing import claim_grounding as cg
from processing import daily_intake as d

SG = "sg_mindef_releases"
US = "us_uscc_press_en"
SG_V8 = "sg-relevance-v2+sg-analysis-v8"
SG_V10 = "sg-relevance-v2+sg-analysis-v10"  # what the processor emits now
US_V3 = "us-uscc-relevance-v1+us-uscc-analysis-v3"

LEDE = ("Minister for Defence Dr Fixture Host hosted the Defence Minister of "
        "Examplestan, Mr Sample Visitor, at the Fixture Ministry today.")
SG_BODY = ("6 Nov 2026 " + LEDE + "\n"
           "Dr Fixture Host and Mr Sample Visitor at the Fixture Ministry Complex.\n"
           + LEDE + "\n"
           "The two ministers discussed regional security and agreed to deepen "
           "cooperation between the armed forces.\n"
           "The Examplestan delegation’s chief, Colonel Fixture Aide, has returned "
           "to Examplestan after the visit.\n"
           "The Fixture Navy will deploy 2,000 personnel for Exercise Sample Tide "
           "from 10 to 14 Nov 2026.\n"
           "More Resources\nBack to top")
SG_TITLE = "Synthetic introductory visit fixture"


def span(text, pid):
    return {"span": text, "passage_id": pid}


def claim(sentence, status, actor, action, pid, *, obj=None, date=None, place=(),
          participants=(), quantities=(), short_names=()):
    return {"status": status, "primary_passage_id": pid, "actor": span(actor, pid),
            "action": span(action, pid), "object": obj, "date": date,
            "place": list(place), "participants": list(participants),
            "quantities": list(quantities), "short_names": list(short_names),
            "sentence": sentence}


def sg_record(body=SG_BODY, posted="2026-11-06"):
    return {"source_family": SG, "source_identity": "synthetic-cg", "title": SG_TITLE,
            "body": body, "content_sha256": "c" * 64, "publisher_posted_date": posted}


def pid_of(text, body=SG_BODY):
    for p in cg.build_pack(body)["passages"]:
        if text in p["text"]:
            return p["id"]
    raise AssertionError("no passage holds the fixture text")


HOSTED_ON_6_NOV = ("MINDEF said Dr Fixture Host hosted the Examplestan Defence Minister, "
                   "Mr Sample Visitor, on 6 November 2026.")


def hosted(sentence="MINDEF said Dr Fixture Host hosted the Examplestan Defence "
                    "Minister, Mr Sample Visitor.", date=None):
    """The lede claim. PR #1122 round-3 integration decision (relative-date
    resolution removed): the lede dates the visit only as "today", so its
    publishable claim carries no date; ``hosted_today`` is the held form."""
    p1 = pid_of("at the Fixture Ministry today")
    return claim(sentence, "completed", "Dr Fixture Host",
                 "hosted the Defence Minister of", p1,
                 date=span(date, p1) if date else None,
                 participants=[span("Mr Sample Visitor", p1)])


def hosted_today(sentence=HOSTED_ON_6_NOV):
    """The lede claim dated by its "today" (published before round 3; held now)."""
    return hosted(sentence, date="today")


def agreed(sentence="According to MINDEF, the two ministers agreed to deepen cooperation "
                    "between their armed forces."):
    p = pid_of("agreed to deepen")
    return claim(sentence, "completed", "The two ministers",
                 "agreed to deepen cooperation", p)


def deploy(sentence="MINDEF announced 2,000 personnel of the Fixture Navy will deploy for "
                    "Exercise Sample Tide from 10 to 14 November 2026.",
           quantity="2,000 personnel"):
    p = pid_of("will deploy")
    return claim(sentence, "planned", "The Fixture Navy", "will deploy", p,
                 date=span("from 10 to 14 Nov 2026", p),
                 quantities=[span(quantity, p)])


def returned(sentence="According to MINDEF, Colonel Fixture Aide has returned to "
                      "Examplestan after the visit.", status="completed"):
    p = pid_of("has returned")
    return claim(sentence, status, "Colonel Fixture Aide", "has returned", p,
                 place=[span("Examplestan", p)])


def tide(p, date):
    """A completed exercise claim dated by ``date`` (relative-date fixtures)."""
    return claim("MINDEF said the Fixture Navy conducted Exercise Sample Tide in "
                 "Fixture Bay on 6 November 2026.", "completed", "Fixture Navy",
                 "conducted Exercise Sample Tide", p, date=date,
                 place=[span("Fixture Bay", p)])


def reading(claims, family=SG, version=SG_V10, categories=("military_diplomacy",)):
    return {"passed_relevance": True, "requires_translation": False,
            "relevance_score": 0.9, "relevance_reasoning": "synthetic",
            "model_id": "synthetic-offline", "prompt_version": version,
            "title_english": None, "text_english": None, "summary_english": None,
            "categories": list(categories), "is_significant": False,
            "significance_reasoning": None, "facts": None, "flag_evidence": None,
            "claims": [dict(c, claim_id="C%d" % (i + 1)) for i, c in enumerate(claims)]}


def code(c, record=None):
    """The first hold code of one candidate, or None when it passes."""
    record = record or sg_record()
    try:
        cg.verify_claim(c, cg.build_pack(record["body"]), record, d.source_for(SG))
    except d.IntakeHold as exc:
        return str(exc)
    return None


def assert_refused(tc, rec, bad, other, expected):
    """Founder decision D2 (10 Dec 2026): one verified fact is enough, so a
    failing candidate no longer holds a reading that also has a passing one.
    The factual check is unchanged: alone, the failing candidate holds with
    its fixed code; beside a passing candidate it never reaches the facts or
    the digest, and only the passing candidate is published."""
    with tc.assertRaises(d.ClaimHold) as caught:
        cg.select(rec, reading([bad]))
    tc.assertEqual(str(caught.exception), "daily_insufficient_passing_claims")
    tc.assertEqual(caught.exception.claim_holds, [{"claim_id": "C1", "code": expected}])
    rd = cg.select(rec, reading([bad, other]))
    tc.assertEqual([f["sentence"] for f in rd["facts"]], [other["sentence"]])
    tc.assertNotIn(bad["sentence"], rd["summary_english"])
    tc.assertEqual([c["sentence"] for c in rd["selected_claims"]], [other["sentence"]])
    tc.assertRegex(cg.claims_quality(rec, rd), r"^[0-9a-f]{64}$")


class EvidencePack(unittest.TestCase):
    def test_passages_are_exact_sentence_bounded_slices_with_kinds(self):
        pack = cg.build_pack(SG_BODY)
        self.assertEqual(pack["dateline"], {"id": "D", "text": "6 Nov 2026",
                                            "date_iso": "2026-11-06"})
        kinds = [p["kind"] for p in pack["passages"]]
        self.assertEqual(kinds, ["body", "caption", "body", "body", "body", "body",
                                 "boilerplate", "boilerplate"])
        for p in pack["passages"]:
            self.assertIn(p["text"], SG_BODY)
            self.assertLessEqual(len(p["text"]), cg.PASSAGE_LIMIT)
            self.assertRegex(p["text"], r"[.!?a-z]$")
        payload = cg.prompt_payload(SG_TITLE, SG_BODY)
        self.assertNotIn("Back to top", str(payload))
        self.assertEqual(payload["dateline"], {"id": "D", "text": "6 Nov 2026"})

    def test_an_overlong_sentence_splits_at_clause_punctuation(self):
        clause = "the fixture unit inspected sample equipment at the example base"
        body = "MINDEF said " + ", ".join([clause] * 12) + "."
        pack = cg.build_pack(body)
        self.assertGreater(len(pack["passages"]), 1)
        for p in pack["passages"]:
            self.assertTrue(p["split"])
            self.assertIn(p["text"], body)
            self.assertLessEqual(len(p["text"]), cg.PASSAGE_LIMIT)
        self.assertTrue(pack["passages"][0]["text"].endswith(","))

    def test_short_sentences_group_within_a_paragraph_only(self):
        body = "One fixture line here. Two fixture line here.\nThree fixture line here."
        texts = [p["text"] for p in cg.build_pack(body)["passages"]]
        self.assertEqual(texts, ["One fixture line here. Two fixture line here.",
                                 "Three fixture line here."])


class Normalization(unittest.TestCase):
    def test_closed_map_only(self):
        self.assertEqual(cg.normalize("delegation’s “X” a b"),
                         "delegation's \"X\" a b")
        self.assertEqual(cg.normalize("10 Nov 2026 and Sept 3"), "10 November 2026 and September 3")
        # A month abbreviation not next to a number, and anything else, is untouched.
        self.assertEqual(cg.normalize("Nov fixture Dec"), "Nov fixture Dec")
        self.assertEqual(cg.normalize("Govt Dept"), "Govt Dept")

    def test_typographic_apostrophe_in_a_span_matches(self):
        c = returned()
        c["actor"] = span("Examplestan delegation's chief", c["primary_passage_id"])
        self.assertIsNone(code(c))


class PassingClaims(unittest.TestCase):
    def test_the_fixture_claims_pass(self):
        for c in (hosted(), agreed(), deploy(), returned()):
            with self.subTest(sentence=c["sentence"]):
                self.assertIsNone(code(c))

    # PR #1122 round-3 integration decision: relative-date resolution is
    # removed from ipr-claims-v2 (deferred until a structural parser or a
    # human-reviewed path exists, as in legacy). The two tests below were
    # should-publish before round 3; their expectation is now HOLD.
    def test_a_relative_date_never_resolves_from_the_dateline(self):
        self.assertEqual(code(hosted_today()), "daily_relative_date_unresolved")
        self.assertEqual(code(hosted_today(), sg_record(posted=None)),
                         "daily_relative_date_unresolved")

    def test_the_dateline_never_carries_the_date_of_a_passage_dated_today(self):
        c = hosted_today()  # the primary passage says "today" and states no date
        c["date"] = span("6 Nov 2026", "D")
        self.assertEqual(code(c), "daily_cross_passage_relation")
        self.assertEqual(code(c, sg_record(posted="2026-11-07")),
                         "daily_cross_passage_relation")


class RealSubstitutionsStillHold(unittest.TestCase):
    def test_month_substitution_october_vs_nov(self):
        c = deploy("MINDEF announced 2,000 personnel of the Fixture Navy will deploy for "
                   "Exercise Sample Tide from 10 to 14 October 2026.")
        self.assertEqual(code(c), "daily_quantity_or_date_unsupported")

    def test_wrong_day(self):
        self.assertEqual(code(hosted(HOSTED_ON_6_NOV.replace("6 November", "7 November"))),
                         "daily_quantity_or_date_unsupported")
        self.assertEqual(code(hosted_today(HOSTED_ON_6_NOV.replace("6 November",
                                                                   "7 November"))),
                         "daily_relative_date_unresolved")
        self.assertEqual(code(deploy(deploy()["sentence"].replace("10 to 14", "11 to 14"))),
                         "daily_quantity_or_date_unsupported")

    def test_different_name(self):
        self.assertEqual(code(hosted(hosted()["sentence"].replace("Sample Visitor",
                                                                   "Other Visitor"))),
                         "daily_name_or_office_unsupported")

    def test_completed_over_has_returned(self):
        c = returned("According to MINDEF, Colonel Fixture Aide completed the visit to "
                     "Examplestan.")
        self.assertEqual(code(c), "daily_claim_status_unsupported")
        c["action"] = span("completed", c["primary_passage_id"])
        self.assertEqual(code(c), "daily_slot_span_unverified")

    def test_number_changed(self):
        changed = deploy(deploy()["sentence"].replace("2,000", "20,000"))
        self.assertEqual(code(changed), "daily_quantity_or_date_unsupported")
        self.assertEqual(code(deploy(quantity="20,000 personnel")), "daily_slot_span_unverified")

    def test_planned_reported_as_done(self):
        c = deploy("MINDEF said 2,000 personnel of the Fixture Navy deployed for Exercise "
                   "Sample Tide from 10 to 14 November 2026.")
        self.assertEqual(code(c), "daily_claim_status_unsupported")

    def test_a_span_inside_a_longer_number_or_day_holds(self):
        # Review of PR #1122: a bare substring test verified "2,000" inside
        # "12,000" and "4 Nov 2026" inside "14 Nov 2026".
        body = SG_BODY.replace("will deploy 2,000 personnel for Exercise Sample Tide "
                               "from 10 to 14 Nov 2026.",
                               "will deploy 12,000 personnel for Exercise Sample Tide "
                               "from 14 Nov 2026.")
        rec, p = sg_record(body=body), pid_of("will deploy", body)

        def tide(sentence, quantity, date):
            return claim(sentence, "planned", "The Fixture Navy", "will deploy", p,
                         date=span(date, p), quantities=[span(quantity, p)])

        right = ("MINDEF announced 12,000 personnel of the Fixture Navy will deploy for "
                 "Exercise Sample Tide from 14 November 2026.")
        self.assertIsNone(code(tide(right, "12,000 personnel", "from 14 Nov 2026"), rec))
        self.assertEqual(code(tide(right.replace("12,000", "2,000"), "2,000 personnel",
                                   "from 14 Nov 2026"), rec), "daily_slot_span_unverified")
        self.assertEqual(code(tide(right.replace("14 November", "4 November"),
                                   "12,000 personnel", "4 Nov 2026"), rec),
                         "daily_slot_span_unverified")
        # A span that is token-bounded but starts mid-number ("000" after the
        # comma of "12,000") still meets the ph-quality-v1 passage number floor.
        self.assertEqual(code(tide(right.replace("12,000", "000"), "000 personnel",
                                   "from 14 Nov 2026"), rec),
                         "daily_quantity_or_date_unsupported")
        # So does a day taken out of a hyphenated range ("4" of "1-4 Nov").
        ranged = SG_BODY.replace("from 10 to 14 Nov 2026", "from 1-4 Nov 2026")
        rec, p = sg_record(body=ranged), pid_of("will deploy", ranged)
        self.assertEqual(code(tide(right.replace("12,000", "2,000")
                                   .replace("from 14 November", "on 4 November"),
                                   "2,000 personnel", "4 Nov 2026"), rec),
                         "daily_quantity_or_date_unsupported")

    def test_a_relative_date_needs_its_word_to_be_the_only_temporal_expression(self):
        # Review of PR #1122: "MINDEF today said ... yesterday" pinned the
        # release date on an event of the day before, and a dateline date was
        # pinned on an event of "last week".
        # The second review of PR #1122 added the phrasings a closed list of
        # markers missed; each must hold too.
        def record(ending, opener="The Fixture Navy today conducted"):
            body = ("6 Nov 2026 " + opener + " Exercise Sample Tide in Fixture Bay"
                    + ending + ".\nMore Resources\nBack to top")
            return sg_record(body=body), pid_of("Fixture Bay", body)

        rec, p = record("")
        # Round-3 integration decision (resolution removed): was should-publish.
        self.assertEqual(code(tide(p, span("today", p)), rec), "daily_relative_date_unresolved")
        self.assertEqual(code(tide(p, span("6 Nov 2026", "D")), rec),
                         "daily_cross_passage_relation")
        for opener in ("The Fixture Navy today conducted",
                       "MINDEF today said the Fixture Navy conducted"):
            for ending in (" yesterday", " on Monday", " last week", " earlier this month",
                           " two days ago", " on 5 Nov 2026", " the previous day",
                           " the day before", " over the weekend", " overnight",
                           " the following day", " the next day", " recently",
                           " on the eve of the talks", " at the weekend", " previously",
                           " the day after the talks"):
                with self.subTest(opener=opener, ending=ending):
                    rec, p = record(ending, opener)
                    self.assertEqual(code(tide(p, span("today", p)), rec),
                                     "daily_relative_date_unresolved")
                    self.assertEqual(code(tide(p, span("6 Nov 2026", "D")), rec),
                                     "daily_cross_passage_relation")
        # The publication-date path (no dateline) holds the same way.
        body = ("The Fixture Navy today conducted Exercise Sample Tide in Fixture Bay the "
                "previous day.\nMore Resources\nBack to top")
        rec, p = sg_record(body=body), pid_of("Fixture Bay", body)
        self.assertEqual(code(tide(p, span("today", p)), rec), "daily_relative_date_unresolved")
        # A span carrying a relative word holds whatever surrounds it.
        rec, p = record(" until today")
        self.assertEqual(code(tide(p, span("until today", p)), rec),
                         "daily_relative_date_unresolved")

    def test_a_relative_date_must_date_the_claimed_action(self):
        # Second review of PR #1122: "today" anywhere in the passage dated an
        # action it does not modify.
        cases = (
            # "today" dates another sentence (the photographs), not the exercise.
            "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay. MINDEF "
            "released photographs of the exercise today.",
            # "today" dates the reporting verb, before or after it.
            "MINDEF today said the Fixture Navy conducted Exercise Sample Tide in Fixture Bay.",
            "MINDEF announced today that the Fixture Navy conducted Exercise Sample Tide in "
            "Fixture Bay.",
            "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay, MINDEF said today.",
            "MINDEF said in a statement today that the Fixture Navy conducted Exercise Sample "
            "Tide in Fixture Bay.",
            # Another clause's verb stands between the action and "today".
            "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay and MINDEF "
            "released photographs today.",
            "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay, which ended today.",
        )
        for text in cases:
            with self.subTest(text=text):
                body = "6 Nov 2026 " + text + "\nMore Resources\nBack to top"
                rec, p = sg_record(body=body), pid_of("Fixture Bay", body)
                self.assertEqual(code(tide(p, span("today", p)), rec),
                                 "daily_relative_date_unresolved")
                self.assertEqual(code(tide(p, span("6 Nov 2026", "D")), rec),
                                 "daily_cross_passage_relation")
                no_dateline = sg_record(body=body[len("6 Nov 2026 "):])
                self.assertEqual(code(tide(p, span("today", p)), no_dateline),
                                 "daily_relative_date_unresolved")
        # "today" that does modify the action holds too. Round-3 integration
        # decision (resolution removed): these were should-publish before.
        for text in ("The Fixture Navy conducted Exercise Sample Tide in Fixture Bay today.",
                     "The Fixture Navy today conducted Exercise Sample Tide in Fixture Bay."):
            with self.subTest(text=text):
                body = "6 Nov 2026 " + text + "\nMore Resources\nBack to top"
                rec, p = sg_record(body=body), pid_of("Fixture Bay", body)
                self.assertEqual(code(tide(p, span("today", p)), rec),
                                 "daily_relative_date_unresolved")
                self.assertEqual(code(tide(p, span("6 Nov 2026", "D")), rec),
                                 "daily_cross_passage_relation")

    def test_a_planned_action_is_dated_today_only_inside_its_action_span(self):
        # Second review of PR #1122: a future exercise whose date the release
        # never states was signed as happening on the release date.
        def hold(text, action, status="planned"):
            body = "6 Nov 2026 " + text + "\nMore Resources\nBack to top"
            rec, p = sg_record(body=body), pid_of("Fixture Bay", body)
            verb = action.split(" Exercise")[0]
            c = claim("MINDEF said the Fixture Navy " + verb + " Exercise Sample Tide in "
                      "Fixture Bay on 6 November 2026.", status, "Fixture Navy", action,
                      p, date=span("today", p), place=[span("Fixture Bay", p)])
            return code(c, rec), rec, c

        self.assertEqual(hold("MINDEF announced today that the Fixture Navy will hold Exercise "
                              "Sample Tide in Fixture Bay.", "will hold Exercise Sample Tide")[0],
                         "daily_relative_date_unresolved")
        self.assertEqual(hold("MINDEF announced today that the Fixture Navy has completed "
                              "Exercise Sample Tide in Fixture Bay.",
                              "has completed Exercise Sample Tide", "completed")[0],
                         "daily_relative_date_unresolved")
        self.assertEqual(hold("The Fixture Navy will hold Exercise Sample Tide in Fixture Bay "
                              "today.", "will hold Exercise Sample Tide")[0],
                         "daily_relative_date_unresolved")
        # Round-3 integration decision (resolution removed): was should-publish.
        self.assertEqual(hold("The Fixture Navy will hold Exercise Sample Tide in Fixture Bay "
                              "today.", "will hold Exercise Sample Tide in Fixture Bay today")[0],
                         "daily_relative_date_unresolved")
        # Stretching the action span over the reporting verb does not bind
        # "today" to the action either (P1-cited and D-cited dates alike).
        for text, action, status in (
                ("MINDEF announced today that the Fixture Navy will hold Exercise Sample "
                 "Tide in Fixture Bay.", "announced today that the Fixture Navy will hold",
                 "planned"),
                ("MINDEF announced today that the Fixture Navy has completed Exercise Sample "
                 "Tide in Fixture Bay.", "announced today that the Fixture Navy has completed",
                 "completed"),
                ("MINDEF today said the Fixture Navy conducted Exercise Sample Tide in "
                 "Fixture Bay.", "said the Fixture Navy conducted Exercise Sample Tide",
                 "completed"),
                ("MINDEF announced today that the Fixture Navy will hold Exercise Sample "
                 "Tide in Fixture Bay.", "announced today that the Fixture Navy will hold",
                 "announced")):
            with self.subTest(action=action, status=status):
                body = "6 Nov 2026 " + text + "\nMore Resources\nBack to top"
                rec, p = sg_record(body=body), pid_of("Fixture Bay", body)
                c = claim("MINDEF said the Fixture Navy will hold Exercise Sample Tide in "
                          "Fixture Bay on 6 November 2026.", status, "Fixture Navy", action,
                          p, date=span("today", p), place=[span("Fixture Bay", p)])
                self.assertEqual(code(c, rec), "daily_relative_date_unresolved")
                c["date"] = span("6 Nov 2026", "D")
                self.assertEqual(code(c, rec), "daily_cross_passage_relation")
        # End to end: the reviewer's two-claim reading is refused by selection.
        _, rec, planned = hold("MINDEF announced today that the Fixture Navy will hold "
                               "Exercise Sample Tide in Fixture Bay.",
                               "will hold Exercise Sample Tide")
        rec["body"] = rec["body"].replace(
            "\nMore Resources", "\nThe two ministers discussed regional security and agreed "
            "to deepen cooperation between the armed forces.\nMore Resources")
        other = claim("According to MINDEF, the two ministers agreed to deepen cooperation "
                      "between their armed forces.", "completed", "The two ministers",
                      "agreed to deepen cooperation", pid_of("agreed to deepen", rec["body"]))
        assert_refused(self, rec, planned, other, "daily_relative_date_unresolved")

    def test_an_ordinal_or_abbreviated_day_must_equal_the_verified_date(self):
        # Second review of PR #1122: "November 4th, 2026" was read as the month
        # alone and its "4" borrowed from "4 ships".
        body = SG_BODY.replace("will deploy 2,000 personnel for Exercise Sample Tide "
                               "from 10 to 14 Nov 2026.",
                               "will deploy 4 ships for Exercise Sample Tide from 14 Nov 2026.")
        rec, p = sg_record(body=body), pid_of("will deploy", body)

        def ships(when):
            return claim("MINDEF said the Fixture Navy will deploy 4 ships for the exercise "
                         "from " + when + ".", "planned", "The Fixture Navy", "will deploy", p,
                         date=span("14 Nov 2026", p), quantities=[span("4 ships", p)])

        for right in ("14 November 2026", "14 Nov 2026", "November 14th, 2026",
                      "the 14th of November 2026"):
            with self.subTest(right=right):
                self.assertIsNone(code(ships(right), rec))
        for wrong in ("November 4th, 2026", "the 4th of November 2026", "November 4th",
                      "Nov 4th, 2026", "Nov. 4", "4th November 2026", "November the 4th"):
            with self.subTest(wrong=wrong):
                self.assertEqual(code(ships(wrong), rec), "daily_quantity_or_date_unsupported")
        # A day next to a month form the date parser does not read holds even
        # when it happens to be right: it is never compared, so never trusted.
        for unparsed in ("Nov. 14", "November the 14th"):
            with self.subTest(unparsed=unparsed):
                self.assertEqual(code(ships(unparsed), rec), "daily_quantity_or_date_unsupported")

    def test_relative_date_disagreement_or_absence_holds(self):
        self.assertEqual(code(hosted_today(), sg_record(posted="2026-11-07")),
                         "daily_relative_date_unresolved")
        no_dateline = SG_BODY[len("6 Nov 2026 "):]
        c = hosted_today()
        self.assertEqual(code(c, sg_record(body=no_dateline, posted=None)),
                         "daily_relative_date_unresolved")
        # Round-3 integration decision (resolution removed): was should-publish
        # from the publisher's posted date.
        self.assertEqual(code(c, sg_record(body=no_dateline)), "daily_relative_date_unresolved")
        today = hosted_today("MINDEF said Dr Fixture Host hosted the Examplestan Defence "
                             "Minister, Mr Sample Visitor, today.")
        self.assertEqual(code(today), "daily_relative_date_unresolved")

    def test_cross_passage_relation_holds(self):
        c = agreed()
        c["participants"] = [span("Mr Sample Visitor", pid_of("at the Fixture Ministry today"))]
        self.assertEqual(code(c), "daily_cross_passage_relation")
        c = deploy()
        c["date"] = span("6 Nov 2026", "D")
        self.assertEqual(code(c), "daily_cross_passage_relation")

    def test_the_dateline_cannot_redate_an_event_its_passage_dates(self):
        # The release date pinned on an event its own passage dates 10-14 Nov.
        c = deploy("MINDEF announced the Fixture Navy will deploy 2,000 personnel on "
                   "6 November 2026.")
        c["date"] = span("6 Nov 2026", "D")
        self.assertEqual(code(c), "daily_cross_passage_relation")
        # "yesterday" is not the dateline's day either.
        body = SG_BODY.replace("at the Fixture Ministry today", "at the Fixture Ministry yesterday")
        c = hosted()
        c["primary_passage_id"] = pid_of("Ministry yesterday", body)
        for k in ("actor", "action", "participants"):
            for s in (c[k] if type(c[k]) is list else [c[k]]):
                s["passage_id"] = c["primary_passage_id"]
        c["date"] = span("6 Nov 2026", "D")
        self.assertEqual(code(c, sg_record(body=body)), "daily_cross_passage_relation")

    def test_captions_support_nothing(self):
        cap = pid_of("Ministry Complex")
        c = hosted()
        c["primary_passage_id"] = cap
        self.assertEqual(code(c), "daily_slot_span_unverified")
        c = hosted("MINDEF said Dr Fixture Host hosted the Examplestan Defence Minister, "
                   "Mr Sample Visitor, at the Fixture Ministry Complex.")
        self.assertEqual(code(c), "daily_name_or_office_unsupported")
        c["short_names"] = [span("Fixture Ministry Complex", cap)]
        self.assertEqual(code(c), "daily_cross_passage_relation")
        c["short_names"], c["place"] = [], [span("Fixture Ministry Complex", cap)]
        self.assertEqual(code(c), "daily_cross_passage_relation")

    def test_boilerplate_supports_nothing(self):
        c = hosted()
        c["short_names"] = [span("More Resources", pid_of("More Resources"))]
        self.assertEqual(code(c), "daily_slot_span_unverified")

    def test_long_span_holds(self):
        c = agreed()
        c["action"] = span("The two ministers discussed regional security and agreed to "
                           "deepen cooperation between the", c["primary_passage_id"])
        self.assertEqual(code(c), "daily_slot_span_unverified")


class FailClosedDates(unittest.TestCase):
    """Third review of PR #1122: each closed word list was bypassed by an
    unlisted phrasing. Every day next to a month is parsed and compared or
    held. (Round 3 then removed relative-date resolution altogether; see
    ``RelativeDatesNeverResolve``.)"""

    TIDE = "conducted Exercise Sample Tide"

    def relative(self, text, word="today", action=TIDE, status="completed",
                 sentence="MINDEF said the Fixture Navy conducted Exercise Sample Tide in "
                          "Fixture Bay on 6 November 2026."):
        """Hold codes for a P1-cited word, a D-cited date and a no-dateline record."""
        body = "6 Nov 2026 " + text + "\nMore Resources\nBack to top"
        rec, p = sg_record(body=body), pid_of("Fixture Bay", body)
        c = claim(sentence, status, "Fixture Navy", action, p, date=span(word, p),
                  place=[span("Fixture Bay", p)])
        cited = code(c, rec)
        dated = code(dict(c, date=span("6 Nov 2026", "D")), rec)
        undated = code(c, sg_record(body=body[len("6 Nov 2026 "):]))
        return cited, dated, undated

    def assert_holds(self, text, **kw):
        cited, dated, undated = self.relative(text, **kw)
        self.assertEqual(cited, "daily_relative_date_unresolved")
        if kw.get("word", "today") == "today":
            self.assertEqual(dated, "daily_cross_passage_relation")
        else:
            self.assertIsNotNone(dated)
        self.assertEqual(undated, "daily_relative_date_unresolved")

    def test_a_reporting_verb_anywhere_unbinds_the_relative_date(self):
        with self.subTest(text="said today"):
            self.assert_holds("MINDEF said today the Fixture Navy conducted Exercise Sample "
                              "Tide in Fixture Bay.")
        for verb in ("revealed", "disclosed", "recalled", "highlighted", "explained",
                     "acknowledged", "emphasised", "recounted how", "described how",
                     "celebrated how", "commemorated how", "wrote", "noted", "confirmed",
                     "told reporters", "briefed reporters that"):
            for text in ("MINDEF today " + verb + " the Fixture Navy conducted Exercise "
                         "Sample Tide in Fixture Bay.",
                         "MINDEF " + verb + " today the Fixture Navy conducted Exercise "
                         "Sample Tide in Fixture Bay."):
                with self.subTest(text=text):
                    self.assert_holds(text)
        for verb in ("revealed", "disclosed", "recalled"):
            text = ("MINDEF yesterday " + verb + " the Fixture Navy conducted Exercise "
                    "Sample Tide in Fixture Bay.")
            with self.subTest(text=text):
                self.assert_holds(text, word="yesterday",
                                  sentence="MINDEF said the Fixture Navy conducted Exercise "
                                           "Sample Tide in Fixture Bay on 5 November 2026.")

    def test_a_relative_or_participial_clause_unbinds_the_relative_date(self):
        for text in (
                "The Fixture Navy, which conducted Exercise Sample Tide in Fixture Bay, "
                "returned home today.",
                "The Fixture Navy, whose ships conducted Exercise Sample Tide in Fixture Bay, "
                "returned home today.",
                "The Fixture Navy, having conducted Exercise Sample Tide in Fixture Bay in "
                "the third quarter, returned home today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay in the spring, "
                "reviewing it today.",
                "Speaking today, Dr Fixture Host recalled how the Fixture Navy conducted "
                "Exercise Sample Tide in Fixture Bay.",
                "Visiting Fixture Bay today, Dr Fixture Host recalled the Fixture Navy "
                "conducted Exercise Sample Tide."):
            with self.subTest(text=text):
                self.assert_holds(text)

    def test_a_weekday_earlier_today_or_a_second_clause_unbinds_the_relative_date(self):
        for text in (
                "MINDEF said today the Fixture Navy conducted Exercise Sample Tide in Fixture "
                "Bay on Monday.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay on Monday, "
                "MINDEF announced today.",
                "On Monday the Fixture Navy conducted Exercise Sample Tide in Fixture Bay "
                "today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay earlier today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay last month and "
                "returned home today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay, then sailed "
                "home today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay; its ships "
                "docked today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay in Q3 today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay in 2025 today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay in Nov today.",
                "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay (completed "
                "last week) today.",
                "MINDEF: the Fixture Navy conducted Exercise Sample Tide in Fixture Bay today.",
                # "today" before the subject dates the earlier event, not the action.
                "Before Exercise Sample Rock today the Fixture Navy conducted Exercise "
                "Sample Tide in Fixture Bay."):
            with self.subTest(text=text):
                self.assert_holds(text)

    def test_the_reviewer_readings_are_refused_end_to_end(self):
        for line in ("MINDEF today revealed the Fixture Navy conducted Exercise Sample Tide "
                     "in Fixture Bay.",
                     "The Fixture Navy, having conducted Exercise Sample Tide in Fixture Bay "
                     "in the third quarter, returned home today."):
            with self.subTest(line=line):
                body = ("6 Nov 2026 " + line + "\nThe two ministers discussed regional "
                        "security and agreed to deepen cooperation between the armed forces.\n")
                rec = sg_record(body=body)
                first = tide("P1", span("today", "P1"))
                other = claim("According to MINDEF, the two ministers agreed to deepen "
                              "cooperation between their armed forces.", "completed",
                              "The two ministers", "agreed to deepen cooperation", "P2")
                assert_refused(self, rec, first, other, "daily_relative_date_unresolved")

    def test_a_single_clause_sentence_dated_by_its_own_relative_word_now_holds(self):
        # PR #1122 round-3 integration decision: relative-date resolution is
        # removed, so these three should-publish cases now HOLD.
        for text in ("The Fixture Navy conducted Exercise Sample Tide in Fixture Bay today.",
                     "The Fixture Navy today conducted Exercise Sample Tide in Fixture Bay.",
                     "The Fixture Navy and the Sample Navy conducted Exercise Sample Tide in "
                     "Fixture Bay today."):
            with self.subTest(text=text):
                self.assert_holds(text)

    def ships(self, when):
        body = SG_BODY.replace("will deploy 2,000 personnel for Exercise Sample Tide "
                               "from 10 to 14 Nov 2026.",
                               "will deploy 4 ships for Exercise Sample Tide from 14 Nov 2026.")
        rec, p = sg_record(body=body), pid_of("will deploy", body)
        c = claim("MINDEF said the Fixture Navy will deploy 4 ships for the exercise "
                  + when + ".", "planned", "The Fixture Navy", "will deploy", p,
                  date=span("14 Nov 2026", p), quantities=[span("4 ships", p)])
        return code(c, rec)

    def test_every_day_next_to_a_month_is_parsed_and_compared_or_held(self):
        for right in ("from 14 November 2026", "from 14 Nov 2026", "from November 14th, 2026",
                      "from the 14th of November 2026", "in November 2026"):
            with self.subTest(right=right):
                self.assertIsNone(self.ships(right))
        for wrong in ("on 4-Nov", "on 4-November", "on 4-Nov-2026", "on 4-November-2026",
                      "on 4th-November", "on 4th-Nov-2026", "on 4-Nov 2026",
                      "on Nov-4", "on November-4-2026", "on Nov. 4", "on Nov.4",
                      "on 4.Nov.2026", "on 4/Nov/2026", "on 4 november 2026",
                      "on the fourth of November 2026", "on the fourth of November",
                      "on November fourth", "on November fourth, 2026",
                      "on the twenty-fourth of November", "on November the fourth",
                      "on Nov four 2026", "on four November 2026",
                      "on 4/11", "on 4/11/2026", "on 4.11.2026", "on the 4th",
                      # A day set apart from its month by another word.
                      "on the fourth day of November 2026", "on day four of November",
                      "on day 4 of November 2026", "in November, on the fourth",
                      "in November, on the 4", "on the fourth, in November 2026",
                      "in November 2026 on day four", "on four and 14 November 2026"):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.ships(wrong), "daily_quantity_or_date_unsupported")
        # An unparsed form holds even when its day happens to be right: it is
        # never compared, so it is never trusted.
        for unparsed in ("on 14-Nov", "on the fourteenth of November 2026",
                         "on November fourteenth"):
            with self.subTest(unparsed=unparsed):
                self.assertEqual(self.ships(unparsed), "daily_quantity_or_date_unsupported")

    def planned(self, source, sentence, actor, obj=None):
        body = SG_BODY.replace("The Fixture Navy will deploy 2,000 personnel for Exercise "
                               "Sample Tide from 10 to 14 Nov 2026.", source)
        rec, p = sg_record(body=body), pid_of(source[:30], body)
        action = "will visit" if "will visit" in source else "will deploy"
        c = claim(sentence, "planned", actor, action, p, date=span("14 Nov 2026", p),
                  obj=span(obj, p) if obj else None,
                  quantities=[span("4 ships", p)] if "4 ships" in source else [])
        return code(c, rec)

    def test_a_number_word_inside_a_verified_name_span_is_not_a_day(self):
        self.assertIsNone(self.planned(
            "On 14 Nov 2026, Second Minister for Defence Mr Sample Visitor will visit "
            "Fixture Navy units at Sample Base.",
            "MINDEF said Second Minister for Defence Mr Sample Visitor will visit the "
            "navy's units on 14 November 2026.",
            "Second Minister for Defence Mr Sample Visitor"))
        self.assertIsNone(self.planned(
            "On 14 Nov 2026, the Fixture Navy will deploy 4 ships to Sample Base for the "
            "second edition of Exercise Sample Tide.",
            "MINDEF said the Fixture Navy will deploy 4 ships for the second edition of "
            "Exercise Sample Tide on 14 November 2026.",
            "the Fixture Navy", obj="the second edition of Exercise Sample Tide"))
        # A span made only of day, filler and calendar words covers nothing,
        # even when it is copied exactly from the passage.
        self.assertEqual(self.planned(
            "On 14 Nov 2026, the Fixture Navy will deploy 4 ships on the fourth day of "
            "November to Sample Base.",
            "MINDEF said the Fixture Navy will deploy 4 ships on the fourth day of "
            "November 2026.",
            "the Fixture Navy", obj="the fourth day of November"),
            "daily_quantity_or_date_unsupported")


OTHER = ("The two ministers discussed regional security and agreed to deepen cooperation "
         "between the armed forces.")


def other_claim():
    return claim("According to MINDEF, the two ministers agreed to deepen cooperation "
                 "between their armed forces.", "completed", "The two ministers",
                 "agreed to deepen cooperation", "P2")


class RelativeDatesNeverResolve(unittest.TestCase):
    """Round-3 review of PR #1122 at 1ac3de0286: every positive structure for
    "today"/"yesterday" was bypassed (gapping, ranges, "with" tails, title-case
    reporting verbs, the newspaper TODAY). Integration decision: relative-date
    resolution is removed from ipr-claims-v2. A relative date span always
    holds, and the dateline D never dates an action stated in another passage.
    Each case below published end to end at 1ac3de0286."""

    S6 = ("MINDEF said the Fixture Navy conducted Exercise Sample Tide in Fixture Bay on "
          "6 November 2026.")
    S5 = S6.replace("6 November", "5 November")
    BASE = "The Fixture Navy conducted Exercise Sample Tide in Fixture Bay"

    def refused(self, line, sentence, actor, action, word, status="completed", **kw):
        """Every way the claim can cite its date holds, through cg.select."""
        body = "6 Nov 2026 " + line + "\n" + OTHER + "\n"
        rec = sg_record(body=body)
        for date, expected in ((span(word, "P1"), "daily_relative_date_unresolved"),
                               (span("6 Nov 2026", "D"), "daily_cross_passage_relation")):
            first = claim(sentence, status, actor, action, "P1", date=date, **kw)
            with self.subTest(line=line, date=date["span"]):
                assert_refused(self, rec, first, other_claim(), expected)
        undated = claim(sentence, status, actor, action, "P1", date=span(word, "P1"), **kw)
        with self.subTest(line=line, record="no dateline"):
            self.assertEqual(code(undated, sg_record(body=line + "\n" + OTHER + "\n")),
                             "daily_relative_date_unresolved")

    def tide(self, line, word="today", action="conducted Exercise Sample Tide",
             sentence=None, status="completed"):
        sentence = sentence or (self.S6 if word.lower() == "today" else self.S5)
        self.refused(line, sentence, "Fixture Navy", action, word, status=status,
                     place=[span("Fixture Bay", "P1")])

    def test_a_gapped_second_conjunct_never_dates_the_first(self):
        for event in ("at Christmas", "at Easter", "at Ramadan", "at Deepavali", "at RIMPAC",
                      "in the Spring"):
            for word in ("today", "yesterday"):
                self.tide(self.BASE + " " + event + " and Exercise Sample Rock " + word + ".",
                          word)
        for joint in ("at Christmas; Exercise Sample Rock today.",
                      "at Christmas, and Exercise Sample Rock today.",
                      "at Christmas – and Exercise Sample Rock today.",
                      "(at Easter) and Exercise Sample Rock today.",
                      "at Easter and the Fixture Army Exercise Sample Rock today."):
            self.tide(self.BASE + " " + joint)

    def test_a_range_or_a_planned_span_that_swallows_the_conjunct_holds(self):
        self.tide("The Fixture Navy has conducted Exercise Sample Tide in Fixture Bay from "
                  "Christmas to today.", action="has conducted Exercise Sample Tide")
        self.refused("The Fixture Navy will hold Exercise Tide at Christmas and Exercise Rock "
                     "today.", "MINDEF said the Fixture Navy will hold Exercise Tide on "
                     "6 November 2026.", "The Fixture Navy",
                     "will hold Exercise Tide at Christmas and Exercise Rock today", "today",
                     status="planned")

    def test_a_meeting_with_a_second_party_never_dates_the_first(self):
        for word, day in (("today", "6"), ("yesterday", "5")):
            self.refused("Dr Fixture Host met Fixture Minister Alpha at the Fixture Dialogue "
                         "and Fixture Minister Beta at the Fixture Ministry " + word + ".",
                         "MINDEF said Dr Fixture Host met Fixture Minister Alpha on " + day
                         + " November 2026.", "Dr Fixture Host",
                         "met Fixture Minister Alpha", word)

    def test_a_with_tail_or_a_title_case_reporting_verb_holds(self):
        for word in ("yesterday", "today"):
            for tail in (", with Exercise Fixture Rock ", " With Fixture Army Ships Arriving ",
                         ", and Exercise Fixture Rock in Fixture Sound ",
                         " with the Fixture Army ", ", with ships arriving ",
                         ", MINDEF Announced ", " MINDEF Announced ", ", MINDEF ANNOUNCED "):
                self.tide(self.BASE + tail + word + ".", word)
        self.tide(self.BASE + ", MINDEF Said Yesterday.", "Yesterday")

    def test_the_word_today_inside_a_name_is_never_a_date(self):
        for line, word in (("Dr Fixture Host spoke to TODAY at the Fixture Ministry.", "TODAY"),
                           ("Dr Fixture Host spoke to Navy Today at the Fixture Ministry.",
                            "Today"),
                           ("Dr Fixture Host spoke to Today's Navy at the Fixture Ministry.",
                            "Today's")):
            self.refused(line, "MINDEF said Dr Fixture Host spoke at the Fixture Ministry on "
                         "6 November 2026.", "Dr Fixture Host", "spoke to", word)

    def test_even_a_plain_single_clause_relative_date_holds(self):
        # Integration decision on PR #1122: resolution is deferred until a
        # structural parser or a human-reviewed path exists, as in legacy.
        for word in ("today", "yesterday"):
            self.tide(self.BASE + " " + word + ".", word)


class YearsAndBareNumbers(unittest.TestCase):
    """Round-3 review: a bare quantity span covered a set-apart day, and a
    month-first date with an uncommaed year compared no year."""

    def check(self, source, sentence, quantities, date="14 Nov 2026"):
        body = "6 Nov 2026 " + source + "\n" + OTHER + "\n"
        c = claim(sentence, "planned", "The Fixture Navy", "will deploy", "P1",
                  date=span(date, "P1"), quantities=[span(q, "P1") for q in quantities])
        return code(c, sg_record(body=body))

    def test_a_bare_number_quantity_never_covers_a_day(self):
        for month in ("Nov", "November"):
            source = ("The Fixture Navy will deploy 4 ships for Exercise Sample Tide from 14 "
                      + month + " 2026.")
            for when, quantities in (("in November 2026, starting on the 4", ["4"]),
                                     ("in November 2026, starting on the 4", ["4 ships", "4"]),
                                     ("in Nov 2026, starting on the 4", ["4 ships", "4"]),
                                     ("in November 2026, from the 4th", ["4 ships", "4"]),
                                     ("from the 4, in November 2026", ["4 ships", "4"])):
                sentence = ("MINDEF said the Fixture Navy will deploy 4 ships for the exercise "
                            + when + ".")
                with self.subTest(month=month, when=when, quantities=quantities):
                    self.assertEqual(self.check(source, sentence, quantities,
                                                date="14 %s 2026" % month),
                                     "daily_quantity_or_date_unsupported")

    def test_a_substituted_year_after_a_month_first_date_holds(self):
        source = ("The Fixture Navy will deploy 4 ships for the 2025 edition of Exercise "
                  "Sample Tide from 14 Nov 2026.")
        base = ("MINDEF said 4 ships of the navy will deploy for the exercise's 2025 edition "
                "from ")
        quantities = ["4 ships", "2025 edition"]
        for when in ("November 14 2025", "Nov 14 2025", "November 14, 2025",
                     "14 November 2025", "November 2025", "Nov 14 2025 onwards",
                     # A word between the date and the year (advisor probe).
                     "November 14 of 2025", "November 14 in 2025", "14 November, in 2025"):
            with self.subTest(when=when):
                self.assertEqual(self.check(source, base + when + ".", quantities),
                                 "daily_quantity_or_date_unsupported")
        for when in ("November 14 2026", "Nov 14 2026", "November 14, 2026",
                     "14 November 2026"):
            with self.subTest(right=when):
                self.assertIsNone(self.check(source, base + when + ".", quantities))
        # A year outside a covering quantity occurrence in a month sentence.
        self.assertEqual(self.check(source, "MINDEF said 4 ships will deploy in 2025 from "
                                            "14 November 2026.", quantities),
                         "daily_quantity_or_date_unsupported")


class MonthNamesAndNegation(unittest.TestCase):
    """Round-5 review of PR #1122 at eed85585dc: a month word used as a given
    name ("Ms June Lim") was parsed as a bare month, equalled the verified
    month and was exempt from the name check; and a negated sentence was
    accepted against an affirmative action span."""

    def name(self, passage, sentence, action, date, posted="2026-06-06", participants=()):
        body = "6 Jun 2026 " + passage + "\n" + OTHER + "\n"
        c = claim(sentence, "completed", "Dr Fixture Host", action, "P1",
                  date=span(date, "P1"),
                  participants=[span(p, "P1") for p in participants])
        return code(c, sg_record(body=body, posted=posted)), sg_record(body=body), c

    MAY = ("Minister for Defence Dr Fixture Host hosted Ms May Lim, the Sample Defence "
           "Minister, at the Fixture Ministry on 5 Jun 2026.")

    def test_a_month_word_substituted_into_a_name_holds(self):
        # H1/H2 of the round-5 probe: no date in the sentence.
        for wrong in ("June", "April"):
            with self.subTest(wrong=wrong):
                held, rec, c = self.name(self.MAY, "MINDEF said Dr Fixture Host hosted Ms "
                                         + wrong + " Lim, the Sample Defence Minister.",
                                         "hosted Ms May Lim", "5 Jun 2026")
                self.assertEqual(held, "daily_name_or_office_unsupported")
                assert_refused(self, rec, c, other_claim(), "daily_name_or_office_unsupported")
        # F1/F1'/F2: "Mary" written as "June" while the passage abbreviates "Jun".
        mary = ("Minister for Defence Dr Fixture Host hosted Ms Mary Visitor at the Sample "
                "Ministry on 5 Jun 2026.")
        for when in (" on 5 June 2026", " on 5 Jun 2026", ""):
            with self.subTest(when=when):
                self.assertEqual(self.name(mary, "MINDEF said Dr Fixture Host hosted Ms June "
                                           "Visitor" + when + ".", "hosted Ms Mary Visitor",
                                           "5 Jun 2026")[0],
                                 "daily_name_or_office_unsupported")
        # The same with April and August names against Apr and Aug dates.
        for real, wrong, month in (("Dr Agnes Tan", "Dr April Tan", "Apr"),
                                   ("Mr Albert Lee", "Mr August Lee", "Aug")):
            passage = ("Minister for Defence Dr Fixture Host hosted " + real + " at the Sample "
                       "Ministry on 5 " + month + " 2026.")
            full = {"Apr": "April", "Aug": "August"}[month]
            for when in ("", " on 5 " + full + " 2026", " on 5 " + month + " 2026"):
                with self.subTest(wrong=wrong, when=when):
                    self.assertEqual(self.name(passage, "MINDEF said Dr Fixture Host hosted "
                                               + wrong + when + ".", "hosted " + real,
                                               "5 %s 2026" % month)[0],
                                     "daily_name_or_office_unsupported")

    def test_a_faithful_month_word_name_publishes_only_in_its_own_month(self):
        # Round 8: no bare month is exempt. "Ms May Lim" with a June date is an
        # ACCEPTED FALSE HOLD (stricter, safe); with a May date it publishes.
        held, _rec, _c = self.name(self.MAY, "MINDEF said Dr Fixture Host hosted Ms May Lim, "
                                   "the Sample Defence Minister.", "hosted Ms May Lim",
                                   "5 Jun 2026", participants=["Ms May Lim"])
        self.assertEqual(held, "daily_quantity_or_date_unsupported")
        may_dated = self.MAY.replace("5 Jun 2026", "5 May 2026")
        self.assertIsNone(self.name(may_dated, "MINDEF said Dr Fixture Host hosted Ms May Lim, "
                                    "the Sample Defence Minister.", "hosted Ms May Lim",
                                    "5 May 2026", participants=["Ms May Lim"],
                                    posted="2026-05-06")[0])
        june = self.MAY.replace("May Lim", "June Lim")
        for when in ("", " on 5 June 2026"):
            with self.subTest(when=when):
                self.assertIsNone(self.name(june, "MINDEF said Dr Fixture Host hosted Ms June "
                                            "Lim" + when + ".", "hosted Ms June Lim",
                                            "5 Jun 2026", participants=["Ms June Lim"])[0])
        mary = ("Minister for Defence Dr Fixture Host hosted Ms Mary Visitor at the Sample "
                "Ministry on 5 Jun 2026.")
        self.assertIsNone(self.name(mary, "MINDEF said Dr Fixture Host hosted Ms Mary Visitor "
                                    "on 5 June 2026.", "hosted Ms Mary Visitor", "5 Jun 2026")[0])

    def test_a_negated_sentence_needs_a_negated_action_span(self):
        body = ("6 Nov 2026 Minister for Defence Dr Fixture Host hosted the Defence Minister of "
                "Examplestan at the Fixture Ministry on 5 Nov 2026.\n" + OTHER + "\n")
        rec = sg_record(body=body)
        for negated in ("did not host", "didn't host", "never hosted", "has not hosted",
                        "no longer hosts", "cannot host", "denied hosting"):
            c = claim("MINDEF said Dr Fixture Host " + negated + " the Examplestan Defence "
                      "Minister on 5 November 2026.", "completed", "Dr Fixture Host",
                      "hosted the Defence Minister of", "P1", date=span("5 Nov 2026", "P1"))
            with self.subTest(negated=negated):
                self.assertEqual(code(c, rec), "daily_claim_status_unsupported")
                assert_refused(self, rec, c, other_claim(), "daily_claim_status_unsupported")
        c = claim("MINDEF said Dr Fixture Host hosted the Examplestan Defence Minister on "
                  "5 November 2026.", "completed", "Dr Fixture Host",
                  "hosted the Defence Minister of", "P1", date=span("5 Nov 2026", "P1"))
        self.assertIsNone(code(c, rec))


class BareMonthsAreNamesOnlyWhenThePassageSpellsThem(unittest.TestCase):
    """Round-6 review of PR #1122 at ea60bf6ab9: a month word beside a capital
    was always a name (never date-compared), and a bare month equal to the
    verified month was cut from the name check."""

    NAME = "daily_name_or_office_unsupported"
    DATE = "daily_quantity_or_date_unsupported"

    def run_claim(self, passage, sentence, action, date, *, dated="6 Nov 2026",
                  posted="2026-11-06", status="completed", actor="Dr Fixture Host",
                  participants=(), short_names=(), obj=None):
        body = dated + " " + passage + "\n" + OTHER + "\n"
        c = claim(sentence, status, actor, action, "P1", date=span(date, "P1"),
                  participants=[span(p, "P1") for p in participants],
                  short_names=[span(p, "P1") for p in short_names],
                  obj=span(obj, "P1") if obj else None)
        return code(c, sg_record(body=body, posted=posted)), sg_record(body=body), c

    def assertHeld(self, expected, *args, **kwargs):
        held, rec, c = self.run_claim(*args, **kwargs)
        self.assertEqual(held, expected)
        assert_refused(self, rec, c, other_claim(), expected)

    def test_a_month_substituted_for_a_name_holds(self):
        host = "Minister for Defence Dr Fixture Host hosted "
        cases = (
            (host + "Ms May binte Ahmad at the Fixture Ministry on 5 Jun 2026.",
             "hosted Ms May binte Ahmad", "5 Jun 2026",
             "MINDEF said Dr Fixture Host hosted June binte Ahmad."),
            ("Minister for Defence Dr Fixture Host met Colonel Mary bin Ahmad at the Fixture "
             "Ministry on 5 Mar 2026.", "met Colonel Mary bin Ahmad", "5 Mar 2026",
             "MINDEF said Dr Fixture Host met March bin Ahmad."),
            (host + "Ms Juna de Souza at the Fixture Ministry on 5 Jun 2026.",
             "hosted Ms Juna de Souza", "5 Jun 2026",
             "MINDEF said Dr Fixture Host hosted June de Souza on 5 Jun 2026."),
            (host + "delegates at the Fixture Ministry on 5 Jun 2026.", "hosted delegates",
             "5 Jun 2026", "MINDEF said Dr Fixture Host and June hosted delegates on 5 June 2026."),
            ("Minister for Defence Dr Fixture Host met with Colonel Mary at the Fixture "
             "Ministry on 5 Mar 2026.", "met with Colonel Mary", "5 Mar 2026",
             "MINDEF said Dr Fixture Host met with March, a colonel."),
        )
        for passage, action, date, sentence in cases:
            with self.subTest(sentence=sentence):
                self.assertHeld(self.NAME, passage, sentence, action, date,
                                dated="6 Jun 2026", posted="2026-06-06")

    def test_a_wrong_month_beside_a_capital_is_date_compared(self):
        tide_passage = ("The Fixture Navy conducted the Sample Tide exercise with the "
                        "Examplestan Navy from 10 to 14 October 2026, after the two navies "
                        "met in November 2025.")
        for sentence in ("MINDEF said the Fixture Navy conducted the November Sample Tide "
                         "exercise with the Examplestan Navy.",
                         "MINDEF said in November Fixture Navy ships conducted the Sample Tide "
                         "exercise with the Examplestan Navy."):
            with self.subTest(sentence=sentence):
                self.assertHeld(self.DATE, tide_passage, sentence, "conducted the Sample Tide",
                                "from 10 to 14 October 2026", actor="Fixture Navy")
        rock = ("Dr Fixture Host conducted Exercise Sample Tide in October 2026, and Exercise "
                "Sample Rock will follow in November.")
        self.assertHeld(self.DATE, rock, "MINDEF said in November Exercise Sample Tide was "
                        "conducted by Dr Fixture Host.", "conducted Exercise Sample Tide",
                        "October 2026")
        mayor = ("The Fixture Navy conducted Exercise Sample Tide in Fixture Bay on 6 Nov "
                 "2026, hosted by the Mayor of Fixture Town.")
        self.assertHeld(self.DATE, mayor, "MINDEF said the Fixture Navy conducted its May "
                        "Exercise Sample Tide.", "conducted Exercise Sample Tide",
                        "6 Nov 2026", actor="Fixture Navy")

    def test_a_true_month_name_in_another_months_claim_is_an_accepted_false_hold(self):
        # Round 8 (known false-hold class): "Ms May Lim" is a real name in the
        # passage, but no model field may exempt a month, so it holds when the
        # verified date is another month. It publishes in its own month.
        may = ("Minister for Defence Dr Fixture Host hosted Ms May Lim at the Fixture "
               "Ministry on 5 Jun 2026.")
        for sentence in ("MINDEF said Dr Fixture Host hosted Ms May Lim.",
                         "MINDEF said Dr Fixture Host hosted Ms May Lim on 5 June 2026."):
            with self.subTest(sentence=sentence):
                self.assertHeld(self.DATE, may, sentence, "hosted Ms May Lim", "5 Jun 2026",
                                dated="6 Jun 2026", posted="2026-06-06",
                                participants=["Ms May Lim"])
        in_may = may.replace("5 Jun 2026", "5 May 2026")
        self.assertIsNone(self.run_claim(in_may, "MINDEF said Dr Fixture Host hosted Ms May "
                                         "Lim on 5 May 2026.", "hosted Ms May Lim",
                                         "5 May 2026", dated="6 May 2026",
                                         posted="2026-05-06", participants=["Ms May Lim"])[0])
        # "May Lim" in the passage only as part of the date "5 May Lim" is no name.
        dated = ("Minister for Defence Dr Fixture Host hosted Ms May Lim at the Fixture "
                 "Ministry on 5 Jun 2026, after 5 May Lim.")
        self.assertHeld(self.DATE, dated.replace("Ms May Lim", "Ms Mary Lim"),
                        "MINDEF said Dr Fixture Host hosted Ms May Lim.", "hosted Ms Mary Lim",
                        "5 Jun 2026", dated="6 Jun 2026", posted="2026-06-06")

    def test_a_month_in_a_dated_clause_of_the_passage_is_a_date(self):
        # Round 7: each of these publishes at HEAD 3b4dbb9a4e and held at
        # eed85585dc. The month is not a name verified by this claim, or the
        # passage occurrence is part of a date, so it is compared and mismatches.
        uscc = ("Following the Commission's June 5 hearing, the Commission released its "
                "Annual Report to Congress on November 18, 2026.")
        body = uscc + "\n" + OTHER + "\n"
        rec = dict(sg_record(body=body, posted="2026-11-18"), source_family=US)
        c = claim("USCC said the Commission's June release of its Annual Report to Congress "
                  "followed hearings.", "completed", "the Commission",
                  "released its Annual Report to Congress", "P1",
                  date=span("November 18, 2026", "P1"))
        with self.assertRaises(d.IntakeHold) as held:
            cg.verify_claim(c, cg.build_pack(body), rec, d.source_for(US))
        self.assertEqual(str(held.exception), self.DATE)

    def test_a_preposition_led_month_in_the_passage_is_a_date(self):
        navy = ("In June Fixture Navy ships sailed to Examplestan, and the Fixture Navy "
                "conducted the Sample Tide exercise from 10 to 14 October 2026.")
        self.assertHeld(self.DATE, navy, "MINDEF said in June Fixture Navy ships conducted "
                        "the Sample Tide exercise.", "conducted the Sample Tide exercise",
                        "from 10 to 14 October 2026", actor="the Fixture Navy")

    def test_a_month_beside_a_capitalised_exercise_name_is_a_date(self):
        talks = ("The Fixture Navy conducted Exercise Sample Tide on 6 Nov 2026, after the "
                 "June Exercise Sample Tide planning talks.")
        self.assertHeld(self.DATE, talks, "MINDEF said the Fixture Navy conducted its June "
                        "Exercise Sample Tide.", "conducted Exercise Sample Tide",
                        "6 Nov 2026", actor="The Fixture Navy")

    def test_a_weekday_month_without_the_day_is_a_date(self):
        tuesday = ("Dr Fixture Host hosted the Defence Minister at the Fixture Ministry on "
                   "6 Nov 2026, after the talks on Tuesday May 5.")
        self.assertHeld(self.DATE, tuesday, "MINDEF said Dr Fixture Host hosted the Defence "
                        "Minister on Tuesday May.", "hosted the Defence Minister",
                        "6 Nov 2026")

    def test_a_month_in_a_model_chosen_name_slot_is_still_a_date(self):
        # Round 8: the untrusted model can copy an undated passage phrase into
        # any name slot (a span is only a verbatim substring, never proof of a
        # name). No slot exempts a month: each shape holds in every slot, with
        # and without a verified date slot.
        shapes = (
            # (passage, sentence, action, date, actor, phrase)
            ("In June Fixture Navy ships sailed to Examplestan, and the Fixture Navy "
             "conducted the Sample Tide exercise from 10 to 14 October 2026.",
             "MINDEF said in June Fixture Navy ships conducted the Sample Tide exercise.",
             "conducted the Sample Tide exercise", "from 10 to 14 October 2026",
             "the Fixture Navy", "In June Fixture Navy ships"),
            ("The Fixture Navy conducted Exercise Sample Tide on 6 Nov 2026, after the "
             "June Exercise Sample Tide planning talks.",
             "MINDEF said the Fixture Navy conducted its June Exercise Sample Tide.",
             "conducted Exercise Sample Tide", "6 Nov 2026",
             "The Fixture Navy", "June Exercise Sample Tide"),
            ("The Commission released its Annual Report to Congress on November 18, 2026, "
             "following the March Beijing visit.",
             "USCC said the Commission released its Annual Report to Congress after the "
             "March Beijing visit.",
             "released its Annual Report to Congress", "November 18, 2026",
             "The Commission", "March Beijing"),
        )
        slots = (("short_names", True), ("obj", False), ("actor", False),
                 ("participants", True), ("place", True))
        for passage, sentence, action, date, actor, phrase in shapes:
            uscc = "USCC" in sentence
            for slot, is_list in slots:
                for with_date in (True, False):
                    with self.subTest(phrase=phrase, slot=slot, with_date=with_date):
                        kw = dict(dated="6 Nov 2026", posted="2026-11-06")
                        body = kw["dated"] + " " + passage + "\n" + OTHER + "\n"
                        extra = {}
                        the_actor = actor
                        if slot == "actor":
                            the_actor = phrase
                        elif slot == "obj":
                            extra["obj"] = span(phrase, "P1")
                        else:
                            extra[slot] = [span(phrase, "P1")]
                        c = claim(sentence, "completed", the_actor, action, "P1",
                                  date=span(date, "P1") if with_date else None, **extra)
                        rec = sg_record(body=body, posted=kw["posted"])
                        if uscc:
                            rec = dict(rec, source_family=US)
                        daily = d.source_for(US if uscc else rec["source_family"])
                        with self.assertRaises(d.IntakeHold) as held:
                            cg.verify_claim(c, cg.build_pack(body), rec, daily)
                        self.assertEqual(str(held.exception), self.DATE)

    def test_no_digest_for_a_month_in_a_model_chosen_name_slot(self):
        # End to end: the bypass no longer yields a digest.
        passage = ("In June Fixture Navy ships sailed to Examplestan, and the Fixture Navy "
                   "conducted the Sample Tide exercise from 10 to 14 October 2026.")
        sentence = "MINDEF said in June Fixture Navy ships conducted the Sample Tide exercise."
        body = "6 Nov 2026 " + passage + "\n" + OTHER + "\n"
        rec = sg_record(body=body)
        for slot in ("short_names", "participants", "place"):
            with self.subTest(slot=slot):
                c = claim(sentence, "completed", "the Fixture Navy",
                          "conducted the Sample Tide exercise", "P1",
                          date=span("from 10 to 14 October 2026", "P1"),
                          **{slot: [span("In June Fixture Navy ships", "P1")]})
                self.assertEqual(code(c, rec), self.DATE)
                assert_refused(self, rec, c, other_claim(), self.DATE)

    def test_a_month_first_date_in_the_passage_is_not_a_name_even_if_claimed(self):
        # (b) alone: the claim does name "Fixture May", but the passage
        # occurrence is inside the date "May 5".
        passage = ("Dr Fixture Host chaired the Fixture May 5 review, and the Fixture "
                   "Navy conducted Exercise Sample Tide on 6 Nov 2026.")
        self.assertHeld(self.DATE, passage, "MINDEF said the Fixture Navy conducted "
                        "Exercise Sample Tide under the Fixture May.",
                        "conducted Exercise Sample Tide", "6 Nov 2026",
                        actor="the Fixture Navy", short_names=["Fixture May"])

    def test_a_year_after_the_month_in_the_passage_makes_it_a_date(self):
        # The year-after "dated" check is subsumed by the _DATE_EXPRESSION
        # test (b), so dropping it alone is an equivalent mutant; this pins
        # the behaviour of the pair together.
        passage = ("Dr Fixture Host chaired the Fixture May 2025 review, and the Fixture "
                   "Navy conducted Exercise Sample Tide on 6 Nov 2026.")
        self.assertHeld(self.DATE, passage, "MINDEF said the Fixture May Navy conducted "
                        "Exercise Sample Tide.", "conducted Exercise Sample Tide",
                        "6 Nov 2026", actor="the Fixture Navy",
                        short_names=["Fixture May"])

    def test_every_neighbour_pair_must_be_a_name(self):
        # Kills all() -> any(): "Ms May" is spelled, "May Tan" is not.
        passage = ("Dr Fixture Host hosted Ms May Lim and Mr Sample Tan at the Fixture "
                   "Ministry on 5 Jun 2026.")
        self.assertHeld(self.DATE, passage, "MINDEF said Dr Fixture Host hosted Ms May Tan.",
                        "hosted Ms May Lim", "5 Jun 2026", dated="6 Jun 2026",
                        posted="2026-06-06", participants=["Ms May Lim", "Mr Sample Tan"])

    def test_an_affirmative_sentence_needs_an_affirmative_action_span(self):
        body = ("6 Nov 2026 Dr Fixture Host has not hosted the Defence Minister of Examplestan "
                "at the Fixture Ministry on 5 Nov 2026.\n" + OTHER + "\n")
        rec = sg_record(body=body)
        negated = "has not hosted the Defence Minister of"
        affirmative = ("MINDEF said Dr Fixture Host hosted the Examplestan Defence Minister "
                       "on 5 November 2026.")
        c = claim(affirmative, "completed", "Dr Fixture Host", negated, "P1",
                  date=span("5 Nov 2026", "P1"))
        self.assertEqual(code(c, rec), "daily_claim_status_unsupported")
        assert_refused(self, rec, c, other_claim(), "daily_claim_status_unsupported")
        both = claim("MINDEF said Dr Fixture Host has not hosted the Examplestan Defence "
                     "Minister on 5 November 2026.", "completed", "Dr Fixture Host", negated,
                     "P1", date=span("5 Nov 2026", "P1"))
        self.assertIsNone(code(both, rec))


class ReusedSentenceChecksAreCalled(unittest.TestCase):
    def test_excerpt_regression_holds(self):
        c = agreed("According to MINDEF, the two ministers discussed regional security and "
                   "agreed to deepen cooperation between the armed forces.")
        self.assertEqual(code(c), "daily_original_excerpt_prohibited")

    def test_whole_original_sentence_holds(self):
        body = SG_BODY.replace("More Resources", "The fixture talks ended on a cordial note.\nMore Resources")
        p = pid_of("cordial note", body)
        c = claim("According to MINDEF, the fixture talks ended on a cordial note.",
                  "completed", "The fixture talks", "ended on a cordial note", p)
        rec = sg_record(body=body)
        try:
            cg.verify_claim(c, cg.build_pack(body), rec, d.source_for(SG))
        except d.IntakeHold as exc:
            self.assertEqual(str(exc), "daily_original_sentence_prohibited")
        else:
            self.fail("whole sentence passed")

    def test_attribution_and_word_limits(self):
        self.assertEqual(code(agreed("The two ministers agreed to deepen cooperation between "
                                     "their armed forces.")), "daily_attribution_missing")
        long = agreed("According to MINDEF, the two ministers agreed to deepen cooperation "
                      + "between their armed forces " * 10 + "again.")
        self.assertEqual(code(long), "daily_explanation_word_limit")

    def test_ninety_one_words_hold_in_the_quality_adapter(self):
        rd = cg.select(sg_record(), reading([hosted(), agreed()]))
        rd["summary_english"] = rd["summary_english"] + " word" * 70
        with self.assertRaises(d.IntakeHold):
            cg.claims_quality(sg_record(), rd)


class WordingAndRelationClosure(unittest.TestCase):
    """13 December 2026 retained-reading audit: four unsupported variants
    passed every span, number, date, name and status check because the
    sentence's own words were never read against the passage. Each pattern
    below is reproduced on invented text. The checks run last, so every
    earlier hold keeps its code."""

    def discussed(self, sentence="According to MINDEF, the two ministers discussed "
                                 "regional security."):
        p = pid_of("discussed regional security")
        return claim(sentence, "completed", "The two ministers", "discussed regional security", p)

    def test_an_outcome_the_passage_does_not_state_holds(self):
        # audit: "held frank discussions" -> "secured binding commitments"
        self.assertEqual(code(agreed("According to MINDEF, the two ministers agreed to "
                                     "secure binding commitments between their armed "
                                     "forces.")), cg.WORDING_UNSUPPORTED)

    def test_a_topic_the_passage_does_not_name_holds(self):
        # audit: "biotechnology" -> "agricultural subsidies"
        self.assertIsNone(code(self.discussed()))
        self.assertEqual(code(self.discussed("According to MINDEF, the two ministers "
                                             "discussed agricultural subsidies.")),
                         cg.WORDING_UNSUPPORTED)

    def test_an_added_scope_or_quantity_word_holds(self):
        # audit: "both armies" -> "the Singapore Army alone"
        for word in ("alone", "only", "all", "both", "several", "sole", "jointly"):
            with self.subTest(word=word):
                c = deploy("MINDEF announced 2,000 personnel of the Fixture Navy %s will "
                           "deploy for Exercise Sample Tide from 10 to 14 November 2026."
                           % word)
                self.assertEqual(code(c), cg.WORDING_UNSUPPORTED)

    def test_a_counterparty_swapped_in_as_subject_holds(self):
        # audit: "the USCC delegation is meeting with the U.S. Embassy" ->
        # "the U.S. Embassy is meeting with the USCC delegation"
        self.assertIsNone(code(hosted()))
        self.assertEqual(code(hosted("MINDEF said Mr Sample Visitor, the Examplestan "
                                     "Defence Minister, hosted Dr Fixture Host.")),
                         cg.RELATION_UNSUPPORTED)

    def test_only_plurals_fold(self):
        # A plural of a passage word is the same word; another inflection is not.
        self.assertIsNone(code(agreed("According to MINDEF, the two ministers agreed to "
                                      "deepen cooperation between their armed force.")))
        self.assertEqual(code(agreed("According to MINDEF, the two ministers agreed to "
                                     "deepen cooperative ties between their armed forces.")),
                         cg.WORDING_UNSUPPORTED)

    def test_verb_inflections_fold_but_derivations_do_not(self):
        self.assertIn("discuss", cg._stems("discussions") & cg._stems("discussed"))
        self.assertTrue(cg._stems("reaffirming") & cg._stems("reaffirmed"))
        self.assertFalse(cg._stems("secured") & cg._stems("security"))
        self.assertFalse(cg._stems("agreed") & cg._stems("agreement"))
        self.assertFalse(cg._stems("stated") & cg._stems("station"))
        self.assertIsNone(code(self.discussed("According to MINDEF, the two ministers had "
                                              "discussions on regional security.")))

    def test_a_passive_with_the_actor_as_agent_passes(self):
        self.assertIsNone(code(self.discussed("According to MINDEF, regional security was "
                                              "discussed by the two ministers.")))

    def test_a_label_inside_a_name_is_no_free_word(self):
        # Only whole label or publisher strings are attribution; the
        # publisher's words ("Defence", "Ministry") are not free elsewhere.
        self.assertEqual(code(self.discussed("According to MINDEF, the two ministers "
                                             "discussed defence ministry security.")),
                         cg.WORDING_UNSUPPORTED)

    def test_legitimate_restatements_still_pass(self):
        for c in (hosted(), agreed(), deploy(), returned(), self.discussed(),
                  # an appositive name the passage puts between actor and verb
                  dict(returned(), actor=span("The Examplestan delegation’s chief",
                                              pid_of("has returned")))):
            with self.subTest(sentence=c["sentence"]):
                self.assertIsNone(code(c))

    def test_earlier_codes_are_unchanged(self):
        # The closure runs last: a wrong number still holds on the number
        # check, a wrong month on the date check, a negation on status.
        self.assertEqual(code(deploy(quantity="2,000 personnel", sentence=(
            "MINDEF announced 3,000 personnel of the Fixture Navy will deploy for "
            "Exercise Sample Tide from 10 to 14 November 2026."))),
            "daily_quantity_or_date_unsupported")
        self.assertEqual(code(agreed("According to MINDEF, the two ministers never agreed "
                                     "to deepen cooperation between their armed forces.")),
                         "daily_claim_status_unsupported")

    def test_the_new_codes_are_fixed_hold_codes(self):
        self.assertIn(cg.WORDING_UNSUPPORTED, cg.CLAIM_HOLD_CODES)
        self.assertIn(cg.RELATION_UNSUPPORTED, cg.CLAIM_HOLD_CODES)
        self.assertEqual(cg.QUALITY_VERSION, "ipr-claims-v3")


class Selection(unittest.TestCase):
    def test_lede_then_a_complementary_second_claim(self):
        bad = hosted(hosted()["sentence"].replace("Sample Visitor", "Other Visitor"))
        rd = cg.select(sg_record(), reading([bad, hosted(), hosted(), agreed(), deploy()]))
        self.assertEqual([f["sentence"] for f in rd["facts"]],
                         [hosted()["sentence"], agreed()["sentence"]])
        self.assertEqual(rd["summary_english"], hosted()["sentence"] + " " + agreed()["sentence"])
        self.assertIs(rd["is_significant"], False)
        digest = cg.claims_quality(sg_record(), rd)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_three_of_six_proposed_is_capped_at_five_candidates(self):
        bad = agreed("The two ministers agreed to deepen cooperation.")
        claims = [bad, bad, bad, bad, bad, hosted()]
        with self.assertRaises(d.ClaimHold) as caught:
            cg.select(sg_record(), reading(claims))
        self.assertEqual(str(caught.exception), "daily_insufficient_passing_claims")
        self.assertEqual(caught.exception.claim_holds,
                         [{"claim_id": "C%d" % i, "code": "daily_attribution_missing"}
                          for i in range(1, 6)])
        self.assertEqual(caught.exception.prompt_version, SG_V10)

    def test_one_verified_fact_is_enough(self):
        # Founder decision D2 (10 Dec 2026): a single passing candidate is
        # published as a one-fact Record and digests; a duplicate of the lede
        # is never added as a second fact.
        for claims in ([hosted()], [hosted(), hosted()]):
            with self.subTest(n=len(claims)):
                rd = cg.select(sg_record(), reading(claims))
                self.assertEqual([f["sentence"] for f in rd["facts"]], [hosted()["sentence"]])
                self.assertEqual(rd["summary_english"], hosted()["sentence"])
                self.assertRegex(cg.claims_quality(sg_record(), rd), r"^[0-9a-f]{64}$")

    def test_a_one_fact_reading_cannot_be_padded_or_swapped(self):
        rd = cg.select(sg_record(), reading([hosted()]))
        swapped = copy.deepcopy(rd)
        swapped["facts"][0]["sentence"] = "According to MINDEF, the talks ended."
        swapped["selected_claims"][0]["sentence"] = swapped["facts"][0]["sentence"]
        swapped["summary_english"] = swapped["facts"][0]["sentence"]
        padded = copy.deepcopy(rd)
        padded["facts"] = padded["facts"] * 2
        padded["selected_claims"] = padded["selected_claims"] * 2
        padded["summary_english"] = " ".join([hosted()["sentence"]] * 2)
        for bad in (swapped, padded):
            with self.assertRaises(d.IntakeHold):
                cg.claims_quality(sg_record(), bad)

    def test_hold_codes_carry_no_text(self):
        with self.assertRaises(d.ClaimHold) as caught:
            bad = agreed("The two ministers agreed to deepen cooperation.")
            cg.select(sg_record(), reading([bad, bad]))
        self.assertTrue(caught.exception.claim_holds)
        for h in caught.exception.claim_holds:
            self.assertEqual(set(h), {"claim_id", "code"})

    def test_tampered_selection_is_refused_by_the_quality_adapter(self):
        rd = cg.select(sg_record(), reading([hosted(), agreed()]))
        bad = copy.deepcopy(rd)
        bad["selected_claims"][1]["sentence"] = "According to MINDEF, the talks ended."
        with self.assertRaises(d.IntakeHold):
            cg.claims_quality(sg_record(), bad)
        bad = copy.deepcopy(rd)
        bad["facts"][1]["sentence"] = agreed("According to MINDEF, the two ministers agreed "
                                             "to deepen cooperation.")["sentence"]
        with self.assertRaises(d.IntakeHold):
            cg.claims_quality(sg_record(), bad)


class ContractParsing(unittest.TestCase):
    def test_structure_is_exact(self):
        cats = d.profile_for_source(SG).categories
        good = {"categories": ["military_diplomacy"], "claims": [hosted(), agreed()]}
        claims, categories = cg.parse_claims(good, cats)
        self.assertEqual([c["claim_id"] for c in claims], ["C1", "C2"])
        # D2 (10 Dec 2026): one candidate is a valid structure; none is not.
        one, _ = cg.parse_claims({**good, "claims": [hosted()]}, cats)
        self.assertEqual([c["claim_id"] for c in one], ["C1"])
        for bad in ({**good, "flag": False}, {**good, "claims": []},
                    {**good, "claims": [hosted()] * 6}, {**good, "categories": ["nope"]},
                    {**good, "claims": [dict(hosted(), extra=1), agreed()]},
                    {**good, "claims": [dict(hosted(), actor="Dr Fixture Host"), agreed()]}):
            with self.assertRaises(ValueError):
                cg.parse_claims(bad, cats)


USCC_BODY = ("The USCC delegation visited Sample City from 3 to 5 Nov 2026 to meet "
             "fixture officials.\n\n"
             "The Commission will hold a public hearing on fixture supply chains on "
             "12 Dec 2026.")


class Uscc(unittest.TestCase):
    def record(self):
        return {"source_family": US, "source_identity": "synthetic-us", "title": "Synthetic",
                "body": USCC_BODY, "content_sha256": "e" * 64,
                "publisher_posted_date": "2026-11-06"}

    def claims(self):
        pack = cg.build_pack(USCC_BODY)
        p1, p2 = pack["passages"][0]["id"], pack["passages"][1]["id"]
        return [
            claim("The USCC delegation visited Sample City from 3 to 5 November 2026.",
                  "completed", "The USCC delegation", "visited Sample City", p1,
                  date=span("from 3 to 5 Nov 2026", p1), place=[span("Sample City", p1)]),
            claim("According to the USCC, it will hold a public hearing on fixture supply "
                  "chains on 12 December 2026.", "planned", "The Commission",
                  "will hold a public hearing", p2, date=span("12 Dec 2026", p2)),
        ]

    def test_uscc_claims_pass_and_digest(self):
        rd = cg.select(self.record(), reading(self.claims(), family=US, version=US_V3,
                                              categories=("commission_activity",)))
        self.assertRegex(cg.claims_quality(self.record(), rd), r"^[0-9a-f]{64}$")

    def test_v3_prompt_has_no_flag_invitation(self):
        from analysis import uscc_daily_prompts as prompts
        text = prompts.claims_analysis_messages("Synthetic", USCC_BODY)[0]["content"]
        self.assertNotIn("Flag only substantive", text)
        self.assertNotIn("flag_reason", text)
        self.assertIn("There is no flag in this contract", text)
        self.assertIn("exact abbreviation USCC", text)
        from processing.screening import profile_for_source
        profile = profile_for_source(US)
        self.assertTrue(profile.claims_contract)
        # us-uscc-analysis-v6 (the checklist, same contract) superseded v3 to
        # v5; see tests/test_jcg_uscc_claims_checklist.py.
        self.assertEqual(profile.prompt_version + "+" + profile.analysis_prompt_version,
                         "us-uscc-relevance-v1+us-uscc-analysis-v6")


class AdmissionCompatibility(unittest.TestCase):
    def test_every_released_version_is_still_admitted(self):
        sg = tuple("sg-relevance-v2+sg-analysis-v%d" % n for n in range(2, 11))
        us = tuple("us-uscc-relevance-v1+us-uscc-analysis-v%d" % n for n in (6, 5, 4, 3, 2, 1))
        self.assertEqual(d.allowed_prompt_versions(SG), sg)
        self.assertEqual(d.allowed_prompt_versions(US), us)
        self.assertEqual(d.source_for(SG).quality_version, "ipr-claims-v3")
        self.assertEqual(d.source_for(US).quality_version, "ipr-claims-v3")
        jcg = tuple("jp-jcg-relevance-v1+jp-jcg-analysis-v%d" % n for n in (5, 4, 3, 2, 1))
        self.assertEqual(d.allowed_prompt_versions("jp_jcg_press_en"), jcg)
        self.assertEqual(d.source_for("jp_jcg_press_en").quality_version, "ipr-claims-v3")
        self.assertEqual(d.source_for("ph_afp_articles").quality_version, "ph-quality-v2")
        self.assertEqual(d.source_for("id_kemhan_news").quality_version, "ph-quality-v1")

    def test_a_legacy_shaped_reading_gets_the_unchanged_verifier(self):
        from processing.claim_grounding import claims_quality
        self.assertEqual(d.source_for(SG).quality, "processing.claim_grounding:claims_quality")
        # No selected_claims: the call is english_official_quality's, exactly.
        rd = {"passed_relevance": False}
        with self.assertRaises(d.IntakeHold) as a:
            claims_quality(sg_record(), rd)
        with self.assertRaises(d.IntakeHold) as b:
            d.english_official_quality(sg_record(), rd)
        self.assertEqual(str(a.exception), str(b.exception))


if __name__ == "__main__":
    unittest.main()
