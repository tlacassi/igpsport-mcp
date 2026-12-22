"""iGPSPORT sign-in: reuses the token, signs in again once, never in a loop.

- The token (7 days) is reused until 5 minutes before it expires.
- Password rejected: no further attempt until the credentials are entered again.
- Network or server failure: 15-minute pause.
- Safety net: at most 4 automatic sign-ins per hour.

The refresh token returned by iGPSPORT is neither used nor stored.
"""

import base64
import json
import threading
import time

import requests

from . import storage

LOGIN_ENDPOINT = "https://prod.en.igpsport.com/service/auth/account/login"
MARGIN = 300
PAUSE = 900
MAX_PER_HOUR = 4
TIMEOUT = 30


class ApiError(Exception):
    """Error whose message can be shown to the user (never contains a secret)."""


class LoginRequired(ApiError):
    pass


class CredentialsRejected(ApiError):
    pass


def claims(token):
    """JWT content without signature verification (only used to read exp and memberid)."""
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


def sign_in(email, password, post=requests.post):
    """A single sign-in request. Returns (token, expiry as Unix seconds)."""
    try:
        response = post(LOGIN_ENDPOINT, timeout=TIMEOUT, allow_redirects=False,
                        json={"appId": "igpsport-web", "username": email, "password": password})
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ApiError(f"iGPSPORT unreachable ({type(exc).__name__})") from None
    if response.status_code >= 500 or response.status_code == 429 or not isinstance(body, dict):
        raise ApiError(f"iGPSPORT unavailable (HTTP {response.status_code})")
    data = body.get("data")
    token = data.get("access_token") if isinstance(data, dict) else None
    if not token:
        # The server message is not repeated: it could echo what was sent.
        raise CredentialsRejected(f"sign-in refused by iGPSPORT (code {body.get('code')})")
    expiry = claims(token).get("exp") or time.time() + int(data.get("expires_in") or 3600)
    return token, int(expiry)


class SessionManager:
    def __init__(self, config, post=requests.post, now=time.time):
        self.config = config
        self.vault = storage.Vault(config.data_dir, config.key_file)
        self._state_path = config.data_dir / "session.json"
        self._post = post
        self._now = now
        self._lock = threading.RLock()

    # --- state ---------------------------------------------------------------
    def _state(self):
        return storage.read_json(self._state_path, {})

    def _record(self, **fields):
        state = self._state()
        state.update(fields)
        storage.write_json(self._state_path, state)

    def _message(self, reason):
        return f"{reason}. Open {self.config.login_url} to check the connection."

    def status(self):
        state, vault = self._state(), self.vault.read()
        email = vault.get("email", "")
        name, _, domain = email.partition("@")
        return {
            "credentials_saved": bool(email),
            "account": f"{name[:2]}***@{domain}" if email else None,
            "token_valid_until": vault.get("expiry") if vault.get("token") else None,
            "last_success": state.get("last_success"),
            "last_error": state.get("error"),
            "blocked": bool(state.get("rejected")),
            "next_attempt_allowed": state.get("paused_until"),
        }

    # --- actions -------------------------------------------------------------
    def save_credentials(self, email, password):
        """Entered by the user: one attempt, saved only if it succeeds."""
        with self._lock:
            token, expiry = sign_in(email, password, self._post)
            self.vault.write({"email": email, "password": password,
                              "token": token, "expiry": expiry})
            self._record(rejected=False, paused_until=None, error=None,
                         last_success=int(self._now()), attempts=[])

    def forget(self):
        with self._lock:
            self.vault.erase()
            self._state_path.unlink(missing_ok=True)

    def token(self, rejected=None):
        """A usable token. `rejected`: token the API just refused, to be replaced."""
        with self._lock:
            vault = self.vault.read()
            current = vault.get("token")
            if current and current != rejected and vault.get("expiry", 0) - MARGIN > self._now():
                return current
            if not vault.get("email"):
                raise LoginRequired(self._message("No iGPSPORT credentials saved"))
            state, now = self._state(), self._now()
            if state.get("rejected"):
                raise LoginRequired(self._message(
                    "iGPSPORT rejected the credentials; no further automatic attempt"))
            if (state.get("paused_until") or 0) > now:
                raise LoginRequired(self._message(
                    "Sign-in paused after a recent failure (15 minutes at most)"))
            attempts = [t for t in state.get("attempts", []) if t > now - 3600]
            if len(attempts) >= MAX_PER_HOUR:
                raise LoginRequired(self._message("Too many sign-ins within one hour"))
            self._record(attempts=attempts + [int(now)])
            try:
                token, expiry = sign_in(vault["email"], vault["password"], self._post)
            except CredentialsRejected as exc:
                self._record(rejected=True, error=str(exc))
                raise LoginRequired(self._message(str(exc))) from None
            except ApiError as exc:
                self._record(paused_until=int(now) + PAUSE, error=str(exc))
                raise LoginRequired(self._message(str(exc))) from None
            vault.update(token=token, expiry=expiry)
            self.vault.write(vault)
            self._record(error=None, paused_until=None, last_success=int(now))
            return token
