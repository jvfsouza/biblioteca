# Registra uma tarefa agendada que inicia a biblioteca quando você faz login no Windows,
# em segundo plano (sem janela) e reiniciando automaticamente se cair.
# Para remover:  Unregister-ScheduledTask -TaskName "Biblioteca" -Confirm:$false
$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
$script = Join-Path $PSScriptRoot "iniciar.ps1"

$acao = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" `
    -WorkingDirectory $raiz
$gatilho = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName "Biblioteca" -Action $acao -Trigger $gatilho -Settings $config `
    -Description "Servidor da biblioteca virtual (127.0.0.1:8000)" -Force | Out-Null
Write-Host "Tarefa 'Biblioteca' registrada. Para iniciar agora: Start-ScheduledTask -TaskName Biblioteca"
