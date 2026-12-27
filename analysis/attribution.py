"""Does a China-desk summary state a disputed territorial claim as fact?

One narrow rule, applied sentence by sentence. A sentence fails when it

* names a disputed feature or the South or East China Sea (or says "China's
  territorial waters" right after a sentence that does), and
* calls waters or airspace "territorial" or China's, calls the feature "China's",
  states Chinese sovereignty, jurisdiction or territory, or says a vessel
  "illegally" entered, and
* does not attribute that wording to anyone.

Attributed means: the wording is inside quotation marks or comes right after
"so-called" or "self-declared"; a reporting verb comes before it in the same clause
("said it expelled a vessel from the territorial waters ..." is attributed,
because the whole clause is what was said); the sentence ends by naming who
said it; or the sentence says Beijing claims it.

This is not a general bias or legality check. The bare words "illegal",
"sovereignty" and "jurisdiction" held correct summaries when measured against
the stored China corpus, so only the phrases above are read and the rest is
left to the prompt. "China's sovereignty claims" passes, because it names a
claim. It does not parse grammar. A reporting verb inside an opening or inserted phrase
("After Manila announced new baselines, cutters ...") does not count; one that
governs something else in the main clause itself still passes.
"""
import re

_FEATURE = (
    r"(?:Huangyan|Scarborough|Diaoyu|Senkaku|Nansha|Spratly|Xisha|Paracel|"
    r"Zhongsha|Dongsha|Pratas|"
    r"Ren['’]ai (?:Jiao|Reef)|Second Thomas|Xianbin|Sabina|Tiexian|Sandy Cay|"
    r"Meiji (?:Jiao|Reef)|Mischief Reef|Yongshu|Fiery Cross|Zhubi|Subi Reef|"
    r"Zhongye|Thitu)")
# Any other reef or island by its Chinese name ("Zhongjian Dao"), other English
# names, and the two disputed seas. A sentence about one of these is read too.
_PLACE = (r"(?:" + _FEATURE + r"|(?-i:\b[A-Z][\w'’]+ (?:Dao|Jiao|Yu|Qundao|Ansha)\b)|"
          r"(?:Triton|Woody|Pag-asa) Island|(?:Whitsun|Johnson South|Cuarteron|Gaven|"
          r"Hughes) Reef|Itu Aba|Macclesfield|Union Banks|South China Sea|East China Sea)")
# "China's Senkaku claims" and "China's Scarborough Shoal baselines" say what
# China asserts or built, not whose the feature is.
_NOT_A_CLAIM = (r"(?!\w*(?:\s+(?:Shoal|Islands?|Dao|Reef|Qundao|Jiao))?\s+"
                r"(?:claims?|baselines?|outposts?|bases?|dispute|runway|airstrip|"
                r"airfield|harbou?r|facilities|installations?|garrisons?)\b)")
_PLACE_RE = re.compile(r"\b" + _PLACE, re.IGNORECASE)
_TERM_RE = re.compile(
    r"(?<!\bno )\bterritorial\s+(?:seas?|waters?|airspace)\b"
    r"(?!\s+(?:baselines?|claims?|disputes?)\b)"
    r"|\bChina['’]s\s+territorial\s+sea\s+baselines?\b"
    r"|\bChina['’]s\s+(?:own\s+)?" + _FEATURE + _NOT_A_CLAIM +
    r"|\b(?:China['’]s|Chinese)\s+(?:(?:inherent|sovereign|lawful|legitimate|"
    r"indisputable|undisputed|own)\s+){0,2}(?:territory|sovereignty|jurisdiction)\b"
    r"(?!\s+(?:claims?|disputes?)\b)"
    r"|\b(?:China['’]s|Chinese)\s+(?:territorial\s+sovereignty|waters|airspace)\b"
    r"|\b(?:indisputable|undisputed|territorial)\s+sovereignty\s+over\b"
    r"|\bsovereign\s+(?:waters|territory)\b|\bbelong(?:s|ed|ing)?\s+to\s+China\b"
    r"|\b(?:inherent|integral|inalienable|indisputable)\s+part\s+of\s+China\b"
    r"|\billegal(?:ly)?\s+(?:enter|intrud|trespass|intrusion|entry)"
    r"|\b(?:enter|intrud|trespass)\w*\s+(?:\w+\s+)?illegally\b", re.IGNORECASE)

