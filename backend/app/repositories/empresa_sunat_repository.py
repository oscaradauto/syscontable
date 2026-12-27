from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.empresa_sunat import EmpresaSunat


class EmpresaSunatRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_empresa_id(self, empresa_id: int) -> EmpresaSunat | None:
        statement = select(EmpresaSunat).where(
            EmpresaSunat.empresa_id == empresa_id
        )
        return self.db.scalar(statement)

    def save(self, config: EmpresaSunat) -> EmpresaSunat:
        self.db.add(config)
        self.db.flush()
        return config

    def delete(self, config: EmpresaSunat) -> None:
        self.db.delete(config)
