#!/usr/bin/env python3
"""Testes do projeto NEXUS AI (ferramentas, CLI, servidor e interface).

Uso: python3 test_projeto.py
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 18099
BASE = f"http://127.0.0.1:{PORT}"

passed = 0
failed = 0
skipped = 0


def check(name, fn):
    global passed, failed
    try:
        fn()
        passed += 1
        print(f"PASS  {name}")
    except AssertionError as e:
        failed += 1
        print(f"FAIL  {name}: {e}")
    except Exception:
        failed += 1
        print(f"FAIL  {name}:")
        traceback.print_exc()


def skip(name, reason):
    global skipped
    skipped += 1
    print(f"SKIP  {name}: {reason}")


def test_compile():
    for f in ["agent_tools.py", "integrations.py", "chat.py", "ponte_termux.py", "nexus.py", "web/server.py"]:
        subprocess.run([sys.executable, "-m", "py_compile", f], cwd=ROOT, check=True)


def test_extract():
    from agent_tools import extract_tool
    assert extract_tool('```tool\n{"tool":"ls","path":"."}\n```')["tool"] == "ls"
    assert extract_tool('{"tool":"read","path":"a.txt"}')["path"] == "a.txt"
    assert extract_tool('texto\n```tool\n{"tool":"shell","command":"pwd"}\n```\nfim')["command"] == "pwd"
    assert extract_tool('blá {"tool":"info"} blá')["tool"] == "info"
    assert extract_tool("sem ferramenta") is None


def test_tools():
    from agent_tools import run_tool

    auto = lambda prompt: True
    tmp = Path(tempfile.mkdtemp(prefix="nexus_test_"))
    try:
        r = run_tool({"tool": "mkdir", "path": "sub"}, base_dir=tmp, confirmer=auto)
        assert "ok" in r, r

        r = run_tool({"tool": "write", "path": "sub/a.txt", "content": "linha1\nlinha2\n"}, base_dir=tmp, confirmer=auto)
        assert "ok" in r, r

        r = run_tool({"tool": "read", "path": "sub/a.txt"}, base_dir=tmp)
        assert "linha1" in r and "1:" in r, r

        r = run_tool({"tool": "edit", "path": "sub/a.txt", "old": "linha2", "new": "linhaX"}, base_dir=tmp, confirmer=auto)
        assert "ok" in r, r
        assert "linhaX" in (tmp / "sub/a.txt").read_text()

        r = run_tool({"tool": "grep", "pattern": "linhaX", "path": ".", "include": "*.txt"}, base_dir=tmp)
        assert "a.txt" in r, r

        r = run_tool({"tool": "find", "pattern": "*.txt", "path": "."}, base_dir=tmp)
        assert "a.txt" in r, r

        r = run_tool({"tool": "ls", "path": "."}, base_dir=tmp)
        assert "sub/" in r, r

        r = run_tool({"tool": "cp", "src": "sub/a.txt", "dst": "b.txt"}, base_dir=tmp, confirmer=auto)
        assert "ok" in r, r
        assert (tmp / "b.txt").exists()

        r = run_tool({"tool": "mv", "src": "b.txt", "dst": "c.txt"}, base_dir=tmp, confirmer=auto)
        assert "ok" in r, r
        assert (tmp / "c.txt").exists() and not (tmp / "b.txt").exists()

        r = run_tool({"tool": "info"}, base_dir=tmp)
        assert "cwd:" in r and "python:" in r, r

        # modo somente leitura bloqueia escrita
        r = run_tool({"tool": "write", "path": "x.txt", "content": "x"}, base_dir=tmp, allow_write=False)
        assert "desativada" in r, r

        # bloqueio de armazenamento fora da pasta de trabalho
        r = run_tool({"tool": "read", "path": "/etc/hostname"}, base_dir=tmp, allow_outside=False)
        assert "bloqueado" in r, r
        r = run_tool({"tool": "read", "path": "../fora.txt"}, base_dir=tmp, allow_outside=False)
        assert "bloqueado" in r, r
        r = run_tool({"tool": "ls", "path": "."}, base_dir=tmp, allow_outside=False)
        assert "erro" not in r.lower(), r
        # com acesso liberado, caminho absoluto funciona
        r = run_tool({"tool": "read", "path": "/etc/hostname"}, base_dir=tmp, allow_outside=True)
        assert "bloqueado" not in r, r

        # guarda do rm
        r = run_tool({"tool": "rm", "path": "/", "recursive": True}, base_dir=tmp, confirmer=auto)
        assert "recusado" in r, r

        # rm normal
        r = run_tool({"tool": "rm", "path": "sub", "recursive": True}, base_dir=tmp, confirmer=auto)
        assert "ok" in r, r
        assert not (tmp / "sub").exists()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_bridge_storage():
    """A ponte deve salvar em /sdcard/NEXUS (não na home do Termux nem em Download)."""
    sys.path.insert(0, str(ROOT))
    import ponte_termux as pt

    tmp = Path(tempfile.mkdtemp(prefix="nexus_sdcard_"))
    (tmp / "Download").mkdir()
    try:
        old_shared = pt.shared_storage
        pt.shared_storage = lambda: tmp
        try:
            folder = pt.default_base()
            assert folder == tmp / "NEXUS" and folder.is_dir(), folder

            state = pt.storage_state()
            assert state["path"] == str(tmp), state
            assert state["folder"] == str(folder), state
            assert state["download"] == str(tmp / "Download"), state
            assert state["downloads"] is True and state["ok"] is True, state

            payload = pt.hello_payload(folder)
            assert payload["home"] == str(folder), payload
            assert str(folder) in payload["roots"], payload

            # Criações fora da pasta NEXUS são trazidas para dentro dela.
            assert pt.output_path("relativo.txt", folder) == "relativo.txt"
            assert pt.output_path(str(tmp / "Download" / "novo.txt"), folder) == str(folder / "novo.txt")
            existente = tmp / "Download" / "existente.txt"
            existente.write_text("x", encoding="utf-8")
            assert pt.output_path(str(existente), folder) == str(existente)
        finally:
            pt.shared_storage = old_shared

        import nexus
        env_file = tmp / ".nexus-ponte.env"
        old_env = nexus.BRIDGE_ENV
        old_shared = nexus.shared_storage
        nexus.BRIDGE_ENV = env_file
        nexus.shared_storage = lambda: tmp
        try:
            nexus.write_bridge_env("nd_teste", "wss://exemplo/device")
        finally:
            nexus.BRIDGE_ENV = old_env
            nexus.shared_storage = old_shared
        text = env_file.read_text(encoding="utf-8")
        assert f"NEXUS_BRIDGE_ROOTS={tmp / 'NEXUS'}" in text, text
        assert "NEXUS_DEVICE_TOKEN=nd_teste" in text, text
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_stream_tool():
    """Ferramenta depois de uma frase ainda precisa ser executada (e escondida)."""
    sys.path.insert(0, str(ROOT))
    import web.server as srv

    class FakeResponse:
        def close(self):
            pass

    responses = [
        ['Vou criar a pasta agora.\n```tool\n{"tool":"mkdir","path":"/sdcard/NEXUS/Prova"}\n```'],
        ["Pronto, criei a pasta em /sdcard/NEXUS/Prova."],
    ]
    old_open = srv._open_stream
    old_iter = srv._iter_model_stream
    old_exec = srv.execute_agent_tool
    srv._open_stream = lambda *a, **k: FakeResponse()

    def fake_iter(_response, _state):
        return iter(responses.pop(0))

    srv._iter_model_stream = fake_iter
    executed = []
    srv.execute_agent_tool = lambda tool, _settings: executed.append(tool) or "ok: pasta criada"
    try:
        messages = [{"role": "user", "content": "crie uma pasta"}]
        settings = {"tools": "full", "model": "fake", "max_tokens": 100, "temperature": 0}
        events = list(srv.stream_chat(messages, settings, "fake", "key"))
    finally:
        srv._open_stream = old_open
        srv._iter_model_stream = old_iter
        srv.execute_agent_tool = old_exec

    steps = [e.get("step") for e in events if e.get("type") == "step"]
    assert executed and executed[0]["tool"] == "mkdir", executed
    assert steps and steps[0]["tool"] == "mkdir", steps
    deltas = "".join(e.get("text", "") for e in events if e.get("type") == "delta")
    assert "```tool" not in deltas, deltas
    assert "Vou criar" in deltas, deltas
    assert any(e.get("type") == "done" for e in events), events[-3:]


def test_stream_bad_tool():
    """JSON de ferramenta quebrado não pode aparecer como símbolos no chat."""
    sys.path.insert(0, str(ROOT))
    import web.server as srv

    class FakeResponse:
        def close(self):
            pass

    responses = [
        ['Vou criar o arquivo.\n{"tool":"write","path":"a.txt","content":"oi"'],
        ["Pronto, criei o arquivo."],
    ]
    old_open = srv._open_stream
    old_iter = srv._iter_model_stream
    old_exec = srv.execute_agent_tool
    srv._open_stream = lambda *a, **k: FakeResponse()

    def fake_iter(_response, _state):
        return iter(responses.pop(0))

    srv._iter_model_stream = fake_iter
    executed = []
    srv.execute_agent_tool = lambda tool, _settings: executed.append(tool) or "erro: JSON quebrado"
    try:
        messages = [{"role": "user", "content": "crie a.txt"}]
        settings = {"tools": "full", "model": "fake", "max_tokens": 100, "temperature": 0}
        events = list(srv.stream_chat(messages, settings, "fake", "key"))
    finally:
        srv._open_stream = old_open
        srv._iter_model_stream = old_iter
        srv.execute_agent_tool = old_exec

    shown = "".join(e.get("text", "") for e in events if e.get("type") == "delta")
    done = [e for e in events if e.get("type") == "done"]
    shown += done[-1].get("reply", "") if done else ""
    assert "Vou criar" in shown, shown
    assert '"tool"' not in shown and "{" not in shown, shown
    assert not executed, "JSON quebrado não deveria executar ferramenta"

    # Tokens internos de modelo e caracteres de controle somem.
    limpo = srv.clean_assistant_text("Oi <|endoftext|> <｜tool▁call｜> tudo bem?\x00")
    assert limpo.split() == ["Oi", "tudo", "bem?"], repr(limpo)
    # JSON de ferramenta válido também não aparece, mas o texto antes dele sim.
    limpo = srv.clean_assistant_text('Vou criar.\n```tool\n{"tool":"mkdir","path":"x"}\n```')
    assert limpo == "Vou criar.", repr(limpo)
    # Um exemplo dentro de ```python é conteúdo, não chamada de ferramenta.
    exemplo = '```python\n{"tool":"exemplo"}\n```'
    assert srv.clean_assistant_text(exemplo) == exemplo, repr(srv.clean_assistant_text(exemplo))

    # ```json com uma chamada de ferramenta é lixo; bloco ```python não.
    assert srv.clean_assistant_text('Oi.\n```json\n{"tool":"ls"}\n```') == "Oi.", "fence json"
    # Durante o streaming, um ```tool pela metade não pode piscar na tela.
    assert srv.clean_assistant_text("Vou criar.\n```to") == "Vou criar."
    # Bloco de código completo continua igual.
    completo = '```python\nprint(1)\n```'
    assert srv.clean_assistant_text(completo) == completo

    # Erros da OpenRouter viram frase limpa, nunca JSON com símbolos.
    erro = srv.friendly_api_error(
        429,
        '{"error":{"message":"Provider returned error","code":429,'
        '"metadata":{"raw":"rate-limited upstream"}}}',
    )
    assert "ocupado" in erro and "{" not in erro and '"' not in erro, erro
    erro = srv.friendly_api_error(401, '{"error":{"message":"No auth"}}')
    assert "recusou a chave" in erro and "{" not in erro, erro


def test_account_settings_isolation():
    """Cada conta deve ter suas próprias preferências de IA (sem vazar)."""
    sys.path.insert(0, str(ROOT))
    import web.server as srv

    tmp = Path(tempfile.mkdtemp(prefix="nexus_contas_"))
    old_auth = srv.AUTH_ENABLED
    old_file = srv.ACCOUNT_SETTINGS_FILE
    old_map = dict(srv._account_settings)
    srv.AUTH_ENABLED = True
    srv.ACCOUNT_SETTINGS_FILE = tmp / "settings-accounts.json"
    srv._account_settings.clear()
    try:
        a = srv.save_settings_for_account(
            "111", {"model": "modelo-a", "system_prompt": "prompt da conta A"}
        )
        assert a["model"] == "modelo-a", a

        b = srv.settings_for_account("222")
        assert b["model"] == srv.DEFAULT_SETTINGS["model"], b
        assert "prompt da conta A" not in b["system_prompt"], b["system_prompt"]

        srv.save_settings_for_account("222", {"model": "modelo-b"})
        assert srv.settings_for_account("111")["model"] == "modelo-a"
        assert srv.settings_for_account("222")["model"] == "modelo-b"

        stored = json.loads(srv.ACCOUNT_SETTINGS_FILE.read_text(encoding="utf-8"))
        assert stored["111"]["model"] == "modelo-a", stored
        assert stored["222"]["model"] == "modelo-b", stored
    finally:
        srv.AUTH_ENABLED = old_auth
        srv.ACCOUNT_SETTINGS_FILE = old_file
        srv._account_settings.clear()
        srv._account_settings.update(old_map)
        shutil.rmtree(tmp, ignore_errors=True)


def test_integrations():
    """GitHub/Vercel usam o token da conta; nada vaza e a pasta é por conta."""
    sys.path.insert(0, str(ROOT))
    import web.server as srv
    import integrations as it

    class FakeResp:
        def __init__(self, status=200, data=None, headers=None):
            self.status_code = status
            self._data = data if data is not None else {}
            self.headers = headers or {}
            self.text = json.dumps(self._data)

        def json(self):
            return self._data

    class FakeRequests:
        def __init__(self, handler):
            self.handler = handler
            self.calls = []

        def request(self, method, url, headers=None, json=None, timeout=None):
            self.calls.append({"method": method, "url": url, "headers": headers or {}, "json": json})
            return self.handler(method, url, headers or {}, json or {})

    old_requests = it.requests
    tmp = Path(tempfile.mkdtemp(prefix="nexus_integra_"))
    try:
        def gh_handler(method, url, headers, payload):
            assert headers.get("Authorization") == "Bearer tok-gh", headers
            if url.endswith("/user") and method == "GET":
                return FakeResp(200, {"login": "alice", "name": "Alice", "public_repos": 2},
                                {"x-oauth-scopes": "repo"})
            if url.endswith("/user/repos") and method == "POST":
                return FakeResp(201, {"full_name": "alice/site", "html_url": "https://github.com/alice/site",
                                      "default_branch": "main"})
            if "/contents/" in url and method == "GET":
                return FakeResp(200, {"sha": "abc123", "type": "file"})
            if "/contents/" in url and method == "PUT":
                assert payload.get("sha") == "abc123", payload
                assert base64.b64decode(payload["content"]).decode() == "oi"
                return FakeResp(200, {"commit": {"sha": "deadbeef" * 5},
                                      "content": {"html_url": "https://github.com/alice/site/blob/main/a.txt"}})
            return FakeResp(404, {"message": "not found"})

        fake = FakeRequests(gh_handler)
        it.requests = fake

        info = it.verify_github("tok-gh")
        assert info["login"] == "alice"
        assert "tok-gh" not in json.dumps(info), "token não pode voltar para a interface"

        msg = it.github_action("tok-gh", {"action": "create_repo", "name": "site", "private": True})
        assert "alice/site" in msg, msg
        created = [c for c in fake.calls if c["method"] == "POST"][-1]["json"]
        assert created["name"] == "site" and created["private"] is True

        msg = it.github_action(
            "tok-gh",
            {"action": "put_file", "repo": "alice/site", "path": "a.txt", "content": "oi"},
        )
        assert "ok:" in msg and "deadbee" in msg, msg

        # Deploy: envia só arquivos da conta, ignora node_modules e bloqueia ..
        site = tmp / "site"
        (site / "node_modules").mkdir(parents=True)
        (site / "node_modules" / "x.js").write_text("lixo")
        (site / "index.html").write_text("<h1>oi</h1>")
        files = it.collect_files(tmp, "site")
        assert [f["file"] for f in files] == ["index.html"], files
        try:
            it.collect_files(tmp, "../fora")
            raise AssertionError("deveria bloquear caminho fora da pasta")
        except it.IntegrationError as e:
            assert "dentro da pasta" in str(e), e

        def vc_handler(method, url, headers, payload):
            assert headers.get("Authorization") == "Bearer tok-vc", headers
            if method == "POST" and url.endswith("/v13/deployments"):
                assert payload["name"] == "site", payload
                assert [f["file"] for f in payload["files"]] == ["index.html"], payload["files"]
                return FakeResp(201, {"url": "site.vercel.app", "inspectorUrl": "https://vercel.com/x"})
            return FakeResp(404, {})

        fake.handler = vc_handler
        msg = it.deploy_action("tok-vc", {"action": "vercel", "path": "site"}, tmp)
        assert "site.vercel.app" in msg and "1 arquivo" in msg, msg

        # Sem integração conectada, a ferramenta orienta e não usa nada do dono.
        msg = it.run_external_tool("github", {"action": "whoami"}, {}, tmp)
        assert msg.startswith("erro:") and "Configurações" in msg, msg
        msg = it.run_external_tool("deploy", {"action": "vercel"}, {}, tmp)
        assert msg.startswith("erro:") and "Configurações" in msg, msg
    finally:
        it.requests = old_requests
        shutil.rmtree(tmp, ignore_errors=True)

    # Cofre: token fica só na sessão criptografada e a máscara não revela o token.
    old_auth, old_hosted = srv.AUTH_ENABLED, srv.HOSTED
    old_wd = srv.NEXUS_WORKDIR
    ws = Path(tempfile.mkdtemp(prefix="nexus_ws_"))
    try:
        srv.AUTH_ENABLED = True
        srv.HOSTED = True
        srv.NEXUS_WORKDIR = str(ws)
        with srv.app.test_request_context("/"):
            srv.session["nexus_account_id"] = "111"
            srv.set_integration("github", "ghp_segredo1234", {"login": "alice"})
            assert srv.get_integration_token("github") == "ghp_segredo1234"
            payload = srv.integrations_payload()
            assert payload["github"]["connected"] is True
            assert payload["github"]["account"] == "alice"
            assert "ghp_segredo" not in json.dumps(payload), "token não pode aparecer"
            assert srv.current_integrations() == {"github": "ghp_segredo1234"}
        with srv.app.test_request_context("/"):
            srv.session["nexus_account_id"] = "222"
            assert srv.get_integration_token("github") == "", "outra conta viu o token"
            assert srv.current_integrations() == {}
        # Pastas de trabalho separadas por conta no site hospedado.
        with srv.app.test_request_context("/"):
            srv.session["nexus_account_id"] = "111"
            a = srv.effective_workdir(srv.DEFAULT_SETTINGS)
        with srv.app.test_request_context("/"):
            srv.session["nexus_account_id"] = "111"
            a2 = srv.effective_workdir(srv.DEFAULT_SETTINGS)
        with srv.app.test_request_context("/"):
            srv.session["nexus_account_id"] = "222"
            b = srv.effective_workdir(srv.DEFAULT_SETTINGS)
        assert a == a2, "a pasta da mesma conta deve ser estável"
        assert a != b and a.name.startswith("conta-") and b.name.startswith("conta-"), (a, b)
        assert "111" not in a.name and "222" not in b.name, "a pasta não pode expor a conta"
        assert a.is_dir() and b.is_dir()
    finally:
        srv.AUTH_ENABLED, srv.HOSTED = old_auth, old_hosted
        srv.NEXUS_WORKDIR = old_wd
        shutil.rmtree(ws, ignore_errors=True)


def test_html():
    html = (ROOT / "web" / "index.html").read_text()
    for needle in [
        'id="settingsModal"', 'id="modelSelectBtn"', 'id="modelPicker"', 'id="modelSearch"',
        'id="modelList"', 'id="tempInput"', 'id="toolsSeg"',
        'id="promptInput"', 'data-theme-opt="neon"', 'data-theme-opt="daylight"',
        'id="sendBtn"', 'id="input"', 'id="toast"', "/api/settings", "/api/models",
        'id="testModelBtn"', 'id="testModelResult"', "/api/test-model",
        'id="attachBtn"', 'id="fileInput"', 'id="attachStrip"', "addFiles", "attachments",
        'id="convList"', 'id="drawerConvList"', 'id="historyBtn"', 'id="historyDrawer"',
        'id="jumpBottom"', 'id="lightbox"', 'id="surpriseBtn"', "/api/chat/stream",
        "streamReply", "initChat", "SpeechRecognition", "stripToolNoise", "blockquote",
        'id="workdirInput"', 'id="allowStorage"', 'id="envDesc"', "[hidden]",
        'id="voiceModeBtn"', 'id="locChips"', 'id="capList"', 'id="fullAccessBtn"',
        "speechSynthesis", "SpeechSynthesisUtterance", "voiceMode",
        # abas, aparelho e confirmação
        'id="settingsTabs"', 'data-tab-panel="conta"', 'data-tab-panel="aparelho"',
        'data-tab-panel="ia"', 'id="accountCode"', 'id="accountState"',
        'id="deviceChip"', 'id="deviceChipText"', 'id="deviceStorageBtn"',
        'id="deviceOfflineBox"', 'id="deviceOnlineBox"', 'id="deviceCommand"',
        'id="copyDeviceBtn"', 'id="copyToolBtn"', 'id="toolCommand"',
        'id="confirmModal"', 'id="confirmCode"', 'id="confirmAllowBtn"',
        'id="confirmDenyBtn"', 'class="auth-tool"',
        "/api/device/setup", "/api/device/status", "/api/device/mode",
        "/api/device/storage", "/api/device/confirm", "nexus --celular",
        "nexus --armazenamento", "openConfirm(",
        # integrações da própria conta
        'id="integrationsBox"', 'id="ghToken"', 'id="vcToken"',
        'id="ghSaveBtn"', 'id="vcSaveBtn"', "/api/account/integrations",
    ]:
        assert needle in html, f"faltando {needle}"
    assert "Manuelfixa19" not in html, "interface não deve expor o repositório do dono"
    assert html.count("<script>") == html.count("</script>") == 2

    # nenhum id duplicado (quebra os getElementById)
    import collections
    import re as _re
    ids = _re.findall(r'\bid="([^"]+)"', html)
    dup = [k for k, v in collections.Counter(ids).items() if v > 1]
    assert not dup, f"ids duplicados: {dup}"

    # valida a sintaxe do JavaScript com node, se disponível
    node = shutil.which("node")
    if not node:
        skip("JS syntax (node)", "node não instalado")
        return
    start = html.rindex("<script>") + len("<script>")
    end = html.rindex("</script>")
    js = html[start:end]
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(js)
        path = f.name
    try:
        p = subprocess.run([node, "--check", path], capture_output=True, text=True)
        assert p.returncode == 0, p.stderr[:800]
    finally:
        os.unlink(path)


def wait_health(timeout=25):
    import requests
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(BASE + "/api/health", timeout=2)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def make_png(width=32, height=32, rgb=(255, 0, 0)):
    """Gera um PNG sólido sem dependências externas."""
    import struct
    import zlib

    row = bytes(rgb) * width
    raw = b"".join(b"\x00" + row for _ in range(height))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def test_server():
    import requests

    backup = None
    if (ROOT / "settings.json").exists():
        backup = (ROOT / "settings.json").read_text()

    env = dict(os.environ, PORT=str(PORT))
    proc = subprocess.Popen(
        [sys.executable, "web/server.py"],
        cwd=ROOT, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        if not wait_health():
            out = ""
            try:
                proc.kill()
                out = proc.stdout.read()[-1500:]
            except Exception:
                pass
            raise AssertionError("servidor não subiu: " + out)

        r = requests.get(BASE + "/", timeout=10)
        assert r.status_code == 200 and "NEXUS AI" in r.text

        # Instalador e ferramentas são servidos pelo próprio site, sem expor
        # o repositório do dono.
        r = requests.get(BASE + "/install.sh", timeout=10)
        assert r.status_code == 200 and "__NEXUS_SITE__" not in r.text
        assert "raw.githubusercontent.com" not in r.text and "Manuelfixa19" not in r.text
        assert BASE in r.text, r.text[:200]
        r = requests.get(BASE + "/tools/nexus.py", timeout=10)
        assert r.status_code == 200 and "ponte_termux.py" in r.text
        r = requests.get(BASE + "/tools/qualquer.py", timeout=10)
        assert r.status_code == 404

        cfg = requests.get(BASE + "/api/config", timeout=10).json()
        assert cfg["hasKey"] is True, "OPENROUTER_KEY ausente"
        assert cfg["model"], "modelo vazio"
        assert cfg["tools"] in {"off", "read", "full"}
        assert "integrations" in cfg and set(cfg["integrations"]) == {"github", "vercel"}
        assert cfg["integrations"]["github"]["connected"] is False
        assert "workdir" in cfg and "allowStorage" in cfg and "env" in cfg
        caps = cfg.get("capabilities") or {}
        assert "locations" in caps and any(l.get("key") == "project" for l in caps["locations"])
        assert "storage" in caps and "tools" in caps

        st = requests.get(BASE + "/api/settings", timeout=10).json()
        assert "system_prompt" in st and "temperature" in st
        assert "workdir" in st and "allow_storage" in st
        assert "capabilities" in st

        payload = dict(st, tools="read", temperature=0.3, max_tokens=900)
        saved = requests.post(BASE + "/api/settings", json=payload, timeout=10).json()
        assert saved["ok"] and saved["settings"]["temperature"] == 0.3

        def chat_post(path, message, timeout=180, tries=3):
            """Repete quando o provedor gratuito está temporariamente ocupado."""
            last = None
            for attempt in range(tries):
                last = requests.post(
                    BASE + path, json={"message": message, "history": []}, timeout=timeout
                )
                if last.status_code == 200:
                    return last
                if "ocupado ou limitado" in last.text and attempt < tries - 1:
                    time.sleep(6)
                    continue
                return last
            return last

        # chat sem ferramentas
        requests.post(BASE + "/api/settings", json=dict(payload, tools="off"), timeout=10)
        r = chat_post("/api/chat", "Responda apenas: ok", timeout=120)
        if r.status_code != 200:
            raise AssertionError("chat (off) falhou: " + r.text[:500])
        data = r.json()
        assert data["reply"].strip(), "resposta vazia"
        assert data["steps"] == [], "não deveria usar ferramentas"

        # chat em streaming (SSE)
        events = []
        for attempt in range(3):
            r = requests.post(
                BASE + "/api/chat/stream",
                json={"message": "Responda apenas: streaming ok", "history": []},
                stream=True, timeout=120,
            )
            assert r.status_code == 200, "stream falhou: " + r.text[:400]
            events = []
            for line in r.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:"):
                    continue
                try:
                    events.append(json.loads(line[5:].strip()))
                except Exception:
                    pass
            r.close()
            if any(e.get("type") == "delta" for e in events) or attempt == 2:
                break
            if any("ocupado ou limitado" in str(e.get("error", "")) for e in events):
                time.sleep(6)
                continue
            break
        assert any(e.get("type") == "delta" for e in events), f"sem deltas no stream: {events[:5]}"
        done = [e for e in events if e.get("type") == "done"]
        assert done and done[-1].get("reply", "").strip(), f"sem evento done: {events[-3:]}"
        assert "streaming ok" in done[-1]["reply"].lower(), f"resposta do stream: {done[-1]['reply'][:120]}"

        # chat com ferramentas de leitura
        requests.post(BASE + "/api/settings", json=dict(payload, tools="read"), timeout=10)
        r = chat_post(
            "/api/chat",
            "Liste os arquivos do diretório atual usando a ferramenta ls e depois responda.",
            timeout=180,
        )
        if r.status_code != 200:
            raise AssertionError("chat (read) falhou: " + r.text[:500])
        data = r.json()
        assert data["reply"].strip(), "resposta vazia (read)"
        assert isinstance(data["steps"], list) and data["steps"], "esperava pelo menos 1 passo de ferramenta"
        assert any(s["tool"] == "ls" for s in data["steps"]), f"sem ls nos passos: {data['steps']}"

        # modelos
        r = requests.get(BASE + "/api/models", timeout=60)
        assert r.status_code == 200
        models = r.json().get("models") or []
        assert len(models) > 0, "lista de modelos vazia"
        assert all("id" in m for m in models[:10])
        assert all("free" in m for m in models[:10])

        # teste de modelo (pago barato, 40 tokens)
        r = requests.post(BASE + "/api/test-model", json={"model": "deepseek/deepseek-chat"}, timeout=120)
        assert r.status_code == 200
        tj = r.json()
        assert tj.get("ok") is True, f"test-model falhou: {tj}"
        assert tj.get("latency") >= 0

        # modelo inválido deve retornar ok=false (sem traceback)
        r = requests.post(BASE + "/api/test-model", json={"model": "modelo/inexistente-xyz"}, timeout=120)
        assert r.status_code == 200 and r.json().get("ok") is False

        # anexos: imagem + arquivo de texto (precisa de modelo com visão)
        import base64
        requests.post(BASE + "/api/settings", json=dict(payload, tools="off", model="openai/gpt-4o-mini"), timeout=10)
        png_b64 = base64.b64encode(make_png()).decode()
        atts = [
            {"kind": "image", "name": "vermelho.png", "mime": "image/png",
             "data": "data:image/png;base64," + png_b64},
            {"kind": "text", "name": "projeto.txt", "content": "O código deste projeto é BANANA42."},
        ]
        r = requests.post(
            BASE + "/api/chat",
            json={"message": "Qual é a cor da imagem e qual é o código do projeto citado no arquivo? Responda em uma frase.",
                  "history": [], "attachments": atts},
            timeout=180,
        )
        assert r.status_code == 200, "chat com anexos falhou: " + r.text[:400]
        reply = (r.json().get("reply") or "").lower()
        assert reply.strip(), "resposta vazia com anexos"
        assert "banana42" in reply, f"texto anexado não foi usado: {reply[:200]}"
        assert any(c in reply for c in ("vermelh", "red", "rubro")), f"imagem não foi interpretada: {reply[:200]}"

        # anexo inválido deve dar 400 claro
        r = requests.post(
            BASE + "/api/chat",
            json={"message": "oi", "history": [],
                  "attachments": [{"kind": "image", "name": "x.png", "mime": "image/png",
                                   "data": "data:image/png;base64,AAAA"}]},
            timeout=30,
        )
        assert r.status_code == 400 and "imagem" in r.json().get("error", "").lower()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        if backup is not None:
            (ROOT / "settings.json").write_text(backup)


def test_device_bridge():
    """Ponte por conta + confirmação de comandos, sem subir servidor."""
    import web.server as srv

    token = srv.device_token_for("12345678")
    assert srv.account_from_device_token(token) == "12345678"
    assert srv.account_from_device_token(token + "x") == ""
    assert srv.account_from_device_token("nd_abc_" + "0" * 40) == ""

    class FakeWS:
        def __init__(self):
            self.sent = []

        def send(self, raw):
            payload = json.loads(raw)
            self.sent.append(payload)
            if payload.get("type") == "hello":
                srv.device_bridge.set_info(self, payload)
                return
            reply = {"id": payload.get("id"), "ok": True, "output": "pong:" + str(payload.get("tool"))}
            threading.Thread(target=lambda: srv.device_bridge.handle(self, reply), daemon=True).start()

        def close(self):
            pass

    ws = FakeWS()
    srv.device_bridge.attach(ws, "12345678")
    try:
        assert srv.device_bridge.connected("12345678")
        assert srv.device_bridge.call("12345678", "info", {}, timeout=5) == "pong:info"
        assert srv.device_bridge.status("12345678")["connected"] is True

        cid, event = srv.register_device_confirm("12345678", {"tool": "shell"})
        assert srv.resolve_device_confirm(cid, "outra-conta", True) is False
        assert srv.resolve_device_confirm(cid, "12345678", True) is True
        assert srv.wait_device_confirm(cid, event) is True

        cid2, event2 = srv.register_device_confirm("12345678", {"tool": "shell"})
        assert srv.resolve_device_confirm(cid2, "12345678", False) is True
        assert srv.wait_device_confirm(cid2, event2) is False

        # Nenhuma conta pode responder pelo job de outra.
        ws2 = FakeWS()
        srv.device_bridge.attach(ws2, "87654321")
        box = {"event": threading.Event(), "result": None, "error": None, "account_id": "12345678"}
        srv.device_bridge._pending["job-x"] = box
        srv.device_bridge.handle(ws2, {"id": "job-x", "ok": True, "output": "falso"})
        assert not box["event"].is_set(), "outra conta respondeu pelo job"
        srv.device_bridge.handle(ws, {"id": "job-x", "ok": True, "output": "certo"})
        assert box["event"].is_set() and box["result"]["output"] == "certo", box

        # Desconectar uma conta não pode derrubar o job de outra.
        box2 = {"event": threading.Event(), "result": None, "error": None, "account_id": "12345678"}
        srv.device_bridge._pending["job-y"] = box2
        srv.device_bridge.detach(ws2)
        assert "job-y" in srv.device_bridge._pending, "desconexão de outra conta derrubou o job"
        assert not box2["event"].is_set()
        srv.device_bridge._pending.pop("job-y", None)
    finally:
        srv.device_bridge.drop("12345678")
    assert not srv.device_bridge.connected("12345678")


def main():
    print(f"Projeto: {ROOT}\n")
    check("compilação Python", test_compile)
    check("parser de ferramentas", test_extract)
    check("ferramentas (write/read/edit/grep/find/cp/mv/rm)", test_tools)
    check("pasta base do celular (/sdcard)", test_bridge_storage)
    check("ferramenta depois de texto (streaming)", test_stream_tool)
    check("JSON de ferramenta quebrado não aparece", test_stream_bad_tool)
    check("configurações separadas por conta", test_account_settings_isolation)
    check("integrações da conta (GitHub/Vercel)", test_integrations)
    check("interface (HTML/JS)", test_html)
    check("ponte do celular (token + confirmação)", test_device_bridge)
    check("servidor + API + agente", test_server)
    print(f"\nResumo: {passed} passaram, {failed} falharam, {skipped} ignorados")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
