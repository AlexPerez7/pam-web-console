<#
.SYNOPSIS
    Instala el helper de licencias del Vault de PAM Web Console en esta maquina Windows (HELPER01).

.DESCRIPTION
    Interactivo. Ejecutar como Administrador, con Get-VaultLicense.ps1 en la misma carpeta que este
    script. Hace, en este orden, y pide confirmacion antes de empezar:
      1. Copia las herramientas de CyberArk (VaultOperationsTester) y Get-VaultLicense.ps1 a C:\PAM Web Console.
      2. Instala OpenSSH Server si falta.
      3. Crea la cuenta local sin privilegios "pam-license" (su contrasena es aleatoria y no se usa:
         se entra solo con clave).
      4. Limita el puerto 22 a los servidores de PAM Web Console.
      5. Autoriza la clave publica de PAM Web Console con comando forzado (solo puede ejecutar el helper).
    Al final muestra la huella del servidor SSH, que hay que cargar en PAM Web Console.
    Ver docs/runbooks/helper-licencia-vault.md. Se puede volver a ejecutar sin romper nada.
#>
param(
    [string]$InstallDir = "C:\PAM Web Console",
    [string]$ToolsSource = "C:\Users\Administrator.CYBR.000\Desktop\Tools\artifact\VaultOperationsTester",
    [string[]]$AllowedIps = @("192.168.10.11", "192.168.10.10"),
    [string]$UserName = "pam-license"
)

$ErrorActionPreference = "Stop"

function Step([string]$m) { Write-Host ""; Write-Host "== $m" -ForegroundColor Cyan }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Ejecute PowerShell como Administrador." }

$helper = Join-Path $PSScriptRoot "Get-VaultLicense.ps1"
if (-not (Test-Path -LiteralPath $helper)) { throw "Falta Get-VaultLicense.ps1 junto a este script." }
if (-not (Test-Path -LiteralPath (Join-Path $ToolsSource "VaultOperationsTester.exe"))) {
    $ToolsSource = Read-Host "No encuentro VaultOperationsTester.exe. Carpeta de las herramientas"
    if (-not (Test-Path -LiteralPath (Join-Path $ToolsSource "VaultOperationsTester.exe"))) {
        throw "No hay VaultOperationsTester.exe en esa carpeta."
    }
}

Write-Host "Se va a instalar el helper de licencias de PAM Web Console:"
Write-Host "  carpeta:       $InstallDir"
Write-Host "  cuenta local:  $UserName (sin privilegios, solo por clave SSH)"
Write-Host "  puerto 22:     solo desde $($AllowedIps -join ', ')"
if ((Read-Host "Continuar? (s/N)") -notmatch '^[sS]') { return }

# Clave publica de PAM Web Console (se genera en el servidor: ssh-keygen -t ed25519 -N '""' -f /opt/pam-web-console-license-key)
Step "Clave publica de PAM Web Console"
$pub = (Read-Host "Pegue la linea completa de la clave PUBLICA (ssh-ed25519 AAAA...)").Trim()
if ($pub -notmatch '^ssh-ed25519 [A-Za-z0-9+/=]+( \S+)?$') { throw "No parece una clave publica ssh-ed25519 en una sola linea." }
$pub = ($pub -split ' ')[0, 1] -join ' '

Step "1/5 Carpeta y herramientas"
New-Item -ItemType Directory -Force -Path $InstallDir, (Join-Path $InstallDir "ssh") | Out-Null
Copy-Item -LiteralPath $helper -Destination $InstallDir -Force
$toolsDest = Join-Path $InstallDir "VaultOperationsTester"
New-Item -ItemType Directory -Force -Path $toolsDest | Out-Null
Copy-Item -Path (Join-Path $ToolsSource "*") -Destination $toolsDest -Recurse -Force
Write-Host "Copiado a $InstallDir"

