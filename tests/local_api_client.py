"""HTTP client for isolated tests: a fictitious local key, no profile files."""
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app.core.local_auth import KEY_HEADER

TEST_KEY = "a" * 64


class LocalTestClient(TestClient):
    def __init__(self, app, *, authorized=True, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        if authorized:
            headers[KEY_HEADER] = TEST_KEY
        kwargs.setdefault("base_url", "http://127.0.0.1:8000")
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, headers=headers, **kwargs)

    def request(self, *args, **kwargs):
        # The real middleware still checks host, peer and the exact header.
        # Only the per-user file read is replaced.
        with patch("backend.app.main.get_local_api_key", return_value=TEST_KEY):
            return super().request(*args, **kwargs)