# "... near the Xisha Islands. It was driven out of China's territorial waters."
_CARRIED_TERM_RE = re.compile(
    r"\b(?:China['’]s|Chinese)\s+(?:territorial\s+(?:seas?|waters?|airspace|sovereignty)"
    r"|waters|airspace)\b(?!\s+(?:baselines?|claims?|disputes?)\b)", re.IGNORECASE)

_REPORTING_RE = re.compile(
    r"\b(?:said|says|saying|stated|stating|states that|according to|"
    r"announced|announces|announcing|claimed|claiming|"
    r"(?<!sovereignty )(?<!territorial )(?<!its )(?<!['’]s )claims|"
    r"alleged|alleges|alleging|accused|accuses|"
    r"accusing|insisted|insists|insisting|"
    # "reiterated that", "argued that", and any other "-ed that" is reported
    # speech, except after a verb that vouches for what follows.
    r"(?!(?:show|prov|demonstrat|ensur|establish|verifi|confirm|prevent|need|so-call)\w*ed\b)"
    r"\w+ed\s+that|(?:argues|maintains|emphasi[sz]es|contends|adds|holds|reiterates|"
    r"explains|affirms|repeats|believes)\s+that|reiterat(?:ed|es|ing)|emphasi[sz](?:ed|es|ing)|"
    r"told|tells|telling|point(?:ed|s|ing)\s+out|vow(?:ed|s|ing)|pledg(?:ed|es|ing)|"
    r"wrote|writes|denounc(?:ed|es|ing)|urg(?:ed|es|ing)|demanded|demands|"
    r"noted|noting|notes that|warn(?:ed|s|ing)\s+that|stressed|stresses|"
    r"condemned|condemns|refer(?:s|red) to|report(?:s|ed)?\s+that|"
    r"report(?:s|ed)?\s+(?!(?:during|morning|evening|nothing)\b)\w+ing|described|describes|describing|"
    r"(?<!so-)called(?! (?:for|on|upon|in)\b)|calls(?! (?:for|on|upon)\b)|calling|"
    r"characterized|characterizes|characterizing|framed|frames|"
    r"(?<!the )(?<!this )framing|considers|regards|protested)\b"
    # "asserted control over the territorial waters" and "declared a patrol of
    # ..." report an act. These two verbs count before "that", right before the
    # wording, or in "declared Huangyan Dao to be China's territory".
    r"|\b(?:assert|declar)(?:ed|es|s|ing)\s+(?:that\b|(?:China['’]s\s+)?$|" + _PLACE +
    r"[\w'’ ]*?\s+(?:to be\s+)?$|(?:[\w'’.-]+\s+){1,8}to be\s+$)"
    r"|\bsay\b|\bwhat (?:[\w'’.-]+ ){1,4}?(?:call|term|consider|regard|claim|describe)\b"
    r"|\bwhat (?:it|he|she|they|[\w'’.-]+(?: [\w'’.-]+){0,3}) (?:called|termed|described)\b"
    # "Beijing's claim that ..." names whose claim it is.
    r"|\b(?:Beijing|China|PLA|ministry|command|guard|government|spokes\w+)['’]s\s+"
    r"(?:\w+\s+)?(?:claim|assertion|position|view|contention)\s+that\b"
    # "so-called" marks the words right after it, not the rest of the clause:
    # "so-called freedom of navigation in China's territorial waters" is a claim.
    r"|\b(?:so-called|self-(?:declared|proclaimed)|purported)\s+(?:China['’]s\s+)?$",
    re.IGNORECASE)
# What ends the clause a reporting verb governs.
_CLAUSE_BREAK_RE = re.compile(
    r";|\s[—–]\s|—|,\s+(?:and|but|while|whereas)\b", re.IGNORECASE)
