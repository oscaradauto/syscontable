# Syscontable

Sistema de gestión contable y tributaria multiempresa para Perú.

## Arquitectura

- Aplicación de escritorio Windows: Python y PySide6.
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

El RUC se toma del registro de la empresa. La API nunca devuelve la Clave SOL, el usuario SOL ni el secreto de la aplicación. Estos valores se cifran antes de almacenarse. La respuesta pública incluye Client ID y el indicador `credenciales_configuradas`, sin descifrar el Client Secret para el escritorio.

## Autenticación y prueba de conexión SUNAT

Endpoint:

- `POST /api/v1/empresas/{empresa_id}/sunat/probar-conexion`

Body para SIRE:

```json
{
  "servicio": "sire",
  "usuario_sol": "USUARIO_SOL",
  "clave_sol": "CLAVE_SOL",
  "client_secret": "CLIENT_SECRET"
}
```

Body para GRE:

```json
{
  "servicio": "gre",
  "usuario_sol": "USUARIO_SOL",
  "clave_sol": "CLAVE_SOL",
  "client_secret": "CLIENT_SECRET"
}
```

La consulta integrada de validez CPE tiene su propia configuración, independiente
de SOL: `PUT /api/v1/empresas/{empresa_id}/sunat/consulta-cpe/configuracion`
recibe únicamente `client_id` y `client_secret` de la aplicación registrada
específicamente para CPE. Se valida contra SUNAT antes de guardar.

Flujos configurados:

| Servicio | Flujo OAuth | Scope |
|---|---|---|
| SIRE (RVIE/RCE) | password, usuario SOL + Clave SOL | `https://api-sire.sunat.gob.pe` |
| GRE | password, usuario SOL + Clave SOL | `https://api-cpe.sunat.gob.pe` |
| Consulta integrada CPE | client_credentials | `https://api.sunat.gob.pe/v1/contribuyente/contribuyentes` |

Para SIRE y GRE, el usuario OAuth se forma concatenando el RUC de la empresa con su usuario SOL, sin separador. La consulta integrada CPE utiliza el flujo de credenciales de aplicación y no envía usuario ni Clave SOL.

La prueba fuerza una solicitud nueva al servicio de autenticación. Si SUNAT emite un token, la API devuelve el estado, servicio, tipo de token y vigencia; **nunca devuelve el token ni las credenciales al escritorio**. Los tokens se mantienen únicamente en memoria del proceso backend y se reutilizan hasta acercarse a su vencimiento. No se guardan en MySQL.

Una prueba exitosa confirma que SUNAT aceptó la autenticación y emitió un token para el scope solicitado. No equivale todavía a probar una operación funcional de SIRE, GRE o CPE; esas operaciones se implementarán en sus respectivos módulos.

**Permisos SUNAT:** la aplicación registrada en el Menú SOL debe tener habilitado el permiso del servicio que se desea probar. Las credenciales y permisos pueden ser diferentes entre contribuyentes.

El campo `ambiente` se guarda por empresa y se muestra en la respuesta. La prueba OAuth usa el servicio oficial de autenticación de SUNAT; la selección de endpoints operativos de producción u homologación se realizará al implementar cada operación de SIRE, GRE o CPE. No se debe interpretar la opción Beta como una prueba completa contra un ambiente de homologación.

## Pantalla de escritorio

Iniciar el backend desde la raíz del repositorio:

`python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000`

En otra terminal, iniciar la aplicación de escritorio:

`python -m desktop.main`

La pantalla permite seleccionar una empresa activa, guardar su configuración SUNAT y conectar a SIRE.

- Empresa nueva: ingresa Client ID y Client Secret y guarda. El escritorio limpia los campos sensibles; para conectar introduce Client Secret, Usuario SOL y Clave SOL.
- Empresa con configuración activa: Client ID se carga de MySQL. Los tres campos de credenciales aparecen vacíos y deben ingresarse en cada conexión. No hay botón Cambiar ni máscara de secreto guardado.
- Tras una autenticación válida se guardan las tres credenciales cifradas para los servicios SIRE/GRE y se invalidan los tokens previos de esa empresa. Un rechazo no modifica las credenciales almacenadas. El inicio de sesión no descifra el secreto anterior.
- La variable `SECRET_ENCRYPTION_KEY` debe ser una clave Fernet válida: se verifica antes de autenticar, ya que los servicios posteriores dependen de credenciales cifradas. Si la clave original no está disponible, respalda la base y vuelve a autenticar cada empresa con sus tres credenciales después de configurar una clave válida. No se modifica el esquema existente de credenciales SOL.

El cliente de escritorio utiliza por defecto `http://127.0.0.1:8000`. Solo se admiten direcciones loopback (127.0.0.1, localhost o [::1]); para cambiar el puerto, ajusta `API_PORT` en el backend y `SYSCONTABLE_API_URL` en el escritorio. Por ejemplo, en PowerShell:

`$env:SYSCONTABLE_API_URL = "http://127.0.0.1:8000"`

### Seguridad de la API local

El escritorio y el backend comparten automáticamente una credencial aleatoria
separada de SUNAT y MySQL, almacenada en el perfil del usuario
(`%LOCALAPPDATA%\Syscontable\security\local-api.key` en Windows).
No hay que modificar el archivo .env ni ingresar nuevos datos en la interfaz.
No copiar, compartir, mostrar o versionar esta credencial. No protege frente a
programas maliciosos ejecutados con la misma cuenta de Windows; se mantiene
el modelo local de una cuenta de sistema operativo con acceso a sus empresas.

Las llamadas directas a la API desde scripts necesitan el encabezado
`X-Syscontable-Key`. La consulta GET de health sigue disponible sin credencial.
Para diagnóstico en PowerShell (sin imprimir la clave):

```powershell
$keyFile = Join-Path $env:LOCALAPPDATA "Syscontable\security\local-api.key"
$headers = @{ "X-Syscontable-Key" = (Get-Content $keyFile -Raw).Trim() }
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/empresas/" -Headers $headers
Remove-Variable headers
```

