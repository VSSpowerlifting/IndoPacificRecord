"""
Desk-scoped relevance screening.

Both screening stages were written for the China Desk: the keyword pre-filter
matches PLA vocabulary (and the US spelling "defense", which a Singapore
release never uses), and the model prompt asks whether a Chinese-language
article covers Chinese military organisations. Applied to Singapore MINDEF
releases they reject by construction — 13 of 14 Singapore records screened by
2026-09-28 were rejected by the model as "not Chinese military", and the 14th
failed the keyword stage.

A `ScreeningProfile` says, per desk, how each stage judges a record:

  * `keyword_prefilter` — True: the shared China keyword lists
    (processing.relevance.passes_keyword_filter). False: the source itself is
    the desk's declared scope, so every record from it goes on to the model
    stage. Nearly every MINDEF release names "MINDEF" or "Minister for
    Defence", so a keyword list there would filter nothing.
  * `build_messages` / `system_prompt` — the model prompt for the desk.
    `system_prompt` is None for the Analyzer's existing system prompt. A desk
    prompt is built on first use from the desk's scope in desks/registry.json,
    so routing and the daily-queue gate never read that file.
  * `build_analysis_messages` / `analysis_system_prompt` — what follows a
    pass. None is the China path, Analyzer.analyze(): translation from
    Chinese, the China summary and the PLA category taxonomy. A desk builder
    is Analyzer.analyze_desk(): one call that summarises the original text and
    sets the model flag, with no translation and no categories. A desk whose
    sources publish in English (Singapore) must never take the China path.
  * `daily_queue` — whether pipeline.py sends the desk's records to the model
    at all. A desk is in the daily queue only when it has both its own
    screening and its own post-pass analysis; any other non-China desk is held
    out, and its records stay `passed_relevance IS NULL` ("awaiting
    screening"). Singapore was held on this ground from 2026-09-29 until its
    analysis path existed (docs/SINGAPORE_SCREENING_REPAIR_2026-09-29.md §6).

  * `build_translation_messages` — optional Vietnam-specific translation.
  * `categories` — a desk's own event or topic vocabulary.

Unregistered desks are held out of Daily and cannot dispatch model calls.
Vietnam ministry families use explicit source profiles.
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Dict, List, Optional, Tuple

from analysis.korea_prompts import (
    RELEVANCE_VERSION as KOREA_RELEVANCE_VERSION,
    ANALYSIS_VERSION as KOREA_ANALYSIS_VERSION,
    relevance_messages as build_korea_relevance_messages,
    analysis_messages as build_korea_analysis_messages,
    system_prompt as build_korea_system_prompt,
)
from core.collection.vietnam_sources import SOURCES as VIETNAM_SOURCES
from core.daily_sources import SOURCES as DAILY_SOURCES

from analysis.prompts import (
    PROMPT_VERSION,
    SINGAPORE_ANALYSIS_PROMPT_VERSION,
    SINGAPORE_RELEVANCE_PROMPT_VERSION,
    build_relevance_messages,
    build_singapore_analysis_messages,
    build_singapore_analysis_system_prompt,
    build_singapore_relevance_messages,
    build_singapore_system_prompt,
)

DEFAULT_DESK = "china"


def _declared_scope(desk_id: str) -> str:
    from core.desk_registry import get_desk_registry
    entry = get_desk_registry().get(desk_id)
    if entry is None or not entry.scope:
        raise LookupError("desks/registry.json declares no scope for %r" % desk_id)
    return entry.scope


@dataclass(frozen=True)
class ScreeningProfile:
    desk_id: str
    keyword_prefilter: bool
    daily_queue: bool
    build_messages: Callable[[str, str], List[dict]]
    prompt_version: str
    build_system_prompt: Optional[Callable[[str], str]] = None
    build_analysis_messages: Optional[Callable[[str, str], List[dict]]] = None
    build_analysis_system_prompt: Optional[Callable[[str], str]] = None
    analysis_prompt_version: Optional[str] = None
    build_translation_messages: Optional[Callable[[str, str], List[dict]]] = None
    build_translation_system_prompt: Optional[Callable[[str], str]] = None
    translation_prompt_version: Optional[str] = None
    source_language: Optional[str] = None
    source_family: Optional[str] = None
    categories: Tuple[str, ...] = ()
    # True: the one analysis call returns candidate claims for
    # processing.claim_grounding instead of a summary, flag and fact IDs.
    claims_contract: bool = False

    @property
    def system_prompt(self) -> Optional[str]:
        if self.build_system_prompt is None:
            return None
        return self.build_system_prompt(_declared_scope(self.desk_id))

    @property
    def analysis_system_prompt(self) -> Optional[str]:
        if self.build_analysis_system_prompt is None:
            return None
        return self.build_analysis_system_prompt(_declared_scope(self.desk_id))

    @property
    def translation_system_prompt(self) -> Optional[str]:
        if self.build_translation_system_prompt is None:
            return None
        return self.build_translation_system_prompt(_declared_scope(self.desk_id))

    @property
    def translates(self) -> bool:
        """True for the China path: a pass is translated from Chinese."""
        return self.build_analysis_messages is None


CHINA_PROFILE = ScreeningProfile(
    desk_id="china",
    keyword_prefilter=True,
    daily_queue=True,
    build_messages=build_relevance_messages,
    prompt_version=PROMPT_VERSION,
)

SINGAPORE_PROFILE = ScreeningProfile(
    desk_id="singapore",
    keyword_prefilter=False,
    daily_queue=True,
    build_messages=build_singapore_relevance_messages,
    prompt_version=SINGAPORE_RELEVANCE_PROMPT_VERSION,
    build_system_prompt=build_singapore_system_prompt,
    build_analysis_messages=build_singapore_analysis_messages,
    build_analysis_system_prompt=build_singapore_analysis_system_prompt,
    analysis_prompt_version=SINGAPORE_ANALYSIS_PROMPT_VERSION,
)


def _vietnam_profile(family: Optional[str]) -> ScreeningProfile:
    from analysis import vietnam_prompts as vn
    return ScreeningProfile(
        desk_id="vietnam",
        keyword_prefilter=False,
        # Vietnam records are processed by core.vietnam_corpus_bridge, which
        # applies the source-use gate before any model call. The shared daily
        # queue never sends them to a model.
        daily_queue=False,
        build_messages=vn.relevance_builder(family),
        prompt_version=vn.prompt_version("relevance", family),
        build_system_prompt=vn.relevance_system_builder(family),
        build_analysis_messages=vn.analysis_builder(family),
        build_analysis_system_prompt=vn.analysis_system_builder(family),
        analysis_prompt_version=vn.prompt_version("analysis", family),
        build_translation_messages=vn.translation_builder(family),
        build_translation_system_prompt=vn.translation_system_builder(family),
        translation_prompt_version=vn.prompt_version("translation", family),
        source_language="vi",
        source_family=family,
        categories=vn.EVENT_TYPES,
    )


VIETNAM_PROFILE = _vietnam_profile(None)
VIETNAM_FAMILY_PROFILES: Dict[str, ScreeningProfile] = {
    slug: _vietnam_profile(slug) for slug in sorted(VIETNAM_SOURCES)
}

# Installed but kept out of paid Daily until source admission and publication
# QA are complete. Model processing can be verified offline and on scratch DBs.
KOREA_PROFILE = ScreeningProfile(
    desk_id="korea",
    keyword_prefilter=False,
    daily_queue=False,
    build_messages=build_korea_relevance_messages,
    prompt_version=KOREA_RELEVANCE_VERSION,
    build_system_prompt=build_korea_system_prompt,
    build_analysis_messages=build_korea_analysis_messages,
    build_analysis_system_prompt=build_korea_system_prompt,
    analysis_prompt_version=KOREA_ANALYSIS_VERSION,
)

def _unsupported(*args):
    raise LookupError("unsupported_desk_processing_profile")


UNSUPPORTED_PROFILE = ScreeningProfile(
    desk_id="unsupported", keyword_prefilter=False, daily_queue=False,
    build_messages=_unsupported, prompt_version="unsupported",
    build_analysis_messages=_unsupported,
)

from analysis.philippines_prompts import (  # explicit English-only contract
    relevance_messages, analysis_messages, system_prompt, CATEGORIES,
)

PHILIPPINES_PROFILE = ScreeningProfile(
    desk_id="philippines", keyword_prefilter=False,
    # Private originals use the shared private intake; never the public
    # articles queue, whose schema contains publisher title/body text.
    daily_queue=False, build_messages=relevance_messages,
    prompt_version="ph-relevance-v1", build_system_prompt=system_prompt,
    build_analysis_messages=analysis_messages,
    build_analysis_system_prompt=system_prompt,
    analysis_prompt_version="ph-analysis-v14", categories=CATEGORIES,
)

from analysis import indonesia_prompts as id_prompts

INDONESIA_PROFILE = ScreeningProfile(
    desk_id="indonesia", keyword_prefilter=False, daily_queue=False,
    build_messages=id_prompts.relevance_messages,
    prompt_version="id-relevance-v1", build_system_prompt=id_prompts.system_prompt,
    build_analysis_messages=id_prompts.analysis_messages,
    build_analysis_system_prompt=id_prompts.system_prompt,
    analysis_prompt_version="id-analysis-v6", source_language="id",
    source_family="id_kemhan_news", categories=id_prompts.CATEGORIES,
)

from analysis import korea_dapa_prompts as dapa_prompts

# DAPA releases: a source-level Korea profile. KOREA_PROFILE (MND, public
# queue) is untouched; DAPA input is only the builder's approved prose scope.
DAPA_PROFILE = ScreeningProfile(
    desk_id="korea", keyword_prefilter=False, daily_queue=False,
    build_messages=dapa_prompts.relevance_messages,
    prompt_version=dapa_prompts.RELEVANCE_VERSION,
    build_system_prompt=dapa_prompts.system_prompt,
    build_analysis_messages=dapa_prompts.analysis_messages,
    build_analysis_system_prompt=dapa_prompts.system_prompt,
    analysis_prompt_version=dapa_prompts.ANALYSIS_VERSION, source_language="ko",
    source_family="kr_policy_dapa_releases", categories=dapa_prompts.CATEGORIES,
)

from analysis import singapore_daily_prompts as sg_daily_prompts

# MINDEF official releases in the shared Daily lane: a source-level Singapore
# profile with the English-original, evidence-bound contract. SINGAPORE_PROFILE
# (the legacy public-queue profile, summary and flag only) is untouched and is
# never applied to this source family.
SINGAPORE_MINDEF_DAILY_PROFILE = ScreeningProfile(
    desk_id="singapore", keyword_prefilter=False, daily_queue=False,
    build_messages=sg_daily_prompts.relevance_messages,
    prompt_version=sg_daily_prompts.RELEVANCE_VERSION,
    build_system_prompt=sg_daily_prompts.system_prompt,
    build_analysis_messages=sg_daily_prompts.claims_analysis_messages,
    build_analysis_system_prompt=sg_daily_prompts.system_prompt,
    analysis_prompt_version=sg_daily_prompts.CLAIMS_ANALYSIS_VERSION, source_language="en",
    source_family="sg_mindef_releases", categories=sg_daily_prompts.CATEGORIES,
    claims_contract=True,
)

from analysis import japan_jcg_prompts as jcg_prompts

# Japan Coast Guard English releases in the shared Daily lane. The Japan desk
# has no desk-level profile: this source family is its only screened input.
JAPAN_JCG_DAILY_PROFILE = ScreeningProfile(
    desk_id="japan", keyword_prefilter=False, daily_queue=False,
    build_messages=jcg_prompts.relevance_messages,
    prompt_version=jcg_prompts.RELEVANCE_VERSION,
    build_system_prompt=jcg_prompts.system_prompt,
    build_analysis_messages=jcg_prompts.claims_analysis_messages,
    build_analysis_system_prompt=jcg_prompts.system_prompt,
    analysis_prompt_version=jcg_prompts.CLAIMS_ANALYSIS_VERSION, source_language="en",
    source_family="jp_jcg_press_en", categories=jcg_prompts.CATEGORIES,
    claims_contract=True,
)

from analysis import uscc_daily_prompts as uscc_prompts

# USCC institutional press releases in the shared Daily lane (switched off). The
# U.S. desk has no desk-level profile: this family is its only screened input.
US_USCC_DAILY_PROFILE = ScreeningProfile(
    desk_id="us-indopacific", keyword_prefilter=False, daily_queue=False,
    build_messages=uscc_prompts.relevance_messages,
    prompt_version=uscc_prompts.RELEVANCE_VERSION,
    build_system_prompt=uscc_prompts.system_prompt,
    build_analysis_messages=uscc_prompts.claims_analysis_messages,
    build_analysis_system_prompt=uscc_prompts.system_prompt,
    analysis_prompt_version=uscc_prompts.CLAIMS_ANALYSIS_VERSION, source_language="en",
    source_family="us_uscc_press_en", categories=uscc_prompts.CATEGORIES,
    claims_contract=True,
)

_PROFILES: Dict[str, ScreeningProfile] = {
    "china": CHINA_PROFILE,
    "singapore": SINGAPORE_PROFILE,
    # Desk-level Vietnam profile: no family, so its builders refuse. Records
    # reach the Vietnam bridge by source family, never the shared daily queue.
    "korea": KOREA_PROFILE,
    "philippines": PHILIPPINES_PROFILE,
    "indonesia": INDONESIA_PROFILE,
}

# Source-level profiles for sources without a desk manifest.
_SOURCE_PROFILES: Dict[str, ScreeningProfile] = dict(VIETNAM_FAMILY_PROFILES)
# Shared private-source Daily families take their desk's own profile, by their
# source definition. A family without a definition never inherits one.
_FAMILY_PROFILES = {p.source_family: p for p in (JAPAN_JCG_DAILY_PROFILE,
                                                          US_USCC_DAILY_PROFILE)}
for _s in DAILY_SOURCES.values():
    # A family on a desk without a desk-level profile must bring its own.
    _SOURCE_PROFILES[_s.family] = _FAMILY_PROFILES.get(_s.family) or _PROFILES[_s.desk_id]
_SOURCE_PROFILES[DAPA_PROFILE.source_family] = DAPA_PROFILE
# The loop above would hand a Singapore family the legacy daily-queue profile.
_SOURCE_PROFILES[SINGAPORE_MINDEF_DAILY_PROFILE.source_family] = SINGAPORE_MINDEF_DAILY_PROFILE
# Government Office is explicitly bibliographic-only. Neither the common
# public queue nor the ministry bridge may turn a subject line into analysis.
_SOURCE_PROFILES["vn_vpcp_official_documents_vi"] = ScreeningProfile(
    desk_id="vietnam", keyword_prefilter=False, daily_queue=False,
    build_messages=_unsupported, build_analysis_messages=_unsupported,
    prompt_version="vpcp-metadata-only-v1", source_language="vi",
    source_family="vn_vpcp_official_documents_vi")

# A non-China desk in the daily queue without its own analysis would have its
# passes translated "from Chinese" and tagged with the PLA taxonomy.
for _p in list(_PROFILES.values()) + list(_SOURCE_PROFILES.values()):
    if _p.daily_queue and _p is not CHINA_PROFILE and _p.translates:
        raise AssertionError(
            "%s is in the daily queue without its own analysis" % _p.desk_id)
    if _p is not CHINA_PROFILE and _p.translates:
        raise AssertionError(
            "%s would take the China translation path" % _p.desk_id)


def profile_for_desk(desk_id: Optional[str]) -> ScreeningProfile:
    """Explicit registered desks only; missing/unknown desks fail closed."""
    return _PROFILES.get(desk_id, UNSUPPORTED_PROFILE)


@lru_cache(maxsize=1)
def _desk_by_source() -> Dict[str, str]:
    from core.manifests import load_all_desks
    return {src.slug: desk_id
            for desk_id, desk in load_all_desks().items()
            for src in desk.sources}


def desk_for_source(source_slug: Optional[str]) -> Optional[str]:
    """The desk a source belongs to, from desks/*/manifest.json."""
    if not source_slug:
        return None
    if source_slug in _SOURCE_PROFILES:
        return _SOURCE_PROFILES[source_slug].desk_id
    return _desk_by_source().get(source_slug)


def profile_for_source(source_slug: Optional[str]) -> ScreeningProfile:
    if source_slug in _SOURCE_PROFILES:
        return _SOURCE_PROFILES[source_slug]
    return profile_for_desk(desk_for_source(source_slug))


def private_document_profile():
    """Only the private, source-use-gated bridge selects this profile."""
    from analysis import vietnam_prompts as vn_prompts
    return ScreeningProfile(
        desk_id="vietnam", keyword_prefilter=False, daily_queue=False,
        build_messages=vn_prompts.relevance_builder("vn_vpcp_official_documents_vi"),
        build_system_prompt=vn_prompts.relevance_system_builder("vn_vpcp_official_documents_vi"),
        build_analysis_messages=vn_prompts.analysis_builder("vn_vpcp_official_documents_vi"),
        build_analysis_system_prompt=vn_prompts.analysis_system_builder("vn_vpcp_official_documents_vi"),
        categories=vn_prompts.EVENT_TYPES, prompt_version="vn-vpcp-relevance-v1",
        analysis_prompt_version="vn-vpcp-document-analysis-v5",source_language="vi",
        source_family="vn_vpcp_official_documents_vi")
