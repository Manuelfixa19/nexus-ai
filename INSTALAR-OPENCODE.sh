#!/data/data/com.termux/files/usr/bin/bash
# ============================================================================
#  INSTALADOR DO OPENCODE PARA TERMUX (Android)
# ============================================================================
#
#  O que este arquivo faz, sozinho:
#
#    1. Instala o proot-distro e o Debian dentro do Termux
#    2. Baixa o OpenCode oficial (github.com/anomalyco/opencode)
#    3. Confere o checksum SHA-256 do download
#    4. Instala dentro do Debian e cria os atalhos:
#
#         opencode        abre o OpenCode no terminal
#         ponte           liga o servidor e abre no navegador
#         ponte pair      gera um link novo de acesso (5 minutos)
#         ponte status    mostra o endereço do servidor
#         ponte stop      desliga o servidor
#         ponte update    atualiza o OpenCode
#
#  Como usar (no Termux, fora do Debian):
#
#      termux-setup-storage
#      bash ~/storage/downloads/INSTALAR-OPENCODE.sh
#
#  Opções:
#      --update             baixa a versão mais nova mesmo se já instalado
#      --version v2.5.1     instala uma versão específica
#      --help               mostra esta ajuda
#
#  Requisitos: Termux (F-Droid ou GitHub), Android arm64 (ou x86_64),
#  internet e cerca de 600 MB livres. Leva de 5 a 15 minutos na primeira vez.
#
#  Privacidade: nada é enviado para lugar nenhum. O OpenCode roda no seu
#  aparelho. Você escolhe o modelo/provedor no primeiro uso.
# ============================================================================

set -Eeuo pipefail

DISTRO="debian"
OPENCODE_BIN_DIR="/usr/local/bin"

TAG="latest"
FORCE_UPDATE=0

# ---------------------------------------------------------------- cores
if [ -t 1 ]; then
    BOLD=$'\033[1m'; DIM=$'\033[2m'
    GREEN=$'\033[38;5;42m'; CYAN=$'\033[38;5;45m'
    YELLOW=$'\033[38;5;214m'; RED=$'\033[38;5;203m'
    RST=$'\033[0m'
else
    BOLD=""; DIM=""; GREEN=""; CYAN=""; YELLOW=""; RED=""; RST=""
fi

say()  { printf '%s\n' "$*"; }
step() { printf '\n%s==> %s%s\n' "$CYAN" "$*" "$RST"; }
ok()   { printf '%s  ok%s  %s\n' "$GREEN" "$RST" "$*"; }
warn() { printf '%s  !!%s  %s\n' "$YELLOW" "$RST" "$*" >&2; }
die()  { printf '\n%sERRO:%s %s\n' "$RED" "$RST" "$*" >&2; exit 1; }

trap 'die "falhou na linha $LINENO. Pode rodar de novo: ele continua de onde parou."' ERR

usage() {
    cat <<'USAGE'
INSTALADOR DO OPENCODE PARA TERMUX

Uso:
    bash INSTALAR-OPENCODE.sh [opções]

Opções:
    --update             baixa a versão mais nova mesmo se já instalado
    --version v2.5.1     instala uma versão específica
    -h, --help           mostra esta ajuda

Depois de instalar:
    opencode             abre o OpenCode no terminal
    opencode /sdcard     abre um diretório específico
    ponte                liga o servidor e abre no navegador
    ponte pair           gera um link novo de acesso (5 minutos)
    ponte status         mostra o endereço do servidor
    ponte stop           desliga o servidor
    ponte update         atualiza o OpenCode
USAGE
}

while [ $# -gt 0 ]; do
    case "$1" in
        --update|--force) FORCE_UPDATE=1; shift ;;
        --version)
            [ $# -ge 2 ] || die "--version precisa de um valor, ex.: --version v2.5.1"
            TAG="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) die "opção desconhecida: $1 (use --help)" ;;
    esac
done

# ------------------------------------------------------------ verificação
[ -n "${PREFIX:-}" ] && [ -d "$PREFIX/bin" ] \
    || die "Rode este instalador DENTRO do Termux (não no Debian, não no PC)."

ARCH="$(uname -m)"
case "$ARCH" in
    aarch64|arm64) ASSET="opencode-linux-arm64.tar.gz" ;;
    x86_64|amd64)
        if grep -qwi avx2 /proc/cpuinfo 2>/dev/null; then
            ASSET="opencode-linux-x64.tar.gz"
        else
            ASSET="opencode-linux-x64-baseline.tar.gz"
        fi
        ;;
    *) die "arquitetura não suportada: $ARCH (o OpenCode oficial tem arm64 e x64)." ;;
