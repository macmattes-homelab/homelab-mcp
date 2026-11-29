"""Tests für die Gruppen-/Dataset-Rechte-Tools des Homelab-MCP-Servers.

Kein Netzwerkzugriff: ``_req`` bzw. ``httpx.Client`` werden ersetzt.
"""

from __future__ import annotations

import asyncio

import pytest

import homelab_mcp as hm


@pytest.fixture
def calls(monkeypatch):
    """Ersetzt ``_req`` und protokolliert alle Aufrufe."""
    recorded: list[dict] = []

    def fake_req(method, path, **kwargs):
        recorded.append({"method": method, "path": path, **kwargs})
        return {"ok": True}

    monkeypatch.setattr(hm, "_req", fake_req)
    return recorded


# ── Gruppen ─────────────────────────────────────────────────────────────────


def test_list_groups(calls):
    assert hm.list_groups() == {"ok": True}
    assert calls == [{"method": "GET", "path": "/api/groups"}]


def test_create_group(calls):
    hm.create_group("analysts", "Daten-Team")
    assert calls == [
        {
            "method": "POST",
            "path": "/api/groups",
            "json_body": {"name": "analysts", "description": "Daten-Team"},
        }
    ]


def test_create_group_default_description(calls):
    hm.create_group("analysts")
    assert calls[0]["json_body"] == {"name": "analysts", "description": ""}


def test_get_and_delete_group_encode_segment(calls):
    hm.get_group("data team")
    hm.delete_group("data team")
    assert calls[0] == {"method": "GET", "path": "/api/groups/data%20team"}
    assert calls[1] == {"method": "DELETE", "path": "/api/groups/data%20team"}


def test_add_group_member_is_idempotent_put(calls):
    hm.add_group_member("analysts", "alice")
    assert calls == [
        {
            "method": "PUT",
            "path": "/api/groups/analysts/members/alice",
        }
    ]


def test_remove_group_member(calls):
    hm.remove_group_member("analysts", "alice")
    assert calls == [
        {
            "method": "DELETE",
            "path": "/api/groups/analysts/members/alice",
        }
    ]


def test_list_user_groups(calls):
    hm.list_user_groups("alice")
    assert calls == [{"method": "GET", "path": "/api/users/alice/groups"}]


# ── Dataset-Rechte ──────────────────────────────────────────────────────────


def test_get_dataset_permissions(calls):
    hm.get_dataset_permissions("s3", "datalake", "sales-2026")
    assert calls == [
        {
            "method": "GET",
            "path": "/api/datasets/s3/datalake/sales-2026/permissions",
        }
    ]


@pytest.mark.parametrize("role", ["read", "write", "admin"])
def test_set_dataset_permission(calls, role):
    hm.set_dataset_permission("s3", "datalake", "sales-2026", "alice", role)
    assert calls == [
        {
            "method": "PUT",
            "path": "/api/datasets/s3/datalake/sales-2026/permissions/alice",
            "json_body": {"role": role},
        }
    ]


def test_remove_dataset_permission(calls):
    hm.remove_dataset_permission("s3", "datalake", "sales-2026", "alice")
    assert calls == [
        {
            "method": "DELETE",
            "path": "/api/datasets/s3/datalake/sales-2026/permissions/alice",
        }
    ]


def test_set_dataset_group_permission(calls):
    hm.set_dataset_group_permission("s3", "datalake", "sales-2026", "analysts", "write")
    assert calls == [
        {
            "method": "PUT",
            "path": "/api/datasets/s3/datalake/sales-2026/group-permissions/analysts",
            "json_body": {"role": "write"},
        }
    ]


def test_remove_dataset_group_permission(calls):
    hm.remove_dataset_group_permission("s3", "datalake", "sales-2026", "analysts")
    assert calls == [
        {
            "method": "DELETE",
            "path": "/api/datasets/s3/datalake/sales-2026/group-permissions/analysts",
        }
    ]


def test_get_effective_permissions_without_username(calls):
    hm.get_effective_permissions("s3", "datalake", "sales-2026")
    assert calls == [
        {
            "method": "GET",
            "path": "/api/datasets/s3/datalake/sales-2026/effective-permissions",
            "query": {"username": ""},
        }
    ]


