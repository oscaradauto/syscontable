# Syscontable

Sistema de gestión contable y tributaria multiempresa para Perú.

## Arquitectura

- Aplicación de escritorio Windows: Python y Qt.
- API: FastAPI.
- Persistencia: MySQL y SQLAlchemy.
- Migraciones: Alembic.
- Integración SUNAT: REST/OAuth 2.0 o SOAP, según el servicio.

La aplicación de escritorio consume la API. No debe conectarse directamente a MySQL.

## Configuración local

1. Crear un entorno virtual e instalar dependencias:

   `pip install -r requirements.txt`

2. Copiar `.env.example` a `.env` y completar los datos locales de MySQL.

3. Generar una clave Fernet para cifrar credenciales SUNAT:

   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

4. Copiar el resultado en `SECRET_ENCRYPTION_KEY` dentro de `.env`.

**Importante:** no subir `.env` ni la clave de cifrado al repositorio. Si se pierde o cambia la clave, no podrán descifrarse las credenciales que se cifraron con ella. En despliegues reales debe almacenarse en un gestor de secretos y respaldarse de forma segura.

## Migraciones

Aplicar las migraciones pendientes:

`alembic upgrade head`

La migración de configuración SUNAT crea una tabla independiente vinculada a cada empresa. En una base de datos que ya tiene registrada la migración inicial de empresas, Alembic aplicará únicamente la nueva migración.

## Configuración SUNAT por empresa

La API permite guardar una configuración SUNAT independiente por RUC:

- `GET /api/v1/empresas/{empresa_id}/sunat`
- `PUT /api/v1/empresas/{empresa_id}/sunat`

El RUC se toma del registro de la empresa. La API nunca devuelve la Clave SOL, el usuario SOL ni el secreto de la aplicación. Estos valores se cifran antes de almacenarse.

Esta etapa prepara el almacenamiento seguro. La autenticación OAuth y las pruebas de conexión se implementarán por servicio SUNAT (SIRE, GRE y CPE), porque cada integración puede requerir scopes y operaciones diferentes.
