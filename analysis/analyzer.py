"""
LLM analysis engine for PLA Watch.

Runs four tasks per article using the Anthropic Messages API:
  1. Relevance scoring (Chinese text → 0.0–1.0 score)
  2. Translation     (Chinese text → English title + body)
  3. Analytic summary (English text → 2–3 sentence CFR-voice summary)
  4. Categories + significance flag (English text → taxonomy tags + flag)

Steps 3 and 4 run in parallel after translation completes.

Token budgets and temperatures per task:
  Relevance:   max_tokens=500,  temperature=0.0  (deterministic classification)
  Translation: TRANSLATION_MAX_TOKENS (32K default), temperature=0.3, streamed
  Summary:     max_tokens=1000, temperature=0.3  (analytic writing, slight variation)
  Categories:  max_tokens=500,  temperature=0.0  (deterministic classification)
"""

import json
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from functools import wraps
from typing import Optional

import anthropic

from analysis.attribution import unattributed_sentences
from analysis.prompts import (
    PROMPT_VERSION,
    RELEVANCE_SCHEMA,
    SYSTEM_PROMPT,
    VALID_CATEGORIES,
    build_category_messages,
    build_relevance_messages,
    build_summary_attribution_retry_messages,
    build_summary_messages,
    build_translation_messages,
)
from analysis.usage import (
    TASK_CATEGORIZATION,
    TASK_RELEVANCE,
    TASK_SUMMARY,
    TASK_TRANSLATION,
    UsageLedger,
)
from config import (
    ANALYSIS_MODEL,
    TRANSLATION_MODEL,
    SUMMARY_MODEL,
    CATEGORIZATION_MODEL,
    FALLBACK_MODEL,
    MODEL_FIDELITY_CANDIDATE_ENABLED,
    ANTHROPIC_API_KEY,
    RELEVANCE_MODEL,
    RELEVANCE_THRESHOLD,
    RELEVANCE_TOOL_OUTPUT_ENABLED,
    TRANSLATION_MAX_TOKENS,
)

logger = logging.getLogger(__name__)



# Output ceiling for the claim-grounded reading (processing.claim_grounding).
# processing.daily_intake reserves cost with the same value.
CLAIMS_MAX_TOKENS = 3500

class AnalysisError(Exception):
    """Raised when an API call fails or returns unparseable output."""


class FatalAPIError(AnalysisError):
    """
    Raised when a call fails for an *account-level* reason that retrying cannot
    fix: spend limit reached, credit exhausted, or bad/revoked credentials.

    Distinguished from AnalysisError because the correct response is opposite.
    A normal AnalysisError is per-article — skip it and continue the queue. An
    account-level failure applies to every remaining call, so continuing just
    burns the queue against a wall. On 2026-07-31 the spend limit was reached
    mid-run and the pipeline made 40 further doomed calls, and the translation
    backfill made 60, because nothing distinguished the two cases
    (DECISION_LOG 2026-07-31). Callers should abort the run on this.
    """


class InvalidModelResponse(AnalysisError):
    """
    The API accepted the request and returned a response, but its content is
    unusable: malformed or semantically invalid JSON/tool output, a refusal,
    truncation or empty content. Per-article, and proof the account is NOT
    blocked: a returned response is the opposite of credit exhaustion.

    Kept a subclass so every existing `except AnalysisError` still catches it.
    The daily pipeline uses the distinction only to avoid labelling an
    article-level bad response as a billing/API outage (run 43103361840,
    2026-11-11: one HTTP 200 with malformed relevance JSON wrote the billing
    marker and stopped render and deploy).
    """


class AttributionHold(InvalidModelResponse):
    """A summary still states a territorial claim as fact after its one retry.

    Not sent to the fallback model: that would pay for two more summaries.
    """


#: Values of `Analyzer.last_relevance_failure` after analyze()/analyze_desk()
#: returns None. Anything else (or None) is treated as a possible outage.
RELEVANCE_FAILURE_INVALID_RESPONSE = "invalid_response"
RELEVANCE_FAILURE_API_ERROR = "api_error"


# Substrings identifying account-level failures in an API error message.
# Matched case-insensitively against the message body.
_FATAL_MESSAGE_MARKERS = (
    "reached your specified api usage limits",
    "credit balance is too low",
    "billing",
    "quota",
)

# Status codes that are always account-level, never per-article.
_FATAL_STATUS_CODES = frozenset({401, 402, 403})


def _classify_status_error(exc: "anthropic.APIStatusError") -> AnalysisError:
    """
    Map an APIStatusError to FatalAPIError (abort the run) or AnalysisError
    (skip this article). Keeps the message format identical either way so
    existing log-scraping and the billing-marker check still behave the same.
    """
    message = str(getattr(exc, "message", "") or exc)
    detail = f"API status error ({exc.status_code}): {message}"

    if exc.status_code in _FATAL_STATUS_CODES:
        return FatalAPIError(detail)
    lowered = message.lower()
    if any(marker in lowered for marker in _FATAL_MESSAGE_MARKERS):
        return FatalAPIError(detail)
    return AnalysisError(detail)


def _relevance_failure_kind(exc: Exception) -> str:
    """Why relevance returned no score: a bad returned response, or not."""
    if isinstance(exc, InvalidModelResponse):
        return RELEVANCE_FAILURE_INVALID_RESPONSE
    return RELEVANCE_FAILURE_API_ERROR


#: The one model whose request shape differs, matched exactly: it has no dated
#: snapshot or alias (platform.claude.com/docs/en/models/haiku-5-5/migration-guide).
#: Opt-in only, through the ANALYSIS_MODEL / RELEVANCE_MODEL overrides.
HAIKU_5_5 = "claude-haiku-5-5"

# Compared as a plain string: the installed SDK's stop_reason Literal does not
# list it, but the API documents it.
_CONTEXT_EXCEEDED_STOP = "model_context_window_exceeded"


def _request_settings(model: str, temperature: float) -> dict:
    """
    Sampling/reasoning fields for one request.

    Every other model keeps the historical `temperature`, so its request is
    byte-for-byte what it was. Haiku 5.5 rejects temperature/top_p/top_k with a
    400; it gets no sampling field and instead thinking off at high effort
    (disabled thinking is accepted at low/medium/high). Both travel in
    `extra_body` so every SDK that requirements.txt permits can send them.
    """
    if model == HAIKU_5_5:
        return {"extra_body": {"thinking": {"type": "disabled"},
                               "output_config": {"effort": "high"}}}
    return {"temperature": temperature}


