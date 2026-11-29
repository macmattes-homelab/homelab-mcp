# homelab-mcp

MCP-Server (stdio) für die HomeLab-Frontend-API. Agenten bedienen damit
Projekte/Repos und Apps **typisiert**, statt HTML-Formulare/HTMX zu raten.

## Was es kann

Baut auf der JSON-API des Frontends auf und deckt **alle** Funktionsbereiche
ab (108 Tools). Für jeden nicht vorab abgedeckten Fall gibt es zusätzlich:

- `list_endpoints` — OpenAPI-Spec des Frontends (Pfad → Methoden/Parameter)
- `call_api(method, path, query, json_body, form)` — generischer Aufruf **jedes**
  Endpunkts

Bereiche:

| Bereich | Tools (Auszug) |
| --- | --- |
| System | `health`, `list_tasks`, `get_task`, `refresh_cache`, `gateway_status`, `list_endpoints`, `call_api` |
| Projekte/Repos | `list_projects`, `create_project`, `add_repo`, `attach_repo`, `assign_repo_project`, `unassign_repo`, `delete_repo`, `list_repos`, `validate_project_name`, `run_status`, `get_dag` |
| Apps | `list_apps`, `app_deploy`, `app_enable`, `app_disable`, `app_redeploy`, `app_stop`, `app_restart`, `app_build_preview`, `app_logs`, `app_remove`, `cleanup_previews` |
| Pipelines | `list_pipelines`, `get_pipeline`, `delete_pipeline`, `bulk_delete_pipelines`, `scan_pipeline`, `trigger_pipeline`, `cancel_pipeline`, `list_schedules`, `set_schedule`, `delete_schedule` |
| Berechtigungen | `get_repo_permissions`, `set_repo_permission`, `remove_repo_permission`, `my_role` |
| Projekt-Rechte | `list_project_group_permissions`, `set_project_group_permission`, `remove_project_group_permission`, `get_project_effective_permissions` |
| Gruppen | `list_groups`, `create_group`, `get_group`, `delete_group`, `add_group_member`, `remove_group_member`, `list_user_groups` |
| User/API-Keys | `list_users`, `list_user_names`, `create_user`, `delete_user`, `set_user_admin`, `list_api_users`, `create_api_user`, `delete_api_user`, `create_api_key`, `revoke_api_key` |
| Settings | `get_settings`, `set_setting`, `delete_setting`, `clear_settings`, `list/add/remove_organization`, `list/add/remove_app_organization`, `list/add/remove_seafile_bucket`, `export/import_backup` |
| Storage/Datasets | `list_storage_providers`, `list_datasets`, `get_dataset`, `upload_dataset`, `upload_status`, `delete_dataset`, `delete_dataset_branches`, `checkpoint_dataset`, `delete_dataset_versions`, `vacuum_dataset` |
| Dataset-Rechte | `get_dataset_permissions`, `set_dataset_permission`, `remove_dataset_permission`, `set_dataset_group_permission`, `remove_dataset_group_permission`, `get_effective_permissions` |
| Homelab-Core | `homelab_projects`, `homelab_connectors`, `homelab_storage`, `homelab_registry`, `homelab_registry_entry`, `worker_jobs`, `worker_job`, `monitor_ci` |

Welche Art ein Repo ist (App/Analyse), bestimmt das Repo selbst über die Datei
`.homelab-kind` (Inhalt `app` oder `analysis`).

## Beispielaufrufe

```python
# Benutzer (nur Admins; idempotent, 201 neu / 200 vorhanden)
create_user(username="alice", email="alice@example.org",
            groups=["analysts"], is_admin=False)
delete_user(username="alice")  # Gruppen weg, Dataset-/Projekt-ACLs bleiben

# Gruppen (nur Admins dürfen schreiben)
list_groups()
create_group(name="analysts", description="Daten-Team")
add_group_member(group="analysts", username="alice")
list_user_groups(username="alice")

# Dataset-Rechte (role: read|write|admin)
set_dataset_permission(
    provider="s3", bucket="datalake", dataset_id="sales-2026",
    username="alice", role="write",
)
set_dataset_group_permission(
    provider="s3", bucket="datalake", dataset_id="sales-2026",
    group="analysts", role="read",
)
get_effective_permissions(
    provider="s3", bucket="datalake", dataset_id="sales-2026", username="alice",
)

# Projekt-Rechte (role: read|write|admin, nur Admin am Projekt)
list_project_group_permissions(org="HomeLab", repo="homelab-mcp")
set_project_group_permission(
    org="HomeLab", repo="homelab-mcp", group="analysts", role="write",
)
remove_project_group_permission(org="HomeLab", repo="homelab-mcp", group="analysts")
get_project_effective_permissions(org="HomeLab", repo="homelab-mcp", username="alice")
# -> source: admin | project | project-direct | group:<id> | project-group:<id>
```

`get_repo_permissions` liefert zusätzlich `my_source` und
`project_permissions` (Gruppen- und Override-Rechte auf Projektebene).

Fehler der API kommen als `HomelabAPIError` mit `status_code` und `detail`
zurück; die Meldung enthält eine verständliche Einordnung, z. B.
`HTTP 403 (Zugriff verweigert): Nur Admins dürfen Gruppen verwalten`.

## Installation

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Konfiguration (Umgebung)

| Variable | Beschreibung |
| --- | --- |
| `HOMELAB_FRONTEND_URL` | Basis-URL (Default `https://homelab.example.com`) |
| `HOMELAB_API_KEY` | API-Key, gesendet als Header `X-API-Key` |

API-Key im Frontend unter **Settings → API-Keys** anlegen.

## Start (stdio)

```bash
HOMELAB_API_KEY=... python -m homelab_mcp
# oder (nach pip install .):
HOMELAB_API_KEY=... homelab-mcp
```

## MCP-Client-Config

```json
{
  "mcpServers": {
    "homelab": {
      "command": "python3",
      "args": ["/pfad/zu/homelab-mcp/homelab_mcp.py"],
      "env": {
        "HOMELAB_FRONTEND_URL": "https://homelab.example.com",
        "HOMELAB_API_KEY": "<api-key>"
      }
    }
  }
}
```

## Checks

```bash
.venv/bin/pip install ruff pytest
.venv/bin/ruff check homelab_mcp.py tests/
.venv/bin/python -m pytest -q
.venv/bin/python -c "import homelab_mcp; print('ok')"
```
