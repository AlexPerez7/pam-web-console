from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, LargeBinary, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ItrReportRun(Base):
    """
    Un ITR generado (programado o manual) con su HTML guardado, comprimido
    con gzip (docs/specs/done/itr-programado.md). `html_gz` es `deferred`: los
    listados no cargan los bytes. `tenant_id` no es FK a propósito, igual
    que `OdooReportRun.client_id`: el historial sobrevive a que se elimine el
    tenant. Las corridas `error` no guardan HTML.

    El índice único parcial impide dos informes `ok` programados del mismo
    tenant y mes (reintentos concurrentes del job).
    """

    __tablename__ = "itr_report_runs"
    __table_args__ = (
        Index("ix_itr_report_runs_tenant_created", "tenant_id", "created_at"),
        Index(
            "uq_itr_report_runs_scheduled_ok",
            "tenant_id",
            "period",
            unique=True,
            postgresql_where=text("status = 'ok' AND trigger = 'scheduled'"),
            sqlite_where=text("status = 'ok' AND trigger = 'scheduled'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    period: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    status: Mapped[str] = mapped_column(String(10))  # ok | error
    trigger: Mapped[str] = mapped_column(String(10))  # scheduled | manual
    html_gz: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # operador que lo pidió (informes manuales); nulo en los programados
    requested_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class ItrSchedule(Base):
    """Configuración del ITR mensual: una sola fila (`id = 1`)."""

    __tablename__ = "itr_schedule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    day_of_month: Mapped[int] = mapped_column(Integer, default=2)  # 1-5
    updated_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
