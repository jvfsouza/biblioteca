#!/usr/bin/env bash
# Inicia a biblioteca em http://127.0.0.1:8000 (acessível de fora só pelo Cloudflare Tunnel).
#
# Uso:
#   ./scripts/iniciar.sh                 # roda em primeiro plano (Ctrl+C para parar)
#   ./scripts/iniciar.sh --porta 8080    # argumentos extras vão para "app.cli servir"
#
# Na primeira execução cria o .venv, instala as dependências e pede usuário/senha.
# Logs também são gravados em dados/servidor.log.
set -euo pipefail

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$raiz"

py=".venv/bin/python"

if [[ ! -x "$py" ]]; then
    echo "Criando ambiente virtual..."
    python3 -m venv .venv
fi

# Reinstala as dependências só quando o requirements.txt muda.
marca=".venv/.requirements.sha256"
hash_atual="$(sha256sum requirements.txt | cut -d' ' -f1)"
if [[ ! -f "$marca" || "$(cat "$marca")" != "$hash_atual" ]]; then
    echo "Instalando dependências..."
    "$py" -m pip install -q --upgrade pip
    "$py" -m pip install -q -r requirements.txt
    echo "$hash_atual" > "$marca"
fi

if [[ ! -f ".env" ]]; then
    echo "Primeira execução: defina usuário e senha."
    "$py" -m app.cli configurar
fi

mkdir -p dados entrada

echo "Subindo a biblioteca (padrão: http://127.0.0.1:8000) — logs em dados/servidor.log"
"$py" -m app.cli servir "$@" 2>&1 | tee -a dados/servidor.log