def test_get_effective_permissions_with_username(calls):
    hm.get_effective_permissions("s3", "datalake", "sales-2026", "alice")
    assert calls[0]["query"] == {"username": "alice"}


def test_path_segments_are_encoded(calls):
    hm.set_dataset_permission("local fs", "my bucket", "ds/1", "al ice", "read")
    assert calls[0]["path"] == (
        "/api/datasets/local%20fs/my%20bucket/ds%2F1/permissions/al%20ice"
    )


# ── Projekt-Rechte ──────────────────────────────────────────────────────────


def test_list_project_group_permissions(calls):
    hm.list_project_group_permissions("HomeLab", "homelab-mcp")
    assert calls == [
        {
            "method": "GET",
            "path": "/api/projects/HomeLab/homelab-mcp/group-permissions",
        }
    ]


@pytest.mark.parametrize("role", ["read", "write", "admin"])
def test_set_project_group_permission(calls, role):
    hm.set_project_group_permission("HomeLab", "homelab-mcp", "analysts", role)
    assert calls == [
        {
            "method": "PUT",
            "path": "/api/projects/HomeLab/homelab-mcp/group-permissions/analysts",
            "json_body": {"role": role},
        }
    ]


def test_remove_project_group_permission(calls):
    hm.remove_project_group_permission("HomeLab", "homelab-mcp", "analysts")
    assert calls == [
        {
            "method": "DELETE",
            "path": "/api/projects/HomeLab/homelab-mcp/group-permissions/analysts",
        }
    ]


def test_get_project_effective_permissions_without_username(calls):
    hm.get_project_effective_permissions("HomeLab", "homelab-mcp")
    assert calls == [
        {
            "method": "GET",
            "path": "/api/projects/HomeLab/homelab-mcp/effective-permissions",
            "query": {"username": ""},
        }
    ]


def test_get_project_effective_permissions_with_username(calls):
    hm.get_project_effective_permissions("HomeLab", "homelab-mcp", "alice")
    assert calls[0]["query"] == {"username": "alice"}


def test_project_path_segments_are_encoded(calls):
    hm.set_project_group_permission("Home Lab", "my repo", "data team", "read")
    assert calls[0]["path"] == (
        "/api/projects/Home%20Lab/my%20repo/group-permissions/data%20team"
    )


@pytest.mark.parametrize(
    ("tool", "args", "status", "detail"),
    [
        (
            "set_project_group_permission",
            ("HomeLab", "homelab-mcp", "analysts", "admin"),
            403,
            "Nur Admins dürfen Projektrechte ändern",
        ),
        (
            "remove_project_group_permission",
            ("HomeLab", "homelab-mcp", "gibtsnicht"),
            404,
            "Gruppe nicht gefunden",
        ),
        (
            "get_project_effective_permissions",
            ("HomeLab", "unbekannt"),
            404,
            "Projekt nicht gefunden",
        ),
    ],
)
def test_project_permission_errors(monkeypatch, tool, args, status, detail):
    _FakeClient.response = _FakeResponse(status, {"detail": detail})
    monkeypatch.setattr(hm.httpx, "Client", _FakeClient)

    with pytest.raises(hm.HomelabAPIError) as excinfo:
        getattr(hm, tool)(*args)

    assert excinfo.value.status_code == status
    assert excinfo.value.detail == detail
    assert f"HTTP {status}" in str(excinfo.value)
    assert detail in str(excinfo.value)


# ── Fehlerabbildung ─────────────────────────────────────────────────────────


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.content = b"x" if (payload is not None or text) else b""

    def json(self):
        if self._payload is None:
            raise ValueError("kein JSON")
        return self._payload


class _FakeClient:
    response: _FakeResponse

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def request(self, *args, **kwargs):
        return self.response


