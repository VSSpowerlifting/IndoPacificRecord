"""Private bilingual QA for Kemhan. No original/translation enters the handoff."""
import re
from datetime import date

from analysis.indonesia_prompts import (
    ABBREVIATION_END, CATEGORIES, NAME_RUN, VERSION, evidence_passages, institutional_forms)

# Conservative lexical gates supplement (not certify) bilingual model reading.
NUMBER = r"(?<!\w)[+-]?\d+(?:[.,:/-]\d+)*(?:%)?"
# "diselenggarakan/menyelenggarakan" (organised, held) states the same
# completed event as "digelar/menggelar". The broader "melakukan/dilakukan"
# ("do", "carry out") is deliberately not support for "conducted".
STAGES = {
    "held": r"\b(?:berlangsung|dilaksanakan|melaksanakan|digelar|menggelar|diselenggarakan|menyelenggarakan)\b",
    "conducted": r"\b(?:dilaksanakan|melaksanakan|digelar|menggelar|diselenggarakan|menyelenggarakan)\b",
    "completed": r"\b(?:selesai|menyelesaikan|rampung|tuntas)\b",
    "delivered": r"\b(?:diserahkan|menyerahkan|diterima|menerima)\b",
    "signed": r"\b(?:menandatangani|ditandatangani|penandatanganan)\b",
    "agreed": r"\b(?:disepakati|menyepakati|sepakat|kesepakatan)\b",
    "acquired": r"\b(?:diperoleh|memperoleh|diterima|menerima)\b",
    "deployed": r"\b(?:dikerahkan|mengerahkan|ditempatkan|menempatkan)\b",
}
TENTATIVE = r"\b(?:akan|rencana|direncanakan|berencana|diharapkan|diharap|belum|tidak|bukan|membahas|menjajaki|usulan|mengusulkan)\b"
EN_TENTATIVE = r"\b(?:will|plans?|planned|planning|intends?|proposed|proposal|not|never|discuss\w*|explor\w*|expected|hopes?)\b"


MONTHS = {name: i for i, names in enumerate((
    "januari january", "februari february", "maret march", "april", "mei may",
    "juni june", "juli july", "agustus august", "september", "oktober october",
    "november", "desember december"), 1) for name in names.split()}
MONTH_PATTERN = "|".join(MONTHS)
# These observed industry concepts must belong to the cited passage, including
# in its private translation. They are ordinary translated terms, not names.
CONCEPTS = {
    r"\bresearch\b": r"\b(?:riset|penelitian)\b",
    r"\bdevelopment\b": r"\bpengembangan\b",
    r"\bmanufactur\w*\b": r"\b(?:manufaktur|pembuatan)\b",
    r"\bhuman[- ]resources?\b": r"\b(?:sumber daya manusia|SDM)\b",
    r"\btechnology transfer\b": r"\b(?:alih teknologi|transfer teknologi)\b",
}
TRANSLATED_LABELS = {"Research": CONCEPTS[r"\bresearch\b"],
                     "Development": CONCEPTS[r"\bdevelopment\b"],
                     "Human": CONCEPTS[r"\bhuman[- ]resources?\b"],
                     "Resource": CONCEPTS[r"\bhuman[- ]resources?\b"],
                     # Weekday names are translated, not copied. Lowercase
                     # "minggu" means "week", so Sunday must match "Minggu"; a
                     # capitalised "Minggu" that opens a sentence or headline
                     # can still mean "week" ("Minggu ini", "Minggu depan",
                     # "Minggu ke-2"), so "hari Minggu" is always Sunday and a
                     # bare "Minggu" is Sunday only when no week word follows.
                     "Monday": r"\bSenin\b", "Tuesday": r"\bSelasa\b",
                     "Wednesday": r"\bRabu\b", "Thursday": r"\bKamis\b",
                     "Friday": r"\bJum'?at\b", "Saturday": r"\bSabtu\b",
                     "Sunday": (r"(?-i:\b[Hh]ari\s+Minggu\b|\bMinggu\b(?!\s+(?:ini|lalu|depan|"
                                r"kemarin|besok|pertama|kedua|ketiga|keempat|kelima|"
                                r"terakhir|ke-?\s?\d)\b))")}
