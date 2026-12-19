"""Pages a run could not read, as its stored result names them.

A run that read most of its pages is still `ok`, so what it could not read is
named in its `error_detail`. The next run reads those names back: an unread
page is owed, and holds the catch-up window open, until a run reads it or a
week has gone by since it first failed. After that the window closes again, so
one page that never loads cannot hold it open for ever.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, List, NamedTuple, Optional

#: Upper bound on a catch-up lookback: the window is never wider than
#: [target - 7, target], however long a source has gone uncollected.
CATCHUP_MAX_LOOKBACK_DAYS = 7

ARTICLES = "listed page(s) could not be read: "
LISTINGS = "listing page(s) could not be read: "


class UnreadPage(NamedTuple):
    address: str
    is_listing: bool
    #: The first of the unbroken line of working runs that name this page.
    first_run_id: int
    #: Still young enough for the catch-up window to reach it.
    owed: bool


def note(label: str, addresses: List[str]) -> str:
    return "%d %s%s" % (len(addresses), label, " ".join(addresses))


def named(error_detail: Optional[str], label: str = ARTICLES) -> List[str]:
    """The addresses a stored result lists under `label`."""
    return (error_detail or "").partition(label)[2].partition("; ")[0].split()


def unread_pages(runs: Iterable) -> List[UnreadPage]:
    """What the latest of a source's working runs still names as unread.

    `runs` are (id, completed_at, error_detail), newest first. Each address is
    followed back on its own, so a listing that has been down for months does
    not decide how long an article that failed yesterday is owed.
    """
    open_, found, latest = {}, [], None
    for run_id, completed_at, error_detail in runs:
        day = date.fromisoformat(str(completed_at)[:10])
        names = {(address, label == LISTINGS): None
                 for label in (ARTICLES, LISTINGS)
                 for address in named(error_detail, label)}
        if latest is None:
            latest = day
            open_ = {key: (run_id, day) for key in names}
        for key in list(open_):
            if key in names:
                open_[key] = (run_id, day)
            first_id, first_day = open_[key]
            owed = (latest - first_day).days < CATCHUP_MAX_LOOKBACK_DAYS
            if key not in names or not owed:
                found.append(UnreadPage(*key, first_id, owed))
                del open_[key]
        if not open_:
            break
    found.extend(UnreadPage(*key, first_id, True)
                 for key, (first_id, _) in open_.items())
    return found
