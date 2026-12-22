"""Regla `tls_cert_expiring`: certificado TLS de PAM Web Console por vencer a 60/30/15 días y vencido."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.alerts import (
    RULE_TLS_CERT_EXPIRING,
    SEVERITY_CRITICAL,
    SEVERITY_WARNING,
    severity_of,
    tls_cert_expiring_problems,
    worsened,
)

NOW = datetime(2028, 11, 1, 12, 0, tzinfo=UTC)


def _problems(days: float | None):
    exp = None if days is None else NOW + timedelta(days=days)
    return tls_cert_expiring_problems(exp, NOW)


def test_lejos_del_vencimiento_no_hay_problema():
    assert _problems(61) == []
    assert _problems(800) == []


def test_sin_fecha_no_hay_problema():
    assert _problems(None) == []


def test_a_60_y_30_dias_es_aviso():
    (p,) = _problems(59.5)
    assert p.rule == RULE_TLS_CERT_EXPIRING and p.tenant_id is None
    assert p.detail["stage"] == 60 and p.severity == SEVERITY_WARNING
    assert "vence en 59 días" in p.summary
    (p,) = _problems(29)
    assert p.detail["stage"] == 30 and p.severity == SEVERITY_WARNING


def test_a_15_dias_y_vencido_es_critico():
    (p,) = _problems(14.2)
    assert p.detail["stage"] == 15 and p.severity == SEVERITY_CRITICAL
    (p,) = _problems(-3)
    assert p.detail["stage"] == 0 and p.severity == SEVERITY_CRITICAL
    assert "venció" in p.summary


def test_cruzar_de_etapa_empeora():
    assert worsened({"stage": 60}, {"stage": 30}) is True
    assert worsened({"stage": 15}, {"stage": 15}) is False


def test_severidad_por_etapa():
    assert severity_of(RULE_TLS_CERT_EXPIRING, "x", {"stage": 60}) == SEVERITY_WARNING
    assert severity_of(RULE_TLS_CERT_EXPIRING, "x", {"stage": 15}) == SEVERITY_CRITICAL


def test_lee_el_vencimiento_de_un_pem(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    from app.jobs.alerts import _cert_not_after

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "pam.test")])
    vence = datetime(2029, 1, 2, 15, 31, 20, tzinfo=UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(datetime(2026, 10, 2, tzinfo=UTC))
        .not_valid_after(vence)
        .sign(key, hashes.SHA256())
    )
    pem = tmp_path / "fullchain.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    assert _cert_not_after(str(pem)) == vence
    assert _cert_not_after(str(tmp_path / "no-existe.pem")) is None