# Country names are translated, not copied: Kemhan writes "Jepang", English
# writes "Japan". Each English form is accepted only when its own Indonesian
# name is in the cited passage. This is a closed list of states whose
# Indonesian name differs from the English one, not an alias glossary:
# institutions, offices and people keep the literal-form rules below, and a
# demonym of a same-spelling name ("Indonesian") is still not derived.
COUNTRIES = {
    r"\bJepang\b": "Japan Japanese",
    r"\bFilipina\b": "Philippines Philippine",
    r"\bSingapura\b": "Singapore Singaporean",
    r"\b(?:Tiongkok|Cina|China)\b": "China Chinese",
    r"\bAmerika Serikat\b": "United States American",
    r"\bKorea Selatan\b": "South Korean",
    r"\bPrancis\b": "France French",
    r"\bTurki\b": "Turkey Türkiye Turkish",
    r"\bInggris\b": "Britain British",
    r"\bBelanda\b": "Netherlands Dutch",
    r"\bJerman\b": "Germany German",
    r"\bItalia\b": "Italy Italian",
    r"\bRusia\b": "Russia Russian",
    r"\bKamboja\b": "Cambodia Cambodian",
}
COUNTRY_LABELS = {english: support for support, names in COUNTRIES.items()
                  for english in names.split()}
TRANSLATED_LABELS.update(COUNTRY_LABELS)
# Ordinary English "development" also renders these exact local phrases. Each
# pair is accepted only when its own Indonesian phrase is in the cited passage;
# every other "development" still needs "pengembangan" there.
LOCAL_DEVELOPMENT = ((r"\bunit[- ]development\b", r"\bpembinaan satuan\b"),
                     (r"\b(?:exercise|training)[- ]development\b", r"\bpembinaan latihan\b"),
                     (r"\bregional development\b", r"\bpembangunan daerah\b"))
# "Full Title (Abbr) Holder Name" in one cited passage defines the literal
# form "Abbr Holder Name". Title, abbreviation and person are all required in
# that same passage; nothing is derived from initials or another passage.
DEFINED_HOLDER = re.compile(
    r"(?<![\w(])[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+)+[ \t]*"
    r"\(([A-Z][A-Za-z]*(?:[ \t]+[A-Z][A-Za-z]*)*)\)[ \t]+"
    r"([A-Z][a-z][A-Za-z'-]*(?:[ \t]+[A-Z][a-z][A-Za-z'-]*)*)")
# "Full Title (Abbr) Bidang Portfolio, Holder Name," is the same definition
# with the office's portfolio between the abbreviation and its holder. The
# portfolio is one capitalised item, or a list that closes with "dan"; the
# holder is the comma-delimited appositive that follows it in that passage.
_ITEM = r"[A-Z][A-Za-z]*(?:[ \t]+[A-Z][A-Za-z]*)*"
DEFINED_PORTFOLIO_HOLDER = re.compile(
    r"(?<![\w(])[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+)+[ \t]*"
    r"\(([A-Z][A-Za-z]*(?:[ \t]+[A-Z][A-Za-z]*)*)\)[ \t]+Bidang[ \t]+"
    r"(?:" + _ITEM + r"(?:,[ \t]+" + _ITEM + r")*,?[ \t]+dan[ \t]+" + _ITEM + r"|" + _ITEM + r")"
    r",[ \t]+((?:[A-Z][A-Za-z'-]*[ \t]+)*[A-Z][a-z][A-Za-z'-]*),(?![ \t]+dan\b)")
ENGLISH_HEAD = re.compile(
    r"Ministry|Department|Agency|Center|Centre|Hospital|Forces?|Council|"
    r"University|Institute|Authority|Office")
# "840/Golok Sakti (GS)" defines the same unit identifier as "840/GS".
DEFINED_SUFFIX = re.compile(
    r"(?<!\w)(\d+)/((?:[A-Z][a-z]+\s+)*[A-Z][a-z]+)\s*\(([A-Z]{2,})\)")


