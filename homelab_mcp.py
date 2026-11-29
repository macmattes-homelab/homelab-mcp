"""Homelab MCP-Server — vollständiger Zugang zur HomeLab-Frontend-API.

Bietet typisierte Tools für alle Funktionsbereiche des Frontends (Projekte,
Repos, Apps, Pipelines/DAG, Berechtigungen, User/API-Keys, Settings, Storage/
Datasets, Homelab-Core, Tasks). Ergänzend:
  * ``list_endpoints``  — OpenAPI-Spec des Frontends (Pfad → Methoden/Params)
  * ``call_api``        — generischer Passthrough für JEDEN Endpunkt

Damit ist das komplette Frontend abgedeckt; Agenten müssen keine HTML-Formulare
raten.

Konfiguration (Umgebung):
    HOMELAB_FRONTEND_URL  Basis-URL (Default: https://homelab.example.com)
    HOMELAB_API_KEY       API-Key; Header ``X-API-Key`` (Settings → API-Keys)

Start (stdio):  HOMELAB_API_KEY=... python -m homelab_mcp   (oder: homelab-mcp)
Abhängigkeiten: requirements.txt (mcp>=2, httpx)
"""

from __future__ import annotations

import os
import re
from typing import Any, Literal
from urllib.parse import quote

import httpx

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - mcp < 2
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore

BASE_URL = os.environ.get(
    "HOMELAB_FRONTEND_URL", "https://homelab.example.com"
).rstrip("/")
API_KEY = os.environ.get("HOMELAB_API_KEY", "")

mcp = MCPServer("homelab")

# Rollen der Dataset-ACL (Frontend: dataset_acl.ACL_ROLES).
DatasetRole = Literal["read", "write", "admin"]

# Rollen der Projekt-ACL (Gruppen- und Override-Rechte auf Projektebene).
ProjectRole = Literal["read", "write", "admin"]


class HomelabAPIError(RuntimeError):
    """Fehler der Frontend-API mit HTTP-Status und ``detail``."""

    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = detail
        super().__init__(_error_message(status_code, detail))


def _error_message(status_code: int, detail: Any) -> str:
    """Verständliche Fehlermeldung für häufige HTTP-Status."""
    hint = {
        400: "Ungültige Anfrage",
        401: "Nicht authentifiziert",
        403: "Zugriff verweigert",
        404: "Nicht gefunden",
        409: "Konflikt (z. B. letzter Admin)",
        422: "Ungültige Parameter",
        502: "Frontend/Storage-Fehler",
    }.get(status_code, "Frontend-Fehler")
    return f"HTTP {status_code} ({hint}): {detail}"


def _seg(value: Any) -> str:
    """Ein Pfadsegment URL-sicher kodieren (z. B. Username, Dataset-ID)."""
    return quote(str(value), safe="")


def _req(
    method: str,
    path: str,
    *,
    query: dict[str, Any] | None = None,
    json_body: Any = None,
    form: dict[str, Any] | None = None,
    files: Any = None,
) -> Any:
    """HTTP-Aufruf gegen das Frontend; JSON wenn möglich, sonst Text."""
    headers = {"Accept": "application/json"}
    if API_KEY:
        headers["X-API-Key"] = API_KEY
    params = {k: v for k, v in (query or {}).items() if v is not None and v != ""}
    with httpx.Client(base_url=BASE_URL, headers=headers, timeout=120.0) as client:
        resp = client.request(
            method, path, params=params, json=json_body, data=form, files=files
        )
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        if isinstance(detail, str) and detail.lstrip().startswith("<"):
            # Das Frontend liefert bei 404 teils eine HTML-Fehlerseite.
            match = re.search(r"<title[^>]*>(.*?)</title>", detail, re.DOTALL | re.IGNORECASE)
            detail = match.group(1).strip() if match else "HTML-Fehlerantwort"
        raise HomelabAPIError(resp.status_code, detail)
    if not resp.content:
        return {}
    try:
        return resp.json()
    except ValueError:
        return resp.text


# ── System / Discovery ──────────────────────────────────────────────────────


@mcp.tool()
def health() -> dict:
    """Health-Check des Frontends."""
    return _req("GET", "/health")


