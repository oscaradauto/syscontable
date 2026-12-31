param(
    [string]$Version = $env:SYSCONTABLE_VERSION
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = "1.0.0"
}
$Version = $Version.Trim().TrimStart("v")
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "La versión debe tener el formato X.Y.Z, por ejemplo 1.0.1."
}

python scripts/set_version.py $Version
if ($LASTEXITCODE -ne 0) { throw "No se pudo establecer la versión." }

python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "No se pudo actualizar pip." }
pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "No se pudieron instalar las dependencias del backend." }
pip install -r requirements-desktop.txt
if ($LASTEXITCODE -ne 0) { throw "No se pudieron instalar las dependencias del escritorio." }
pip install pyinstaller
if ($LASTEXITCODE -ne 0) { throw "No se pudo instalar PyInstaller." }

pyinstaller --noconfirm --clean --onefile --paths . --collect-all backend --collect-all alembic --add-data "backend/migrations/env.py;backend/migrations" --add-data "backend/migrations/versions;backend/migrations/versions" --collect-all uvicorn --collect-all fastapi --collect-all sqlalchemy --collect-all pydantic --collect-all pydantic_settings --collect-all pymysql --collect-all cryptography --collect-all openpyxl --name SyscontableBackend --distpath dist/backend --workpath build/backend backend/run_server.py
if ($LASTEXITCODE -ne 0) { throw "Falló la compilación del backend." }

# Verifica que el ejecutable incluye y puede leer las migraciones, sin tocar MySQL.
& .\dist\backend\SyscontableBackend.exe --migration-info
if ($LASTEXITCODE -ne 0) { throw "El backend empaquetado no pudo leer las migraciones." }

pyinstaller --noconfirm --clean --onefile --windowed --paths . --collect-all openpyxl --collect-all psutil --name Syscontable --distpath dist/desktop --workpath build/desktop --add-data "dist/backend/SyscontableBackend.exe;backend" desktop/main.py
if ($LASTEXITCODE -ne 0) { throw "Falló la compilación de escritorio." }

# Smoke test on the actual bundled Windows desktop, without starting MySQL.
$oldQtPlatform = $env:QT_QPA_PLATFORM
try {
    $env:QT_QPA_PLATFORM = "offscreen"
    $desktopCheck = Start-Process -FilePath ".\dist\desktop\Syscontable.exe" -ArgumentList "--package-check" -Wait -PassThru
    if ($desktopCheck.ExitCode -ne 0) { throw "El escritorio empaquetado no pudo cargar sus dependencias." }
    Write-Host "Dependencias del escritorio empaquetado verificadas."
} finally {
    $env:QT_QPA_PLATFORM = $oldQtPlatform
}

if (-not (Get-Command ISCC.exe -ErrorAction SilentlyContinue)) {
    throw "No se encontró ISCC.exe. Agrega la ruta de Inno Setup al PATH."
}
$env:SYSCONTABLE_VERSION = $Version
New-Item -ItemType Directory -Force dist/installer | Out-Null
ISCC.exe installer/Syscontable.iss
if ($LASTEXITCODE -ne 0) { throw "Falló la generación del instalador." }

