"""Offline adversarial tests for the current Korean publisher policy callback."""
import socket
import threading
import unittest
from datetime import datetime, timezone
from http.client import RemoteDisconnected

import requests
from urllib3.exceptions import (
    MaxRetryError, NameResolutionError, NewConnectionError, ProtocolError,
)

from core.korea_current_policy_replay import (
    CurrentKoreaPolicyReplay, KOGL_CLAUSES, KOGL_TERMS, PolicyHold,
    PUBLISHER_CLAUSES, PUBLISHER_POLICY, RETRY_DELAYS, verify_policy_pair,
)
from core.standing_source_rights import POLICIES


def page(clauses):
    # HTML itself is fictional; legal clauses are the fixed public contract.
    return ("<!doctype html><html><body><main>"
            + "".join("<p>" + c + "</p>" for c in clauses)
            + "</main><footer>" + ("synthetic navigation only " * 40)
            + "</footer></body></html>").encode("utf-8")


class Response:
    def __init__(self, url, content, status=200, mime="text/html"):
        self.url = url
        self.content = content
        self.status_code = status
        self.headers = {"Content-Type": mime + "; charset=utf-8"}
        self.history = []


class CurrentKoreaPolicyTests(unittest.TestCase):
    def setUp(self):
        self.pub = page(PUBLISHER_CLAUSES)
        self.kogl = page(KOGL_CLAUSES)

    def verify(self, pub=None, kogl=None):
        return verify_policy_pair(self.pub if pub is None else pub,
                                  self.kogl if kogl is None else kogl,
                                  "2026-10-15T23:00:00Z")

    def test_complete_pair_is_policy_only_not_original_publication(self):
        r = self.verify()
        self.assertEqual(set(r), {
            "policy_id", "official_policy_url", "observed_at_utc",
            "publisher_policy_sha256", "text_reproduction_permitted",
            "derivatives_permitted", "third_party_exclusions_preserved",
            "policy_changed_or_withdrawn",
        })
        self.assertTrue(r["third_party_exclusions_preserved"])
        self.assertFalse(r["policy_changed_or_withdrawn"])
        self.assertNotIn("original_text", str(r))

    def test_missing_per_article_mark_condition_is_held(self):
        self.assertRaisesRegex(
            PolicyHold, "official_policy_terms_changed_or_incomplete",
            self.verify, self.pub.replace(
                PUBLISHER_CLAUSES[1].encode(), b"permission changed"))

    def test_missing_attribution_is_held(self):
        self.assertRaisesRegex(
            PolicyHold, "official_policy_terms_changed_or_incomplete",
            self.verify, self.pub.replace(
                PUBLISHER_CLAUSES[2].encode(), b"no attribution required"))

    def test_missing_photography_exclusion_is_held(self):
        self.assertRaisesRegex(
            PolicyHold, "official_policy_terms_changed_or_incomplete",
            self.verify, self.pub.replace(
                PUBLISHER_CLAUSES[5].encode(), b"photos unrestricted"))

    def test_kogl_derivative_permission_loss_is_held(self):
        self.assertRaisesRegex(
            PolicyHold, "official_policy_terms_changed_or_incomplete",
            self.verify, self.pub, self.kogl.replace(
                KOGL_CLAUSES[1].encode(), b"no derivatives"))

    def test_kogl_nonendorsement_loss_is_held(self):
        self.assertRaisesRegex(
            PolicyHold, "official_policy_terms_changed_or_incomplete",
            self.verify, self.pub, self.kogl.replace(
                KOGL_CLAUSES[3].encode(), b"endorsement granted"))

    def test_conflicting_restriction_detected(self):
        poisoned = self.pub.replace(b"</main>", "공공누리 제1유형 사용을 전면 금지</main>".encode())
        self.assertRaisesRegex(
            PolicyHold, "official_policy_contains_conflicting_restriction",
            self.verify, poisoned)

    def test_non_utf8_and_oversize_fail(self):
        self.assertRaisesRegex(
            PolicyHold, "official_policy_capture_not_utf8",
            self.verify, self.pub + b"\xff")
        self.assertRaisesRegex(
            PolicyHold, "official_policy_capture_missing_or_oversize",
            self.verify, b"x" * 2_000_001)

    def test_malformed_clock_is_held(self):
        self.assertRaisesRegex(
            PolicyHold, "untrusted_policy_observation_clock",
            verify_policy_pair, self.pub, self.kogl, "2026-02-30T12:00:00Z")

    def _callback(self, url_override=None, status=200, mime="text/html"):
        responses = {
            PUBLISHER_POLICY: Response(url_override or PUBLISHER_POLICY,
                                       self.pub, status=status, mime=mime),
            KOGL_TERMS: Response(KOGL_TERMS, self.kogl),
        }
        class Session:
            def get(self, url, **kwargs):
                if kwargs.get("allow_redirects") is not False:
                    raise AssertionError("redirects cannot be followed")
                return responses[url]
        return CurrentKoreaPolicyReplay(
            session=Session(),
            clock=lambda: datetime(2026, 10, 15, 23, tzinfo=timezone.utc))

    def test_live_callback_contract_from_exact_official_hosts(self):
        c = self._callback()
        x = c(POLICIES["kr_policy_mnd_releases"])
        self.assertEqual(x["official_policy_url"], PUBLISHER_POLICY)
        self.assertEqual(x["observed_at_utc"], "2026-10-15T23:00:00Z")
        self.assertEqual(x["publisher_policy_sha256"], c.last_policy_sha256)

    def test_redirecting_publisher_is_rejected(self):
        c = self._callback(url_override="https://evil.invalid/terms")
        self.assertRaisesRegex(
            PolicyHold, "official_policy_http_identity_failed",
            c, POLICIES["kr_policy_mnd_releases"])

    def test_non_html_policy_response_is_rejected(self):
        c = self._callback(mime="application/json")
        self.assertRaisesRegex(
            PolicyHold, "official_policy_content_type_mismatch",
            c, POLICIES["kr_policy_mnd_releases"])

    def test_other_publisher_policy_is_not_supported(self):
        c = self._callback()
        self.assertRaisesRegex(
            PolicyHold, "policy_family_not_korea",
            c, POLICIES["jp_mod_news_ja"])


