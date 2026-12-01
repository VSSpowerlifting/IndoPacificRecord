"""Public-component projection for China families whose publishers restrict republication.

Determination and evidence:
``docs/engineering/CHINA_SOURCE_USE_DETERMINATION_2026-12.md``.

Three China source families carry an explicit publisher notice against
reprinting, excerpting, mirroring or downloading their content without the
publisher's authorization. For a record of one of those families that was
first stored at or after ``BODY_WITHHELD_FROM_UTC``, the rendered public site
does not reproduce the stored body. The Record keeps its official link,
issuer, publication date, IPR record ID, citation, machine headline and the
labelled machine summary.

Scope and limits, stated plainly:

* Render-time only. The stored row, its ``content_hash``, record id, URL and
  every other database value are unchanged. The tracked public
  ``pla_watch.db`` still receives the body at collection, so this does not
  stop distribution through that file or Git history.
* One constant decides the population. Moving ``BODY_WITHHELD_FROM_UTC`` to
  an earlier instant extends the projection to existing rows (a founder
  decision); moving it back reverses it. Nothing is deleted either way.
* ``global_times_mil`` is not listed: the founder recorded standing publisher
  permission for Global Times on 11 November 2026. ``china_mil_online`` is
  not listed: its site shows only a general rights reservation, and whether
  that suffices is a founder decision.
* A blank stored body has nothing to withhold. The site loader projects only
  a non-blank body, so an empty capture is still disclosed and counted as an
  empty capture rather than presented as a publisher hold.
* No collection, model input, retention or spending behaviour changes here.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

#: ``articles.scraped_at`` is the SQLite default ``datetime('now')``: UTC, set
#: once when the row is first inserted and never updated. Records first stored
#: at or after this instant are in scope. It is strictly later than every
#: stored row on the day this projection was written, so a render of the
#: existing corpus is unchanged.
BODY_WITHHELD_FROM_UTC = "2026-12-02 00:00:00"

#: Source slug -> the publisher notice that grounds the restriction, as an
#: English description for the Record page. Exact source-language wording,
#: fetch dates and hashes are in the determination document.
RESTRICTED_FAMILIES = {
    "mod_china": (
        "The Ministry of National Defense website's notice asks that its "
        "content not be reprinted, excerpted or mirrored without the site's "
        "written authorization."),
    "pla_daily": (
        "The China Military Online (81.cn) article-page notice prohibits "
        "downloading and using its news content without an agreement."),
    "xinhua_mil": (
        "Xinhuanet's copyright notice prohibits downloading and using Xinhua "
        "and Xinhuanet news without an agreement."),
}

_STORED_AT = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")


def _first_stored(value):
    """UTC datetime of ``scraped_at``, or None when it cannot be read."""
    if not isinstance(value, str) or not _STORED_AT.match(value):
        return None
    try:
        return datetime.strptime(value[:19].replace("T", " "),
                                 "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _cutover():
    return datetime.strptime(BODY_WITHHELD_FROM_UTC, "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=timezone.utc)


def body_withheld_notice(source_slug, scraped_at):
    """The publisher notice when this record's body must not be rendered, else None.

    Fails closed: a restricted-family row whose first-stored time is missing
    or unreadable is treated as in scope.
    """
    notice = RESTRICTED_FAMILIES.get(source_slug)
    if notice is None:
        return None
    stored = _first_stored(scraped_at)
    if stored is None or stored >= _cutover():
        return notice
    return None
