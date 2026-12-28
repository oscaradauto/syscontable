
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    String,
    text
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base


class Empresa(Base):

    __tablename__ = "empresas"

    __table_args__ = (
        CheckConstraint(
            "ruc REGEXP '^[0-9]{11}$'",
            name="chk_empresas_ruc"
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    ruc: Mapped[str] = mapped_column(
        String(11),
        nullable=False,
        unique=True
    )

    razon_social: Mapped[str] = mapped_column(
        String(200),
        nullable=False
    )

    nombre_comercial: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True
    )

    direccion: Mapped[str | None] = mapped_column(
        String(250),
        nullable=True
    )

    email: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True
    )

    telefono: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )

    activo: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1")
    )

    fecha_creacion: Mapped[DateTime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP")
    )

    fecha_actualizacion: Mapped[DateTime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text(
            "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
        )
    )