@mcp.tool()
def list_endpoints() -> dict:
    """OpenAPI-Spec des Frontends: alle Pfade mit Methoden (für 'call_api')."""
    spec = _req("GET", "/api/docs/openapi.json")
    paths = spec.get("paths", {}) if isinstance(spec, dict) else {}
    return {
        "paths": {
            p: sorted(m.upper() for m in ops if m in ("get", "post", "put", "delete", "patch"))
            for p, ops in sorted(paths.items())
        }
    }


@mcp.tool()
def call_api(
    method: str,
    path: str,
    query: dict | None = None,
    json_body: dict | None = None,
    form: dict | None = None,
) -> Any:
    """Generischer Aufruf JEDES Frontend-Endpunkts (Fallback für alles).

    method: GET/POST/PUT/DELETE/PATCH; path: z. B. '/api/settings'.
    query/json_body/form: optional. Nutze list_endpoints für die Pfade.
    """
    return _req(method, path, query=query, json_body=json_body, form=form)


@mcp.tool()
def list_tasks() -> dict:
    """Laufende/abgeschlossene Hintergrund-Tasks."""
    return _req("GET", "/api/tasks")


@mcp.tool()
def get_task(task_id: str) -> dict:
    """Status eines Hintergrund-Tasks."""
    return _req("GET", f"/api/tasks/{task_id}")


@mcp.tool()
def refresh_cache(type: str = "", org: str = "") -> dict:
    """Caches neu laden (type leer = alle; org optional)."""
    return _req("POST", "/api/cache/refresh", query={"type": type, "org": org})


@mcp.tool()
def gateway_status() -> dict:
    """Gateway-/Deployer-Status."""
    return _req("GET", "/api/gateway/status")


# ── Projekte + Repos ────────────────────────────────────────────────────────


@mcp.tool()
def list_projects() -> dict:
    """Alle Projekte mit zugeordneten Repos (org, repo, kind)."""
    return _req("GET", "/api/v1/projects")


@mcp.tool()
def create_project(
    name: str, description: str = "", repos: list[dict] | None = None
) -> dict:
    """Projekt anlegen und Repos aus den Templates klonen.

    repos: [{"kind":"app"|"analysis","name":"<slug>","org":"?","description":"?"}].
    Rückgabe: project_id + je Repo {org,name,kind,url,created,error}.
    """
    return _req(
        "POST",
        "/api/v1/projects",
        json_body={"name": name, "description": description, "repos": repos or []},
    )


@mcp.tool()
def add_repo(
    project_id: int, name: str, kind: str = "analysis", org: str = "", description: str = ""
) -> dict:
    """Ein Repo (App/Analyse) aus dem Template anlegen und zuordnen."""
    return _req(
        "POST",
        f"/api/v1/projects/{project_id}/repos",
        json_body={"name": name, "kind": kind, "org": org, "description": description},
    )


@mcp.tool()
def attach_repo(project_id: int, org: str, repo: str, kind: str = "") -> dict:
    """Bestehendes Repo einem Projekt zuordnen (kind leer = aus Marker)."""
    return _req(
        "POST",
        f"/api/v1/projects/{project_id}/repos/attach",
        json_body={"org": org, "repo": repo, "kind": kind},
    )


@mcp.tool()
def list_repos(org: str = "") -> dict:
    """Flache Repo-/Projektliste (Gitea-Sicht)."""
    return _req("GET", "/api/projects", query={"org": org})


@mcp.tool()
def validate_project_name(name: str) -> dict:
    """Projekt-/Repo-Namen prüfen."""
    return _req("POST", "/projects/validate-name", form={"name": name})


@mcp.tool()
def assign_repo_project(org: str, repo: str, project_id: int | None = None, new_name: str = "") -> dict:
    """Repo einem Projekt zuordnen (project_id) oder neues Projekt anlegen (new_name)."""
    form: dict[str, Any] = {}
    if project_id is not None:
        form["project_id"] = project_id
    if new_name:
        form["new_name"] = new_name
    return _req("POST", f"/api/repos/{org}/{repo}/project", form=form)


@mcp.tool()
def unassign_repo(org: str, repo: str) -> dict:
    """Projekt-Zuordnung eines Repos lösen."""
    return _req("DELETE", f"/api/repos/{org}/{repo}/project")


@mcp.tool()
def delete_repo(org: str, repo: str) -> dict:
    """Repo löschen (als Hintergrund-Task; Admin/Owner)."""
    return _req("POST", f"/api/repos/{org}/{repo}/delete")