La API no expone trazas de depuración y SQLAlchemy oculta los valores de los
parámetros en los logs. Se recomienda `APP_DEBUG=false` en equipos instalados.
Las consultas SIRE usan una lista explícita de rutas GET oficiales; tanto la
aceptación real como la carga TUS están bloqueadas también en el transporte.
La autenticación OAuth y la consulta CPE mantienen sus peticiones requeridas.
Estas medidas no cambian el esquema de MySQL, los datos cifrados existentes ni
los formatos contables. La credencial de API local no reemplaza una futura
autorización por usuarios/roles ni una auditoría integral de seguridad.


## Consulta de períodos SIRE (RVIE / RCE)

**Alcance de esta rama: consulta y preparación local, sin envíos tributarios.**
Se permiten autenticación, solicitud de tickets de descarga, consulta del libro
y de propuestas, conciliación, ajustes de datos locales y generación de TXT/ZIP.
Aceptar, complementar, reemplazar o presentar registros ante SUNAT no se
ejecuta desde Syscontable: el bloqueo se aplica en la interfaz, cliente y API
(HTTP 403). Las variables SIRE_ENVIO_HABILITADO y SIRE_CARGA_HABILITADA se
conservan por compatibilidad, pero ni siquiera con ambas en true habilitan
envíos. El transporte de escritura real está bloqueado también en el servicio; los contratos históricos quedan únicamente para ensayos simulados.

Con una sesión SUNAT activa, abre **SIRE · RVIE / RCE** en el menú principal.
Selecciona el Registro de Ventas (RVIE) o el Registro de Compras (RCE) y pulsa
**Consultar períodos**. El resumen anual muestra los ejercicios del más reciente
al más antiguo, el estado anual informado por SUNAT y los conteos de períodos
presentados, no presentados y otros.

Selecciona un ejercicio para consultar los meses que SUNAT informó, con su código
de período tributario y descripción y código de estado. Puedes filtrar el detalle
por estado sin volver a llamar a SUNAT. Los conteos se calculan a partir de los
meses informados y no sustituyen el estado anual original. No se inventan meses
ausentes en la respuesta. Cambiar de libro requiere una nueva consulta.

Esta pantalla solo consulta información; no presenta, acepta ni modifica registros
en SUNAT ni guarda datos en MySQL.

## Descarga y consulta de compras y ventas (fase 1)

La opción **Ver y descargar comprobantes** (período presentado) o **Ver y descargar
propuesta SUNAT** (no presentado) se habilita tras recuperar el ticket correspondiente.
Desde esa vista se puede revisar el detalle de las filas, guardar el TXT original
(uno o todos los archivos), conservar el ZIP de descarga y exportar un Excel `.xlsx`
con encabezados, filtros y totales informativos. Los botones de preparación y exportación
solo aparecen cuando existe información para la acción; GRE no se muestra en el menú
hasta que disponga de una función operativa.

- Los TXT se guardan byte a byte, sin añadir campos ni transformar su codificación.
  Cuando hay varias partes se conserva cada TXT por separado y el ZIP agrupador
  mantiene las partes originales. No se sobreescriben los TXT de una carpeta al
  guardar varias partes.
- El Excel incluye Resumen, Comprobantes cuando se reconoce su estructura y una hoja
  por TXT recuperado con los campos originales. Los importes interpretados se agregan
  por código de moneda del comprobante, sin conversión ni certificación fiscal;
  las notas mantienen su signo, se señalan duplicados, campos faltantes y diferencias
  aritméticas. Los códigos y textos externos se escriben como texto, no como fórmulas.
- La columna Cuenta contable queda disponible para completar en el Excel. No se guarda
  ni asigna una cuenta en MySQL: el catálogo y clasificación contable corresponden a
  la siguiente fase. No se alteran TXT oficiales ni se generan asientos.
- El detalle del registro presentado se reconoce únicamente con el prefijo de campos
  RUC/período/CAR y la estructura comprobable de los anexos RVIE 2 y RCE 8. Para un
  TXT no reconocido se conservan y exportan los campos originales, sin inventar
  conceptos ni totales. No se interpreta el registro presentado como propuesta de
  conciliación. Los ejemplos de pruebas son sintéticos; falta probar los formatos
  reales recibidos de SUNAT para los cuatro casos (RVIE/RCE presentado/no presentado).
- Si SUNAT informa expresamente una propuesta sin comprobantes y no entrega archivo,
  se puede exportar el Excel de la consulta, pero no se fabrica un TXT original.
- Al consultar el ticket de propuesta, la API local devuelve el archivo original
  además de la comparación. Reinicia el backend y escritorio después de actualizar.
  No hay nuevas migraciones, escrituras en SUNAT ni cambios de credenciales.

## Revisión de propuesta SIRE contra MySQL

1. En **SIRE · RVIE / RCE**, consulta los períodos, selecciona el ejercicio y
   un mes **No Presentado** y pulsa **Revisar propuesta del período seleccionado**.
2. Pulsa **Solicitar descarga**. La API solicita la exportación TXT completa
   (sin filtros) y devuelve el ticket. Pulsa **Consultar ticket y comparar**
   hasta que SUNAT informe el estado terminado (06). No es necesario solicitar
   otro ticket si aún se está procesando. También puedes recuperar un ticket
   de exportación de propuesta del mismo período o abrir el TXT/ZIP original
   descargado desde SUNAT.
3. El backend lee los archivos en memoria (sin extraerlos al disco), valida RUC
   y período, y compara con los comprobantes de la empresa y el libro seleccionados.
   La tabla distingue coincidencias de los campos comparados, diferencias,
   exclusivos SUNAT, exclusivos Syscontable y registros que requieren revisión.
   Usa los filtros, paginación y doble clic para ver el detalle.
4. Elige **Aceptar**, **Complementar** o **Reemplazar** como decisión de trabajo
   y guarda el borrador JSON local tras confirmar. El borrador conserva la
   comparación y los documentos candidatos de cada estrategia; contiene datos
   contables, por lo que debe guardarse en un lugar seguro. **No es un archivo
   de carga SUNAT ni ejecuta la decisión en SUNAT**. No registra un preliminar,
   no presenta libros y no modifica MySQL.
5. Para retomar una revisión, vuelve a seleccionar la misma empresa, libro y
   período, pulsa **Abrir borrador local** y selecciona el archivo guardado.
   Se valida el RUC contra la empresa activa y se recuperan comparación,
   filtros disponibles y decisión. Los importes corresponden a la instantánea
   anterior; para datos actualizados consulta de nuevo SUNAT/MySQL.
