
from sqlalchemy.orm import Session

from backend.app.models.empresa import Empresa
from backend.app.repositories.empresa_repository import EmpresaRepository


class EmpresaService:
    """
    Contiene las reglas de negocio para administrar empresas.
    """

    def __init__(self, db: Session):
        self.db = db
        self.repository = EmpresaRepository(db)

    @staticmethod
    def _validar_datos(
        ruc: str,
        razon_social: str
    ) -> tuple[str, str]:
        """Valida los datos obligatorios de una empresa."""

        ruc = ruc.strip()
        razon_social = razon_social.strip()

        if not ruc.isdigit() or len(ruc) != 11:
            raise ValueError("El RUC debe contener exactamente 11 dígitos.")

        if not razon_social:
            raise ValueError("La razón social es obligatoria.")

        return ruc, razon_social

    @staticmethod
    def _limpiar_opcional(valor: str | None) -> str | None:
        if valor is None:
            return None

        valor = valor.strip()
        return valor or None

    def get_by_id(self, empresa_id: int) -> Empresa:
        empresa = self.repository.get_by_id(empresa_id)

        if empresa is None:
            raise LookupError("No se encontró la empresa solicitada.")

        return empresa

    def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
        activo: bool | None = None
    ) -> list[Empresa]:

        if skip < 0:
            raise ValueError("El desplazamiento no puede ser negativo.")

        if limit < 1 or limit > 500:
            raise ValueError("El límite debe estar entre 1 y 500.")

        return self.repository.get_all(
            skip=skip,
            limit=limit,
            activo=activo
        )

    def create(
        self,
        ruc: str,
        razon_social: str,
        nombre_comercial: str | None = None,
        direccion: str | None = None,
        email: str | None = None,
        telefono: str | None = None
    ) -> Empresa:

        ruc, razon_social = self._validar_datos(ruc, razon_social)

        if self.repository.get_by_ruc(ruc):
            raise ValueError("Ya existe una empresa registrada con ese RUC.")

        empresa = Empresa(
            ruc=ruc,
            razon_social=razon_social,
            nombre_comercial=self._limpiar_opcional(nombre_comercial),
            direccion=self._limpiar_opcional(direccion),
            email=self._limpiar_opcional(email),
            telefono=self._limpiar_opcional(telefono),
            activo=True
        )

        try:
            empresa = self.repository.create(empresa)
            self.db.commit()
            self.db.refresh(empresa)
            return empresa

        except Exception:
            self.db.rollback()
            raise

    def update(
        self,
        empresa_id: int,
        ruc: str,
        razon_social: str,
        nombre_comercial: str | None = None,
        direccion: str | None = None,
        email: str | None = None,
        telefono: str | None = None
    ) -> Empresa:

        empresa = self.get_by_id(empresa_id)
        ruc, razon_social = self._validar_datos(ruc, razon_social)

        existente = self.repository.get_by_ruc(ruc)

        if existente and existente.id != empresa_id:
            raise ValueError("El RUC ya está registrado en otra empresa.")

        empresa.ruc = ruc
        empresa.razon_social = razon_social
        empresa.nombre_comercial = self._limpiar_opcional(nombre_comercial)
        empresa.direccion = self._limpiar_opcional(direccion)
        empresa.email = self._limpiar_opcional(email)
        empresa.telefono = self._limpiar_opcional(telefono)

        try:
            self.repository.update(empresa)
            self.db.commit()
            self.db.refresh(empresa)
            return empresa

        except Exception:
            self.db.rollback()
            raise

    def deactivate(self, empresa_id: int) -> Empresa:
        """Desactiva una empresa sin eliminar su historial."""

        empresa = self.get_by_id(empresa_id)

        try:
            empresa.activo = False
            self.repository.update(empresa)
            self.db.commit()
            self.db.refresh(empresa)
            return empresa

        except Exception:
            self.db.rollback()
            raise


    def activate(self, empresa_id: int) -> Empresa:
        """Activa una empresa previamente desactivada."""

        empresa = self.get_by_id(empresa_id)

        try:
            empresa.activo = True
            self.repository.update(empresa)
            self.db.commit()
            self.db.refresh(empresa)
            return empresa

        except Exception:
            self.db.rollback()
            raise