def suffix_definitions(evidence):
    """Numeric unit suffixes the cited passage itself defines by exact initials."""
    return {(m.group(1), tuple(m.group(2).split()), m.group(3))
            for m in DEFINED_SUFFIX.finditer(evidence)
            if "".join(w[0] for w in m.group(2).split()) == m.group(3)}


def grouped_thousands(number):
    """One value for a whole number grouped in threes: "1.718" is "1,718".

    Indonesian groups thousands with a full stop and English with a comma, so
    the same count is written differently in the passage and its English.
    Only a complete grouping (one to three digits, then groups of exactly
    three, one separator throughout) is canonicalised, to its bare digits.
    Every other number, including "1.5", "12.30" and "1.718,5", stays exact.
    """
    match = re.fullmatch(r"([+-]?)(\d{1,3})((?:\.\d{3})+|(?:,\d{3})+)(%?)", number)
    if not match or match.group(2).startswith("0"):
        return number
    return match.group(1) + match.group(2) + re.sub(r"[.,]", "", match.group(3)) + match.group(4)


def factual_values(text, definitions=()):
    """Canonical dates, with all remaining numbers kept exact.

    Kemhan numeric dates are day/month/year. Equivalent English/Indonesian
    month names or zero padding change presentation, not the event date.
    A suffix defined in the cited passage ("N/Long Name (LN)") is one
    identifier whether written long, abbreviated or both.
    """
    from processing.daily_intake import need
    values = set()

    def replace(match):
        parts = match.groupdict()
        day, month, year = parts['day'], parts['month'], parts.get('year')
        month = MONTHS.get(month.casefold(), month)
        try:
            parsed = date(int(year or 2000), int(month), int(day))
        except (ValueError, TypeError):
            need(False, "daily_date_invalid")
        values.add(('date', int(year) if year else None, parsed.month, parsed.day))
        return ' '

    for pattern in (
        r"(?<!\w)(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})(?!\w)",
        r"(?<!\w)(?P<day>\d{1,2})[/-](?P<month>\d{1,2})[/-](?P<year>\d{4})(?!\w)",
        r"(?<!\w)(?P<day>\d{1,2})\s+(?P<month>" + MONTH_PATTERN + r")(?:\s+(?P<year>\d{4}))?(?!\w)",
    ):
        text = re.sub(pattern, replace, text, flags=re.I)
    values.update(('number', grouped_thousands(number))
                  for number in re.findall(NUMBER, text))
    # Identifier extraction only; the returned text keeps the original wording.
    identifiers = text
    for number, words, abbreviation in sorted(definitions):
        identifiers = re.sub(
            r"(?<!\w)" + number + "/" + r"\s+".join(map(re.escape, words))
            + r"(?:\s*\(" + abbreviation + r"\))?(?!\w)",
            number + "/" + abbreviation, identifiers)
    # Numeric suffixes are part of a unit/model identity, not just a quantity.
    values.update(('identifier', token.upper()) for token in re.findall(
        r'\b(?=[\w/-]*[A-Z])(?=[\w/-]*\d)[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)*\b', identifiers))
    return values, text


def defined_holder_forms(evidence):
    """Literal "Abbr Name" forms that the cited passage itself defines."""
    return {abbr + " " + name
            for pattern in (DEFINED_HOLDER, DEFINED_PORTFOLIO_HOLDER)
            for abbr, name in pattern.findall(evidence)
            if any(sum(c.isupper() for c in part) >= 2 for part in abbr.split())}


def leading_forms(local_forms):
    """A formal English name without the words that follow its head noun.

    "Japan Self-Defense Forces Day Reception" also names "Japan Self-Defense
    Forces". Only trailing words are dropped, the head noun and everything
    before it stay, and a head-first name ("Ministry of X") or a dropped
    "of/for/the" phrase yields nothing: a qualifier is never removed.
    """
    forms = set()
    for form in local_forms:
        words = form.split()
        heads = [i for i, word in enumerate(words) if ENGLISH_HEAD.fullmatch(word)]
        if not heads or heads[-1] == 0:
            continue
        for end in range(heads[-1] + 1, len(words)):
            if words[end - 1][0].isupper() and words[end] not in ("of", "for", "the"):
                forms.add(" ".join(words[:end]))
    return forms


