from pathlib import Path
import re
import sys

version = sys.argv[1].removeprefix("v")
if not re.fullmatch(r"\d+\.\d+\.\d+", version):
    raise SystemExit("La versión debe tener el formato X.Y.Z")
Path("desktop/app/version.py").write_text(f'VERSION = "{version}"\n', encoding="utf-8")
print(f"Versión de compilación: {version}")
