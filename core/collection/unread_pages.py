"""Pages a run could not read, as its stored result names them.

A run that read most of its pages is still `ok`, so what it could not read is
named in its `error_detail`. The next run reads those names back: an unread
page is owed, and holds the catch-up window open, until a run reads it or the
source's catch-up bound has gone by since it first failed. After that the window
closes again, so one page that never loads cannot hold it open for ever.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, List, NamedTuple, Optional

#: Upper bound, in days, on a catch-up lookback and on how long a page stays
#: owed, for a source that declares no bound of its own
#: (`PRODUCTION_CATCHUP_MAX_DAYS` on its scraper).
CATCHUP_MAX_LOOKBACK_DAYS = 7

ARTICLES = "listed page(s) could not be read: "
LISTINGS = "listing page(s) could not be read: "
#: Items may be missing for good. None of these notes makes a page owed.
LOST = ("page(s) listed earlier were never read and were not requested by this "
        "run: ")
SHORT = "listing page(s) no longer reached back to the start of the window: "
CLOSED = ("listing page(s) were unread for longer than the catch-up reaches, so "
          "older items listed meanwhile were not requested: ")


class UnreadPage(NamedTuple):
    address: str
    is_listing: bool
    #: The first of the unbroken line of working runs that name this page, or
    #: an earlier one that could not read its listing (`unread_pages`).
    first_run_id: int
    #: Still young enough for the catch-up window to reach it.
    owed: bool


def note(label: str, addresses: List[str]) -> str:
    return "%d %s%s" % (len(addresses), label, " ".join(addresses))


def named(error_detail: Optional[str], label: str = ARTICLES) -> List[str]:
    """The addresses a stored result lists under `label`."""
    return (error_detail or "").partition(label)[2].partition("; ")[0].split()


def unread_pages(runs: Iterable,
                 max_days: int = CATCHUP_MAX_LOOKBACK_DAYS) -> List[UnreadPage]:
    """What the latest of a source's working runs still names as unread.

    `runs` are (id, completed_at, error_detail), newest first. Each address is
    followed back on its own, so a listing that has been down for months does
    not decide how long an article that failed yesterday is owed. `max_days` is
    the source's catch-up bound.

    An article first missed by the run that read a listing again may be as old
    as that listing's outage, which no earlier run could tell. So its
    `first_run_id` is the first run that missed the listing, if the listing was
    still owed. How long the article itself is owed does not change.
    """
    runs = [(run_id, date.fromisoformat(str(completed_at)[:10]),
             dict.fromkeys((address, label == LISTINGS)
                           for label in (ARTICLES, LISTINGS)
                           for address in named(error_detail, label)))
            for run_id, completed_at, error_detail in runs]

    def first(key, at):
        """Where the unbroken line of runs naming `key` began, going back from
        run `at`, and whether `key` was still owed then."""
        start = at
        while start + 1 < len(runs) and key in runs[start + 1][2]:
            start += 1
        return start, (runs[at][1] - runs[start][1]).days < max_days

    found = []
    for key in runs[0][2] if runs else ():
        address, is_listing = key
        start, owed = first(key, 0)
        reach = start
        if not is_listing and start + 1 < len(runs):
            for other in runs[start + 1][2].keys() - runs[start][2].keys():
                began, open_ = first(other, start + 1)
                if other[1] and open_:
                    reach = max(reach, began)
        found.append(UnreadPage(address, is_listing, runs[reach][0], owed))
    return found
