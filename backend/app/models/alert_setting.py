from datetime import datetime

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AlertSetting(Base):
    """Valor configurado desde la UI para un ajuste del motor de alertas
    (docs/specs/alertas-pagina.md, corte 3). Si existe una fila para la
    clave, pisa el valor de `Settings` (variable de entorno); si no, rige el
    de `Settings`. Solo ajustes no secretos: el webhook de Teams y el SMTP
    siguen por entorno/secret store."""

    __tablename__ = "alert_settings"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[object] = mapped_column(JSON)
    updated_by: Mapped[str] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
