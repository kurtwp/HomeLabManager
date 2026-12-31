"""IspAlert model — an internet problem and which messages about it were delivered."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


class IspAlert(Base):
    __tablename__ = "isp_alerts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    host_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    wan: Mapped[str] = mapped_column(String(20), nullable=False)  # empty for a quiet console
    isp: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # down, loss or quiet
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)  # UTC
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    downtime: Mapped[float | None] = mapped_column(Float, nullable=True)  # seconds
    loss: Mapped[float | None] = mapped_column(Float, nullable=True)  # percent, the worst reading
    start_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    end_sent: Mapped[bool] = mapped_column(Boolean, default=False)
