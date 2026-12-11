#!/usr/bin/env python3
"""Ferramentas compartilhadas do agente (CLI e web).

Implementa as ferramentas, o parser de chamadas e o loop de agente.
Nenhuma dependência além da stdlib (requests é importado só no fetch).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

MAX_TOOL_OUTPUT = 8000
MAX_GREP_FILE_BYTES = 400_000
MAX_GREP_MATCHES = 60
MAX_FIND_RESULTS = 200
MAX_FETCH_CHARS = 6000

READ_TOOLS = {"ls", "read", "grep", "find", "fetch", "info"}
WRITE_TOOLS = {"shell", "write", "edit", "mkdir", "rm", "cp", "mv"}
EXTERNAL_TOOLS = {"github", "deploy"}

ALIASES = {
    "bash": "shell", "sh": "shell", "exec": "shell", "run": "shell",
    "command": "shell", "cmd": "shell", "terminal": "shell",
    "write_file": "write", "create_file": "write", "save_file": "write",
    "read_file": "read", "open_file": "read", "cat": "read",
    "list": "ls", "list_dir": "ls", "listdir": "ls", "dir": "ls",
    "search": "grep", "search_files": "grep", "glob": "find",
    "http_get": "fetch", "get_url": "fetch", "curl": "fetch",
    "replace": "edit", "patch": "edit",
    "remove": "rm", "delete": "rm", "del": "rm",
    "copy": "cp", "move": "mv", "rename": "mv",
}

TOOL_SPECS = """- shell: executa um comando no shell. Ex: {"tool":"shell","command":"pwd"}
- ls: lista um diretório. Ex: {"tool":"ls","path":"."}
- read: lê um arquivo de texto. Ex: {"tool":"read","path":"./arquivo.txt","limit":200,"offset":0}
- write: cria/sobrescreve um arquivo. Ex: {"tool":"write","path":"./ola.txt","content":"hello"}
- edit: substitui um trecho exato de um arquivo. Ex: {"tool":"edit","path":"./a.py","old":"print(1)","new":"print(2)"}
- grep: procura texto/regex nos arquivos. Ex: {"tool":"grep","pattern":"TODO","path":".","include":"*.py"}
- find: procura arquivos por padrão glob. Ex: {"tool":"find","pattern":"*.py","path":"."}
- mkdir: cria pasta (e pais). Ex: {"tool":"mkdir","path":"./nova"}
- cp: copia arquivo/pasta. Ex: {"tool":"cp","src":"./a","dst":"./b"}
- mv: move/renomeia. Ex: {"tool":"mv","src":"./a","dst":"./b"}
- rm: remove arquivo/pasta. Ex: {"tool":"rm","path":"./velho","recursive":true}
- fetch: baixa o conteúdo de uma URL (texto). Ex: {"tool":"fetch","url":"https://example.com"}
- github: usa o GitHub DA CONTA (precisa do token do usuário). Ações: whoami, list_repos, create_repo, list_files, get_file, put_file. Ex: {"tool":"github","action":"create_repo","name":"meu-app","private":true}
- deploy: publica na Vercel DA CONTA (precisa do token do usuário). Sem source, envia os arquivos da pasta de trabalho; com source=github, publica um repositório do próprio usuário. Ex: {"tool":"deploy","action":"vercel","path":"meu-app","name":"meu-app","prod":false} ou {"tool":"deploy","action":"vercel","source":"github","repo":"usuario/repo","prod":true}
- info: mostra informações do ambiente. Ex: {"tool":"info"}"""

TOOL_RULES = """Regras:
- Use no máximo 1 ferramenta por resposta e responda SOMENTE com o bloco ```tool``` quando for agir.
- Se o pedido for para ver, ler, procurar, criar, editar, rodar ou apagar: USE a ferramenta em vez de apenas sugerir comandos.
- Ferramentas destrutivas (shell, write, edit, mkdir, rm, cp, mv) podem exigir confirmação do usuário.
- Prefira caminhos relativos ao diretório atual. Não acesse segredos sem necessidade.
- Antes de entregar código/comando/alteração, TESTE (sintaxe/execução). Se falhar, corrija e teste de novo.
- Se algo não puder ser testado, avise claramente o que ficou sem teste.
- GitHub e Vercel usam SEMPRE o token da própria conta. Nunca peça, mostre ou invente tokens no chat; se faltar, peça para conectar em Configurações → Conta → Integrações.
- Para publicar, crie os arquivos na pasta de trabalho atual e chame deploy; o site envia a pasta da conta, nunca arquivos do dono do site."""


def extract_tool(text: str):
    """Extrai a primeira chamada de ferramenta JSON de uma resposta."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    marker = "```tool"
    if marker in text:
        start = text.find(marker) + len(marker)
        end = text.find("```", start)
        if end != -1:
            obj = _loads_dict(text[start:end].strip())
            if obj:
                return obj
    # JSON puro
    obj = _loads_dict(text)
    if obj:
        return obj
    # varredura tolerante (JSON no meio de texto)
    for m in range(len(text)):
        if text[m] != "{":
            continue
        for n in range(len(text), m, -1):
            if text[n - 1] != "}":
                continue
            obj = _loads_dict(text[m:n])
            if obj:
                return obj
    return None


