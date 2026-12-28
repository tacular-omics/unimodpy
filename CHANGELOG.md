# Changelog

## [Unreleased]

### Added

- `UnimodDatabase.get_by_classification(classification)`: entries with at least one specificity
  of that classification, each entry once, in file order. It accepts a `Classification` member or
  its plain string value (for example `"Isotopic label"`); an unknown value or a non-string
  returns `[]`, matching `get_by_site`.
- `get_by_site(site, *, include_hidden=True)` now accepts `include_hidden=False` to require at least one visible specificity at the requested site.

## [1.4.0] (2026-12-19)

### Added

- `unimodpy.server.models.UnknownQueryParameterError`, the pydantic wire model for the 422 body
  below (`detail: str`), published in `/openapi.json`.

### Changed

- `dict_composition` and `proforma_formula` on entries and neutral losses parse each distinct
  `delta_composition` string once per process instead of on every access, and `str(entry)`
  parses it once instead of twice. Results are unchanged, each call still returns a fresh dict,
  and an unparseable composition still warns once per access. Thanks to @hunkyukang (#109).

### Fixed

- Every `/api/*` route answers an unknown query parameter with HTTP 422 naming it and listing the
  names that route accepts, instead of returning 200 and ignoring it. A misspelling such as
  `/api/entries?include_hiden=true` used to return the default body with no hint that the name had
  not been read. `/` and `/data.json` stay exempt, because a shared browser link may carry a
  tracking parameter and the page should still open. The MCP endpoint is unchanged: app
  dependencies do not run for a mounted sub-application. This includes a parameter a client
  adds on its own, such as a cache-buster: `/api/entries?_=1700000000` now gets 422 too.
- `/openapi.json` declares that 422 on every `/api/*` route, `/api/health` included. Its body is
  `UnknownQueryParameterError`, `{"detail": "<one sentence>"}`, where `detail` is a string; a route
  with parameters documents it as `anyOf` that and FastAPI's own `HTTPValidationError`, whose
  `detail` is a list. Before, the schema promised only the list shape, and `/api/health` no 422
  at all, so a client generated from it failed to read the unknown-parameter body.
- `GET /api/entries/by-name/{name}` now accepts a name containing `/`, so `Ser/Thr-KDO` (UNIMOD:2022) and
  `DiART6plex116/119` (UNIMOD:1394) can be fetched, with the slash plain or percent-encoded. They returned
  a bare-text 404 before, because the route's `{name}` parameter never spans a `/`. Thanks to
  @ritanjay (#95).

## [1.3.0] (2026-11-16)

### Added

- `search(query, *, include_comment=False, include_references=False)`: the new keywords also search an
  entry's `comment` and its `definition_ref` citations (for example `AA0048`, `PMID:11999733`). The
  citations are searched with OBO's escapes removed, so a URL is matched as `http://...` rather than
  as the `http\://...` that OBO stores. The defaults keep the old behaviour, and the REST and MCP
  search are unchanged.
- `write_tsv` writes six more columns after the existing 17: `definition_ref`, `synonym_scopes`,
  `specificities_spec_num`, `specificities_group`, `specificities_misc_notes` and
  `specificities_neutral_losses`. The last four hold one slot per specificity, in the same order as
  `specificities`, so the neutral losses, notes and group of each rule are no longer dropped from the
  export. `%`, `;` and `|` inside notes and compositions are percent-escaped, and a composition
  escapes `:` as well, so a loss item always splits into exactly five fields. The existing
  columns are unchanged.
- `UnimodEntry.synonym_scopes`, a `tuple[str, ...]` holding the OBO scope token of each entry of
  `synonyms`, by position. Every synonym line in the bundled database is `RELATED`. It defaults to
  `()` for an entry built in code with no recorded scopes.

### Fixed

- The source distribution now carries `llms-full.txt`, which `tests/test_llms_full.py` reads,
  so the shipped test suite runs from an unpacked sdist instead of erroring on the missing file.
- `write_obo` writes each synonym's recorded scope instead of hardcoding `EXACT`, so parsing a
  database and writing it back no longer rewrites the scope of every synonym. A synonym with no
  recorded scope is written as `RELATED`.
- `parse_obo` raises `UnimodParseError` (naming the file) when an OBO source contains
  no `[Term]` block, and `download()` validates fetched bodies before replacing the
  cache file so empty or HTML error responses never populate the cache.
- The Pages JSON export writes both payload files to the repository's `docs/`
  directory even when the script is launched from another working directory.

### Documentation

- `llms-full.txt` describes `synonym_scopes` with the scope the data actually uses: every
  synonym line in the bundled file is `RELATED`, and `RELATED` is also what `write_obo` writes
  for a synonym with no scope recorded.
- Correct seven statements in `llms-full.txt` that no longer matched the code: the covered
  version (now `1.x`), the `/api/health` example version, the `specificities_hidden` column
  in the `write_tsv` list, the missing `synonym_scopes` row in the `UnimodEntry` table, the
  Phospho first-specificity site and visible count, and the file order of the 1 mDa example.
  `tests/test_llms_full.py` now checks the version, export columns, entry fields and Phospho
  example against the code.
- Describe `UnimodEntry.synonym_scopes` in the README API table and in `CLAUDE.md`,
  including the `RELATED` fallback `write_obo` uses for a synonym with no scope
  recorded.
- Document all TSV/CSV export columns, including the aligned specificity flags,
  and check their names and order against the writer in the test suite.

## [1.2.0] (2026-11-06)

### Added

- TSV/CSV export: a `specificities_hidden` column, one `1`/`0` per entry of the
  `specificities` cell and in the same order. Unimod hides most specificities - 2,747 of
  the 2,826 in the bundled file - and the flag was parsed and then dropped on the way out,
  so a reader of the export could not tell which specificities Unimod shows. The column is
  appended, so the existing columns keep their positions. Both cells are split on `"; "`,
  the same delimiter the rest of this export already uses and the one psimodpy uses: no
  formatted specificity contains it (0 of 2,826 - `site:position:classification` leaves no
  room for it) and 686 cells use it as a true delimiter. uniprotptmpy's export uses `" | "`
  instead, because UniProt writes a taxonomic range as `Archaea; taxId:2157`, so there
  `"; "` occurs inside a value. The two delimiters across the sibling exports are
  deliberate; split each export on the one its own header documents.

### Fixed

- `search_mass(..., position=...)` returned hits that the same query without `position`
  did not: a parameter that narrows was adding matches. A terminus specificity (site
  `N-term`, meaning any residue at that terminus) was matched against a residue query only
  when `position` named a terminus, so the least-constrained query was the narrowest one.
  With no `position` both termini are now open, and `position="anywhere"` closes both, so
  passing `position` can only remove hits. Measured over 960 queries (10 deltas x 16 site
  values x the 5 positions and none), 175 of them widened before and none do now.
  This adds hits to queries that pass `site` without `position`:
  `search_mass(42.010565, site="A")` now returns Acetyl, which can sit on an N-terminal
  alanine, where before it returned nothing. No query that passes `position` changes.
- `str()` on a `UnimodEntry` raised `TypeError` when the entry had a monoisotopic delta
  mass but no average mass: the mass line formatted the missing value. It now prints
  whichever of the two masses the entry carries, so an average-only entry shows its mass
  instead of no mass line at all. No entry in the bundled database has either combination,
  so this reached entries built by hand or parsed from an edited OBO file.
- `server` extra: `uvicorn>=0.30` could never be installed. mcp requires
  `uvicorn>=0.31.1` on every platform except emscripten, so no resolution of the extra
  contained a 0.30.x, and `--resolution lowest-direct` silently stepped over the declared
  floor - the floor was unreachable rather than merely untested. Now `uvicorn>=0.31.1`.
  On emscripten, where mcp declares no uvicorn requirement, this floor is the only bound
  and does raise it, though uvicorn cannot serve on that platform.

### Changed

- `server` extra: `pydantic>=2.12,<3`. The server has always imported pydantic at module
  level and never declared it. It only arrived transitively through fastapi and mcp.
- `server` extra: corrected the remaining floors to the lowest versions that actually
  resolve together and pass the suite - `fastapi>=0.110.1` (was `>=0.115`) and
  `mcp>=2.0.0,<3` (was `>=2.1.1,<3`). No change to what the package does.

## [1.1.3] (2026-10-26)

### Changed

- Updated development and test dependencies. No changes to the library.

## [1.1.2] (2026-10-08)

### Fixed

- Specificities that reuse a spec number are no longer lost. UNIMOD gives several sites the same number (Phospho has `spec_1` for both T and S), and the parser kept only the last block per number: 351 of 2,826 specificities and 619 of 1,713 neutral losses were dropped, so Phospho had no T, Oxidation no W and Deamidated no Q, and `search_mass(79.966331, site="T")` found nothing. Specificity blocks are now read in file order and neutral losses attach to the block they follow. `write_obo` output re-parses to the same specificities.

## [1.1.1] (2026-09-25)

### Added

- Browser site (`docs/index.html`): mass search. Enter a signed delta mass, a tolerance in Da or ppm (ppm is relative to a precursor mass you enter) and monoisotopic or average mass. It combines with the text search, adds a sortable Δ error column (closest first) and keeps its state in the URL (`?mass=42.0106&tol=0.01&unit=da`). Same matching rule as `search_mass()`. `scripts/test_mass_search.py` checks it headless against `search_mass()` (needs Playwright).

### Changed

- Browser site restyled to the shared tacular-omics style (plain academic layout, labelled units, light and dark themes). The footer shows the package version the data came from.
- The source distribution now contains only the source, tests and the README, changelog, citation and license files: no paper, docs, lockfile or repository tooling.

## [1.1.0] (2026-09-24)

Additive only: nothing that worked in 1.0 changes behaviour.

### Added

- `load(cache=True)`: parse the bundled OBO once per process and return that same database on later `load(cache=True)` calls. The database is shared by every such caller: do not modify it. Combining `cache=True` with `source` or `refresh=True` raises `ValueError`. The default (`cache=False`) still parses anew on each call.
- `UnimodKeyError(UnimodError, KeyError)`, exported: `db[key]` raises it on a miss. It is still a `KeyError`, not a `ValueError` (so `except KeyError` and `db.get` work as before) and `args[0]` is still the key.
- `search_mass(delta, *, tolerance=0.01, tolerance_unit="da", site=None, position=None) -> list[tuple[entry, float]]`: entries whose `delta_mono_mass` is within `tolerance` of `delta`, as `(entry, error)` pairs with `error = delta - mass`, closest first (ties in mass, then file order). `tolerance_unit` accepts only `"da"` (exact, lowercase): ppm is not offered because a ppm window on a delta mass is ill-defined, and the keyword keeps the call shape of `tacular.tolerance` so units can be added later. Both window edges are inclusive. Entries without a mass are skipped. `site` is one or more residue letters (`"S"`, `"STY"`, any case; any of them matches, while `get_by_site` takes exactly one) or `"N-term"`/`"C-term"`, matched against the entry's specificities (hidden ones included), `site` letters and `N-term`/`C-term`. `position` is where the residue was observed: `"anywhere"`, `"peptide n-term"`, `"peptide c-term"`, `"protein n-term"`, `"protein c-term"` (case-insensitive; `"Any N-term"`/`"Any C-term"` are aliases for the peptide ones). It is matched against each specificity's `position` (Anywhere, Any N-term, Any C-term, Protein N-term, Protein C-term): `"protein n-term"` also matches Any N-term rules, `"peptide n-term"` does not match Protein N-term rules. A modification of the terminus itself matches any residue at that terminus. A sorted mass index is built on the first call, and each search is a bisect. A bad `site`, `position`, `tolerance_unit`, `delta` or `tolerance` raises `UnimodError`.
- `get_by_site(site)`: entries with a specificity on residue `site` or on `"N-term"`/`"C-term"` (case-insensitive), in file order. It takes exactly one residue (`search_mass(site=)` takes several). Unknown or non-string input returns `[]`.
- `UnimodEntry.get_mass(*, monoisotopic=True) -> float | None`: the mass difference in Da, `delta_mono_mass` (default) or `delta_avge_mass` (`monoisotopic=False`), with the same keyword as tacular 2.0's `get_mass`. The old attributes stay. `search_mass` uses it.

### Changed

- `search()` is several times faster: each entry's lowercased name, definition and synonyms are joined once when the database is built, so a query is one substring test per entry instead of lowercasing every field on every call. Results and their order are unchanged (tested against the 1.0 algorithm).
- `import unimodpy` no longer imports `urllib.request` (and with it `http.client`, `ssl`, `email`): it is imported when `download()` runs, saving about 30 ms at import.

## [1.0.0] (2026-09-23)

First stable release: the public API now follows semantic versioning (breaking changes only in a new major version).

### Breaking

Shared 1.0 API with psimodpy and uniprotptmpy.

- `download(dest=None, *, force=False)` returns an existing `dest` without downloading. Pass `force=True` to re-fetch. `load(refresh=True)` forces. The download goes to a temporary file first, so a failure leaves no truncated cache file.
- `UnimodEntry.definition_ref` defaults to `""` instead of the fake `"UNIMOD:0"`, and a `def:` line with empty brackets (`[]`) parses to `""`. The stored string is bracketless, as before.
- A duplicate id raises `UnimodError` in `UnimodDatabase(...)` and `parse_obo`. It used to keep both entries in `len`/iteration while `get_by_id` returned the last.
- A duplicate name (case-insensitive) is resolved first-wins in `get_by_name`/`db[name]`. It used to be last-wins.
- A `[Term]` block without `id` or `name` is skipped with a `UserWarning`. It used to raise a bare `ValueError` and abort the load.
- Malformed values (bad id, mass, date, integer, incomplete neutral loss) raise `UnimodParseError` naming the file, line and entry, instead of bare `ValueError`/`KeyError`. `UnimodParseError` subclasses `ValueError`, so `except ValueError` still works.
- `Specificity.site`/`position`/`classification` are typed `Site | str`, `Position | str`, `Classification | str`: a value this version does not know is kept as the raw string with a `UserWarning` instead of aborting `load(refresh=True)` with `ValueError`.
- `get_by_id(True)`/`get_by_id(False)` return `None` (they used to return UNIMOD:1 / UNIMOD:0), so `True in db` is `False` and `db[True]` raises `KeyError`.
- `NeutralLoss.dict_composition` is typed `dict[str, int] | None` and `NeutralLoss.proforma_formula` `str | None`: a zero loss is `{}` / `""`, and `None` (with a `UserWarning` naming the bad token) means the composition could not be parsed. The server's `NeutralLoss.proforma_formula` is `str | None`, and the warning there names the parent `UNIMOD:<id>`.
- Server wire model `UnimodEntry` exposes the parent as `is_a`, like psimodpy. The old `parent_id` field is removed from REST and MCP responses.
- `load(source, refresh=True)` raises `ValueError("pass either source or refresh=True, not both")`, as in uniprotptmpy. `refresh` used to be silently ignored.
- `parse_delta_composition` raises `UnimodParseError` for a malformed token (`"H(2"`, `"H(x)"`) or a token that is neither an element symbol nor a known monosaccharide (`"Foo(2)"`). Unknown tokens used to be kept verbatim as dict keys and malformed counts raised a bare `ValueError`. `UnimodEntry.dict_composition` and `proforma_formula` catch it: they return `None` with a `UserWarning` naming the entry, so a new upstream monosaccharide never breaks loading, the server or `/data.json`. `NeutralLoss` does the same.
- MCP `search` validates `query` (non-empty) and `limit` (1-500), like the REST `/api/search`. Out-of-range arguments return a tool error instead of an unbounded list.

Migration: read `entry.is_a` instead of `parent_id` from the server; call `download(force=True)` where you relied on `download()` always fetching; compare `spec.site == "K"` (works for enum members and raw strings) rather than `isinstance(spec.site, Site)`; catch `UnimodError` for duplicate ids; pass only one of `source` / `refresh=True` to `load`; treat `definition_ref == ""` as "no citations".

### Added

- `unimodpy.errors`: `UnimodError(Exception)` and `UnimodParseError(UnimodError, ValueError)`, exported from `unimodpy`.
- `/api/health` returns a typed `HealthResponse`. `dashboard_entries()` returns `DashboardEntry` TypedDicts.
- Classifiers `Development Status :: 5 - Production/Stable` and `Programming Language :: Python :: 3.14`; `Documentation` project URL. `SECURITY.md` and `CONTRIBUTING.md`.
- `UnimodEntry.accession` property: `"UNIMOD:21"`, the same string as the server's `accession` field.
- `UnimodDatabase.get(key, default=None)`: returns `db[key]` or `default`, never raises, as in psimodpy and uniprotptmpy.
- Tests recompute every entry's and every neutral loss's monoisotopic and average mass from its parsed composition against a frozen NIST table (pyteomics 5.0.1; generator in `tests/reference/`), plus Hypothesis property tests for the lookups. All 1560 compositions agree.

### Changed

- Bundled `UNIMOD.obo` refreshed to the 2026-02-17 upstream release: 1,561 terms (was 1,552). Loads without warnings.

### Fixed

- `get_by_id` (and `db[...]`, `in`, REST `/api/entries/{id}`, MCP `get_by_id`) accepts only plain ASCII digits after the optional `UNIMOD:` prefix. `int()` also took `"1_0"` (-> UNIMOD:10), `"+1"` and non-ASCII digits such as `"\u0661"`. Those now return `None` / 404.
- `get_by_name` returns `None` and `search` returns `[]` for a non-`str` argument (`None`, `1`) instead of raising `AttributeError`.
- `download()` fetches over `https://www.unimod.org` (was `http`).
- `scripts/release_version.py sync --set X.Y.Z` also sets CITATION.cff `date-released` to today. CITATION.cff gains `date-released`.
- `proforma_formula` sorts an isotope next to its element: UNIMOD:214 is now `C4[13C3]H12N[15N]O`, was `C4[13C3]H12NO[15N]` (23 entries).
- `db[key]` raises `KeyError` for a non-int/str key: `db[1.0]` used to return UNIMOD:1 while `1.0 in db` was False, and `db[[1]]` raised `TypeError`. `get_by_id` returns None for such keys. Id strings may have surrounding whitespace (`" UNIMOD:1 "`).
- `key in db` now accepts every key `db[key]` accepts (integer ID, `"UNIMOD:1"`, `"1"`, case-insensitive name) and returns `False` for unknown keys. It used to iterate entries, so `"Acetyl" in db` was `False`. Membership of a `UnimodEntry` object still works.
- The composition token `Water` (neutral loss of UNIMOD:1010) expands to `H2O` in `dict_composition` and `proforma_formula`. It used to be kept as a literal `Water` key.

## [0.2.2] (2026-09-23)

### Fixed

- Zero-mass neutral losses (UNIMOD composition `"0"`) now give an empty `dict_composition` (`{}`) and `proforma_formula` (`""`) instead of `{"0": 1}` and `"0"`.
- `proforma_formula` brackets isotopes as ProForma 2.0 requires (`C-6[13C6]N-2[15N2]`, was `C-613C6N-215N2`). `dict_composition` keys are unchanged.
- The server parses the bundled OBO file once at import instead of twice. `dashboard_entries()` takes an optional database.
- `scripts/print_entries.py` and `scripts/audit_obo.py` default to the bundled `src/unimodpy/data/UNIMOD.obo`.
- `just lint` and `just format` cover `tests` as CI does. Removed the unused `requirements.txt`.

## [0.2.1] (2026-09-23)

### Added

- Releases are archived on Zenodo (`.zenodo.json`); no code changes.

## [0.2.0] (2026-09-23)

### Added

- `write_tsv` and `write_obo` writers; the OBO header round-trips, and entries keep `definition_ref` and `header_lines`.
- Online UNIMOD browser (GitHub Pages) with search, sort, filter and a full detail view.
- FastAPI REST API and MCP server (`server` extra), deployable to Vercel, which also serves the browser dashboard at the root.

### Changed

- **Breaking for the `server` extra:** the MCP server was ported from FastMCP (mcp 1.x) to `MCPServer` (mcp 2.x). It now requires mcp 2.
- MCP tools return typed responses (`structuredContent` with an `outputSchema`).
- Releases publish to PyPI by trusted publishing. The version lives only in `unimodpy.__version__`, with `CITATION.cff` kept in sync.

### Fixed

- The dashboard HTML is read as UTF-8, so it loads on Windows.
- The MCP session manager is created per request, fixing session reuse errors on Vercel.

## [0.1.2] (2026-03-27)

- Packaging and build fixes.

## [0.1.1] (2026-03-27)

- Packaging fixes; development dependencies moved to dependency groups.

## [0.1.0] (2026-03-26)

First release.

* Parse UNIMOD OBO files into typed, frozen dataclasses (`UnimodEntry`, `Specificity`, `NeutralLoss`).
* `UnimodDatabase` with lookup by integer ID, UNIMOD accession string, case-insensitive name, and full-text search.
* `Site`, `Position`, and `Classification` `StrEnum` types for type-safe specificity filtering.
* Elemental composition parsing and Hill-notation ProForma formula generation, including monosaccharide abbreviation expansion and isotope label support.
* `load()` convenience function that reads the bundled OBO with no configuration.
* `download()` to fetch the latest OBO from unimod.org.
* Zero third-party dependencies; requires Python 3.12+.