class PolicyTransportDiagnostics(unittest.TestCase):
    """A refusal names the host and the failure class, never page content."""

    def setUp(self):
        self.pages = {PUBLISHER_POLICY: page(PUBLISHER_CLAUSES),
                      KOGL_TERMS: page(KOGL_CLAUSES)}
        self.calls, self.waits = [], []

    def run_with(self, url, *failures):
        """`failures` are raised for `url` in order; then it answers."""
        queue = list(failures)

        class Session:
            def get(_, asked, **kwargs):
                self.calls.append(asked)
                if asked == url and queue:
                    failure = queue.pop(0)
                    if isinstance(failure, Exception):
                        raise failure
                    return failure
                return Response(asked, self.pages[asked])
        return CurrentKoreaPolicyReplay(
            session=Session(), sleep=self.waits.append,
            clock=lambda: datetime(2026, 12, 19, 23, tzinfo=timezone.utc))(
                POLICIES["kr_policy_mnd_releases"])

    def test_persistent_transport_failure_names_host_and_class(self):
        secret = "PRIVATE-DETAIL"
        dns = requests.ConnectionError(MaxRetryError(
            None, "/", NameResolutionError("h", None, socket.gaierror(secret))))
        refused = requests.ConnectionError(MaxRetryError(
            None, "/", NewConnectionError(None, secret)))
        closed = requests.ConnectionError(ProtocolError(
            secret, RemoteDisconnected(secret)))
        for failure, kind, calls in (
                (dns, "dns", 3), (requests.ConnectTimeout(secret), "connect_timeout", 3),
                (requests.ReadTimeout(secret), "read_timeout", 3),
                (closed, "connection_closed", 3),
                (refused, "connection_failed", 1),
                (requests.exceptions.SSLError(secret), "tls", 1),
                (requests.exceptions.InvalidSchema(secret), "request_failed", 1)):
            for url, host in ((PUBLISHER_POLICY, "www_korea_kr"),
                              (KOGL_TERMS, "www_kogl_or_kr")):
                self.calls.clear()
                with self.subTest(kind=kind, host=host):
                    with self.assertRaises(PolicyHold) as caught:
                        self.run_with(url, *[failure] * 9)
                    self.assertEqual(str(caught.exception),
                                     "official_policy_unavailable_%s_%s" % (host, kind))
                    self.assertRegex(str(caught.exception), r"\A[a-z][a-z0-9_]{0,127}\Z")
                    self.assertIsNone(caught.exception.__cause__)
                    self.assertEqual(self.calls.count(url), calls)

    def test_a_transient_failure_is_retried_and_each_page_is_read_once(self):
        receipt = self.run_with(KOGL_TERMS, requests.ReadTimeout(),
                                requests.ConnectTimeout())
        self.assertTrue(receipt["text_reproduction_permitted"])
        self.assertEqual(self.calls, [PUBLISHER_POLICY] + [KOGL_TERMS] * 3)
        self.assertEqual(self.waits, list(RETRY_DELAYS))

    def test_status_redirect_and_body_failures_are_not_retried(self):
        for answer, code in (
                (Response(KOGL_TERMS, b"x" * 900, status=503),
                 "official_policy_http_identity_failed_www_kogl_or_kr_status_503"),
                (Response("https://www.kogl.or.kr/other", b"x" * 900),
                 "official_policy_http_identity_failed_www_kogl_or_kr_redirected"),
                (Response(KOGL_TERMS, b"x" * 900, mime="application/json"),
                 "official_policy_content_type_mismatch_www_kogl_or_kr"),
                (Response(KOGL_TERMS, b"x"),
                 "official_policy_response_out_of_bounds_www_kogl_or_kr"),
                (Response(KOGL_TERMS, page(KOGL_CLAUSES[1:])),
                 "official_policy_terms_changed_or_incomplete_www_kogl_or_kr")):
            self.calls.clear()
            with self.subTest(code=code):
                with self.assertRaises(PolicyHold) as caught:
                    self.run_with(KOGL_TERMS, answer, answer)
                self.assertEqual(str(caught.exception), code)
                self.assertEqual(self.calls, [PUBLISHER_POLICY, KOGL_TERMS])


