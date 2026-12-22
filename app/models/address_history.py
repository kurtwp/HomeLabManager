"""What has been seen at an address over time, and the services found on it."""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


class AddressSighting(Base):
    """One device seen at an address on one day."""

    __tablename__ = "address_sightings"
    __table_args__ = (UniqueConstraint("address", "day", "mac_address"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    address: Mapped[str] = mapped_column(String(45), nullable=False, index=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)   # the server's local day
    mac_address: Mapped[str] = mapped_column(String(17), nullable=False, default="")
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AddressService(Base):
    """A TCP port found open on an address, with the name you gave it."""

    __tablename__ = "address_services"
    __table_args__ = (UniqueConstraint("address", "port"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    address: Mapped[str] = mapped_column(String(45), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
