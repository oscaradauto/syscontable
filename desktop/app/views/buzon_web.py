"""Navegador SOL integrado: una instancia privada por empresa y por sesión."""
from pathlib import Path
from time import monotonic
from uuid import uuid4

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QVBoxLayout, QWidget
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from desktop.app.services.buzon_inbox import (
    InboxError, cancel_script, is_inbox_frame, poll_script, start_script,
)
from desktop.app.services.buzon_portal import (
    BUZON_SOL_URL, allowed_subresource, is_login_url, is_sunat_https, login_script,
)


class SunatRequestFilter(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if not allowed_subresource(info.requestUrl().toString()):
            info.block(True)


class SunatPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        text = url.toString()
        if is_main_frame:
            return (is_sunat_https(text) or text == "about:blank"
                    or (text.startswith("blob:") and is_sunat_https(text[5:])))
        return allowed_subresource(text)

    def javaScriptConsoleMessage(self, level, message, line_number, source_id):
        # No propagar a consola datos de formularios ni URLs de sesión del portal.
        pass

    def chooseFiles(self, mode, old_files, accepted_mime_types):
        # El visor del buzón no ofrece subida de archivos locales a SUNAT.
        return []


class BuzonWeb(QWidget):
    url_changed = Signal(bool)
    loaded = Signal(bool)
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._closed = False
        self._inbox_request = None
        self._inbox_timer = QTimer(self)
        self._inbox_timer.setInterval(250)
        self._inbox_timer.timeout.connect(self._poll_inbox)
        # Perfil sin nombre = off-the-record. No comparte cookies con el
        # navegador externo ni con otros RUC. El perfil debe vivir más que su página.
        self.profile = QWebEngineProfile(QApplication.instance())
        self._interceptor = SunatRequestFilter(self.profile)
        self.profile.setUrlRequestInterceptor(self._interceptor)
        self.web = QWebEngineView(self)
        self.page = SunatPage(self.profile, self.web)
        self.web.setPage(self.page)
        self.web.destroyed.connect(self.profile.deleteLater)
        settings = self.page.settings()
        for attribute in (
            "JavascriptCanAccessClipboard", "JavascriptCanPaste",
            "LocalContentCanAccessRemoteUrls", "LocalContentCanAccessFileUrls",
            "AllowRunningInsecureContent", "HyperlinkAuditingEnabled",
            "JavascriptCanOpenWindows",
        ):
            settings.setAttribute(getattr(QWebEngineSettings.WebAttribute, attribute), False)
        self.page.certificateError.connect(lambda error: error.rejectCertificate())
        self.page.newWindowRequested.connect(self._open_new_window)
        self.profile.downloadRequested.connect(self._download)
        self.web.urlChanged.connect(self._url_changed)
        self.web.loadFinished.connect(self.loaded.emit)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.web)

    def open_portal(self):
        if not self._closed:
            self.web.setUrl(QUrl(BUZON_SOL_URL))

    def _url_changed(self, url):
        self.cancel_inbox()
        self.url_changed.emit(not self._closed and is_login_url(url.toString()))

    def is_login(self):
        return not self._closed and is_login_url(self.web.url().toString())

    def populate(self, ruc, usuario, clave, callback):
        if not self.is_login():
            callback("origen")
            return
        # Mundo aislado: no se instala un script persistente en el navegador.
        # El código verifica nuevamente el origen, la ruta y los controles.
        self.page.runJavaScript(login_script(ruc, usuario, clave), 1, callback)

    def _find_inbox_frame(self):
        # Qt 6.8+ permite acceder al marco real del buzón sin extraer cookies.
        # No consultar desde frames ambiguos ni desde el portal de autenticación.
        if self._closed or self.is_login() or not hasattr(self.page, "mainFrame"):
            return None
        frames = [self.page.mainFrame()]
        matches = []
        for _ in range(128):
            if not frames:
                return matches[0] if len(matches) == 1 else None
            frame = frames.pop()
            if not frame.isValid():
                continue
            if is_inbox_frame(frame.url().toString()):
                matches.append(frame)
            frames.extend(frame.children())
        return None

    def request_inbox(self, tipo, page, subject, callback):
        self.cancel_inbox()
        ticket = uuid4().hex
        try:
            script = start_script(ticket, tipo, page, subject)
            frame = self._find_inbox_frame()
            if frame is None:
                callback(None, "Abre el Buzón SOL dentro del visor y verifica la empresa. "
                               "Si persiste, actualiza PySide6 (6.8 o superior).")
                return
            state = {
                "ticket": ticket, "frame": frame, "callback": callback,
                "expires": monotonic() + 15, "waiting": True,
            }
            self._inbox_request = state
            self._inbox_timer.start()

            def started(result):
                if self._inbox_request is not state:
                    return
                if result != "iniciado":
                    self._finish_inbox(None, "No se reconoció el contexto web del buzón.")
                else:
                    state["waiting"] = False

            frame.runJavaScript(script, 1, started)
        except (InboxError, RuntimeError, TypeError, AttributeError):
            if self._inbox_request is not None:
                self._finish_inbox(None, "No se pudo iniciar la consulta del buzón.")
            else:
                callback(None, "No se pudo iniciar la consulta del buzón.")

    def _poll_inbox(self):
        state = self._inbox_request
        if state is None:
            self._inbox_timer.stop()
            return
        frame = state["frame"]
        try:
            if monotonic() >= state["expires"]:
                self._finish_inbox(None, "La consulta venció. Verifica la sesión SOL y reintenta.")
                return
            if not frame.isValid() or not is_inbox_frame(frame.url().toString()):
                self._finish_inbox(None, "El contexto web cambió. Vuelve al portal.")
                return
            if state["waiting"]:
                return
            state["waiting"] = True

            def received(result):
                if self._inbox_request is not state:
                    return
                state["waiting"] = False
                if result == "pendiente":
                    return
                if isinstance(result, str) and result.startswith("ok:"):
                    self._finish_inbox(result[3:], None)
                else:
                    self._finish_inbox(None, "SUNAT no devolvió el listado esperado. "
                                             "Verifica la sesión en el portal.")

            frame.runJavaScript(poll_script(state["ticket"]), 1, received)
        except (RuntimeError, TypeError, AttributeError):
            self._finish_inbox(None, "El contexto web del buzón ya no está disponible.")

    def _finish_inbox(self, data, error):
        state = self._inbox_request
        self.cancel_inbox()
        if state is not None and not self._closed:
            state["callback"](data, error)

    def cancel_inbox(self):
        state, self._inbox_request = self._inbox_request, None
        self._inbox_timer.stop()
        if state is not None:
            try:
                frame = state["frame"]
                if frame.isValid() and is_inbox_frame(frame.url().toString()):
                    frame.runJavaScript(cancel_script(state["ticket"]), 1)
            except (RuntimeError, TypeError, AttributeError):
                pass

    def back(self):
        if not self._closed:
            self.web.back()

    def reload(self):
        if not self._closed:
            self.web.reload()

    def _open_new_window(self, request):
        if (not self._closed and request.isUserInitiated()
                and (is_sunat_https(request.requestedUrl().toString())
                     or (request.requestedUrl().toString().startswith("blob:")
                         and allowed_subresource(request.requestedUrl().toString())))):
            request.openIn(self.page)

    def _download(self, download):
        # No se descargan documentos sin una elección explícita del usuario.
        if self._closed or not allowed_subresource(download.url().toString()):
            download.cancel()
            return
        suggestion = Path(download.suggestedFileName().replace("\\", "/")).name
        path, _ = QFileDialog.getSaveFileName(
            self, "Guardar adjunto SUNAT", str(Path.home() / (suggestion or "adjunto.pdf"))
        )
        if not path or self._closed:
            download.cancel()
            return
        selected = Path(path)
        download.setDownloadDirectory(str(selected.parent))
        download.setDownloadFileName(selected.name)
        download.accept()
        self.message.emit("Descarga iniciada en la ubicación que seleccionaste.")

    def close_session(self):
        if self._closed:
            return
        self._closed = True
        self.cancel_inbox()
        self.web.stop()
        self.profile.cookieStore().deleteAllCookies()
        self.web.setUrl(QUrl("about:blank"))
        self.hide()
        self.deleteLater()
