"""Name every GitHub token IPR depends on that has stopped working or soon will.

GitHub states a token's expiry date in the headers of its answers. This asks for
one repository's metadata with each token, reads that date, and fails from
WARN_DAYS before it, so the owner hears before a desk stops. On 20 December 2026
the token that reads Vietnam's signed handoff ran out 30 days after it was saved,
and the Daily could only say that the handoff was held.

It prints names and dates, never a value. It cannot renew a token.

Usage: check_credential_expiry.py SECRET_NAME [SECRET_NAME ...]
"""
from __future__ import annotations

import http.client
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

WARN_DAYS = 14
RETRY_DELAYS = (5, 20, 60)
EXPIRY = "github-authentication-token-expiration"
PUBLIC = "VSSpowerlifting/IndoPacificRecord"
PRIVATE = "VSSpowerlifting/ipr-source-evidence-private"
#: Secret name -> (repository it must reach, its one permission, what stops without it).
CREDENTIALS = {
    "VIETNAM_PRIVATE_PROVENANCE_TOKEN": (
        PRIVATE, "Contents: read",
        "new Vietnam links and explanations do not reach the site"),
    "IPR_DAILY_OUTPUT_READ_TOKEN": (
        PRIVATE, "Contents: read",
        "new machine explanations, and Singapore, Japan Coast Guard, USCC and Global "
        "Times items, do not reach the site"),
    "IPR_KOREA_PRIVATE_READ_TOKEN": (
        PRIVATE, "Contents: read",
        "new South Korean links and original texts do not reach the site"),
    "IPR_PUBLIC_BRIDGE_TOKEN": (
        PUBLIC, "Actions: write",
        "new AFP, Kemhan, NSC and DAPA links do not reach the site"),
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def ask(repository, token, opener=None, sleep=time.sleep):
    """(HTTP status, expiry header or None); (None, reason) when GitHub never answered."""
    opener = opener or urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(
        "https://api.github.com/repos/" + repository,
        headers={"Accept": "application/vnd.github+json", "Authorization": "Bearer " + token,
                 "User-Agent": "IPR-Credential-Expiry/1", "X-GitHub-Api-Version": "2022-11-28"})
    for delay in (*RETRY_DELAYS, None):
        try:
            with opener.open(request, timeout=15) as answer:
                return answer.status, answer.headers.get(EXPIRY)
        except urllib.error.HTTPError as exc:
            limited = exc.code == 403 and (exc.headers.get("retry-after") is not None
                                           or exc.headers.get("x-ratelimit-remaining") == "0")
            if exc.code < 500 and exc.code != 429 and not limited:
                return exc.code, None
            why = "HTTP %d" % exc.code
        except (OSError, http.client.HTTPException) as exc:
            why = type(exc).__name__
        if delay is not None:
            sleep(delay)
    return None, why


def expires(header):
    """GitHub writes "2027-02-15 03:24:14 UTC" or the same with a numeric offset."""
    text = header.strip()
    if text.endswith(" UTC"):
        text = text[:-4] + " +0000"
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S %z").astimezone(timezone.utc)


def judge(name, status, header, now):
    """(whether it needs the owner, one sentence)."""
    repository, permission, stops = CREDENTIALS[name]
    renew = ("Save a new fine-grained token for %s with %s as the secret %s. Until then %s."
             % (repository, permission, name, stops))
    if status is None:
        return True, "%s could not be checked: GitHub did not answer (%s)." % (name, header)
    if status == 0:
        return True, "%s is not saved. %s" % (name, renew)
    if status == 401:
        return True, "%s no longer works: GitHub refused it as expired or revoked. %s" % (name, renew)
    if status != 200:
        return True, "%s cannot reach %s (HTTP %d). %s" % (name, repository, status, renew)
    if not header:
        return False, "%s works and states no expiry date." % name
    try:
        end = expires(header)
    except ValueError:
        return True, "%s works, but its expiry date could not be read." % name
    days = (end - now).days
    if days <= WARN_DAYS:
        return True, "%s runs out on %s, in %d day(s). %s" % (
            name, end.strftime("%Y-%m-%d %H:%M UTC"), max(days, 0),
            renew.replace("Until then", "After that date"))
    return False, "%s works until %s, %d days away." % (name, end.strftime("%Y-%m-%d"), days)


def main(argv=None, environ=os.environ, ask=ask, now=None) -> int:
    names = sys.argv[1:] if argv is None else argv
    if not names or set(names) - set(CREDENTIALS):
        print("usage: check_credential_expiry.py SECRET_NAME [SECRET_NAME ...]", file=sys.stderr)
        return 2
    now = now or datetime.now(timezone.utc)
    failed = False
    for name in names:
        token = environ.get(name, "")
        status, header = ask(CREDENTIALS[name][0], token) if token else (0, None)
        bad, text = judge(name, status, header, now)
        failed = failed or bad
        print(("::error title=GitHub token needs the owner::" if bad else "") + text)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
