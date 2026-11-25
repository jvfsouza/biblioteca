# Faz backup consistente dos dois bancos + arquivos + capas num .zip.
# Uso: .\scripts\backup.ps1 [-Destino D:\Backups]
param([string]$Destino = (Join-Path (Split-Path -Parent $PSScriptRoot) "backups"))
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
$dados = Join-Path $raiz "dados"
$carimbo = Get-Date -Format "yyyyMMdd-HHmmss"
$tmp = Join-Path $env:TEMP "biblio-backup-$carimbo"
New-Item -ItemType Directory -Force $tmp, $Destino | Out-Null

# Cópia online segura dos SQLite (funciona com o servidor rodando).
& (Join-Path $raiz ".venv\Scripts\python.exe") -c @"
import sqlite3, sys
for nome in ('catalogo.db', 'arquivos.db'):
    src = sqlite3.connect(sys.argv[1] + '/' + nome)
    dst = sqlite3.connect(sys.argv[2] + '/' + nome)
    src.backup(dst); dst.close(); src.close()
"@ $dados $tmp

Copy-Item -Recurse (Join-Path $dados "livros") (Join-Path $tmp "livros")
if (Test-Path (Join-Path $dados "capas")) { Copy-Item -Recurse (Join-Path $dados "capas") (Join-Path $tmp "capas") }

$zip = Join-Path $Destino "biblioteca-$carimbo.zip"
Compress-Archive -Path "$tmp\*" -DestinationPath $zip
Remove-Item -Recurse -Force $tmp
Write-Host "Backup criado: $zip"
