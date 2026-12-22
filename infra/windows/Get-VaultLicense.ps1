<#
.SYNOPSIS
    Helper de PAM Web Console para leer la licencia del Vault (capacidad por tipo y fecha de expiracion).

.DESCRIPTION
    Fase 2 de docs/specs/license-capacity-login-activity.md. La fecha de expiracion de la
    licencia de Privilege Cloud solo sale del Vault por el puerto 1858; este script envuelve
    VaultOperationsTester.exe (herramientas de CyberArk) para que PAM Web Console lo invoque por SSH.

    Entrada (stdin, un JSON, nunca por argumentos de linea de comandos):
      { "vaultHost": "vault-<subdominio>.privilegecloud.cyberark.cloud",
        "user":      "installeruser@cyberark.cloud.<id>",
        "password":  "<contrasena temporal recien reseteada>",
        "types":     ["EPVUser","ExtUser","CPM","PSM"] }        # opcional

    Salida (stdout, un JSON en una linea):
      { "ok": true|false, "exitCode": 0, "stdout": "<salida del .exe>", "error": null|"..." }
    PAM Web Console interpreta "stdout" (app/core/vault_license.py). Este script no la interpreta.

    Seguridad:
      - Se ejecuta como comando forzado de una clave SSH (ver docs/runbooks/helper-licencia-vault.md):
        la clave de PAM Web Console solo puede ejecutar ESTE script.
      - Valida cada campo con una lista cerrada o una expresion estricta antes de armar la linea
        de comandos del .exe (la contrasena va como argumento del .exe: no puede llevar espacios
        ni comillas).
      - La contrasena nunca se escribe en disco ni en logs, y se elimina de la salida si el .exe
        la repitiera.
      - La contrasena es visible en la lista de procesos de ESTA maquina mientras corre el .exe:
        usar un host dedicado, sin otros usuarios.

    Requisitos de la maquina: carpeta VaultOperationsTester con VaultOperationsTester.exe y los
    vc_redist ya instalados, salida al puerto 1858 y la IP autorizada en el allowlist del tenant.
    El .exe imprime la fecha de expiracion con la cultura de la maquina (en HELPER01:
    dd-MM-yyyy HH:mm:ss, hora UTC). PAM Web Console la interpreta como dia/mes/ano por defecto: si se
    cambia la cultura de la maquina, hay que cambiar tambien ese orden en PAM Web Console.

.PARAMETER ToolsDir
    Carpeta donde esta VaultOperationsTester.exe.
#>
param(
    [string]$ToolsDir = "C:\PAM Web Console\VaultOperationsTester"
)

$ErrorActionPreference = "Stop"

$AllowedTypes = @("EPVUser", "EPVUserLite", "BasicUser", "ExtUser", "BizUser", "AIMAccount",
    "AppProvider", "CCP", "CCPEndpoints", "CPM", "PSM")

function Write-Result {
    param([bool]$Ok, [int]$ExitCode = 0, [string]$Stdout = "", [string]$ErrorText = $null)
    [pscustomobject]@{
        ok       = $Ok
        exitCode = $ExitCode
        stdout   = $Stdout
        error    = $ErrorText
    } | ConvertTo-Json -Compress
}

$password = $null
try {
    $raw = [Console]::In.ReadToEnd()
    if ([string]::IsNullOrWhiteSpace($raw)) { throw "Entrada vacia: se espera un JSON por stdin." }
    $req = $raw | ConvertFrom-Json

    $vaultHost = [string]$req.vaultHost
    $user = [string]$req.user
    $password = [string]$req.password

    if ($vaultHost -notmatch '^vault-[a-z0-9-]+\.privilegecloud\.cyberark\.(cloud|com)$') {
        throw "vaultHost invalido."
    }
    if ($user -notmatch '^[A-Za-z0-9@._-]{1,128}$') { throw "user invalido." }
    if ($password -notmatch '^[^\s"''\\/:*?<>|\x00-\x1f]{12,128}$') { throw "password invalida." }

    $types = @($req.types | Where-Object { $_ })
    if ($types.Count -eq 0) { $types = $AllowedTypes }
    foreach ($t in $types) {
        if ($AllowedTypes -notcontains $t) { throw "Tipo de usuario no permitido: $t" }
    }

    $exe = Join-Path $ToolsDir "VaultOperationsTester.exe"
    if (-not (Test-Path -LiteralPath $exe)) { throw "No se encontro VaultOperationsTester.exe en $ToolsDir." }

    $stdoutFile = [System.IO.Path]::GetTempFileName()
    try {
        $argLine = "$user $password $vaultHost GetLicense $($types -join ',')"
        $proc = Start-Process -FilePath $exe -ArgumentList $argLine -WorkingDirectory $ToolsDir `
            -NoNewWindow -PassThru -Wait -RedirectStandardOutput $stdoutFile
        $out = (Get-Content -LiteralPath $stdoutFile -Raw)
        if ($null -eq $out) { $out = "" }
        $out = $out.Replace($password, "***")
        if ($proc.ExitCode -ne 0) {
            Write-Result -Ok $false -ExitCode $proc.ExitCode -Stdout $out `
                -ErrorText "VaultOperationsTester.exe termino con codigo $($proc.ExitCode)."
        }
        else {
            Write-Result -Ok $true -ExitCode 0 -Stdout $out
        }
    }
    finally {
        Remove-Item -LiteralPath $stdoutFile -Force -ErrorAction SilentlyContinue
    }
}
catch {
    $msg = $_.Exception.Message
    if ($password) { $msg = $msg.Replace($password, "***") }
    Write-Result -Ok $false -ExitCode 1 -ErrorText $msg
    exit 1
}
finally {
    $password = $null
}
