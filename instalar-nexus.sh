#!/usr/bin/env bash
# Instalador da ferramenta NEXUS para Termux.
# Uso: curl -fsSL https://raw.githubusercontent.com/Manuelfixa19/nexus-ai/main/instalar-nexus.sh | bash
# Depois é só digitar: nexus
set -e

REPO_RAW="https://raw.githubusercontent.com/Manuelfixa19/nexus-ai/main"
TOOL_DIR="$HOME/.nexus"
BIN_DIR="${PREFIX:+$PREFIX/bin}"
[ -n "$BIN_DIR" ] || BIN_DIR="$HOME/.local/bin"

echo "Instalando a ferramenta NEXUS…"

if command -v pkg >/dev/null 2>&1; then
  if ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
    pkg install -y python
  fi
  command -v curl >/dev/null 2>&1 || pkg install -y curl
elif ! command -v python3 >/dev/null 2>&1 && ! command -v python >/dev/null 2>&1; then
  echo "Instale o Python 3 primeiro e rode este instalador de novo."
  exit 1
fi

mkdir -p "$TOOL_DIR" "$BIN_DIR"

if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$REPO_RAW/nexus.py" -o "$TOOL_DIR/nexus.py"
else
  python3 -c "import urllib.request,sys; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" "$REPO_RAW/nexus.py" "$TOOL_DIR/nexus.py"
fi

cat > "$BIN_DIR/nexus" <<'WRAPPER'
#!/usr/bin/env bash
exec python3 "$HOME/.nexus/nexus.py" "$@" 2>/dev/null || exec python "$HOME/.nexus/nexus.py" "$@"
WRAPPER
chmod +x "$BIN_DIR/nexus" "$TOOL_DIR/nexus.py"

echo ""
echo "Pronto! Agora digite:"
echo ""
echo "    nexus"
echo ""
echo "Ela vai validar a SUA chave da OpenRouter e criar sua conta no site NEXUS."