esac

if [ "$TAG" = "latest" ]; then
    BASE_URL="https://github.com/anomalyco/opencode/releases/latest/download"
else
    case "$TAG" in
        v*) ;;
        *) TAG="v$TAG" ;;
    esac
    BASE_URL="https://github.com/anomalyco/opencode/releases/download/$TAG"
fi

container_installed() {
    [ -d "$PREFIX/var/lib/proot-distro/containers/$DISTRO" ] \
        || [ -d "$PREFIX/var/lib/proot-distro/installed-rootfs/$DISTRO" ]
}

say ""
say "${BOLD}Open Yask IA - instalador do OpenCode${RST}"
say "${DIM}Termux / $ARCH / $ASSET${RST}"
say "${DIM}Mantenha o Termux aberto durante a instalação.${RST}"

# Evita que o Android mate o processo durante o download (se termux-api existir).
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null || true

# ------------------------------------------------------------- 1. pacotes
step "Preparando o Termux"
if ! command -v proot-distro >/dev/null 2>&1 \
    || ! command -v proot >/dev/null 2>&1 \
    || ! command -v curl >/dev/null 2>&1; then
    pkg install -y proot proot-distro curl tar \
        || { warn "atualizando a lista de pacotes..."; pkg update -y; pkg install -y proot proot-distro curl tar; }
fi
ok "pacotes do Termux prontos"

# ------------------------------------------------------------- 2. Debian
step "Preparando o Debian (primeira vez baixa ~200 MB)"
if container_installed; then
    ok "Debian já está instalado"
else
    proot-distro install "$DISTRO"
    ok "Debian instalado"
fi

step "Instalando ferramentas básicas dentro do Debian"
proot-distro login "$DISTRO" -- bash -lc '
    set -e
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends \
        ca-certificates curl tar git ripgrep less unzip
'
ok "Debian pronto"

# ----------------------------------------------------------- 3. OpenCode
INSTALLED_VERSION=""
if proot-distro login --termux-home "$DISTRO" -- \
        "$OPENCODE_BIN_DIR/opencode" --version >/dev/null 2>&1; then
    INSTALLED_VERSION="$(proot-distro login --termux-home "$DISTRO" -- \
        "$OPENCODE_BIN_DIR/opencode" --version 2>/dev/null | head -n1 | tr -d '\r')"
fi

if [ -n "$INSTALLED_VERSION" ] && [ "$FORCE_UPDATE" = 0 ]; then
    step "OpenCode já instalado ($INSTALLED_VERSION)"
    ok "nada para baixar (use --update para atualizar)"
else
    step "Baixando o OpenCode ($TAG)"

    # Script que roda dentro do Debian. Fica no home do Termux, que o
    # proot-distro monta em /root com --termux-home.
    INNER_HOST="$HOME/.opencode-install-inner.sh"
    cat > "$INNER_HOST" <<'INNER_EOF'
#!/usr/bin/env bash
set -euo pipefail

BASE_URL="$1"
ASSET="$2"
INSTALL_DIR="${3:-/usr/local/bin}"

WORK="$(mktemp -d /tmp/opencode-install.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

echo "  baixando $ASSET ..."
curl -fL --retry 5 --retry-delay 2 --connect-timeout 20 \
    -o "$WORK/$ASSET" "$BASE_URL/$ASSET"

echo "  conferindo checksum ..."
curl -fsSL --retry 5 --retry-delay 2 \
    -o "$WORK/SHA256SUMS" "$BASE_URL/SHA256SUMS"

EXPECTED="$(awk -v name="$ASSET" '$2 == name { print $1; exit }' "$WORK/SHA256SUMS")"
if [ -z "$EXPECTED" ]; then
    echo "ERRO: checksum de $ASSET nao encontrado no release." >&2
    exit 1
fi

ACTUAL="$(sha256sum "$WORK/$ASSET" | awk '{print $1}')"
if [ "$EXPECTED" != "$ACTUAL" ]; then
    echo "ERRO: checksum nao confere (download corrompido)." >&2
    exit 1
fi

cd "$WORK"
tar -xzf "$ASSET"
if [ ! -f opencode ]; then
    echo "ERRO: o pacote nao contem o binario opencode." >&2
    exit 1
fi

