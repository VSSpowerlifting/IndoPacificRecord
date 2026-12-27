"""Fetch and independently inspect *current* Korea text-reuse policy pages.

This supplies the standing-license gate's publisher-policy callback, NOT a
source-specific eligibility/exception verdict, a legal opinion, or a publisher.
Fail closed if the official sites, baseline clauses, or HTML identity change.
"""
from __future__ import annotations

import hashlib
import ssl
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from urllib3.exceptions import NameResolutionError, ProtocolError

from core.standing_source_rights import POLICIES, StandingLicenseHold

PUBLISHER_POLICY = "https://www.korea.kr/guide/copyRight.do"
KOGL_TERMS = "https://www.kogl.or.kr/info/licenseType1.do"
MAX_BYTES = 2_000_000
SCHEMA = "ipr-korea-current-standing-text-rights/1"
# Waits before the second and third request of a page whose transport failed.
# Any answer, even one cut short, and a certificate failure or a refused
# connection are never asked again.
RETRY_DELAYS = (5, 20)
TRANSIENT = frozenset(("dns", "connect_timeout", "read_timeout",
                       "connection_closed", "tls_handshake_closed"))

# The official publisher's policy explicitly requires a mark on each work and
# protects photographs/images; KOGL Type 1 separately governs attribution,
# derivative uses and nonendorsement. These clauses are reviewed baseline
# contracts, not a generic "government content is public domain" assumption.
PUBLISHER_CLAUSES = (
    "저작권법 제24조의2",
    "공공누리 표시가 부착된 저작물인지를 확인한 이후에 텍스트는 자유롭게 이용",
    "이용자께서는 반드시 저작물의 출처를 구체적으로 표시",
    "본래 취지와 의도에서 벗어난 변경 및 이용에 대해 책임",
    "저작권 전부를 갖고 있지 아니한 자료도 있습니다",
    "사진 및 이미지를 사용하고자 할 경우에는",
    "사전에 협의한 이후 이용하여 주시기 바랍니다",
)
KOGL_CLAUSES = (
    "제 1유형: 출처 표시",
    "2차적 저작물로 변경하여 이용 가능",
    "영리 목적으로 이용할 수 있습니다",
    "공공기관이 후원한다거나",
    "출처 표시 의무",
    "하이퍼링크를 제공",
    "저작인격권의 존중",
    "이용허락이 자동으로 종료",
)

class PolicyHold(ValueError):
    """Fixed codes only; do not echo publisher response bytes."""


def policy_failure(code):
    """("unread" or "changed", page host or None) for a refusal code, else None.

    It only words the message; every code refuses publication alike.
    """
    host = next((urlsplit(url).hostname for url in (PUBLISHER_POLICY, KOGL_TERMS)
                 if _host(url) in code), None)
    if code.startswith(("official_policy_terms_changed",
                        "official_policy_contains_conflicting")):
        return "changed", host
    if code.startswith(("official_policy_unavailable",
                        "official_policy_http_identity_failed",
                        "official_policy_content_type",
                        "official_policy_response",
                        "official_policy_capture")):
        return "unread", host
    return None


def must(ok, why):
    if not ok:
        raise PolicyHold(why)


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _host(url):
    """The official host as a code suffix: which of the two sites refused."""
    return "_" + urlsplit(url).hostname.replace(".", "_")


def _failure_class(error):
    """Name the transport failure by exception type only, never its message."""
    cause = error.args[0] if error.args else None
    cause = getattr(cause, "reason", cause)
    inner = cause.args[-1] if getattr(cause, "args", None) else None
    if isinstance(error, requests.exceptions.SSLError):
        return ("tls_handshake_closed" if isinstance(inner, ssl.SSLEOFError)
                else "tls")
    if isinstance(error, requests.exceptions.ConnectTimeout):
        return "connect_timeout"
    if isinstance(error, requests.exceptions.ReadTimeout):
        return "read_timeout"
    if not isinstance(error, requests.exceptions.ConnectionError):
        return "request_failed"
    if isinstance(cause, NameResolutionError):
        return "dns"
    if isinstance(cause, ProtocolError):
        # A reply that is not HTTP is still an answer; only a connection that
        # ended before any reply (an OSError) is a dropped one.
        return ("connection_closed" if isinstance(inner, OSError)
                else "reply_not_http")
    return "connection_failed"


