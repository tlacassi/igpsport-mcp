"""HTTP application: /mcp, /login, /files, /healthz.

Everything but /healthz requires a valid Cloudflare Access token (Cf-Access-Jwt-Assertion
header), checked here too: the server does not trust the tunnel alone. Without an Access
configuration, everything is refused.
"""

import datetime
import hmac
import html
import secrets
import time
from urllib.parse import urlsplit

import jwt
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse

from . import storage, tools
from .session import ApiError

MAX_ATTEMPTS = 5
WINDOW = 900
_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


class CheckAccess:
    """ASGI middleware."""

    def __init__(self, app, config, signing_key=None):
        self.app, self.config = app, config
        if signing_key is None and config.access_configured:
            certificates = jwt.PyJWKClient(f"{config.access_team}/cdn-cgi/access/certs",
                                           cache_keys=True, lifespan=3600, timeout=10)
            signing_key = lambda token: certificates.get_signing_key_from_jwt(token).key
        self.signing_key = signing_key

    def _identity(self, token):
        content = jwt.decode(
            token, self.signing_key(token), algorithms=["RS256"], audience=self.config.access_aud,
            issuer=self.config.access_team, options={"require": ["exp", "iss", "aud"]})
        email = str(content.get("email", "")).lower()
        return email if email in self.config.allowed_emails else None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or (scope["type"] == "http" and scope["path"] == "/healthz"):
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None
        if not self.config.access_configured:
            response = PlainTextResponse("Cloudflare Access is not configured: access denied.", 503)
            return await response(scope, receive, send)
        token = Request(scope).headers.get("cf-access-jwt-assertion")
        email = None
        if token:
            try:
                email = await run_in_threadpool(self._identity, token)
            except jwt.PyJWTError:
                email = None
        if not email:
            return await PlainTextResponse("Access denied.", 403)(scope, receive, send)
        return await self.app(scope, receive, send)


def _date(seconds):
    if not seconds:
        return "never"
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _page(status, report, csrf, message="", code=200):
    e = html.escape
    if status["blocked"]:
        situation = "Credentials rejected: enter them again."
    elif not status["credentials_saved"]:
        situation = "No credentials saved."
    elif status["last_error"]:
        situation = f"Last attempt failed: {status['last_error']}"
    else:
        situation = f"Account {status['account']} saved."
    check = "not run yet"
    if report:
        check = f"{'passed' if report['ok'] else 'FAILED'} ({_date(report['date'])})"
    body = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>iGPSPORT sign-in</title>
<style>body{{font:16px system-ui;max-width:26rem;margin:2rem auto;padding:0 1rem}}
input,button{{font:inherit;width:100%;box-sizing:border-box;padding:.6rem;margin:.3rem 0}}
.m{{border-left:4px solid #c60;padding:.5rem}}small{{color:#666}}</style>
<h1>iGPSPORT sign-in</h1>
{f'<p class="m">{e(message)}</p>' if message else ''}
<p>{e(situation)}<br><small>Token valid until {e(_date(status['token_valid_until']))}<br>
Last successful sign-in: {e(_date(status['last_success']))}<br>
Daily check: {e(check)}</small></p>
<form method="post" action="/login">
<input type="hidden" name="csrf" value="{e(csrf)}">
<label>iGPSPORT e-mail<input type="email" name="email" autocomplete="username"></label>
<label>Password<input type="password" name="password" autocomplete="current-password"></label>
<button name="action" value="login">Sign in</button>
<button name="action" value="forget">Erase credentials</button>
</form>
<p><small>Unofficial project, not affiliated with iGPSPORT. Credentials are encrypted on this server.</small></p>
</html>"""
    response = HTMLResponse(body, code, headers=_HEADERS)
    response.set_cookie("__Host-csrf", csrf, max_age=3600, path="/", secure=True, httponly=True,
                        samesite="strict")
    return response


def create_application(config, session, client, monitor, signing_key=None):
    mcp = MCPServer("igpsport", instructions=(
        "iGPSPORT data through an unofficial API. Ask the user for agreement before any "
        "write. Never ask for their password: send them to the sign-in page."))
    tools.register(mcp, config, session, client, monitor)
    downloads = storage.Downloads(config.data_dir)
    attempts = []

    @mcp.custom_route("/healthz", methods=["GET"])
    async def health(request):
        return PlainTextResponse("ok")

    @mcp.custom_route("/", methods=["GET"])
    async def root(request):
        return RedirectResponse("/login")

    @mcp.custom_route("/login", methods=["GET", "POST"])
    async def login(request):
        def show(message="", code=200):
            csrf = request.cookies.get("__Host-csrf") or secrets.token_urlsafe(24)
            return _page(session.status(), monitor.last(), csrf, message, code)

        if request.method == "GET":
            return show()
        form = await request.form(max_files=0, max_fields=10)
        cookie = request.cookies.get("__Host-csrf", "")
        origin = request.headers.get("origin")
        if (not cookie or not hmac.compare_digest(cookie.encode(), str(form.get("csrf", "")).encode())
                or (origin and origin != config.public_url)):
            return show("Form expired: reload the page.", 403)
        if form.get("action") == "forget":
            await run_in_threadpool(session.forget)
            return show("Credentials erased.")
        now = time.time()
        attempts[:] = [t for t in attempts if t > now - WINDOW]
        if len(attempts) >= MAX_ATTEMPTS:
            return show("Too many attempts: wait fifteen minutes.", 429)
        email = str(form.get("email", "")).strip()
        password = str(form.get("password", ""))
        if not email or not password:
            return show("E-mail and password are required.", 400)
        attempts.append(now)
        try:
            await run_in_threadpool(session.save_credentials, email, password)
        except ApiError as exc:
            return show(f"Failed: {exc}", 400)
        return show("Signed in.")

    @mcp.custom_route("/files/{token}", methods=["GET"])
    async def file(request):
        found = downloads.find(request.path_params["token"])
        if not found:
            return PlainTextResponse("Expired or unknown link.", 404)
        path, name = found
        return FileResponse(path, filename=name, media_type="application/octet-stream",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    host = urlsplit(config.public_url).netloc
    security = TransportSecuritySettings(
        allowed_hosts=[host, f"{host}:443", "127.0.0.1:*", "localhost:*"],
        allowed_origins=[config.public_url, "https://claude.ai"])
    application = mcp.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, json_response=True,
        transport_security=security)
    return CheckAccess(application, config, signing_key)