@mcp.tool()
def repo_branches(org: str, repo: str) -> Any:
    """Branches eines Repos (liefert die Branch-Teilansicht)."""
    return _req("GET", f"/api/projects/{org}/{repo}/branches")


@mcp.tool()
def run_status(org: str, repo: str, branch: str = "main") -> dict:
    """Lauf-/Wartestatus eines Pipeline-Branches."""
    return _req("GET", f"/api/projects/{org}/{repo}/run-status", query={"branch": branch})


@mcp.tool()
def get_dag(org: str, repo: str, branch: str = "main", pipeline: str = "") -> dict:
    """DAG eines Repos/Branches als JSON (pipeline optional)."""
    return _req(
        "GET",
        f"/api/projects/{org}/{repo}/dag.json",
        query={"branch": branch, "pipeline": pipeline},
    )


@mcp.tool()
def project_pipelines(org: str, repo: str) -> Any:
    """Pipelines eines Repos."""
    return _req("GET", f"/api/projects/{org}/{repo}/pipelines")


@mcp.tool()
def project_pipeline_names(org: str, repo: str, branch: str = "main") -> Any:
    """Verfügbare Pipeline-Namen eines Branches."""
    return _req(
        "GET", f"/api/projects/{org}/{repo}/pipeline-names", query={"branch": branch}
    )


# ── Apps (Deployments) ──────────────────────────────────────────────────────


@mcp.tool()
def list_apps() -> dict:
    """Alle App-Deployments inkl. Live-Status, Branch und Rolle."""
    return _req("GET", "/api/apps")


@mcp.tool()
def app_deploy(repo: str, branch: str = "main") -> dict:
    """App/Preview aktivieren und ausrollen."""
    return _req("POST", f"/api/apps/{repo}/deploy", query={"branch": branch})


@mcp.tool()
def app_enable(repo: str, branch: str = "main") -> dict:
    """App aktivieren (in Soll-Liste aufnehmen)."""
    return _req("POST", f"/api/apps/{repo}/enable", query={"branch": branch})


@mcp.tool()
def app_disable(repo: str, branch: str = "main") -> dict:
    """App/Preview deaktivieren (aus Soll-Liste)."""
    return _req("POST", f"/api/apps/{repo}/disable", query={"branch": branch})


@mcp.tool()
def app_redeploy(repo: str, branch: str = "main") -> dict:
    """App/Preview neu ausrollen."""
    return _req("POST", f"/api/apps/{repo}/redeploy", query={"branch": branch})


@mcp.tool()
def app_stop(repo: str, branch: str = "main") -> dict:
    """Container stoppen (ohne aus Soll-Liste zu nehmen)."""
    return _req("POST", f"/api/apps/{repo}/stop", query={"branch": branch})


@mcp.tool()
def app_restart(repo: str, branch: str = "main") -> dict:
    """Container neu starten."""
    return _req("POST", f"/api/apps/{repo}/restart", query={"branch": branch})


@mcp.tool()
def app_build_preview(repo: str, branch: str) -> dict:
    """Branch-Preview über den build-deploy-Workflow bauen+deployen."""
    return _req("POST", f"/api/apps/{repo}/build", query={"branch": branch})


@mcp.tool()
def app_logs(repo: str, branch: str = "main", tail: int = 200) -> dict:
    """Container-Logs einer App/Preview."""
    return _req("GET", f"/api/apps/{repo}/logs", query={"branch": branch, "tail": tail})


@mcp.tool()
def app_remove(repo: str, branch: str = "main") -> dict:
    """App-Container entfernen."""
    return _req("DELETE", f"/api/apps/{repo}", query={"branch": branch})


@mcp.tool()
def cleanup_previews() -> dict:
    """Verwaiste Branch-Previews aufräumen (Admin)."""
    return _req("POST", "/api/apps/cleanup")


# ── Pipelines / Schedules ───────────────────────────────────────────────────


@mcp.tool()
def list_pipelines() -> Any:
    """Alle Pipelines (global)."""
    return _req("GET", "/api/pipelines")


@mcp.tool()
def list_pipelines_repo(org: str, repo: str) -> Any:
    """Pipelines eines Repos."""
    return _req("GET", f"/api/pipelines/{org}/{repo}")


