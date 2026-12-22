"""A network's scheduled scan, kept so it survives a restart."""

from sqlalchemy import ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


class ScanSchedule(Base):
    __tablename__ = "scan_schedules"

    network_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("networks.id", ondelete="CASCADE"), primary_key=True)
    interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
