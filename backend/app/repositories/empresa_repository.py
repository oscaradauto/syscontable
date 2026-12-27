
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.empresa import Empresa


class EmpresaRepository:
    """
    Gestiona el acceso a datos de la entidad Empresa.
    """

    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, empresa_id: int) -> Empresa | None:
        """Busca una empresa por su identificador."""

        return self.db.get(Empresa, empresa_id)

    def get_by_ruc(self, ruc: str) -> Empresa | None:
        """Busca una empresa por su RUC."""

        statement = select(Empresa).where(
            Empresa.ruc == ruc
        )

        return self.db.scalar(statement)

    def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
        activo: bool | None = None
    ) -> list[Empresa]:
        """Obtiene empresas con paginación y filtro opcional por estado."""

        statement = (
            select(Empresa)
            .order_by(Empresa.id)
            .offset(skip)
            .limit(limit)
        )

        if activo is not None:
            statement = statement.where(
                Empresa.activo == activo
            )

        return list(self.db.scalars(statement).all())

    def create(self, empresa: Empresa) -> Empresa:
        """Registra una nueva empresa."""

        self.db.add(empresa)
        self.db.flush()
        self.db.refresh(empresa)

        return empresa

    def update(self, empresa: Empresa) -> Empresa:
        """Actualiza una empresa existente."""

        self.db.flush()
        self.db.refresh(empresa)

        return empresa

    def delete(self, empresa: Empresa) -> None:
        """Elimina una empresa."""

        self.db.delete(empresa)
        self.db.flush()
