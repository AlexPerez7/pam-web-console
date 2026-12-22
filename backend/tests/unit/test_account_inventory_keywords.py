from app.reports.account_inventory import filter_by_keywords


def _rows():
    return [
        {"safeName": "PROD-Windows", "platformId": "WinServerLocal"},
        {"safeName": "PROD-Windows", "platformId": "WinDomain"},
        {"safeName": "QA-Unix", "platformId": "UnixSSH"},
        {"safeName": "QA-Unix", "platformId": "LocalWin"},
    ]


def test_plataforma_por_palabras_clave_en_orden():
    out = filter_by_keywords(_rows(), platform="win-loc")
    assert [r["platformId"] for r in out] == ["WinServerLocal"]


def test_alternativas_con_coma_y_sin_mayusculas():
    out = filter_by_keywords(_rows(), platform="WIN-LOC, unix")
    assert [r["platformId"] for r in out] == ["WinServerLocal", "UnixSSH"]


def test_safe_y_plataforma_se_combinan():
    out = filter_by_keywords(_rows(), safe="prod", platform="domain")
    assert [r["platformId"] for r in out] == ["WinDomain"]


def test_sin_filtros_devuelve_todo():
    assert len(filter_by_keywords(_rows())) == 4


def _accs():
    dom = {"remoteMachines": "srv01", "accessRestrictedToRemoteMachines": True}
    return [
        {"id": "1", "platformId": "TIV-WIN-LOC-CL"},
        {"id": "2", "platformId": "TIV-WIN-DOM", "remoteMachinesAccess": dom},
        {"id": "3", "platformId": "PRD-OPS-SOLARWINDS"},
        {"id": "4", "platformId": "PRD-OPS-WND-OPS-HI-CL", "remoteMachinesAccess": dom},
        {"id": "5", "platformId": "UnixSSH", "remoteMachinesAccess": dom},
    ]


def test_tipo_windows_local_y_dominio():
    from app.reports.account_inventory import compute_account_inventory

    rows = compute_account_inventory(_accs())
    assert {r["id"]: r["windowsKind"] for r in rows} == {
        "1": "Local",
        "2": "Dominio",
        "3": None,
        "4": "Dominio",
        "5": None,
    }
    assert [r["id"] for r in filter_by_keywords(rows, windows="Locales")] == ["1"]
    assert [r["id"] for r in filter_by_keywords(rows, windows="De dominio")] == ["2", "4"]
