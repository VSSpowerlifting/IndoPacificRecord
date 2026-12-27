"""What a reader can open from each desk, derived from the published projection.

Three facts about a desk used to share one registry status, and they come
apart on half the desks:

  * whether its originals enter the archive corpus (`articles`) -- a governance
    decision, declared in `desks/registry.json`;
  * whether one of its publishers refuses collection -- a fact about that
    publisher, declared per source in the registry's `source_restrictions`;
  * what IPR has actually published for it -- a fact about the build.

Home, Desks and Coverage read the first as if it were the third, so a desk
holding hundreds of published official links and machine explanations was
reported as holding "no public records". This module computes the third from
the Archive projection itself (`archive_research.build_index`), the same rows
the Archive page lists, so no surface can call a desk empty while the Archive
lists its material, and none can claim material the Archive does not hold.

`current_refusal` is the one fact here that comes from stored run results: the
second point above, for a publisher that began to refuse after it was declared.

It reads no database, registry or flag, and it selects nothing for importance.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional

from core.collection.status import is_success

#: Archive record types that stand for an official publication. Briefs, dossiers,
#: reviewed translations/analyses and independently cited links are IPR or
#: third-party material: they are never evidence that a desk publishes
#: official material, and never counted as it.
COMPONENTS = (
    ("archive_record", "archive record", "archive records"),
    ("preserved_original", "licensed original text", "licensed original texts"),
    ("machine_explanation", "machine explanation", "machine explanations"),
    ("official_link", "official link", "official links"),
)
_KINDS = frozenset(kind for kind, _one, _many in COMPONENTS)

#: Stored results in which the publisher's site turned the collector away.
#: `disallowed_redirect` is not one: the collectors store it for a redirect or an
#: address that IPR itself does not follow, which refuses nothing.
REFUSAL_RESULTS = frozenset({"access_challenged", "auth_failure"})

#: The reader-facing state of a desk that publishes official material without
#: adding to the article corpus. It is computed, so it is not a registry status.
PUBLISHING = "publishing"


@dataclass(frozen=True)
class DeskAvailability:
    """One desk's published official material, counted from the projection."""

    desk: str
    counts: Mapping[str, int] = field(default_factory=dict)
    #: The newest dated projection record of each component that has one.
    newest: Mapping[str, dict] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    @property
    def beside_records(self) -> int:
        """Published items that are not archive records."""
        return self.total - self.counts.get("archive_record", 0)

    @property
    def newest_date(self) -> Optional[str]:
        return max((r["date"] for r in self.newest.values()), default=None)

    @property
    def components(self) -> List[dict]:
        """Non-empty components in fixed order, with a label that agrees in number."""
        return [{"kind": kind, "count": self.counts[kind],
                 "label": one if self.counts[kind] == 1 else many}
                for kind, one, many in COMPONENTS if self.counts.get(kind)]

    @property
    def state_label(self) -> str:
        """The publishing state in words, naming only components that exist.

        Archive records are never named: a desk that still adds them is not in
        this state, and one that stopped keeps them without publishing more.
        """
        names = [many for kind, _one, many in COMPONENTS
                 if kind != "archive_record" and self.counts.get(kind)]
        if not names:
            raise ValueError("a desk with nothing published has no publishing state")
        # Links first: every explanation is bound to one.
        names.reverse()
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return "Publishing " + joined


def current_refusal(results) -> Optional[dict]:
    """The refusal a source's stored results end in, or None.

    `results` are (status, run start) pairs, oldest first. Only a successful
    result ends a refusal. Any other failure, such as a listing that could not
    be read, does not show that the site answers again: it neither ends nor
    extends one.
    """
    dates = []
    for status, started in reversed(list(results)):
        if status in REFUSAL_RESULTS:
            dates.append(started[:10])
        elif is_success(status):
            break
    return {"since": dates[-1], "last": dates[0], "count": len(dates)} if dates else None


def desk_availability(records, desks) -> Dict[str, DeskAvailability]:
    """{desk slug: DeskAvailability} for every named desk, empty ones included.

    `records` are the projection's records. One the projection attributes to
    several desks counts once on each, as the Archive's desk filter lists it.
    An official item attributed to no desk is not guessed onto one.
    """
    counts = {slug: Counter() for slug in desks}
    newest: Dict[str, Dict[str, dict]] = {slug: {} for slug in desks}
    for record in records:
        kind = record["record_type"]
        if kind not in _KINDS:
            continue
        for slug in record["desks"]:
            if slug not in counts:
                continue
            counts[slug][kind] += 1
            held = newest[slug].get(kind)
            # An undated item still counts; it is never called the newest.
            if record["date"] and (held is None or
                                   (record["date"], record["id"]) > (held["date"], held["id"])):
                newest[slug][kind] = record
    return {slug: DeskAvailability(desk=slug, counts=dict(counts[slug]), newest=newest[slug])
            for slug in desks}
