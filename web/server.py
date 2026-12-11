#!/usr/bin/env python3
"""Backend do site NEXUS AI.

- Serve a interface (index.html)
- Conversa com a OpenRouter
- Painel de configurações persistido em settings.json
- Lista de modelos e ferramentas do agente
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import requests
try:
    from Crypto.Cipher import AES
    from Crypto.Random import get_random_bytes
except Exception:  # sem a dependência, o cofre de chaves fica indisponível
    AES = None
    get_random_bytes = None
try:
    from flask_sock import Sock
except Exception:  # dependência opcional (só usada na ponte do celular)
    Sock = None
from flask import Flask, Response, jsonify, request, send_from_directory, session, stream_with_context

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent_tools  # noqa: E402
import integrations as external_integrations  # noqa: E402
from agent_tools import (  # noqa: E402
    EXTERNAL_TOOLS,
    READ_TOOLS,
    TOOL_RULES,
    TOOL_SPECS,
    WRITE_TOOLS,
    agent_loop,
    extract_tool,
    normalize,
    run_tool,
    truncate,
)

SETTINGS_FILE = ROOT / "settings.json"
ACCOUNT_SETTINGS_FILE = ROOT / "settings-accounts.json"
ENV_FILE = ROOT / ".env"

try:
    from dotenv import load_dotenv
    load_dotenv(ENV_FILE)
except Exception:
    pass

# Chave global. No modo hospedado ela é IGNORADA: cada conta usa a própria
# chave. Localmente (sem NEXUS_HOSTED) ela serve de conveniência para testes.
OWNER_KEY = os.getenv("OPENROUTER_KEY", "").strip()
BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")

# Modo hospedado (Render/Docker): restringe as capacidades perigosas.
# Ligue com NEXUS_HOSTED=1. Sem ele, o comportamento é o do Termux.
HOSTED = os.getenv("NEXUS_HOSTED", "").strip().lower() in {"1", "true", "yes", "on"}
NEXUS_WORKDIR = os.getenv("NEXUS_WORKDIR", "").strip()
MAX_TOOLS = os.getenv("NEXUS_MAX_TOOLS", "read").strip().lower()
if MAX_TOOLS not in {"off", "read", "full"}:
    MAX_TOOLS = "read"

# Senha opcional (HTTP Basic). Vazio = site aberto.
PASSWORD = os.getenv("NEXUS_PASSWORD", "").strip()

# Login por conta (senha numérica gerada). Ligue com NEXUS_AUTH=1.
AUTH_ENABLED = os.getenv("NEXUS_AUTH", "").strip().lower() in {"1", "true", "yes", "on"}
AUTH_SECRET = os.getenv("NEXUS_SECRET", "").strip()
if not AUTH_SECRET:
    if AUTH_ENABLED:
        print(
            "AVISO: NEXUS_AUTH=1 sem NEXUS_SECRET; as senhas emitidas e as sessões "
            "serão perdidas a cada reinício do servidor.",
            file=sys.stderr,
        )
    AUTH_SECRET = secrets.token_hex(32)

# Cofre das chaves OpenRouter dos usuários. A chave é criptografada com um
# segredo derivado e guardada apenas no cookie de sessão (não em banco/log).
KEY_SECRET = os.getenv("NEXUS_KEY_SECRET", "").strip() or AUTH_SECRET
_KEY_MATERIAL = (
    hashlib.sha256(("nexus-key-vault:" + KEY_SECRET).encode("utf-8")).digest()
    if AES is not None
    else None
)

CLAIM_TTL = timedelta(days=30)
SESSION_KEY = "nexus_or_key"
SESSION_KEY_INFO = "nexus_or_key_info"
SESSION_INTEGRATIONS = "nexus_integrations"
SESSION_INTEGRATIONS_INFO = "nexus_integrations_info"
INTEGRATION_PROVIDERS = {"github": "GitHub", "vercel": "Vercel"}

if HOSTED and OWNER_KEY:
    print(
        "AVISO: OPENROUTER_KEY está definida, mas no modo hospedado ela é "
        "ignorada. Cada conta deve conectar a própria chave.",
        file=sys.stderr,
    )

# Ponte com o celular (Termux). O celular conecta de dentro pra fora via WSS.
DEVICE_KEY = os.getenv("NEXUS_DEVICE_KEY", "").strip()   # chave que o dono digita no site
DEVICE_TOKEN = os.getenv("NEXUS_DEVICE_TOKEN", "").strip()  # token da ponte no Termux
DEVICE_TIMEOUT = 200

MAX_ATTACHMENTS = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TEXT_CHARS = 120_000
MAX_TOTAL_UPLOAD = 20 * 1024 * 1024

IMAGE_SIGNATURES = [
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
]
TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".json", ".csv", ".tsv", ".log", ".html", ".htm", ".css", ".scss", ".yml", ".yaml",
    ".sh", ".bash", ".zsh", ".xml", ".ini", ".cfg", ".conf", ".toml", ".env", ".sql",
    ".c", ".h", ".cpp", ".hpp", ".java", ".kt", ".go", ".rs", ".rb", ".php", ".lua",
    ".r", ".swift", ".dart", ".vue", ".svelte", ".gitignore", ".dockerfile",
}

DEFAULT_SYSTEM_PROMPT = (
    "Você é um assistente de IA útil, direto e seguro, rodando no Termux (Android). "
    "Você ajuda com dúvidas, programação, comandos Linux e automação. "
    "Responda em português quando o usuário falar em português."
)

DEFAULT_SETTINGS = {
    "model": os.getenv("OPENROUTER_MODEL", "deepseek/deepseek-chat"),
    "temperature": 0.4,
    "max_tokens": 1400,
    "tools": os.getenv("NEXUS_TOOLS", "read"),  # off | read | full
    "system_prompt": os.getenv("SYSTEM_PROMPT", "").strip() or DEFAULT_SYSTEM_PROMPT,
    "workdir": NEXUS_WORKDIR,  # vazio = pasta do projeto
    "allow_storage": False,  # acessar arquivos fora da pasta de trabalho
}

FALLBACK_MODELS = [
    {"id": "deepseek/deepseek-chat", "name": "DeepSeek Chat", "context_length": 64000},
    {"id": "deepseek/deepseek-r1", "name": "DeepSeek R1", "context_length": 64000},
    {"id": "openai/gpt-4o-mini", "name": "GPT-4o mini", "context_length": 128000},
    {"id": "openai/gpt-4o", "name": "GPT-4o", "context_length": 128000},
    {"id": "anthropic/claude-3.5-sonnet", "name": "Claude 3.5 Sonnet", "context_length": 200000},
    {"id": "google/gemini-2.0-flash-001", "name": "Gemini 2.0 Flash", "context_length": 1000000},
    {"id": "meta-llama/llama-3.3-70b-instruct", "name": "Llama 3.3 70B", "context_length": 131072},
    {"id": "qwen/qwen-2.5-72b-instruct", "name": "Qwen 2.5 72B", "context_length": 131072},
]

_lock = threading.Lock()
_settings = dict(DEFAULT_SETTINGS)
_account_settings: dict[str, dict] = {}
_models_cache = {"at": 0.0, "data": None}


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    try:
        if SETTINGS_FILE.exists():
            stored = json.loads(SETTINGS_FILE.read_text())
            if isinstance(stored, dict):
                data.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    except Exception:
        pass
    return sanitize_settings(data)


def sanitize_settings(data: dict) -> dict:
    out = dict(DEFAULT_SETTINGS)
    if isinstance(data.get("model"), str) and data["model"].strip():
        out["model"] = data["model"].strip()[:200]
    try:
        out["temperature"] = max(0.0, min(2.0, float(data.get("temperature", out["temperature"]))))
    except (TypeError, ValueError):
        pass
    try:
        out["max_tokens"] = max(100, min(8000, int(data.get("max_tokens", out["max_tokens"]))))
    except (TypeError, ValueError):
        pass
    if data.get("tools") in {"off", "read", "full"}:
        out["tools"] = data["tools"]
    if isinstance(data.get("system_prompt"), str) and data["system_prompt"].strip():
        out["system_prompt"] = data["system_prompt"].strip()[:8000]
    if isinstance(data.get("workdir"), str):
        wd = data["workdir"].strip()[:1000]
        if wd:
            p = Path(wd).expanduser()
            if not p.is_absolute():
                p = ROOT / p
            try:
                if p.is_dir():
                    out["workdir"] = str(p.resolve())
            except OSError:
                pass
    out["allow_storage"] = bool(data.get("allow_storage", out["allow_storage"]))

    if HOSTED:
        # Nunca deixa o site público habilitar shell/escrita ou sair da pasta.
        order = {"off": 0, "read": 1, "full": 2}
        if order.get(out["tools"], 0) > order.get(MAX_TOOLS, 1):
            out["tools"] = MAX_TOOLS
        out["allow_storage"] = False
        if NEXUS_WORKDIR:
            out["workdir"] = NEXUS_WORKDIR
    return out


def ensure_hosted_workdir() -> None:
    if HOSTED and NEXUS_WORKDIR:
        try:
            Path(NEXUS_WORKDIR).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


def account_workspace() -> Path:
    """Pasta de trabalho da conta. No site hospedado, uma pasta por conta.

    Sem isso, todas as contas dividiriam /app/workspace e poderiam ver os
    arquivos umas das outras. O nome da pasta é um hash, para não expor a
    senha da conta na interface.
    """
    base = Path(NEXUS_WORKDIR) if NEXUS_WORKDIR else (ROOT / "workspace")
    if HOSTED:
        try:
            account_id = str(session.get("nexus_account_id") or "")
        except RuntimeError:
            account_id = ""
        digest = hmac.new(
            AUTH_SECRET.encode("utf-8"),
            ("nexus-workspace:" + account_id).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:16]
        base = base / ("conta-" + digest)
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return base


def effective_workdir(settings: dict) -> Path:
    """Pasta de trabalho efetiva das ferramentas (fallback: raiz do projeto)."""
    if HOSTED:
        return account_workspace()
    wd = (settings.get("workdir") or "").strip()
    if wd:
        p = Path(wd).expanduser()
        try:
            if p.is_dir():
                return p
        except OSError:
            pass
    return ROOT


def environment_info(settings: dict) -> dict:
    """Detecta onde o site está rodando (Termux ou não) para a interface."""
    is_termux = bool(os.getenv("TERMUX_VERSION")) or Path("/data/data/com.termux/files/usr").exists()
    storage = ""
    if is_termux and Path("/sdcard").exists():
        storage = "/sdcard"
    return {
        "termux": is_termux,
        "platform": sys.platform,
        "home": str(Path.home()),
        "cwd": str(ROOT),
        "workdir": str(effective_workdir(settings)),
        "storage": storage,
    }


def _dir_info(path: Path) -> dict:
    exists = path.exists()
    return {
        "path": str(path),
        "exists": exists,
        "writable": exists and os.access(path, os.W_OK),
    }


def _which(name: str, termux_bin: Path) -> bool:
    if shutil.which(name):
        return True
    try:
        return (termux_bin / name).exists()
    except OSError:
        return False


TERMUX_API_COMMANDS = {
    "termux-battery-status", "termux-camera-info", "termux-camera-photo",
    "termux-clipboard-get", "termux-clipboard-set", "termux-contact-list",
    "termux-dialog", "termux-download", "termux-fingerprint", "termux-infrared-frequencies",
    "termux-infrared-transmit", "termux-location", "termux-media-player",
    "termux-media-scan", "termux-microphone-record", "termux-notification",
    "termux-notification-list", "termux-notification-remove", "termux-sensor",
    "termux-share", "termux-sms-inbox", "termux-sms-list", "termux-sms-send",
    "termux-speech-to-text", "termux-storage-get", "termux-telephony-cellinfo",
    "termux-telephony-deviceinfo", "termux-toast", "termux-torch", "termux-tts-engines",
    "termux-tts-speak", "termux-usb", "termux-vibrate", "termux-volume",
    "termux-wallpaper", "termux-wifi-connectioninfo", "termux-wifi-scaninfo",
}


def detect_capabilities() -> dict:
    """O que este processo consegue acessar no dispositivo (para exibir no site)."""
    termux_home = Path("/data/data/com.termux/files/home")
    termux_bin = Path("/data/data/com.termux/files/usr/bin")
    storage = Path("/sdcard") if Path("/sdcard").exists() else Path("/storage/emulated/0")
    debian_home = Path.home()

    termux_api = []
    try:
        if termux_bin.is_dir():
            termux_api = sorted(name for name in TERMUX_API_COMMANDS if (termux_bin / name).exists())
    except OSError:
        termux_api = []

    root = any(Path(p).exists() for p in ("/system/bin/su", "/system/xbin/su", "/sbin/su"))

    locations = [
        {"key": "project", "label": "Pasta do projeto", "path": str(ROOT)},
        {"key": "termux", "label": "Home do Termux", "path": str(termux_home)},
        {"key": "storage", "label": "Armazenamento (/sdcard)", "path": str(storage)},
        {"key": "home", "label": "Home do Debian", "path": str(debian_home)},
        {"key": "root", "label": "Sistema inteiro (/)", "path": "/"},
    ]
    out_locations = []
    for loc in locations:
        try:
            if Path(loc["path"]).exists():
                loc = dict(loc, writable=os.access(loc["path"], os.W_OK))
                out_locations.append(loc)
        except OSError:
            continue

    return {
        "uid": os.getuid() if hasattr(os, "getuid") else None,
        "termux": bool(os.getenv("TERMUX_VERSION")) or Path("/data/data/com.termux/files/usr").exists(),
        "root": root,
        "storage": _dir_info(storage),
        "termux_home": _dir_info(termux_home),
        "debian_home": _dir_info(debian_home),
        "termux_api": termux_api,
        "tools": {
            "pkg": _which("pkg", termux_bin),
            "apt": _which("apt", termux_bin),
            "adb": _which("adb", termux_bin),
            "python": _which("python3", termux_bin),
            "node": _which("node", termux_bin),
        },
        "locations": out_locations,
    }


def save_settings(data: dict) -> dict:
    global _settings
    with _lock:
        _settings = sanitize_settings(data)
        try:
            SETTINGS_FILE.write_text(json.dumps(_settings, ensure_ascii=False, indent=2))
        except Exception:
            pass
        return dict(_settings)


def load_account_settings() -> dict[str, dict]:
    """Configurações salvas por conta (modo hospedado com login)."""
    out: dict[str, dict] = {}
    try:
        if ACCOUNT_SETTINGS_FILE.exists():
            stored = json.loads(ACCOUNT_SETTINGS_FILE.read_text())
            if isinstance(stored, dict):
                for account_id, data in stored.items():
                    if isinstance(data, dict):
                        out[str(account_id)] = sanitize_settings(data)
    except Exception:
        pass
    return out


def settings_for_account(account_id: str) -> dict:
    """Configurações de uma conta. Sem login (modo local), usa as globais."""
    if not AUTH_ENABLED:
        with _lock:
            return dict(_settings)
    account_id = str(account_id or "")
    if not account_id:
        return sanitize_settings({})
    with _lock:
        data = _account_settings.get(account_id)
        return dict(data) if data else sanitize_settings({})


def save_settings_for_account(account_id: str, data: dict) -> dict:
    """Salva as configurações de uma conta (globais apenas no modo local)."""
    if not AUTH_ENABLED:
        return save_settings(data)
    account_id = str(account_id or "")
    if not account_id:
        raise RuntimeError("sem conta")
    saved = sanitize_settings(data)
    with _lock:
        _account_settings[account_id] = saved
        try:
            ACCOUNT_SETTINGS_FILE.write_text(
                json.dumps(_account_settings, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass
    return dict(saved)


def current_account_settings() -> dict:
    """Configurações da conta logada. Ninguém vê as preferências de outra."""
    try:
        account_id = str(session.get("nexus_account_id") or "")
    except RuntimeError:
        account_id = ""
    return settings_for_account(account_id)


def save_current_settings(data: dict) -> dict:
    """Salva as configurações da conta logada."""
    try:
        account_id = str(session.get("nexus_account_id") or "")
    except RuntimeError:
        account_id = ""
    return save_settings_for_account(account_id, data)


ensure_hosted_workdir()
_settings = load_settings()
_account_settings = load_account_settings()

app = Flask(__name__, static_folder="web", static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

app.secret_key = AUTH_SECRET
app.config.update(
    SESSION_COOKIE_NAME="nexus_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=HOSTED,
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

sock = Sock(app) if Sock is not None else None

# Senha de acesso = 10 dígitos aleatórios + 10 dígitos de assinatura HMAC.
# Não precisa de banco: qualquer senha válida só pode ter sido emitida pelo
# servidor, e o segredo (NEXUS_SECRET) mantém isso entre reinícios.
CODE_BODY_DIGITS = 10
CODE_SIG_DIGITS = 10
CODE_TOTAL_DIGITS = CODE_BODY_DIGITS + CODE_SIG_DIGITS

LOGIN_WINDOW = 600
LOGIN_MAX_FAILS = 10
_login_failures: dict[str, list[float]] = {}


def _code_signature(body: str) -> str:
    digest = hmac.new(
        AUTH_SECRET.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).digest()
    value = int.from_bytes(digest, "big") % (10 ** CODE_SIG_DIGITS)
    return str(value).zfill(CODE_SIG_DIGITS)


def generate_access_code() -> str:
    body = "".join(secrets.choice("0123456789") for _ in range(CODE_BODY_DIGITS))
    return body + _code_signature(body)


def normalize_code(raw) -> str:
    return re.sub(r"\D", "", raw or "")


def verify_access_code(code: str) -> bool:
    if len(code) != CODE_TOTAL_DIGITS:
        return False
    body = code[:CODE_BODY_DIGITS]
    return hmac.compare_digest(_code_signature(body), code[CODE_BODY_DIGITS:])


def format_code(code: str) -> str:
    return "-".join(code[i : i + 4] for i in range(0, len(code), 4))


def mask_key(key: str) -> str:
    key = (key or "").strip()
    if len(key) < 12:
        return "…"
    return key[:12] + "…" + key[-4:]


def validate_openrouter_key(key: str):
    """Confere a chave direto na OpenRouter.

    Retorna (True, info) se válida, (False, erro) se inválida e
    (None, erro) quando não deu para verificar agora.
    """
    key = (key or "").strip()
    if not key.startswith("sk-or-") or len(key) < 40:
        return False, {"error": "Isso não parece uma chave da OpenRouter (deve começar com sk-or-)."}
    try:
        r = requests.get(
            f"{BASE_URL}/key",
            headers={"Authorization": f"Bearer {key}"},
            timeout=25,
        )
    except requests.RequestException:
        return None, {"error": "Não consegui falar com a OpenRouter agora. Tente de novo."}
    if r.status_code == 200:
        try:
            data = (r.json() or {}).get("data") or {}
        except Exception:
            data = {}
        if data.get("is_management_key") or data.get("is_provisioning_key"):
            return False, {
                "error": "Essa é uma chave de gerenciamento. Crie uma chave normal em openrouter.ai/keys."
            }
        info = {
            "label": str(data.get("label") or "")[:120],
            "limit": data.get("limit"),
            "limit_remaining": data.get("limit_remaining"),
            "usage": data.get("usage"),
            "is_free_tier": bool(data.get("is_free_tier")),
            "free_model_daily_requests": data.get("free_model_daily_requests") or {},
            "checked_at": int(time.time()),
        }
        return True, info
    if r.status_code in (401, 403):
        return False, {"error": "A OpenRouter recusou esta chave. Ela é inválida, foi apagada ou expirou."}
    if r.status_code == 429:
        return None, {"error": "A OpenRouter pediu para esperar um pouco. Tente em alguns minutos."}
    return None, {"error": f"A OpenRouter respondeu {r.status_code}. Tente de novo."}


def _encrypt_text(text: str) -> str:
    """AES-256-GCM. Formato do token: v1.<base64url(nonce(12) + tag(16) + ciphertext)>."""
    if AES is None or _KEY_MATERIAL is None:
        raise RuntimeError("criptografia de chaves indisponível no servidor")
    nonce = get_random_bytes(12)
    cipher = AES.new(_KEY_MATERIAL, AES.MODE_GCM, nonce=nonce)
    ciphertext, tag = cipher.encrypt_and_digest(text.encode("utf-8"))
    return "v1." + base64.urlsafe_b64encode(nonce + tag + ciphertext).decode("ascii")


def _decrypt_text(token: str) -> str:
    if AES is None or _KEY_MATERIAL is None or not token:
        return ""
    try:
        version, encoded = str(token).split(".", 1)
        if version != "v1":
            return ""
        blob = base64.urlsafe_b64decode(encoded.encode("ascii"))
        nonce, tag, ciphertext = blob[:12], blob[12:28], blob[28:]
        cipher = AES.new(_KEY_MATERIAL, AES.MODE_GCM, nonce=nonce)
        raw = cipher.decrypt_and_verify(ciphertext, tag)
        return raw.decode("utf-8")
    except Exception:
        return ""


def make_key_claim(account_id: str, key: str) -> str:
    payload = json.dumps(
        {
            "v": 1,
            "a": account_id,
            "k": key,
            "exp": int(time.time() + CLAIM_TTL.total_seconds()),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return _encrypt_text(payload)


def read_key_claim(token: str) -> dict | None:
    raw = _decrypt_text(token)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("v") != 1:
        return None
    account_id = str(data.get("a") or "")
    key = str(data.get("k") or "")
    exp = data.get("exp")
    if not account_id or not key:
        return None
    if isinstance(exp, (int, float)) and time.time() > float(exp):
        return None
    return {"account_id": account_id, "key": key}


def set_session_key(key: str, info: dict | None = None) -> None:
    session[SESSION_KEY] = _encrypt_text(key)
    session[SESSION_KEY_INFO] = info or {}


def current_api_key() -> str:
    """Chave da conta logada. No modo hospedado não existe fallback global."""
    token = session.get(SESSION_KEY)
    if token:
        key = _decrypt_text(str(token))
        if key:
            return key
    if not HOSTED and OWNER_KEY:
        return OWNER_KEY
    return ""


def current_key_info() -> dict:
    info = session.get(SESSION_KEY_INFO)
    return info if isinstance(info, dict) else {}


# --------------------------------------------------------------------------- #
# Integrações externas (GitHub/Vercel) por conta
#
# O token é criptografado e fica somente no cookie de sessão da própria conta.
# Não vai para disco, não vai para log e nunca volta para o navegador.
# --------------------------------------------------------------------------- #
def _integration_store() -> dict:
    store = session.get(SESSION_INTEGRATIONS)
    return store if isinstance(store, dict) else {}


def get_integration_token(provider: str) -> str:
    token = _integration_store().get(provider)
    return _decrypt_text(str(token)) if token else ""


def current_integrations() -> dict:
    return {
        provider: get_integration_token(provider)
        for provider in INTEGRATION_PROVIDERS
        if get_integration_token(provider)
    }


def current_integrations_info() -> dict:
    info = session.get(SESSION_INTEGRATIONS_INFO)
    return info if isinstance(info, dict) else {}


def set_integration(provider: str, token: str, info: dict | None = None) -> None:
    if provider not in INTEGRATION_PROVIDERS:
        raise ValueError("integração desconhecida")
    store = dict(_integration_store())
    store[provider] = _encrypt_text(token)
    session[SESSION_INTEGRATIONS] = store
    infos = dict(current_integrations_info())
    infos[provider] = info or {}
    session[SESSION_INTEGRATIONS_INFO] = infos


def delete_integration(provider: str) -> None:
    store = dict(_integration_store())
    store.pop(provider, None)
    session[SESSION_INTEGRATIONS] = store
    infos = dict(current_integrations_info())
    infos.pop(provider, None)
    session[SESSION_INTEGRATIONS_INFO] = infos


def integrations_payload() -> dict:
    infos = current_integrations_info()
    out = {}
    for provider, label in INTEGRATION_PROVIDERS.items():
        token = get_integration_token(provider)
        info = infos.get(provider) if isinstance(infos.get(provider), dict) else {}
        out[provider] = {
            "label": label,
            "connected": bool(token),
            "masked": external_integrations.mask_token(token) if token else "",
            "account": str(info.get("login") or ""),
            "name": str(info.get("name") or ""),
            "scopes": str(info.get("scopes") or ""),
        }
    return out


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "?"


def _login_blocked(ip: str) -> bool:
    now = time.time()
    with _lock:
        recent = [t for t in _login_failures.get(ip, []) if now - t < LOGIN_WINDOW]
        _login_failures[ip] = recent
        return len(recent) >= LOGIN_MAX_FAILS


def _login_failed(ip: str) -> None:
    with _lock:
        _login_failures.setdefault(ip, []).append(time.time())


def _login_succeeded(ip: str) -> None:
    with _lock:
        _login_failures.pop(ip, None)


TOOL_WINDOW = 3600
TOOL_MAX_ACCOUNTS = 6
_tool_calls: dict[str, list[float]] = {}


def _tool_rate_ok(ip: str) -> bool:
    now = time.time()
    with _lock:
        recent = [t for t in _tool_calls.get(ip, []) if now - t < TOOL_WINDOW]
        _tool_calls[ip] = recent
        return len(recent) < TOOL_MAX_ACCOUNTS


def _tool_rate_add(ip: str) -> None:
    with _lock:
        _tool_calls.setdefault(ip, []).append(time.time())


class DeviceBridge:
    """Mantém as conexões WebSocket das pontes do celular (uma por conta).

    A ponte conecta de dentro do Termux (saída), então não é preciso abrir
    porta no roteador. Cada pedido de ferramenta vira um job com id e resposta.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._conns: dict[str, object] = {}
        self._pending: dict[str, dict] = {}
        self._info: dict[str, dict] = {}
        self._since: dict[str, float] = {}

    def attach(self, ws, account_id: str) -> None:
        with self._lock:
            old = self._conns.get(account_id)
            self._conns[account_id] = ws
            self._info[account_id] = {}
            self._since[account_id] = time.time()
        if old is not None and old is not ws:
            try:
                old.close()
            except Exception:
                pass

    def detach(self, ws) -> None:
        with self._lock:
            removed = set()
            for acc, conn in list(self._conns.items()):
                if conn is ws:
                    removed.add(acc)
                    self._conns.pop(acc, None)
                    self._info.pop(acc, None)
                    self._since.pop(acc, None)
            pending = [box for box in self._pending.values() if box.get("account_id") in removed]
            for job_id, box in list(self._pending.items()):
                if box.get("account_id") in removed:
                    self._pending.pop(job_id, None)
        for box in pending:
            box["error"] = "O celular desconectou."
            box["event"].set()

    def drop(self, account_id: str) -> None:
        with self._lock:
            ws = self._conns.pop(account_id, None)
            self._info.pop(account_id, None)
            self._since.pop(account_id, None)
            pending = [box for box in self._pending.values() if box.get("account_id") == account_id]
            for job_id, box in list(self._pending.items()):
                if box.get("account_id") == account_id:
                    self._pending.pop(job_id, None)
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        for box in pending:
            box["error"] = "O celular foi desconectado."
            box["event"].set()

    def set_info(self, ws, msg: dict) -> None:
        with self._lock:
            for acc, conn in self._conns.items():
                if conn is ws:
                    self._info[acc] = {
                        k: msg.get(k)
                        for k in ("hostname", "platform", "home", "roots", "storage", "termux_api")
                        if msg.get(k) is not None
                    }
                    break

    def handle(self, ws, msg: dict) -> None:
        job_id = msg.get("id")
        with self._lock:
            accounts = {acc for acc, conn in self._conns.items() if conn is ws}
            box = self._pending.get(job_id)
            if box is None or box.get("account_id") not in accounts:
                return
            self._pending.pop(job_id, None)
        box["result"] = msg
        box["event"].set()

    def call(self, account_id: str, tool: str, args: dict, timeout: int = DEVICE_TIMEOUT) -> str:
        with self._lock:
            ws = self._conns.get(account_id)
            if ws is None:
                return "erro: o celular não está conectado. Abra a ponte no Termux."
            job_id = secrets.token_hex(8)
            box = {
                "event": threading.Event(),
                "result": None,
                "error": None,
                "account_id": account_id,
            }
            self._pending[job_id] = box
        payload = {"id": job_id, "tool": tool, **args}
        try:
            with self._send_lock:
                ws.send(json.dumps(payload, ensure_ascii=False))
        except Exception as e:
            with self._lock:
                self._pending.pop(job_id, None)
            return f"erro: não consegui falar com o celular ({e})."
        if not box["event"].wait(timeout):
            with self._lock:
                self._pending.pop(job_id, None)
            return "erro: o celular demorou demais para responder."
        if box.get("error"):
            return "erro: " + str(box["error"])
        result = box.get("result") or {}
        if result.get("ok"):
            return str(result.get("output", ""))
        return "erro: " + str(result.get("error") or "falha no celular")

    def connected(self, account_id: str) -> bool:
        with self._lock:
            return account_id in self._conns

    def status(self, account_id: str) -> dict:
        with self._lock:
            return {
                "connected": account_id in self._conns,
                "since": self._since.get(account_id, 0.0),
                "info": dict(self._info.get(account_id) or {}),
            }


