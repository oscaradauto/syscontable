# Instalador de Syscontable

El instalador se genera en Windows con Python 3.11, las dependencias del proyecto, PyInstaller e Inno Setup 6.

1. Instala Inno Setup 6.
2. Desde la raíz del repositorio ejecuta el script scripts/build-windows.ps1 con PowerShell.
3. El instalador quedará en dist/installer.
4. La API requiere configurar el archivo .env a partir de .env.example y disponer de MySQL. El instalador no crea ni configura automáticamente el servidor MySQL.

Las versiones distribuidas a través del actualizador deben publicarse como tags vX.Y.Z sobre commits que ya estén integrados en main. GitHub Actions verifica esta condición antes de construir y publicar el instalador. No se distribuyen ramas de desarrollo.
