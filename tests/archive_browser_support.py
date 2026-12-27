"""Shared wait for browser tests that read the Archive's search results."""

# The page first shows server-rendered rows, then checks and parses two indexes
# and replaces them. The network is idle well before that finishes on a slow
# machine, so "networkidle" alone can read the wrong rows. The script marks the
# list it built, including an empty one, and unhides an error when it stops.
# The unfiltered default view keeps its server-rendered rows: nothing to await.
ARCHIVE_SETTLED = """() => document.querySelector('#results [data-from-index]')
  || ['index-error', 'research-error'].some(
       id => { const e = document.getElementById(id); return e && !e.hidden; })
  || [...new URLSearchParams(location.search)].every(
       ([key, value]) => key === 'scope' && value === 'focus')"""


def wait_for_archive(page):
    """Wait until a freshly loaded Archive has finished its search or failed."""
    page.wait_for_function(ARCHIVE_SETTLED)