device_bridge = DeviceBridge()


def device_account_id() -> str:
    """Conta dona desta sessão (ou 'local' quando o login está desligado)."""
    try:
        account_id = session.get("nexus_account_id")
    except RuntimeError:
        account_id = None
    if account_id:
        return str(account_id)
    return "" if AUTH_ENABLED else "local"


def device_token_for(account_id: str) -> str:
    """Token estável da ponte para uma conta (derivado do segredo do servidor)."""
    account_id = str(account_id or "").strip()
    if not account_id:
        return ""
    mac = hmac.new(
        AUTH_SECRET.encode("utf-8"),
        ("nexus-device:" + account_id).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:40]
    return f"nd_{account_id}_{mac}"


def account_from_device_token(token: str) -> str:
    token = str(token or "").strip()
    parts = token.split("_")
    if len(parts) != 3 or parts[0] != "nd" or not parts[1].isdigit():
        return ""
    expected = device_token_for(parts[1])
    if expected and hmac.compare_digest(token, expected):
        return parts[1]
    return ""


def current_device_mode() -> str:
    """Modo do aparelho. O padrão é completo, mas toda escrita pede confirmação."""
    try:
        mode = session.get("device_mode")
    except RuntimeError:
        mode = None
    mode = str(mode or "full")
    return mode if mode in {"off", "read", "full"} else "full"


