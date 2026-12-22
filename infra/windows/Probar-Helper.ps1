<#
.SYNOPSIS
    Prueba interactiva de Get-VaultLicense.ps1 en la maquina helper (HELPER01).

.DESCRIPTION
    Pide los datos, ejecuta el helper (Get-VaultLicense.ps1, en la misma carpeta que este
    script) y muestra el resultado. La contrasena se pide oculta: no queda en el historial
    de PowerShell, no se muestra en pantalla y no se escribe en disco.

    Antes: resetear la contrasena de installeruser con Reset-InstallerUser.ps1 (CyberArk) y
    tener a mano la que genero. Ver docs/runbooks/helper-licencia-vault.md.

.PARAMETER ToolsDir
    Carpeta con VaultOperationsTester.exe.
#>
param(
    [string]$ToolsDir = "C:\Users\Administrator.CYBR.000\Desktop\Tools\artifact\VaultOperationsTester"
)

$ErrorActionPreference = "Stop"
$helper = Join-Path $PSScriptRoot "Get-VaultLicense.ps1"
if (-not (Test-Path -LiteralPath $helper)) { throw "No se encontro Get-VaultLicense.ps1 junto a este script." }

$sub = Read-Host "Subdominio del tenant (ej. pamlab)"
$user = Read-Host "Usuario (ej. installeruser@cyberark.cloud.52532)"
$secure = Read-Host "Contrasena temporal de installeruser" -AsSecureString

$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    $json = [pscustomobject]@{
        vaultHost = "vault-$sub.privilegecloud.cyberark.cloud"
        user      = $user
        password  = $plain
        types     = @("EPVUser", "CPM", "PSM")
    } | ConvertTo-Json -Compress

    $raw = $json | powershell -NoProfile -ExecutionPolicy Bypass -File $helper -ToolsDir $ToolsDir
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    $plain = $null
    $json = $null
}

Write-Host ""
Write-Host "--- Respuesta del helper (JSON) ---" -ForegroundColor Cyan
Write-Host $raw
try {
    $res = $raw | ConvertFrom-Json
    Write-Host ""
    Write-Host ("ok = {0}   exitCode = {1}" -f $res.ok, $res.exitCode) -ForegroundColor Cyan
    if ($res.error) { Write-Host ("error = {0}" -f $res.error) -ForegroundColor Yellow }
    Write-Host "--- stdout del .exe ---" -ForegroundColor Cyan
    Write-Host $res.stdout
}
catch {
    Write-Host "La respuesta no es un JSON valido." -ForegroundColor Yellow
}