6. **Historial local** muestra los últimos 200 eventos por empresa, libro y
   mes en la carpeta de datos de la aplicación de este equipo. No es historial
   oficial ni se sincroniza con otros equipos. **Requisitos de preparación** muestra
   las verificaciones pendientes de la decisión y explica por qué está
   bloqueado el envío (sin realizar llamadas de escritura).

Criterios y límites de esta etapa:

- Se solicita TXT (codTipoArchivo 0). Se admiten ZIP con TXT y TXT plano de
  propuesta según los campos iniciales de los anexos RVIE 2 y RCE 8.
  La lectura falla ante estructuras no reconocidas, empresas o períodos distintos.
  Límites: 20 MB comprimidos/descomprimidos, 20.000 filas SUNAT y 100.000
  comprobantes locales del libro; no se truncan silenciosamente los resultados.
- Identidad: tipo, serie y número; en compras incluye el documento del proveedor.
  Se normalizan ceros iniciales del número. Se compara fecha, contraparte,
  moneda, base gravada, IGV e importe total. No implica una validación integral
  tributaria. Los rangos, importes incompletos, descuentos, monedas ajenas a PEN
  y claves ambiguas requieren revisión manual.
- El modelo admite período tributario explícito (AAAAmm). Los comprobantes
  anteriores a la migración quedan sin asignar: se muestran por fecha de emisión
  o coincidencia de identidad como candidatos, no como obligaciones determinadas.
  Si una coincidencia corresponde a otro período asignado, requiere revisión.
- La ausencia de registros solo se interpreta como propuesta vacía cuando el
  servicio oficial la indica expresamente con códigos documentados; no ante
  archivos inválidos ni otros errores HTTP.
- Basado en manuales API SIRE Ventas v31 (5.16–5.18) y Compras v29
  (5.31, 5.32 y 5.34), disponibles en
  https://cpe.sunat.gob.pe/node/158. Las pruebas HTTP usan respuestas simuladas;
  validar formatos y estados de los archivos reales antes de habilitar
  aceptación, complemento o reemplazo efectivos en SUNAT.

Reinicia el backend y el escritorio después de ejecutar la migración descrita
en la siguiente sección.

## Importación de comprobantes (Excel y CSV)

En **Conexión SUNAT**, selecciona una empresa activa, autentícate y abre
**Comprobantes** en el menú lateral principal. Solo podrás importar para la empresa
de esa sesión; para cambiar de empresa, pulsa **Salir** y vuelve a conectar.
Selecciona un archivo `.csv` o `.xlsx` (máximo 10 MB y 5.000 comprobantes; en Excel
se usa la hoja activa). La importación guarda datos localmente y no llama a SUNAT.

Si no aparecen empresas activas, pulsa **Actualizar lista** o revisa **Configuración**.
Verifica que el backend se inició con la base de datos que contiene las empresas:
`syscontable_test` es una base separada cuyos datos de integración se limpian al
terminar las pruebas. En PowerShell las variables de entorno de una terminal
pueden seguir vigentes; detén el backend antes de cambiar de base y reinícialo
con la configuración deseada. No copies credenciales reales a la base de pruebas.

1. Pulsa **Plantilla CSV** para guardar los encabezados admitidos. Completa una fila
   por comprobante, con `VENTA` o `COMPRA` en `tipo_operacion`. Conserva los códigos
   y números de documento como texto y completa las bases, tributos e importe total.
2. Selecciona el archivo y pulsa **Previsualizar y validar**. La API revisa los datos y
   distingue filas válidas, errores y duplicados en el archivo o en MySQL. No guarda nada.
3. Elige ventas, compras o ambas operaciones y autoriza las filas válidas con las casillas.
   Doble clic sobre una fila para ver sus datos y observaciones.
4. Confirma explícitamente la importación. El sistema vuelve a validar las filas
   autorizadas usando los mismos bytes revisados y solo guarda esas filas.
   Si datos existentes impiden importar alguna de ellas, no las guarda y solicita
   otra previsualización. Si se pierde la respuesta de la API, vuelve a previsualizar
   antes de reintentar.

Reinicia el backend y el escritorio después de actualizar el código para que ambos
admitan la selección de filas. Los endpoints son
`POST /api/v1/empresas/{empresa_id}/comprobantes/importacion/previsualizar` y
`POST /api/v1/empresas/{empresa_id}/comprobantes/importacion/confirmar`.
La confirmación del escritorio envía el archivo multipart y `filas_autorizadas`
(lista JSON de números de fila, empezando en 2).

No se genera ni modifica información en SUNAT. La importación de XML se añadirá
en una etapa posterior.

## Pruebas

Ejecutar las pruebas unitarias de configuración OAuth:

`python -m unittest discover -s tests -v`

## Seguridad

- No registrar secretos, contraseñas ni tokens en logs.
- No devolver credenciales ni access tokens en respuestas HTTP.
- Mantener `.env` fuera del repositorio.
- Usar HTTPS y una clave Fernet protegida en despliegues reales.
- La caché de tokens es local al proceso backend; con varios workers cada proceso mantiene su propia caché.
- La API todavía no tiene autenticación de usuarios; mantener el backend accesible solo desde el entorno local hasta completar el Módulo 2.


## Instalador y actualizaciones oficiales de Windows

La aplicación incluye una opción **Actualizar sistema** que consulta la última versión estable publicada en GitHub Releases. No consulta ramas de desarrollo ni descarga código fuente de Git.

- El instalador de Windows se genera con PyInstaller e Inno Setup 6.
- El paquete incluye la aplicación de escritorio, la API local y las migraciones Alembic.
- La API local se inicia junto con la aplicación instalada y se cierra al salir.
- La configuración local se conserva en el archivo .env de la carpeta de instalación.
- Antes de instalar una actualización, el escritorio descarga el instalador y valida su SHA-256.
- El workflow de publicación solo acepta tags vX.Y.Z cuyo commit ya sea antecesor de main.
- Los cambios de ramas de trabajo no se ofrecen hasta integrarse en main y publicarse como una versión estable.

### Actualizar una instalación existente (MySQL)