def device_active() -> bool:
    account_id = device_account_id()
    return bool(
        account_id
        and device_bridge.connected(account_id)
        and current_device_mode() != "off"
    )


def settings_for_request(settings: dict) -> dict:
    """Com o celular conectado, as ferramentas passam a valer no aparelho."""
    out = dict(settings)
    if HOSTED:
        # Cada conta tem a própria pasta no servidor.
        out["workdir"] = str(account_workspace())
    if device_active():
        out["device_override"] = True
        out["tools"] = "full" if current_device_mode() == "full" else "read"
    return out


def device_public_status() -> dict:
    account_id = device_account_id()
    st = device_bridge.status(account_id) if account_id else {"connected": False, "info": {}}
    try:
        account = str(session.get("nexus_account") or "")
    except RuntimeError:
        account = ""
    info = st.get("info") or {}
    return {
        "enabled": bool(account_id),
        "account": account,
        "connected": bool(st.get("connected")),
        "mode": current_device_mode() if account_id else "off",
        "info": info if st.get("connected") else {},
        "storage": info.get("storage") if st.get("connected") else None,
    }


# ---------------- confirmação de comandos no celular ----------------
_confirm_lock = threading.Lock()
_confirms: dict[str, dict] = {}
_confirm_answers: dict[str, tuple[bool, float]] = {}
CONFIRM_TIMEOUT = 180