@mcp.tool()
def get_pipeline(org: str, repo: str, branch: str) -> Any:
    """Pipelines eines Repos/Branches."""
    return _req("GET", f"/api/pipelines/{org}/{repo}/{branch}")


@mcp.tool()
def delete_pipeline(org: str, repo: str, branch: str, cleanup_datasets: bool = False) -> Any:
    """Pipeline(s) eines Branches löschen (Dataset-Aufräumen optional)."""
    return _req(
        "DELETE",
        f"/api/pipelines/{org}/{repo}/{branch}",
        query={"cleanup_datasets": "true" if cleanup_datasets else "false"},
    )


@mcp.tool()
def bulk_delete_pipelines(items: list[dict], cleanup_datasets: bool = False) -> dict:
    """Mehrere Pipelines löschen. items: [{"org","repo","branch"}]."""
    return _req(
        "POST",
        "/api/pipelines/bulk-delete",
        json_body={"items": items, "cleanup_datasets": cleanup_datasets},
    )


@mcp.tool()
def scan_pipeline(org: str, repo: str, branch: str = "main") -> dict:
    """DAG-Generierung (Scan) für einen Branch anstoßen."""
    return _req("POST", f"/api/repos/{org}/{repo}/pipelines/scan", form={"branch": branch})


@mcp.tool()
def trigger_pipeline(
    org: str,
    repo: str,
    branch: str = "main",
    pipeline: str = "",
    steps: str = "",
    deps: str = "exact",
) -> dict:
    """Pipeline ausführen (pipeline=Name) oder einzelne steps (kommagetrennt)."""
    return _req(
        "POST",
        f"/api/repos/{org}/{repo}/pipelines/trigger",
        form={"branch": branch, "pipeline": pipeline, "steps": steps, "deps": deps},
    )


@mcp.tool()
def cancel_pipeline(org: str, repo: str, branch: str = "main") -> dict:
    """Abbruch des laufenden Runs anfordern (kooperativ)."""
    return _req("POST", f"/api/repos/{org}/{repo}/pipelines/cancel", form={"branch": branch})


@mcp.tool()
def list_schedules(org: str, repo: str) -> dict:
    """Cron-Schedules eines Repos."""
    return _req("GET", f"/api/repos/{org}/{repo}/schedules")


@mcp.tool()
def set_schedule(
    org: str, repo: str, branch: str, pipeline: str, cron: str, enabled: bool = True
) -> dict:
    """Schedule (Cron) für Pipeline+Branch setzen/aktualisieren."""
    return _req(
        "POST",
        f"/api/repos/{org}/{repo}/schedules",
        form={"branch": branch, "pipeline": pipeline, "cron": cron, "enabled": enabled},
    )


@mcp.tool()
def delete_schedule(org: str, repo: str, branch: str, pipeline: str) -> dict:
    """Schedule eines Branches/Pipelines löschen."""
    return _req(
        "DELETE",
        f"/api/repos/{org}/{repo}/schedules",
        query={"branch": branch, "pipeline": pipeline},
    )


# ── Berechtigungen ──────────────────────────────────────────────────────────


@mcp.tool()
def get_repo_permissions(org: str, repo: str) -> dict:
    """Eigene Rolle, DB-Overrides und Gitea-Rolle eines Projekts.

    Enthält ``my_source`` (z. B. ``admin``, ``project-direct``,
    ``project-group:<id>``) und ``project_permissions`` (Gruppen- und
    Override-Rechte auf Projektebene).
    """
    return _req("GET", f"/api/repos/{org}/{repo}/permissions")


@mcp.tool()
def set_repo_permission(
    org: str, repo: str, username: str, role: str, scope: str = "repo", target: str = ""
) -> dict:
    """Permission-Override setzen. role: read|write|admin; scope: project|repo|app|pipeline|dataset."""
    return _req(
        "PUT",
        f"/api/repos/{org}/{repo}/permissions",
        json_body={"username": username, "role": role, "scope": scope, "target": target},
    )


@mcp.tool()
def remove_repo_permission(org: str, repo: str, override_id: int) -> dict:
    """Permission-Override per ID entfernen (nur Admins/Owner)."""
    return _req("DELETE", f"/api/repos/{org}/{repo}/permissions/{override_id}")


@mcp.tool()
def my_role(org: str, repo: str) -> dict:
    """Eigene Rolle auf einem Repo/App."""
    return _req("GET", f"/api/repos/{org}/{repo}/my-role")