# A phrase set off by a comma, whose verbs do not govern the main clause: "After
# Manila announced new baselines, ..." / "..., which protested the transit, ...".
# "As the command said, ..." does attribute, so "as" is not in the list.
_SET_OFF_RE = re.compile(
    r"(?:^|(?<=,)\s)\s*(?:(?:(?:just|shortly|soon|immediately|a|an|the|one|two|three|"
    r"several|\d+|minutes?|hours?|days?|weeks?|months?)\s+){0,3}"
    r"(?:after|before|following|when|once|since|because|although|though|while|"
    r"despite|amid|in response to|in what|which|who|whose)\b"
    r"|(?<!,\s)(?!(?:according|during|beijing|nanjing|chongqing)\b)\w+ing\b)[^,;]*,", re.IGNORECASE)
_DASH_ASIDE_RE = re.compile(r"\s?[—–]\s?[^—–;]*[—–]\s?")
# The last comma of a list of short items: "its naval, air, and ... forces".
_LIST_COMMA_RE = re.compile(
    r"(?<=,)(\s+(?!(?:its|the|a|an|on|in)\b)[\w'’-]+(?:\s+[\w'’-]+){0,2}),"
    r"(?=\s+and\b)", re.IGNORECASE)
# "..., the spokesperson said." / "..., according to the statement."
_TRAILING_RE = re.compile(
    r",\s+(?:according to [^,;]+"
    r"|(?:[\w'’.-]+\s+){1,6}(?:said|says|stated|announced|claimed)"
    r"(?:\s+on\s+\w+|\s+(?:in|at)\s+(?:a|an|the|its)\s+[\w ]{1,40})?)[.!?][\"”’']*$", re.IGNORECASE)
_CLAIMED_BY_RE = re.compile(
    r"^[^;]{0,80}?\b(?:that|which)\s+(?:China|Beijing)\s+claims\b", re.IGNORECASE)
_QUOTED_RE = re.compile(
    r"[\"“][^\"“”]*[\"”]|(?<!\w)['‘][^‘]*?['’](?!\w)")

_SENTENCE_END_RE = re.compile(r"[.!?][\"”’')\]]*\s+(?=[\"“‘'(]?[A-Z0-9])")
_ABBREVIATION_RE = re.compile(
    r"(?:\b(?:Col|Gen|Lt|Sr|Capt|Cmdr|Adm|Maj|Sgt|Mr|Ms|Dr|No|St|Mt|Jr|vs)"
    r"|\b[A-Z])\.$")


def sentences(text):
    """Split on sentence punctuation, keeping ranks and initials together."""
    result, start = [], 0
    for match in _SENTENCE_END_RE.finditer(text):
        if _ABBREVIATION_RE.search(text[start:match.start() + 1]):
            continue
        result.append(text[start:match.end()].strip())
        start = match.end()
    result.append(text[start:].strip())
    return [s for s in result if s]


def _main_clause(text):
    """``text`` without set-off phrases and asides, and with list commas joined."""
    text = _DASH_ASIDE_RE.sub(" ", _SET_OFF_RE.sub(" ", text))
    return _LIST_COMMA_RE.sub(
        lambda m: m.group() if _REPORTING_RE.search(m.group(1)) else m.group(1), text)


def _attributed(sentence, term, quoted):
    if any(a < term.start() and term.end() < b for a, b in quoted):
        return True
    before = _main_clause(sentence[:term.start()])
    breaks = [m.end() for m in _CLAUSE_BREAK_RE.finditer(before)]
    if _REPORTING_RE.search(before, breaks[-1] if breaks else 0):
        return True
    return bool(_CLAIMED_BY_RE.search(sentence[term.end():])
                or _TRAILING_RE.search(sentence))


def unattributed_sentences(summary):
    """The sentences of ``summary`` that fail the rule, verbatim and in order."""
    failed, place_before = [], False
    for sentence in sentences(summary or ""):
        place_here = bool(_PLACE_RE.search(sentence))
        # Without a place of its own, a sentence is read only when it follows one
        # that names a place, and only for "China's territorial waters" and the like.
        terms = _TERM_RE if place_here else _CARRIED_TERM_RE if place_before else None
        place_before = place_here
        if terms is None:
            continue
        quoted = [m.span() for m in _QUOTED_RE.finditer(sentence)]
        if any(not _attributed(sentence, term, quoted)
               for term in terms.finditer(sentence)):
            failed.append(sentence)
    return failed
