"""Files in the data volume: atomic writes, encrypted vault, backups, downloads."""

import datetime
import json
import os
import re
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken

DOWNLOAD_LIFETIME = 3600


def write(path, content):
    """Writes in one go, readable by the owner only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as f:
        f.write(content)
    os.replace(temporary, path)


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


class Vault:
    """Encrypted credentials and token (Fernet). The key lives outside the data volume."""

    def __init__(self, data_dir, key_file):
        self._path = data_dir / "vault.bin"
        self._key_file = key_file

    def _fernet(self):
        return Fernet(self._key_file.read_bytes().strip())

    def read(self):
        try:
            encrypted = self._path.read_bytes()
        except FileNotFoundError:
            return {}
        try:
            return json.loads(self._fernet().decrypt(encrypted))
        except (InvalidToken, ValueError):
            return {}  # key changed or damaged file: the user has to sign in again

    def write(self, content):
        write(self._path, self._fernet().encrypt(json.dumps(content).encode()))

    def erase(self):
        self._path.unlink(missing_ok=True)


class Backups:
    def __init__(self, data_dir):
        self._folder = data_dir / "backups"

    def create(self, kind, content):
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        name = f"{kind}-{stamp}.json"
        write_json(self._folder / name, content)
        return name

    def names(self):
        return sorted((p.name for p in self._folder.glob("*.json")), reverse=True)

    def read(self, name):
        if not re.fullmatch(r"[a-z0-9-]+\.json", name) or name not in self.names():
            raise ValueError("unknown backup")
        return read_json(self._folder / name, None)


class Downloads:
    """Temporary files served by /files/<token>, behind Cloudflare Access."""

    def __init__(self, data_dir):
        self._folder = data_dir / "temp"

    def purge(self):
        limit = time.time() - DOWNLOAD_LIFETIME
        for path in self._folder.glob("*"):
            if path.stat().st_mtime < limit:
                path.unlink(missing_ok=True)

    def add(self, name, content):
        self.purge()
        name = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:80]
        token = secrets.token_urlsafe(18)
        write(self._folder / f"{token}~{name}", content)
        return token

    def find(self, token):
        if not re.fullmatch(r"[A-Za-z0-9_-]{24}", token):
            return None
        self.purge()
        for path in self._folder.glob(f"{token}~*"):
            return path, path.name.split("~", 1)[1]
        return None
