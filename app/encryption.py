import os
from pathlib import Path

from cryptography.fernet import Fernet

KEY_FILE = Path("data/.server_key")


class ServerEncryption:
    """Fernet wrapper — encrypts blobs at rest in SQLite.

    Key source (priority):
      1. DRAGONEGG_KEY env var
      2. data/.server_key file (auto-generated on first run)
    """

    def __init__(self) -> None:
        raw = os.environ.get("DRAGONEGG_KEY", "").strip()
        if raw:
            self._fernet = Fernet(raw.encode())
            return

        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        if KEY_FILE.exists():
            raw = KEY_FILE.read_text().strip()
        else:
            raw = Fernet.generate_key().decode()
            KEY_FILE.write_text(raw)
            KEY_FILE.chmod(0o600)

        self._fernet = Fernet(raw.encode())

    def encrypt(self, data: bytes) -> bytes:
        return self._fernet.encrypt(data)

    def decrypt(self, token: bytes) -> bytes:
        return self._fernet.decrypt(token)