install -d "$INSTALL_DIR"
install -m 0755 opencode "$INSTALL_DIR/opencode"

echo "  versao instalada: $("$INSTALL_DIR/opencode" --version)"
INNER_EOF

    proot-distro login --termux-home "$DISTRO" -- \
        bash /root/.opencode-install-inner.sh "$BASE_URL" "$ASSET" "$OPENCODE_BIN_DIR"

    rm -f "$INNER_HOST"
    ok "OpenCode instalado"
fi

# ------------------------------------------------------------ 4. atalhos
step "Criando os atalhos no Termux"

# Guarda os atalhos antigos (se existirem) antes de substituir.
for f in "$PREFIX/bin/opencode" "$PREFIX/bin/ponte"; do
    if [ -f "$f" ] && [ ! -f "$f.antes" ]; then
        cp -p "$f" "$f.antes" 2>/dev/null && warn "backup do antigo: $f.antes"
    fi
done

cat > "$PREFIX/bin/opencode" <<'WRAP_EOF'
#!/data/data/com.termux/files/usr/bin/bash
# Open Yask IA - OpenCode rodando dentro do Debian (proot-distro).
# O home do Termux aparece como /root; o /sdcard aparece como /sdcard.
if [ -t 1 ] && [ "${1:-}" != "--version" ] && [ "${TERM:-}" != "dumb" ]; then
    BANNER=(
        '███ ███ ███ █ █     █ █  █  ███ █ █     ███  █  '
        '█ █ █ █ █   ███     █ █ █ █ █   █ █      █  █ █ '
        '█ █ █ █ █   ███     █ █ █ █ █   ██       █  █ █ '
        '█ █ ███ ███ █ █      █  ███ ███ █ █      █  ███ '
        '█ █ █   █   █ █      █  █ █   █ █ █      █  █ █ '
        '█ █ █   █   █ █      █  █ █   █ █ █      █  █ █ '
        '███ █   ███ █ █      █  █ █ ███ █ █     ███ █ █ '
    )
    CORES=(196 208 220 46 51 33 201)
    pausa() { read -t "$1" -r -n 1 -s _ < /dev/tty 2>/dev/null || true; }
    printf '\n'
    for i in "${!BANNER[@]}"; do
        printf '\033[1;38;5;%sm%s\033[0m\n' "${CORES[$i]}" "${BANNER[$i]}"
        pausa 0.03
    done

    COLS="$(stty size 2>/dev/null | awk '{print $2}')"
    case "$COLS" in ''|*[!0-9]*) COLS=0 ;; esac
    if [ "$COLS" -ge 49 ]; then
        for frame in 1 2 3 4 5 6 7 8 9 10; do
            pausa 0.04
            printf '\033[7A'
            for i in "${!BANNER[@]}"; do
                idx=$(( (i + frame) % ${#CORES[@]} ))
                printf '\033[1;38;5;%sm%s\033[0m\n' "${CORES[$idx]}" "${BANNER[$i]}"
            done
        done
    fi

    printf '       '
    printf '\033[1;38;5;196massistente\033[0m'
    pausa 0.02
    printf '\033[1;38;5;46m de\033[0m'
    pausa 0.02
    printf '\033[1;38;5;51m IA\033[0m'
    pausa 0.02
    printf '\033[1;38;5;201m no\033[0m'
    pausa 0.02
    printf '\033[1;38;5;220m seu\033[0m'
    pausa 0.02
    printf '\033[1;38;5;208m Termux\033[0m'
    printf '\n\n'
fi
exec proot-distro login --termux-home debian -- /usr/local/bin/opencode "$@"
WRAP_EOF
chmod 0755 "$PREFIX/bin/opencode"

cat > "$PREFIX/bin/ponte" <<'PONTE_EOF'
#!/data/data/com.termux/files/usr/bin/bash
# Atalho do OpenCode: liga o servidor e entrega um link para o navegador.
#   ponte            liga e abre no navegador
#   ponte pair       gera um link novo (5 minutos)
#   ponte status     mostra o endereco
#   ponte stop       desliga
#   ponte update     atualiza o OpenCode
#   ponte <comando>  repassa para o opencode (ex.: ponte models)

set -u

DISTRO="debian"
BIN="/usr/local/bin/opencode"
PIDFILE="$HOME/.ponte.pid"
LOGFILE="$HOME/.ponte.log"

run_oc() {
    proot-distro login --termux-home "$DISTRO" -- "$BIN" "$@"
}

url_now() {
    run_oc service status 2>/dev/null | tr -d '\r' \
        | grep -m1 -Eo 'https?://[^[:space:]]+' || true
}

alive_at() {
    [ -n "${1:-}" ] && curl -s --max-time 2 -o /dev/null "$1/api/info" 2>/dev/null
}

# Garante um servidor no ar. O proot fica vivo em segundo plano, entao o
# servidor nao e morto quando o comando termina.
ensure_server() {
    local url i
    url="$(url_now)"
    if alive_at "$url"; then
        printf '%s' "$url"
        return 0
    fi

    echo "Ligando o OpenCode..." >&2
    : > "$LOGFILE"
    # Porta 0 = o sistema escolhe uma porta livre. Evita conflito com
    # qualquer outro servidor que já esteja usando a porta padrão.
    nohup proot-distro login --termux-home "$DISTRO" -- "$BIN" serve --service --port 0 \
        >> "$LOGFILE" 2>&1 &
    echo $! > "$PIDFILE"

    i=0
    while [ "$i" -lt 40 ]; do
        sleep 1
        url="$(url_now)"
        if alive_at "$url"; then
            printf '%s' "$url"
            return 0
        fi
        i=$((i + 1))
    done

    echo "Nao consegui ligar. Veja o log: $LOGFILE" >&2
    return 1
}

open_url() {
    if command -v termux-open-url >/dev/null 2>&1; then
        termux-open-url "$1" >/dev/null 2>&1 || true
    else
        echo "Abra no navegador: $1"
    fi
}

case "${1:-}" in
    status)
        URL="$(url_now)"
        if alive_at "$URL"; then
            echo "OpenCode ligado em $URL"
        else
            echo "OpenCode desligado (rode: ponte)"
            exit 1
        fi
        ;;
    stop)
        run_oc service stop >/dev/null 2>&1 || true
        if [ -f "$PIDFILE" ]; then
            kill "$(cat "$PIDFILE")" 2>/dev/null || true
            rm -f "$PIDFILE"
        fi
        echo "OpenCode desligado."
        ;;
    restart)
        "$0" stop
        URL="$(ensure_server)" || exit 1
        echo "OpenCode ligado em $URL"
        ;;
    update)
        run_oc upgrade
        ;;
    pair)
        URL="$(ensure_server)" || exit 1
        run_oc pair
        ;;
    "")
        command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock 2>/dev/null || true

        URL="$(ensure_server)" || exit 1
        PAIR_OUT="$(run_oc pair 2>&1 || true)"
        LINK="$(printf '%s\n' "$PAIR_OUT" | grep -m1 -Eo 'https?://[^[:space:]]+' || true)"

        echo ""
        echo "OpenCode ligado em $URL"
        if [ -n "$LINK" ]; then
            open_url "$LINK"
            echo ""
            echo "Se o navegador nao abrir, use este link (vale 5 minutos):"
            echo "  $LINK"
        else
            open_url "$URL"
        fi
        echo ""
        echo "Dica: 'ponte pair' gera um link novo quando precisar."
        ;;
    *)
        run_oc "$@"
        ;;