def _stop_rejection(stop_reason, model: str) -> Optional[str]:
    """
    The error for a stop that voids the response whatever it contains, or
    None. Truncation is checked separately by each wrapper, which keeps its
    existing message.
    """
    if stop_reason == "refusal":
        return f"Model declined the request (stop_reason=refusal, model={model})"
    if stop_reason == _CONTEXT_EXCEEDED_STOP:
        return (f"Prompt exceeded the context window "
                f"(stop_reason={_CONTEXT_EXCEEDED_STOP}, model={model})")
    return None


def _response_text(content) -> str:
    """
    Every text block of a response, joined in order. Thinking and tool_use
    blocks never count as the answer. A block with no `type` but a str `text`
    is accepted for the synthetic doubles the tests have always used.
    """
    parts = []
    for block in content or ():
        kind = getattr(block, "type", None)
        text = getattr(block, "text", None)
        if isinstance(text, str) and kind in ("text", None):
            parts.append(text)
    return "".join(parts)


# Per invocation, including concurrent summary/category workers. Never keep the
# current model on the shared Analyzer instance: a fallback in one worker must
# not change the other worker's model or usage attribution.
_ACTIVE_TASK_MODEL = ContextVar("ipr_task_model", default=None)
_RECORD_MODELS = ContextVar("ipr_record_models", default=None)
_LAST_RELEVANCE_FAILURE = ContextVar("ipr_last_relevance_failure", default=None)


def task_route(task):
    """Retry one rejected task on the configured fallback, never the account.

    Existing JSON repair stays inside the task. A failed fallback propagates to
    the existing partial-result/queue hold; no second article pipeline exists.
    """
    def decorate(operation):
        @wraps(operation)
        def routed(self, *args, **kwargs):
            primary = self.task_model(task)
            models = [primary]
            if FALLBACK_MODEL and FALLBACK_MODEL != primary:
                models.append(FALLBACK_MODEL)
            for index, model in enumerate(models):
                token = _ACTIVE_TASK_MODEL.set((task, model))
                try:
                    return operation(self, *args, **kwargs)
                except (FatalAPIError, AttributionHold):
                    raise
                except AnalysisError:
                    if index == len(models) - 1:
                        raise
                    logger.warning("Rejected %s output/request on %s; trying %s",
                                   task, model, models[index + 1])
                finally:
                    _ACTIVE_TASK_MODEL.reset(token)
        return routed
    return decorate


def record_models(operation):
    """Keep legacy single-model provenance, identify mixed dispatched models.

    The ledger remains the task-level accounting source. The existing model_id
    TEXT field needs no schema migration; it must not claim Sonnet-only output
    when an override or fallback actually ran. Relevance has its own telemetry.
    """
    @wraps(operation)
    def recorded(self, *args, **kwargs):
        if _RECORD_MODELS.get() is not None:
            return operation(self, *args, **kwargs)
        used = set()
        token = _RECORD_MODELS.set(used)
        try:
            result = operation(self, *args, **kwargs)
            analysis_models = {(t, m) for t, m in used if t != TASK_RELEVANCE}
            if result is not None and analysis_models:
                models = {m for _, m in analysis_models}
                result["model_id"] = (next(iter(models)) if len(models) == 1 else
                                      ";".join(t + "=" + m for t, m in sorted(analysis_models)))
            return result
        finally:
            _RECORD_MODELS.reset(token)
    return recorded


DAPA_FAMILY = "kr_policy_dapa_releases"
SG_MINDEF_FAMILY = "sg_mindef_releases"
JP_JCG_FAMILY = "jp_jcg_press_en"
US_USCC_FAMILY = "us_uscc_press_en"


def _fact_only(profile) -> bool:
    """Private-original, two-fact English-only contracts (Kemhan, DAPA)."""
    return (profile.desk_id == "indonesia"
            or getattr(profile, "source_family", None) == DAPA_FAMILY)


def _evidence_bound(profile) -> bool:
    """Private-original profiles whose facts cite evidence IDs resolved here."""
    return (profile.desk_id in ("philippines", "indonesia") or _fact_only(profile)
            or getattr(profile, "source_family", None) in (SG_MINDEF_FAMILY, JP_JCG_FAMILY,
                                                                US_USCC_FAMILY))