# Indonesian words ("together with", "the attendance of", "the presence of")
# that open a sentence ahead of a name and are capitalised only for that
# reason. A closed list of observed false holds. A word that can begin an
# institution's own name (Badan, Pusat, Komando, ...) never belongs here.
SENTENCE_OPENERS = ("Bersama", "Kehadiran", "Keberadaan")
# A listed word can also begin a proper name ("Bersama Lima"). It is set aside
# only when what follows begins a name on its own: an institution, office or unit
# word, or an initialism.
OPENS_A_NAME = re.compile(
    r"(?:Kemen\w*|Kemhan|Puskeshan|Kapuskeshan|Pusat|Rumah Sakit|Badan|Lembaga|"
    r"Direktorat|Universitas|Institut|Dewan|Sekretariat|Inspektorat|Komando|"
    r"Satuan|Satgas|Yonif|Kodam|"
    r"Panglima|Pangdam|Menhan|Wamenhan|Wakil|Kepala|Sekjen|Irjen|Dirjen|Menteri)\b|(?:[a-z]*[A-Z]){2}")


def starts_sentence(before):
    """Whether text ending here has finished a sentence or a paragraph.

    A single line break inside a sentence and the period of an abbreviation
    finish neither.
    """
    if re.search(r"(?:\A|\n[ \t\r]*\n)\W*\Z", before):
        return True
    end = re.search(r"[.!?](?=[^\w.!?]*\Z)", before)
    return end is not None and not ABBREVIATION_END.search(before[:end.end()])


def opened_forms(evidence):
    """The name that directly follows a sentence-opening ordinary word.

    "Kehadiran Kemhan ..." also names "Kemhan". Source side only, and only at
    that position: the same word elsewhere stays part of its run.
    """
    forms = set()
    for match in re.finditer(
            r"(?:^|[.!?]\s+|\n)\W*(?:" + "|".join(SENTENCE_OPENERS) + r")[ \t]+("
            + NAME_RUN + r")\b", evidence):
        word = re.compile("|".join(SENTENCE_OPENERS)).search(evidence, match.start())
        if starts_sentence(evidence[:word.start()]) and OPENS_A_NAME.match(match[1]):
            forms.update(institutional_forms(match[1]))
    return forms


def without_local_development(evidence, english):
    """Remove only "development" phrases whose own source phrase is local."""
    for phrase, support in LOCAL_DEVELOPMENT:
        if re.search(support, evidence, re.I):
            english = re.sub(phrase, " ", english, flags=re.I)
    return english


def without_possessive(text):
    """Compare the name, not its English possessive suffix.

    The name patterns admit a straight apostrophe but not a curly one, so
    "Indonesia's" and "Indonesia’s" were judged differently. The base name must
    still be local to the cited passage; nothing is added to what is accepted.
    """
    return re.sub(r"(?<=[A-Za-z])'s\b", "", text)


def check_status(evidence, english):
    from processing.daily_intake import need
    tentative = re.search(TENTATIVE, evidence, re.I)
    if tentative:
        need(re.search(EN_TENTATIVE, english, re.I) is not None,
             "daily_modality_or_contradiction_hold")
    negative = re.search(r"\b(?:tidak|belum|bukan|tak|tanpa)\b", evidence, re.I)
    # A numbered-document abbreviation is not negation and cannot preserve
    # a real source negation. Keep every other negative token eligible.
    english_negative = re.search(r"\b(?:not|never|without)\b|\bno\b(?!\.\s*\d)|n['’]t\b", english, re.I)
    if negative:
        need(english_negative is not None, "daily_negation_lost")
    else:
        need(english_negative is None, "daily_negation_unsupported")
    if tentative:
        need(not re.search(r"\b(?:took place|(?:was|were|has been|have been|had been)\s+(?:held|conducted|completed|delivered|signed|acquired|agreed|deployed))\b", english, re.I),
             "daily_completed_action_unsupported")
        for word in STAGES:
            if re.search(r"\b" + word + r"\b", english, re.I):
                need(re.search(r"\b(?:will|would|may|could|not)\s+(?:be\s+)?" + word + r"\b", english, re.I) is not None,
                     "daily_completed_action_unsupported")
    for word, support in STAGES.items():
        if re.search(r"\b" + word + r"\b", english, re.I):
            need(re.search(support, evidence, re.I) is not None,
                 "daily_completed_action_unsupported")


