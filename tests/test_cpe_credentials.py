"""Aislamiento de credenciales por empresa y servicio; SQLite y SUNAT simulado."""
import unittest
from unittest.mock import Mock, patch

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, DefaultClause, MetaData, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.secret_encryption import decrypt_secret, encrypt_secret
from backend.app.main import app
from backend.app.models.empresa import Empresa
from backend.app.models.empresa_sunat import EmpresaSunat
from backend.app.models.empresa_sunat_cpe import EmpresaSunatCpe
from backend.app.services.sunat_oauth_service import SunatOAuthService
from tests.local_api_client import LocalTestClient

SIRE_ID = "00000000-0000-4000-8000-000000000001"
CPE_ID = "00000000-0000-4000-8000-000000000002"
CPE_ID_B = "00000000-0000-4000-8000-000000000003"
CPE_SECRET = "cpe-secret-ficticio-a"
DOCUMENTO = {"numRuc": "20987654321", "codComp": "01", "numeroSerie": "F001",
             "numero": 123, "fechaEmision": "15/12/2026", "monto": "118.00"}


class CpeCredentialsTests(unittest.TestCase):
    def setUp(self):
        key = patch.object(settings, "SECRET_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
        key.start()
        self.addCleanup(key.stop)
        self.engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        metadata = MetaData()
        for model in (Empresa, EmpresaSunat, EmpresaSunatCpe):
            table = model.__table__.to_metadata(metadata)
            if "fecha_actualizacion" in table.c:
                table.c.fecha_actualizacion.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
        metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add_all([
                Empresa(id=7, ruc="20123456789", razon_social="EMPRESA A", activo=True),
                Empresa(id=8, ruc="20111111111", razon_social="EMPRESA B", activo=True),
                Empresa(id=9, ruc="20122222222", razon_social="INACTIVA", activo=False),
            ])
            db.add(EmpresaSunat(empresa_id=7, client_id=SIRE_ID,
                                usuario_sol_cifrado=encrypt_secret("usuario-ficticio"),
                                clave_sol_cifrada=encrypt_secret("clave-sol-ficticia"),
                                client_secret_cifrado=encrypt_secret("secreto-sire-ficticio"),
                                ambiente="produccion", activo=True))
            db.commit()
            row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
            self.original_sire = (row.client_id, row.client_secret_cifrado,
                                  row.usuario_sol_cifrado, row.clave_sol_cifrada)

        def session():
            with Session(self.engine) as db:
                yield db
        app.dependency_overrides[get_db] = session
        self.addCleanup(app.dependency_overrides.pop, get_db, None)
        self.client = LocalTestClient(app)
        self.addCleanup(self.client.close)
        post_patch = patch("backend.app.services.sunat_oauth_service.requests.post")
        self.post = post_patch.start()
        self.addCleanup(post_patch.stop)
        self.post.return_value = Mock(status_code=200)
        self.post.return_value.json.return_value = {
            "access_token": "token-cpe-ficticio", "expires_in": 3600, "token_type": "Bearer"}
        request_patch = patch("backend.app.services.sunat_api_service.requests.request")
        self.request = request_patch.start()
        self.addCleanup(request_patch.stop)
        self.request.return_value = Mock(status_code=200)
        self.request.return_value.json.return_value = {
            "success": True, "data": {"estadoCp": "1", "estadoRuc": "00", "condDomiRuc": "00"}}
        for empresa in (7, 8, 9):
            SunatOAuthService.invalidar_tokens_empresa(empresa)
            self.addCleanup(SunatOAuthService.invalidar_tokens_empresa, empresa)

    def path(self, empresa=7):
        return f"/api/v1/empresas/{empresa}/sunat/consulta-cpe"

    def guardar(self, empresa=7, client_id=CPE_ID, secret=CPE_SECRET):
        return self.client.put(self.path(empresa)+"/configuracion",
                               json={"client_id": client_id, "client_secret": secret})

    def assert_sire_intacto(self):
        with Session(self.engine) as db:
            row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
            self.assertEqual((row.client_id, row.client_secret_cifrado,
                              row.usuario_sol_cifrado, row.clave_sol_cifrada), self.original_sire)

    def test_no_reutiliza_credenciales_sire_si_no_existe_configuracion_cpe(self):
        response = self.client.get(self.path()+"/configuracion")
        self.assertEqual(response.json(), {"configurada": False, "client_id": None})
        response = self.client.post(self.path(), json=DOCUMENTO)
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("Configura primero", response.text)
        self.post.assert_not_called()
        self.request.assert_not_called()
        self.assert_sire_intacto()

    def test_configura_cifra_y_consulta_con_cliente_independiente(self):
        response = self.guardar()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"configurada": True, "client_id": CPE_ID})
        self.assertNotIn(CPE_SECRET, response.text)
        self.assertNotIn("token-cpe-ficticio", response.text)
        self.assertEqual(self.post.call_args.args[0], (
            f"https://api-seguridad.sunat.gob.pe/v1/clientesextranet/{CPE_ID}/oauth2/token/"))
        self.assertEqual(self.post.call_args.kwargs["data"], {
            "client_id": CPE_ID, "client_secret": CPE_SECRET, "grant_type": "client_credentials",
            "scope": "https://api.sunat.gob.pe/v1/contribuyente/contribuyentes"})
        self.assertFalse(self.post.call_args.kwargs["allow_redirects"])
        with Session(self.engine) as db:
            row = db.get(EmpresaSunatCpe, 7)
            self.assertNotEqual(row.client_secret_cifrado, CPE_SECRET)
            self.assertEqual(decrypt_secret(row.client_secret_cifrado), CPE_SECRET)
        response = self.client.get(self.path()+"/configuracion")
        self.assertEqual(response.json(), {"configurada": True, "client_id": CPE_ID})
        response = self.client.post(self.path(), json=DOCUMENTO)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["estadoCp"], "1")
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(self.request.call_args.args,
                         ("POST", "https://api.sunat.gob.pe/v1/contribuyente/contribuyentes/20123456789/validarcomprobante"))
        self.assertEqual(self.request.call_args.kwargs["json"], DOCUMENTO)
        self.assertEqual(self.request.call_args.kwargs["headers"]["Authorization"], "Bearer token-cpe-ficticio")
        self.assert_sire_intacto()

    def test_empresas_separadas_y_sire_con_credenciales_originales(self):
        self.assertEqual(self.guardar().status_code, 200)
        self.assertEqual(self.guardar(8, CPE_ID_B, "secreto-ficticio-b").status_code, 200)
        with Session(self.engine) as db:
            service = SunatOAuthService(db)
            service.obtener_token(7, "consulta_cpe", force_refresh=True)
            self.assertEqual(self.post.call_args.kwargs["data"]["client_secret"], CPE_SECRET)
            service.obtener_token(8, "consulta_cpe", force_refresh=True)
            self.assertEqual(self.post.call_args.kwargs["data"]["client_id"], CPE_ID_B)
            self.assertEqual(self.post.call_args.kwargs["data"]["client_secret"], "secreto-ficticio-b")
            service.obtener_token(7, "sire", force_refresh=True)
            data = self.post.call_args.kwargs["data"]
            self.assertEqual(data["client_id"], SIRE_ID)
            self.assertEqual(data["client_secret"], "secreto-sire-ficticio")
            self.assertEqual(data["username"], "20123456789usuario-ficticio")
            self.assertEqual(data["password"], "clave-sol-ficticia")
        self.assert_sire_intacto()

    def test_rotacion_invalida_solo_cpe_y_rechazo_conserva_configuracion(self):
        self.assertEqual(self.guardar().status_code, 200)
        with Session(self.engine) as db:
            service = SunatOAuthService(db)
            token_sire = service.obtener_token(7, "sire")
        self.post.return_value.json.return_value = {
            "access_token": "token-rotado", "expires_in": 3600, "token_type": "Bearer"}
        self.assertEqual(self.guardar(secret="secreto-ficticio-rotado").status_code, 200)
        with Session(self.engine) as db:
            service = SunatOAuthService(db)
            self.assertIs(service.obtener_token(7, "sire"), token_sire)
            self.assertEqual(service.obtener_token(7, "consulta_cpe").access_token, "token-rotado")
            original = db.get(EmpresaSunatCpe, 7).client_secret_cifrado
        self.post.return_value.status_code = 401
        self.post.return_value.json.return_value = {
            "error": "unauthorized_client", "error_description": "secreto-ficticio-rechazado"}
        response = self.guardar(secret="secreto-ficticio-rechazado")
        self.assertEqual(response.status_code, 401)
        self.assertIn("unauthorized_client", response.text)
        self.assertNotIn("secreto-ficticio-rechazado", response.text)
        with Session(self.engine) as db:
            self.assertEqual(db.get(EmpresaSunatCpe, 7).client_secret_cifrado, original)
        self.post.reset_mock()
        with patch.object(settings, "SECRET_ENCRYPTION_KEY", "invalida"):
            self.assertEqual(self.guardar(secret="secreto-ficticio-invalido").status_code, 400)
        self.post.assert_not_called()
        self.assert_sire_intacto()

    def test_rechaza_payloads_invalidos_empresas_inactivas_y_api_sin_clave(self):
        base = {"client_id": CPE_ID, "client_secret": CPE_SECRET}
        for datos in (dict(base, client_id="token-no-valido"),
                      dict(base, usuario_sol="no-permitido"),
                      dict(base, client_secret="secreto con espacios"),
                      dict(base, client_secret="")):
            response = self.client.put(self.path()+"/configuracion", json=datos)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn(CPE_SECRET, response.text)
            self.assertNotIn("secreto con espacios", response.text)
        self.assertEqual(self.guardar(9).status_code, 400)
        self.assertEqual(self.guardar(9999).status_code, 404)
        response = self.client.post("/api/v1/empresas/7/sunat/probar-conexion",
                                    json={"servicio": "consulta_cpe", **base,
                                          "usuario_sol": "falso", "clave_sol": "falsa"})
        self.assertEqual(response.status_code, 422)
        with LocalTestClient(app, authorized=False) as client:
            self.assertEqual(client.get(self.path()+"/configuracion").status_code, 401)
            self.assertEqual(client.put(self.path()+"/configuracion", json=base).status_code, 401)
        self.post.assert_not_called()
        self.request.assert_not_called()

    def test_token_jwt_del_manual_cpe_se_guarda_y_usa_cabecera_bearer(self):
        self.post.return_value.json.return_value = {
            "access_token": "token-jwt-ficticio", "expires_in": 3600, "token_type": "JWT"}
        response = self.guardar()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("token-jwt-ficticio", response.text)
        with Session(self.engine) as db:
            self.assertEqual(decrypt_secret(db.get(EmpresaSunatCpe, 7).client_secret_cifrado), CPE_SECRET)
            token = SunatOAuthService(db).obtener_token(7, "consulta_cpe", force_refresh=True)
            self.assertEqual(token.token_type, "JWT")
        response = self.client.post(self.path(), json=DOCUMENTO)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.request.call_args.kwargs["headers"]["Authorization"], "Bearer token-jwt-ficticio")
        self.assert_sire_intacto()

    def test_tipo_token_desconocido_no_persiste(self):
        for token_type in ("Basic", "", None):
            with self.subTest(token_type=token_type):
                self.post.return_value.json.return_value = {
                    "access_token": "token-ficticio", "expires_in": 3600, "token_type": token_type}
                self.assertEqual(self.guardar().status_code, 502)
        with Session(self.engine) as db:
            self.assertIsNone(db.get(EmpresaSunatCpe, 7))
        self.request.assert_not_called()
        self.assert_sire_intacto()

    def test_respuesta_oauth_invalida_no_persiste(self):
        self.post.return_value.json.return_value = {
            "access_token": 123, "expires_in": 3600, "token_type": "Bearer"}
        self.assertEqual(self.guardar().status_code, 502)
        with Session(self.engine) as db:
            self.assertIsNone(db.get(EmpresaSunatCpe, 7))
        self.assert_sire_intacto()


if __name__ == "__main__":
    unittest.main()
