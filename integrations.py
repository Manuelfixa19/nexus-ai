#!/usr/bin/env python3
"""Integrações externas por conta: GitHub e Vercel.

Cada conta usa o PRÓPRIO token. Nada aqui lê variáveis do dono do site,
nenhum token é gravado em arquivo/log e nenhum token volta para o navegador.

- `github`: criar repositório, listar, ler e gravar arquivos (usa o token
  pessoal do usuário; o repositório fica na conta dele).
- `deploy`: publicar na Vercel os arquivos da pasta de trabalho da conta.
"""
from __future__ import annotations

import base64
import fnmatch
import json
import os
import re
from pathlib import Path

try:
    import requests
except ImportError:  # a CLI pode rodar sem requests; o site sempre tem
    requests = None

GITHUB_API = "https://api.github.com"
VERCEL_API = "https://api.vercel.com"
TIMEOUT = 30
MAX_DEPLOY_FILES = 100
MAX_DEPLOY_BYTES = 4 * 1024 * 1024
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    ".mypy_cache", ".pytest_cache", ".idea", ".vscode", "dist", "build",
}
SKIP_FILES = {".DS_Store", "Thumbs.db"}


class IntegrationError(Exception):
    """Erro de integração com mensagem segura (sem token)."""


def mask_token(token: str) -> str:
    token = str(token or "")
    if len(token) <= 4:
        return "••••" if token else ""
    return "••••" + token[-4:]


def _need_requests() -> None:
    if requests is None:
        raise IntegrationError("a biblioteca requests não está instalada no servidor")


def _json_or_text(resp) -> str:
    try:
        return json.dumps(resp.json(), ensure_ascii=False)[:400]
    except Exception:
        return (resp.text or "")[:400]


def _github_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "NEXUS-AI",
    }


def _vercel_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _req(method: str, url: str, *, headers: dict, payload: dict | None = None):
    _need_requests()
    try:
        return requests.request(
            method, url, headers=headers, json=payload, timeout=TIMEOUT
        )
    except requests.Timeout:
        raise IntegrationError("o serviço demorou demais para responder")
    except requests.RequestException as e:
        raise IntegrationError(f"não consegui falar com o serviço ({e.__class__.__name__})")


# --------------------------------------------------------------------------- #
# Validação dos tokens
# --------------------------------------------------------------------------- #
def verify_github(token: str) -> dict:
    token = str(token or "").strip()
    if not token:
        raise IntegrationError("cole o token do GitHub")
    r = _req("GET", f"{GITHUB_API}/user", headers=_github_headers(token))
    if r.status_code == 401:
        raise IntegrationError("o GitHub recusou este token")
    if r.status_code != 200:
        raise IntegrationError(f"o GitHub respondeu {r.status_code}")
    data = r.json() if isinstance(r.json(), dict) else {}
    scopes = (r.headers.get("x-oauth-scopes") or "").strip()
    return {
        "login": str(data.get("login") or ""),
        "name": str(data.get("name") or ""),
        "scopes": scopes,
        "can_create": bool(data.get("login")),
    }


def verify_vercel(token: str) -> dict:
    token = str(token or "").strip()
    if not token:
        raise IntegrationError("cole o token da Vercel")
    r = _req("GET", f"{VERCEL_API}/v2/user", headers=_vercel_headers(token))
    if r.status_code in (401, 403):
        raise IntegrationError("a Vercel recusou este token")
    if r.status_code != 200:
        raise IntegrationError(f"a Vercel respondeu {r.status_code}")
    data = r.json() if isinstance(r.json(), dict) else {}
    user = data.get("user") if isinstance(data.get("user"), dict) else data
    return {
        "login": str(user.get("username") or user.get("email") or ""),
        "name": str(user.get("name") or ""),
    }


VERIFIERS = {"github": verify_github, "vercel": verify_vercel}


def verify(provider: str, token: str) -> dict:
    fn = VERIFIERS.get(provider)
    if not fn:
        raise IntegrationError("integração desconhecida")
    return fn(token)


# --------------------------------------------------------------------------- #
# GitHub
# --------------------------------------------------------------------------- #
def _repo_parts(call: dict) -> tuple[str, str]:
    repo = str(call.get("repo") or "").strip().strip("/")
    if repo.count("/") == 1 and not call.get("owner"):
        owner, name = repo.split("/", 1)
    else:
        owner = str(call.get("owner") or "").strip()
        name = str(call.get("name") or repo).strip()
    if not owner or not name:
        raise IntegrationError("informe o repositório no formato dono/repositorio")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise IntegrationError("nome de repositório inválido")
    return owner, name


