# Buzón SUNAT — fase 2: conexión y listado experimental

La fase 2 reutiliza el acceso temporal de la fase 1. El token OAuth de SIRE
no se envía al Buzón: el motor abre una sesión SOL independiente mediante
Playwright, en un perfil temporal, con TLS normal y sin navegador visible
por defecto. No es una API pública de Buzón ni se ha confirmado el acceso
headless en el portal real.

## Prueba en Windows

Con el entorno virtual activo, desde la raíz del proyecto:

```powershell
git switch modulo-buzon-sunat
git pull --ff-only origin modulo-buzon-sunat
python -m pip install -r requirements-buzon-lab.txt
```

Primera terminal (si el backend no está iniciado):

```powershell
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Segunda terminal:

```powershell
$env:SYSCONTABLE_BUZON_LAB = "1"
$env:SYSCONTABLE_BUZON_FASE2 = "1"
$env:SYSCONTABLE_BUZON_VISIBLE = "0"
$env:SYSCONTABLE_BUZON_NAVEGADOR = "msedge"
python -m desktop.main
```

Pulsa Conectar SUNAT normalmente con la empresa elegida. Solo en este modo
de desarrollo, después de la confirmación de SIRE, la aplicación inicia
automáticamente la prueba Buzón. No pide de nuevo las credenciales.
Se mostrará una ventana temporal con una barra de avance verificable y
la terminal informará hitos, conteos y errores sin exponer datos privados.

No aparece un módulo nuevo en el menú. Tras la consulta, se cierra el
perfil del navegador; el resultado completo queda en la memoria de la
sesión activa del escritorio. No se guarda ni se muestra todavía una
lista de asuntos. La próxima fase implementará su visualización.

Si el modo invisible devuelve un error de conexión o una validación que
requiere intervención, no se reintenta automáticamente ni se ignoran
las protecciones de SUNAT. Para una prueba explícita en ventana oficial,
sal de la aplicación y reiníciala con:

```powershell
$env:SYSCONTABLE_BUZON_VISIBLE = "1"
python -m desktop.main
```

La elección «Continuar sin código» solo se realiza si el portal oficial
ofrece ambos métodos. Ante una validación obligatoria, el usuario debe
completarla personalmente. La sesión nueva debe corresponder al mismo RUC.
No copiar cookies, tokens ni cabeceras de autenticación. Si el navegador
visible también falla, revisar el diagnóstico sin repetir intentos
automáticamente. Chrome puede seleccionarse explícitamente con
`SYSCONTABLE_BUZON_NAVEGADOR=chrome`; no se cambia de navegador por cuenta
del motor.

## Progreso

0/20/40/60/80/100% corresponde a cinco hitos completados, no a tiempo
transcurrido. La barra permanece quieta durante la espera de autenticación
o mientras se verifican páginas. Es cancelable; la cancelación espera el
cierre seguro de contexto y navegador.

- 20%: credenciales temporales válidas para la empresa activa.
- 40%: autenticación SOL confirmada por indicadores visibles del menú.
- 60%: visor oficial y RUC corroborados mediante RUC visible del menú o
  encabezado X-Ruc emitido por la propia interfaz del visor en un listado
  HTTP 200. El motor no genera dicho encabezado. Esto es una corroboración
  de identidad del portal, no una certificación criptográfica. Si no hay
  evidencia suficiente o el RUC discrepa, la consulta se detiene.
- 80%: todas las notificaciones, con filas únicas y conteos coherentes.
- 100%: todos los mensajes, con la misma validación, y perfil cerrado.

Se consultan hasta cuatro páginas por bandeja durante este piloto. Para
las 86 y 84 filas informadas antes con 25 por página, el alcance esperado
es de cuatro páginas por cada una, sujeto a los datos actuales del portal.
Si hay más páginas, repetidas, incompletas, contadores cambiantes o una
respuesta inesperada, no se marca la bandeja como completada ni se devuelve
una foto parcial como válida. Una bandeja vacía requiere records=0.

La política de lectura restringe los destinos a HTTPS de SUNAT, bloquea
detalle, adjuntos, mutaciones del visor y otras solicitudes no previstas
después de la autenticación. El conector no usa cookies de otros perfiles
ni intenta evadir las protecciones de acceso.

## Validaciones sin acceso a SUNAT

```powershell
python -m unittest tests.test_buzon_motor tests.test_buzon_preparacion tests.test_buzon_laboratorio tests.test_sunat_workspace_desktop -v
$env:SYSCONTABLE_BUZON_E2E = "1"
python -m unittest tests.test_buzon_motor.MotorOfflineTests -v
Remove-Item Env:SYSCONTABLE_BUZON_E2E
```

La segunda prueba requiere Edge instalado; intercepta todo el tráfico del
contexto con un portal sintético. Las pruebas no solicitan datos reales.
La ejecución normal (sin los dos flags de laboratorio) conserva el flujo
SIRE habitual. Para desactivar el laboratorio después de probar:

```powershell
Remove-Item Env:SYSCONTABLE_BUZON_LAB, Env:SYSCONTABLE_BUZON_FASE2, Env:SYSCONTABLE_BUZON_VISIBLE, Env:SYSCONTABLE_BUZON_NAVEGADOR -ErrorAction SilentlyContinue
```