@mcp.tool()
def list_project_group_permissions(org: str, repo: str) -> dict:
    """Gruppenrechte eines Projekts (mindestens Leserecht).

    Liefert die Rollen aller Benutzergruppen auf Projektebene.
    """
    return _req(
        "GET",
        f"/api/projects/{_seg(org)}/{_seg(repo)}/group-permissions",
    )


@mcp.tool()
def set_project_group_permission(
    org: str, repo: str, group: str, role: ProjectRole
) -> dict:
    """Projektrolle für eine Benutzergruppe setzen (nur Admin am Projekt).

    role: read|write|admin. Der Body ist ``{"role": ...}``.
    """
    return _req(
        "PUT",
        f"/api/projects/{_seg(org)}/{_seg(repo)}/group-permissions/{_seg(group)}",
        json_body={"role": role},
    )


@mcp.tool()
def remove_project_group_permission(org: str, repo: str, group: str) -> dict:
    """Projektrolle einer Benutzergruppe entfernen (nur Admin am Projekt)."""
    return _req(
        "DELETE",
        f"/api/projects/{_seg(org)}/{_seg(repo)}/group-permissions/{_seg(group)}",
    )


@mcp.tool()
def get_project_effective_permissions(
    org: str, repo: str, username: str = ""
) -> dict:
    """Effektive Projektrollen inkl. Quelle (``source``).

    source: ``admin`` | ``project`` | ``project-direct`` | ``group:<id>`` |
    ``project-group:<id>``. Ohne ``username`` wird die vollständige Liste
    bewertet (nur für Projekt-Admins).
    """
    return _req(
        "GET",
        f"/api/projects/{_seg(org)}/{_seg(repo)}/effective-permissions",
        query={"username": username},
    )


# ── User / API-Keys ─────────────────────────────────────────────────────────


@mcp.tool()
def list_users() -> Any:
    """Bekannte Benutzer."""
    return _req("GET", "/api/users")


@mcp.tool()
def list_user_names() -> Any:
    """Benutzernamen (kompakt)."""
    return _req("GET", "/api/users/names")


@mcp.tool()
def create_user(
    username: str,
    email: str = "",
    groups: list[str] | None = None,
    is_admin: bool = False,
) -> dict:
    """Benutzer anlegen (nur Admins; idempotent).

    Die API antwortet mit 201 für einen neuen und 200 für einen bereits
    vorhandenen Namen; das Feld ``created`` im Ergebnis zeigt den Fall an.
    ``groups`` sind verwaltete Gruppen, in die der Nutzer aufgenommen wird.
    Nach ``delete_user`` ist derselbe Name sofort wieder anlegbar.
    """
    return _req(
        "POST",
        "/api/users",
        json_body={
            "username": username,
            "email": email,
            "groups": groups or [],
            "is_admin": is_admin,
        },
    )


@mcp.tool()
def delete_user(username: str) -> dict:
    """Benutzer hart löschen (nur Admins).

    Entfernt Gruppenmitgliedschaften; Dataset- und Projekt-ACLs bleiben
    bewusst erhalten (``acl_entries_kept``). Fehler: 400 bei Selbstlöschung,
    403 ohne Admin-Rechte, 404 bei unbekanntem Nutzer, 409 beim letzten Admin.
    """
    return _req("DELETE", f"/api/users/{_seg(username)}")


@mcp.tool()
def set_user_admin(username: str, is_admin: bool = True) -> dict:
    """Admin-Flag eines Benutzers setzen."""
    return _req(
        "POST", f"/api/users/{username}/admin", form={"is_admin": is_admin}
    )


@mcp.tool()
def list_api_users() -> Any:
    """API-Benutzer (für MCP/Agenten)."""
    return _req("GET", "/api/api-users")


@mcp.tool()
def create_api_user(username: str, label: str = "", is_admin: bool = False) -> dict:
    """API-Benutzer anlegen/aktualisieren (nur Admins)."""
    return _req(
        "POST", "/api/api-users", form={"username": username, "label": label, "is_admin": is_admin}
    )


@mcp.tool()
def delete_api_user(username: str) -> dict:
    """API-Benutzer samt Keys löschen (nur Admins)."""
    return _req("DELETE", f"/api/api-users/{username}")


