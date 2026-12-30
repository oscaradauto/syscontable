"""Credenciales de consulta integrada CPE, independientes de SIRE/GRE."""
from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base


class EmpresaSunatCpe(Base):
    __tablename__ = "empresa_sunat_cpe_config"

    empresa_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("empresas.id", ondelete="CASCADE"),
        primary_key=True, autoincrement=False,
    )
    client_id: Mapped[str] = mapped_column(String(36), nullable=False)
    client_secret_cifrado: Mapped[str] = mapped_column(String(2000), nullable=False)
