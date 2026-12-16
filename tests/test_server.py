"""End-to-end MCP + REST shape tests for the unimodpy server.

The MCP tests deliberately *don't* enter ``TestClient`` as a context manager,
so no ASGI lifespan events fire.  This mirrors how Vercel's serverless
runtime invokes the app — every request is a cold ASGI call — and catches
regressions in our per-request session lifecycle handling alongside
structural guarantees about the new typed responses.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("mcp")

from fastapi.testclient import TestClient  # noqa: E402

from unimodpy.server.app import app  # noqa: E402
from unimodpy.server.models import UnimodEntry, UnimodSummary  # noqa: E402
from unimodpy.server.references import parse_definition_ref  # noqa: E402

_MCP_HEADERS = {"accept": "application/json, text/event-stream"}
_INIT_PARAMS = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "pytest", "version": "0"},
}


def _parse_sse(body: str) -> dict[str, Any]:
    """Pull the JSON-RPC payload out of an SSE response."""
    for line in body.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:].strip())
    raise AssertionError(f"no data: line in SSE body: {body!r}")


def _mcp(client: TestClient, method: str, params: dict | None = None, *, req_id: int = 1) -> dict[str, Any]:
    payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
    r = client.post("/mcp", json=payload, headers=_MCP_HEADERS)
    assert r.status_code == 200, f"{method} returned {r.status_code}: {r.text}"
    return _parse_sse(r.text)


@pytest.fixture
def mcp_client() -> TestClient:
    """A TestClient *not* entered as context manager — no lifespan events."""
    return TestClient(app)


# ---------------------------------------------------------------------------
# References parser
# ---------------------------------------------------------------------------


def test_parse_definition_ref_handles_comma_separated_tokens() -> None:
    refs = parse_definition_ref("RESID:AA0048, PMID:11999733, URL:http\\://example.org/x")
    assert [(r.type, r.accession, r.value) for r in refs] == [
        ("RESID", "AA0048", None),
        ("PMID", "11999733", None),
        ("URL", None, "http://example.org/x"),
    ]


def test_parse_definition_ref_empty_returns_empty_list() -> None:
    assert parse_definition_ref("") == []
    assert parse_definition_ref(None) == []


def test_parse_definition_ref_no_colon_falls_back_to_misc() -> None:
    refs = parse_definition_ref("loose-token")
    assert len(refs) == 1
    assert refs[0].type == "Misc"
    assert refs[0].value == "loose-token"


def test_parse_definition_ref_strips_trailing_commas() -> None:
    refs = parse_definition_ref("PMID:1234,")
    assert [(r.type, r.accession) for r in refs] == [("PMID", "1234")]


# ---------------------------------------------------------------------------
# tools/list — outputSchema is emitted for every tool
# ---------------------------------------------------------------------------


def test_tools_list_includes_output_schema(mcp_client: TestClient) -> None:
    _mcp(mcp_client, "initialize", _INIT_PARAMS)
    resp = _mcp(mcp_client, "tools/list", req_id=2)
    tools = {t["name"]: t for t in resp["result"]["tools"]}
    assert set(tools) == {"get_by_id", "get_by_name", "search"}
    for name, tool in tools.items():
        assert tool.get("outputSchema"), f"{name} is missing outputSchema"


# ---------------------------------------------------------------------------
# tools/call — both content and structuredContent
# ---------------------------------------------------------------------------


def test_get_by_id_returns_structured_content(mcp_client: TestClient) -> None:
    _mcp(mcp_client, "initialize", _INIT_PARAMS)
    resp = _mcp(
        mcp_client,
        "tools/call",
        {"name": "get_by_id", "arguments": {"id": "1"}},
        req_id=2,
    )
    result = resp["result"]
    assert result["content"], "text fallback content missing"
    assert result["content"][0]["type"] == "text"
    sc = result["structuredContent"]
    # Optional return type → wrapped in {"result": ...}
    entry = sc["result"]
    assert entry is not None
    UnimodEntry.model_validate(entry)
    assert entry["accession"] == "UNIMOD:1"
    assert "is_a" in entry, "parent is exposed as is_a on the wire (1.0)"
    assert "record_id" not in entry, "internal record_id leaked into response"
    assert "date_time_posted" not in entry
    assert isinstance(entry["references"], list)
    assert entry["references"], "UNIMOD:1 should have parsed references"
    assert {"type"} <= set(entry["references"][0])


def test_get_by_id_missing_returns_null_result(mcp_client: TestClient) -> None:
    _mcp(mcp_client, "initialize", _INIT_PARAMS)
    resp = _mcp(
        mcp_client,
        "tools/call",
        {"name": "get_by_id", "arguments": {"id": "999999"}},
        req_id=2,
    )
    sc = resp["result"]["structuredContent"]
    assert sc == {"result": None}


def test_get_by_id_hidden_filter_default_excludes_hidden(mcp_client: TestClient) -> None:
    _mcp(mcp_client, "initialize", _INIT_PARAMS)
    default = _mcp(
        mcp_client,
        "tools/call",
        {"name": "get_by_id", "arguments": {"id": "1"}},
        req_id=2,
    )["result"]["structuredContent"]["result"]
    full = _mcp(
        mcp_client,
        "tools/call",
        {"name": "get_by_id", "arguments": {"id": "1", "include_hidden": True}},
        req_id=3,
    )["result"]["structuredContent"]["result"]

    assert len(default["specificities"]) <= len(full["specificities"])
    assert all(not s["hidden"] for s in default["specificities"])


def test_search_returns_summaries_not_full_entries(mcp_client: TestClient) -> None:
    _mcp(mcp_client, "initialize", _INIT_PARAMS)
    resp = _mcp(
        mcp_client,
        "tools/call",
        {"name": "search", "arguments": {"query": "acetyl", "limit": 3}},
        req_id=2,
    )
    items = resp["result"]["structuredContent"]["result"]
    assert isinstance(items, list)
    assert items, "search should return at least one match for 'acetyl'"
    for item in items:
        UnimodSummary.model_validate(item)
        assert "specificities" not in item
        assert "definition" not in item
        assert "references" not in item


@pytest.mark.parametrize("args", [{"query": ""}, {"query": "acetyl", "limit": 0}, {"query": "acetyl", "limit": 501}])
def test_search_rejects_out_of_range_arguments(mcp_client: TestClient, args: dict) -> None:
    _mcp(mcp_client, "initialize", _INIT_PARAMS)
    resp = _mcp(mcp_client, "tools/call", {"name": "search", "arguments": args}, req_id=2)
    assert resp["result"]["isError"] is True


def test_search_accepts_limit_bounds(mcp_client: TestClient) -> None:
    _mcp(mcp_client, "initialize", _INIT_PARAMS)
    resp = _mcp(mcp_client, "tools/call", {"name": "search", "arguments": {"query": "a", "limit": 500}}, req_id=2)
    assert len(resp["result"]["structuredContent"]["result"]) == 500


def test_entry_wire_uses_is_a_without_parent_id() -> None:
    with TestClient(app) as client:
        body = client.get("/api/entries/1").json()
    assert body["is_a"] == 0
    assert "parent_id" not in body
    assert "parent_id" not in UnimodEntry.model_fields


def test_unparseable_id_is_404() -> None:
    with TestClient(app) as client:
        for bad in ("foo", "UNIMOD:", "true", "2_1", "UNIMOD:2_1", "+21", "\u0662\u0661"):
            assert client.get(f"/api/entries/{bad}").status_code == 404


def test_health_is_typed() -> None:
    from unimodpy.server.models import HealthResponse

    with TestClient(app) as client:
        HealthResponse.model_validate(client.get("/api/health").json())


# ---------------------------------------------------------------------------
# REST shape
# ---------------------------------------------------------------------------


def test_rest_get_entry_shape_matches_pydantic() -> None:
    with TestClient(app) as client:
        r = client.get("/api/entries/1")
        assert r.status_code == 200
        UnimodEntry.model_validate(r.json())


def test_rest_search_returns_summaries() -> None:
    with TestClient(app) as client:
        r = client.get("/api/search", params={"q": "acetyl", "limit": 2})
        assert r.status_code == 200
        body = r.json()
        assert {"query", "total", "limit", "items"} <= set(body)
        for item in body["items"]:
            UnimodSummary.model_validate(item)


# ---------------------------------------------------------------------------
# Import-time cost
# ---------------------------------------------------------------------------


def test_server_import_parses_obo_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import sys

    import unimodpy.parser

    # ``unimodpy.server.app`` the attribute is the FastAPI app; the module lives in sys.modules.
    app_module = sys.modules["unimodpy.server.app"]

    calls = 0
    real_parse = unimodpy.parser.parse_obo

    def counting_parse(path):
        nonlocal calls
        calls += 1
        return real_parse(path)

    monkeypatch.setattr(unimodpy.parser, "parse_obo", counting_parse)
    importlib.reload(app_module)
    assert calls == 1


@pytest.mark.parametrize(
    ("path", "entry_id"),
    [
        ("Ser/Thr-KDO", 2022),
        ("Ser%2FThr-KDO", 2022),
        ("DiART6plex116/119", 1394),
        ("DiART6plex116%2F119", 1394),
        ("Phospho", 21),
    ],
)
def test_rest_get_by_name_accepts_slash_in_name(path: str, entry_id: int) -> None:
    with TestClient(app) as client:
        r = client.get(f"/api/entries/by-name/{path}")
        assert r.status_code == 200
        assert r.json()["id"] == entry_id


@pytest.mark.parametrize("path", ["NoSuchMod", "No/Such/Mod"])
def test_rest_get_by_name_unknown_is_json_404(path: str) -> None:
    with TestClient(app) as client:
        r = client.get(f"/api/entries/by-name/{path}")
        assert r.status_code == 404
        assert "detail" in r.json()


# ---------------------------------------------------------------------------
# Unknown query parameters
# ---------------------------------------------------------------------------


# (request path, the accepted names the 422 should list for that route)
_API_ROUTE_ACCEPTS = (
    ("/api/health", "no query parameters"),
    ("/api/entries", "include_hidden, limit, offset"),
    ("/api/entries/21", "include_hidden"),
    ("/api/entries/by-name/Acetyl", "include_hidden"),
    ("/api/search?q=acetyl", "limit, q"),
)


@pytest.mark.parametrize(("path", "accepted"), _API_ROUTE_ACCEPTS)
def test_api_route_rejects_an_unknown_query_parameter(path: str, accepted: str) -> None:
    """Every /api/* route, so a route added later without a test is still covered by the sweep."""
    separator = "&" if "?" in path else "?"
    r = TestClient(app).get(f"{path}{separator}bogus=1")
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "'bogus'" in detail, detail
    assert f"accepts: {accepted}" in detail, detail


def test_the_422_names_every_unknown_parameter_at_once() -> None:
    r = TestClient(app).get("/api/entries?bogus=1&alsobogus=2&limit=5")
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "unknown query parameters" in detail
    assert "'alsobogus', 'bogus'" in detail, detail


@pytest.mark.parametrize(
    "path",
    [
        "/api/health",
        "/api/entries?limit=2&offset=1&include_hidden=true",
        "/api/entries/21?include_hidden=true",
        "/api/entries/by-name/Acetyl",
        "/api/search?q=acetyl&limit=3",
    ],
)
def test_api_route_still_accepts_its_declared_query_parameters(path: str) -> None:
    assert TestClient(app).get(path).status_code == 200


def test_misspelled_include_hidden_is_rejected_rather_than_ignored() -> None:
    """The defect this closes: the typo returned the default body, 200, and no hint."""
    client = TestClient(app)
    correct = client.get("/api/entries?limit=5&include_hidden=true")
    typo = client.get("/api/entries?limit=5&include_hiden=true")
    assert correct.status_code == 200
    assert typo.status_code == 422
    detail = typo.json()["detail"]
    assert "'include_hiden'" in detail
    assert "include_hidden" in detail


@pytest.mark.parametrize("path", ["/?utm_source=newsletter", "/data.json?utm_source=newsletter"])
def test_dashboard_paths_stay_exempt(path: str) -> None:
    """A shared browser link may carry a tracking parameter; the page must not 422 over it.

    Compared against the same path without the parameter rather than against a fixed status, so
    this holds whether or not ``docs/index.html`` is bundled alongside the install.
    """
    client = TestClient(app)
    bare = path.split("?", 1)[0]
    assert client.get(path).status_code == client.get(bare).status_code
    assert client.get(path).status_code != 422


def test_the_mounted_mcp_app_is_unaffected(mcp_client: TestClient) -> None:
    """App dependencies do not run for a mounted sub-application, and must not start now."""
    payload = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": _INIT_PARAMS}
    r = mcp_client.post("/mcp?bogus=1", json=payload, headers=_MCP_HEADERS)
    assert r.status_code == 200, r.text
    assert _parse_sse(r.text)["result"]["serverInfo"]["name"] == "unimodpy"


# ---------------------------------------------------------------------------
# The unknown-parameter 422 is declared in /openapi.json
# ---------------------------------------------------------------------------


def _published_422_validator(spec: dict[str, Any], path: str) -> Any:
    """A JSON Schema validator for the 422 that ``/openapi.json`` publishes for ``path``.

    The schema is the published document's own, ``$ref`` s resolved against its
    ``components``, so the check is against what a generated client reads, not a copy.
    """
    import jsonschema  # a dependency of mcp, which this module already requires

    responses = spec["paths"][path]["get"]["responses"]
    assert "422" in responses, f"{path} publishes no 422 response"
    body_schema = responses["422"]["content"]["application/json"]["schema"]
    return jsonschema.Draft202012Validator({**body_schema, "components": spec["components"]})


# (request path, the path as /openapi.json keys it)
_API_ROUTE_SCHEMA_PATHS = (
    ("/api/health", "/api/health"),
    ("/api/entries", "/api/entries"),
    ("/api/entries/21", "/api/entries/{id}"),
    ("/api/entries/by-name/Acetyl", "/api/entries/by-name/{name}"),
    ("/api/search?q=acetyl", "/api/search"),
)


def test_every_api_operation_in_the_schema_is_in_the_422_sweep() -> None:
    """So a route added later without a row here fails, rather than going unchecked."""
    spec = TestClient(app).get("/openapi.json").json()
    published = {p for p in spec["paths"] if p.startswith("/api/")}
    assert published == {schema_path for _, schema_path in _API_ROUTE_SCHEMA_PATHS}


@pytest.mark.parametrize(("path", "schema_path"), _API_ROUTE_SCHEMA_PATHS)
def test_a_real_unknown_parameter_422_validates_against_the_published_schema(path: str, schema_path: str) -> None:
    client = TestClient(app)
    separator = "&" if "?" in path else "?"
    r = client.get(f"{path}{separator}bogus=1")
    assert r.status_code == 422
    body = r.json()
    assert isinstance(body["detail"], str), "the body shape is not part of this change"
    validator = _published_422_validator(client.get("/openapi.json").json(), schema_path)
    errors = [e.message for e in validator.iter_errors(body)]
    assert errors == [], errors


def test_fastapis_own_422_still_validates_against_the_published_schema() -> None:
    """The anyOf keeps FastAPI's list-shaped 422 for a bad value valid alongside the new one."""
    client = TestClient(app)
    r = client.get("/api/entries?limit=abc")
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)
    validator = _published_422_validator(client.get("/openapi.json").json(), "/api/entries")
    assert [e.message for e in validator.iter_errors(r.json())] == []


def test_the_published_422_is_not_vacuous() -> None:
    """A schema that accepts anything would pass the two tests above; this one must reject."""
    client = TestClient(app)
    validator = _published_422_validator(client.get("/openapi.json").json(), "/api/health")
    assert list(validator.iter_errors({"detail": 5}))
    assert list(validator.iter_errors({}))