@mcp.tool()
def create_api_key(username: str) -> dict:
    """Neuen API-Key erzeugen; Klartext wird einmalig zurückgegeben."""
    return _req("POST", f"/api/api-users/{username}/keys")


@mcp.tool()
def revoke_api_key(username: str, key_id: int) -> dict:
    """API-Key widerrufen."""
    return _req("DELETE", f"/api/api-users/{username}/keys/{key_id}")


# ── Benutzergruppen (ACL) ───────────────────────────────────────────────────


@mcp.tool()
def list_groups() -> dict:
    """Alle Benutzergruppen. Admins sehen Mitglieder, andere nur die Namen."""
    return _req("GET", "/api/groups")


@mcp.tool()
def create_group(name: str, description: str = "") -> dict:
    """Benutzergruppe anlegen (nur Admins).

    name: A-Z, a-z, 0-9, '.', '_', '-', max. 64 Zeichen.
    """
    return _req(
        "POST", "/api/groups", json_body={"name": name, "description": description}
    )


@mcp.tool()
def get_group(group: str) -> dict:
    """Eine Gruppe inklusive Mitglieder (nur Admins; 404 wenn unbekannt)."""
    return _req("GET", f"/api/groups/{_seg(group)}")


@mcp.tool()
def delete_group(group: str) -> dict:
    """Benutzergruppe löschen (nur Admins; 404 wenn unbekannt)."""
    return _req("DELETE", f"/api/groups/{_seg(group)}")


@mcp.tool()
def add_group_member(group: str, username: str) -> dict:
    """Mitglied zu einer Gruppe hinzufügen (idempotent, nur Admins)."""
    return _req(
        "PUT",
        f"/api/groups/{_seg(group)}/members/{_seg(username)}",
    )


@mcp.tool()
def remove_group_member(group: str, username: str) -> dict:
    """Mitglied aus einer Gruppe entfernen (nur Admins; 404 wenn kein Mitglied)."""
    return _req(
        "DELETE",
        f"/api/groups/{_seg(group)}/members/{_seg(username)}",
    )


@mcp.tool()
def list_user_groups(username: str) -> dict:
    """Gruppen eines Nutzers (verwaltet + Authelia).

    Admins dürfen alle Nutzer abfragen, andere nur sich selbst.
    """
    return _req("GET", f"/api/users/{_seg(username)}/groups")


# ── Settings ────────────────────────────────────────────────────────────────


@mcp.tool()
def get_settings(key: str = "") -> Any:
    """Einstellungen (alle oder eine per key)."""
    return _req("GET", "/api/settings", query={"key": key})


@mcp.tool()
def set_setting(key: str, value: str) -> dict:
    """Einstellung setzen."""
    return _req("POST", "/api/settings", query={"key": key, "value": value})


@mcp.tool()
def delete_setting(key: str) -> dict:
    """Einstellung löschen."""
    return _req("DELETE", f"/api/settings/{key}")


@mcp.tool()
def clear_settings() -> dict:
    """Alle (eigenen) Einstellungen löschen."""
    return _req("POST", "/api/settings/clear")


@mcp.tool()
def list_organizations() -> dict:
    """Analyse-Organisationen."""
    return _req("GET", "/api/settings/organizations")


@mcp.tool()
def add_organization(name: str) -> dict:
    """Analyse-Organisation hinzufügen."""
    return _req("POST", "/api/settings/organizations", form={"name": name})


@mcp.tool()
def remove_organization(name: str) -> dict:
    """Analyse-Organisation entfernen."""
    return _req("DELETE", f"/api/settings/organizations/{name}")


@mcp.tool()
def list_app_organizations() -> dict:
    """App-Organisationen."""
    return _req("GET", "/api/settings/app-organizations")


@mcp.tool()
def add_app_organization(name: str) -> dict:
    """App-Organisation hinzufügen."""
    return _req("POST", "/api/settings/app-organizations", form={"name": name})


@mcp.tool()
def remove_app_organization(name: str) -> dict:
    """App-Organisation entfernen."""
    return _req("DELETE", f"/api/settings/app-organizations/{name}")


@mcp.tool()
def list_seafile_buckets() -> dict:
    """Konfigurierte Seafile-Buckets."""
    return _req("GET", "/api/settings/seafile-buckets")


@mcp.tool()
def add_seafile_bucket(path: str) -> dict:
    """Seafile-Bucket (Pfad) hinzufügen."""
    return _req("POST", "/api/settings/seafile-buckets", form={"path": path})


