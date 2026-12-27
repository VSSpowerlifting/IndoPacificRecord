"""The owner hears that a GitHub token is running out before a desk stops."""
import contextlib
import io
import re
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

from scripts import check_credential_expiry as check

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
NAME = "VIETNAM_PRIVATE_PROVENANCE_TOKEN"
NOW = datetime(2026, 12, 20, 17, 27, tzinfo=timezone.utc)


def stamp(**ahead):
    return (NOW + timedelta(**ahead)).strftime("%Y-%m-%d %H:%M:%S UTC")


class Opener:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def open(self, request, timeout):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return contextlib.nullcontext(answer)


def ok(expiry=None):
    headers = Message()
    if expiry:
        headers["GitHub-Authentication-Token-Expiration"] = expiry
    return SimpleNamespace(status=200, headers=headers)


def refused(code, **headers):
    message = Message()
    for key, value in headers.items():
        message[key.replace("_", "-")] = value
    return urllib.error.HTTPError("https://api.github.com/x", code, "", message, None)


class Asking(unittest.TestCase):
    def ask(self, *answers):
        opener, waits = Opener(*answers), []
        return check.ask(check.CONTENTS, "fictional", opener, waits.append), opener, waits

    def test_the_expiry_github_states_is_read(self):
        result, opener, waits = self.ask(ok("2027-02-15 03:24:14 UTC"))
        self.assertEqual((result, waits), ((200, "2027-02-15 03:24:14 UTC"), []))
        self.assertEqual(opener.requests[0].full_url, "https://api.github.com/repos/" + check.PRIVATE
                         + "/git/ref/heads/main")

    def test_a_refusal_is_an_answer_and_is_not_repeated(self):
        for code in (401, 403, 404, 301):
            with self.subTest(code=code):
                self.assertEqual(self.ask(refused(code))[::2], ((code, None), []))

    def test_a_github_fault_or_rate_limit_is_tried_again(self):
        for fault in (refused(502), refused(429), refused(403, retry_after="5"),
                      ConnectionResetError(), TimeoutError()):
            with self.subTest(fault=fault):
                self.assertEqual(self.ask(fault, ok())[::2], ((200, None), [5]))
        result, _opener, waits = self.ask(*[refused(503)] * 4)
        self.assertEqual((result, waits), ((None, "HTTP 503"), [5, 20, 60]))


class Judging(unittest.TestCase):
    def run_main(self, status, header=None, token="fictional", name=NAME):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = check.main([name], {name: token}, lambda _address, _token: (status, header), NOW)
        self.assertNotIn("fictional", out.getvalue())
        return code, out.getvalue()

    def test_a_token_far_from_its_date_passes(self):
        self.assertEqual(self.run_main(200, stamp(days=15, minutes=1))[0], 0)
        self.assertEqual(self.run_main(200, None), (0, NAME + " works and states no expiry date.\n"))

    def test_it_fails_from_fourteen_days_before_and_says_what_stops(self):
        for ahead, days in ((14, "14 day"), (1, "1 day"), (0, "0 day")):
            code, text = self.run_main(200, stamp(days=ahead, minutes=1))
            with self.subTest(days=ahead):
                self.assertEqual(code, 1)
                for part in (NAME, days, "Contents: read and Actions: read", check.PRIVATE,
                             "new Ministry of Public Security links"):
                    self.assertIn(part, text)

    def test_numeric_offsets_are_read_and_other_text_fails(self):
        self.assertEqual(check.expires("2026-12-20 12:00:00 -0500"),
                         datetime(2026, 12, 20, 17, tzinfo=timezone.utc))
        self.assertEqual(self.run_main(200, "soon")[0], 1)

    def test_an_expired_missing_or_powerless_token_fails(self):
        for status, token, words in ((401, "fictional", "expired or revoked"),
                                     (200, "", "is not saved"),
                                     (200, "fictional\n", "stray character"),
                                     (200, "fictional…", "stray character"),
                                     (403, "fictional", "lacks a permission"),
                                     (404, "fictional", "lacks a permission"),
                                     (301, "fictional", "has moved"),
                                     (None, "fictional", "could not be checked")):
            code, text = self.run_main(status, None, token)
            with self.subTest(status=status, token=token):
                self.assertEqual(code, 1)
                self.assertIn(words, text)

    def test_an_unanswered_or_unreadable_check_says_what_to_do(self):
        for status, header in ((None, None), (200, "soon")):
            with self.subTest(status=status):
                self.assertIn("tell the site's engineer.",
                              self.run_main(status, header)[1].lower())

    def test_a_private_read_needs_the_permission_the_desk_needs(self):
        # Repository metadata answers any token that can see the repository.
        reads = {"Contents: read": check.PRIVATE + "/git/ref/heads/main",
                 "Actions: read": check.PRIVATE + "/actions/runs?per_page=1"}
        for name, (addresses, _repository, permission, _stops) in check.CREDENTIALS.items():
            needed = tuple(reads[p] for p in permission.split(" and ") if p in reads)
            with self.subTest(name=name):
                if needed:
                    self.assertEqual(addresses, needed)
                else:
                    self.assertIn("not its permission", self.run_main(200, None, name=name)[1])

    def test_a_token_without_its_second_permission_fails(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check.main([NAME], {NAME: "fictional"}, lambda address, _token: (
                (403, None) if address == check.RUNS else (200, None)), NOW)
        self.assertEqual(code, 1)
        self.assertIn("lacks a permission", out.getvalue())

    def test_one_bad_token_does_not_stop_the_others(self):
        out, names = io.StringIO(), [NAME, "IPR_KOREA_PRIVATE_READ_TOKEN"]
        with contextlib.redirect_stdout(out):
            code = check.main(names, dict(zip(names, ("bad\n", "fictional"))),
                              lambda _address, _token: (200, None), NOW)
        self.assertEqual(code, 1)
        self.assertIn(names[1] + " works", out.getvalue())

    def test_an_unknown_or_absent_name_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check.main([], {}), 2)
            self.assertEqual(check.main(["ANTHROPIC_API_KEY"], {}), 2)


class Workflow(unittest.TestCase):
    def test_every_token_a_running_public_workflow_needs_is_checked(self):
        body = (WORKFLOWS / "credential_expiry.yml").read_text(encoding="utf-8")
        command = body.split("check_credential_expiry.py", 1)[1].split()
        self.assertEqual(set(command), set(check.CREDENTIALS) - {"IPR_PUBLIC_BRIDGE_TOKEN"})
        self.assertEqual(set(re.findall(r"secrets\.(\w+)", body)), set(command))
        used = set()
        for path in WORKFLOWS.glob("*.yml"):
            used |= set(re.findall(r"secrets\.(\w*TOKEN)\b", path.read_text(encoding="utf-8")))
        # The draft-review token was never saved; the vault token is only the
        # Daily's fallback while its own token is absent.
        self.assertEqual(used - set(command) - {"GITHUB_TOKEN"},
                         {"IPR_KOREA_DRAFT_REVIEW_WRITE_TOKEN", "IPR_PRIVATE_VAULT_READ_TOKEN"})
        self.assertNotRegex(body, r"contents: write|git push|GITHUB_TOKEN")


if __name__ == "__main__":
    unittest.main()
