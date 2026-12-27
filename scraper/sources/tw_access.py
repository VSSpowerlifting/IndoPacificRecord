"""Check the Taiwan research desk's exact routes from the nightly page worker.

A robots observation is not an access grant, a publication, or a successful
collection. No release URLs, attachment links or article bodies are fetched.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from scraper.sources.desk_shadow_http import (
    ListingShadowAdapter, Refused, USER_AGENT, robots_allows, robots_policy,
)
from scraper.sources.robots_prefix import can_fetch


@dataclass(frozen=True)
class Route:
    slug: str
    name: str
    url: str


ROUTES = (
    Route("tw_cga", "Coast Guard news",
          "https://www.cga.gov.tw/GipOpen/wSite/lp?ctNode=650&mp=999"),
    Route("tw_mpb", "Notices to mariners",
          "https://www.motcmpb.gov.tw/Home/Node?nodeId=17&siteId=1"),
    Route("tw_mpb_open", "Bureau open dataset 179037",
          "https://aton.motcmpb.gov.tw/navmark/get_notice_opendata"),
)
WORKFLOW = ("VSSpowerlifting/ipr-source-evidence-private/"
            ".github/workflows/public_corpus_backup.yml@refs/heads/main")


class AccessCheck(ListingShadowAdapter):
    """Use the shared collector's identification, transport and denial handling."""
    ROBOTS_TIMEOUT = 12

    def check(self, routes):
        self.host = urlsplit(self.source.url).hostname
        try:
            raw = self._request("https://" + self.host + "/robots.txt", robots=True)
            if self.robots_status == "absent":
                return ["No rules file (HTTP 404 or 410)."] * len(routes)
            if not any(line.lower().strip().startswith("user-agent:") for line in raw.splitlines()):
                return ["Unrecognized rules file."] * len(routes)
            rules, _ = robots_policy(raw)
            return ["No matching block in the rules." if
                    (robots_allows(rules, route.url)
                     and can_fetch(raw.splitlines(), USER_AGENT, route.url))
                    else "Blocked by the publisher’s rules." for route in routes]
        except Refused as exc:
            return ["Could not verify rules (%s)." % exc.status] * len(routes)
        finally:
            self.evidence.clear()
            self.session.close()


def access_lines():
    """One robots request per host, no fallback, no publisher text in the page."""
    by_host = {}
    for route in ROUTES:
        by_host.setdefault(urlsplit(route.url).hostname, []).append(route)
    lines = []
    for routes in by_host.values():
        try:
            results = AccessCheck(routes[0]).check(routes)
        except Exception:
            results = ["Rules check unavailable."] * len(routes)
        lines.extend("- %s — %s" % (r.name, status)
                     for r, status in zip(routes, results))
    return lines


def editor_checks():
    # Neither a local render nor pull-request tests make publisher requests.
    if (os.getenv("GITHUB_WORKFLOW_REF") != WORKFLOW or
            os.getenv("GITHUB_EVENT_NAME") not in ("schedule", "workflow_dispatch")):
        return []
    return access_lines()