@mcp.tool()
def remove_seafile_bucket(path: str) -> dict:
    """Seafile-Bucket entfernen."""
    return _req("DELETE", f"/api/settings/seafile-buckets/{path}")


@mcp.tool()
def export_backup() -> Any:
    """Konfigurations-Backup exportieren."""
    return _req("GET", "/api/settings/backup/export")


@mcp.tool()
def import_backup(data: dict) -> dict:
    """Konfigurations-Backup importieren (JSON-Body)."""
    return _req("POST", "/api/settings/backup/import", json_body=data)


# ── Storage / Datasets ──────────────────────────────────────────────────────


@mcp.tool()
def list_storage_providers() -> Any:
    """Verfügbare Storage-Provider."""
    return _req("GET", "/api/storage/providers")


@mcp.tool()
def list_datasets() -> Any:
    """Homelab-Datasets (Registry)."""
    return _req("GET", "/api/homelab/datasets")


@mcp.tool()
def get_dataset(name: str) -> Any:
    """Ein Homelab-Dataset per Name/Pfad."""
    return _req("GET", f"/api/homelab/datasets/{name}")


@mcp.tool()
def list_manual_datasets(provider: str = "", bucket: str = "") -> dict:
    """Manuell hochgeladene Datasets."""
    return _req("GET", "/api/storage/manual-datasets", query={"provider": provider, "bucket": bucket})


@mcp.tool()
def upload_dataset(
    name: str,
    provider: str,
    bucket: str,
    files: list[str],
    branch: str = "main",
    description: str = "",
    raw: bool = False,
    update_dataset: str = "",
) -> dict:
    """Dataset aus lokalen Dateien hochladen (Multipart; Admin).

    files: lokale Pfade. Startet einen Hintergrund-Job (upload_status prüfen).
    """
    multipart = []
    handles = []
    try:
        for path in files:
            fh = open(path, "rb")  # noqa: SIM115 - im finally geschlossen
            handles.append(fh)
            multipart.append(("files", (os.path.basename(path), fh)))
        form = {
            "name": name,
            "provider": provider,
            "bucket": bucket,
            "branch": branch,
            "description": description,
            "raw": raw,
            "update_dataset": update_dataset,
        }
        return _req("POST", "/api/storage/upload", form=form, files=multipart)
    finally:
        for fh in handles:
            fh.close()


@mcp.tool()
def upload_status(job_id: str) -> dict:
    """Status eines Upload-Jobs."""
    return _req("GET", f"/api/storage/upload/status/{job_id}")


@mcp.tool()
def delete_dataset(provider: str, bucket: str, dataset_id: str) -> dict:
    """Dataset löschen."""
    return _req("POST", f"/api/storages/{provider}/{bucket}/datasets/delete", form={"dataset_id": dataset_id})


@mcp.tool()
def delete_dataset_branches(
    provider: str, bucket: str, dataset_id: str, branches: list[str]
) -> dict:
    """Ausgewählte Branches eines Datasets löschen."""
    return _req(
        "POST",
        f"/api/storages/{provider}/{bucket}/{dataset_id}/branches/delete",
        form={"branches": branches},
    )


@mcp.tool()
def checkpoint_dataset(provider: str, bucket: str, dataset_id: str, branch: str = "") -> dict:
    """Delta-Checkpoint für einen Branch erzeugen."""
    return _req(
        "POST",
        f"/api/storages/{provider}/{bucket}/{dataset_id}/versions/checkpoint",
        form={"branch": branch},
    )


@mcp.tool()
def delete_dataset_versions(
    provider: str, bucket: str, dataset_id: str, branch: str, versions: list[int]
) -> dict:
    """Ausgewählte, sichere Delta-Log-Versionen entfernen."""
    return _req(
        "POST",
        f"/api/storages/{provider}/{bucket}/{dataset_id}/versions/delete",
        form={"branch": branch, "versions": versions},
    )


@mcp.tool()
def vacuum_dataset(
    provider: str, bucket: str, dataset_id: str, branch: str = "", retention_hours: int = 0
) -> dict:
    """Nicht referenzierte Datendateien eines Datasets entfernen."""
    return _req(
        "POST",
        f"/api/storages/{provider}/{bucket}/{dataset_id}/versions/vacuum",
        form={"branch": branch, "retention_hours": retention_hours},
    )


