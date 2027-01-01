# Laboratorio de Buzón SOL — fase 1

Prueba independiente de la app, solo en desarrollo. No usa el token SIRE:
se inicia una sesión web SOL nueva en Edge/Chrome con las credenciales que el
operador introduce localmente. No se guarda estado del navegador, no se toca
MySQL y no se descarga ni se pide el detalle de mensajes. No necesita Client ID
ni Client Secret para esta vía web. No se implementa el permiso `controlmsg`:
no se ha confirmado que sea el servicio de listado del buzón.

## Windows / PyCharm

Desde la raíz del proyecto y con `.venv` activo:

```powershell
git pull --ff-only origin modulo-buzon-sunat
python -m pip install -r requirements-buzon-lab.txt
python -m scripts.probar_buzon_sunat --mostrar-asuntos
```

Ingresa el RUC, usuario y clave SOL de una empresa que administras. La clave
se ingresa sin eco. No la pegues en mensajes, capturas ni parámetros de comandos.
La opción `--mostrar-asuntos` imprime datos privados en la terminal local; omítela
si solo vas a compartir el resultado de conexión y los conteos.

Edge instalado se usa por defecto, sin descargar otro navegador. Si se requiere
una comprobación manual, prueba con `--visible` y completa el desafío normal en
el portal oficial; no se intenta eludirlo. Cuando el portal oficial presenta
ambas opciones del método de autenticación, el laboratorio selecciona por defecto
«Continuar sin código» una sola vez. Para elegir manualmente el método seguro,
usa `--visible --con-codigo`. Las validaciones obligatorias deben completarse
personalmente. Si usas Chrome, añade
`--navegador chrome`. Una página por bandeja por defecto; después de validar
la primera prueba, `--paginas 4` permite ampliar el listado acotado.

## Validación

- Confirmar acceso al menú y visor, y que ambas bandejas devuelvan filas JSON.
- Si el menú muestra el RUC, verificar que coincida. Si no lo muestra, la
  sesión aislada usa el RUC introducido, pero no hay una verificación
  independiente de identidad: queda pendiente antes de integración multiempresa.
- Comparar cantidades observadas con SOL. `records` y `total` se conservan como
  valores reportados, no como conteos verificados por el cliente.
- La barrera de red se instala antes del login. Bloquea la apertura automática
  del detalle y las operaciones no reconocidas del visor. No afirmar que se
  conserva el estado de lectura real hasta comprobarlo en una cuenta autorizada.
  No iniciar sesión con un usuario sin autorización para esa empresa.
- Si el portal cambia o requiere otra ruta de inicio, el laboratorio falla de
  forma conservadora. Revisar el diagnóstico (nombres de rutas sin parámetros).
- No reutilizar el perfil personal, cookies del navegador externo ni almacenar
  tokens. Al terminar se cierra el contexto temporal; la sesión en SUNAT puede
  permanecer vigente hasta que expire del lado del servidor.

El laboratorio no modifica el menú, backend, migraciones ni versión estable.
Las pruebas automáticas usan datos sintéticos; la prueba real del portal queda
pendiente en el equipo del operador.
