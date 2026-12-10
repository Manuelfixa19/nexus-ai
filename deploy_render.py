#!/usr/bin/env python3
"""Cria o serviço NEXUS AI no Render usando a API oficial.

Lê a API key de ~/.config/nexus/render_api_key (nunca do chat) e a chave da
OpenRouter do .env local. Uso:

    python deploy_render.py            # cria o serviço
    python deploy_render.py --check    # só valida a API key e lista workspaces
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = "https://api.render.com/v1"
SERVICE_NAME = os.getenv("SERVICE_NAME", "nexus-ai")
REPO_URL = "https://github.com/Manuelfixa19/nexus-ai"
BRANCH = "main"
REGION = os.getenv("RENDER_REGION", "oregon")


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("OPENROUTER_KEY", "OPENROUTER_MODEL"):
        if os.getenv(k):
            env[k] = os.environ[k]
    return env


def api_key() -> str:
    path = Path(
        os.getenv("RENDER_KEY_FILE", Path.home() / ".config/nexus/render_api_key")
    )
    if not path.exists() or not path.read_text().strip():
        sys.exit(
            f"API key do Render não encontrada em {path}.\n"
            "Crie em https://dashboard.render.com/u/settings#api-keys e salve nesse arquivo."
        )
    return path.read_text().strip()


def call(method: str, path: str, key: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return e.code, {"raw": raw.decode("utf-8", "replace")}
    except urllib.error.URLError as e:
        sys.exit(f"Falha de rede ao falar com o Render: {e.reason}")


def main() -> int:
    key = api_key()
    check_only = "--check" in sys.argv

    status, owners = call("GET", "/owners?limit=20", key)
    if status != 200:
        print(f"API key inválida ou sem permissão (HTTP {status}): {owners}")
        return 1

    print("Workspaces disponíveis:")
    for item in owners:
        owner = item.get("owner", {})
        print(f"  - {owner.get('name')} ({owner.get('id')})")
    if check_only:
        return 0

    if "--status" in sys.argv:
        status, data = call("GET", f"/services?name={SERVICE_NAME}&limit=20", key)
        if status != 200:
            print(f"Erro ao consultar (HTTP {status}): {data}")
            return 1
        found = [item["service"] for item in data]
        if not found:
            print(f"Nenhum serviço chamado '{SERVICE_NAME}'.")
            return 1
        for svc in found:
            details = svc.get("serviceDetails", {}) or {}
            print(f"  ID:      {svc.get('id')}")
            print(f"  Nome:    {svc.get('name')}")
            print(f"  URL:     {details.get('url') or '(ainda sem URL)'}")
            print(f"  Suspenso: {svc.get('suspended')}")
            print(f"  Deploy:  https://dashboard.render.com/web/{svc.get('id')}")
        return 0

    owner_id = owners[0]["owner"]["id"]
    env = load_env()
    openrouter_key = env.get("OPENROUTER_KEY", "").strip()
    if not openrouter_key:
        print("OPENROUTER_KEY não encontrada no .env.")
        return 1

    payload = {
        "type": "web_service",
        "name": SERVICE_NAME,
        "ownerId": owner_id,
        "repo": REPO_URL,
        "branch": BRANCH,
        "autoDeploy": "yes",
        "envVars": [
            {"key": "OPENROUTER_KEY", "value": openrouter_key},
            {"key": "OPENROUTER_MODEL", "value": env.get("OPENROUTER_MODEL", "deepseek/deepseek-chat")},
            {"key": "NEXUS_HOSTED", "value": "1"},
            {"key": "NEXUS_MAX_TOOLS", "value": "read"},
        ],
        "serviceDetails": {
            "runtime": "docker",
            "plan": "free",
            "region": REGION,
            "healthCheckPath": "/api/health",
            "envSpecificDetails": {
                "dockerfilePath": "./Dockerfile",
                "dockerContext": ".",
            },
        },
    }

    print(f"Criando serviço '{SERVICE_NAME}' no workspace {owner_id}...")
    status, created = call("POST", "/services", key, payload)
    if status not in (200, 201):
        print(f"Erro ao criar (HTTP {status}):")
        print(json.dumps(created, indent=2, ensure_ascii=False))
        if status == 409:
            print("\nDica: já existe um serviço com esse nome. Use SERVICE_NAME=outro-nome.")
        return 1

    svc = created.get("service", {})
    sid = svc.get("id", "")
    print("\nServiço criado!")
    print(f"  ID:        {sid}")
    print(f"  Dashboard: https://dashboard.render.com/web/{sid}")
    print("  Deploy em andamento (leva ~3 min). A URL sai em serviceDetails.url;")
    print("  acompanhe pelo dashboard ou rode `python deploy_render.py --status`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
