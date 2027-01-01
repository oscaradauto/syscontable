"""Cuentas por cobrar y pagar: consulta histórica y liquidación local confirmada."""
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QDate, QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateEdit, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget)

from desktop.app.services.cartera_export import COLUMNAS, MONTOS, guardar_cartera, valor
from desktop.app.views.comprobante_import_view import _ApiTask
from desktop.app.views.libro_diario_view import _item, _tabla, _texto
from desktop.app.views.plan_contable_view import abrir_plan_contable

PAGE=150


def dinero(n):
    return f"{Decimal(n):,.2f}"


def fecha_iso(widget):
    return widget.date().toString("yyyy-MM-dd")


def fecha_widget():
    w=QDateEdit(QDate.currentDate())
    w.setDisplayFormat("dd/MM/yyyy")
    w.setCalendarPopup(True)
    w.setMaximumDate(QDate.currentDate())
    return w


class MovimientoDialog(QDialog):
    """El usuario elige fecha, cuenta y monto; confirma antes de enviar a API local."""
    def __init__(self, fila, cuentas, cobro, parent=None, reverso=None):
        super().__init__(parent)
        self.fila, self.reverso, self.cobro=fila,reverso,cobro
        self.setWindowTitle("Reversar movimiento" if reverso else "Registrar "+("cobro" if cobro else "pago"))
        self.resize(650,330)
        root=QVBoxLayout(self)
        header=QLabel()
        _texto(header, f"{valor(fila,'comprobante')} · {fila['razon_social']}\nSaldo pendiente S/ {dinero(fila['saldo'])}")
        root.addWidget(header)
        form=QFormLayout()
        self.fecha=fecha_widget()
        self.fecha.setMinimumDate(QDate.fromString(fila["ultima_fecha"],"yyyy-MM-dd"))
        form.addRow("Fecha de operación:",self.fecha)
        self.importe=QLineEdit(str(reverso["importe"] if reverso else fila["saldo"]))
        self.importe.setMaxLength(16)
        self.importe.setReadOnly(bool(reverso))
        form.addRow("Importe PEN:",self.importe)
        self.cuenta=QComboBox()
        if reverso:
            self.cuenta.addItem(f"{reverso['cuenta']} · {reverso['nombre']}",reverso["cuenta"])
            self.cuenta.setEnabled(False)
        else:
            self.cuenta.addItem("Selecciona cuenta de efectivo...",None)
            for c in cuentas:
                self.cuenta.addItem(f"{c['codigo']} · {c['nombre']}",c["codigo"])
        form.addRow("Cuenta de efectivo:",self.cuenta)
        self.referencia=QLineEdit()
        self.referencia.setMaxLength(120)
        self.referencia.setPlaceholderText("Motivo del reverso" if reverso else "N.º operación o referencia del pago")
        form.addRow("Referencia:",self.referencia)
        root.addLayout(form)
        self.nota=QLabel()
        _texto(self.nota,"Solo registra el movimiento local ya realizado. No ordena transferencias ni envía datos a SUNAT.")
        root.addWidget(self.nota)
        buttons=QHBoxLayout()
        self.confirmar=QPushButton("Confirmar reverso" if reverso else "Confirmar "+("cobro" if cobro else "pago"))
        self.confirmar.setObjectName("primary")
        self.confirmar.clicked.connect(self._confirmar)
        cancelar=QPushButton("Cancelar")
        cancelar.clicked.connect(self.reject)
        buttons.addWidget(self.confirmar,1)
        buttons.addWidget(cancelar)
        root.addLayout(buttons)
        self.payload=None

    def _confirmar(self):
        try:
            n=Decimal(self.importe.text().strip())
            if not n.is_finite() or n<=0 or n!=n.quantize(Decimal("0.01")) or (
                not self.reverso and n>Decimal(self.fila["saldo"])):
                raise ValueError()
        except (InvalidOperation,ValueError):
            self.nota.setText("Ingresa un importe positivo, hasta dos decimales y que no supere el saldo.")
            return
        code=self.cuenta.currentData()
        ref=self.referencia.text().strip()
        if not code or not ref:
            self.nota.setText("Selecciona la cuenta de efectivo e ingresa la referencia.")
            return
        efectivo_debe=self.cobro != bool(self.reverso)
        de,ha=(code,self.fila["cuenta"]) if efectivo_debe else (self.fila["cuenta"],code)
        if QMessageBox.question(self,"Confirmación contable",
                f"Fecha: {self.fecha.date().toString('dd/MM/yyyy')}\nDebe {de}: S/ {dinero(n)}\nHaber {ha}: S/ {dinero(n)}\n"
                "Se registrará un asiento local inmutable. ¿Confirmar?") != QMessageBox.StandardButton.Yes:
            return
        self.payload=dict(fecha=fecha_iso(self.fecha), referencia=ref,version=self.fila["version"],
                          solicitud=str(uuid4()),confirmado=True)
        if not self.reverso:
            self.payload.update(importe=format(n,".2f"),cuenta_efectivo=code)
        self.accept()