def office_checked_text(evidence, sentence):
    """Resolve only the observed Head-of appositive, with a local holder.

    Conservative grammar: institution and named holder are comma-delimited.
    A locally supported head-injury compound is medical vocabulary. Other
    unknown forms remain held. This is neither a name nor a word whitelist.
    """
    from processing.daily_intake import need
    source_roles = list(re.finditer(
        r"\bKepala (?P<institution>[^,;\n]+), (?P<holder>[^,;\n]+),", evidence))
    translated = re.compile(
        r"\bHead of (?P<institution>[^,;\n]+), (?P<holder>[^,;\n]+),", re.I)
    replacements = []
    for head in re.finditer(r"\bhead\b", sentence, re.I):
        if re.match(r"head injur(?:y|ies)\b", sentence[head.start():], re.I):
            need(re.search(r"\b(?:cedera kepala|head injur(?:y|ies))\b", evidence, re.I)
                 is not None, "daily_name_or_office_unsupported")
            # Lexical projection only: copying still uses the unmodified fact.
            replacements.append((head.start(), head.end(), "head"))
            continue
        role = translated.match(sentence, head.start())
        supported = False
        if role and not re.search(r"\b(?:acting|deputy|former|assistant|vice)\s+$",
                                  sentence[:head.start()], re.I):
            for source in source_roles:
                # Do not turn an acting/deputy/former role into an unqualified one.
                if re.search(r"(?:\bPlt\.|\bWakil|\bMantan)\s+$",
                             evidence[:source.start()], re.I):
                    continue
                holder = source['holder']
                # Only observed rank/honorific prefixes may be omitted; the
                # complete personal name must remain, with exact spelling.
                name = re.sub(r"^(?:Brigjen TNI |dr\. )+", "", holder)
                if (role['institution'] == source['institution']
                        and role['holder'] in (holder, name)):
                    supported = True
                    break
        need(supported, "daily_name_or_office_unsupported")
        replacements.append((head.start(), head.end(), "Kepala"))
    for start, end, replacement in reversed(replacements):
        sentence = sentence[:start] + replacement + sentence[end:]
    return sentence