def register_device_confirm(account_id: str, call: dict) -> tuple[str, threading.Event]:
    cid = secrets.token_hex(8)
    event = threading.Event()
    with _confirm_lock:
        now = time.time()
        for key, (_answer, when) in list(_confirm_answers.items()):
            if now - when > 600:
                _confirm_answers.pop(key, None)
        _confirms[cid] = {
            "event": event,
            "account_id": account_id,
            "call": call,
        }
    return cid, event


def resolve_device_confirm(cid: str, account_id: str, approve: bool) -> bool:
    with _confirm_lock:
        item = _confirms.get(cid)
        if not item or item.get("account_id") != account_id:
            return False
        _confirms.pop(cid, None)
        _confirm_answers[cid] = (bool(approve), time.time())
        item["event"].set()
    return True


def wait_device_confirm(cid: str, event: threading.Event) -> bool:
    event.wait(CONFIRM_TIMEOUT)
    with _confirm_lock:
        _confirms.pop(cid, None)
        answer = _confirm_answers.pop(cid, None)
    return bool(answer and answer[0])


def cancel_device_confirm(cid: str) -> None:
    with _confirm_lock:
        _confirms.pop(cid, None)
        _confirm_answers.pop(cid, None)


def drop_device_confirms(account_id: str) -> None:
    with _confirm_lock:
        for cid, item in list(_confirms.items()):
            if item.get("account_id") == account_id:
                _confirms.pop(cid, None)
                _confirm_answers[cid] = (False, time.time())
                item["event"].set()


def device_needs_confirm(tool: dict, settings: dict) -> bool:
    if not settings.get("device_override"):
        return False
    if current_device_mode() != "full":
        return False
    name = normalize((tool or {}).get("tool"))
    return name not in READ_TOOLS


def bridge_url() -> str:
    try:
        host = request.host
        proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "").lower()
    except RuntimeError:
        host, proto = "nexus-ai-gjbp.onrender.com", "https"
    secure = proto == "https" or host.endswith("onrender.com")
    return ("wss://" if secure else "ws://") + host + "/device"


def execute_agent_tool(call: dict, settings: dict) -> str:
    """Roteia ferramentas para o celular da conta ou para o sandbox do servidor."""
    tool = normalize((call or {}).get("tool"))

    # GitHub/Vercel são serviços externos: usam o token da conta e rodam no
    # servidor mesmo quando o celular está conectado. Nunca usam conta do dono.
    if tool in EXTERNAL_TOOLS:
        if settings.get("tools") == "off":
            return "erro: as ferramentas estão desligadas nas configurações."
        return run_tool(
            call,
            base_dir=effective_workdir(settings),
            allow_write=True,
            allow_outside=False,
            integrations=current_integrations(),
        )

    account_id = device_account_id()
    if settings.get("device_override"):
        if not device_bridge.connected(account_id):
            return (
                "erro: o celular desconectou (o Termux foi fechado). "
                "Nada foi executado no servidor. Ligue a ponte com `nexus --celular` e repita o pedido."
            )
        mode = current_device_mode()
        if mode == "full" or (mode == "read" and tool in READ_TOOLS):
            args = {k: v for k, v in call.items() if k != "tool"}
            timeout = DEVICE_TIMEOUT if tool == "shell" else 90
            return device_bridge.call(account_id, tool, args, timeout=timeout)
        return (
            "erro: o acesso ao celular está em modo Leitura. "
            "Abra Configurações → Aparelho e escolha Completo para criar ou alterar arquivos."
        )
    if HOSTED and tool in WRITE_TOOLS:
        return (
            "erro: o celular não está conectado, então nada foi criado ou alterado. "
            "No site hospedado, arquivos só são gravados no aparelho enquanto a ponte do "
            "Termux estiver ligada. Rode `nexus --celular` no celular e peça de novo. "
            "Se a ponte já estiver aberta, confira Configurações → Aparelho."
        )
    return run_tool(
        call,
        base_dir=effective_workdir(settings),
        confirmer=None,
        allow_write=settings["tools"] == "full",
        allow_outside=settings["allow_storage"],
    )


AUTH_PUBLIC_PATHS = {
    "/api/health",
    "/api/auth/me",
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/logout",
    "/api/tool/register",
    "/api/tool/device",
}


@app.before_request
def _auth_guard():
    """Protege as APIs quando o login está ligado (NEXUS_AUTH=1)."""
    if not AUTH_ENABLED or request.method == "OPTIONS":
        return None
    path = request.path
    if not path.startswith("/api/") or path in AUTH_PUBLIC_PATHS:
        return None
    if not session.get("nexus_auth"):
        return jsonify({"error": "Faça login para continuar.", "code": "auth_required"}), 401
    return None


@app.before_request
def _require_password():
    """Só atua se NEXUS_PASSWORD estiver definida (senão o site fica aberto)."""
    if not PASSWORD:
        return None
    auth = request.authorization
    if auth and hmac.compare_digest(auth.password or "", PASSWORD):
        return None
    return Response(
        "Acesso restrito",
        401,
        {"WWW-Authenticate": 'Basic realm="NEXUS AI", charset="UTF-8"'},
    )


@app.get("/")
def index():
    return send_from_directory(str(ROOT / "web"), "index.html")


@app.get("/install.sh")
def install_script():
    """Instalador servido pelo próprio site (sem expor o repositório do dono)."""
    path = ROOT / "instalar-nexus.sh"
    try:
        script = path.read_text(encoding="utf-8")
    except OSError:
        return Response("Instalador indisponível.", status=404, mimetype="text/plain")
    site = request.url_root.rstrip("/")
    script = script.replace("__NEXUS_SITE__", site).replace(
        "https://nexus-ai-gjbp.onrender.com", site
    )
    return Response(script, mimetype="text/x-shellscript")


@app.get("/tools/<name>")
def tool_file(name: str):
    """Entrega nexus.py e a ponte pelo próprio site."""
    allowed = {"nexus.py", "ponte_termux.py", "agent_tools.py"}
    if name not in allowed:
        return Response("Arquivo não encontrado.", status=404, mimetype="text/plain")
    return send_from_directory(str(ROOT), name, mimetype="text/x-python")


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "time": int(time.time())})


@app.get("/api/auth/me")
def auth_me():
    authenticated = (not AUTH_ENABLED) or bool(session.get("nexus_auth"))
    return jsonify({
        "enabled": AUTH_ENABLED,
        "authenticated": authenticated,
        "account": session.get("nexus_account") or "",
        "hasKey": bool(current_api_key()),
    })


@app.post("/api/auth/register")
def auth_register():
    if not AUTH_ENABLED:
        return jsonify({"error": "O login está desativado neste servidor."}), 400
    code = generate_access_code()
    session.permanent = True
    session["nexus_auth"] = True
    session["nexus_account_id"] = code[:CODE_BODY_DIGITS]
    session["nexus_account"] = code[-4:]
    return jsonify({
        "ok": True,
        "code": code,
        "formatted": format_code(code),
        "account": code[-4:],
    })