def _loads_dict(raw: str):
    try:
        obj = json.loads(raw)
    except Exception:
        return None
    if isinstance(obj, dict) and obj.get("tool"):
        obj["tool"] = str(obj["tool"]).strip().lower()
        return obj
    return None


def truncate(s, n: int = MAX_TOOL_OUTPUT) -> str:
    s = s if isinstance(s, str) else str(s)
    if len(s) > n:
        return s[:n] + f"\n... [saída cortada, {len(s)} chars]"
    return s


def is_write_tool(name: str) -> bool:
    return normalize(name) in WRITE_TOOLS


def normalize(name: str) -> str:
    name = (name or "").strip().lower()
    return ALIASES.get(name, name)


def _resolve(base_dir, raw_path: str) -> Path:
    p = Path(str(raw_path)).expanduser()
    if not p.is_absolute():
        p = Path(base_dir or ".") / p
    return p


def _is_within(path: Path, root: Path) -> bool:
    """True se `path` (resolvendo .. e symlinks) está dentro de `root`."""
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def _guard_rm(p: Path, recursive: bool) -> str | None:
    try:
        resolved = p.resolve()
    except Exception:
        resolved = p
    risky = {Path("/"), Path.home().resolve()}
    if resolved in risky:
        return "erro: recusado remover caminho crítico"
    if p.is_dir() and not recursive:
        return "erro: é uma pasta; use recursive=true"
    return None