class PolicyAnswersOverARealSocket(unittest.TestCase):
    """What the HTTP library really raises: an answer is never asked again."""

    def ask(self, reply, *, scheme="http"):
        """Serve `reply` bytes, then close, to every request for the terms."""
        requests_seen = []
        server = socket.create_server(("127.0.0.1", 0))
        server.settimeout(10)
        self.addCleanup(server.close)

        def serve():
            while True:
                try:
                    peer, _ = server.accept()
                except OSError:
                    return
                with peer:
                    peer.settimeout(10)
                    requests_seen.append(peer.recv(65536))
                    peer.sendall(reply)
                    peer.shutdown(socket.SHUT_WR)
                    while peer.recv(65536):
                        pass
        threading.Thread(target=serve, daemon=True).start()
        local = "%s://127.0.0.1:%d/" % (scheme, server.getsockname()[1])

        class Session(requests.Session):
            def get(self, url, **kwargs):
                if url == PUBLISHER_POLICY:
                    return Response(url, page(PUBLISHER_CLAUSES))
                answer = super().get(local, **kwargs)
                answer.url = url
                return answer
        session = Session()
        session.trust_env = False
        self.addCleanup(session.close)
        waits = []
        try:
            CurrentKoreaPolicyReplay(session=session, sleep=waits.append)(
                POLICIES["kr_policy_mnd_releases"])
            code = None
        except PolicyHold as held:
            code = str(held)
        return code, len(requests_seen), waits

    def test_an_answer_cut_short_keeps_its_status_and_is_asked_once(self):
        head = ("HTTP/1.1 %s\r\nContent-Type: text/html\r\n%s"
                "Content-Length: 9000\r\n\r\npartial")
        identity = "official_policy_http_identity_failed_www_kogl_or_kr_status_"
        for reply, code in (
                (head % ("403 Forbidden", ""), identity + "403"),
                (head % ("302 Found", "Location: /other\r\n"), identity + "302"),
                (head % ("200 OK", ""),
                 "official_policy_response_incomplete_www_kogl_or_kr"),
                ("not http at all\r\n\r\n",
                 "official_policy_unavailable_www_kogl_or_kr_reply_not_http")):
            with self.subTest(code=code):
                self.assertEqual(self.ask(reply.encode("ascii")), (code, 1, []))

    def test_a_connection_closed_before_any_answer_is_retried(self):
        for scheme, kind in (("http", "connection_closed"),
                             ("https", "tls_handshake_closed")):
            with self.subTest(kind=kind):
                self.assertEqual(self.ask(b"", scheme=scheme), (
                    "official_policy_unavailable_www_kogl_or_kr_" + kind, 3,
                    list(RETRY_DELAYS)))

    def test_a_complete_answer_is_accepted(self):
        body = page(KOGL_CLAUSES)
        self.assertEqual(self.ask(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: "
            + str(len(body)).encode("ascii") + b"\r\n\r\n" + body), (None, 1, []))


if __name__ == "__main__":
    unittest.main()