def _github_call(token: str, method: str, path: str, payload: dict | None = None):
    r = _req(method, GITHUB_API + path, headers=_github_headers(token), payload=payload)
    if r.status_code in (401, 403):
        raise IntegrationError(
            "o GitHub recusou a ação. Confira se o token tem permissão de "
            "repositório (repo / Administration: read and write)."
        )
    if r.status_code == 404:
        raise IntegrationError("o GitHub não encontrou o repositório ou arquivo")
    if r.status_code == 409:
        raise IntegrationError("o arquivo mudou no GitHub; leia de novo e repita")
    if r.status_code not in (200, 201, 204):
        raise IntegrationError(f"o GitHub respondeu {r.status_code}: {_json_or_text(r)}")
    try:
        return r.json()
    except Exception:
        return {}


def github_action(token: str, call: dict) -> str:
    action = str(call.get("action") or "whoami").strip().lower()
    if action in {"whoami", "me", "conta"}:
        data = _github_call(token, "GET", "/user")
        return (
            f"GitHub conectado como {data.get('login')} "
            f"({data.get('name') or 'sem nome'}). "
            f"Repositórios públicos: {data.get('public_repos', 0)}."
        )

    if action in {"list_repos", "repos", "listar"}:
        data = _github_call(token, "GET", "/user/repos?per_page=30&sort=updated")
        if not isinstance(data, list) or not data:
            return "Nenhum repositório encontrado nesta conta."
        lines = [
            f"- {item.get('full_name')} ({'privado' if item.get('private') else 'público'})"
            f" — {item.get('html_url')}"
            for item in data
            if isinstance(item, dict)
        ]
        return "\n".join(lines[:30])

    if action in {"create_repo", "criar_repo", "new_repo"}:
        name = str(call.get("name") or call.get("repo") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name or ""):
            raise IntegrationError("nome do repositório inválido (use letras, números, _ . -)")
        payload = {
            "name": name,
            "private": bool(call.get("private", True)),
            "description": str(call.get("description") or "Criado pelo NEXUS AI")[:300],
            "auto_init": True,
        }
        data = _github_call(token, "POST", "/user/repos", payload)
        return (
            f"ok: repositório criado: {data.get('full_name')} "
            f"({data.get('html_url')}) em {data.get('default_branch', 'main')}"
        )

    if not str(call.get("owner") or "").strip() and "/" not in str(call.get("repo") or ""):
        me = _github_call(token, "GET", "/user")
        call = dict(call)
        call["owner"] = str(me.get("login") or "")

    owner, repo = _repo_parts(call)
    branch = str(call.get("branch") or "").strip()

    if action in {"list_files", "ls", "list"}:
        path = str(call.get("path") or "").strip().strip("/")
        q = f"/repos/{owner}/{repo}/contents/{path}"
        if branch:
            q += "?ref=" + branch
        data = _github_call(token, "GET", q)
        if isinstance(data, dict):
            return f"{data.get('name')} ({data.get('type')}) {data.get('size', 0)} bytes"
        lines = [
            f"{item.get('type')}  {item.get('path')}  ({item.get('size', 0)} B)"
            for item in data
            if isinstance(item, dict)
        ]
        return "\n".join(lines) or "(pasta vazia)"

    if action in {"get_file", "read_file", "read"}:
        path = str(call.get("path") or "").strip().strip("/")
        if not path:
            raise IntegrationError("informe o caminho do arquivo")
        q = f"/repos/{owner}/{repo}/contents/{path}"
        if branch:
            q += "?ref=" + branch
        data = _github_call(token, "GET", q)
        if not isinstance(data, dict) or data.get("type") != "file":
            raise IntegrationError("o caminho não é um arquivo")
        raw = data.get("content") or ""
        try:
            text = base64.b64decode(raw).decode("utf-8", "replace")
        except Exception:
            raise IntegrationError("não consegui decodificar o arquivo")
        return f"{path} (sha {str(data.get('sha') or '')[:7]}):\n\n{text[:12000]}"

    if action in {"put_file", "write_file", "save_file", "upload", "write"}:
        path = str(call.get("path") or "").strip().strip("/")
        content = call.get("content")
        if content is None:
            content = call.get("text")
        if not path:
            raise IntegrationError("informe o caminho do arquivo")
        if not isinstance(content, str):
            raise IntegrationError("content deve ser texto")
        message = str(call.get("message") or f"Atualiza {path} pelo NEXUS AI")[:200]
        payload = {
            "message": message,
            "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        }
        if branch:
            payload["branch"] = branch
        sha = str(call.get("sha") or "").strip()
        if not sha:
            q = f"/repos/{owner}/{repo}/contents/{path}"
            if branch:
                q += "?ref=" + branch
            try:
                current = _github_call(token, "GET", q)
                if isinstance(current, dict) and current.get("sha"):
                    sha = str(current["sha"])
            except IntegrationError:
                sha = ""
        if sha:
            payload["sha"] = sha
        data = _github_call(
            token, "PUT", f"/repos/{owner}/{repo}/contents/{path}", payload
        )
        commit = (data.get("commit") or {}).get("sha") or ""
        html = (data.get("content") or {}).get("html_url") or ""
        return f"ok: {path} enviado para {owner}/{repo} (commit {commit[:7]}) {html}".strip()

    raise IntegrationError(
        "ação do GitHub desconhecida. Use: whoami, list_repos, create_repo, "
        "list_files, get_file ou put_file."
    )


# --------------------------------------------------------------------------- #
# Deploy na Vercel
# --------------------------------------------------------------------------- #
def collect_files(base_dir: Path, sub: str = "") -> list[dict]:
    """Lê os arquivos da pasta da conta para enviar como deployment inline."""
    base = Path(base_dir).resolve()
    target = (base / sub).resolve() if sub else base
    try:
        target.relative_to(base)
    except ValueError:
        raise IntegrationError("a pasta do deploy precisa estar dentro da pasta de trabalho")
    if not target.exists() or not target.is_dir():
        raise IntegrationError(f"pasta não encontrada: {target}")

    files: list[dict] = []
    total = 0
    for path in sorted(target.rglob("*")):
        if len(files) >= MAX_DEPLOY_FILES:
            break
        rel = path.relative_to(target)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.name in SKIP_FILES or not path.is_file():
            continue
        if any(fnmatch.fnmatch(path.name, pat) for pat in ("*.pyc", "*.log", "*.tmp")):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > MAX_DEPLOY_BYTES:
            continue
        total += size
        if total > MAX_DEPLOY_BYTES:
            raise IntegrationError(
                "o projeto passa de 4 MB; remova arquivos grandes ou use um repositório GitHub"
            )
        data = path.read_bytes()
        files.append({
            "file": str(rel).replace(os.sep, "/"),
            "data": base64.b64encode(data).decode("ascii"),
            "encoding": "base64",
        })
    if not files:
        raise IntegrationError("não encontrei arquivos para publicar nessa pasta")
    return files


def collect_github_files(token: str, repo: str, ref: str = "", sub: str = "") -> list[dict]:
    """Baixa um repositório do GitHub (do próprio usuário) para publicar na Vercel."""
    repo = str(repo or "").strip().strip("/")
    if "/" not in repo:
        me = _github_call(token, "GET", "/user")
        repo = f"{me.get('login')}/{repo}"
    owner, name = _repo_parts({"repo": repo})
    if not ref:
        info = _github_call(token, "GET", f"/repos/{owner}/{name}")
        ref = str(info.get("default_branch") or "main")
    tree = _github_call(
        token, "GET", f"/repos/{owner}/{name}/git/trees/{ref}?recursive=1"
    )
    entries = tree.get("items") if isinstance(tree, dict) else None
    if entries is None:
        entries = tree.get("tree") if isinstance(tree, dict) else []
    sub = str(sub or "").strip("/")
    files: list[dict] = []
    total = 0
    for item in entries or []:
        if not isinstance(item, dict) or item.get("type") != "blob":
            continue
        path = str(item.get("path") or "")
        if not path:
            continue
        rel = path[len(sub):].lstrip("/") if sub and path.startswith(sub + "/") else path
        if sub and not path.startswith(sub + "/"):
            continue
        if len(files) >= MAX_DEPLOY_FILES:
            break
        if any(part in SKIP_DIRS for part in Path(rel).parts):
            continue
        if any(fnmatch.fnmatch(Path(rel).name, pat) for pat in ("*.pyc", "*.log", "*.tmp", ".DS_Store")):
            continue
        size = int(item.get("size") or 0)
        if size > MAX_DEPLOY_BYTES:
            continue
        total += size
        if total > MAX_DEPLOY_BYTES:
            raise IntegrationError(
                "o repositório passa de 4 MB; publique pela integração da Vercel com o GitHub"
            )
        blob = _github_call(
            token, "GET", f"/repos/{owner}/{name}/git/blobs/{item.get('sha')}"
        )
        raw = str(blob.get("content") or "")
        try:
            data = base64.b64decode(raw)
        except Exception:
            raise IntegrationError(f"não consegui baixar {rel}")
        files.append({
            "file": rel,
            "data": base64.b64encode(data).decode("ascii"),
            "encoding": "base64",
        })
    if not files:
        raise IntegrationError("não encontrei arquivos no repositório para publicar")
    return files


def deploy_action(token: str, call: dict, base_dir: Path, github_token: str = "") -> str:
    action = str(call.get("action") or "vercel").strip().lower()
    if action in {"status", "state"}:
        dep_id = str(call.get("id") or "").strip()
        if not dep_id:
            raise IntegrationError("informe o id do deployment")
        r = _req("GET", f"{VERCEL_API}/v13/deployments/{dep_id}", headers=_vercel_headers(token))
        if r.status_code != 200:
            raise IntegrationError(f"a Vercel respondeu {r.status_code}: {_json_or_text(r)}")
        data = r.json()
        return (
            f"deployment {data.get('id')}: {data.get('readyState')} — "
            f"https://{data.get('url')}"
        )

    if action not in {"vercel", "deploy", "publicar", "publish"}:
        raise IntegrationError("ação desconhecida. Use: vercel ou status.")

    source = str(call.get("source") or "workspace").strip().lower()
    sub = str(call.get("path") or call.get("dir") or "").strip().strip("/")
    repo = str(call.get("repo") or "").strip()
    if source in {"github", "repo", "repositorio", "repositório"}:
        if not github_token:
            raise IntegrationError(
                "para publicar direto do GitHub, conecte também o token do GitHub"
            )
        if not repo:
            raise IntegrationError("informe o repositório (dono/repositorio) para publicar")
        files = collect_github_files(
            github_token, repo, str(call.get("ref") or call.get("branch") or ""), sub
        )
    else:
        files = collect_files(base_dir, sub)

    project = str(
        call.get("name") or call.get("project") or (repo.split("/")[-1] if repo else "")
    ).strip()
    if not project:
        project = Path(sub).name if sub else "nexus-app"
    project = re.sub(r"[^A-Za-z0-9._-]", "-", project)[:80] or "nexus-app"
    prod = bool(call.get("prod", call.get("production", False)))
    payload = {
        "name": project,
        "files": files,
    }
    if prod:
        payload["target"] = "production"
    r = _req("POST", f"{VERCEL_API}/v13/deployments", headers=_vercel_headers(token), payload=payload)
    if r.status_code not in (200, 201):
        raise IntegrationError(f"a Vercel recusou o deploy ({r.status_code}): {_json_or_text(r)}")
    data = r.json() if isinstance(r.json(), dict) else {}
    url = data.get("url") or ""
    inspector = data.get("inspectorUrl") or ""
    note = "produção" if prod else "pré-visualização"
    return (
        f"ok: deploy enviado para a Vercel ({note}), {len(files)} arquivo(s). "
        f"Projeto: {project}. URL: https://{url} "
        f"(pode levar alguns segundos para ficar no ar) {inspector}"
    ).strip()


# --------------------------------------------------------------------------- #
# Entrada única usada pelo agente
# --------------------------------------------------------------------------- #
def run_external_tool(name: str, call: dict, tokens: dict, base_dir) -> str:
    """Executa github/deploy com os tokens da conta.

    tokens: {"github": "...", "vercel": "..."} já descriptografados pelo servidor.
    """
    name = str(name or "").strip().lower()
    if name == "github":
        token = str((tokens or {}).get("github") or "")
        if not token:
            return (
                "erro: o GitHub desta conta ainda não está conectado. "
                "Abra Configurações → Conta → Integrações e cole o SEU token do GitHub."
            )
        try:
            return github_action(token, call)
        except IntegrationError as e:
            return f"erro: {e}"

    if name == "deploy":
        token = str((tokens or {}).get("vercel") or "")
        if not token:
            return (
                "erro: a Vercel desta conta ainda não está conectada. "
                "Abra Configurações → Conta → Integrações e cole o SEU token da Vercel."
            )
        try:
            return deploy_action(token, call, Path(base_dir), github_token=str((tokens or {}).get("github") or ""))
        except IntegrationError as e:
            return f"erro: {e}"

    return f"erro: ferramenta externa desconhecida: {name}"
