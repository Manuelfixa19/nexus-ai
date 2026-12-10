#!/usr/bin/env python3
"""Assistente IA para Termux (CLI).

Converte o chat em um agente que pode usar ferramentas no sistema.
Configuração via .env (OPENROUTER_KEY, OPENROUTER_MODEL, SYSTEM_PROMPT).
"""
import os
import sys
from pathlib import Path

import agent_tools
from agent_tools import TOOL_RULES, TOOL_SPECS, agent_loop, extract_tool, run_tool

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
except Exception:
    pass

API_KEY = os.getenv("OPENROUTER_KEY", "").strip()
MODEL = os.getenv("OPENROUTER_MODEL", "deepseek/deepseek-chat")
BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
BASE_DIR = Path(__file__).resolve().parent
MAX_STEPS = 6

BASE_PROMPT = os.getenv("SYSTEM_PROMPT", "").strip() or (
    "Você é um assistente de IA útil, direto e seguro, rodando no Termux (Android). "
    "Você ajuda com dúvidas, programação, comandos Linux e automação. "
    "Responda em português quando o usuário falar em português."
)

SYSTEM_PROMPT = (
    BASE_PROMPT
    + "\n\nQuando precisar agir no sistema, responda SOMENTE com um bloco JSON neste formato:\n"
    + "```tool\n{\"tool\":\"ls\",\"path\":\".\"}\n```\n\n"
    + "Ferramentas disponíveis:\n" + TOOL_SPECS + "\n\n" + TOOL_RULES
)


def _load_requests():
    global requests
    import requests  # noqa: F401


def ask_model(messages):
    payload = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": 1400,
        "temperature": 0.3,
    }
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://localhost",
        "X-Title": "NEXUS AI CLI",
    }
    r = requests.post(f"{BASE_URL}/chat/completions", headers=headers, json=payload, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"API {r.status_code}: {r.text[:600]}")
    data = r.json()
    return data["choices"][0]["message"]["content"] or ""


def confirm(prompt):
    try:
        ans = input(prompt).strip().lower()
    except EOFError:
        return False
    return ans in {"s", "sim", "y", "yes"}


def initial_history():
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "liste os arquivos da pasta atual"},
        {"role": "assistant", "content": "```tool\n{\"tool\":\"ls\",\"path\":\".\"}\n```"},
        {"role": "user", "content": "Resultado da ferramenta (ls):\nchat.py\n.env.example\n\nContinue."},
        {"role": "assistant", "content": "Na pasta atual há 2 arquivos: `chat.py` e `.env.example`."},
    ]


def print_help():
    print("Comandos:")
    print("  /sair              encerra")
    print("  /limpar            limpa o histórico")
    print("  /modelo [nome]     mostra ou troca o modelo")
    print("  /ferramentas       lista as ferramentas")
    print("  /pasta [caminho]   mostra ou troca a pasta de trabalho")
    print("  /ajuda             esta mensagem")
    print()
    print("Exemplos: 'liste os arquivos', 'procure TODO nos .py', 'leia o .env.example',")
    print("          'crie um hello.py e execute', 'baixe o título de example.com'.")


def main():
    global MODEL

    if not API_KEY:
        print("ERRO: defina OPENROUTER_KEY no arquivo .env (veja .env.example).")
        sys.exit(1)

    _load_requests()

    workdir = BASE_DIR
    history = initial_history()
    print(f"NEXUS AI (Termux) - modelo: {MODEL}")
    print(f"pasta de trabalho: {workdir}")
    print("Digite /ajuda para ver os comandos.\n")

    while True:
        try:
            user = input("você> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nSaindo.")
            break
        if not user:
            continue

        low = user.lower()
        if low in {"/sair", "/exit", "sair", "exit", "quit"}:
            print("Saindo.")
            break
        if low in {"/limpar", "/clear"}:
            history = initial_history()
            print("(histórico limpo)\n")
            continue
        if low in {"/ajuda", "/help"}:
            print_help()
            continue
        if low in {"/ferramentas", "/tools"}:
            print(TOOL_SPECS + "\n")
            continue
        if low in {"/modelo", "/model"} or low.startswith(("/modelo ", "/model ")):
            parts = user.split(maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                MODEL = parts[1].strip()
                history = initial_history()
                print(f"Modelo alterado para: {MODEL} (histórico reiniciado)\n")
            else:
                print(f"Modelo atual: {MODEL}\n")
            continue
        if low in {"/pasta", "/cwd"} or low.startswith(("/pasta ", "/cwd ")):
            parts = user.split(maxsplit=1)
            if len(parts) == 2 and parts[1].strip():
                candidate = Path(parts[1].strip()).expanduser().resolve()
                if candidate.is_dir():
                    workdir = candidate
                    print(f"Pasta de trabalho: {workdir}\n")
                else:
                    print(f"Pasta inválida: {candidate}\n")
            else:
                print(f"Pasta atual: {workdir}\n")
            continue

        history.append({"role": "user", "content": user})

        def on_step(tool, result, index):
            tname = agent_tools.normalize(tool.get("tool"))
            print(f"[ferramenta {index + 1}: {tname}]")
            print(agent_tools.truncate(result, 2000))
            print()

        try:
            reply, steps = agent_loop(
                history,
                ask_model,
                lambda call: run_tool(
                    call, base_dir=workdir, confirmer=confirm, allow_write=True
                ),
                max_steps=MAX_STEPS,
                on_step=on_step,
            )
            if not steps:
                print(f"\nia> {reply}\n")
        except Exception as e:
            if history and history[-1].get("role") == "user":
                history.pop()
            print(f"[erro] {e}\n")


if __name__ == "__main__":
    main()
