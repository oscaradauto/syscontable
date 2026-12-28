import unittest

from backend.app.services.sunat_oauth_service import TOKEN_CONFIG


class SunatOAuthConfigTests(unittest.TestCase):
    def test_sire_uses_password_grant_and_sire_scope(self):
        config = TOKEN_CONFIG["sire"]
        self.assertEqual(config["grant_type"], "password")
        self.assertEqual(config["scope"], "https://api-sire.sunat.gob.pe")
        self.assertTrue(config["requires_sol"])

    def test_gre_uses_password_grant_and_cpe_scope(self):
        config = TOKEN_CONFIG["gre"]
        self.assertEqual(config["grant_type"], "password")
        self.assertEqual(config["scope"], "https://api-cpe.sunat.gob.pe")
        self.assertTrue(config["requires_sol"])

    def test_integrated_cpe_query_uses_client_credentials(self):
        config = TOKEN_CONFIG["consulta_cpe"]
        self.assertEqual(config["grant_type"], "client_credentials")
        self.assertEqual(
            config["scope"],
            "https://api.sunat.gob.pe/v1/contribuyente/contribuyentes",
        )
        self.assertFalse(config["requires_sol"])


if __name__ == "__main__":
    unittest.main()
