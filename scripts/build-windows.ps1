$ErrorActionPreference = "Stop"
$version = "1.0.0"
python scripts/set_version.py $version
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -r requirements-desktop.txt
pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --collect-all backend --collect-all uvicorn --collect-all fastapi --collect-all sqlalchemy --collect-all pydantic --collect-all pydantic_settings --collect-all pymysql --collect-all cryptography --name SyscontableBackend --distpath dist/backend --workpath build/backend backend/run_server.py
pyinstaller --noconfirm --clean --onefile --windowed --paths . --name Syscontable --distpath dist/desktop --workpath build/desktop --add-data "dist/backend/SyscontableBackend.exe;backend" desktop/main.py
if (-not (Get-Command ISCC.exe -ErrorAction SilentlyContinue)) {
    throw "Instala Inno Setup 6 y agrega ISCC.exe al PATH."
}
$env:SYSCONTABLE_VERSION = $version
New-Item -ItemType Directory -Force dist/installer | Out-Null
ISCC.exe installer/Syscontable.iss