@app.post("/api/auth/login")
def auth_login():
    if not AUTH_ENABLED:
        return jsonify({"ok": True, "enabled": False})
    ip = _client_ip()
    if _login_blocked(ip):
        return jsonify({
            "error": "Muitas tentativas. Aguarde alguns minutos e tente de novo."
        }), 429
    data = request.get_json(silent=True) or {}
    code = normalize_code(data.get("code"))
    if not verify_access_code(code):
        _login_failed(ip)
        return jsonify({
            "error": "Senha inválida. Confira os números e tente novamente."
        }), 401
    _login_succeeded(ip)
    session.permanent = True
    session["nexus_auth"] = True
    session["nexus_account_id"] = code[:CODE_BODY_DIGITS]
    session["nexus_account"] = code[-4:]
    return jsonify({"ok": True, "account": code[-4:]})


@app.post("/api/auth/logout")
def auth_logout():
    session.clear()
    return jsonify({"ok": True})


def _key_payload(key: str, info: dict | None = None) -> dict:
    return {
        "ok": True,
        "hasKey": True,
        "account": session.get("nexus_account") or "",
        "keyMasked": mask_key(key),
        "keyInfo": info or current_key_info(),
    }


@app.get("/api/account/key")
def account_key_get():
    key = current_api_key()
    if not key:
        return jsonify({"ok": True, "hasKey": False, "keyMasked": "", "keyInfo": {}})
    return jsonify(_key_payload(key))


@app.post("/api/account/key")
def account_key_set():
    ip = "key:" + _client_ip()
    if _login_blocked(ip):
        return jsonify({"error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    data = request.get_json(silent=True) or {}
    key = str(data.get("key") or "").strip()
    if not key or len(key) > 200:
        _login_failed(ip)
        return jsonify({"error": "Cole uma chave da OpenRouter."}), 400
    ok, info = validate_openrouter_key(key)
    if ok is not True:
        _login_failed(ip)
        return jsonify({"error": info.get("error") or "Chave inválida."}), (401 if ok is False else 502)
    _login_succeeded(ip)
    session.permanent = True
    set_session_key(key, info)
    return jsonify(_key_payload(key, info))


@app.delete("/api/account/key")
def account_key_delete():
    session.pop(SESSION_KEY, None)
    session.pop(SESSION_KEY_INFO, None)
    return jsonify({"ok": True, "hasKey": False, "keyMasked": "", "keyInfo": {}})


@app.get("/api/account/integrations")
def account_integrations_get():
    return jsonify({"ok": True, "integrations": integrations_payload()})


@app.post("/api/account/integrations/<provider>")
def account_integration_set(provider):
    provider = str(provider or "").strip().lower()
    if provider not in INTEGRATION_PROVIDERS:
        return jsonify({"error": "Integração desconhecida."}), 404
    data = request.get_json(silent=True) or {}
    token = str(data.get("token") or "").strip()
    if not token or len(token) > 500:
        return jsonify({"error": "Cole o token da integração."}), 400
    try:
        info = external_integrations.verify(provider, token)
    except external_integrations.IntegrationError as e:
        return jsonify({"error": str(e)}), 400
    except Exception:
        return jsonify({"error": "Não consegui validar o token agora."}), 502
    session.permanent = True
    set_integration(provider, token, info)
    return jsonify({"ok": True, "integrations": integrations_payload()})


@app.delete("/api/account/integrations/<provider>")
def account_integration_delete(provider):
    provider = str(provider or "").strip().lower()
    if provider not in INTEGRATION_PROVIDERS:
        return jsonify({"error": "Integração desconhecida."}), 404
    delete_integration(provider)
    return jsonify({"ok": True, "integrations": integrations_payload()})


@app.post("/api/account/key/import")
def account_key_import():
    data = request.get_json(silent=True) or {}
    claim = str(data.get("claim") or "").strip()
    if not claim or len(claim) > 4096:
        return jsonify({"error": "Código de conexão inválido."}), 400
    payload = read_key_claim(claim)
    if not payload:
        return jsonify({"error": "Código de conexão inválido ou expirado. Rode a ferramenta de novo."}), 400
    account_id = session.get("nexus_account_id")
    if AUTH_ENABLED and not account_id:
        return jsonify({"error": "Entre com sua senha antes de conectar a chave."}), 401
    if AUTH_ENABLED and not hmac.compare_digest(str(account_id), payload["account_id"]):
        return jsonify({
            "error": "Esse código pertence a outra conta. Entre com a senha que a ferramenta mostrou."
        }), 403
    key = payload["key"]
    ok, info = validate_openrouter_key(key)
    if ok is not True:
        return jsonify({"error": info.get("error") or "Não consegui validar a chave."}), (401 if ok is False else 502)
    session.permanent = True
    set_session_key(key, info)
    return jsonify(_key_payload(key, info))


@app.post("/api/tool/register")
def tool_register():
    ip = _client_ip()
    if not _tool_rate_ok(ip):
        return jsonify({
            "error": "Muitas contas criadas deste aparelho. Tente de novo em uma hora."
        }), 429
    data = request.get_json(silent=True) or {}
    key = str(data.get("key") or "").strip()
    if not key or len(key) > 200:
        return jsonify({"error": "Cole uma chave da OpenRouter.", "code": "invalid_key"}), 400
    _tool_rate_add(ip)
    ok, info = validate_openrouter_key(key)
    if ok is not True:
        return jsonify({
            "error": info.get("error") or "Chave inválida.",
            "code": "invalid_key" if ok is False else "key_check_failed",
        }), (401 if ok is False else 502)
    code = generate_access_code()
    account_id = code[:CODE_BODY_DIGITS]
    claim = make_key_claim(account_id, key)
    return jsonify({
        "ok": True,
        "code": code,
        "formatted": format_code(code),
        "account": code[-4:],
        "account_id": account_id,
        "claim": claim,
        "key_info": info,
        "device_token": device_token_for(account_id),
        "bridge_url": bridge_url(),
    })


@app.post("/api/tool/device")
def tool_device():
    """A ferramenta nexus troca a senha pelo token da ponte daquela conta."""
    ip = "tooldev:" + _client_ip()
    if _login_blocked(ip):
        return jsonify({"error": "Muitas tentativas. Aguarde alguns minutos."}), 429
    data = request.get_json(silent=True) or {}
    code = normalize_code(data.get("code"))
    if not verify_access_code(code):
        _login_failed(ip)
        return jsonify({"error": "Senha inválida. Use a senha que a ferramenta mostrou."}), 401
    _login_succeeded(ip)
    account_id = code[:CODE_BODY_DIGITS]
    return jsonify({
        "ok": True,
        "account": code[-4:],
        "device_token": device_token_for(account_id),
        "bridge_url": bridge_url(),
    })


@app.get("/api/device/status")
def device_status():
    return jsonify(device_public_status())


@app.get("/api/device/setup")
def device_setup():
    account_id = device_account_id()
    if not account_id:
        return jsonify({"error": "Entre na sua conta para conectar o celular."}), 401
    token = device_token_for(account_id)
    url = bridge_url()
    return jsonify({
        "ok": True,
        "token": token,
        "url": url,
        "command": "nexus --celular",
        "manual": f"python ~/ponte_termux.py --url {url} --token {token}",
        "storage_hint": "No Termux, rode: termux-setup-storage",
        "status": device_public_status(),
    })


@app.post("/api/device/mode")
def device_mode_set():
    account_id = device_account_id()
    if not account_id:
        return jsonify({"error": "Sem permissão."}), 403
    data = request.get_json(silent=True) or {}
    mode = str(data.get("mode") or "")
    if mode not in {"off", "read", "full"}:
        return jsonify({"error": "Modo inválido."}), 400
    session["device_mode"] = mode
    return jsonify({"ok": True, **device_public_status()})


@app.post("/api/device/forget")
def device_forget():
    account_id = device_account_id()
    if account_id:
        drop_device_confirms(account_id)
        device_bridge.drop(account_id)
    session.pop("device_mode", None)
    return jsonify({"ok": True, **device_public_status()})


@app.post("/api/device/check")
def device_check():
    account_id = device_account_id()
    if not account_id:
        return jsonify({"error": "Sem permissão."}), 403
    if not device_bridge.connected(account_id):
        return jsonify({"error": "O celular não está conectado."}), 409
    output = device_bridge.call(account_id, "info", {}, timeout=25)
    return jsonify({"ok": True, "output": truncate(output, 2000)})


@app.post("/api/device/storage")
def device_storage():
    account_id = device_account_id()
    if not account_id:
        return jsonify({"error": "Sem permissão."}), 403
    if not device_bridge.connected(account_id):
        return jsonify({"error": "Conecte o celular pelo Termux primeiro."}), 409
    command = (
        "termux-setup-storage >/dev/null 2>&1; sleep 2; "
        "if [ -d /sdcard ] && [ -r /sdcard ]; then echo OK: /sdcard liberado; "
        "else echo PENDENTE: aceite a permissao de armazenamento no Android; fi"
    )
    output = device_bridge.call(account_id, "shell", {"command": command}, timeout=60)
    return jsonify({"ok": True, "output": truncate(output, 1200)})


@app.post("/api/device/confirm")
def device_confirm():
    account_id = device_account_id()
    if not account_id:
        return jsonify({"error": "Sem permissão."}), 403
    data = request.get_json(silent=True) or {}
    cid = str(data.get("id") or "")
    approve = bool(data.get("approve"))
    if not resolve_device_confirm(cid, account_id, approve):
        return jsonify({"error": "Pedido expirado ou já respondido."}), 404
    return jsonify({"ok": True, "approved": approve})


if sock is not None:
    @sock.route("/device")
    def device_ws(ws):
        token = (
            request.headers.get("X-Device-Token")
            or request.args.get("token")
            or ""
        ).strip()
        account_id = account_from_device_token(token)
        if not account_id and not AUTH_ENABLED and DEVICE_TOKEN and hmac.compare_digest(token, DEVICE_TOKEN):
            account_id = "local"
        if not account_id:
            try:
                ws.send(json.dumps({"type": "error", "error": "token inválido"}))
            except Exception:
                pass
            return None
        device_bridge.attach(ws, account_id)
        try:
            ws.send(json.dumps({"type": "ready", "account": account_id}))
        except Exception:
            pass
        try:
            while True:
                raw = ws.receive()
                if raw is None:
                    break
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                kind = msg.get("type")
                if kind == "ping":
                    try:
                        ws.send('{"type":"pong"}')
                    except Exception:
                        break
                elif kind == "hello":
                    device_bridge.set_info(ws, msg)
                elif kind == "pong":
                    continue
                elif msg.get("id"):
                    device_bridge.handle(ws, msg)
        except Exception:
            pass
        finally:
            device_bridge.detach(ws)

@app.get("/api/config")
def config():
    data = settings_for_request(current_account_settings())
    key = current_api_key()
    return jsonify({
        "model": data["model"],
        "hasKey": bool(key),
        "account": session.get("nexus_account") or "",
        "keyMasked": mask_key(key) if key else "",
        "keyInfo": current_key_info() if key else {},
        "keyRequired": True,
        "tools": data["tools"],
        "temperature": data["temperature"],
        "maxTokens": data["max_tokens"],
        "systemPrompt": data["system_prompt"],
        "workdir": data["workdir"],
        "allowStorage": data["allow_storage"],
        "env": environment_info(data),
        "capabilities": detect_capabilities(),
        "device": device_public_status(),
        "integrations": integrations_payload(),
        "toolSpecs": TOOL_SPECS if data["tools"] != "off" else "",
    })


@app.get("/api/settings")
def get_settings():
    data = current_account_settings()
    if HOSTED:
        data["workdir"] = str(account_workspace())
    data["capabilities"] = detect_capabilities()
    return jsonify(data)


@app.get("/api/capabilities")
def capabilities():
    return jsonify(detect_capabilities())


@app.post("/api/settings")
def post_settings():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "JSON inválido"}), 400
    try:
        saved = save_current_settings(data)
    except RuntimeError:
        return jsonify({"error": "Entre na sua conta para salvar as configurações."}), 401
    if HOSTED:
        saved["workdir"] = str(account_workspace())
    return jsonify({"ok": True, "settings": saved})