Step "2/5 OpenSSH Server"
$cap = Get-WindowsCapability -Online -Name "OpenSSH.Server*" | Select-Object -First 1
if ($cap.State -ne "Installed") {
    Write-Host "Instalando (necesita Windows Update o acceso a internet)..."
    Add-WindowsCapability -Online -Name $cap.Name | Out-Null
}
Set-Service -Name sshd -StartupType Automatic

Step "3/5 Cuenta local $UserName"
if (-not (Get-LocalUser -Name $UserName -ErrorAction SilentlyContinue)) {
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $bytes = New-Object byte[] 24
    $rng.GetBytes($bytes)
    $plain = "Aa1!" + [Convert]::ToBase64String($bytes).Replace("=", "x")
    New-LocalUser -Name $UserName -Password (ConvertTo-SecureString $plain -AsPlainText -Force) `
        -PasswordNeverExpires -UserMayNotChangePassword -Description "PAM Web Console: helper de licencias del Vault" | Out-Null
    $plain = $null
    Write-Host "Cuenta creada (contrasena aleatoria, no se usa)."
}
else { Write-Host "La cuenta ya existe." }
if (Get-LocalGroupMember -Group "Administrators" -Member $UserName -ErrorAction SilentlyContinue) {
    throw "$UserName esta en Administrators: sacarla antes de seguir."
}

# La cuenta lee y ejecuta el helper y las herramientas, no puede modificarlas.
icacls $InstallDir /inheritance:r /grant:r "Administrators:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "${UserName}:(OI)(CI)RX" | Out-Null

Step "4/5 Firewall del puerto 22"
Get-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -ErrorAction SilentlyContinue | Disable-NetFirewallRule
$ruleName = "PAM Web Console helper licencias (SSH desde PAM Web Console)"
Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP -LocalPort 22 `
    -RemoteAddress $AllowedIps -Action Allow | Out-Null
Write-Host "Puerto 22 abierto solo para: $($AllowedIps -join ', ')"

Step "5/5 Clave autorizada con comando forzado"
$keyFile = Join-Path $InstallDir "ssh\authorized_keys"
$cmd = "powershell -NoProfile -ExecutionPolicy Bypass -File $InstallDir\Get-VaultLicense.ps1"
Set-Content -LiteralPath $keyFile -Value "command=`"$cmd`",restrict $pub pam-license" -Encoding ascii
icacls $keyFile /inheritance:r /grant:r "Administrators:F" "SYSTEM:F" "${UserName}:R" | Out-Null

$cfg = "C:\ProgramData\ssh\sshd_config"
if (-not (Test-Path -LiteralPath $cfg)) { Start-Service sshd; Stop-Service sshd }   # genera la config por defecto
$text = Get-Content -LiteralPath $cfg -Raw
if ($text -notmatch "# PAM Web Console helper licencias") {
    Copy-Item -LiteralPath $cfg -Destination "$cfg.bak-pam" -Force
    $block = "`r`n# PAM Web Console helper licencias`r`nMatch User $UserName`r`n    AuthorizedKeysFile $($InstallDir.Replace('\', '/'))/ssh/authorized_keys`r`n    PasswordAuthentication no`r`n    AllowTcpForwarding no`r`n    X11Forwarding no`r`n"
    Add-Content -LiteralPath $cfg -Value $block -Encoding ascii
}
& "C:\Windows\System32\OpenSSH\sshd.exe" -t
if ($LASTEXITCODE -ne 0) { throw "sshd_config invalido; se dejo copia en $cfg.bak-pam" }
Restart-Service sshd

Step "Listo"
$hostKey = Get-Content -LiteralPath "C:\ProgramData\ssh\ssh_host_ed25519_key.pub" -Raw
$hostKey = ($hostKey.Trim() -split ' ')[0, 1] -join ' '
Write-Host "Huella del servidor SSH (guardela, PAM Web Console la necesita):" -ForegroundColor Green
Write-Host $hostKey
Write-Host ""
Write-Host "IP de esta maquina para PAM_LICENSE_HELPER_HOST:"
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notmatch '^(127|169\.254)\.' } |
    ForEach-Object { Write-Host "  $($_.IPAddress)" }
