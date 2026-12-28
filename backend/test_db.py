from sqlalchemy import text
from backend.app.core.database import engine


def test_connection():
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text("SELECT VERSION(), DATABASE(), USER()")
            )

            version, database, user = result.fetchone()

            print("===================================")
            print("CONEXION MYSQL EXITOSA")
            print("===================================")
            print(f"MySQL Version: {version}")
            print(f"Base de datos: {database}")
            print(f"Usuario: {user}")
            print("===================================")

    except Exception as error:
        print("ERROR AL CONECTAR CON MYSQL")
        print(f"Detalle: {error}")


if __name__ == "__main__":
    test_connection()