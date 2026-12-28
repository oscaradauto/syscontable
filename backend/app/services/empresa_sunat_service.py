from sqlalchemy.orm import Session

from backend.app.core.secret_encryption import encrypt_secret
from backend.app.models.empresa import Empresa
from backend.app.models.empresa_sunat import EmpresaSunat
from backend.app.repositories.empresa_sunat_repository import (
    EmpresaSunatRepository,
)


class EmpresaSunatService:
    """Reglas de negocio para la configuración SUNAT de cada empresa."""

    def __init__(self, db: Session):
        self.db = db
        self.repository = EmpresaSunatRepository(db)

    def obtener(self, empresa_id: int) -> EmpresaSunat:
        empresa = self.db.get(Empresa, empresa_id)
        if empresa is None:
            raise LookupError("No se encontró la empresa solicitada.")

        config = self.repository.get_by_empresa_id(empresa_id)
        if config is None:
            raise LookupError(
                "La empresa todavía no tiene una configuración SUNAT."
            )
        return config

    def guardar(
        self,
        empresa_id: int,
        client_id: str,
        usuario_sol: str | None,
        clave_sol: str | None,
        client_secret: str | None,
        ambiente: str,
    ) -> EmpresaSunat:
        empresa = self.db.get(Empresa, empresa_id)
        if empresa is None:
            raise LookupError("No se encontró la empresa solicitada.")
        if not empresa.activo:
            raise ValueError(
                "No se puede configurar SUNAT para una empresa inactiva."
            )

        config = self.repository.get_by_empresa_id(empresa_id)
        is_new = config is None
        if is_new:
            missing = [
                name for name, value in (
                    ("Usuario SOL", usuario_sol),
                    ("Clave SOL", clave_sol),
                    ("Client Secret", client_secret),
                ) if not value or not value.strip()
            ]
            if missing:
                raise ValueError(
                    "Para crear la configuración debes completar: "
                    + ", ".join(missing)
                    + "."
                )
            config = EmpresaSunat(empresa_id=empresa_id)

        config.client_id = client_id.strip()
        if usuario_sol and usuario_sol.strip():
            config.usuario_sol_cifrado = encrypt_secret(usuario_sol)
        if clave_sol and clave_sol.strip():
            config.clave_sol_cifrada = encrypt_secret(clave_sol)
        if client_secret and client_secret.strip():
            config.client_secret_cifrado = encrypt_secret(client_secret)
        config.ambiente = ambiente
        config.activo = True

        try:
            self.repository.save(config)
            self.db.commit()
            self.db.refresh(config)
            return config
        except Exception:
            self.db.rollback()
            raise