def _run_tool_impl(call, *, base_dir=None, confirmer=None, allow_write=True, allow_outside=True, integrations=None) -> str:
    """Executa uma chamada de ferramenta e devolve o resultado como texto.

    confirmer: callable(prompt:str)->bool usado antes de ações destrutivas.
    allow_write=False bloqueia ferramentas que alteram o sistema.
    allow_outside=False restringe as ferramentas de arquivo à pasta de trabalho.
    """
    if not isinstance(call, dict):
        return "erro: chamada inválida"
    tool = normalize(call.get("tool"))
    base_dir = Path(base_dir or ".").expanduser()

    def resolve(raw):
        p = _resolve(base_dir, raw)
        if not allow_outside and not _is_within(p, base_dir):
            raise PermissionError(
                f"acesso fora da pasta de trabalho bloqueado: {p} "
                f"(ative 'Acesso ao armazenamento' nas configurações)"
            )
        return p

    if not tool:
        return "erro: ferramenta vazia"

    # Integrações externas (GitHub/Vercel) usam o token da conta, não o sistema
    # de arquivos. Por isso não entram no bloqueio de escrita do servidor.
    if tool in EXTERNAL_TOOLS:
        try:
            from integrations import run_external_tool
        except ImportError:
            return "erro: integrações externas indisponíveis neste ambiente"
        return run_external_tool(tool, call, integrations or {}, base_dir)

    if not allow_write and tool in WRITE_TOOLS:
        return f"erro: a ferramenta '{tool}' está desativada no modo somente leitura"

    def confirm(prompt: str) -> bool:
        if confirmer is None:
            return False
        try:
            return bool(confirmer(prompt))
        except (EOFError, KeyboardInterrupt):
            return False

    # ---------------- shell ----------------
    if tool == "shell":
        cmd = call.get("command") or call.get("cmd") or ""
        if not isinstance(cmd, str) or not cmd.strip():
            return "erro: comando vazio"
        if confirmer is not None and not confirm(f"Executar comando:\n{cmd}\n\nConfirmar? [s/N] "):
            return "cancelado pelo usuário"
        try:
            p = subprocess.run(
                cmd, shell=True, capture_output=True, text=True,
                cwd=str(base_dir), timeout=180,
            )
        except subprocess.TimeoutExpired:
            return "erro: comando excedeu 180s"
        out = p.stdout or ""
        if p.stderr:
            out += ("\n[stderr]\n" if out else "[stderr]\n") + p.stderr
        out += f"\n[exit_code]={p.returncode}"
        return truncate(out.strip() or f"[sem saída] [exit_code]={p.returncode}")

    # ---------------- ls ----------------
    if tool == "ls":
        raw = call.get("path") or "."
        p = resolve(raw)
        try:
            if not p.exists():
                return f"erro: caminho não existe: {p}"
            if p.is_file():
                st = p.stat()
                return f"{p} (arquivo, {st.st_size} bytes)"
            items = []
            for child in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:MAX_FIND_RESULTS]:
                try:
                    if child.is_dir():
                        items.append(f"{child.name}/")
                    else:
                        items.append(f"{child.name}  ({child.stat().st_size} B)")
                except OSError:
                    items.append(child.name)
            return truncate("\n".join(items) if items else "(vazio)")
        except PermissionError:
            return f"erro: sem permissão para listar {p}"
        except Exception as e:
            return f"erro ao listar: {e}"

    # ---------------- read ----------------
    if tool == "read":
        raw = call.get("path") or call.get("file_path") or ""
        if not raw:
            return "erro: path vazio"
        p = resolve(raw)
        try:
            offset = max(0, int(call.get("offset", 0) or 0))
            limit = max(1, min(int(call.get("limit", 200) or 200), 4000))
            lines = p.read_text(errors="replace").splitlines()
            total = len(lines)
            chunk = lines[offset:offset + limit]
            out = "\n".join(f"{offset + i + 1}: {line}" for i, line in enumerate(chunk))
            if total > offset + len(chunk):
                out += f"\n... [mostrando {offset + len(chunk)} de {total} linhas]"
            return truncate(out or "(arquivo vazio)")
        except FileNotFoundError:
            return f"erro: arquivo não encontrado: {p}"
        except IsADirectoryError:
            return "erro: o caminho é uma pasta; use ls"
        except Exception as e:
            return f"erro ao ler: {e}"

    # ---------------- write ----------------
    if tool == "write":
        raw = call.get("path") or call.get("file_path") or call.get("filename") or ""
        content = call.get("content")
        if content is None:
            content = call.get("text")
        if content is None:
            content = call.get("contents")
        if not raw:
            return "erro: path vazio"
        if not isinstance(content, str):
            return "erro: content deve ser string"
        p = resolve(raw)
        if confirmer is not None and not confirm(f"Escrever {len(content)} chars em {p}?\n[s/N] "):
            return "cancelado pelo usuário"
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
            return f"ok: escrito em {p} ({len(content)} chars)"
        except Exception as e:
            return f"erro ao escrever: {e}"

    # ---------------- edit ----------------
    if tool == "edit":
        raw = call.get("path") or call.get("file_path") or ""
        old = call.get("old")
        if old is None:
            old = call.get("find")
        if old is None:
            old = call.get("search")
        new = call.get("new")
        if new is None:
            new = call.get("replace")
        if new is None:
            new = call.get("replacement")
        if not raw:
            return "erro: path vazio"
        if not isinstance(old, str) or not old:
            return "erro: 'old' vazio"
        if not isinstance(new, str):
            return "erro: 'new' deve ser string"
        p = resolve(raw)
        try:
            text = p.read_text()
        except Exception as e:
            return f"erro ao ler: {e}"
        count = text.count(old)
        if count == 0:
            return "erro: trecho não encontrado no arquivo"
        if count > 1 and not call.get("all"):
            return f"erro: trecho aparece {count} vezes; seja mais específico ou use all=true"
        if confirmer is not None and not confirm(f"Editar {p} ({count} ocorrência(s))?\n[s/N] "):
            return "cancelado pelo usuário"
        try:
            text = text.replace(old, new) if call.get("all") else text.replace(old, new, 1)
            p.write_text(text)
            return f"ok: {p} atualizado ({count if call.get('all') else 1} substituição(ões))"
        except Exception as e:
            return f"erro ao editar: {e}"

    # ---------------- grep ----------------
    if tool == "grep":
        pattern = call.get("pattern") or call.get("query") or ""
        if not isinstance(pattern, str) or not pattern:
            return "erro: pattern vazio"
        raw = call.get("path") or "."
        include = call.get("include") or "*"
        p = resolve(raw)
        try:
            regex = re.compile(pattern)
        except re.error as e:
            return f"erro: regex inválida: {e}"
        files = [p] if p.is_file() else p.rglob("*")
        hits = []
        scanned = 0
        try:
            for f in files:
                if len(hits) >= MAX_GREP_MATCHES:
                    break
                if not f.is_file() or not fnmatch.fnmatch(f.name, include):
                    continue
                try:
                    if f.stat().st_size > MAX_GREP_FILE_BYTES:
                        continue
                    raw_text = f.read_text(errors="replace")
                except (OSError, UnicodeError):
                    continue
                scanned += 1
                for i, line in enumerate(raw_text.splitlines(), 1):
                    if regex.search(line):
                        rel = os.path.relpath(f, base_dir)
                        hits.append(f"{rel}:{i}: {line.strip()[:200]}")
                        if len(hits) >= MAX_GREP_MATCHES:
                            break
        except Exception as e:
            return f"erro na busca: {e}"
        if not hits:
            return f"(nenhum resultado em {scanned} arquivo(s))"
        return truncate("\n".join(hits))

    # ---------------- find ----------------
    if tool == "find":
        pattern = call.get("pattern") or "*"
        raw = call.get("path") or "."
        p = resolve(raw)
        try:
            if not p.exists():
                return f"erro: caminho não existe: {p}"
            results = []
            for f in p.rglob(pattern):
                rel = os.path.relpath(f, base_dir)
                results.append(rel + ("/" if f.is_dir() else ""))
                if len(results) >= MAX_FIND_RESULTS:
                    break
            return truncate("\n".join(sorted(results)) if results else "(nenhum arquivo encontrado)")
        except Exception as e:
            return f"erro na busca: {e}"

    # ---------------- mkdir ----------------
    if tool == "mkdir":
        raw = call.get("path") or ""
        if not raw:
            return "erro: path vazio"
        p = resolve(raw)
        if confirmer is not None and not confirm(f"Criar pasta {p}?\n[s/N] "):
            return "cancelado pelo usuário"
        try:
            p.mkdir(parents=True, exist_ok=True)
            return f"ok: pasta criada: {p}"
        except Exception as e:
            return f"erro ao criar pasta: {e}"

    # ---------------- cp ----------------
    if tool == "cp":
        src = resolve(call.get("src") or call.get("from") or "")
        dst = resolve(call.get("dst") or call.get("to") or "")
        if not src.exists():
            return f"erro: origem não existe: {src}"
        if confirmer is not None and not confirm(f"Copiar {src} -> {dst}?\n[s/N] "):
            return "cancelado pelo usuário"
        try:
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            return f"ok: copiado para {dst}"
        except Exception as e:
            return f"erro ao copiar: {e}"

    # ---------------- mv ----------------
    if tool == "mv":
        src = resolve(call.get("src") or call.get("from") or "")
        dst = resolve(call.get("dst") or call.get("to") or "")
        if not src.exists():
            return f"erro: origem não existe: {src}"
        if confirmer is not None and not confirm(f"Mover {src} -> {dst}?\n[s/N] "):
            return "cancelado pelo usuário"
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return f"ok: movido para {dst}"
        except Exception as e:
            return f"erro ao mover: {e}"

    # ---------------- rm ----------------
    if tool == "rm":
        raw = call.get("path") or ""
        if not raw:
            return "erro: path vazio"
        p = resolve(raw)
        if not p.exists():
            return f"erro: caminho não existe: {p}"
        recursive = bool(call.get("recursive") or call.get("r"))
        problem = _guard_rm(p, recursive)
        if problem:
            return problem
        if confirmer is not None and not confirm(f"APAGAR {p}?\n[s/N] "):
            return "cancelado pelo usuário"
        try:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            return f"ok: removido: {p}"
        except Exception as e:
            return f"erro ao remover: {e}"

    # ---------------- fetch ----------------
    if tool == "fetch":
        url = call.get("url") or ""
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return "erro: url inválida (use http/https)"
        try:
            import requests
        except ImportError:
            return "erro: dependência requests não instalada"
        try:
            r = requests.get(
                url, timeout=25,
                headers={"User-Agent": "Mozilla/5.0 (TermuxAgent/1.0)"},
            )
            ctype = r.headers.get("content-type", "")
            body = r.text if "text" in ctype or "json" in ctype or "xml" in ctype else "(conteúdo binário omitido)"
            body = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", body)
            body = re.sub(r"(?s)<[^>]+>", " ", body)
            body = re.sub(r"[ \t]+", " ", body)
            body = re.sub(r"\n\s*\n+", "\n", body).strip()
            return truncate(f"HTTP {r.status_code} {url}\n\n{body[:MAX_FETCH_CHARS]}")
        except Exception as e:
            return f"erro no fetch: {e}"

    # ---------------- info ----------------
    if tool == "info":
        import platform
        import sys
        try:
            disk = shutil.disk_usage(str(base_dir))
            disk_txt = f"{disk.free / 1e9:.2f} GB livres de {disk.total / 1e9:.2f} GB"
        except Exception:
            disk_txt = "indisponível"
        return (
            f"cwd: {base_dir}\n"
            f"python: {sys.version.split()[0]}\n"
            f"plataforma: {platform.platform()}\n"
            f"pasta: {base_dir}\n"
            f"disco: {disk_txt}\n"
            f"ferramentas: {', '.join(sorted(READ_TOOLS | WRITE_TOOLS))}"
        )

    return f"erro: ferramenta desconhecida: {tool}"