@app.get("/api/models")
def models():
    now = time.time()
    with _lock:
        cached = _models_cache["data"]
        cached_at = _models_cache["at"]
    if cached and now - cached_at < 3600:
        return jsonify({"models": cached, "cached": True})

    try:
        models_key = current_api_key()
        model_headers = {"Authorization": f"Bearer {models_key}"} if models_key else {}
        r = requests.get(f"{BASE_URL}/models", headers=model_headers, timeout=25)
        r.raise_for_status()
        raw = r.json().get("data") or []
        parsed = []
        for item in raw:
            mid = item.get("id")
            if not mid:
                continue
            arch = item.get("architecture") or {}
            outputs = arch.get("output_modalities") or []
            if outputs and "text" not in outputs:
                continue
            pricing = item.get("pricing") or {}
            prompt = _to_float(pricing.get("prompt"))
            completion = _to_float(pricing.get("completion"))
            parsed.append({
                "id": mid,
                "name": item.get("name") or mid,
                "context_length": item.get("context_length") or item.get("top_provider", {}).get("context_length"),
                "prompt_price": pricing.get("prompt"),
                "completion_price": pricing.get("completion"),
                "prompt_per_million": round(prompt * 1_000_000, 4) if prompt is not None and prompt >= 0 else None,
                "completion_per_million": round(completion * 1_000_000, 4) if completion is not None and completion >= 0 else None,
                "free": prompt == 0 and completion == 0,
                "vision": "image" in (arch.get("input_modalities") or []),
            })
        parsed.sort(key=lambda m: m["id"])
        if parsed:
            with _lock:
                _models_cache["data"] = parsed
                _models_cache["at"] = now
            return jsonify({"models": parsed, "cached": False})
    except Exception:
        pass

    with _lock:
        _models_cache["data"] = FALLBACK_MODELS
        _models_cache["at"] = now
    return jsonify({"models": FALLBACK_MODELS, "cached": False, "fallback": True})


@app.post("/api/test-model")
def test_model():
    key = current_api_key()
    if not key:
        return jsonify({"ok": False, "error": "Conecte sua chave OpenRouter nas Configurações."})

    data = request.get_json(silent=True) or {}
    model = (data.get("model") or "").strip()
    if not model:
        model = current_account_settings()["model"]

    started = time.time()
    try:
        r = requests.post(
            f"{BASE_URL}/chat/completions",
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "http://localhost:8080",
                "X-Title": "NEXUS AI test",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": "Responda apenas: ok"}],
                "max_tokens": 40,
            },
            timeout=90,
        )
        elapsed = round(time.time() - started, 2)
        if r.status_code != 200:
            detail = friendly_api_error(r.status_code, r.text)
            return jsonify({"ok": False, "model": model, "latency": elapsed, "error": detail})

        r.encoding = "utf-8"
        body = r.json()
        message = (body.get("choices") or [{}])[0].get("message") or {}
        content = (message.get("content") or "").strip()
        usage = body.get("usage") or {}
        if not content and message.get("reasoning"):
            return jsonify({
                "ok": False, "model": model, "latency": elapsed,
                "error": "O modelo respondeu só com raciocínio (use um 'máximo de tokens' maior).",
            })
        if not content:
            return jsonify({"ok": False, "model": model, "latency": elapsed, "error": "Resposta vazia do modelo."})
        return jsonify({
            "ok": True,
            "model": model,
            "latency": elapsed,
            "cost": usage.get("cost"),
            "sample": content[:120],
        })
    except requests.Timeout:
        return jsonify({"ok": False, "model": model, "error": "Tempo esgotado (90s)."})
    except Exception as e:
        return jsonify({"ok": False, "model": model, "error": str(e)})


def build_system_prompt(settings: dict) -> str:
    prompt = settings["system_prompt"]
    on_phone = device_active()
    if settings["tools"] != "off":
        if on_phone:
            info = device_bridge.status(device_account_id()).get("info") or {}
            storage = info.get("storage") or {}
            base = info.get("home") or "/sdcard/NEXUS"
            output = storage.get("folder") or base
            prompt += (
                "\n\nVocê está conectado ao CELULAR do usuário por uma ponte. "
                "As ferramentas de arquivo e shell rodam no Android/Termux, não no servidor.\n"
                f"Pasta da IA (salve TUDO aqui): {output}\n"
                "Armazenamento que aparece no gerenciador de arquivos: /sdcard\n"
                "Caminhos úteis: /sdcard, /storage/emulated/0 e a home do Termux.\n"
            )
            roots = info.get("roots") or []
            if roots:
                prompt += "Locais liberados: " + ", ".join(str(r) for r in roots[:8]) + "\n"
            if current_device_mode() != "full":
                prompt += "Modo atual: SOMENTE LEITURA (não escreva nem execute comandos).\n"
            else:
                prompt += (
                    "Modo atual: COMPLETO (pode escrever e executar comandos no celular). "
                    "Evite comandos destrutivos e confirme antes de apagar algo importante.\n"
                )
        else:
            wd = effective_workdir(settings)
            prompt += f"\n\nPasta de trabalho atual: {wd}\n"
            if settings.get("allow_storage"):
                prompt += (
                    "Você pode acessar arquivos fora da pasta de trabalho (armazenamento), "
                    "desde que o sistema operacional permita.\n"
                )
            else:
                prompt += (
                    "O acesso a arquivos fora da pasta de trabalho está BLOQUEADO. "
                    "Use apenas caminhos dentro dela.\n"
                )
            caps = detect_capabilities()
            locs = [f"- {loc['label']}: {loc['path']}" for loc in caps.get("locations", [])]
            if locs:
                prompt += "\nLocais do dispositivo que você pode usar:\n" + "\n".join(locs) + "\n"
            if caps.get("termux_api"):
                prompt += "Termux:API disponível: " + ", ".join(caps["termux_api"][:10]) + "\n"
            tools_caps = caps.get("tools") or {}
            if tools_caps.get("pkg") or tools_caps.get("apt"):
                prompt += "Você pode instalar pacotes (pkg/apt) quando o modo de ferramentas for completo.\n"
            if not caps.get("root"):
                prompt += "Este dispositivo não tem root; não tente usar su/tsu.\n"
        prompt += (
            "\nQuando precisar agir no sistema, responda SOMENTE com um bloco JSON neste formato:\n"
            "```tool\n{\"tool\":\"ls\",\"path\":\".\"}\n```\n\n"
            "Ferramentas disponíveis:\n" + TOOL_SPECS + "\n\n" + TOOL_RULES
        )
        integrations = current_integrations()
        if integrations:
            prompt += "\n\nINTEGRAÇÕES DESTA CONTA (cada token pertence só a ela):\n"
            if integrations.get("github"):
                who = (current_integrations_info().get("github") or {})
                login = who.get("login") or "conta do usuário"
                prompt += f"- GitHub conectado como {login}: pode criar repositório e gravar arquivos.\n"
            if integrations.get("vercel"):
                prompt += (
                    "- Vercel conectada: pode publicar com a ferramenta deploy. "
                    "Sem source=github, o deploy envia os arquivos da pasta de trabalho da conta. "
                    "Com source=github e repo, publica direto de um repositório do próprio usuário.\n"
                )
            prompt += (
                "Nunca mostre, peça ou invente tokens. Se uma integração não estiver "
                "conectada, peça para abrir Configurações → Conta → Integrações.\n"
            )
        else:
            prompt += (
                "\n\nPara criar repositório ou publicar um site, o usuário precisa conectar "
                "o PRÓPRIO token em Configurações → Conta → Integrações (GitHub e/ou Vercel). "
                "Nunca use tokens, contas ou repositórios do dono do site.\n"
            )
        if on_phone:
            prompt += (
                "\n\nREGRAS DO CELULAR (têm prioridade sobre as regras gerais):\n"
                f"- Salve TUDO o que o usuário pedir para criar dentro de {output}. "
                "Se ele pedir uma pasta, crie essa pasta dentro dessa pasta principal. "
                "Se não disser o nome, escolha um nome claro.\n"
                f"- Use SEMPRE caminho absoluto começando por {output} "
                f"(ex.: {output}/MinhaPasta/arquivo.txt).\n"
                "- NÃO salve em /sdcard/Download, na home do Termux nem no servidor. "
                "Se o usuário pedir para ler um arquivo de outro lugar, leia; mas o que for criado "
                f"vai para {output}.\n"
                "- Quando o pedido for criar, salvar, baixar, copiar ou alterar arquivos, você DEVE "
                "chamar uma ferramenta antes de responder. Nunca diga que criou sem a ferramenta "
                "ter devolvido 'ok:'.\n"
                "- Só diga que criou/alterou algo depois de ver 'ok:' na saída da ferramenta. "
                "Informe o caminho absoluto real que apareceu na saída.\n"
                "- Se a ferramenta devolver 'erro:', mostre o erro e não invente que deu certo.\n"
                "- GitHub e Vercel rodam no site, não no celular. Para publicar um projeto que "
                "está no celular, envie os arquivos ao GitHub com a ferramenta github e use "
                "deploy com source=github; ou crie o projeto na pasta de trabalho do site.\n"
            )
        else:
            prompt += (
                "\n\nATENÇÃO: você está no SERVIDOR, não no celular do usuário. "
                "Se o pedido for para criar, alterar ou apagar algo no armazenamento do celular, "
                "avise que a ponte do Termux está desconectada e peça para rodar `nexus --celular`. "
                "Não crie no servidor e não diga que criou no celular.\n"
            )
    return prompt