def quality_check(record, reading):
    from processing.daily_intake import (
        check_no_document_doubt, check_no_passage_label, need, digest)
    need(type(reading) is dict and reading.get("passed_relevance") is True
         and reading.get("requires_translation") is False,
         "daily_analysis_incomplete")
    # Only evidence passages are translated privately, never a full article.
    facts = reading.get("facts")
    summary = reading.get("summary_english")
    need(type(summary) is str and 5 <= len(summary.split()) <= 90,
         "daily_summary_invalid")
    need(type(facts) is list and len(facts) == 2
         and all(type(f) is dict and set(f) == {"sentence", "evidence", "evidence_translation"}
                 and all(type(v) is str for v in f.values()) for f in facts),
         "daily_evidence_incomplete")
    need(" ".join(f["sentence"] for f in facts) == summary,
         "daily_summary_coverage_incomplete")
    source = record["title"] + "\n" + record["body"]
    supplied = set(dict(evidence_passages(record["body"])).values())
    for f in facts:
        sentence, evidence, translation = f["sentence"], f["evidence"], f["evidence_translation"]
        need(20 <= len(evidence) <= 500 and evidence in record["body"],
             "daily_evidence_not_in_original")
        need(evidence in supplied, "daily_evidence_not_supplied")
        need(10 <= len(translation) <= 1800 and not re.search(r"[\u3400-\u9fff]", translation),
             "daily_private_translation_incomplete")
        need(not re.search(r"[\[\]]", translation), "daily_private_translation_completion_held")
        need(re.search(r"\bKemhan\b", sentence) is not None, "daily_attribution_missing")
        defined = suffix_definitions(evidence)
        original_values, evidence_text = factual_values(evidence, defined)
        translation_values, translation_text = factual_values(translation, defined)
        sentence_values, sentence_text = factual_values(sentence, defined)
        need(translation_values == original_values and sentence_values <= original_values,
             "daily_quantity_or_date_unsupported")
        # Names in a sentence must be local to its cited passage. Date words
        # were already compared semantically. Ordinary translated labels must
        # retain their Indonesian concept in that same passage.
        for token in re.findall(r"\b[A-Z][A-Za-z'-]+\b",
                                office_checked_text(evidence, without_possessive(sentence_text))):
            if token not in {"Kemhan", "The", "According", "It", "This"}:
                need(token in evidence or (token in TRANSLATED_LABELS
                     and re.search(TRANSLATED_LABELS[token], evidence, re.I)),
                     "daily_name_or_office_unsupported")
        # A proper source name elsewhere in the article is not evidence for
        # inserting it into this passage's private translation.
        for token in re.findall(r"\b[A-Z][A-Za-z'-]+\b", translation_text):
            if re.search(r"\b" + re.escape(token) + r"\b", source):
                # A translated state name is local when its Indonesian name is.
                need(re.search(r"\b" + re.escape(token) + r"\b", evidence) is not None
                     or (token in COUNTRY_LABELS
                         and re.search(COUNTRY_LABELS[token], evidence) is not None),
                     "daily_private_translation_name_unsupported")
        # One rule for public facts and private translations. There is no
        # institutional alias glossary; ordinary Head/medical mappings above
        # do not exempt names. Kemhan's fixed public publisher attribution is
        # distinct from the reported institutional actors.
        local_forms = set(institutional_forms(evidence_text)) | defined_holder_forms(evidence_text)
        local_forms |= opened_forms(evidence_text)
        local_forms |= leading_forms(local_forms)
        for public, english in ((True, sentence_text), (False, translation_text)):
            mentioned = set(institutional_forms(without_possessive(english)))
            if public:
                mentioned.discard("Kemhan")
            need(mentioned <= local_forms, "daily_institution_form_not_local")
        for english in (translation, sentence):
            claimed = without_local_development(evidence, english)
            for concept, support in CONCEPTS.items():
                if re.search(concept, claimed, re.I):
                    need(re.search(support, evidence, re.I) is not None,
                         "daily_cross_passage_claim_unsupported")
            check_status(evidence, english)
        words = re.findall(r"\w+", sentence.casefold())
        source_words = " " + " ".join(re.findall(r"\w+", source.casefold())) + " "
        need(all(" " + " ".join(words[i:i+12]) + " " not in source_words
                 for i in range(max(0, len(words) - 11))), "daily_original_excerpt_prohibited")
        need(not re.search(r"\b(?:proves?|confirms? readiness|strategic shift|game.chang\w*|unprecedented)\b", sentence, re.I),
             "daily_strategic_inference_unsupported")
        normalized = " " + " ".join(words) + " "
        for original_sentence in re.split(r"(?<=[.!?])\s+", record["body"]):
            original_words = re.findall(r"\w+", original_sentence.casefold())
            if len(original_words) >= 6:
                need(" " + " ".join(original_words) + " " not in normalized,
                     "daily_original_sentence_prohibited")
        check_no_passage_label(sentence, evidence)
        check_no_document_doubt(sentence, evidence, "daily_summary_states_model_doubt")
    cats = reading.get("categories")
    need(type(cats) is list and cats and all(type(c) is str and c in CATEGORIES for c in cats),
         "daily_analysis_incomplete")
    if "south_china_sea" in cats:
        need(re.search(r"\b(?:Laut (?:Cina|China) Selatan|South China Sea)\b", source, re.I) is not None,
             "daily_topic_unsupported")
    # Initial family policy publishes factual explanations, without significance
    # claims. A flag needs a separately reviewed Indonesian evidence rubric.
    need(reading.get("is_significant") is False
         and reading.get("significance_reasoning") is None,
         "daily_indonesia_flag_held")
    need(type(reading.get("model_id")) is str and bool(reading["model_id"])
         and reading.get("prompt_version") == VERSION, "daily_model_provenance_incomplete")
    return digest({"source": record["content_sha256"], "facts": facts, "version": "id-quality-v10"})
