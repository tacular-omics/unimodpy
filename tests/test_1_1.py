"""1.1 additions: precomputed search, ``load(cache=True)``, lazy urllib, typed lookup errors."""

from __future__ import annotations

import dataclasses
import subprocess
import sys

import pytest
from hypothesis import given
from hypothesis import strategies as st

import unimodpy
from unimodpy import UnimodDatabase, UnimodError, UnimodKeyError, UnimodParseError, load
from unimodpy.parser import _load_bundled


def _old_search(db: UnimodDatabase, query: object) -> list:
    """The 1.0 search() algorithm, kept verbatim as the reference for equivalence tests."""
    if not isinstance(query, str):
        return []
    q = query.lower()
    return [
        entry
        for entry in db
        if q in entry.name.lower() or q in entry.definition.lower() or any(q in s.lower() for s in entry.synonyms)
    ]


# ---------------------------------------------------------------- search


def _queries(db: UnimodDatabase) -> list[str]:
    qs = [
        "",
        " ",
        "phospho",
        "PHOSPHO",
        "Phospho",
        "acetyl",
        "methyl",
        "-",
        "(",
        "l-",
        "xyz-no-match",
        "\x00",
        "a\x00b",
    ]
    for i, entry in enumerate(db):
        if i % 7:
            continue
        name = entry.name
        qs += [name, name.upper(), name[:3], name[len(name) // 2 :], name[1:-1]]
        if entry.synonyms:
            qs.append(entry.synonyms[0][:5])
        if entry.definition:
            qs.append(entry.definition[-6:])
    return qs


def test_search_matches_1_0_algorithm_on_bundled_data(db: UnimodDatabase) -> None:
    for q in _queries(db):
        assert db.search(q) == _old_search(db, q), q


@pytest.mark.parametrize("query", [None, 1, b"phospho", ["phospho"]])
def test_search_non_str_query_still_empty(db: UnimodDatabase, query: object) -> None:
    assert db.search(query) == []  # type: ignore[arg-type]


@given(st.text(max_size=6))
def test_search_matches_1_0_algorithm_property(db: UnimodDatabase, query: str) -> None:
    assert db.search(query) == _old_search(db, query)


def test_search_does_not_match_across_fields(db: UnimodDatabase) -> None:
    entry = next(iter(db))
    small = UnimodDatabase([entry])
    a, b = entry.name.lower(), entry.definition.lower()
    spanning = a[-2:] + b[:2]
    assert small.search(spanning) == _old_search(small, spanning)
    assert small.search(a[-2:] + "\x00" + b[:2]) == []


def test_search_with_nul_in_a_field_and_query(db: UnimodDatabase) -> None:
    entry = dataclasses.replace(next(iter(db)), name="odd\x00name")
    small = UnimodDatabase([entry])
    assert small.search("d\x00n") == [entry] == _old_search(small, "d\x00n")
    assert small.search("odd") == [entry]


def test_search_returns_fresh_list(db: UnimodDatabase) -> None:
    first = db.search("phospho")
    first.clear()
    assert db.search("phospho")


# ---------------------------------------------------------------- get_by_site


def test_get_by_site_include_hidden(db: UnimodDatabase) -> None:
    entries = db.get_by_site("S")
    visible = db.get_by_site("S", include_hidden=False)
    assert len(entries) == 435
    assert entries == db.get_by_site("S", include_hidden=True)
    assert len(visible) == 2
    assert [(e.id, e.name) for e in visible] == [(21, "Phospho"), (40, "Sulfo")]
    assert visible == [e for e in entries if e in visible]


@pytest.mark.parametrize("site", ["zz", None])
def test_get_by_site_visible_unknown_is_empty(db: UnimodDatabase, site: object) -> None:
    assert db.get_by_site(site, include_hidden=False) == []  # type: ignore[arg-type]


# ---------------------------------------------------------------- load(cache=True)


def test_load_cache_returns_one_shared_database() -> None:
    _load_bundled.cache_clear()
    a = load(cache=True)
    b = load(cache=True)
    assert a is b
    assert len(a) == len(load())


def test_load_default_is_uncached() -> None:
    assert load() is not load()
    assert load() is not load(cache=True)


def test_load_cache_clear_reparses() -> None:
    a = load(cache=True)
    _load_bundled.cache_clear()
    assert load(cache=True) is not a


def test_load_cache_rejects_source_and_refresh(tmp_path) -> None:
    with pytest.raises(ValueError, match="cache=True"):
        load(tmp_path / "x", cache=True)
    with pytest.raises(ValueError, match="cache=True"):
        load(refresh=True, cache=True)


# ---------------------------------------------------------------- lazy urllib


def test_import_does_not_import_urllib_request() -> None:
    code = "import sys, unimodpy; assert 'urllib.request' not in sys.modules, 'urllib.request imported'"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_download_module_urllib_attribute_resolves_lazily() -> None:
    import urllib.request

    from unimodpy import _download

    assert _download.urllib is urllib
    assert _download.urllib.request is urllib.request
    with pytest.raises(AttributeError):
        _download.no_such_attribute  # noqa: B018


# ---------------------------------------------------------------- errors


def test_error_base_is_unchanged_from_1_0() -> None:
    assert UnimodError.__bases__ == (Exception,)
    assert not issubclass(UnimodError, ValueError)
    assert not issubclass(UnimodKeyError, ValueError)
    assert issubclass(UnimodParseError, UnimodError)
    assert issubclass(UnimodParseError, ValueError)


def test_key_error_hierarchy() -> None:
    assert issubclass(UnimodKeyError, UnimodError)
    assert issubclass(UnimodKeyError, KeyError)
    assert issubclass(UnimodKeyError, LookupError)
    assert unimodpy.UnimodKeyError is UnimodKeyError
    assert "UnimodKeyError" in unimodpy.__all__


@pytest.mark.parametrize("key", ["no-such-entry-xyz", 99999999, "", 1.5, None])
def test_getitem_miss_raises_typed_key_error(db: UnimodDatabase, key: object) -> None:
    with pytest.raises(UnimodKeyError) as info:
        db[key]  # type: ignore[index]
    assert info.value.args == (key,)
    assert str(info.value) == str(KeyError(key))


def test_getitem_miss_caught_by_except_key_error(db: UnimodDatabase) -> None:
    try:
        db["no-such-entry-xyz"]
    except KeyError as exc:
        caught: BaseException = exc
    assert isinstance(caught, UnimodKeyError)


def test_getitem_miss_caught_by_except_pkg_error(db: UnimodDatabase) -> None:
    try:
        db["no-such-entry-xyz"]
    except UnimodError as exc:
        caught: BaseException = exc
    assert isinstance(caught, KeyError)


def test_get_and_contains_still_never_raise(db: UnimodDatabase) -> None:
    sentinel = object()
    assert db.get("no-such-entry-xyz", sentinel) is sentinel  # type: ignore[arg-type]
    assert "no-such-entry-xyz" not in db


def test_getitem_miss_not_caught_by_except_value_error(db) -> None:
    # 1.0 code that wraps db[key] in ``except ValueError`` must still see the miss.
    with pytest.raises(KeyError):
        try:
            db["no-such-entry-xyz"]
        except ValueError:  # pragma: no cover - must not happen
            pytest.fail("except ValueError caught a missing key")