def prepare_attachments(raw):
    """Valida os anexos e devolve (imagens, textos).

    Cada anexo: {"kind":"image","name","mime","data"} (data URL)
    ou {"kind":"text","name","content"}.
    """
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        raise ValueError("Formato de anexos inválido.")
    if len(raw) > MAX_ATTACHMENTS:
        raise ValueError(f"Envie no máximo {MAX_ATTACHMENTS} anexos por mensagem.")

    images, texts = [], []
    total_bytes = 0

    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        name = str(item.get("name") or "arquivo")[:120]

        if kind == "image":
            data = item.get("data") or ""
            if not isinstance(data, str) or not data.startswith("data:image/"):
                raise ValueError(f"Imagem inválida: {name}")
            try:
                header, b64 = data.split(",", 1)
                decoded = base64.b64decode(b64, validate=False)
            except Exception:
                raise ValueError(f"Imagem inválida: {name}")
            if len(decoded) > MAX_IMAGE_BYTES:
                raise ValueError(f"{name} é maior que 8 MB.")
            mime = None
            for sig, detected in IMAGE_SIGNATURES:
                if decoded.startswith(sig):
                    mime = detected
                    break
            if mime is None and decoded[:4] == b"RIFF" and decoded[8:12] == b"WEBP":
                mime = "image/webp"
            if mime is None:
                raise ValueError(f"Formato de imagem não suportado: {name} (use PNG, JPG, GIF ou WEBP).")
            total_bytes += len(decoded)
            if total_bytes > MAX_TOTAL_UPLOAD:
                raise ValueError("Anexos grandes demais (limite de 20 MB no total).")
            images.append({"name": name, "mime": mime, "b64": b64})

        elif kind == "text":
            content = item.get("content") or ""
            if not isinstance(content, str) or not content.strip():
                raise ValueError(f"Arquivo vazio: {name}")
            if len(content) > MAX_TEXT_CHARS:
                content = content[:MAX_TEXT_CHARS] + "\n... [conteúdo truncado]"
            total_bytes += len(content.encode("utf-8", "ignore"))
            if total_bytes > MAX_TOTAL_UPLOAD:
                raise ValueError("Anexos grandes demais (limite de 20 MB no total).")
            texts.append({"name": name, "content": content})

    return images, texts


def build_user_content(message: str, images, texts):
    """Monta o conteúdo da mensagem (string ou lista multimodal)."""
    text_parts = []
    if message:
        text_parts.append(message)
    for t in texts:
        text_parts.append(
            f"\n\n--- Arquivo anexado: {t['name']} ---\n{t['content']}\n--- fim de {t['name']} ---"
        )
    if not text_parts:
        text_parts.append("Analise os anexos enviados.")

    text = "\n".join(text_parts)
    if not images:
        return text

    parts = [{"type": "text", "text": text}]
    for img in images:
        parts.append({
            "type": "image_url",
            "image_url": {"url": f"data:{img['mime']};base64,{img['b64']}"},
        })
    return parts


@app.errorhandler(413)
def too_large(_error):
    return jsonify({"error": "Arquivos grandes demais (limite de ~32 MB na requisição)."}), 413


# ---------------------------------------------------------------------------
# Streaming (SSE)
# ---------------------------------------------------------------------------

def _sse(event: dict) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


def _stream_decision(s: str) -> str:
    """Decide se já dá para mostrar o texto ou se ele pode ser uma ferramenta.

    A IA pode começar a resposta com um bloco ```tool ou com um JSON puro.
    Nesse caso seguramos o texto até o fim para não mostrar o "código" da
    ferramenta na tela. Qualquer outra coisa pode ser transmitida na hora.
    """
    if not s:
        return "wait"
    first = s[0]
    if first not in ("`", "{"):
        return "flush"
    if first == "`":
        if "```tool" in s.lower():
            return "wait"
        if len(s) < 3:
            return "wait"
        if s.startswith("```"):
            # Ainda pode virar ```tool; espera a primeira linha terminar.
            if "\n" not in s and len(s) < 12:
                return "wait"
            return "flush"
        return "flush"
    # JSON puro: pode ser uma chamada de ferramenta.
    return "wait" if len(s) < 1200 else "flush"


_TOOL_START = re.compile(r"```tool\b|\{\s*[\"']tool[\"']\s*:", re.IGNORECASE)
_DISPLAY_TOOL_START = re.compile(
    r"```tool\b|(?:^|\n)\s*\{\s*[\"']tool[\"']\s*:", re.IGNORECASE
)
_SPECIAL_TOKEN = re.compile(r"<[｜|][^>]{0,120}[｜|]>")
_CONTROL_CHARS = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]")
_FENCE_BLOCK = re.compile(r"```([A-Za-z0-9_+.-]*)\n?(.*?)(?:```|\Z)", re.DOTALL)
_PARTIAL_FENCE = re.compile(r"```([A-Za-z]{0,4})$")


def _trim_partial_fence(text: str) -> str:
    """Durante o streaming, esconde um ```tool/```json que ainda está chegando."""
    if text.count("```") % 2 == 0:
        return text
    m = _PARTIAL_FENCE.search(text)
    if not m:
        return text
    lang = m.group(1).lower()
    if lang and not ("tool".startswith(lang) or "json".startswith(lang)):
        return text
    return text[:m.start()].rstrip("\n")


def _tool_fence_span(text: str):
    """Intervalo de um bloco de código que é, de fato, uma chamada de ferramenta."""
    for m in _FENCE_BLOCK.finditer(text):
        lang = (m.group(1) or "").strip().lower()
        body = m.group(2).strip()
        if lang == "tool":
            return m.start(), m.end()
        try:
            obj = json.loads(body)
        except Exception:
            obj = None
        # Só ```tool, ```json ou ``` puro são chamadas de ferramenta.
        # ```python com um JSON de exemplo é conteúdo legítimo.
        if lang not in {"json", "tool", ""}:
            continue
        if isinstance(obj, dict) and "tool" in obj:
            return m.start(), m.end()
        aberto = m.group(0).count("```") == 1
        if aberto and lang in {"json", "tool", ""} and body.startswith("{"):
            return m.start(), m.end()
    return None


def clean_assistant_text(text: str) -> str:
    """Tira da tela lixo de ferramenta/token, sem tocar no que é resposta.

    Alguns modelos vazam tokens internos (`<|...|>`) ou um JSON de ferramenta
    quebrado. Isso não pode aparecer no chat. Um bloco ```python com um JSON
    de exemplo continua sendo conteúdo legítimo.
    """
    text = str(text or "")
    text = _SPECIAL_TOKEN.sub("", text)
    text = text.replace("\ufeff", "").replace("\u200b", "")
    text = _CONTROL_CHARS.sub("", text)
    span = _tool_fence_span(text)
    if span:
        text = text[:span[0]]
    else:
        match = _DISPLAY_TOOL_START.search(text)
        # JSON dentro de um bloco de código legítimo (ex.: ```python) fica.
        if match and text[:match.start()].count("```") % 2 == 0:
            text = text[:match.start()]
    text = re.sub(r"```tool\b.*?```", "", text, flags=re.IGNORECASE | re.DOTALL)
    return _trim_partial_fence(text).strip()


def _tool_start_index(text: str) -> int:
    """Posição onde começa uma possível chamada de ferramenta no texto."""
    match = _TOOL_START.search(text)
    return match.start() if match else -1


