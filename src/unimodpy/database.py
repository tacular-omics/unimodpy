"""Lookup class for UNIMOD entries."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path

from unimodpy._mass import (
    WHERE_ANY_C,
    WHERE_ANY_N,
    WHERE_ANYWHERE,
    WHERE_PROTEIN_C,
    WHERE_PROTEIN_N,
    MassIndex,
    Slot,
)
from unimodpy._obo_escape import unescape_obo
from unimodpy.errors import UnimodError, UnimodKeyError
from unimodpy.models import Position, Site, UnimodEntry

_WHERE = {
    Position.ANYWHERE: WHERE_ANYWHERE,
    Position.ANY_N_TERM: WHERE_ANY_N,
    Position.ANY_C_TERM: WHERE_ANY_C,
    Position.PROTEIN_N_TERM: WHERE_PROTEIN_N,
    Position.PROTEIN_C_TERM: WHERE_PROTEIN_C,
}


def _slots(entry: UnimodEntry) -> tuple[Slot, ...]:
    """Where ``entry`` may sit, for search_mass: one slot per specificity (hidden ones too)."""
    return tuple((frozenset({str(s.site)}), _WHERE.get(s.position, WHERE_ANYWHERE)) for s in entry.specificities)


# Joins the lowercased search fields of one entry. A query without this character can
# only match inside one field, so one substring test replaces one test per field.
_SEP = "\x00"


def _fields(entry: UnimodEntry, *, comment: bool = False, references: bool = False) -> list[str]:
    """Return the lowercased name, definition and synonyms of ``entry``: the fields search() looks in.

    ``comment`` and ``references`` append the comment and the definition references, after the others.

    The references are appended with OBO's escapes removed, and in that spelling only. UNIMOD keeps
    a citation URL as ``URL:http\\://www.unimod.org/...``, which is not how anyone would type it, so
    the searchable text is ``URL:http://www.unimod.org/...``. One spelling per citation.
    """
    fields = [entry.name.lower(), entry.definition.lower(), *(s.lower() for s in entry.synonyms)]
    if comment and entry.comment:
        fields.append(entry.comment.lower())
    if references and entry.definition_ref:
        fields.append(unescape_obo(entry.definition_ref).lower())
    return fields


def _haystack(entry: UnimodEntry) -> str:
    """Return ``_fields(entry)`` joined by ``_SEP``."""
    return _SEP.join(_fields(entry))


class UnimodDatabase:
    """In-memory lookup table for UNIMOD entries.

    Supports lookup by integer ID, "UNIMOD:N" string, bare numeric string,
    or case-insensitive name.

    Raises:
        UnimodError: two entries share an id.
    """

    def __init__(self, entries: Iterable[UnimodEntry], *, header_lines: tuple[str, ...] = ()) -> None:
        self._entries: list[UnimodEntry] = []
        self._by_id: dict[int, UnimodEntry] = {}
        self._by_name_lower: dict[str, UnimodEntry] = {}
        self.header_lines: tuple[str, ...] = header_lines

        for entry in entries:
            if entry.id in self._by_id:
                raise UnimodError(f"duplicate id UNIMOD:{entry.id} ({self._by_id[entry.id].name!r} and {entry.name!r})")
            self._entries.append(entry)
            self._by_id[entry.id] = entry
            # Duplicate names: the first entry keeps the name (see get_by_name).
            self._by_name_lower.setdefault(entry.name.lower(), entry)

        # (entry, lowercased name/definition/synonyms joined by _SEP), in file order, for search().
        self._haystacks: list[tuple[UnimodEntry, str]] = [(e, _haystack(e)) for e in self._entries]
        self._mass_index: MassIndex[UnimodEntry] | None = None
        # site value ("S", "N-term") -> entries with a specificity there, in file order.
        self._by_site: dict[str, list[UnimodEntry]] = {}
        for e in self._entries:
            for site in dict.fromkeys(str(s.site) for s in e.specificities):
                self._by_site.setdefault(site, []).append(e)
        # classification value ("Isotopic label") -> entries with a specificity so
        # classified, each entry once, in file order.
        self._by_classification: dict[str, list[UnimodEntry]] = {}
        for e in self._entries:
            for classification in dict.fromkeys(str(s.classification) for s in e.specificities):
                self._by_classification.setdefault(classification, []).append(e)

    def get_by_id(self, id: int | str) -> UnimodEntry | None:
        """Return the entry for the given ID, or None if not found.

        Accepts an integer, a bare numeric string ("1"), or a full
        UNIMOD identifier string ("UNIMOD:1", case-insensitive). Anything
        else, including an unparseable string and ``bool``, returns None.
        """
        if isinstance(id, bool):
            return None
        if isinstance(id, str):
            cleaned = id.strip().upper().removeprefix("UNIMOD:")
            # Plain ASCII digits only: int() would also accept "1_0", "+1" and non-ASCII digits.
            if not (cleaned.isascii() and cleaned.isdigit()):
                return None
            n = int(cleaned)
        elif isinstance(id, int):
            n = id
        else:
            return None
        return self._by_id.get(n)

    def get_by_name(self, name: str) -> UnimodEntry | None:
        """Return the entry whose name matches (case-insensitive), or None.

        If several entries share a name, the first one in file order wins.
        A non-``str`` argument returns None.
        """
        if not isinstance(name, str):
            return None
        return self._by_name_lower.get(name.lower())

    def search(
        self, query: str, *, include_comment: bool = False, include_references: bool = False
    ) -> list[UnimodEntry]:
        """Return all entries where query appears in name, definition, or any synonym.

        With ``include_comment`` or ``include_references``, also in ``comment`` or in
        ``definition_ref``.

        Comparison is case-insensitive substring matching. Results are in file order (not ranked).
        A non-``str`` query returns ``[]``.

        Args:
            query: the text to look for.
            include_comment: also search the entry's ``comment`` (default ``False``).
            include_references: also search ``definition_ref``, the citations of the definition
                such as ``"RESID:AA0048, PMID:11999733"`` (default ``False``). The citations are
                searched with OBO's escapes removed, so a URL is matched as ``http://...`` and not
                as the ``http\\://...`` that OBO stores.

        With both flags off, only name, definition and synonyms are searched.
        """
        if not isinstance(query, str):
            return []
        q = query.lower()
        if include_comment or include_references:
            return [
                e
                for e in self._entries
                if any(q in f for f in _fields(e, comment=include_comment, references=include_references))
            ]
        if _SEP in q:
            # Rare: the query could span two joined fields, so test each field.
            return [e for e in self._entries if any(q in f for f in _fields(e))]
        return [entry for entry, haystack in self._haystacks if q in haystack]

    def search_mass(
        self,
        delta: float,
        *,
        tolerance: float = 0.01,
        tolerance_unit: str = "da",
        site: str | None = None,
        position: str | None = None,
    ) -> list[tuple[UnimodEntry, float]]:
        """Return ``(entry, error)`` pairs whose delta mass is within ``tolerance`` of ``delta``.

        The mass is the monoisotopic delta mass, ``delta_mono_mass``.
        ``error`` is ``delta - mass`` in Da (positive when ``delta`` is heavier). Pairs are
        sorted by ``abs(error)``, ties in mass order then database order. Entries without
        ``delta_mono_mass`` are skipped. The mass index is sorted once, on the first call, and
        searched with bisect.

        Args:
            delta: Observed monoisotopic mass shift in Da; may be negative.
            tolerance: Window half-width in Da; both edges are inclusive (with a 1e-9 relative
                slack for float rounding), and ``0`` means an exact match.
            tolerance_unit: Only ``"da"`` (the default), exact and lowercase; anything else raises.
                ppm is not offered: a ppm window on a delta mass is ill-defined (relative
                to the delta, or to the modified peptide's mass?). The keyword is kept so
                the call matches ``tacular.tolerance``; other units may be added later.
            site: Residue letter(s) the modification sits on, e.g. ``"S"`` or ``"STY"``
                (any of them), or ``"N-term"`` / ``"C-term"`` for a terminus modification.
                Several letters mean any of them (``get_by_site`` takes exactly one residue).
                Matched against each specificity's site, hidden ones included. A terminus
                specificity (site ``N-term``) also matches a residue query whenever
                ``position`` leaves that terminus open, including when ``position`` is
                omitted: any residue can sit at a terminus.
            position: Where the modified residue was observed: ``"anywhere"`` (inside the
                sequence), ``"peptide n-term"``, ``"peptide c-term"``, ``"protein n-term"``
                or ``"protein c-term"`` (case-insensitive). Keeps entries allowed there;
                a modification allowed anywhere is allowed at a terminus too. Matched against the
                position of the same specificity as ``site``. Passing ``position`` only ever
                removes hits: the result is a subset of the same query without it.

        Raises:
            UnimodError: ``delta`` or ``tolerance`` is not a finite number (or ``tolerance`` < 0),
                or ``tolerance_unit``, ``site`` or ``position`` is not one of the values above.
        """
        if self._mass_index is None:
            self._mass_index = MassIndex((e, e.get_mass(), _slots(e)) for e in self._entries)
        return self._mass_index.search(
            delta, tolerance=tolerance, tolerance_unit=tolerance_unit, site=site, position=position, error=UnimodError
        )

    def get_by_site(self, site: str, *, include_hidden: bool = True) -> list[UnimodEntry]:
        """Return entries with a specificity at ``site``, in file order.

        Hidden specificities count by default. Pass ``include_hidden=False`` to require
        at least one visible specificity at the requested site.

        ``site`` is a residue letter (case-insensitive) or ``"N-term"`` / ``"C-term"``.
        Like psimodpy's ``get_by_origin``; an unknown site or a non-string returns ``[]``.
        Takes exactly one residue; ``search_mass(site=...)`` takes several letters (any of them).
        """
        if not isinstance(site, str):
            return []
        text = site.strip()
        key = {"n-term": Site.N_TERM.value, "c-term": Site.C_TERM.value}.get(text.lower(), text.upper())
        entries = self._by_site.get(key, [])
        if include_hidden:
            return list(entries)
        return [e for e in entries if any(str(s.site) == key and not s.hidden for s in e.specificities)]

    def get_by_classification(self, classification: str) -> list[UnimodEntry]:
        """Return entries with a specificity classified as ``classification``, in file order.

        ``classification`` is a ``Classification`` member or its plain string value
        (for example ``"Isotopic label"``); the two compare equal, since
        ``Classification`` is a ``StrEnum``. Each matching entry appears once, however
        many of its specificities carry the classification. An unknown value or a
        non-string returns ``[]``, matching ``get_by_site``.
        """
        if not isinstance(classification, str):
            return []
        return list(self._by_classification.get(classification, []))

    def get(self, key: object, default: UnimodEntry | None = None) -> UnimodEntry | None:
        """Return ``db[key]``, or ``default`` if it would raise. Never raises."""
        try:
            return self[key]
        except KeyError:
            return default

    def __getitem__(self, key: object) -> UnimodEntry:
        """Return the entry by id (1, "1", "UNIMOD:1") or, failing that, by name
        (case-insensitive). Raise UnimodKeyError (a KeyError) for a missing or non-int/str key."""
        entry = None
        if isinstance(key, int | str):
            entry = self.get_by_id(key)
            if entry is None and isinstance(key, str):
                entry = self.get_by_name(key)
        if entry is None:
            raise UnimodKeyError(key)
        return entry

    def __contains__(self, key: object) -> bool:
        """Return True if ``db[key]`` would succeed, or if key is an entry in this database."""
        if isinstance(key, UnimodEntry):
            return self._by_id.get(key.id) == key
        return self.get(key) is not None

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[UnimodEntry]:
        return iter(self._entries)

    def write_tsv(self, path: Path | str, *, delimiter: str = "\t") -> Path:
        """Serialize all entries to a tab-separated file. Pass ``delimiter=','`` for CSV."""
        from unimodpy._tabular import write_tsv

        return write_tsv(self._entries, path, delimiter=delimiter)

    def write_obo(self, path: Path | str) -> Path:
        """Serialize all entries to UNIMOD OBO format."""
        from unimodpy._obo_writer import write_obo

        return write_obo(self._entries, path, header_lines=self.header_lines)
