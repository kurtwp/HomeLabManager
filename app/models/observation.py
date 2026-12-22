"""What checks found on the network, kept apart from the records you wrote."""

from datetime import datetime

from sqlalchemy import DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


class Observation(Base):
    """The last thing one kind of check saw at an address."""

    __tablename__ = "observations"
    __table_args__ = (UniqueConstraint("address", "source"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    address: Mapped[str] = mapped_column(String(45), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # scan, unifi
    mac_address: Mapped[str | None] = mapped_column(String(17), nullable=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class DriftIgnore(Base):
    """A difference the user chose to leave alone, until it changes."""

    __tablename__ = "drift_ignores"
    __table_args__ = (UniqueConstraint("address", "kind", "value"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    address: Mapped[str] = mapped_column(String(45), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False, default="")
