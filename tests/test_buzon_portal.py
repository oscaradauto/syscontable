import unittest
from urllib.parse import urlencode

from desktop.app.services.buzon_portal import (
    BUZON_SOL_URL, BUZON_AYUDA_URL, LOGIN_ORIGIN, LOGIN_PATH, LOGIN_RETURN_URL,
    is_login_url, is_sunat_https, allowed_subresource, login_script,
)


class BuzonPortalTests(unittest.TestCase):
    def test_permite_solo_https_sunat(self):
        for url in (BUZON_SOL_URL, BUZON_AYUDA_URL, LOGIN_ORIGIN):
            self.assertTrue(is_sunat_https(url))
        for url in (
            "http://buzon.sunat.gob.pe/", "https://sunat.gob.pe.evil.test",
            "https://evilsunat.gob.pe", "https://sunat.gob.pe@evil.test",
            "https://user:pass@sunat.gob.pe", "https://sunat.gob.pe:444",
            "file:///C:/secret.txt", "https://evil.test",
        ):
            self.assertFalse(is_sunat_https(url), url)
            self.assertFalse(allowed_subresource(url), url)
        self.assertTrue(allowed_subresource("blob:https://buzon.sunat.gob.pe/123"))
        self.assertFalse(allowed_subresource("blob:https://evil.test/123"))

    def test_login_exige_origen_ruta_y_destino_oficial(self):
        query = urlencode({"originalUrl": LOGIN_RETURN_URL, "state": "ficticio"})
        login = f"{LOGIN_ORIGIN}{LOGIN_PATH}?{query}"
        self.assertTrue(is_login_url(login))
        for url in (
            login.replace("https:", "http:", 1),
            login.replace("api-seguridad.sunat.gob.pe", "buzon.sunat.gob.pe", 1),
            login.replace("loginMenuSol?", "oauth2/token?"),
            login + "&originalUrl=https://evil.test/",
            LOGIN_ORIGIN + LOGIN_PATH + "?originalUrl=https://evil.test/",
            LOGIN_ORIGIN + LOGIN_PATH,
            login + "#fragments",
        ):
            self.assertFalse(is_login_url(url), url)

    def test_script_escapa_datos_y_no_solicita_ni_envia(self):
        script = login_script("20123456789", "USUARIO_TEST", 'clave"\\\nñ')
        self.assertIn('20123456789', script)
        self.assertIn('location.origin', script)
        self.assertIn('location.pathname', script)
        self.assertIn('return \'formulario\'', script)
        self.assertIn('clave\\"\\\\\\n\\u00f1', script)
        self.assertNotIn(".submit(", script)
        self.assertNotIn(".click(", script)
        self.assertNotIn("fetch(", script)
        self.assertNotIn("XMLHttpRequest", script)
        with self.assertRaises(ValueError):
            login_script("123", "test", "test")


if __name__ == "__main__":
    unittest.main()
