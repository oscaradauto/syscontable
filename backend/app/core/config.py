from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


# El escritorio inicia el backend con cwd en la carpeta de instalación.
# En desarrollo, cwd normalmente es la raíz del repositorio.
ENV_FILE = Path.cwd() / ".env"


class Settings(BaseSettings):

    APP_NAME: str = "Syscontable"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    APP_VERSION: str = "0.1.0"

    # Configuración de MySQL
    DATABASE_HOST: str = "127.0.0.1"
    DATABASE_PORT: int = 3306
    DATABASE_NAME: str = "syscontable"
    DATABASE_USER: str = "syscontable_user"
    DATABASE_PASSWORD: str = ""

    # La clave debe generarse y mantenerse fuera del repositorio.
    SECRET_ENCRYPTION_KEY: str = ""

    # Configuración API
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000

    # Compatibilidad con .env anteriores. Esta rama bloquea los envíos
    # independientemente de estas banderas.
    SIRE_ENVIO_HABILITADO: bool = False
    SIRE_CARGA_HABILITADA: bool = False

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
