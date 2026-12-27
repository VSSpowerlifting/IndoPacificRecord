"""Public-component projection for China families whose publishers restrict republication.

Determination and evidence:
``docs/engineering/CHINA_SOURCE_USE_DETERMINATION_2026-12.md``.

Three China source families carry an explicit publisher notice against
reprinting, excerpting, mirroring or downloading their content without the
publisher's authorization. For every record of one of those families, the
rendered public site does not reproduce the stored body. The Record keeps its
official link, issuer, publication date, IPR record ID, citation, machine
headline and the labelled machine summary.

History: from 2 December 2026 (#1135) the projection applied only to rows
first stored at or after ``NEW_ROWS_WITHHELD_FROM_UTC``. The founder's
5 December 2026 directive (D7) extended it to the rows stored before that
instant, so the first-stored time no longer decides anything here.

Scope and limits, stated plainly:

* Render-time only. The stored row, its ``content_hash``, record id, URL and
  every other database value are unchanged. The tracked public
  ``pla_watch.db`` still receives the body at collection, so this does not
  stop distribution through that file or Git history.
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

#: The instant from which #1135 first withheld new rows (``articles.scraped_at``
#: is UTC, set once at insert). Kept as a historical marker only: since the
#: 5 December 2026 extension every row of a restricted family is withheld,
#: whenever it was stored.
NEW_ROWS_WITHHELD_FROM_UTC = "2026-12-02 00:00:00"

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


def body_withheld_notice(source_slug, scraped_at=None):
    """The publisher notice when this record's body must not be rendered, else None.

    Every row of a restricted family is in scope, whatever its first-stored
    time. ``scraped_at`` is accepted for the caller's convenience and ignored.
    """
    del scraped_at
    return RESTRICTED_FAMILIES.get(source_slug)
