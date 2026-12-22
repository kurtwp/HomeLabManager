"""How things were connected at the last UniFi check."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


class TopologyNode(Base):
    __tablename__ = "topology_nodes"

    mac_address: Mapped[str] = mapped_column(String(17), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # gateway, switch, ap, client
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    parent_mac: Mapped[str | None] = mapped_column(String(17), nullable=True)
    parent_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    link: Mapped[str | None] = mapped_column(String(10), nullable=True)  # wired, wireless
    port_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    online: Mapped[bool] = mapped_column(Boolean, default=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
