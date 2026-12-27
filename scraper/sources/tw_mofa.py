"""Taiwan MOFA English. Only corroborated first-party link metadata leaves memory."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from lxml import etree

from scraper.sources.desk_shadow_http import ListingShadowAdapter, USER_AGENT, robots_policy
from scraper.sources.robots_prefix import can_fetch

FAMILY = "tw_mofa_en"
ISSUER = "Ministry of Foreign Affairs, Republic of China (Taiwan)"
ROOT = "https://en.mofa.gov.tw/"
NOTICE = ROOT + "cp.aspx?n=1390"
NOTICE_HASH = "af82802b33124ad82f9baa7d789aaf2c6e1abcefbd7b51e0b3a4432478740681"
TAIPEI = timezone(timedelta(hours=8))
CHANNELS = {
    "1329": ("Press Releases", "272", "3273AA376FB01416"),
    "1330": ("Statements and Responses", "274", "E57623EED610E7DF"),
}
LINK = re.compile(re.escape(ROOT) + r"News_Content\.aspx\?n=(1329|1330)&s=([1-9][0-9]{1,9})")


class Hold(ValueError):
    """Fixed codes only, including on a malformed publisher response."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def normalized(text):
    return " ".join((text or "").split())


def validate(row, today):
    if set(row) != {"title", "date", "url"}:
        raise Hold("unexpected_fields")
    link = LINK.fullmatch(row["url"])
    title = row["title"]
    day = row["date"]
    if not link or not (1 <= len(title) <= 512) or normalized(title) != title or re.search(
            r"[<>\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]|https?://", title, re.I):
        raise Hold("invalid_link_or_title")
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", day) or day > today:
        raise Hold("invalid_date")
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        raise Hold("invalid_date") from None
    return "tw-mofa-" + link[1] + "-" + link[2]


def check_notice(html):
    soup = BeautifulSoup(html, "html.parser")
    label = soup.find(string=lambda t: t and "License Grant and Scope" in t)
    block = label.find_parent("div") if label else None
    if not block or digest(normalized(block.get_text(" ", strip=True)).encode()) != NOTICE_HASH:
        raise Hold("licence_changed")


def endpoints(category):
    _, sms, sn = CHANNELS[category]
    return ROOT + f"News.aspx?n={category}&sms={sms}", ROOT + "OpenData.aspx?SN=" + sn


def matches(category, html, payload, today):
    """The ministry lists two sets of releases. Never follow an item link."""
    index, feed = endpoints(category)
    soup = BeautifulSoup(html, "html.parser")
    if not any(urljoin(index, a["href"]) == feed for a in soup.select("a[href]")):
        raise Hold("feed_unlinked")
    listed = {}
    for a in soup.select('a[href*="News_Content.aspx"]'):
        url = urljoin(index, a["href"])
        tr = a.find_parent("tr")
        stamp = tr.select_one("td") if tr else None
        if not stamp or url in listed or not LINK.fullmatch(url) or LINK.fullmatch(url)[1] != category:
            raise Hold("index_shape")
        listed[url] = (stamp.get_text(strip=True), normalized(a.get_text()))
    if not 1 <= len(listed) <= 50 or b"<!DOCTYPE" in payload.upper():
        raise Hold("invalid_listing")
    try:
        root = etree.fromstring(payload, etree.XMLParser(
            resolve_entities=False, no_network=True, load_dtd=False))
    except etree.XMLSyntaxError:
        raise Hold("invalid_xml") from None
    if (root.getroottree().docinfo.doctype or root.tag != "rss" or len(root.findall("channel")) != 1
            or root.findtext("channel/title") != ISSUER + "-" + CHANNELS[category][0]):
        raise Hold("wrong_channel")
    items = root.findall("channel/item")
    if not 1 <= len(items) <= 100:
        raise Hold("unexpected_item_count")
    seen, verified = set(), []
    for item in items:
        if any(len(item.findall(k)) != 1 or len(item.find(k)) for k in ("link", "title", "pubDate")):
            raise Hold("ambiguous_item")
        url = item.findtext("link")
        if url in seen or not LINK.fullmatch(url) or LINK.fullmatch(url)[1] != category:
            raise Hold("unexpected_item_link")
        seen.add(url)
        if url not in listed:
            continue
        # Do not import syndicated contributions or separately credited works.
        if any(item.find(k) is not None for k in ("source", "author", "copyright", "enclosure")):
            continue
        try:
            stamp = parsedate_to_datetime(item.findtext("pubDate"))
            if stamp.tzinfo is None:
                raise ValueError
            day = stamp.astimezone(TAIPEI).date().isoformat()
        except (TypeError, ValueError, OverflowError):
            raise Hold("invalid_timestamp") from None
        title = normalized(item.findtext("title"))
        if (day, title) == listed[url]:
            row = {"title": title, "date": day, "url": url}
            validate(row, today)
            verified.append(row)
    if not verified:
        raise Hold("no_corroborated_entries")
    return verified, {"listed": len(listed), "matched": len(verified),
                      "held": len(listed) - len(verified), "feed_sha256": digest(payload),
                      "index_sha256": digest(html.encode())}


class Ministry(ListingShadowAdapter):
    host = "en.mofa.gov.tw"

    def __init__(self, **kwargs):
        from core.manifests import load_manifest
        from pathlib import Path
        desk = load_manifest(Path(__file__).resolve().parents[2] / "desks/taiwan/manifest.json")
        source, = desk.sources
        if (not source.enabled or source.slug != FAMILY or source.language_tag != "en"
                or source.base_url != ROOT.rstrip("/") or source.access_method != "manual"
                or list(source.listing_endpoints) != [endpoints(k)[1] for k in CHANNELS]):
            raise Hold("unapproved_source")
        super().__init__(source, **kwargs)

    def accepted_document_types(self):
        return ("application/rss+xml", "application/xml", "text/xml")

    def collect(self):
        try:
            raw = self._request(ROOT + "robots.txt", robots=True)
            if self.rules is None:
                if not re.search(r"(?im)^\s*user-agent\s*:\s*\S", raw):
                    raise Hold("unknown_rules")
                self.rules, self.delay = robots_policy(raw)
                if self.delay > 60:
                    raise Hold("delay_exceeds_budget")
            for url in [NOTICE] + [url for key in CHANNELS for url in endpoints(key)]:
                if not can_fetch(raw.splitlines(), USER_AGENT, url):
                    raise Hold("publisher_restriction")
            check_notice(self._request(NOTICE))
            today = datetime.now(TAIPEI).date().isoformat()
            rows, report = [], {}
            for key in CHANNELS:
                index, feed = endpoints(key)
                batch, report[key] = matches(key, self._request(index),
                                             self._request(feed, binary=True), today)
                rows.extend(batch)
                self.evidence.clear()
            return rows, report
        finally:
            self.evidence.clear()
            self.session.close()
