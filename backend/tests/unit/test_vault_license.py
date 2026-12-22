"""vault_license -- parseo de la salida de `VaultOperationsTester.exe GetLicense`
(salida de ejemplo) y contraseña temporal."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.core.vault_license import (
    LicenseParseError,
    generate_temp_password,
    parse_expiration,
    parse_get_license_output,
)

# Salida de ejemplo del .exe (datos ficticios). Ojo con el orden: cada tipo empieza en `UserType Description:` y
# `Name:` llega a la mitad. La fecha 1963 es la de una licencia de lab sin fecha.
STDOUT = (
    "Version info: 14.4.0.1, Version Date: 10-10-2024 15:39:46\r\n"
    "Read vault user name and password from command line arguments\r\n"
    "Read vault IP from command line arguments\r\n\r\n"
    "Connecting to the vault...\r\nConnected to the vault\r\n\r\n"
    "Starting get License by user names EPVUser,CPM,PSM\r\n"
    "License Expiration Date: 24-11-1963 14:31:44\r\n"
    "UserType Description: Enterprise Password Vault End User\r\n"
    "ID: 34\r\nLicensed Users: 500\r\nName: EPVUser\r\nExisting Users: 11\r\n"
    "Licensed Concurrent Users: -1\r\nCurrently Logged On Users: 1\r\n\r\n"
    "UserType Description: Central Policy Manager\r\n"
    "ID: 31\r\nLicensed Users: 20\r\nName: CPM\r\nExisting Users: 1\r\n"
    "Licensed Concurrent Users: -1\r\nCurrently Logged On Users: 0\r\n\r\n"
    "UserType Description: Privileged Session Manager\r\n"
    "ID: 36\r\nLicensed Users: 50\r\nName: PSM\r\nExisting Users: 6\r\n"
    "Licensed Concurrent Users: -1\r\nCurrently Logged On Users: 2\r\n\r\n"
    "Logout from vault\r\n"
)

FORBIDDEN = set('\\/:*?"<> |\t\r\n\x1f')


def test_parsea_los_tipos_con_sus_numeros():
    lic = parse_get_license_output(STDOUT)
    assert [t.name for t in lic.types] == ["EPVUser", "CPM", "PSM"]
    epv, cpm, psm = lic.types
    assert epv.description == "Enterprise Password Vault End User"
    assert (epv.licensed, epv.existing, epv.logged_on) == (500, 11, 1)
    assert (cpm.licensed, cpm.existing, cpm.logged_on) == (20, 1, 0)
    assert (psm.licensed, psm.existing, psm.logged_on) == (50, 6, 2)


def test_los_licenciados_no_se_pegan_al_tipo_anterior():
    # `Licensed Users` llega ANTES de `Name`: no puede caer en el tipo previo
    lic = parse_get_license_output(STDOUT)
    assert {t.name: t.licensed for t in lic.types} == {"EPVUser": 500, "CPM": 20, "PSM": 50}


def test_un_tipo_sin_descripcion_se_crea_con_su_name():
    lic = parse_get_license_output("Name: EPVUser\nLicensed Users: 5\nExisting Users: 2\n")
    assert [(t.name, t.licensed, t.existing) for t in lic.types] == [("EPVUser", 5, 2)]


def test_parsea_la_fecha_de_expiracion():
    lic = parse_get_license_output(STDOUT)
    assert lic.expiration_raw == "24-11-1963 14:31:44"
    assert lic.expiration == datetime(1963, 11, 24, 14, 31, 44)


def test_fecha_ambigua_se_lee_dia_mes_por_defecto():
    # el .exe de HELPER01 imprime dd-MM-yyyy: 04-01-2027 es 4 de enero
    assert parse_expiration("04-01-2027 18:00:00") == datetime(2027, 1, 4, 18, 0, 0)


def test_salida_vacia_o_de_error_lanza():
    with pytest.raises(LicenseParseError):
        parse_get_license_output("")
    with pytest.raises(LicenseParseError):
        parse_get_license_output("Extra details: Authentication failed")


def test_numero_ilegible_queda_none_sin_romper():
    lic = parse_get_license_output("Name: X\nLicensed Users: abc\nExisting Users: 3\n")
    assert lic.types[0].licensed is None
    assert lic.types[0].existing == 3
    assert lic.expiration is None


def test_fecha_globex_es_ambigua_y_el_orden_decide():
    # `04/01/2027 18:00:00` (captura de Globex): 1 de abril o 4 de enero
    assert parse_expiration("04/01/2027 18:00:00", "mdy") == datetime(2027, 4, 1, 18, 0, 0)
    assert parse_expiration("04/01/2027 18:00:00", "dmy") == datetime(2027, 1, 4, 18, 0, 0)


def test_si_el_orden_no_sirve_prueba_el_contrario():
    # mes 24 es imposible: tiene que ser día/mes aunque se pida mdy
    assert parse_expiration("24/11/2027 10:00:00", "mdy") == datetime(2027, 11, 24, 10, 0, 0)
    assert parse_expiration("11/24/2027 10:00:00", "dmy") == datetime(2027, 11, 24, 10, 0, 0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("11/24/2027 6:30:15 PM", datetime(2027, 11, 24, 18, 30, 15)),
        ("2027-11-24 18:30:15", datetime(2027, 11, 24, 18, 30, 15)),
        ("24.11.2027 18:30:15", datetime(2027, 11, 24, 18, 30, 15)),
        ("24-11-2027", datetime(2027, 11, 24)),
    ],
)
def test_otros_formatos_de_cultura(text, expected):
    assert parse_expiration(text, "mdy") == expected


def test_fecha_irreconocible_o_vacia_es_none():
    assert parse_expiration("no es una fecha") is None
    assert parse_expiration("   ") is None


def test_contrasena_temporal_cumple_lo_que_identity_y_el_exe_aceptan():
    for _ in range(200):
        pw = generate_temp_password()
        assert len(pw) == 24
        assert not (set(pw) & FORBIDDEN)
        assert any(c.islower() for c in pw)
        assert any(c.isupper() for c in pw)
        assert any(c.isdigit() for c in pw)
        assert any(c in "$-_!#%" for c in pw)


def test_contrasena_temporal_no_se_repite_y_rechaza_longitud_corta():
    assert len({generate_temp_password() for _ in range(50)}) == 50
    with pytest.raises(ValueError):
        generate_temp_password(8)