Antes de actualizar, exporta una copia de seguridad de la base local y conserva
el archivo `.env` (incluida su clave de cifrado) en un lugar seguro. Cierra
también cualquier backend iniciado manualmente. Al iniciar el backend
empaquetado, se aplica `alembic upgrade head` sobre la base configurada en el
`.env`, antes de admitir consultas. No se necesita Python ni ejecutar SQL
manualmente. MySQL debe estar disponible y el usuario necesita permisos de
creación y modificación de tablas. No se cambia la base configurada, no se
borra información ni se ejecutan downgrades. Si la base ya tiene la última
revisión, no se repiten las migraciones. Si existen tablas sin historial Alembic,
la versión es desconocida o una migración falla, el backend no inicia; no
recrees tablas ni ejecutes `stamp` para forzar la actualización. MySQL puede
aplicar DDL parcialmente, así que conserva el respaldo y revisa el error.

Para diagnosticar desde PowerShell, dentro de la carpeta de instalación y con
el backend cerrado, puedes ejecutar `.\SyscontableBackend.exe --migrate-only`.
El comando aplica únicamente migraciones y termina sin iniciar la API.
`--migration-info` muestra la revisión incluida sin conexión a MySQL.

### Generar un instalador local

En Windows, instala Inno Setup 6 y ejecuta el script scripts/build-windows.ps1 desde la raíz del repositorio. El instalador se genera en dist/installer.

### Publicar una versión oficial

Después de integrar los cambios en main, crea y publica un tag con formato vX.Y.Z. GitHub Actions comprobará que el commit pertenece a main, compilará los ejecutables, generará el instalador y publicará el instalador junto con su checksum SHA-256.

La configuración de MySQL y la clave SECRET_ENCRYPTION_KEY deben completarse en el archivo .env local. El instalador no incluye credenciales ni crea un servidor MySQL.

### Períodos presentados y diagnóstico de descarga

- Si el período está **Presentado**, la pantalla ofrece **Consultar registro
  presentado** en lugar de revisar la propuesta. Para RVIE, el flujo solicita
  el reporte por período (manual RVIE v29, sección 5.27, proceso 23), consulta
  su ticket y permite guardar el ZIP. No se compara el libro presentado como
  si fuera una propuesta ni se modifica SUNAT o MySQL.
- Para RCE presentado, se solicita el reporte con el servicio documentado en
  el manual RCE v28, sección 5.51 y anexo I (proceso 70). Selecciona PEN o USD,
  solicita el ticket, consulta hasta que esté terminado y guarda el ZIP.
  El endpoint y los parámetros están cubiertos por pruebas simuladas; todavía
  se requiere una prueba contra SUNAT para confirmar su comportamiento real.
- Aceptar, complementar y reemplazar cuentan con preparación y seguimiento
  controlado de solo consulta. No se permite carga ni aceptación tributaria;
  el generador solo cubre el subconjunto descrito a continuación.
- Para RVIE pendiente, el manual vigente v31, sección 5.18, documenta
  `exportapropuesta?codTipoArchivo=0`; esta es la ruta principal. Solo ante
  un HTTP 404 de SUNAT se intenta `exportarpropuesta` (manual v29).
  No hay reintento de ruta ante permisos, validaciones o errores 500. Un
  HTTP 500 de SUNAT no significa que la propuesta esté vacía.
- Los rechazos muestran el HTTP original y los códigos de SUNAT disponibles.
  No se devuelve el cuerpo bruto ni el token de autenticación.

### Preparación y auditoría del SIRE

1. Haz respaldo de MySQL y detén el backend. En desarrollo ejecuta `python -m alembic upgrade head`; la instalación empaquetada lo aplica al iniciar.
   La revisión `e1b7c492a830` añade período tributario y auditoría; la revisión
   `f3a8d216c740` añade el perfil SIRE nullable y los manifiestos. No se infieren
   períodos ni perfiles históricos.
2. Mantén `SIRE_ENVIO_HABILITADO=false` y `SIRE_CARGA_HABILITADA=false` en el .env.
   Reinicia backend y escritorio. Ambas banderas se conservan por compatibilidad; esta rama rechaza envíos incluso si estuvieran en true.
3. En un período **No Presentado**, selecciona **Preparar aceptación** y luego
   **Revisar preparación** cuando SUNAT genere el ticket. Revisa diferencias,
   documentos de ambos orígenes y asigna el período explícito desde el detalle de
   comprobantes locales editables. El campo opcional está disponible en las
   importaciones Excel/CSV. La API revalida la revisión y vence a los 15 minutos.
4. **Operaciones MySQL** permite recuperar una operación y consultar sus eventos.
   Los borradores anteriores siguen siendo independientes y no autorizan envíos.
5. La pantalla no muestra botones de envío ni presentación. La decisión de
   trabajo y su estado LISTO no constituyen aceptación ni presentación; son
   preparación local para evaluar con el contador. Quedan pendientes la
   certificación de los envíos reales y la presentación definitiva.
6. Los intentos anteriores, si existieran, se conservan en el historial. La
   consulta de sus tickets sigue disponible mediante **Consultar ticket de operación**
   y solo se muestra la descarga de reporte cuando está disponible. No permite iniciar otro envío.
   Un ticket terminado no equivale a una constancia de presentación.
7. **Exportar candidatos CSV** sigue siendo un archivo de trabajo, no un
   archivo de carga. Para generar el TXT/ZIP usa el siguiente flujo.

Los eventos guardan contexto, estado, fechas UTC, ticket y huella mediante la
operación asociada. No almacenan token ni credenciales; no son una constancia
tributaria ni una auditoría de identidad de usuarios (la API local todavía no
tiene autenticación de usuarios). No exponer la API local a otras máquinas.
Los ensayos de aceptación, seguimiento y TUS utilizan SUNAT simulado, no libros
reales. Documentación oficial: https://cpe.sunat.gob.pe/node/158 (RVIE v32,
RCE v29).


### Preparación de complemento y reemplazo mediante TXT/ZIP

**Los envíos están bloqueados en esta rama.** Para empezar utiliza RVIE y un
período No Presentado con propuesta disponible y comprobantes locales de prueba.
No utilices datos inventados en un envío real.

