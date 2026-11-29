"""Tests für die Benutzer-Tools ``create_user`` / ``delete_user``.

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


# ── Request-Bau ─────────────────────────────────────────────────────────────


def test_create_user_minimal(calls):
    assert hm.create_user("alice") == {"ok": True}
    assert calls == [
        {
            "method": "POST",
            "path": "/api/users",
            "json_body": {
                "username": "alice",
                "email": "",
                "groups": [],
                "is_admin": False,
            },
        }
    ]


def test_create_user_full(calls):
    hm.create_user(
        "alice", email="alice@example.org", groups=["analysts"], is_admin=True
    )
    assert calls == [
        {
            "method": "POST",
            "path": "/api/users",
            "json_body": {
                "username": "alice",
                "email": "alice@example.org",
                "groups": ["analysts"],
                "is_admin": True,
            },
        }
    ]


def test_delete_user(calls):
    assert hm.delete_user("alice") == {"ok": True}
    assert calls == [{"method": "DELETE", "path": "/api/users/alice"}]


def test_delete_user_encodes_segment(calls):
    hm.delete_user("al ice/x")
    assert calls[0]["path"] == "/api/users/al%20ice%2Fx"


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
        (400, "Sie können sich nicht selbst löschen", "HTTP 400 (Ungültige Anfrage)"),
        (403, "Nur Admins dürfen Benutzer löschen", "HTTP 403 (Zugriff verweigert)"),
        (404, "User nicht gefunden", "HTTP 404 (Nicht gefunden)"),
        (
            409,
            "Der letzte Admin kann nicht gelöscht werden",
            "HTTP 409 (Konflikt (z. B. letzter Admin))",
        ),
    ],
)
def test_delete_user_errors_are_mapped(monkeypatch, status, detail, fragment):
    _FakeClient.response = _FakeResponse(status, {"detail": detail})
    monkeypatch.setattr(hm.httpx, "Client", _FakeClient)

    with pytest.raises(hm.HomelabAPIError) as excinfo:
        hm.delete_user("alice")

    err = excinfo.value
    assert err.status_code == status
    assert err.detail == detail
    assert fragment in str(err)
    assert detail in str(err)


@pytest.mark.parametrize(
    ("status", "detail"),
    [
        (400, "Ungültiger Benutzername"),
        (403, "Nur Admins dürfen Benutzer anlegen"),
    ],
)
def test_create_user_errors_are_mapped(monkeypatch, status, detail):
    _FakeClient.response = _FakeResponse(status, {"detail": detail})
    monkeypatch.setattr(hm.httpx, "Client", _FakeClient)

    with pytest.raises(hm.HomelabAPIError) as excinfo:
        hm.create_user("bad/name")

    assert excinfo.value.status_code == status
    assert excinfo.value.detail == detail


def test_create_user_returns_created_flag(monkeypatch):
    _FakeClient.response = _FakeResponse(200, {"username": "alice", "created": False})
    monkeypatch.setattr(hm.httpx, "Client", _FakeClient)

    assert hm.create_user("alice") == {"username": "alice", "created": False}


# ── MCP-Registrierung / Schema ──────────────────────────────────────────────


def _tools_by_name() -> dict:
    return {tool.name: tool for tool in asyncio.run(hm.mcp.list_tools())}


def test_user_tools_are_registered():
    tools = _tools_by_name()
    assert {"list_users", "list_user_names", "create_user", "delete_user"} <= set(tools)
    assert len(tools) == 108


def test_create_user_schema():
    schema = _tools_by_name()["create_user"].input_schema
    assert schema["required"] == ["username"]
    assert schema["properties"]["email"]["default"] == ""
    assert schema["properties"]["is_admin"]["default"] is False
    assert "groups" in schema["properties"]


def test_delete_user_schema():
    schema = _tools_by_name()["delete_user"].input_schema
    assert schema["required"] == ["username"]