def run_tool(call, *, base_dir=None, confirmer=None, allow_write=True, allow_outside=True, integrations=None) -> str:
    """Wrapper público de _run_tool_impl.

    Captura PermissionError do bloqueio de armazenamento e devolve como texto,
    para nunca derrubar a requisição do servidor/chat.
    """
    try:
        return _run_tool_impl(
            call,
            base_dir=base_dir,
            confirmer=confirmer,
            allow_write=allow_write,
            allow_outside=allow_outside,
            integrations=integrations,
        )
    except PermissionError as e:
        return f"erro: {e}"


def agent_loop(messages, ask, run, *, max_steps=6, on_step=None):
    """Loop de agente.

    messages: lista de mensagens (mutada).
    ask(messages) -> str
    run(tool_dict) -> str
    on_step(tool_dict, result, index) opcional.
    Retorna (resposta_final, passos).
    """
    steps = []
    for i in range(max_steps):
        reply = ask(messages)
        tool = extract_tool(reply)
        if not tool:
            messages.append({"role": "assistant", "content": reply})
            return reply, steps

        messages.append({"role": "assistant", "content": reply})
        result = run(tool)
        step = {"tool": normalize(tool.get("tool")), "call": tool, "result": truncate(result, 2500)}
        steps.append(step)
        if on_step:
            on_step(tool, result, i)
        messages.append({
            "role": "user",
            "content": f"Resultado da ferramenta ({tool.get('tool')}):\n{result}\n\nContinue.",
        })

    msg = "(parei após várias etapas de ferramenta; peça para continuar se quiser)"
    messages.append({"role": "assistant", "content": msg})
    return msg, steps