class Analyzer:
    """
    Runs all four LLM analysis tasks.

    Thread-safe: the Anthropic client uses per-request HTTP connections.
    Multiple threads in ThreadPoolExecutor can safely call _call() concurrently.
    """

    def __init__(self) -> None:
        if not ANTHROPIC_API_KEY:
            raise ValueError(
                "ANTHROPIC_API_KEY is not set. Add it to .env or export it."
            )
        self._client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        self._usage = UsageLedger()

    @property
    def last_relevance_failure(self):
        """Per-task failure kind; parallel article workers must not overwrite peers."""
        return _LAST_RELEVANCE_FAILURE.get()

    @last_relevance_failure.setter
    def last_relevance_failure(self, value):
        _LAST_RELEVANCE_FAILURE.set(value)

    def task_model(self, task: str) -> str:
        active = _ACTIVE_TASK_MODEL.get()
        if active is not None and active[0] == task:
            return active[1]
        return {TASK_RELEVANCE: RELEVANCE_MODEL,
                TASK_TRANSLATION: TRANSLATION_MODEL or ANALYSIS_MODEL,
                TASK_SUMMARY: SUMMARY_MODEL or ANALYSIS_MODEL,
                TASK_CATEGORIZATION: CATEGORIZATION_MODEL or ANALYSIS_MODEL,
                }.get(task, ANALYSIS_MODEL)

    def _note_model(self, task, model):
        used = _RECORD_MODELS.get()
        if used is not None:
            used.add((task, model))

    @property
    def _china_prompt_version(self):
        if MODEL_FIDELITY_CANDIDATE_ENABLED:
            from analysis.fidelity import PROMPT_VERSION as candidate_version
            return candidate_version
        return PROMPT_VERSION

    def _check_fidelity(self, task, source, output, *, translation=False):
        if not MODEL_FIDELITY_CANDIDATE_ENABLED:
            return
        from analysis.fidelity import check
        reason = check(source, output, translation=translation)
        if reason:
            self.usage.mark_failed(task, self.task_model(task))
            raise AnalysisError("Source fidelity rejected: " + reason)

    @property
    def usage(self) -> UsageLedger:
        """
        Run-level usage counters (analysis/usage.py). Observability only.

        Created lazily as well as in __init__: tests build an Analyzer with
        `Analyzer.__new__` and set only `_client`, and recording must not turn
        those into AttributeErrors.
        """
        ledger = self.__dict__.get("_usage")
        if ledger is None:
            ledger = self.__dict__["_usage"] = UsageLedger()
        return ledger

    # ── Core API call ─────────────────────────────────────────────────────────

    # The system prompt is identical across all four tasks and sent on every
    # API call — up to 4 times per article, 100+ times per daily run at full
    # scale.  Marking it ephemeral tells Anthropic to cache the compiled KV
    # state for 5 minutes, cutting cached-token cost by ~90% on subsequent
    # calls within that window.
    _SYSTEM_WITH_CACHE: list[dict] = [
        {
            "type": "text",
            "text": SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"},
        }
    ]

    def _call(
        self,
        messages: list[dict],
        max_tokens: int,
        temperature: float,
        model: Optional[str] = None,
        stream: bool = False,
        system: Optional[list] = None,
        *,
        task: str,
    ) -> str:
        """
        Single API call. Returns raw text. Raises AnalysisError on failure.

        `stream=True` is required for large `max_tokens` — the SDK raises on
        non-streaming requests it estimates will exceed the HTTP timeout.

        A response that stops at the token ceiling raises AnalysisError naming
        the truncation. Before 2026-07-30 this fell through to `_parse_json`,
        which reported a generic parse failure and hid a systematic length
        limit for months (DECISION_LOG 2026-07-30).

        `task` is the usage-telemetry label (analysis/usage.py). It only names
        the ledger row; it changes nothing about the request.
        """
        used_model = model or self.task_model(task)
        self._note_model(task, used_model)
        kwargs = dict(
            model=used_model,
            system=system if system is not None else self._SYSTEM_WITH_CACHE,
            messages=messages,
            max_tokens=max_tokens,
            **_request_settings(used_model, temperature),
        )
        try:
            if stream:
                with self._client.messages.stream(**kwargs) as s:
                    response = s.get_final_message()
            else:
                response = self._client.messages.create(**kwargs)
        except anthropic.APIStatusError as exc:
            self.usage.record_failure(task, used_model)
            raise _classify_status_error(exc) from exc
        except anthropic.APIConnectionError as exc:
            self.usage.record_failure(task, used_model)
            raise AnalysisError(f"API connection error: {exc}") from exc
        except Exception:
            self.usage.record_failure(task, used_model)
            raise

        usage = getattr(response, "usage", None)
        if usage:
            logger.debug(
                "  [%s] tokens in=%d out=%d cache_read=%d cache_write=%d",
                used_model,
                getattr(usage, "input_tokens", 0),
                getattr(usage, "output_tokens", 0),
                getattr(usage, "cache_read_input_tokens", 0),
                getattr(usage, "cache_creation_input_tokens", 0),
            )

        stopped = _stop_rejection(response.stop_reason, used_model)
        truncated = response.stop_reason == "max_tokens"
        text = _response_text(response.content)
        empty = not text.strip()
        # The response exists, so its reported tokens are real spend even when
        # the output is then rejected below. Recorded once, before any raise.
        self.usage.record_response(task, used_model, usage,
                                   failed=bool(stopped) or truncated or empty)

        if stopped:
            raise InvalidModelResponse(stopped)
        if truncated:
            raise InvalidModelResponse(
                f"Response truncated at the {max_tokens}-token ceiling "
                f"(stop_reason=max_tokens, model={used_model}). The output is "
                f"incomplete, not malformed — raise the ceiling rather than "
                f"loosening the parser."
            )
        if empty:
            raise InvalidModelResponse(
                f"Empty response content (stop_reason={response.stop_reason})"
            )
        return text

    # The translation is the one task whose output contains long free prose, and
    # prose is exactly where hand-rolled JSON breaks: the prompt asks the model
    # to preserve quoted rhetorical language ("决不"), and an unescaped inner
    # quote terminates the JSON string early. Tool inputs are serialized and
    # escaped by the API, so the whole class of failure disappears. Sonnet 4.6
    # supports tool use (it does NOT support the `output_config.format`
    # structured-outputs path — that would require a different model).
    # A private, opt-in path for relevance. The daily pipeline still uses the
    # legacy raw-JSON response until the owner explicitly enables it.
    # Haiku's forced tool input is parsed by the SDK, not by _parse_json.
    _RELEVANCE_TOOL: dict = {
        "name": "emit_relevance",
        "description": "Return a Chinese military/security relevance score and concise reason.",
        "input_schema": {**RELEVANCE_SCHEMA, "additionalProperties": False},
    }

    # A desk that declares its own source language (Vietnam) is not scored as
    # "Chinese military"; China and Singapore keep the tool above.
    _DESK_RELEVANCE_TOOL: dict = {
        "name": "emit_relevance",
        "description": "Return the relevance score for the desk's stated focus and a concise reason.",
        "input_schema": {**RELEVANCE_SCHEMA, "additionalProperties": False},
    }

    # Recover malformed raw-JSON summaries through the existing forced-tool
    # API, which escapes quotation marks rather than returning raw JSON.
    _SUMMARY_TOOL: dict = {
        "name": "emit_summary",
        "description": "Return the source-grounded English article summary.",
        "input_schema": {
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
            "additionalProperties": False,
        },
    }

    _TRANSLATION_TOOL: dict = {
        "name": "emit_translation",
        "description": "Return the English translation of the article's title and body.",
        "input_schema": {
            "type": "object",
            "properties": {
                "title_en": {
                    "type": "string",
                    "description": "English translation of the headline.",
                },
                "body_en": {
                    "type": "string",
                    "description": (
                        "English translation of the complete article body, "
                        "preserving the original paragraph breaks."
                    ),
                },
            },
            "required": ["title_en", "body_en"],
        },
    }

    def _call_tool(
        self,
        messages: list[dict],
        tool: dict,
        max_tokens: int,
        temperature: float,
        *,
        task: str,
        model: Optional[str] = None,
        system: Optional[list] = None,
    ) -> dict:
        """
        Forced-tool call. Returns the tool input already parsed by the SDK.

        Streams, because the callers that need a tool are the ones producing
        long output. Raises AnalysisError on a refusal, context-window or
        truncation stop, or a missing tool block.
        `task` is the usage-telemetry label; see `_call`. Model/system default
        to the historical translation settings, unchanged for existing callers.
        """
        used_model = model or self.task_model(task)
        self._note_model(task, used_model)
        try:
            with self._client.messages.stream(
                model=used_model,
                system=system if system is not None else self._SYSTEM_WITH_CACHE,
                messages=messages,
                max_tokens=max_tokens,
                **_request_settings(used_model, temperature),
                tools=[tool],
                tool_choice={"type": "tool", "name": tool["name"]},
            ) as s:
                response = s.get_final_message()
        except anthropic.APIStatusError as exc:
            self.usage.record_failure(task, used_model)
            raise _classify_status_error(exc) from exc
        except anthropic.APIConnectionError as exc:
            self.usage.record_failure(task, used_model)
            raise AnalysisError(f"API connection error: {exc}") from exc
        except Exception:
            self.usage.record_failure(task, used_model)
            raise

        tool_block = next(
            (b for b in response.content
             if b.type == "tool_use" and b.name == tool["name"]),
            None,
        )
        stopped = _stop_rejection(response.stop_reason, used_model)
        truncated = response.stop_reason == "max_tokens"
        # Reported tokens are real spend even if the output is rejected below.
        self.usage.record_response(
            task, used_model, getattr(response, "usage", None),
            failed=bool(stopped) or truncated or tool_block is None)

        if stopped:
            raise InvalidModelResponse(stopped)
        if truncated:
            raise InvalidModelResponse(
                f"Response truncated at the {max_tokens}-token ceiling "
                f"(stop_reason=max_tokens). Output is incomplete — raise the ceiling."
            )
        if tool_block is not None:
            if not isinstance(tool_block.input, dict):
                self.usage.mark_failed(task, used_model)
                raise InvalidModelResponse(
                    f"Invalid `{tool['name']}` tool input type"
                )
            return dict(tool_block.input)
        raise InvalidModelResponse(
            f"Model returned no `{tool['name']}` tool call "
            f"(stop_reason={response.stop_reason})"
        )

    @staticmethod
    def _parse_json(raw: str) -> dict:
        """
        Parse JSON from LLM output.

        Belt-and-suspenders approach:
          1. Strip any leading ```json/``` fence and trailing ``` fence via
             regex — handles the common case where the model wraps its output.
          2. Fallback: locate the outermost { ... } in the raw string in case
             the fence was non-standard or there was unexpected surrounding text.
        """
        cleaned = raw.strip()
        # Remove leading fence: optional whitespace, ```, optional "json", newline
        cleaned = re.sub(r"^\s*```(?:json)?\s*\n?", "", cleaned)
        # Remove trailing fence: optional newline, ```, optional whitespace
        cleaned = re.sub(r"\n?\s*```\s*$", "", cleaned).strip()

        # Fallback: if what remains still doesn't look like JSON, extract braces
        if not cleaned.startswith("{"):
            start = raw.find("{")
            end   = raw.rfind("}")
            if start != -1 and end > start:
                cleaned = raw[start : end + 1]

        try:
            return json.loads(cleaned, strict=False)
        except json.JSONDecodeError as exc:
            # Resolved 2026-07-30. The prior note here identified real drift
            # but conflated two independent failures, and only one was drift:
            #
            #   1. Truncation (the dominant cause, ~2/3 of losses).
            #      `translate()` was capped at max_tokens=4000, so long
            #      articles were cut mid-JSON and arrived here as fragments —
            #      deterministic above 5000 Chinese chars, not intermittent.
            #      Fixed by raising the ceiling and detecting
            #      stop_reason=max_tokens before parsing.
            #   2. Unescaped inner quotes (genuine drift). The translation
            #      prompt asks the model to preserve quoted rhetorical
            #      language, and a literal `"` inside a JSON string value
            #      terminates it early. The old note's prescription — forced
            #      tool use — was correct for this, and `translate()` now
            #      uses it. (Its other suggestion, `output_config.format`
            #      structured outputs, is not available on Sonnet 4.6.)
            #
            # This parser now only serves the three short-output tasks
            # (relevance, summary, categories), whose outputs are brief and
            # rarely carry embedded quotes.
            # Never include raw model output in exceptions. The exception is
            # logged by callers in GitHub Actions; malformed model text may
            # contain a translated article, prompts, or other content that
            # must not be copied into operational logs. Location and length
            # are enough for diagnostics without leaking the response.
            raise InvalidModelResponse(
                "JSON parse failed (invalid model response; "
                f"line={exc.lineno}, column={exc.colno}, "
                f"response_chars={len(raw)})"
            ) from exc

    def _parse_task_json(self, raw: str, task: str, model: str) -> dict:
        """
        `_parse_json`, plus usage telemetry: output the API returned but that
        does not parse is a failed call whose tokens were still spent.
        """
        try:
            return self._parse_json(raw)
        except AnalysisError:
            self.usage.mark_failed(task, model)
            raise

    # ── Individual task methods ───────────────────────────────────────────────

    @task_route(TASK_RELEVANCE)
    def score_relevance(
        self, title: str, body: str, profile=None,
    ) -> tuple[float, str]:
        """
        Returns (score, reasoning).
        Score is clamped to [0.0, 1.0] as a safeguard against out-of-range values.
        Uses RELEVANCE_MODEL (Haiku) — cheaper first-pass binary classifier.

        `profile` is a processing.screening.ScreeningProfile. None, or the China
        profile, sends exactly the China prompt and system prompt as always; a
        desk profile sends that desk's prompt and its own system prompt.
        """
        if profile is None:
            messages, system = build_relevance_messages(title, body), None
        else:
            messages = profile.build_messages(title, body)
            desk_system = profile.system_prompt
            system = (None if desk_system is None else
                      [{"type": "text", "text": desk_system,
                        "cache_control": {"type": "ephemeral"}}])
        if RELEVANCE_TOOL_OUTPUT_ENABLED:
            tool = (self._DESK_RELEVANCE_TOOL
                    if getattr(profile, "source_language", None)
                    else self._RELEVANCE_TOOL)
            if getattr(profile, "desk_id", None) == "philippines":
                tool = {**tool, "description": "Return a Philippine defense and national-security relevance score and source-grounded reason."}
            data = self._call_tool(
                messages, tool, max_tokens=500,
                temperature=0.0, task=TASK_RELEVANCE,
                model=self.task_model(TASK_RELEVANCE), system=system,
            )
            score = data.get("score")
            reason = data.get("reasoning")
            if (isinstance(score, bool)
                    or not isinstance(score, (int, float))
                    or not 0.0 <= score <= 1.0 or not math.isfinite(score)
                    or not isinstance(reason, str) or not reason.strip()):
                # A response can consume tokens yet fail local validation.
                # Do not log the payload or write an invented score.
                self.usage.mark_failed(TASK_RELEVANCE, self.task_model(TASK_RELEVANCE))
                raise InvalidModelResponse("Invalid relevance tool values (score/reasoning)")
            self._check_fidelity(TASK_RELEVANCE, title + "\n" + body, reason)
            return float(score), reason
        raw = self._call(messages, max_tokens=500, temperature=0.0,
                         model=self.task_model(TASK_RELEVANCE), system=system,
                         task=TASK_RELEVANCE)
        data = self._parse_task_json(raw, TASK_RELEVANCE, self.task_model(TASK_RELEVANCE))
        # Valid JSON is not necessarily a valid relevance judgment. Under the
        # historical path, a missing/string score raised an uncaught Python
        # error AFTER the usage ledger marked this paid response successful;
        # bool scores silently became 0/1 and NaN could be clamped to 1.
        # Treat a malformed semantic response as a failed *spent* model call.
        score = data.get("score") if isinstance(data, dict) else None
        reason = data.get("reasoning") if isinstance(data, dict) else None
        if (isinstance(score, bool)
                or not isinstance(score, (int, float))
                or (isinstance(score, float) and not math.isfinite(score))
                or not isinstance(reason, str) or not reason.strip()):
            self.usage.mark_failed(TASK_RELEVANCE, self.task_model(TASK_RELEVANCE))
            raise InvalidModelResponse("Invalid relevance JSON values (score/reasoning)")
        # Keep legacy clamping for valid numerical out-of-range scores. Unlike
        # the optional forced-tool path, this is not a new strict-range rule.
        score = float(max(0.0, min(1.0, score)))
        self._check_fidelity(TASK_RELEVANCE, title + "\n" + body, reason)
        return score, reason

    def translate(self, title: str, body: str) -> tuple[str, str]:
        """
        Returns (title_en, body_en).

        Streams: TRANSLATION_MAX_TOKENS is far above the ~16K non-streaming
        threshold, and this is the only call that renders a full article body.
        """
        builder = build_translation_messages
        if MODEL_FIDELITY_CANDIDATE_ENABLED:
            from analysis.fidelity import build_translation_messages as builder
        return self._translate_with(builder(title, body), source=title + "\n" + body)

    @task_route(TASK_TRANSLATION)
    def _translate_with(
        self, messages: list[dict], system: Optional[list] = None,
        *, source: str,
    ) -> tuple[str, str]:
        """The shared translation call; `system` None is the China default."""
        data = self._call_tool(
            messages,
            self._TRANSLATION_TOOL,
            max_tokens=TRANSLATION_MAX_TOKENS,
            temperature=0.3,
            task=TASK_TRANSLATION,
            model=self.task_model(TASK_TRANSLATION),
            system=system,
        )
        # A forced tool call guarantees a structured *container*, not that each
        # value respects the advertised string schema. str(None) -> "None"
        # and whitespace-only text must not be stored as an English translation.
        # Preserve valid text byte-for-byte; stripping is only for validation.
        title_en, body_en = data.get("title_en"), data.get("body_en")
        if (
            not isinstance(title_en, str)
            or not isinstance(body_en, str)
            or not title_en.strip()
            or not body_en.strip()
        ):
            # The API responded and charged tokens. Reclassify this one
            # translation response as failed; pipeline retry/pause policy stays
            # entirely unchanged.
            self.usage.mark_failed(TASK_TRANSLATION, self.task_model(TASK_TRANSLATION))
            raise AnalysisError(
                "Translation tool returned an empty title_en or body_en"
            )
        self._check_fidelity(TASK_TRANSLATION, source, title_en + "\n" + body_en,
                             translation=True)
        return title_en, body_en

    def translate_title(self, title: str) -> str:
        """Translate the exact headline alone; never call full analysis here."""
        from core.title_translation import SYSTEM, TOOL, MAX_TOKENS, valid_english
        data = self._call_tool(
            [{"role": "user", "content": json.dumps({"headline": title}, ensure_ascii=False)}],
            TOOL, max_tokens=MAX_TOKENS, temperature=0.0,
            system=[{"type": "text", "text": SYSTEM}], task="title_translation")
        value = data.get("title_en")
        if (set(data) != {"title_en"} or not valid_english(value)
                or "\n" in value or "\r" in value):
            self.usage.mark_failed("title_translation", ANALYSIS_MODEL)
            raise AnalysisError("Invalid title-only translation response")
        return value

    @task_route(TASK_SUMMARY)
    def summarize(self, title_en: str, body_en: str) -> str:
        builder = build_summary_messages
        if MODEL_FIDELITY_CANDIDATE_ENABLED:
            from analysis.fidelity import build_summary_messages as builder
        messages = builder(title_en, body_en)
        source = title_en + "\n" + body_en
        summary = self._summary_once(messages, source)
        failed = unattributed_sentences(summary)
        if failed:
            # One more summary request before holding: a hold discards the
            # paid translation and the article is analyzed again from the start.
            self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
            logger.warning("Summary states a territorial claim without attribution "
                           "(%d sentence(s)); asking once more", len(failed))
            try:
                summary = self._summary_once(build_summary_attribution_retry_messages(
                    messages, summary, failed), source, retry=True)
            except InvalidModelResponse as exc:
                # An outage is not a verdict and keeps its ordinary route.
                raise AttributionHold("Summary states a territorial claim without "
                                      "attribution, and the retry was unusable") from exc
            if unattributed_sentences(summary):
                self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                raise AttributionHold(
                    "Summary states a territorial claim without attribution")
        return summary

    def _summary_once(self, messages: list[dict], source: str, retry: bool = False) -> str:
        """One summary request, with its JSON repair and source checks.

        On the attribution retry a reply that is not an object is unusable text.
        """
        raw = self._call(messages, max_tokens=1000, temperature=0.3,
                         task=TASK_SUMMARY, model=self.task_model(TASK_SUMMARY))
        try:
            data = self._parse_task_json(raw, TASK_SUMMARY, self.task_model(TASK_SUMMARY))
        except AnalysisError as exc:
            if ("JSON parse failed" not in str(exc)
                    or (hasattr(self, "_client") and not callable(
                        getattr(self._client.messages, "stream", None)))):
                # The fallback requires the streaming tool API. Standalone
                # parser/test clients without that interface keep the original
                # redacted parse error instead of raising an AttributeError.
                raise
            # Keep existing successful behavior. For a malformed JSON string,
            # ask for the same schema using an SDK-parsed forced tool instead.
            data = self._call_tool(
                messages, self._SUMMARY_TOOL, max_tokens=1000,
                temperature=0.0, task=TASK_SUMMARY, model=self.task_model(TASK_SUMMARY))
        strict = retry or MODEL_FIDELITY_CANDIDATE_ENABLED
        summary = (None if strict and not isinstance(data, dict)
                   else data.get("summary"))
        if not isinstance(summary, str) or not summary.strip():
            self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
            raise InvalidModelResponse("Summary response contains no usable text")
        self._check_fidelity(TASK_SUMMARY, source, summary)
        return summary

    @task_route(TASK_CATEGORIZATION)
    def categorize(
        self, title_en: str, body_en: str
    ) -> tuple[list[str], bool, Optional[str]]:
        """
        Returns (categories, is_significant, significance_reason).
        Incumbent filtering/coercion is preserved by default. The unqualified
        fidelity candidate opts into strict rejection and source checks.
        """
        builder = build_category_messages
        if MODEL_FIDELITY_CANDIDATE_ENABLED:
            from analysis.fidelity import build_category_messages as builder
        messages = builder(title_en, body_en)
        raw  = self._call(messages, max_tokens=500, temperature=0.0,
                          task=TASK_CATEGORIZATION, model=self.task_model(TASK_CATEGORIZATION))
        data = self._parse_task_json(raw, TASK_CATEGORIZATION, self.task_model(TASK_CATEGORIZATION))

        if MODEL_FIDELITY_CANDIDATE_ENABLED:
            if (not isinstance(data, dict)
                    or not isinstance(data.get("categories"), list)
                    or any(not isinstance(c, str) or c not in VALID_CATEGORIES
                           for c in data["categories"])
                    or len(set(data["categories"])) != len(data["categories"])
                    or not isinstance(data.get("significance"), bool)
                    or (data["significance"] and
                        (not isinstance(data.get("significance_reason"), str)
                         or not data["significance_reason"].strip()))):
                self.usage.mark_failed(TASK_CATEGORIZATION, self.task_model(TASK_CATEGORIZATION))
                raise AnalysisError("Invalid categorization values")
            categories = data["categories"]
            is_significant = data["significance"]
        else:
            categories = [c for c in data.get("categories", []) if c in VALID_CATEGORIES]
            is_significant = bool(data.get("significance", False))
        reason: Optional[str] = data.get("significance_reason") if is_significant else None

        self._check_fidelity(TASK_CATEGORIZATION, title_en + "\n" + body_en,
                             reason or "")
        return categories, is_significant, reason

    # ── Full pipeline ─────────────────────────────────────────────────────────

    @record_models
    def analyze(self, title_zh: str, body_zh: str) -> Optional[dict]:
        """
        Run the full four-task pipeline for one article.

        Returns a dict with all analysis fields populated, or None only if
        a hard failure occurs before translation (relevance failure still
        returns a partial result so it can be stored for the audit trail).

        Return keys:
            relevance_score, relevance_reasoning, passed_relevance,
            title_english, text_english, summary_english,
            categories, is_significant, significance_reasoning,
            model_id, prompt_version
        """
        # ── Step 1: Relevance ─────────────────────────────────────────────────
        # FatalAPIError propagates out of every stage below: it means the whole
        # account is blocked, so the caller must abort the run rather than
        # advance to the next article.
        self.last_relevance_failure = None
        try:
            score, reasoning = self.score_relevance(title_zh, body_zh)
        except FatalAPIError:
            raise
        except AnalysisError as exc:
            logger.error("Relevance scoring failed: %s", exc)
            self.last_relevance_failure = _relevance_failure_kind(exc)
            return None

        if score < RELEVANCE_THRESHOLD:
            logger.debug(
                "Below relevance threshold (%.2f): %.60s", score, title_zh
            )
            return {
                "relevance_score":     score,
                "relevance_reasoning": reasoning,
                "passed_relevance":    False,
                "model_id":            ANALYSIS_MODEL,
                "prompt_version":      self._china_prompt_version,
            }

        # ── Step 2: Translation ───────────────────────────────────────────────
        try:
            title_en, body_en = self.translate(title_zh, body_zh)
        except FatalAPIError:
            raise
        except AnalysisError as exc:
            logger.error("Translation failed: %s", exc)
            # Return partial result so relevance data isn't lost
            return {
                "relevance_score":     score,
                "relevance_reasoning": reasoning,
                "passed_relevance":    True,
                "model_id":            ANALYSIS_MODEL,
                "prompt_version":      self._china_prompt_version,
            }

        # ── Steps 3 + 4: Summary and categories (parallel) ───────────────────
        summary             = ""
        attribution_held    = False
        categories: list[str]   = []
        is_significant          = False
        significance_reason: Optional[str] = None

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_summary    = pool.submit(copy_context().run, self.summarize, title_en, body_en)
            f_categories = pool.submit(copy_context().run, self.categorize, title_en, body_en)

            fatal: Optional[FatalAPIError] = None

            try:
                summary = f_summary.result()
            except FatalAPIError as exc:
                fatal = exc
            except AttributionHold as exc:
                attribution_held = True
                logger.error("Summary held: %s", exc)
            except AnalysisError as exc:
                logger.error("Summary generation failed: %s", exc)

            try:
                categories, is_significant, significance_reason = f_categories.result()
            except FatalAPIError as exc:
                fatal = fatal or exc
            except AnalysisError as exc:
                logger.error("Categorization failed: %s", exc)
                # Keep the incumbent partial-category behavior unless the
                # evaluated candidate's stricter completion rule is explicit.
                if MODEL_FIDELITY_CANDIDATE_ENABLED:
                    summary = ""

        # Both futures are resolved before raising, so neither thread is
        # abandoned mid-flight. The paid translation is discarded rather than
        # stored without a summary: a record with analyzed_at set but a blank
        # summary satisfies this function's notion of "done" while violating
        # the deploy gate, which is what produced the 14 damaged rows on
        # 2026-07-31. Leaving the article unanalyzed keeps it retryable.
        if fatal is not None:
            raise fatal

        return {
            "relevance_score":        score,
            "relevance_reasoning":    reasoning,
            "passed_relevance":       True,
            "title_english":          title_en,
            "text_english":           body_en,
            "summary_english":        summary,
            "categories":             categories,
            "is_significant":         is_significant,
            "significance_reasoning": significance_reason,
            "attribution_held":       attribution_held,
            "model_id":               ANALYSIS_MODEL,
            "prompt_version":         self._china_prompt_version,
        }

    # ── Desk analysis (a desk with its own post-pass path) ────────────────────

    @record_models
    def analyze_record(self, title: str, body: str, profile=None) -> Optional[dict]:
        """
        Route one record by its desk's processing.screening profile.

        None, or a profile without its own analysis (China), is exactly
        `analyze()`; a desk profile with an analysis builder is `analyze_desk()`.
        """
        if profile is not None and getattr(profile, "source_family", None) == DAPA_FAMILY:
            # DAPA is a fact-only shared-source profile, not the MND corpus path.
            return self.analyze_desk(title, body, profile)
        if profile is not None and profile.desk_id == "korea":
            from analysis.korea_daily import analyze as analyze_korea
            return analyze_korea(self, title, body, profile)
        if profile is not None and profile.desk_id == "unsupported":
            raise AnalysisError("unsupported_desk_processing_profile")
        if profile is None or profile.translates:
            return self.analyze(title, body)
        return self.analyze_desk(title, body, profile)

    @record_models
    def analyze_desk(self, title: str, body: str, profile) -> Optional[dict]:
        """
        Screen and analyse a record of a desk whose sources publish in the
        language the record is read in (Singapore: English).

        Relevance uses the desk's own rubric. A pass gets ONE ANALYSIS_MODEL
        call for the summary and the model flag, built from the original text.
        There is no translation and no PLA category call: `title_english` and
        `text_english` are None, `categories` is empty, and
        `requires_translation` is False so the caller writes the record without
        an English title. The return keys and failure semantics are otherwise
        those of `analyze()`: None when relevance fails, a partial result
        without a summary when the analysis call fails, FatalAPIError raised.

        A profile with `build_translation_messages` (Vietnam) also gets a full
        translation through the shared translation tool and its event type
        from `profile.categories`; a failed translation or an event type
        outside the vocabulary leaves only the partial result.
        """
        self.last_relevance_failure = None
        try:
            score, reasoning = self.score_relevance(title, body, profile=profile)
        except FatalAPIError:
            raise
        except AnalysisError as exc:
            logger.error("Relevance scoring failed: %s", exc)
            self.last_relevance_failure = _relevance_failure_kind(exc)
            return None

        partial = {
            "relevance_score":      score,
            "relevance_reasoning":  reasoning,
            "passed_relevance":     score >= RELEVANCE_THRESHOLD,
            "requires_translation": False,
            "model_id":             ANALYSIS_MODEL,
            # Both rubrics the record went through, as the China path's one
            # PROMPT_VERSION covers all four of its tasks.
            "prompt_version":       "%s+%s" % (profile.prompt_version,
                                               profile.analysis_prompt_version),
        }
        translator = getattr(profile, "build_translation_messages", None)
        if translator is not None:
            partial["requires_translation"] = True
            partial["prompt_version"] += "+%s" % profile.translation_prompt_version
        if not partial["passed_relevance"]:
            return partial

        try:
            if profile.desk_id == "vietnam":
                fields = self._desk_analysis_fields(title, body, profile)
            elif getattr(profile, "claims_contract", False):
                # The same one bound analysis call; candidate claims replace
                # the summary, and processing.claim_grounding selects facts.
                claims, categories = self._desk_claims(title, body, profile)
                fields = {"summary": None, "flag": False, "flag_reason": None,
                          "categories": categories, "facts": None,
                          "flag_evidence": None, "claims": claims}
            else:
                reading = self._desk_summary_and_flag(title, body, profile)
                fields = {
                    "summary": reading[0],
                    "flag": reading[1],
                    "flag_reason": reading[2],
                    "categories": reading[3] if profile.categories else [],
                    "facts": reading[4] if profile.categories else None,
                    "flag_evidence": reading[5] if profile.categories else None,
                }
        except FatalAPIError:
            raise
        except AnalysisError as exc:
            logger.error("Desk analysis failed: %s", exc)
            return partial

        title_en = text_en = None
        if (profile.desk_id == "vietnam" and translator is None
                and profile.source_family in ("vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi")):
            title_en = fields.get("headline")
        if translator is not None:
            system = [{"type": "text", "text": profile.translation_system_prompt,
                       "cache_control": {"type": "ephemeral"}}]
            try:
                title_en, text_en = self._translate_with(
                    translator(title, body), system=system, source=title + "\n" + body)
            except FatalAPIError:
                raise
            except AnalysisError as exc:
                logger.error("Desk translation failed: %s", exc)
                return partial

        return {
            **partial,
            **({"document_facts":fields.get("facts")} if profile.source_family == "vn_vpcp_official_documents_vi" else {}),
            **({"facts": fields["facts"], "flag_evidence": fields["flag_evidence"]}
               if _evidence_bound(profile) else {}),
            **({"claims": fields["claims"]} if "claims" in fields else {}),
            "title_english":          title_en,
            "text_english":           text_en,
            "summary_english":        fields["summary"],
            "categories":             fields["categories"],
            "is_significant":         fields["flag"],
            "significance_reasoning": fields["flag_reason"],
        }

    @task_route(TASK_SUMMARY)
    def _desk_summary_and_flag(
        self, title: str, body: str, profile,
    ) -> tuple[str, bool, Optional[str]]:
        system = [{"type": "text", "text": profile.analysis_system_prompt,
                   "cache_control": {"type": "ephemeral"}}]
        raw = self._call(profile.build_analysis_messages(title, body),
                         max_tokens=2200 if profile.categories else 1000,
                         temperature=0.3, system=system,
                         task=TASK_SUMMARY, model=self.task_model(TASK_SUMMARY))
        data = self._parse_task_json(raw, TASK_SUMMARY, self.task_model(TASK_SUMMARY))
        # Private-source evidence references are resolved exclusively against the
        # unchanged original. A model supplies IDs, never authoritative quoted
        # text; the existing private quality gate still checks every claim.
        fact_only = _fact_only(profile)
        if _evidence_bound(profile) and isinstance(data, dict):
            from analysis.philippines_prompts import evidence_passages
            if profile.desk_id == "indonesia":
                from analysis.indonesia_prompts import evidence_passages
            elif fact_only:
                from analysis.korea_dapa_prompts import evidence_passages
            if fact_only:
                if (set(data) != {"flag", "flag_reason", "flag_evidence_id", "categories", "facts"}
                        or data.get("flag") is not False or data.get("flag_reason") is not None
                        or data.get("flag_evidence_id") is not None):
                    self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                    raise AnalysisError("Invalid fact-only contract")
            source_passages = dict(evidence_passages(body))
            facts = data.get("facts")
            if isinstance(facts, list):
                resolved = []
                for fact in facts:
                    if isinstance(fact, dict) and "evidence_id" in fact:
                        ref = fact["evidence_id"]
                        if (set(fact) != ({"sentence", "evidence_id", "evidence_translation"}
                                          if fact_only else {"sentence", "evidence_id"})
                                or type(ref) is not str or ref not in source_passages):
                            self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                            raise AnalysisError("Invalid private-source evidence reference")
                        resolved.append({"sentence": fact["sentence"],
                                         "evidence": source_passages[ref],
                                         **({"evidence_translation": fact["evidence_translation"]}
                                            if fact_only else {})})
                    else:
                        if fact_only:
                            self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                            raise AnalysisError("Invalid private-source evidence reference")
                        resolved.append(fact)  # legacy Philippines test fixtures
                data["facts"] = resolved
            if "flag_evidence_id" in data:
                ref = data["flag_evidence_id"]
                if ref is not None:
                    if type(ref) is not str or ref not in source_passages:
                        self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                        raise AnalysisError("Invalid private-source flag evidence reference")
                    data["flag_evidence"] = source_passages[ref]
                del data["flag_evidence_id"]
        if fact_only:
            facts = data.get("facts") if isinstance(data, dict) else None
            if (not isinstance(facts, list) or len(facts) != 2
                    or any(not isinstance(f, dict) or not isinstance(f.get("sentence"), str)
                           or not f["sentence"].strip() for f in facts)):
                self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                raise AnalysisError("Invalid fact-only facts")
            # QA validates every retained fact and the combined word budget
            # before persistence. Never truncate or silently drop a claim.
            summary = " ".join(f["sentence"] for f in facts)
        else:
            summary = data.get("summary") if isinstance(data, dict) else None
        flagged = data.get("flag") if isinstance(data, dict) else None
        reason = data.get("flag_reason") if isinstance(data, dict) else None
        if profile.categories:
            categories = data.get("categories") if isinstance(data, dict) else None
            if (not isinstance(categories, list) or not categories
                    or any(not isinstance(c, str) or c not in profile.categories for c in categories)
                    or len(set(categories)) != len(categories)):
                self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                raise AnalysisError("Invalid desk analysis categories")
        # A paid response that does not carry a usable summary and an explicit
        # flag is a failed call: nothing is written, and the record retries.
        if (not isinstance(summary, str) or not summary.strip()
                or not isinstance(flagged, bool)
                or (flagged and (not isinstance(reason, str) or not reason.strip()))):
            self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
            raise AnalysisError("Invalid desk analysis JSON (summary/flag/flag_reason)")
        self._check_fidelity(TASK_SUMMARY, title + "\n" + body,
                             summary + "\n" + (reason if flagged else ""))
        result = (summary, flagged, (reason if flagged else None))
        return result + (categories, data.get("facts"), data.get("flag_evidence")) if profile.categories else result

    @task_route(TASK_SUMMARY)
    def _desk_claims(self, title: str, body: str, profile) -> tuple:
        """Candidate claims (processing.claim_grounding) in the one summary call.

        Same model and temperature as _desk_summary_and_flag; the token cap is
        CLAIMS_MAX_TOKENS because three or four candidates with exact spans
        were truncated at 2200 (MINDEF, 6 Dec). Only
        the reply's structure is checked here; every span and sentence is
        verified deterministically before any output exists.
        """
        from processing.claim_grounding import parse_claims
        system = [{"type": "text", "text": profile.analysis_system_prompt,
                   "cache_control": {"type": "ephemeral"}}]
        raw = self._call(profile.build_analysis_messages(title, body),
                         max_tokens=CLAIMS_MAX_TOKENS, temperature=0.3, system=system,
                         task=TASK_SUMMARY, model=self.task_model(TASK_SUMMARY))
        data = self._parse_task_json(raw, TASK_SUMMARY, self.task_model(TASK_SUMMARY))
        try:
            claims, categories = parse_claims(data, profile.categories)
        except ValueError:
            self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
            raise AnalysisError("Invalid claim-grounded contract")
        self._check_fidelity(TASK_SUMMARY, title + "\n" + body,
                             "\n".join(c["sentence"] for c in claims))
        return claims, categories

    @task_route(TASK_SUMMARY)
    def _desk_analysis_fields(self, title: str, body: str, profile) -> dict:
        system = [{"type": "text", "text": profile.analysis_system_prompt,
                   "cache_control": {"type": "ephemeral"}}]
        raw = self._call(profile.build_analysis_messages(title, body),
                         max_tokens=1000, temperature=0.3, system=system,
                         task=TASK_SUMMARY, model=self.task_model(TASK_SUMMARY))
        data = self._parse_task_json(raw, TASK_SUMMARY, self.task_model(TASK_SUMMARY))
        summary = data.get("summary") if isinstance(data, dict) else None
        flagged = data.get("flag") if isinstance(data, dict) else None
        reason = data.get("flag_reason") if isinstance(data, dict) else None
        headline = data.get("headline") if isinstance(data, dict) else None
        if profile.source_family in ("vn_mps_foreign_affairs_vi", "vn_vpcp_official_documents_vi"):
            from core.title_translation import valid_english
            if not valid_english(headline) or len(headline) > 200:
                self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                raise AnalysisError("Invalid MPS factual headline")
        # A paid response that does not carry a usable summary and an explicit
        # flag is a failed call: nothing is written, and the record retries.
        if (not isinstance(summary, str) or not summary.strip()
                or not isinstance(flagged, bool)
                or (flagged and (not isinstance(reason, str) or not reason.strip()))):
            self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
            raise AnalysisError("Invalid desk analysis JSON (summary/flag/flag_reason)")
        categories = []
        vocabulary = getattr(profile, "categories", ())
        if vocabulary:
            event_type = data.get("event_type")
            if not isinstance(event_type, str) or event_type not in vocabulary:
                self.usage.mark_failed(TASK_SUMMARY, self.task_model(TASK_SUMMARY))
                raise AnalysisError("Desk analysis event_type outside the desk vocabulary")
            categories = [event_type]
        self._check_fidelity(TASK_SUMMARY, title + "\n" + body,
                             summary + "\n" + (reason if flagged else ""))
        return {"summary": summary, "flag": flagged, "headline": headline,
                "flag_reason": reason if flagged else None,
                "categories": categories, **({"facts": data.get("facts")} if profile.source_family == "vn_vpcp_official_documents_vi" else {})}