1. Solicita y compara la propuesta como antes. En el detalle del comprobante
   local editable, asigna el período tributario y vuelve a comparar. Pulsa
   **Configurar datos SIRE del comprobante local**. Indica forma de emisión,
   confirma el alcance ordinario y, en RCE, selecciona el destino de toda la base
   e IGV (DG/DGNG/DNG) y la clasificación de compras o NO_APLICA. Nunca se
   deducen estos datos del importe, tipo de comprobante o serie. Las ediciones
   posteriores de datos contables limpian el perfil salvo nueva confirmación.
2. Elige **Complementar** o **Reemplazar** en Decisión de trabajo. Pulsa
   **Preparar complemento** (indica el correlativo real, 01–99) o
   **Preparar reemplazo**. La API solicita un nuevo ticket de revisión y registra
   la operación MySQL. Pulsa **Revisar preparación** hasta obtener LISTO
   o ARCHIVO_OBSERVADO. En **Ver validaciones** aparecen los motivos por
   comprobante; no se produce un archivo parcial.
3. **Guardar ZIP para validar** genera y descarga el ZIP con un único TXT,
   nombre oficial, SHA-256 y número de registros. Conserva su nombre.
   Reemplazo utiliza todos los locales del período; verifica el conteo de
   exclusivos SUNAT que quedarían fuera. Complemento utiliza solo exclusivos
   locales y bloquea diferencias/ambigüedades. Los datos se revalidan antes de
   descargar el archivo local.
