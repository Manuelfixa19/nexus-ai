#!/usr/bin/env python3
"""Ponte NEXUS — conecta o celular (Termux) ao site hospedado.

O site no Render não enxerga o celular diretamente. Esta ponte abre uma
conexão de saída (WebSocket) do Termux para o site; quando a IA precisa ler,
escrever ou rodar um comando, o site pede aqui e a ponte executa no Android.

Uso:
    python ponte_termux.py            # lê ~/.nexus-ponte.env
    python ponte_termux.py --check    # testa as ferramentas localmente
    python ponte_termux.py --url wss://... --token ... --root /sdcard

Requisitos:
    pkg install python
    pip install websocket-client requests

Segurança: a ponte só aceita pedidos do site que apresentar o token correto.
Quem tiver o token da conta consegue agir no aparelho enquanto a ponte estiver
ligada. Mantenha o arquivo ~/.nexus-ponte.env privado (chmod 600).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

DEFAULT_URL = "wss://nexus-ai-gjbp.onrender.com/device"
ENV_FILE = Path.home() / ".nexus-ponte.env"
CACHE_DIR = Path.home() / ".nexus-ponte"
CACHE_FILE = CACHE_DIR / "agent_tools.py"
DEFAULT_SITE = "https://nexus-ai-gjbp.onrender.com"
AGENT_TOOLS_URL = DEFAULT_SITE + "/tools/agent_tools.py"
APP_FOLDER = "NEXUS"
HEARTBEAT = 10            # segundos entre pings
RECV_TIMEOUT = 5          # timeout do recv (dispara o ping)
MAX_JOBS = 4              # ferramentas simultâneas
PRINT_LOCK = threading.Lock()
SEND_LOCK = threading.Lock()


def log(text: str) -> None:
    with PRINT_LOCK:
        print(time.strftime("[%H:%M:%S] ") + text, flush=True)


def load_env() -> dict:
    data: dict[str, str] = {}
    if ENV_FILE.exists():
        try:
            for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                data[key.strip()] = value.strip().strip('"').strip("'")
        except OSError:
            pass
    for key in ("NEXUS_BRIDGE_URL", "NEXUS_DEVICE_TOKEN", "NEXUS_BRIDGE_ROOTS"):
        value = os.getenv(key, "").strip()
        if value:
            data[key] = value
    return data


def load_agent_tools(site: str = ""):
    """Importa agent_tools.py do site ou usa uma cópia já salva."""
    here = Path(__file__).resolve().parent
    candidates = [here / "agent_tools.py", Path.home() / "ai-termux" / "agent_tools.py", CACHE_FILE]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        url = (site.rstrip("/") + "/tools/agent_tools.py") if site else AGENT_TOOLS_URL
        log("baixando agent_tools.py do site...")
        with urllib.request.urlopen(url, timeout=30) as r:
            CACHE_FILE.write_bytes(r.read())
        path = CACHE_FILE
    spec = importlib.util.spec_from_file_location("agent_tools", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"não consegui carregar {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    log(f"ferramentas carregadas de {path}")
    return module


def roots_for(base: Path) -> list[str]:
    roots = [str(base)]
    for extra in (str(Path.home()), "/sdcard", "/storage/emulated/0"):
        if Path(extra).is_dir() and extra not in roots:
            roots.append(extra)
    return roots


def shared_storage() -> Path | None:
    """Pasta compartilhada que aparece no gerenciador de arquivos do Android."""
    for raw in ("/sdcard", "/storage/emulated/0"):
        path = Path(raw)
        try:
            if path.is_dir() and os.access(path, os.R_OK | os.W_OK):
                return path
        except OSError:
            pass
    return None


def default_base() -> Path:
    """Pasta única onde a IA salva tudo o que o usuário pedir."""
    shared = shared_storage()
    if shared is None:
        return Path.home()
    folder = shared / APP_FOLDER
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return shared
    return folder


def storage_state() -> dict:
    shared = shared_storage()
    path = shared or Path("/sdcard")
    folder = (shared / APP_FOLDER) if shared is not None else None
    try:
        ok = path.is_dir() and os.access(path, os.R_OK)
    except OSError:
        ok = False
    return {
        "path": str(path),
        "ok": ok,
        "folder": str(folder or (path / APP_FOLDER)),
        "downloads": (path / "Download").is_dir(),
        "download": str(path / "Download"),
    }


def hello_payload(base: Path) -> dict:
    return {
        "type": "hello",
        "hostname": socket.gethostname(),
        "platform": f"{platform.system()} {platform.release()} (Android/Termux)",
        "home": str(base),
        "roots": roots_for(base),
        "storage": storage_state(),
    }


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def output_path(raw, base: Path) -> str:
    """Mantém criações dentro da pasta da IA, mesmo se o modelo usar /sdcard/Download."""
    try:
        path = Path(str(raw)).expanduser()
    except (TypeError, ValueError):
        return raw
    if not path.is_absolute() or _within(path, base):
        return str(raw)
    if path.exists():
        # Já existe fora da pasta: deixa editar/remover como o usuário pediu.
        return str(raw)
    for shared in (shared_storage(), Path("/storage/emulated/0"), Path("/sdcard")):
        if shared is None or not shared.is_dir() or not _within(path, shared):
            continue
        try:
            rel = path.resolve().relative_to(shared.resolve())
        except (ValueError, OSError):
            continue
        parts = rel.parts
        if len(parts) > 1 and parts[0].lower() in {"download", "downloads"}:
            rel = Path(*parts[1:])
        return str(base / rel)
    return str(raw)


def run_tool(agent, call: dict, base: Path) -> str:
    """Executa uma ferramenta localmente, sem confirmação (a IA foi acionada
    pela pessoa no site). O modo leitura/escrita já é decidido no servidor."""
    tool = agent.normalize(str(call.get("tool") or "").strip().lower())
    args = {k: v for k, v in call.items() if k not in {"id", "type", "tool"}}
    args["tool"] = tool
    if tool in {"mkdir", "write"}:
        key = "path" if args.get("path") else ("file_path" if args.get("file_path") else "filename")
        if args.get(key):
            fixed = output_path(args[key], base)
            if fixed != args[key]:
                log(f"pasta da IA: {args[key]} → {fixed}")
                args[key] = fixed
    elif tool in {"cp", "mv"} and args.get("dst"):
        fixed = output_path(args["dst"], base)
        if fixed != args["dst"]:
            log(f"pasta da IA: {args['dst']} → {fixed}")
            args["dst"] = fixed
    try:
        return agent.run_tool(
            args,
            base_dir=base,
            confirmer=None,
            allow_write=True,
            allow_outside=True,
        )
    except Exception as e:  # nunca derruba a ponte
        return f"erro ao executar {tool}: {e}"


def send(ws, payload: dict) -> None:
    raw = json.dumps(payload, ensure_ascii=False)
    with SEND_LOCK:
        ws.send(raw)


def handle_job(ws, agent, job: dict, base: Path) -> None:
    job_id = job.get("id")
    tool = str(job.get("tool") or "?")
    started = time.time()
    log(f"→ {tool}")
    output = run_tool(agent, job, base)
    elapsed = time.time() - started
    ok = not str(output).startswith("erro")
    log(f"← {tool} ({elapsed:.1f}s, {len(str(output))} chars)")
    reply = {"id": job_id, "ok": ok, "output": str(output)}
    if not ok:
        reply["error"] = str(output)
    try:
        send(ws, reply)
    except Exception as e:
        log(f"falha ao responder {job_id}: {e}")


def check(agent, base: Path) -> int:
    print("Teste local da ponte")
    print("pasta base:", base)
    for path in roots_for(base):
        print("  raiz:", path)
    for call in (
        {"tool": "info"},
        {"tool": "ls", "path": str(base)},
        {"tool": "shell", "command": "uname -a && python -V"},
    ):
        print(f"\n$ {call}")
        print(run_tool(agent, call, base))
    print("\nOK: se você viu saída acima, as ferramentas funcionam.")
    return 0


def connect_loop(url: str, token: str, base: Path, agent) -> None:
    try:
        import websocket  # type: ignore
    except ImportError:
        log("falta a dependência websocket-client.")
        log("rode: pip install websocket-client requests")
        raise SystemExit(2)

    delay = 3
    while True:
        ws = None
        jobs: list[threading.Thread] = []
        try:
            log(f"conectando em {url} ...")
            ws = websocket.create_connection(
                url,
                header=[f"X-Device-Token: {token}"],
                timeout=30,
                enable_multithread=True,
            )
            ws.settimeout(RECV_TIMEOUT)
            send(ws, hello_payload(base))
            storage = storage_state()
            log("ligado ao site. aguardando confirmação...")
            delay = 3
            last_ping = time.time()
            ready = False
            while True:
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    raw = None
                now = time.time()
                if raw in (None, ""):
                    if ws.sock is None:
                        raise ConnectionError("conexão fechada")
                    if now - last_ping >= HEARTBEAT:
                        send(ws, {"type": "ping"})
                        last_ping = now
                    continue
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                kind = msg.get("type")
                if kind == "ready":
                    ready = True
                    log("conectado. O site já pode usar este celular.")
                    log(f"pasta base: {base}")
                    if storage["ok"]:
                        log(f"armazenamento: liberado ({storage['path']})")
                        log(f"downloads: {storage['download']}")
                    else:
                        log("armazenamento: PENDENTE — rode `nexus --armazenamento` e aceite no Android.")
                    continue
                if kind == "error":
                    err = str(msg.get("error") or "erro do site")
                    log(f"o site recusou a ponte: {err}")
                    if "token" in err.lower():
                        fresh = load_env()
                        new_token = fresh.get("NEXUS_DEVICE_TOKEN", "")
                        new_url = fresh.get("NEXUS_BRIDGE_URL", "")
                        if new_token and new_token != token:
                            token = new_token
                            if new_url:
                                url = new_url
                            log("token novo encontrado; reconectando com ele...")
                        else:
                            log("token inválido. Rode: nexus --celular --novo")
                    raise ConnectionError(err)
                if kind in {"pong", "hello"}:
                    continue
                if kind == "ping":
                    send(ws, {"type": "pong"})
                    continue
                if not msg.get("id"):
                    continue
                if sum(t.is_alive() for t in jobs) >= MAX_JOBS:
                    send(ws, {"id": msg["id"], "ok": False, "error": "ponte ocupada, tente de novo"})
                    continue
                jobs = [t for t in jobs if t.is_alive()]
                thread = threading.Thread(
                    target=handle_job, args=(ws, agent, msg, base), daemon=True
                )
                thread.start()
                jobs.append(thread)
        except KeyboardInterrupt:
            log("encerrando por pedido do usuário.")
            return
        except SystemExit:
            raise
        except Exception as e:
            log(f"desconectado: {e}")
        finally:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass
        log(f"tentando de novo em {delay}s...")
        time.sleep(delay)
        delay = min(delay * 2, 30)


def main() -> int:
    env = load_env()
    parser = argparse.ArgumentParser(description="Ponte NEXUS entre o Termux e o site.")
    parser.add_argument("--url", default=env.get("NEXUS_BRIDGE_URL") or DEFAULT_URL)
    parser.add_argument("--token", default=env.get("NEXUS_DEVICE_TOKEN") or "")
    parser.add_argument(
        "--root",
        default=None,
        help="pasta onde a IA salva os arquivos (padrão: /sdcard/NEXUS)",
    )
    parser.add_argument("--check", action="store_true", help="testa as ferramentas localmente")
    args = parser.parse_args()

    shared = shared_storage()
    env_root = env.get("NEXUS_BRIDGE_ROOTS", "").split(",")[0].strip()
    legacy = {str(Path.home()), "/storage/emulated/0"}
    if shared is not None:
        legacy.add(str(shared))
    if args.root:
        base = Path(args.root).expanduser()
    elif env_root and env_root not in legacy:
        base = Path(env_root).expanduser()
    else:
        base = default_base()
    if not base.is_absolute() or not base.is_dir():
        base = default_base()

    site_http = ""
    if args.url.startswith(("ws://", "wss://")):
        site_http = ("https://" if args.url.startswith("wss://") else "http://") + args.url.split("://", 1)[1].split("/", 1)[0]
    agent = load_agent_tools(site_http)

    if args.check:
        return check(agent, base)
    if not args.token:
        log("token ausente. Crie ~/.nexus-ponte.env com NEXUS_DEVICE_TOKEN=...")
        log("ou passe --token. Pegue o token no painel do site (Configurações → Aparelho).")
        return 2
    if not args.url.startswith(("ws://", "wss://")):
        log("URL inválida: use ws:// ou wss://")
        return 2

    log(f"Ponte NEXUS iniciada. Pasta da IA: {base}")
    log("Tudo o que você pedir para criar será salvo aí dentro.")
    connect_loop(args.url, args.token, base, agent)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
