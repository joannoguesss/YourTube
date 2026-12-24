"""Password and network rules. The app never answers addresses outside the local network."""

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import time
from pathlib import Path

COOKIE_NAME = "yourtube_session"
SESSION_LIFETIME = 30 * 24 * 3600
MIN_PASSWORD_LENGTH = 8
MAX_FAILURES = 5
LOCK_SECONDS = 60
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}

LAN_NETWORKS = [
    ipaddress.ip_network(network)
    for network in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")
]


def is_local_address(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return parsed.version == 4 and any(parsed in network for network in LAN_NETWORKS)


def is_allowed_host(header: str, lan: bool) -> bool:
    """Reject unknown host names, which stops DNS tricks and public tunnels."""
    host = re.sub(r":\d+$", "", header.strip().lower())
    if host in ("localhost", "127.0.0.1"):
        return True
    return lan and (is_local_address(host) or host == socket.gethostname().lower())


class PasswordStore:
    def __init__(self, path: Path):
        self.path = path

    def exists(self) -> bool:
        return self.path.is_file()

    def save(self, password: str) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")
        salt = secrets.token_bytes(16)
        content = json.dumps({"salt": salt.hex(), "hash": self._hash(password, salt).hex()})
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.unlink(missing_ok=True)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(content)
        temporary.replace(self.path)

    def matches(self, password: str) -> bool:
        stored = json.loads(self.path.read_text())
        actual = self._hash(password, bytes.fromhex(stored["salt"]))
        return hmac.compare_digest(actual, bytes.fromhex(stored["hash"]))

    @staticmethod
    def _hash(password: str, salt: bytes) -> bytes:
        return hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)


class Sessions:
    """Signed-in devices. Kept in memory, so restarting the app signs everyone out."""

    def __init__(self):
        self._tokens: dict[str, float] = {}

    def create(self) -> str:
        now = time.time()
        self._tokens = {token: expiry for token, expiry in self._tokens.items() if expiry > now}
        token = secrets.token_urlsafe(32)
        self._tokens[token] = now + SESSION_LIFETIME
        return token

    def is_valid(self, token: str | None) -> bool:
        return bool(token) and self._tokens.get(token, 0) > time.time()


class LoginLimiter:
    def __init__(self):
        self._failures: dict[str, tuple[int, float]] = {}

    def is_locked(self, address: str) -> bool:
        count, last = self._failures.get(address, (0, 0.0))
        if time.time() - last > LOCK_SECONDS:
            self._failures.pop(address, None)
            return False
        return count >= MAX_FAILURES

    def attempt(self, address: str) -> None:
        """Count the attempt before checking it, so parallel guesses are counted too."""
        count, _ = self._failures.get(address, (0, 0.0))
        self._failures[address] = (count + 1, time.time())

    def succeed(self, address: str) -> None:
        self._failures.pop(address, None)