@pytest.mark.parametrize(
    ("status", "detail", "fragment"),
    [
        (400, "Ungültige Rolle: 'owner'", "HTTP 400 (Ungültige Anfrage)"),
        (403, "Nur Admins dürfen Gruppen verwalten", "HTTP 403 (Zugriff verweigert)"),
        (404, "Gruppe nicht gefunden", "HTTP 404 (Nicht gefunden)"),
        (502, "Dataset-Recht konnte nicht gespeichert werden.", "HTTP 502"),
    ],
)
def test_api_errors_are_mapped(monkeypatch, status, detail, fragment):
    _FakeClient.response = _FakeResponse(status, {"detail": detail})
    monkeypatch.setattr(hm.httpx, "Client", _FakeClient)

    with pytest.raises(hm.HomelabAPIError) as excinfo:
        hm.list_groups()

    err = excinfo.value
    assert err.status_code == status
    assert err.detail == detail
    assert fragment in str(err)
    assert detail in str(err)


def test_api_error_falls_back_to_text(monkeypatch):
    _FakeClient.response = _FakeResponse(500, None, text="kaputt")
    monkeypatch.setattr(hm.httpx, "Client", _FakeClient)

    with pytest.raises(hm.HomelabAPIError) as excinfo:
        hm.list_groups()

    assert excinfo.value.detail == "kaputt"
    assert "HTTP 500" in str(excinfo.value)


def test_html_error_page_is_collapsed_to_title(monkeypatch):
    html = (
        "<!doctype html><html><head><title>Seite nicht gefunden</title></head>"
        "<body><h1>404</h1></body></html>"
    )
    _FakeClient.response = _FakeResponse(404, None, text=html)
    monkeypatch.setattr(hm.httpx, "Client", _FakeClient)

    with pytest.raises(hm.HomelabAPIError) as excinfo:
        hm.get_group("nope")

    assert excinfo.value.detail == "Seite nicht gefunden"
    assert str(excinfo.value) == (
        "HTTP 404 (Nicht gefunden): Seite nicht gefunden"
    )


# ── MCP-Registrierung / Schema ──────────────────────────────────────────────

EXPECTED_TOOLS = {
    "list_groups",
    "create_group",
    "get_group",
    "delete_group",
    "add_group_member",
    "remove_group_member",
    "list_user_groups",
    "set_dataset_permission",
    "remove_dataset_permission",
    "set_dataset_group_permission",
    "remove_dataset_group_permission",
    "get_effective_permissions",
    "get_dataset_permissions",
    "list_project_group_permissions",
    "set_project_group_permission",
    "remove_project_group_permission",
    "get_project_effective_permissions",
}


def _tools_by_name() -> dict:
    return {tool.name: tool for tool in asyncio.run(hm.mcp.list_tools())}


def test_new_tools_are_registered():
    tools = _tools_by_name()
    assert EXPECTED_TOOLS <= set(tools)
    assert len(tools) == 108


def test_dataset_role_is_enum_and_required():
    schema = _tools_by_name()["set_dataset_permission"].input_schema
    role = schema["properties"]["role"]
    assert role["enum"] == ["read", "write", "admin"]
    assert set(schema["required"]) == {
        "provider",
        "bucket",
        "dataset_id",
        "username",
        "role",
    }


def test_effective_permissions_username_is_optional():
    schema = _tools_by_name()["get_effective_permissions"].input_schema
    assert schema["required"] == ["provider", "bucket", "dataset_id"]
    assert schema["properties"]["username"]["default"] == ""


def test_project_role_is_enum_and_required():
    schema = _tools_by_name()["set_project_group_permission"].input_schema
    role = schema["properties"]["role"]
    assert role["enum"] == ["read", "write", "admin"]
    assert set(schema["required"]) == {"org", "repo", "group", "role"}


def test_project_effective_permissions_username_is_optional():
    schema = _tools_by_name()["get_project_effective_permissions"].input_schema
    assert schema["required"] == ["org", "repo"]
    assert schema["properties"]["username"]["default"] == ""


def test_create_group_schema():
    schema = _tools_by_name()["create_group"].input_schema
    assert schema["required"] == ["name"]
    assert schema["properties"]["description"]["default"] == ""


def test_tool_descriptions_are_present():
    for name in EXPECTED_TOOLS:
        assert _tools_by_name()[name].description, name