4. Para reemplazo, prueba el archivo con el [Programa Validador SIRE (PVSIRE)](https://cpe.sunat.gob.pe/programa-validador-sire-pvsire).
   PVSIRE no valida complementos. Para complemento revisa los requisitos del
   anexo correspondiente y el correlativo. La generación usa UTF-8, CRLF y
   palote final; el formato debe confirmarse con el software oficial. Si el
   formato no es aceptado, no habilites la carga: conserva el reporte para corregir.
5. La carga TUS, aceptación, complementación y reemplazo reales quedan fuera
   del alcance de la rama. Los archivos se guardan para revisar con el contador;
   solo se conservan las pruebas simuladas de transporte y los mecanismos
   de consulta de tickets y reportes existentes. No hay envío desde Syscontable.

| Operación | Anexo | Campos generados | Nombre TXT |
| --- | --- | --- | --- |
| RVIE complemento | 2 | 50 | RUC-CPF-AAAAMM-NN.txt |
| RVIE reemplazo | 3 | 33 (sin campos de libre uso) | LE + RUC + AAAAMM00140400021112.txt |
| RCE complemento (nuevos CP) | 8 | 76 | RUC-CP-AAAAMM-NN.txt |
| RCE reemplazo | 11 | 37 (sin campos de libre uso) | LE + RUC + AAAAMM00080400021112.txt |

Alcance actual: documentos individuales válidos en PEN, emitidos en el mismo
mes, con importes ordinarios positivos o NC negativas (referencia individual
del mismo mes), contraparte identificada y perfil explícito. RVIE: tipos
01/03/07/08; RCE: 01/07/08 y clasificación sin reparto entre destinos.
Complemento solo físico autorizado; reemplazo físico/electrónico. No se
automatizan notas de otros períodos, documentos anulados, moneda extranjera,
ISC, IVAP, ICBPER, exportación, no domiciliados, consolidaciones, detracciones,
atribuciones, beneficios especiales, complementación de campos de documentos
ya propuestos, exclusiones/inclusiones, propuestas sin movimiento, generación,
presentación o reversión del libro. El validador local no certifica validez
tributaria; no se han ejecutado cargas reales ni PVSIRE desde este entorno.

Fuentes técnicas: [Anexos RVIE RS 112-2021](https://www.sunat.gob.pe/legislacion/superin/2021/anexo-112-2021.pdf),
[modificación Anexo 2](https://www.sunat.gob.pe/legislacion/superin/2023/anexoII-000138-2023.pdf),
[modificación Anexo 3](https://www.sunat.gob.pe/legislacion/superin/2023/anexoIII-000138-2023.pdf),
[Anexos RCE RS 040-2022](https://www.sunat.gob.pe/legislacion/superin/2022/anexo-040-2022.pdf)
y manuales de servicios web RVIE v32 / RCE v29 (octubre 2026).

### Fase 5: vista previa exacta y laboratorio sin conexión

La vista **Vista previa TXT** se habilita si existe una revisión LISTO de
complemento o reemplazo que corresponde a la decisión elegida. Recupera el ZIP
de esa revisión, comprueba SHA-256, nombre, único TXT, cantidad de registros,
campos, UTF-8 y CRLF. Permite recorrer los registros por índice, inspeccionar cada
campo (incluidos los vacíos), la línea delimitada exacta y los totales en PEN.
Guarda el TXT sin reconstruirlo; **Guardar ZIP para validar** conserva
exactamente el ZIP revisado. Guardar TXT no equivale a guardar el ZIP ni a
validarlo en SUNAT.

Para ensayar sin backend, credenciales SOL ni MySQL, desde la raíz del
repositorio con el entorno virtual activo y las dependencias del proyecto:

```powershell
python -m desktop.sire_laboratorio
```

1. Selecciona RVIE o RCE y el escenario **Válido**; abre la revisión simulada.
2. Pulsa **Solicitar descarga**, luego **Consultar ticket y comparar** hasta
   obtener la comparación (primera consulta pendiente, segunda lista).
3. Selecciona **Complementar propuesta**, pulsa **Preparar complemento**,
   indica 01 y confirma la preparación local. Pulsa **Revisar preparación**
   hasta LISTO. Abre **Vista previa TXT**, guarda el TXT y después el ZIP.
4. Repite con **Reemplazar propuesta** y con el otro libro. Resultado esperado:

   | Libro | Acción | Anexo | Registros | Campos por registro |
   | --- | --- | --- | --- | --- |
   | RVIE | Complementar | 2 | 1 | 50 |
   | RVIE | Reemplazar | 3 | 2 | 33 |
   | RCE | Complementar | 8 | 1 | 76 |
   | RCE | Reemplazar | 11 | 2 | 37 |

   En ambos reemplazos, un registro exclusivo de la propuesta simulada queda
   fuera. Comprueba el aviso, el número de registros y la huella del ZIP.
5. Repite el complemento con **Observado** (debe bloquearse por período/perfil)
   y **Sin candidatos locales** (debe bloquearse por falta de candidatos).
   Puedes corregir período y perfil en el detalle de un comprobante del escenario
   observado, volver a comparar y preparar otro archivo.

El laboratorio utiliza servicios del motor real con una propuesta determinista
y SQLite en memoria, una base nueva por escenario. No crea conexiones SUNAT
ni MySQL y bloquea cualquier envío, incluso si las banderas reales estuvieran
habilitadas. No lee ni escribe los comprobantes reales. El historial de prueba
es temporal; los archivos guardados permanecen en la carpeta de pruebas
sugerida `%USERPROFILE%\syscontable-sire-PRUEBAS\<sesión>` o en la ubicación
elegida. Tienen RUC y documentos ficticios: **nunca cargar a SUNAT**. No
requiere migraciones adicionales ni modificar el .env.

Pruebas de desarrollo (comparación byte a byte con referencias sintéticas,
manifiestos alterados, casos observados e interacción con la interfaz):

```powershell
python -m unittest tests.test_sire_archivo tests.test_sire_archivo_preview tests.test_sire_laboratorio tests.test_sire_propuesta_desktop -v
```

**Validación externa pendiente:** el [PVSIRE oficial](https://cpe.sunat.gob.pe/programa-validador-sire-pvsire)
valida archivos de reemplazo, no los de complemento. Para esa comprobación usa
únicamente un archivo de reemplazo con datos permitidos y auténticos de una
empresa autorizada, cuyo RUC coincida con el del validador. Selecciona el libro
correcto, valida el TXT o ZIP sin enviar el registro, conserva el reporte y
corrige toda observación. Los archivos sintéticos del laboratorio no sirven
como prueba de aceptación oficial. Los envíos permanecen bloqueados aunque pasen las
pruebas locales; tampoco se certifican con ellas todos los casos tributarios
fuera del alcance descrito arriba.

### Consulta individual de CPE

Desde la sesión SUNAT selecciona **Consulta de CPE** y, la primera vez por
empresa, pulsa **Configurar credenciales CPE**. Ingresa el Client ID y Client
Secret emitidos por el registro de aplicaciones para Consulta Integrada de
Validez de Comprobantes (distintos de SIRE/GRE), y pulsa **Validar y guardar**.
El secreto se cifra con Fernet y se guarda solo tras una autenticación exitosa.
En sesiones posteriores se reutiliza esa configuración; puedes cambiar las
credenciales desde el mismo botón. No se modifica el archivo personal de
credenciales SOL ni la configuración de SIRE/GRE.

En desarrollo, ejecuta `python -m alembic upgrade head` antes de iniciar el
backend. La migración `a6c2e9b4d710` agrega únicamente la tabla
`empresa_sunat_cpe_config`; el instalador aplica las migraciones al iniciar.

Para consultar, ingresa RUC del emisor,
tipo (01/03/07/08), serie, correlativo, fecha de emisión y monto total del
documento electrónico. Escribe ocho cifras en la fecha; las barras se completan
automáticamente (dd/mm/aaaa). Pulsa **Consultar validez**. El monto es obligatorio
en esta pantalla y se transmite en formato decimal con dos cifras, sin
redondear ni convertir la moneda. Usa el importe del documento, no el
importe contable de una nota ni el saldo pendiente.

La API local protegida usa `POST /api/v1/empresas/{empresa_id}/sunat/consulta-cpe`.
El RUC de la URL oficial se obtiene de la empresa seleccionada; `numRuc`
identifica al emisor. El backend obtiene un token de consulta integrado
(`client_credentials`, ruta OAuth `clientesextranet`) con las credenciales
CPE independientes guardadas. No se reutiliza el token
SIRE ni se exponen tokens en el escritorio.

La respuesta distingue el resultado técnico de la operación del estado del
comprobante, el RUC y el domicilio; muestra observaciones y códigos
desconocidos sin afirmar que un documento es válido solo por un HTTP 200.
No se registra, emite, anula, descarga XML/PDF ni cambia el estado de
comprobantes en MySQL o SUNAT; la consulta sí transmite los datos mínimos
del comprobante al endpoint oficial.

Referencia: [Manual oficial del servicio web de consulta integrada](https://cpe.sunat.gob.pe/sites/default/files/inline-files/Manual-de-Consulta-Integrada-de-Comprobante-de-Pago-por-ServicioWEB_v2.pdf),
secciones B, C y anexo. Las pruebas automatizadas usan respuestas simuladas;
la habilitación de permisos y la consulta real deben verificarse en el equipo
del usuario.

### Consulta masiva de CPE

Desde **Consulta de CPE**, pulsa **Consulta masiva**. Guarda la plantilla CSV
o pega desde Excel una tabla con estas seis columnas, en el mismo orden:
`ruc_emisor;tipo;serie;numero;fecha_emision;importe_total`.
Carga CSV UTF-8 (coma o punto y coma) o pega una tabla de Excel con encabezado.
Completa exactamente los datos del CPE original; no uses importes convertidos
ni envíes credenciales en el archivo. Se admiten códigos 01, 03, 07 y 08
(y sus equivalentes sin el cero inicial); la fecha puede tener barras, ocho
dígitos o formato ISO.

El lote se valida íntegramente antes de realizar consultas, con máximo 100
comprobantes distintos y 256 KiB por archivo (límites locales de Syscontable,
no cuotas de SUNAT). Revisa la tabla y pulsa **Consultar pendientes**.
Se utiliza la API individual de consulta, de manera secuencial, con pausa
de un segundo entre documentos y la empresa activa. Se muestra el resultado
de cada documento, incluidos errores y observaciones.

**Detener** espera el resultado de la solicitud en curso y deja las siguientes
pendientes. Ante un error técnico se pausa el lote sin reintentos automáticos.
Puedes consultar pendientes o exportar resultados parciales en CSV (se
neutralizan fórmulas). La lista reside temporalmente en memoria y no modifica
comprobantes locales ni registros de SUNAT. No requiere otra migración.


### Archivo personal de credenciales SUNAT (opcional)

En **Conexión SUNAT**, selecciona la empresa y pulsa **Cargar credenciales**.
Elige tu archivo TXT/TSV local, codificado en UTF-8. El encabezado contiene
cinco columnas separadas por tabulaciones: `RUC`, `USUARIO`, `CLAVE_SOL`,
`CLIENT_ID` y `CLIENT_SECRET`. Se aceptan tabulaciones adicionales de
alineación en el encabezado, como en el formato original. Se busca
exclusivamente el RUC seleccionado y se verifica la coincidencia del
Client ID guardado, cuando existe. Los otros registros no se cargan a la
interfaz. No se autentica automáticamente.

Si la empresa es nueva o las credenciales cambiaron, introduce los datos
en el formulario y guarda la configuración de la empresa si corresponde.
Marca **Actualizar archivo al conectar** y confirma el archivo local:
solo una autenticación exitosa permite agregar o actualizar la fila
del RUC seleccionado, conservando las otras filas. Una falla de escritura
no impide iniciar la sesión SUNAT si la autenticación fue exitosa. Si las
credenciales ya coinciden, no se reescribe el archivo.

El archivo mantiene deliberadamente el formato de texto **sin cifrar**
solicitado por el usuario. Guárdalo fuera del repositorio, en una carpeta
privada de tu cuenta de Windows; no lo compartas ni lo sincronices con
servicios de acceso compartido. La ruta se recuerda solo durante la sesión
de la aplicación; el archivo no se copia, no se envía íntegro al backend,
no aparece en logs ni se incluye en instaladores. Los secretos continúan
ocultos en el formulario y se limpian al cambiar de empresa o autenticar.
Usa nombres ignorados por Git (por ejemplo, `credenciales.txt`); esto no
protege archivos previamente rastreados ni nombres arbitrarios. No se
requieren migraciones para cargar el archivo ni se altera la configuración CPE.

### Buzón electrónico SUNAT (pendiente)

No se incluye el buzón en el menú ni se abre un navegador integrado.
Se retomará si se confirma un mecanismo de autenticación y consulta directa
que permita mostrar los mensajes de la empresa en Syscontable. Mientras tanto,
la consulta se realiza en el portal SOL oficial. No se conservan credenciales
SOL adicionales en el escritorio para un visor web.

### Fase 2: plan contable y clasificación local

- En la sesión de la empresa, abre **Plan contable**. El catálogo de cada
  nueva empresa inicia vacío. Registra tus propias cuentas mediante **Nueva
  cuenta** o **Importar plan CSV**. No hay precargas de cuentas.
- **Eliminar cuenta** permite eliminar una cuenta seleccionada que no tenga
  subcuentas, clasificaciones, asientos ni movimientos de cartera.
- **Eliminar cuentas sin uso** revisa todos los períodos de la empresa activa
  y elimina solo las cuentas libres previa confirmación del número de cuentas
  eliminables y protegidas. Conserva cuentas de clasificaciones, asientos,
  cobros y pagos, junto con sus agrupadoras. No cambia comprobantes ni otros
  datos contables; tampoco actúa sobre otras empresas.
- **Ver comprobantes asignados** muestra las referencias por cuenta y origen,
  con paginación. Las clasificaciones sin comprobante local pueden carecer de
  nombre del cliente/proveedor; una agrupadora incluye sus subcuentas.
  Las actualizaciones no eliminan automáticamente catálogos existentes.
- **Plantilla CSV** genera solo los encabezados `codigo,nombre,imputable,activa`
  (1/0 para los dos últimos campos). La importación agrega todas las cuentas
  o rechaza el lote sin sobrescribir las existentes. Las cuentas de más de
  dos dígitos requieren su superior inmediato como agrupación. Solo cuentas
  activas e imputables pueden asignarse. Una cuenta utilizada no se puede
  desactivar ni convertir en grupo mientras mantenga clasificaciones.
- Desde SIRE → período → **Ver y descargar propuesta SUNAT** / **Ver y descargar
  comprobantes**, el detalle interpretado muestra la cuenta. Selecciona una o
  varias filas de la página (Ctrl/clic o Shift/clic), o abre una fila con doble
  clic. Elige la cuenta, confirma y se guarda en MySQL. Puedes cambiarla o quitarla
  con la misma acción. El TXT original queda intacto y el Excel incluye los
  códigos recuperados de MySQL.
- **Comprobantes → Ver comprobantes registrados** permite consultar compras o
  ventas locales de un período tributario explícito y reutilizar la misma
  clasificación. Los registros sin período asignado no se incluyen. La identidad
  utiliza empresa, libro, período, tipo, serie, número y, para compras, documento
  del proveedor; no depende del CAR. No se asigna a identidades duplicadas o
  rangos ambiguos. Si el archivo no se puede interpretar, permanece disponible
  para consulta/exportación sin asignar cuentas.
- La cuenta es **una clasificación principal preparatoria**, no un asiento
  contable, ni un desglose por productos/servicios. No se genera Libro Diario,
  ni se importan automáticamente comprobantes de SUNAT, ni se ejecutan envíos.
- Actualización de desarrollo: `python -m alembic upgrade head` (revisión
  `b7c3e19a5420`). Crea únicamente `cuentas_contables` y
  `clasificaciones_contables`; no cambia los comprobantes existentes.
  El instalador ya incluye el mecanismo de upgrade de Alembic.

### Importar consultas SIRE a compras y ventas (local)

Desde el detalle TXT/ZIP de RVIE o RCE (propuesta no presentada o registro
presentado), usar **Importar a ventas/compras**, confirmar que la descarga
está expresada en PEN y **Previsualizar importación**. Elegir los nuevos
comprobantes y guardar en MySQL. Luego abrir **Comprobantes > Ver comprobantes
registrados** y elegir libro y período. Las cuentas previamente asignadas
se recuperan por la misma identidad contable; todavía no se crean asientos.

El proceso conserva la fila original, CAR, ticket informado y huella del
archivo en el comprobante. No valida la autenticidad de un archivo abierto
localmente ni lo presenta ante SUNAT. No modifica los registros existentes.
En compras distingue proveedores; la identidad normaliza ceros iniciales
del correlativo. La migración requiere una copia de seguridad y se detiene
si existen colisiones de identidad preexistentes (no elimina filas).

Alcance de importación automática: facturas, boletas y notas de crédito/débito
con referencias completas, importes ordinarios en PEN y total que cuadra
exactamente. Moneda extranjera, rangos, descuentos, exportación, IVAP, compras
no gravadas sin desglose equivalente y otros casos no representables quedan
para revisión manual; los TXT originales siguen disponibles para exportación.
No confirma obligaciones tributarias ni ejecuta aceptación, complementación,
reemplazo o presentación en SUNAT.

### Libro Diario local (fase 4)

1. En **Plan contable**, registrar las cuentas comerciales e IGV requeridas
   mediante **Nueva cuenta** o **Importar plan CSV**, incluyendo sus grupos.
2. En **Comprobantes > Ver comprobantes registrados**, revisar el período y
   asignar la cuenta principal a cada comprobante.
3. Abrir **Libro Diario**, elegir el período y **Preparar asientos**. Seleccionar
   compras o ventas, cuenta comercial de contrapartida y, para operaciones con
   IGV, la cuenta de IGV que el contador determine. No se infiere que el impuesto
   sea crédito fiscal; los registros no certifican esa condición.
4. Previsualizar, abrir las líneas del Debe/Haber y seleccionar hasta 500 asientos
   listos por lote. La fecha contable es la emisión cuando coincide con el
   período; de lo contrario debe elegirse una fecha explícita del período, no
   anterior a la emisión. Confirmar solo después de revisar el tratamiento.
5. La confirmación revalida todos los documentos y cuentas de la selección y los
   registra en una sola transacción, sin duplicados. El comprobante original
   conserva sus datos y estado SIRE, pero no puede editarse, eliminarse ni
   reclasificarse después de registrar su asiento.
6. Consultar el diario del período y exportar Excel con todas las líneas, las
   cuentas, Debe/Haber y referencia al comprobante.

Alcance inicial: reconocimiento de facturas y boletas ordinarias en PEN,
compras/servicios con cuenta principal 60/63 y ventas con cuenta 70.
No genera pagos/cobros, destino, inventario/costo de ventas, ajustes, notas
de crédito/débito, moneda extranjera, impuestos adicionales ni reversión de
asientos. Estas operaciones requieren un flujo contable posterior. No es el
formato oficial del Libro Diario electrónico ni envía datos a SUNAT.
Los asientos confirmados son inmutables en esta fase: no confirmar datos
dudosos. La migración crea dos tablas nuevas sin borrar comprobantes.

### Integración contable general: informes locales (fase 5)

Una vez registrados asientos en el Libro Diario, abrir **Informes contables**,
seleccionar un rango de hasta doce meses (AAAAMM, inclusivo) y consultar:

- **Balance de comprobación local**: movimientos deudores/acreedores, saldo
  anterior derivado de todo el historial local disponible y saldo final por
  cuenta. Doble clic sobre una cuenta abre su Mayor.
- **Libro Mayor**: líneas por cuenta con comprobante, asiento y saldo acumulado
  deudor/acreedor; selector de cuenta y paginación.
- **Por cobrar / por pagar reconocidas**: detalle de los importes comerciales
  contabilizados dentro del rango. No se infiere que estén pendientes ni
  vencidos. Los saldos reales se consultan en las pantallas de cartera.
- **Movimientos por grupo**: cuentas de ventas, compras/servicios, IGV,
  comerciales, efectivo e inventarios según los códigos registrados (PCGE).
  Los grupos sin cuentas registradas no indican existencias ni dinero real.
- **Exportar informes a Excel**: un archivo con resumen, balance, Mayor,
  reconocimientos comerciales y grupos; conserva los códigos como texto y
  neutraliza fórmulas en datos de terceros.

Todos los informes son consultas locales en PEN, por empresa, de asientos
confirmados. Se muestra la cobertura de comprobantes locales sin asiento y sin
período explícito. Los saldos son exclusivamente los del historial registrado
en Syscontable; no incluyen apertura externa ni ajustes no contabilizados.
Un asiento inconsistente bloquea el informe. El límite de historial es 30.000
asientos; si se supera, no se ofrecen totales parciales. No hay migraciones
nuevas para estos informes, modificaciones de asientos, consultas ni envíos a SUNAT.

Quedan pendientes la conciliación bancaria y tesorería general, control
físico de inventario/kárdex, asientos de apertura, destino y ajustes/cierre,
así como estados financieros completos. No se generan módulos ni botones de
envío o informes oficiales no disponibles.


### Cuentas por cobrar y pagar (fase 5.2)

Desde **Cuentas por cobrar** o **Cuentas por pagar**, consultar el saldo al día
de hoy o a una fecha pasada. Solo aparece el comprobante ordinario en PEN que
ya tenga asiento de reconocimiento local. El vencimiento existente se muestra
si fue informado; no se inventan vencimientos. Buscar por cliente/proveedor,
RUC o documento, filtrar pendientes, vencidos o liquidados y exportar a Excel.

Para registrar un cobro o pago efectivamente realizado: consultar al día de
hoy, seleccionar el documento, escoger fecha (no posterior a hoy ni anterior
al reconocimiento o último movimiento), cuenta imputable de efectivo del grupo
10 de la empresa, importe y referencia. Revisar y confirmar el asiento. Antes de operar,
registrar las cuentas de efectivo necesarias y sus grupos en **Plan contable**,
mediante **Nueva cuenta** o **Importar plan CSV**.
No se presume disponibilidad bancaria ni se ordenan transferencias.

El Diario y Mayor incluyen dos líneas de liquidación con identificador CP-n:
cobro Debe efectivo / Haber cuenta comercial original; pago Debe cuenta
comercial original / Haber efectivo. El saldo se reduce por el importe
confirmado, no se duplica el reconocimiento ni se registra nuevamente IGV.
Desde **Ver movimientos** se puede reversar un movimiento original una sola
vez, mediante otro asiento inverso fechado y referenciado, sin borrar nada.
Las consultas históricas muestran ambos movimientos según su fecha efectiva.

La API valida empresa, saldo, cuenta, fecha, confirmación y versión del
historial. La escritura transaccional bloquea la empresa y se protege por
identificador de solicitud único y referencia repetida exacta; si cambia el
saldo debe consultarse nuevamente. La migración e4a9c71b2d60 agrega solo
movimientos_cartera; no altera comprobantes, asientos confirmados ni credenciales.
En desarrollo: detener API, ejecutar `python -m alembic upgrade head`, reiniciar.
No incluye registro de anticipos, notas de crédito, retenciones, detracciones,
diferencias de cambio, saldos de apertura, tesorería general ni conciliación
bancaria; no se conecta ni transmite registros a SUNAT.