esac
PONTE_EOF
chmod 0755 "$PREFIX/bin/ponte"

ok "atalhos criados: opencode e ponte"

# ------------------------------------------------------------- 5. resumo
step "Pronto"
say ""
say "  ${BOLD}opencode${RST}              abre o OpenCode no terminal"
say "  ${BOLD}opencode /sdcard${RST}     abre um diretório específico"
say "  ${BOLD}ponte${RST}                 liga o servidor e abre no navegador"
say "  ${BOLD}ponte pair${RST}            gera um link novo (5 minutos)"
say "  ${BOLD}ponte status${RST}          mostra o endereço"
say "  ${BOLD}ponte stop${RST}            desliga o servidor"
say "  ${BOLD}ponte update${RST}          atualiza o OpenCode"
say ""
say "${DIM}Na primeira vez, escolha o modelo/provedor que você quer usar.${RST}"
say "${DIM}Se não aparecer nenhum modelo: opencode auth login${RST}"
say "${DIM}Para trabalhar em arquivos do celular use /sdcard (ex.: /sdcard/Download).${RST}"
say "${DIM}O endereço pode mudar a cada vez; use o link que o 'ponte' mostrar.${RST}"
say "${DIM}Para o servidor continuar com a tela apagada, desative a otimização${RST}"
say "${DIM}de bateria do Termux nas configurações do Android.${RST}"
say ""
