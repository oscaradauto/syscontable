# Ejecuta migraciones y pruebas de integración exclusivamente en syscontable_test.
$ErrorActionPreference = "Stop"

$previousDatabaseName = $env:DATABASE_NAME
$previousAppEnv = $env:APP_ENV

try {
    $env:DATABASE_NAME = "syscontable_test"
    $env:APP_ENV = "test"

    Write-Host "Base de datos objetivo: $env:DATABASE_NAME" -ForegroundColor Cyan
    Write-Host "Entorno: $env:APP_ENV" -ForegroundColor Cyan

    python -c "from backend.app.core.database import engine; assert engine.url.database == 'syscontable_test', 'Base de datos no permitida'; print('Conexión configurada para syscontable_test')"
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo validar la conexión a syscontable_test."
    }

    Write-Host "Aplicando migraciones en syscontable_test..." -ForegroundColor Cyan
    python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw "Falló la migración de syscontable_test. No se ejecutaron las pruebas."
    }

    Write-Host "Ejecutando pruebas de integración MySQL..." -ForegroundColor Cyan
    python -m unittest tests.test_comprobantes_integration_mysql -v
    if ($LASTEXITCODE -ne 0) {
        throw "Las pruebas de integración finalizaron con errores."
    }
}
finally {
    $env:DATABASE_NAME = $previousDatabaseName
    $env:APP_ENV = $previousAppEnv
}