def _page_contract(url, raw, clauses):
    must(type(raw) is bytes and 500 <= len(raw) <= MAX_BYTES,
         "official_policy_capture_missing_or_oversize")
    try:
        page = raw.decode("utf-8", "strict")
    except UnicodeError:
        raise PolicyHold("official_policy_capture_not_utf8") from None
    parsed = BeautifulSoup(page, "html.parser")
    for element in parsed(("script", "style", "noscript")):
        element.decompose()
    text = " ".join(parsed.get_text(" ", strip=True).split())
    must(all(clause in text for clause in clauses),
         "official_policy_terms_changed_or_incomplete" + _host(url))
    must(not any(x in text for x in (
        "본 페이지의 저작물은 전부 공공누리 제4유형",
        "공공누리 제1유형 사용을 전면 금지",
    )), "official_policy_contains_conflicting_restriction")
    must(url in (PUBLISHER_POLICY, KOGL_TERMS),
         "untrusted_policy_site")
    return _digest(raw)


def verify_policy_pair(publisher_bytes, kogl_bytes, observed_at_utc):
    """Verify both current standing notices and produce exact gate receipt."""
    must(type(observed_at_utc) is str
         and observed_at_utc.endswith("Z"),
         "untrusted_policy_observation_clock")
    try:
        when = datetime.strptime(observed_at_utc,
                                 "%Y-%m-%dT%H:%M:%SZ").replace(
                                     tzinfo=timezone.utc)
    except ValueError:
        raise PolicyHold("untrusted_policy_observation_clock") from None
    must(when.year >= 2026, "untrusted_policy_observation_clock")
    pub_sha = _page_contract(PUBLISHER_POLICY, publisher_bytes,
                             PUBLISHER_CLAUSES)
    _page_contract(KOGL_TERMS, kogl_bytes, KOGL_CLAUSES)
    return {
        "policy_id": "korea-policy-briefing-kogl-type1-text",
        "official_policy_url": PUBLISHER_POLICY,
        "observed_at_utc": observed_at_utc,
        "publisher_policy_sha256": pub_sha,
        "text_reproduction_permitted": True,
        "derivatives_permitted": True,
        "third_party_exclusions_preserved": True,
        "policy_changed_or_withdrawn": False,
    }


def _official_get(session, url, sleep=time.sleep):
    u = urlsplit(url)
    must(u.scheme == "https" and u.hostname in ("www.korea.kr", "www.kogl.or.kr")
         and u.username is None and u.password is None
         and u.port is None and not u.fragment,
         "nonofficial_policy_source")
    host = _host(url)
    for delay in (*RETRY_DELAYS, None):
        try:
            # Streamed, so the status is known before the body is read.
            result = session.get(url, timeout=(10, 20), allow_redirects=False,
                                 stream=True,
                                 headers={"User-Agent": "IndoPacificRecord/1.0 (+source rights audit)"})
            break
        except requests.RequestException as error:
            failure = _failure_class(error)
        if delay is None or failure not in TRANSIENT:
            raise PolicyHold("official_policy_unavailable%s_%s" % (host, failure))
        sleep(delay)
    must(result.status_code == 200, "official_policy_http_identity_failed%s_status_%d"
         % (host, result.status_code))
    must(result.url == url and not result.history,
         "official_policy_http_identity_failed%s_redirected" % host)
    mime = result.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    must(mime in ("text/html", "application/xhtml+xml"),
         "official_policy_content_type_mismatch" + host)
    try:
        raw = result.content
    except requests.RequestException:
        raise PolicyHold("official_policy_response_incomplete" + host) from None
    must(type(raw) is bytes and 500 <= len(raw) <= MAX_BYTES,
         "official_policy_response_out_of_bounds" + host)
    return raw


class CurrentKoreaPolicyReplay:
    """Actual HTTPS capture owned by this trusted code, not a caller receipt."""

    def __init__(self, *, session=None, clock=None, sleep=time.sleep):
        self._session = session if session is not None else requests.Session()
        self._clock = clock if clock is not None else lambda: datetime.now(timezone.utc)
        self._sleep = sleep
        self.last_policy_sha256 = None

    def __call__(self, policy):
        must(policy is POLICIES["kr_policy_mnd_releases"]
             or (type(policy) is dict
                 and policy == POLICIES["kr_policy_mnd_releases"]),
             "policy_family_not_korea")
        pub = _official_get(self._session, PUBLISHER_POLICY, self._sleep)
        terms = _official_get(self._session, KOGL_TERMS, self._sleep)
        now = self._clock()
        must(isinstance(now, datetime) and now.tzinfo is not None
             and now.utcoffset().total_seconds() == 0,
             "untrusted_policy_observation_clock")
        stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        receipt = verify_policy_pair(pub, terms, stamp)
        self.last_policy_sha256 = receipt["publisher_policy_sha256"]
        return receipt
