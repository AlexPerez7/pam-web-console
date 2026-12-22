"""Licencia del Vault (capacidad por tipo y fecha de expiración), fase 2 de
`docs/specs/license-capacity-login-activity.md`.

Esa información sólo sale del Vault por el puerto 1858 (no hay API REST), que
habla `VaultOperationsTester.exe GetLicense` de las herramientas de CyberArk.
Este módulo tiene las piezas puras del flujo -- sin red ni base de datos -- para
poder probarlas: la contraseña temporal de `installeruser`, el parseo de lo que
imprime el `.exe` y la fecha de expiración.

Formato que imprime el `.exe` (corrida real del helper en `HELPER01` contra
`lab`, 2026-11-19), una línea por dato. Ojo con el orden: cada tipo empieza
en `UserType Description:` y `Name:` llega a la mitad::

    License Expiration Date: 24-11-1963 14:31:44
    UserType Description: Enterprise Password Vault End User
    ID: 34
    Licensed Users: 1500
    Name: EPVUser
    Existing Users: 11
    Licensed Concurrent Users: -1
    Currently Logged On Users: 1

La fecha sale con la cultura de la máquina (en `HELPER01`: día-mes-año con guiones) y,
por cómo la trata el script de CyberArk (la parsea sin zona y le aplica
`ToLocalTime()`), es hora UTC.
"""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

# Identity rechaza `\ / : * ? " < > |` y los caracteres de control (mensaje del
# propio Reset-InstallerUser.ps1); además la contraseña viaja como argumento del
# `.exe`, así que no puede llevar espacios ni comillas.
_LETTERS = string.ascii_letters
_DIGITS = string.digits
_SYMBOLS = "$-_!#%"
_PASSWORD_LENGTH = 24

DateOrder = Literal["mdy", "dmy"]


def generate_temp_password(length: int = _PASSWORD_LENGTH) -> str:
    """Contraseña aleatoria para resetear a `installeruser`. Con al menos una
    minúscula, una mayúscula, un dígito y un símbolo, y sólo caracteres que
    Identity y la línea de comandos del `.exe` aceptan."""
    if length < 12:
        raise ValueError("la contraseña debe tener al menos 12 caracteres")
    chars = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(_DIGITS),
        secrets.choice(_SYMBOLS),
    ]
    alphabet = _LETTERS + _DIGITS + _SYMBOLS
    chars += [secrets.choice(alphabet) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


@dataclass
class UserTypeLicense:
    name: str = ""
    description: str | None = None
    licensed: int | None = None
    existing: int | None = None
    logged_on: int | None = None


@dataclass
class VaultLicense:
    types: list[UserTypeLicense] = field(default_factory=list)
    expiration_raw: str | None = None
    expiration: datetime | None = None


class LicenseParseError(ValueError):
    """La salida del `.exe` no tiene el formato esperado."""


def _to_int(text: str) -> int | None:
    try:
        return int(text.strip())
    except ValueError:
        return None


# formatos con año de 4 dígitos; el orden día/mes lo decide `order`, porque el
# `.exe` imprime con la cultura de la máquina (en Globex salió
# `04/01/2027 18:00:00`, ambiguo entre 1 de abril y 4 de enero).
_TIME_FORMATS = ("%H:%M:%S", "%I:%M:%S %p", "%H:%M", "%I:%M %p")
_SEPARATORS = ("/", "-", ".")


def _date_formats(order: DateOrder) -> list[str]:
    day_month = ("%m", "%d") if order == "mdy" else ("%d", "%m")
    formats = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y/%m/%d %H:%M:%S"]
    for sep in _SEPARATORS:
        date_part = sep.join((*day_month, "%Y"))
        formats.append(date_part)
        formats += [f"{date_part} {t}" for t in _TIME_FORMATS]
    return formats


def parse_expiration(text: str, order: DateOrder = "dmy") -> datetime | None:
    """Fecha de expiración que imprime el `.exe` -> `datetime` sin zona, o
    `None` si no se reconoce ningún formato. `order` es el orden de día/mes
    cuando es ambiguo (los dos números ≤ 12); si uno es mayor que 12 se
    resuelve solo. No se asume zona horaria."""
    raw = text.strip()
    if not raw:
        return None
    for fmt in _date_formats(order):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    # el orden indicado no sirve (p. ej. mes 24): probar el contrario
    other: DateOrder = "dmy" if order == "mdy" else "mdy"
    for fmt in _date_formats(other):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


_FIELDS = {
    "Name: ": "name",
    "UserType Description: ": "description",
    "Licensed Users: ": "licensed",
    "Existing Users: ": "existing",
    "Currently Logged On Users: ": "logged_on",
}
_EXPIRATION_PREFIX = "License Expiration Date: "


def parse_get_license_output(stdout: str, order: DateOrder = "dmy") -> VaultLicense:
    """Lo que imprime `VaultOperationsTester.exe ... GetLicense` -> `VaultLicense`.
    Un tipo nuevo empieza en `UserType Description:` (la primera línea de cada
    tipo en la salida real); `Name:` y los números se asignan al tipo actual. Las
    líneas que no se reconocen (`ID:`, `Licensed Concurrent Users:`, la versión,
    etc.) se ignoran. Lanza `LicenseParseError` si no hay ningún tipo ni fecha
    (salida de error o vacía)."""
    result = VaultLicense()
    current: UserTypeLicense | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith(_EXPIRATION_PREFIX):
            result.expiration_raw = line.removeprefix(_EXPIRATION_PREFIX).strip() or None
            continue
        for prefix, attr in _FIELDS.items():
            if not line.startswith(prefix):
                continue
            value = line.removeprefix(prefix).strip()
            if current is None or attr == "description":
                current = UserTypeLicense()
                result.types.append(current)
            setattr(current, attr, value if attr in ("name", "description") else _to_int(value))
            break
    if not result.types and result.expiration_raw is None:
        raise LicenseParseError("la salida no contiene tipos de licencia ni fecha de expiración")
    if result.expiration_raw:
        result.expiration = parse_expiration(result.expiration_raw, order)
    return result