@mcp.tool()
def get_dataset_permissions(provider: str, bucket: str, dataset_id: str) -> dict:
    """Direkte Nutzer- und Gruppenrechte eines Datasets."""
    return _req(
        "GET",
        f"/api/datasets/{_seg(provider)}/{_seg(bucket)}/{_seg(dataset_id)}/permissions",
    )


@mcp.tool()
def set_dataset_permission(
    provider: str,
    bucket: str,
    dataset_id: str,
    username: str,
    role: DatasetRole,
) -> dict:
    """Direkte Dataset-Rolle für einen Nutzer setzen.

    role: read|write|admin. Erfordert Admin- oder Dataset-Verwaltungsrecht.
    """
    return _req(
        "PUT",
        f"/api/datasets/{_seg(provider)}/{_seg(bucket)}/{_seg(dataset_id)}"
        f"/permissions/{_seg(username)}",
        json_body={"role": role},
    )


@mcp.tool()
def remove_dataset_permission(
    provider: str, bucket: str, dataset_id: str, username: str
) -> dict:
    """Direktes Dataset-Recht eines Nutzers entfernen."""
    return _req(
        "DELETE",
        f"/api/datasets/{_seg(provider)}/{_seg(bucket)}/{_seg(dataset_id)}"
        f"/permissions/{_seg(username)}",
    )


@mcp.tool()
def set_dataset_group_permission(
    provider: str,
    bucket: str,
    dataset_id: str,
    group: str,
    role: DatasetRole,
) -> dict:
    """Dataset-Rolle für eine Benutzergruppe setzen.

    role: read|write|admin. Erfordert Admin- oder Dataset-Verwaltungsrecht.
    """
    return _req(
        "PUT",
        f"/api/datasets/{_seg(provider)}/{_seg(bucket)}/{_seg(dataset_id)}"
        f"/group-permissions/{_seg(group)}",
        json_body={"role": role},
    )


@mcp.tool()
def remove_dataset_group_permission(
    provider: str, bucket: str, dataset_id: str, group: str
) -> dict:
    """Dataset-Rolle einer Benutzergruppe entfernen."""
    return _req(
        "DELETE",
        f"/api/datasets/{_seg(provider)}/{_seg(bucket)}/{_seg(dataset_id)}"
        f"/group-permissions/{_seg(group)}",
    )


@mcp.tool()
def get_effective_permissions(
    provider: str, bucket: str, dataset_id: str, username: str = ""
) -> dict:
    """Effektive Dataset-Rechte inkl. Quelle (admin/project/direct/group:<name>).

    Ohne username werden alle bekannten Nutzer bewertet (nur für Dataset-Admins).
    """
    return _req(
        "GET",
        f"/api/datasets/{_seg(provider)}/{_seg(bucket)}/{_seg(dataset_id)}"
        "/effective-permissions",
        query={"username": username},
    )


# ── Homelab-Core ────────────────────────────────────────────────────────────


@mcp.tool()
def homelab_projects() -> Any:
    """Homelab-Projekte (Registry)."""
    return _req("GET", "/api/homelab/projects")


@mcp.tool()
def homelab_connectors() -> Any:
    """Homelab-Connectoren."""
    return _req("GET", "/api/homelab/connectors")


@mcp.tool()
def homelab_storage() -> Any:
    """Homelab-Storage-Übersicht."""
    return _req("GET", "/api/homelab/storage")


@mcp.tool()
def homelab_registry() -> Any:
    """Homelab-Dataset-Registry."""
    return _req("GET", "/api/homelab/registry")


@mcp.tool()
def homelab_registry_entry(uuid: str) -> Any:
    """Registry-Eintrag per UUID."""
    return _req("GET", f"/api/homelab/registry/{uuid}")


@mcp.tool()
def worker_jobs() -> Any:
    """Homelab-Worker-Jobs."""
    return _req("GET", "/api/homelab/worker/jobs")


@mcp.tool()
def worker_job(job_id: str) -> Any:
    """Homelab-Worker-Job per ID."""
    return _req("GET", f"/api/homelab/worker/jobs/{job_id}")


@mcp.tool()
def monitor_ci() -> Any:
    """CI-Monitor-Status."""
    return _req("GET", "/api/homelab/monitor/ci")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
