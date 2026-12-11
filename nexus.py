#!/usr/bin/env python3
"""Ferramenta NEXUS para Termux: valida SUA chave OpenRouter e cria sua conta no site.

Uso:
    nexus                      # assistente interativo: cria a conta
    nexus --celular            # liga a ponte do celular para esta conta
    nexus --status             # mostra conta, ponte e armazenamento
    nexus --entrar             # mostra a senha salva e abre o site
    nexus --armazenamento      # pede a permissão de /sdcard ao Android
    nexus --site https://...   # outro endereço do site
    nexus --key-file chave.txt # lê a chave de um arquivo (sem digitar)
    nexus --no-open            # não tenta abrir o navegador no final

O que ela faz:
1. Pergunta se você já tem conta na OpenRouter. Se não, mostra o link para criar.
2. Você cola a SUA chave (não aparece na tela).
3. Valida a chave na OpenRouter (GET /api/v1/key).
4. Cria sua conta no site NEXUS e entrega a senha numérica.
5. Salva a senha em arquivo e abre o site já com a chave conectada.
6. Guarda o token da ponte do celular, para o site acessar o aparelho
   somente enquanto o Termux estiver rodando.

A chave é validada na OpenRouter e enviada apenas ao site NEXUS (que a guarda
criptografada na sua sessão). Ninguém mais usa a sua chave — cada conta tem a sua.
"""
from __future__ import annotations

import argparse
import getpass
import http.cookiejar
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_SITE = "https://nexus-ai-gjbp.onrender.com"
OPENROUTER_BASE = os.getenv("NEXUS_OPENROUTER_BASE", "https://openrouter.ai/api/v1").rstrip("/")
SIGNUP_URL = "https://openrouter.ai/keys"
KEYS_PAGE = "https://openrouter.ai/keys"
RAW_BASE = os.getenv("NEXUS_RAW_BASE", "").strip().rstrip("/") or (DEFAULT_SITE.rstrip("/") + "/tools")
TOOL_DIR = Path(os.getenv("NEXUS_TOOL_DIR") or (Path.home() / ".nexus"))
BRIDGE_FILE = TOOL_DIR / "ponte_termux.py"
BRIDGE_ENV = Path.home() / ".nexus-ponte.env"
APP_FOLDER = "NEXUS"
PONTE_SCRIPT_URL = RAW_BASE + "/ponte_termux.py"


def title(text: str) -> None:
    bar = "=" * max(8, len(text) + 4)
    print(f"\n{bar}\n  {text}\n{bar}\n", flush=True)


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nCancelado.")
        raise SystemExit(130)
    return answer or default


def ask_yes_no(prompt: str, default_yes: bool = False) -> bool:
    answer = ask(prompt, "S" if default_yes else "N").lower()
    if answer in {"s", "sim", "y", "yes", "1"}:
        return True
    if answer in {"n", "nao", "não", "no", "0", ""}:
        return False
    return default_yes


