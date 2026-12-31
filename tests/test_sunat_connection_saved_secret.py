"""Pruebas de API con cifrado real, SQLite aislado y OAuth simulado."""
import unittest
from unittest.mock import Mock, patch
from cryptography.fernet import Fernet
from tests.local_api_client import LocalTestClient
from sqlalchemy import create_engine, DefaultClause, MetaData, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.secret_encryption import decrypt_secret
from backend.app.main import app
from backend.app.models.empresa import Empresa
from backend.app.models.empresa_sunat import EmpresaSunat
from backend.app.services.sunat_oauth_service import SunatOAuthService

CLIENT_ID = "59e76bb0-8fb2-4fe4-997b-cda9e54739d4"
CLIENT_ID_B = "9f878590-3976-4dff-bc75-89118980f150"


class ManualSecretTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        self.addCleanup(self.engine.dispose)
        metadata = MetaData()
        for model in (Empresa, EmpresaSunat):
            table = model.__table__.to_metadata(metadata)
            table.c.fecha_actualizacion.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
        metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add_all([
                Empresa(id=7, ruc="20123456789", razon_social="EMPRESA A", activo=True),
                Empresa(id=8, ruc="20111111111", razon_social="EMPRESA B", activo=True),
            ])
            db.commit()
        def session():
            with Session(self.engine) as db:
                yield db
        app.dependency_overrides[get_db] = session
        self.addCleanup(app.dependency_overrides.pop, get_db, None)
        self.client = LocalTestClient(app)
        self.addCleanup(self.client.close)
        key = patch.object(settings, "SECRET_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
        key.start()
        self.addCleanup(key.stop)
        self.post_patch = patch("backend.app.services.sunat_oauth_service.requests.post")
        self.post = self.post_patch.start()
        self.addCleanup(self.post_patch.stop)
        self.post.return_value = Mock(status_code=200)
        self.post.return_value.json.return_value = {"access_token": "token-ficticio", "expires_in": 3600, "token_type": "Bearer"}
        for empresa in (7, 8):
            self.addCleanup(SunatOAuthService.invalidar_tokens_empresa, empresa)

    def path(self, empresa=7):
        return f"/api/v1/empresas/{empresa}/sunat"

    def guardar(self, empresa=7, secreto="secreto-empresa-a", client_id=CLIENT_ID):
        response = self.client.put(self.path(empresa), json={"client_id": client_id,
            "client_secret": secreto, "ambiente": "produccion"})
        self.assertEqual(response.status_code, 200, response.text)
        return response

    def test_empresa_nueva_secreto_cifrado_y_conexion_con_tres_campos(self):
        result = self.guardar()
        self.assertTrue(result.json()["credenciales_configuradas"])
        self.assertEqual(result.json()["client_id"], CLIENT_ID)
        self.assertNotIn("secreto-empresa-a", result.text)
        config = self.client.get(self.path()).json()
        self.assertTrue(config["credenciales_configuradas"])
        self.assertNotIn("client_secret", config)
        self.assertNotIn("client_secret_cifrado", config)
        with Session(self.engine) as db:
            row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
            original = row.client_secret_cifrado
            self.assertNotEqual(original, "secreto-empresa-a")
            self.assertEqual(row.usuario_sol_cifrado, "")
            self.assertEqual(row.clave_sol_cifrada, "")
        response = self.client.post(self.path()+"/probar-conexion",
            json={"servicio":"sire","usuario_sol":"usu-a","clave_sol":"clave-a","client_secret":"secreto-empresa-a"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("token-ficticio", response.text)
        self.assertNotIn("secreto-empresa-a", response.text)
        data = self.post.call_args.kwargs["data"]
        self.assertEqual(data["client_secret"], "secreto-empresa-a")
        self.assertEqual(data["username"], "20123456789usu-a")
        self.assertEqual(data["password"], "clave-a")
        with Session(self.engine) as db:
            row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
            self.assertEqual(decrypt_secret(row.client_secret_cifrado), "secreto-empresa-a")
            self.assertEqual(decrypt_secret(row.usuario_sol_cifrado), "usu-a")
            self.assertEqual(decrypt_secret(row.clave_sol_cifrada), "clave-a")

    def test_aislamiento_por_empresa_y_rotacion(self):
        self.guardar()
        self.guardar(8, "secreto-empresa-b", CLIENT_ID_B)
        for empresa, secreto, client_id, username in (
            (7, "secreto-empresa-a", CLIENT_ID, "20123456789operador"),
            (8, "secreto-empresa-b", CLIENT_ID_B, "20111111111operador"),
        ):
            resp = self.client.post(self.path(empresa)+"/probar-conexion",
                json={"servicio":"sire","usuario_sol":"operador","clave_sol":"clave","client_secret":secreto})
            self.assertEqual(resp.status_code, 200, resp.text)
            payload = self.post.call_args.kwargs["data"]
            self.assertEqual((payload["client_secret"], payload["client_id"], payload["username"]),
                             (secreto, client_id, username))
        self.guardar(7, "secreto-rotado")
        self.client.post(self.path()+"/probar-conexion",
            json={"servicio":"sire","usuario_sol":"usu-a","clave_sol":"clave","client_secret":"secreto-rotado"})
        self.assertEqual(self.post.call_args.kwargs["data"]["client_secret"], "secreto-rotado")
        with Session(self.engine) as db:
            row = db.query(EmpresaSunat).filter_by(empresa_id=8).one()
            self.assertEqual(decrypt_secret(row.client_secret_cifrado), "secreto-empresa-b")

    def test_rechazo_y_clave_cifrado_invalida_no_cambian_credenciales(self):
        self.guardar()
        with Session(self.engine) as db:
            original = db.query(EmpresaSunat).filter_by(empresa_id=7).one().client_secret_cifrado
        self.post.return_value.status_code = 401
        self.post.return_value.json.return_value = {"error":"invalid_client","error_description":"secreto-empresa-a"}
        payload = {"servicio":"sire","usuario_sol":"usu-a","clave_sol":"clave-a","client_secret":"secreto-empresa-a"}
        response = self.client.post(self.path()+"/probar-conexion", json=payload)
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("secreto-empresa-a", response.text)
        self.post.reset_mock()
        with patch.object(settings, "SECRET_ENCRYPTION_KEY", "clave-invalida"):
            response = self.client.post(self.path()+"/probar-conexion", json=payload)
            self.assertEqual(response.status_code, 400, response.text)
            self.assertIn("SECRET_ENCRYPTION_KEY", response.text)
        self.post.assert_not_called()
        with Session(self.engine) as db:
            row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
            self.assertEqual(row.client_secret_cifrado, original)
            self.assertEqual(row.usuario_sol_cifrado, "")
            self.assertEqual(row.clave_sol_cifrada, "")

    def test_sin_configuracion_y_tres_credenciales_obligatorias(self):
        payload = {"servicio":"sire","usuario_sol":"usu","clave_sol":"clave","client_secret":"secreto"}
        self.assertEqual(self.client.post(self.path()+"/probar-conexion", json=payload).status_code, 404)
        self.guardar()
        for campo in ("usuario_sol","clave_sol","client_secret"):
            datos = dict(payload)
            datos.pop(campo)
            self.assertEqual(self.client.post(self.path()+"/probar-conexion", json=datos).status_code, 422)
        self.post.assert_not_called()


    def test_recupera_configuracion_cifrada_con_otra_clave_sin_descifrar_el_secreto_anterior(self):
        self.guardar()
        with patch.object(settings, "SECRET_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii")):
            response = self.client.post(self.path()+"/probar-conexion", json={
                "servicio":"sire","usuario_sol":"usu-a","clave_sol":"clave-a",
                "client_secret":"secreto-nuevo"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.post.call_args.kwargs["data"]["client_secret"], "secreto-nuevo")
            with Session(self.engine) as db:
                row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
                self.assertEqual(decrypt_secret(row.client_secret_cifrado), "secreto-nuevo")
                self.assertEqual(decrypt_secret(row.usuario_sol_cifrado), "usu-a")
                self.assertEqual(decrypt_secret(row.clave_sol_cifrada), "clave-a")
                SunatOAuthService(db).obtener_token(7, "sire", force_refresh=True)
                self.assertEqual(self.post.call_args.kwargs["data"]["client_secret"], "secreto-nuevo")

    def test_configuracion_activa_sin_secreto_guardado_acepta_secreto_ingresado(self):
        self.guardar()
        with Session(self.engine) as db:
            row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
            row.client_secret_cifrado = ""
            db.commit()
        response = self.client.post(self.path()+"/probar-conexion", json={
            "servicio":"sire","usuario_sol":"usu-a","clave_sol":"clave-a",
            "client_secret":"secreto-nuevo"})
        self.assertEqual(response.status_code, 200, response.text)
        with Session(self.engine) as db:
            row = db.query(EmpresaSunat).filter_by(empresa_id=7).one()
            self.assertEqual(decrypt_secret(row.client_secret_cifrado), "secreto-nuevo")
