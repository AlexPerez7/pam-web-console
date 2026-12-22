from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AlertSilence(Base):
    """Silencio de alertas (docs/specs/alertas-reconocer-silenciar.md): mientras
    esté vigente (`until` en el futuro y sin cancelar), las alertas que coinciden
    con (`rule`, `tenant_id`, `target`) se siguen evaluando, auditando y
    mostrando en /alerts, pero no mandan nada a Teams. `target` NULL = todas las
    de esa regla en ese tenant. Tabla propia (y no una columna de `AlertState`)
    para que el silencio sobreviva a que la alerta se resuelva y se reabra."""

    __tablename__ = "alert_silences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule: Mapped[str] = mapped_column(String(60), index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reason: Mapped[str] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