def friendly_api_error(status: int, body: str) -> str:
    """Transforma erro da OpenRouter em uma frase limpa (sem JSON na tela)."""
    message = ""
    try:
        data = json.loads(body or "{}")
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            message = str(err.get("message") or err.get("code") or "").strip()
            meta = err.get("metadata")
            if isinstance(meta, dict):
                raw = str(meta.get("raw") or "").lower()
                if "overload" in raw or "rate" in raw:
                    message = ""
        elif isinstance(err, str):
            message = err.strip()
    except Exception:
        message = ""

    if status == 401 or status == 403:
        return "A OpenRouter recusou a chave desta conta. Confira a chave em Configurações → Conta."
    if status == 402:
        return "A conta OpenRouter está sem créditos para este modelo."
    if status == 404:
        return "O modelo escolhido não está disponível. Escolha outro em Configurações → IA."
    if status == 429:
        return (
            "O provedor do modelo está ocupado ou limitado agora. "
            "Tente de novo em instantes ou escolha outro modelo em Configurações → IA."
        )
    if status >= 500:
        return "O provedor do modelo falhou. Tente de novo em instantes ou escolha outro modelo."
    if message:
        # Nunca devolve JSON bruto; limita e remove chaves/aspas de estrutura.
        message = re.sub(r"[\r\n]+", " ", message)[:220]
        return message
    return f"A OpenRouter respondeu {status}. Tente de novo em instantes."


_RETRY_STATUS = {429, 500, 502, 503, 504}


def _post_chat(payload, headers, stream: bool, timeout):
    """Chama a OpenRouter tentando de novo quando o provedor está ocupado.

    Os provedores gratuitos às vezes respondem 429/503 por alguns segundos.
    Sem isso, a pessoa via um erro no meio da conversa sem motivo.
    """
    last = (0, "")
    for attempt in range(3):
        r = requests.post(
            f"{BASE_URL}/chat/completions",
            headers=headers,
            json=payload,
            stream=stream,
            timeout=timeout,
        )
        if r.status_code == 200:
            r.encoding = "utf-8"
            return r
        last = (r.status_code, r.text)
        r.close()
        if r.status_code not in _RETRY_STATUS or attempt == 2:
            break
        time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(friendly_api_error(*last))


def _open_stream(messages, settings, model, key):
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": settings["max_tokens"],
        "temperature": settings["temperature"],
        "stream": True,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost:8080",
        "X-Title": "NEXUS AI",
        "Accept": "text/event-stream",
    }
    r = _post_chat(payload, headers, stream=True, timeout=(15, 300))
    return r


def _iter_model_stream(response, state):
    for raw in response.iter_lines(decode_unicode=True):
        if not raw:
            continue
        line = raw.strip()
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            obj = json.loads(data)
        except Exception:
            continue
        choices = obj.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        if delta.get("reasoning"):
            state["reasoning"] = True
        text = delta.get("content")
        if text:
            text = _SPECIAL_TOKEN.sub("", str(text))
            if not text:
                continue
            state["content"] = True
            yield text


def stream_chat(messages, settings, model, key):
    """Gera eventos SSE para o chat, com streaming e ferramentas."""
    steps = []
    for _ in range(6):
        state = {"reasoning": False, "content": False}
        try:
            response = _open_stream(messages, settings, model, key)
        except Exception as e:
            yield {"type": "error", "error": str(e)}
            return

        parts = []
        pending = ""
        started = False
        in_tool = False
        try:
            for text in _iter_model_stream(response, state):
                parts.append(text)
                if in_tool:
                    continue
                if started:
                    pending += text
                    idx = _tool_start_index(pending)
                    if idx >= 0:
                        if idx:
                            yield {"type": "delta", "text": pending[:idx]}
                        in_tool = True
                        pending = ""
                        continue
                    # Guarda um pequeno final para detectar um marcador partido.
                    keep = 12
                    if len(pending) > keep:
                        yield {"type": "delta", "text": pending[:-keep]}
                        pending = pending[-keep:]
                    continue
                pending += text
                if _tool_start_index(pending) >= 0:
                    # É uma ferramenta: não mostra o JSON na tela.
                    continue
                if _stream_decision(pending.lstrip()) == "flush":
                    started = True
                    yield {"type": "delta", "text": pending}
                    pending = ""
            if pending and not in_tool:
                idx = _tool_start_index(pending)
                if idx >= 0:
                    if idx:
                        yield {"type": "delta", "text": pending[:idx]}
                else:
                    yield {"type": "delta", "text": pending}
        except Exception as e:
            yield {"type": "error", "error": f"Erro ao ler a resposta: {e}"}
            return
        finally:
            try:
                response.close()
            except Exception:
                pass

        full = "".join(parts).strip()
        if not full:
            if state["reasoning"]:
                yield {
                    "type": "error",
                    "error": (
                        "O modelo retornou apenas raciocínio, sem resposta final. "
                        "Aumente o 'máximo de tokens' ou escolha outro modelo."
                    ),
                }
            else:
                yield {"type": "error", "error": "O modelo retornou uma resposta vazia."}
            return

        tool = extract_tool(full)
        if tool:
            name = normalize(tool.get("tool"))
            if device_needs_confirm(tool, settings):
                account_id = device_account_id()
                cid, confirm_event = register_device_confirm(account_id, tool)
                yield {
                    "type": "confirm",
                    "id": cid,
                    "tool": name,
                    "call": tool,
                    "text": f"A IA quer executar {name} no seu celular.",
                }
                if wait_device_confirm(cid, confirm_event):
                    yield {"type": "status", "text": f"Executando ferramenta {name}..."}
                    result = execute_agent_tool(tool, settings)
                else:
                    result = "erro: o usuário não autorizou esta execução no celular."
            else:
                yield {"type": "status", "text": f"Executando ferramenta {name}..."}
                result = execute_agent_tool(tool, settings)
            step = {"tool": name, "call": tool, "result": truncate(result, 2500)}
            steps.append(step)
            yield {"type": "step", "step": step}
            messages.append({"role": "assistant", "content": full})
            messages.append({
                "role": "user",
                "content": f"Resultado da ferramenta ({tool.get('tool')}):\n{result}\n\nContinue.",
            })
            continue

        visible = clean_assistant_text(full)
        if not started and visible:
            yield {"type": "delta", "text": visible}
        if not visible:
            visible = "(não consegui montar a resposta; tente de novo)"
        yield {"type": "done", "reply": visible, "steps": steps}
        return

    msg = "(parei após várias etapas de ferramenta; peça para continuar se quiser)"
    yield {"type": "done", "reply": msg, "steps": steps}


@app.post("/api/chat/stream")
def chat_stream():
    key = current_api_key()
    if not key:
        return jsonify({
            "error": "Conecte sua chave OpenRouter para conversar.",
            "code": "no_key",
        }), 400

    data = request.get_json(silent=True) or {}
    user_message = (data.get("message") or "").strip()
    history = data.get("history") or []

    try:
        images, texts = prepare_attachments(data.get("attachments"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    if not user_message and not images and not texts:
        return jsonify({"error": "Mensagem vazia"}), 400

    settings = settings_for_request(current_account_settings())

    messages = [{"role": "system", "content": build_system_prompt(settings)}]
    for m in history[-20:]:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            content = content.strip()
            if role == "assistant":
                content = clean_assistant_text(content)
            if content:
                messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": build_user_content(user_message, images, texts)})

    model = settings["model"]

    def generate():
        yield _sse({"type": "start", "model": model, "tools": settings["tools"]})
        try:
            for event in stream_chat(messages, settings, model, key):
                yield _sse(event)
        except requests.Timeout:
            yield _sse({"type": "error", "error": "Tempo esgotado ao chamar a API"})
        except Exception as e:
            yield _sse({"type": "error", "error": str(e)})

    headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
    }
    return Response(stream_with_context(generate()), mimetype="text/event-stream", headers=headers)


@app.post("/api/chat")
def chat():
    key = current_api_key()
    if not key:
        return jsonify({
            "error": "Conecte sua chave OpenRouter para conversar.",
            "code": "no_key",
        }), 400

    data = request.get_json(silent=True) or {}
    user_message = (data.get("message") or "").strip()
    history = data.get("history") or []

    try:
        images, texts = prepare_attachments(data.get("attachments"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    if not user_message and not images and not texts:
        return jsonify({"error": "Mensagem vazia"}), 400

    settings = settings_for_request(current_account_settings())

    messages = [{"role": "system", "content": build_system_prompt(settings)}]
    for m in history[-20:]:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            content = content.strip()
            if role == "assistant":
                content = clean_assistant_text(content)
            if content:
                messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": build_user_content(user_message, images, texts)})

    model = settings["model"]

    def ask(msgs):
        payload = {
            "model": model,
            "messages": msgs,
            "max_tokens": settings["max_tokens"],
            "temperature": settings["temperature"],
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:8080",
            "X-Title": "NEXUS AI",
        }
        r = _post_chat(payload, headers, stream=False, timeout=120)
        body = r.json()
        message = (body.get("choices") or [{}])[0].get("message") or {}
        content = (message.get("content") or "").strip()
        if not content:
            if message.get("reasoning"):
                raise RuntimeError(
                    "O modelo retornou apenas raciocínio, sem resposta final. "
                    "Aumente o 'máximo de tokens' em Configurações ou escolha outro modelo."
                )
            raise RuntimeError("O modelo retornou uma resposta vazia. Tente novamente ou escolha outro modelo.")
        return content

    def execute(call):
        return execute_agent_tool(call, settings)

    try:
        if settings["tools"] == "off":
            reply = ask(messages)
            steps = []
        else:
            reply, steps = agent_loop(messages, ask, execute, max_steps=6)
        reply = clean_assistant_text(reply) or "(não consegui montar a resposta; tente de novo)"
        return jsonify({
            "reply": reply,
            "model": model,
            "steps": steps,
            "tools": settings["tools"],
        })
    except requests.Timeout:
        return jsonify({"error": "Tempo esgotado ao chamar a API"}), 504
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    print(f"NEXUS AI rodando em http://127.0.0.1:{port}")
    print(f"settings: {SETTINGS_FILE}")
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