class CarteraView(QWidget):
    busy_changed=Signal(bool)
    def __init__(self,empresa_id,api,operacion,parent=None):
        super().__init__(parent)
        self.empresa_id,self.api,self.operacion=empresa_id,api,operacion
        self.cobro=operacion=="VENTA"
        self._resultado=None
        self._filas=[]
        self._page=0
        self._task=None
        self._detalle=None
        self._pending=None
        root=QVBoxLayout(self)
        root.setContentsMargins(24,18,24,18)
        root.setSpacing(10)
        title=QLabel("Cuentas por cobrar" if self.cobro else "Cuentas por pagar")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        note=QLabel()
        _texto(note,"Solo comprobantes con asiento en Libro Diario. Saldos en PEN calculados con cobros y pagos registrados localmente.")
        root.addWidget(note)
        bar=QHBoxLayout()
        bar.addWidget(QLabel("Saldo al:"))
        self.al=fecha_widget()
        bar.addWidget(self.al)
        self.consultar=QPushButton("Consultar cartera")
        self.consultar.setObjectName("primary")
        bar.addWidget(self.consultar)
        self.buscar=QLineEdit()
        self.buscar.setPlaceholderText("Buscar RUC, nombre o comprobante")
        bar.addWidget(self.buscar,1)
        self.estado=QComboBox()
        self.estado.addItems(["Todos","Pendientes (incl. parciales)","Vencidos","Liquidados"])
        bar.addWidget(self.estado)
        root.addLayout(bar)
        self.resumen=QLabel()
        _texto(self.resumen,"Consulta la cartera de la empresa.")
        self.resumen.setObjectName("summary")
        root.addWidget(self.resumen)
        self.table=_tabla([label for _,label,_ in COLUMNAS],[width for _,_,width in COLUMNAS])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._sync)
        self.table.itemDoubleClicked.connect(lambda *_: self._historial())
        root.addWidget(self.table,1)
        self.message=QLabel()
        _texto(self.message,"")
        root.addWidget(self.message)
        actions=QHBoxLayout()
        self.registrar=QPushButton("Registrar "+("cobro" if self.cobro else "pago"))
        self.registrar.setObjectName("primary")
        self.historial=QPushButton("Ver movimientos")
        self.plan=QPushButton("Plan contable")
        self.exportar=QPushButton("Exportar Excel")
        for w in (self.registrar,self.historial,self.plan,self.exportar):
            actions.addWidget(w)
        actions.addStretch()
        self.prev=QPushButton("Anterior")
        self.page=QLabel()
        self.next=QPushButton("Siguiente")
        for w in (self.prev,self.page,self.next):
            actions.addWidget(w)
        root.addLayout(actions)
        self.al.dateChanged.connect(self.invalidar)
        self.consultar.clicked.connect(self.cargar)
        self.buscar.textChanged.connect(self._filtrar)
        self.estado.currentIndexChanged.connect(self._filtrar)
        self.registrar.clicked.connect(self._registrar)
        self.historial.clicked.connect(self._historial)
        self.plan.clicked.connect(self._plan)
        self.exportar.clicked.connect(self._exportar)
        self.prev.clicked.connect(lambda: self._nav(-1))
        self.next.clicked.connect(lambda: self._nav(1))
        self._render()

    @property
    def is_busy(self):
        return self._task is not None

    def invalidar(self,*_):
        if self.is_busy:
            return
        self._resultado=None
        self._filas=[]
        self._detalle=None
        self._page=0
        self.resumen.setText("Consulta la cartera de la empresa.")
        self.message.clear()
        self._render()

    def _seleccion(self):
        row=self.table.currentRow()
        i=self._page*PAGE+row
        return self._filas[i] if row>=0 and self.table.selectedItems() and i<len(self._filas) else None

    def _sync(self,*_):
        libre=not self.is_busy
        f=self._seleccion()
        for w in (self.al,self.buscar,self.estado,self.table,self.plan,self.consultar):
            w.setEnabled(libre)
        hoy=self.al.date()==QDate.currentDate()
        self.registrar.setEnabled(bool(libre and f and hoy and Decimal(f["saldo"])>0 and self._resultado["cuentas"]))
        self.historial.setEnabled(bool(libre and f))
        self.exportar.setEnabled(bool(libre and self._filas))
        self.prev.setEnabled(libre and self._page>0)
        self.next.setEnabled(libre and (self._page+1)*PAGE<len(self._filas))
        self.page.setText(f"{len(self._filas)} · {self._page+1}/{max(1,(len(self._filas)+PAGE-1)//PAGE)}")

    def _filtrar(self,*_):
        q=self.buscar.text().strip().casefold()
        ind=self.estado.currentIndex()
        self._filas=[]
        for f in self._resultado["filas"] if self._resultado else []:
            if q not in f"{valor(f,'comprobante')} {f['contraparte']} {f['razon_social']}".casefold():
                continue
            if (ind==1 and f["estado"]=="LIQUIDADO") or (ind==2 and not f["vencido"]) or (ind==3 and f["estado"]!="LIQUIDADO"):
                continue
            self._filas.append(f)
        self._page=0
        if self._resultado:
            s=[sum((Decimal(f[k]) for f in self._filas),Decimal(0)) for k in MONTOS]
            venc=sum((Decimal(f["saldo"]) for f in self._filas if f["vencido"]),Decimal(0))
            self.resumen.setText(f"{len(self._filas)} comprobantes · Reconocido S/ {dinero(s[0])} · Liquidado S/ {dinero(s[1])} · Pendiente S/ {dinero(s[2])} · Vencido S/ {dinero(venc)}")
        self._render()

    def _render(self):
        self.table.clearSelection()
        self.table.clearContents()
        rows=self._filas[self._page*PAGE:(self._page+1)*PAGE]
        self.table.setRowCount(len(rows))
        for i,f in enumerate(rows):
            for j,(k,_,_) in enumerate(COLUMNAS):
                v=valor(f,k)
                item=_item(dinero(v) if k in MONTOS else v)
                if k in MONTOS:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                if k == "estado":
                    item.setForeground(QColor("#ffd18b" if f["vencido"] else "#76e0b3" if f["estado"]=="LIQUIDADO" else "#9acbff"))
                self.table.setItem(i,j,item)
        self._sync()

    def _nav(self,n):
        self._page+=n
        self._render()

    def _start(self,fn,done):
        self._task=_ApiTask(fn)
        self._task.signals.result.connect(done)
        self._task.signals.error.connect(self._error)
        self._sync()
        self.busy_changed.emit(True)
        QThreadPool.globalInstance().start(self._task)

    def _finish(self):
        self._task=None
        self._sync()
        self.busy_changed.emit(False)

    @Slot(str)
    def _error(self,msg):
        self._finish()
        # Una escritura pudo confirmarse aunque se pierda la respuesta.
        # Invalidar la vista: no permitir reintentar con saldo obsoleto.
        self.invalidar()
        self.message.setText(msg+" · Vuelve a consultar la cartera antes de continuar.")
        self._pending=None

    def cargar(self):
        if self.is_busy:
            return
        self.invalidar()
        al=fecha_iso(self.al)
        self.message.setText("Consultando cartera local...")
        self._start(lambda:self.api.consultar_cartera(self.empresa_id,self.operacion,al),self._loaded)

    @Slot(object)
    def _loaded(self,r):
        self._finish()
        if not isinstance(r,dict) or r.get("empresa_id")!=self.empresa_id or r.get("operacion")!=self.operacion or r.get("al")!=fecha_iso(self.al):
            self.message.setText("Respuesta no corresponde a empresa, operación o fecha.")
            return
        self._resultado=r
        self._filtrar()
        self.message.setText("Para registrar movimientos consulta al día de hoy." if self.al.date()!=QDate.currentDate()
                             else "Registra las cuentas de efectivo (grupo 10) en Plan contable para poder registrar movimientos."
                             if not r["cuentas"] else "")

    def _plan(self):
        if not self.is_busy:
            abrir_plan_contable(self,self.empresa_id,self.api)
            self.cargar()

    def _registrar(self):
        f=self._seleccion()
        if self.is_busy or not f or self.al.date()!=QDate.currentDate() or not self._resultado["cuentas"] or Decimal(f["saldo"])<=0:
            return
        dialog=MovimientoDialog(f,self._resultado["cuentas"],self.cobro,self)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self._enviar(f,dialog.payload)

    def _enviar(self,f,payload,reverso=None):
        self.message.setText("Registrando movimiento local...")
        self._pending=f["asiento_id"]
        self._start(lambda:self.api.registrar_cartera(self.empresa_id,f["asiento_id"],payload,reverso),self._guardado)

    @Slot(object)
    def _guardado(self,r):
        self._finish()
        if not isinstance(r,dict) or r.get("empresa_id")!=self.empresa_id or r.get("asiento_id")!=self._pending:
            self.invalidar()
            self.message.setText("Respuesta inesperada. Consulta de nuevo; no repitas el movimiento.")
            return
        self._pending=None
        QMessageBox.information(self,"Cartera",f"Movimiento CP-{r['movimiento_id']} registrado en Libro Diario local.")
        self.cargar()

    def _historial(self):
        f=self._seleccion()
        if not f or self.is_busy:
            return
        self._detalle=f["asiento_id"]
        al=fecha_iso(self.al)
        self._start(lambda:self.api.detalle_cartera(self.empresa_id,f["asiento_id"],al),self._mostrar_historial)

    @Slot(object)
    def _mostrar_historial(self,r):
        self._finish()
        if not isinstance(r,dict) or r.get("empresa_id")!=self.empresa_id or r.get("al")!=fecha_iso(self.al) or r.get("fila",{}).get("asiento_id")!=self._detalle:
            self.message.setText("Respuesta de historial no válida.")
            return
        f=r["fila"]
        dialog=QDialog(self)
        dialog.setWindowTitle("Historial de movimientos")
        dialog.resize(950,460)
        layout=QVBoxLayout(dialog)
        label=QLabel()
        _texto(label,f"{valor(f,'comprobante')} · {f['razon_social']} · Saldo S/ {dinero(f['saldo'])}")
        layout.addWidget(label)
        table=_tabla(["Asiento","Fecha","Importe PEN","Cuenta","Referencia","Estado"],[100,110,125,100,260,150])
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        ms=r["movimientos"]
        table.setRowCount(len(ms))
        for i,m in enumerate(ms):
            estado=("Reverso de CP-"+str(m["reverso_de"]) if m["reverso_de"] else
                    "Revertido" if m["revertido"] else "Registrado")
            for j,v in enumerate((f"CP-{m['id']}",m["fecha"],dinero(m["importe"]),m["cuenta"],m["referencia"],estado)):
                table.setItem(i,j,_item(v))
        layout.addWidget(table,1)
        reversar=QPushButton("Reversar movimiento seleccionado")
        cerrar=QPushButton("Cerrar")
        layout.addWidget(reversar)
        layout.addWidget(cerrar)
        def sync():
            row=table.currentRow()
            reversar.setEnabled(bool(self.al.date()==QDate.currentDate() and row>=0 and table.selectedItems()
                and not ms[row]["reverso_de"] and not ms[row]["revertido"]))
        elegida=[]
        def elegir():
            if reversar.isEnabled():
                elegida.append(ms[table.currentRow()])
                dialog.accept()
        table.itemSelectionChanged.connect(sync)
        reversar.clicked.connect(elegir)
        cerrar.clicked.connect(dialog.reject)
        sync()
        dialog.exec()
        if elegida:
            m=elegida[0]
            d=MovimientoDialog(f,[],self.cobro,self,reverso=m)
            if d.exec()==QDialog.DialogCode.Accepted:
                self._enviar(f,d.payload,m["id"])
        else:
            self.cargar()

    def _exportar(self):
        if self.is_busy or not self._resultado or not self._filas:
            return
        r,filas=self._resultado,list(self._filas)
        path,_=QFileDialog.getSaveFileName(self,"Exportar cartera",f"Cartera_{r['ruc']}_{self.operacion}_{r['al']}.xlsx","Excel (*.xlsx)")
        if path:
            if Path(path).suffix.lower()!=".xlsx":
                path+=".xlsx"
            self._start(lambda:guardar_cartera(path,r,filas),self._exportado)

    @Slot(object)
    def _exportado(self,_):
        self._finish()
        self.message.setText("Cartera exportada a Excel.")
