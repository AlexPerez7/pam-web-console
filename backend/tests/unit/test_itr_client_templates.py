"""Override de layout de ITR por cliente: `app/itr/clientes/<tenant_id>/templates/`
pisa sólo los .j2 que necesita; el resto cae en la plantilla base. Alcance
chico a propósito: el reporte de un tenant tiene que salir igual de completo
que el de cualquier otro (para ocultar una pestaña existe `excluded_tabs`)."""

from __future__ import annotations

from app.itr import report_builder


def test_tenant_sin_override_no_tiene_carpeta():
    assert report_builder.client_templates_dir_for("globex") is None
    assert report_builder.client_templates_dir_for("initech") is None
    assert report_builder.client_templates_dir_for("tenant-que-no-existe") is None


def test_acme_solo_pisa_el_header():
    env = report_builder._make_jinja_env(report_builder.client_templates_dir_for("acme"))

    header_tpl = env.get_template("partials/_header.html.j2")
    assert "clientes" in header_tpl.filename.replace("\\", "/")
    assert "acme" in header_tpl.filename.replace("\\", "/")

    # sin override propio -> cae en la base, como cualquier tenant sin layout
    report_tpl = env.get_template("report.html.j2")
    assert "clientes" not in report_tpl.filename.replace("\\", "/")


def test_sin_override_todo_cae_en_la_base():
    env = report_builder._make_jinja_env(report_builder.client_templates_dir_for("globex"))
    report_tpl = env.get_template("report.html.j2")
    assert "clientes" not in report_tpl.filename.replace("\\", "/")


def test_umbrella_agrega_tabla_de_detalle_sin_tocar_la_base():
    tdir = report_builder.client_templates_dir_for("umbrella")
    assert report_builder.client_has_template(tdir, "partials/_accounts_extra.html.j2")
    assert not report_builder.client_has_template(
        report_builder.client_templates_dir_for("globex"), "partials/_accounts_extra.html.j2"
    )
    # la pestaña accounts sigue siendo la base: el override sólo suma el parcial
    env = report_builder._make_jinja_env(tdir)
    tab = env.get_template("partials/_tab_accounts.html.j2")
    assert "clientes" not in tab.filename.replace("\\", "/")


def test_analyze_accounts_detail_una_fila_por_miembro_y_maquina():
    from app.itr import analysis

    accounts = [
        {
            "id": "1",
            "name": "Security Appliance-FW-adm",
            "userName": "adm",
            "address": "FW",
            "platformId": "PLAT",
            "safeName": "S1",
            "createdTime": 1700000000,
            "platformAccountProperties": {"Port": "1433", "Database": "ventas"},
            "remoteMachinesAccess": {
                "remoteMachines": "10.0.0.1;10.0.0.2",
                "accessRestrictedToRemoteMachines": True,
            },
        },
        {
            "id": "2",
            "name": "b",
            "userName": "b",
            "address": "H",
            "platformId": "PLAT",
            "safeName": "S2",
        },
    ]
    platforms = [{"general": {"id": "PLAT", "systemType": "Security Appliance"}}]
    members = [
        {"safeName": "S1", "memberName": "bob@x.example", "memberType": "User"},
        {"safeName": "S1", "memberName": "Grp", "memberType": "Group"},
    ]
    rows = analysis.analyze_accounts_detail(accounts, platforms, members)
    assert len(rows) == 2 * 2 + 1  # cuenta 1: 2 miembros x 2 máquinas; cuenta 2: sin miembros
    first = rows[-1]  # ordenado por nombre de cuenta: "b" primero
    assert first["device_type"] == "Security Appliance"
    assert first["origin"] == "RemoteMachines"
    assert first["access_restricted"] == "VERDADERO"
    assert first["database"] == "ventas"
    last = rows[0]
    assert (last["member_name"], last["origin"], last["remote_machine_part"]) == (
        "",
        "Address",
        "H",
    )
    assert last["access_restricted"] == "FALSO"
    assert last["database"] == ""
