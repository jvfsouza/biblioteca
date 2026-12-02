# Inicia a biblioteca em http://127.0.0.1:8000 (acessível de fora só pelo Cloudflare Tunnel).
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Criando ambiente virtual..."
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt
}
if (-not (Test-Path ".env")) {
    Write-Host "Primeira execução: defina usuário e senha."
    .\.venv\Scripts\python.exe -m app.cli configurar
}

New-Item -ItemType Directory -Force "dados" | Out-Null
# O uvicorn loga no stderr; com "Stop" o PowerShell 5.1 trataria a 1ª linha como erro e encerraria.
$ErrorActionPreference = "Continue"
.\.venv\Scripts\python.exe -m app.cli servir *>> "dados\servidor.log"
