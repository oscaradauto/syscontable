from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base


class EmpresaSunat(Base):
    """Credenciales y configuración SUNAT asociadas a una empresa."""

    __tablename__ = "empresa_sunat_config"
    __table_args__ = (
        UniqueConstraint("empresa_id", name="uq_empresa_sunat_empresa"),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    empresa_id: Mapped[int] = mapped_column(
        ForeignKey("empresas.id", ondelete="CASCADE"),
        nullable=False,
    )
    client_id: Mapped[str] = mapped_column(String(100), nullable=False)
    usuario_sol_cifrado: Mapped[str] = mapped_column(
        String(1000), nullable=False
    )
    clave_sol_cifrada: Mapped[str] = mapped_column(
        String(2000), nullable=False
    )
    client_secret_cifrado: Mapped[str] = mapped_column(
        String(2000), nullable=False
    )
    ambiente: Mapped[str] = mapped_column(
        String(20), nullable=False, default="produccion",
        server_default=text("'produccion'")
    )
    activo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    fecha_creacion: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    fecha_actualizacion: Mapped[datetime] = mapped_column(
        DateTime, nullable=False,
        server_default=text(
            "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
        )
    )

    @property
    def credenciales_configuradas(self) -> bool:
        """Indica si existe un Client Secret cifrado en la base de datos."""
        return all(
            value and value.strip()
            for value in (
                self.usuario_sol_cifrado,
                self.clave_sol_cifrada,
                self.client_secret_cifrado,
            )
        )
