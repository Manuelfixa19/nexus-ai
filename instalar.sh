#!/data/data/com.termux/files/usr/bin/bash
# Instala as dependências do NEXUS AI (chat + site).
# Uso: bash instalar.sh
set -e

echo "==> Atualizando pacotes do Termux..."
pkg update -y
pkg upgrade -y || true

echo "==> Instalando Python..."
pkg install -y python

echo "==> Instalando dependências Python..."
python -m pip install --upgrade pip
python -m pip install flask requests python-dotenv

echo "==> Verificando arquivos..."
cd "$(dirname "$0")"

if [ ! -f .env ]; then
  cp .env.example .env
  echo ".env criado a partir do .env.example."
fi

if [ ! -f settings.json ]; then
  cat > settings.json << 'JSON'
{
  "model": "deepseek/deepseek-chat",
  "temperature": 0.4,
  "max_tokens": 1400,
  "tools": "read",
  "system_prompt": "Você é um assistente útil, direto e seguro. Responda em português."
}
JSON
  echo "settings.json criado."
fi

echo ""
echo "============================================"
echo " Instalação concluída."
echo "============================================"
echo ""
echo "1) Edite o .env e coloque sua chave:"
echo "     nano $(pwd)/.env"
echo ""
echo "2) Chat no terminal:"
echo "     python $(pwd)/chat.py"
echo ""
echo "3) Site:"
echo "     bash $(pwd)/rodar-site.sh"
echo "     abra http://127.0.0.1:8080"
echo ""
echo "4) Testes:"
echo "     python $(pwd)/test_projeto.py"