def read_secret(prompt: str) -> str:
    if sys.stdin.isatty():
        try:
            return getpass.getpass(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelado.")
            raise SystemExit(130)
    return ask(prompt)


def open_url(url: str) -> bool:
    for cmd in ("termux-open-url", "xdg-open", "open"):
        exe = shutil.which(cmd)
        if exe:
            try:
                subprocess.Popen([exe, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    return False


def validate_key(key: str):
    """GET /api/v1/key na OpenRouter. Retorna (status, mensagem, info).

    status: 'valid' | 'invalid' | 'unknown'
    """
    key = (key or "").strip().strip('"').strip("'")
    if not key.startswith("sk-or-") or len(key) < 40:
        return "invalid", "Isso não parece uma chave da OpenRouter (deve começar com sk-or-).", {}
    req = urllib.request.Request(
        f"{OPENROUTER_BASE}/key",
        headers={"Authorization": f"Bearer {key}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return "invalid", "A OpenRouter recusou esta chave: ela é inválida, foi apagada ou expirou.", {}
        if e.code == 429:
            return "unknown", "A OpenRouter pediu para esperar um pouco. Tente de novo em alguns minutos.", {}
        return "unknown", f"A OpenRouter respondeu {e.code}. Tente de novo.", {}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return "unknown", "Não consegui falar com a OpenRouter agora. Verifique sua internet e tente de novo.", {}

    data = body.get("data") or {}
    if data.get("is_management_key") or data.get("is_provisioning_key"):
        return "invalid", "Essa é uma chave de gerenciamento. Crie uma chave normal na página de chaves.", {}
    return "valid", "Chave válida.", data


def register_on_site(site: str, key: str):
    """POST /api/tool/register. Retorna (ok, dados_ou_erro)."""
    payload = json.dumps({"key": key}).encode("utf-8")
    req = urllib.request.Request(
        site.rstrip("/") + "/api/tool/register",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return True, json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", "replace") or "{}")
            return False, body.get("error") or f"O site respondeu {e.code}."
        except Exception:
            return False, f"O site respondeu {e.code}."
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False, "Não consegui falar com o site NEXUS. Verifique sua internet e tente de novo."


def fmt_money(value) -> str:
    try:
        return f"US$ {float(value):.2f}"
    except (TypeError, ValueError):
        return ""


def save_account(site: str, data: dict, claim: str) -> list[Path]:
    TOOL_DIR.mkdir(parents=True, exist_ok=True)
    code = str(data.get("code") or "")
    formatted = str(data.get("formatted") or code)
    account = str(data.get("account") or code[-4:])
    lines = [
        "NEXUS AI — sua conta",
        "=" * 40,
        "",
        f"Site:  {site}",
        f"Conta: •••• {account}",
        f"Senha: {formatted}",
        "",
        "Guarde este arquivo. É a senha para entrar no site.",
        "Sua chave OpenRouter foi conectada a esta conta.",
        "",
    ]
    saved: list[Path] = []
    main_file = TOOL_DIR / "conta.txt"
    main_file.write_text("\n".join(lines), encoding="utf-8")
    try:
        main_file.chmod(0o600)
    except OSError:
        pass
    saved.append(main_file)

    if claim:
        claim_file = TOOL_DIR / "codigo-conexao.txt"
        claim_file.write_text(claim + "\n", encoding="utf-8")
        try:
            claim_file.chmod(0o600)
        except OSError:
            pass
        saved.append(claim_file)

    download_dir = Path("/sdcard/Download")
    if download_dir.is_dir():
        try:
            dl = download_dir / f"nexus-senha-{account}.txt"
            dl.write_text("\n".join(lines), encoding="utf-8")
            saved.append(dl)
        except OSError:
            pass
    return saved


def copy_password(text: str) -> bool:
    exe = shutil.which("termux-clipboard-set")
    if not exe:
        return False
    try:
        subprocess.run([exe, text], timeout=10, check=False)
        return True
    except OSError:
        return False


def read_saved_account() -> dict:
    """Lê a conta salva em ~/.nexus/conta.txt (sem imprimir a senha)."""
    path = TOOL_DIR / "conta.txt"
    data = {"site": "", "account": "", "password": "", "path": path}
    if not path.exists():
        return data
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return data
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Site:"):
            data["site"] = line.split(":", 1)[1].strip()
        elif line.startswith("Conta:"):
            data["account"] = line.split(":", 1)[1].strip()
        elif line.startswith("Senha:"):
            data["password"] = line.split(":", 1)[1].strip()
    return data


def shared_storage() -> Path | None:
    """Pasta que aparece no gerenciador de arquivos do Android."""
    for raw in ("/sdcard", "/storage/emulated/0"):
        path = Path(raw)
        try:
            if path.is_dir() and os.access(path, os.R_OK | os.W_OK):
                return path
        except OSError:
            pass
    return None


def nexus_folder() -> Path | None:
    """Pasta única onde a IA salva tudo o que o usuário pedir."""
    shared = shared_storage()
    if shared is None:
        return None
    folder = shared / APP_FOLDER
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return folder


def write_bridge_env(token: str, url: str) -> None:
    root = nexus_folder() or shared_storage() or Path.home()
    BRIDGE_ENV.write_text(
        "\n".join([
            "# NEXUS — ponte do celular. Mantenha este arquivo privado.",
            f"NEXUS_DEVICE_TOKEN={token}",
            f"NEXUS_BRIDGE_URL={url}",
            f"NEXUS_BRIDGE_ROOTS={root}",
            "",
        ]),
        encoding="utf-8",
    )
    try:
        BRIDGE_ENV.chmod(0o600)
    except OSError:
        pass


def read_bridge_env() -> dict:
    data: dict[str, str] = {}
    if BRIDGE_ENV.exists():
        try:
            for raw in BRIDGE_ENV.read_text(encoding="utf-8").splitlines():
                if "=" in raw and not raw.strip().startswith("#"):
                    key, value = raw.split("=", 1)
                    data[key.strip()] = value.strip()
        except OSError:
            pass
    return data


def fetch_device_token(site: str, code: str):
    """Troca a senha da conta pelo token da ponte (POST /api/tool/device)."""
    payload = json.dumps({"code": code}).encode("utf-8")
    req = urllib.request.Request(
        site.rstrip("/") + "/api/tool/device",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return True, json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", "replace") or "{}")
            return False, body.get("error") or f"O site respondeu {e.code}."
        except Exception:
            return False, f"O site respondeu {e.code}."
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False, "Não consegui falar com o site NEXUS. Verifique sua internet."


def ensure_bridge_file(site: str = "") -> bool:
    """Baixa/atualiza a ponte. Se a rede falhar, usa a versão já salva."""
    TOOL_DIR.mkdir(parents=True, exist_ok=True)
    if site:
        url = site.rstrip("/") + "/tools/ponte_termux.py"
    else:
        url = PONTE_SCRIPT_URL
    print("Atualizando a ponte do celular…")
    tmp = BRIDGE_FILE.with_suffix(".py.tmp")
    try:
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(BRIDGE_FILE)
        return True
    except Exception as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        if BRIDGE_FILE.exists():
            print(f"Não consegui atualizar agora ({e}); usando a versão salva.")
            return True
        print(f"Não consegui baixar a ponte: {e}")
        return False


def stop_old_bridges() -> None:
    """Encerra pontes antigas para não ficarem duas ao mesmo tempo."""
    current = os.getpid()
    try:
        my_uid = os.getuid()
    except AttributeError:
        my_uid = None
    killed: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == current:
            continue
        try:
            if my_uid is not None and entry.stat().st_uid != my_uid:
                continue
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        cmd = raw.replace(b"\0", b" ").decode("utf-8", "replace")
        if "ponte_termux.py" not in cmd:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            killed.append(pid)
        except OSError:
            pass
    if not killed:
        return
    print("Parando ponte antiga:", ", ".join(str(p) for p in killed))
    time.sleep(1.5)
    for pid in killed:
        try:
            os.kill(pid, 0)
        except OSError:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def fetch_device_status(site: str, code: str):
    """Entra na conta e devolve o status real da ponte no site."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(path: str, data=None):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        req = urllib.request.Request(
            site.rstrip("/") + path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST" if data is not None else "GET",
        )
        try:
            with opener.open(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")
            except Exception:
                return e.code, {}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return 0, {}

    status, body = call("/api/auth/login", {"code": code})
    if status != 200:
        return None, body.get("error") or f"login respondeu {status}"
    status, body = call("/api/device/status")
    if status != 200:
        return None, body.get("error") or f"status respondeu {status}"
    return body, None


def ensure_bridge_deps() -> bool:
    try:
        import websocket  # type: ignore  # noqa: F401
        return True
    except ImportError:
        pass
    print("Instalando a dependência websocket-client…")
    for cmd in (
        [sys.executable, "-m", "pip", "install", "--user", "websocket-client", "requests"],
        [sys.executable, "-m", "pip", "install", "websocket-client", "requests"],
    ):
        try:
            subprocess.run(cmd, check=False)
        except OSError:
            continue
        try:
            import websocket  # type: ignore  # noqa: F401
            return True
        except ImportError:
            continue
    print("Não consegui instalar. Rode: pip install websocket-client requests")
    return False


def cmd_status(site: str) -> int:
    title("NEXUS — status")
    print(f"Site: {site}")
    try:
        with urllib.request.urlopen(site.rstrip("/") + "/api/health", timeout=15) as r:
            print("Site no ar:  sim" if r.status == 200 else "Site no ar:  não")
    except Exception:
        print("Site no ar:  não consegui alcançar")

    account = read_saved_account()
    if account["password"]:
        print(f"Conta salva: {account['account'] or '????'} ({account['path']})")
    else:
        print("Conta salva: não (rode `nexus` para criar)")

    env = read_bridge_env()
    token = env.get("NEXUS_DEVICE_TOKEN", "")
    if token:
        print(f"Ponte do celular: token salvo ({token[:6]}…)")
    else:
        print("Ponte do celular: ainda não configurada (rode `nexus --celular`)")

    folder = nexus_folder()
    if folder is not None:
        print(f"Pasta da IA: {folder}")
        print(f"Downloads:  {folder.parent / 'Download'}")
    else:
        print("Armazenamento (/sdcard): sem permissão (rode `nexus --armazenamento`)")

    if account["password"]:
        status, error = fetch_device_status(site, account["password"])
        if status is not None:
            print("Ponte conectada no site:", "sim" if status.get("connected") else "não")
            print("Modo no site:", status.get("mode") or "?")
            info = status.get("info") or {}
            if info.get("home"):
                print("Pasta base informada pela ponte:", info["home"])
            storage_info = status.get("storage") or {}
            if storage_info:
                print("Armazenamento visto pela ponte:", storage_info.get("path") or "?")
        else:
            print("Ponte no site: não consegui verificar:", error)

    try:
        import websocket  # type: ignore  # noqa: F401
        print("Dependência da ponte: ok")
    except ImportError:
        print("Dependência da ponte: falta (rode `nexus --celular`)")

    print("\nNo site: Configurações → Aparelho mostra o celular conectado.")
    return 0


def cmd_storage() -> int:
    title("Permissão de armazenamento")
    exe = shutil.which("termux-setup-storage")
    if exe:
        print("Abrindo a permissão do Android. Toque em PERMITIR na janela que aparecer.")
        try:
            subprocess.run([exe], check=False, timeout=120)
        except Exception as e:
            print(f"Não consegui abrir a janela: {e}")
    else:
        print("Este ambiente não é o Termux. Rode este comando no Termux: termux-setup-storage")

    folder = nexus_folder()
    ok = folder is not None
    if ok:
        print(f"\n✓ /sdcard liberado. Pasta da IA: {folder}")
        env = read_bridge_env()
        token = env.get("NEXUS_DEVICE_TOKEN", "")
        if token:
            url = env.get("NEXUS_BRIDGE_URL", "") or DEFAULT_SITE.replace("https://", "wss://") + "/device"
            write_bridge_env(token, url)
            print("  Configuração da ponte atualizada para essa pasta.")
    else:
        print("\n? Ainda sem acesso. Rode `termux-setup-storage` no Termux e aceite a permissão.")
    return 0


def cmd_entrar(site: str, no_open: bool) -> int:
    account = read_saved_account()
    if not account["password"]:
        print("Não encontrei sua conta salva. Rode `nexus` para criar uma.")
        return 2
    title("SUA SENHA DE ACESSO")
    print(f"  Conta: {account['account'] or '????'}")
    print(f"\n  {account['password']}\n")
    if copy_password(account["password"]):
        print("Senha copiada para a área de transferência.")
    url = site + "/"
    claim_file = TOOL_DIR / "codigo-conexao.txt"
    if claim_file.exists():
        try:
            claim = claim_file.read_text(encoding="utf-8").strip()
            if claim:
                url += "#claim=" + urllib.parse.quote(claim, safe="")
        except OSError:
            pass
    print(f"  {url}")
    if not no_open:
        open_url(url)
    return 0


def cmd_celular(site: str, force: bool = False) -> int:
    title("Ponte do celular")
    env = read_bridge_env()
    token = "" if force else env.get("NEXUS_DEVICE_TOKEN", "")
    url = env.get("NEXUS_BRIDGE_URL", "") or site.rstrip("/").replace("https://", "wss://").replace("http://", "ws://") + "/device"

    if not token:
        account = read_saved_account()
        code = account["password"]
        if not code:
            print("Primeiro crie sua conta com `nexus`.")
            return 2
        print("Buscando o token desta conta no site…")
        ok, result = fetch_device_token(site, code)
        if not ok:
            print(f"Não consegui: {result}")
            return 1
        token = str(result.get("device_token") or "")
        url = str(result.get("bridge_url") or url)
        if not token:
            print("O site não devolveu o token. Tente de novo em instantes.")
            return 1
        write_bridge_env(token, url)
        print("Token salvo em", BRIDGE_ENV)
    else:
        # Atualiza a pasta base mesmo quando o token já existia.
        write_bridge_env(token, url)

    if not ensure_bridge_file(site):
        return 1
    if not ensure_bridge_deps():
        return 1
    folder = nexus_folder()
    if folder is None:
        print("\nAviso: /sdcard ainda sem permissão. Rode `nexus --armazenamento`.")
        print("Sem isso, a ponte usa a home do Termux e as pastas não aparecem no celular.")
    else:
        print(f"\nPasta da IA: {folder}")
        print("Tudo o que você pedir para criar será salvo aí dentro.")
    stop_old_bridges()
    print("\nLigando a ponte. Deixe esta janela aberta; o site mostra o celular conectado.")
    print("Para desligar, aperte Ctrl+C.\n")
    try:
        os.execv(sys.executable, [
            sys.executable, str(BRIDGE_FILE),
            "--url", url,
            "--token", token,
        ])
    except OSError as e:
        print(f"Não consegui iniciar a ponte: {e}")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Ferramenta NEXUS: crie sua conta com a sua própria chave OpenRouter.")
    parser.add_argument("--site", default=os.getenv("NEXUS_SITE_URL") or DEFAULT_SITE)
    parser.add_argument("--key-file", default="", help="ler a chave de um arquivo, sem digitar")
    parser.add_argument("--no-open", action="store_true", help="não abrir o navegador no final")
    parser.add_argument("--status", action="store_true", help="mostra conta, ponte e armazenamento")
    parser.add_argument("--celular", action="store_true", help="liga a ponte do celular para esta conta")
    parser.add_argument("--novo", action="store_true", help="com --celular: renova o token da ponte")
    parser.add_argument("--entrar", action="store_true", help="mostra a senha salva e abre o site")
    parser.add_argument("--armazenamento", action="store_true", help="pede a permissão de /sdcard ao Android")
    args = parser.parse_args()
    site = args.site.rstrip("/")

    if args.status:
        return cmd_status(site)
    if args.armazenamento:
        return cmd_storage()
    if args.entrar:
        return cmd_entrar(site, args.no_open)
    if args.celular:
        return cmd_celular(site, force=args.novo)

    if sys.stdout.isatty():
        print("\033[H\033[2J", end="")
    title("NEXUS AI — criar sua conta")

    if args.key_file:
        try:
            key = Path(args.key_file).expanduser().read_text(encoding="utf-8").strip()
        except OSError as e:
            print(f"Não consegui ler o arquivo da chave: {e}")
            return 2
    else:
        print("Cada pessoa usa a PRÓPRIA chave da OpenRouter. Ninguém usa a chave do dono do site.\n")
        has_account = ask_yes_no("Você já tem conta na OpenRouter?", default_yes=False)
        if not has_account:
            print("\nSem problema. É grátis:")
            print("  1) Crie sua conta abrindo o link abaixo;")
            print("  2) Depois vá em Keys (Chaves) e crie/copie sua chave;")
            print("  3) Volte aqui e cole a chave quando pedido.")
            print(f"\n  Criar conta / pegar a chave: {SIGNUP_URL}")
            if ask_yes_no("\nQuer que eu abra esse link agora?", default_yes=True):
                if open_url(SIGNUP_URL):
                    print("Abri no navegador. Assim que tiver a chave, volte aqui e aperte Enter.")
                else:
                    print("Abra o link no navegador e volte aqui com a chave pronta.")
            ask("Aperte Enter quando estiver com a chave copiada", default="ok")

        key = ""
        for _ in range(3):
            key = read_secret("\nCole a SUA chave da OpenRouter (não vai aparecer): ").strip()
            if key:
                break
            print("Chave vazia. Tente de novo.")
        if not key:
            print("Sem chave, sem conta. Rode `nexus` de novo quando tiver a chave.")
            return 2

    print("\nVerificando sua chave na OpenRouter…")
    status, message, info = validate_key(key)
    if status == "invalid":
        print(f"\n✗ CHAVE INVÁLIDA\n  {message}")
        print("\nConfira se copiou a chave completa (começa com sk-or-v1-) e rode `nexus` de novo.")
        print(f"Pegar uma chave nova: {KEYS_PAGE}")
        return 1
    if status != "valid":
        print(f"\n? NÃO DEU PARA VERIFICAR\n  {message}")
        print("Nenhuma conta foi criada. Rode `nexus` de novo quando a internet/wait ajudar.")
        return 1

    label = str(info.get("label") or "")
    remaining = fmt_money(info.get("limit_remaining"))
    print("\n✓ CHAVE VÁLIDA")
    if label:
        print(f"  Chave: {label}")
    if remaining:
        print(f"  Crédito restante desta chave: {remaining}")
    if info.get("is_free_tier"):
        print("  Conta free tier: dá para usar modelos gratuitos; modelos pagos pedem crédito.")

    print("\nCriando sua conta no site NEXUS…")
    ok, result = register_on_site(site, key)
    if not ok:
        print(f"\n✗ Não consegui criar a conta: {result}")
        print("Sua chave é válida, mas o site não respondeu certo. Tente `nexus` de novo em instantes.")
        return 1

    code = str(result.get("code") or "")
    formatted = str(result.get("formatted") or code)
    account = str(result.get("account") or code[-4:])
    claim = str(result.get("claim") or "")

    saved = save_account(site, result, claim)

    device_token = str(result.get("device_token") or "")
    device_url = str(result.get("bridge_url") or "")
    if device_token:
        write_bridge_env(device_token, device_url)

    title("SUA SENHA DE ACESSO")
    print(f"  Conta: •••• {account}")
    print(f"\n  {formatted}\n")
    print("Anote ou baixe agora. É com esta senha que você entra no site.")
    if saved:
        print("\nArquivo salvo em:")
        for path in saved:
            print(f"  {path}")
    if copy_password(formatted):
        print("\nSenha copiada para a área de transferência.")

    site_url = site + "/"
    if claim:
        site_url += "#claim=" + urllib.parse.quote(claim, safe="")
    print("\nSua chave já vai conectada automaticamente quando você abrir o link abaixo")
    print("e entrar com a senha acima. Guarde o link/arquivo por segurança.")
    print(f"\n  {site_url}")

    if not args.no_open and ask_yes_no("\nAbrir o site agora?", default_yes=True):
        if open_url(site_url):
            print("Site aberto no navegador. Entre com a senha acima.")
        else:
            print("Não consegui abrir automaticamente. Abra o link acima no navegador.")

    print("\nPronto! A partir de agora, só a SUA chave paga o seu uso no NEXUS.")
    if device_token:
        print("\nPara a IA acessar arquivos do celular, rode:  nexus --celular")
        print("Funciona só enquanto o Termux estiver aberto. Ver status:  nexus --status")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nCancelado.")
        raise SystemExit(130)
