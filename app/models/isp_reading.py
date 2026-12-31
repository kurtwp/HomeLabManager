"""IspReading model — hourly ISP metrics, kept after UniFi drops them."""

from datetime import datetime

from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


class IspReading(Base):
    """One hour of one internet connection."""

    __tablename__ = "isp_readings"

    host_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    wan: Mapped[str] = mapped_column(String(20), primary_key=True)  # "wan", "wan2"
    time: Mapped[datetime] = mapped_column(DateTime, primary_key=True, index=True)  # start of the hour, UTC
    isp: Mapped[str] = mapped_column(String(255), nullable=False)
    latency: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_latency: Mapped[float | None] = mapped_column(Float, nullable=True)
    loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    downtime: Mapped[float | None] = mapped_column(Float, nullable=True)
    uptime: Mapped[float | None] = mapped_column(Float, nullable=True)
    download_kbps: Mapped[float | None] = mapped_column(Float, nullable=True)
    upload_kbps: Mapped[float | None] = mapped_column(Float, nullable=True)
