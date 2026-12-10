#!/usr/bin/env python3
"""Ferramenta NEXUS para Termux: valida SUA chave OpenRouter e cria sua conta no site.

Uso:
    nexus                      # assistente interativo
    nexus --site https://...   # outro endereço do site
    nexus --key-file chave.txt # lê a chave de um arquivo (sem digitar)
    nexus --no-open            # não tenta abrir o navegador no final

O que ela faz:
1. Pergunta se você já tem conta na OpenRouter. Se não, mostra o link para criar.
2. Você cola a SUA chave (não aparece na tela).
3. Valida a chave na OpenRouter (GET /api/v1/key).
4. Cria sua conta no site NEXUS e entrega a senha numérica.
5. Salva a senha em arquivo e abre o site já com a chave conectada.

A chave é validada na OpenRouter e enviada apenas ao site NEXUS (que a guarda
criptografada na sua sessão). Ninguém mais usa a sua chave — cada conta tem a sua.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_SITE = "https://nexus-ai-gjbp.onrender.com"
OPENROUTER_BASE = os.getenv("NEXUS_OPENROUTER_BASE", "https://openrouter.ai/api/v1").rstrip("/")
SIGNUP_URL = "https://openrouter.ai/keys"
KEYS_PAGE = "https://openrouter.ai/keys"
TOOL_DIR = Path(os.getenv("NEXUS_TOOL_DIR") or (Path.home() / ".nexus"))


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


def main() -> int:
    parser = argparse.ArgumentParser(description="Ferramenta NEXUS: crie sua conta com a sua própria chave OpenRouter.")
    parser.add_argument("--site", default=os.getenv("NEXUS_SITE_URL") or DEFAULT_SITE)
    parser.add_argument("--key-file", default="", help="ler a chave de um arquivo, sem digitar")
    parser.add_argument("--no-open", action="store_true", help="não abrir o navegador no final")
    args = parser.parse_args()
    site = args.site.rstrip("/")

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
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nCancelado.")
        raise SystemExit(130)
