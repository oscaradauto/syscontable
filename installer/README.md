# Instalador de Syscontable

El instalador se genera en Windows con Python 3.11, las dependencias del proyecto, PyInstaller e Inno Setup 6.

1. Instala Inno Setup 6.
2. Desde la raíz del repositorio ejecuta el script scripts/build-windows.ps1 con PowerShell.
3. El instalador quedará en dist/installer.
4. La API requiere configurar el archivo .env a partir de .env.example y disponer de MySQL. El instalador no crea ni configura automáticamente el servidor MySQL.

Las versiones distribuidas a través del actualizador deben publicarse como tags vX.Y.Z sobre commits que ya estén integrados en main. GitHub Actions verifica esta condición antes de construir y publicar el instalador. No se distribuyen ramas de desarrollo.

## Actualización de una instalación existente

- El escritorio muestra los bytes descargados y el porcentaje cuando GitHub informa el tamaño. La verificación SHA-256 es obligatoria.
- El instalador se ejecuta con ventana de progreso, sin reiniciar Windows ni relanzar automáticamente aplicaciones por Restart Manager.
- Solo al finalizar correctamente, el instalador anuncia su versión y, tras Aceptar, inicia el escritorio actualizado.
- La API local iniciada por el escritorio se cierra de forma ordenada mediante un canal privado del proceso. En el primer reinicio tras actualizar, se puede recuperar una API empaquetada anterior que quedó abierta, únicamente tras verificar el servicio, el PID que escucha, la ruta del ejecutable y la cuenta de Windows. No termina una API de desarrollo ni otro servicio del puerto 8000.
- Se mantiene .env y se aplican las migraciones existentes al arrancar la nueva API. La pantalla inicial vuelve a solicitar la conexión SUNAT.
- Las versiones anteriores no tienen barra de descarga. El instalador nuevo intenta mostrar su progreso nativo aun si el escritorio anterior lo invoca con /VERYSILENT, y proporciona la confirmación final en esa primera actualización. La barra de descarga en el escritorio se verá cuando la versión de origen ya incluya este cambio.
