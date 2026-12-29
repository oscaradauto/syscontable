from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from backend.app.models import Base, Comprobante


def test_comprobante_registrado_en_metadata():
    assert "comprobantes" in Base.metadata.tables
    assert Comprobante.__tablename__ == "comprobantes"


def test_comprobante_tiene_relacion_con_empresa():
    foreign_keys = [
        constraint
        for constraint in Comprobante.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    ]

    assert any(
        foreign_key.target_fullname == "empresas.id"
        for constraint in foreign_keys
        for foreign_key in constraint.elements
    )


def test_comprobante_evitar_duplicados_por_empresa_y_documento():
    unique_constraints = [
        constraint
        for constraint in Comprobante.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        tuple(column.name for column in constraint.columns)
        == (
            "empresa_id",
            "tipo_operacion",
            "tipo_comprobante",
            "serie",
            "numero",
        )
        for constraint in unique_constraints
    )


def test_comprobante_limita_valores_de_operacion_origen_y_estado():
    checks = [
        constraint.sqltext
        for constraint in Comprobante.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    assert any("VENTA" in str(check) and "COMPRA" in str(check) for check in checks)
    assert any("MANUAL" in str(check) and "XML" in str(check) for check in checks)
    assert any("REGISTRADO" in str(check) and "CONCILIADO" in str(check) for check in checks)


def test_comprobante_usa_importes_decimales():
    assert str(Comprobante.__table__.c.importe_total.type) == "NUMERIC(14, 2)"
    assert str(Comprobante.__table__.c.tipo_cambio.type) == "NUMERIC(14, 6)"
