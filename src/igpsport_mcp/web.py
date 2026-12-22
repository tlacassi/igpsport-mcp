"""Application HTTP : /mcp, /connexion, /fichiers, /healthz.

Tout sauf /healthz exige un jeton Cloudflare Access valide (en-tête Cf-Access-Jwt-Assertion),
vérifié ici aussi : le serveur ne fait pas confiance au seul tunnel. Sans configuration
Access, tout est refusé.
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

from . import outils, stockage
from .session import ApiError

MAX_ESSAIS = 5
FENETRE = 900
_ENTETES = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


class VerifierAccess:
    """Middleware ASGI."""

    def __init__(self, app, config, cle_de_signature=None):
        self.app, self.config = app, config
        if cle_de_signature is None and config.access_configure:
            certificats = jwt.PyJWKClient(f"{config.equipe_access}/cdn-cgi/access/certs",
                                          cache_keys=True, lifespan=3600, timeout=10)
            cle_de_signature = lambda jeton: certificats.get_signing_key_from_jwt(jeton).key
        self.cle_de_signature = cle_de_signature

    def _identite(self, jeton):
        contenu = jwt.decode(
            jeton, self.cle_de_signature(jeton), algorithms=["RS256"], audience=self.config.aud_access,
            issuer=self.config.equipe_access, options={"require": ["exp", "iss", "aud"]})
        email = str(contenu.get("email", "")).lower()
        return email if email in self.config.emails_autorises else None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or (scope["type"] == "http" and scope["path"] == "/healthz"):
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None
        if not self.config.access_configure:
            reponse = PlainTextResponse("Cloudflare Access n'est pas configuré : accès refusé.", 503)
            return await reponse(scope, receive, send)
        jeton = Request(scope).headers.get("cf-access-jwt-assertion")
        email = None
        if jeton:
            try:
                email = await run_in_threadpool(self._identite, jeton)
            except jwt.PyJWTError:
                email = None
        if not email:
            return await PlainTextResponse("Accès refusé.", 403)(scope, receive, send)
        return await self.app(scope, receive, send)


def _date(secondes):
    if not secondes:
        return "jamais"
    return datetime.datetime.fromtimestamp(secondes, datetime.timezone.utc).strftime("%d/%m/%Y %H:%M UTC")


def _page(etat, controle, csrf, message="", statut=200):
    e = html.escape
    if etat["bloque"]:
        situation = "Identifiants refusés : saisis-les à nouveau."
    elif not etat["identifiants_enregistres"]:
        situation = "Aucun identifiant enregistré."
    elif etat["derniere_erreur"]:
        situation = f"Dernier essai en échec : {etat['derniere_erreur']}"
    else:
        situation = f"Compte {etat['compte']} enregistré."
    bilan = "pas encore fait"
    if controle:
        bilan = f"{'réussi' if controle['ok'] else 'EN ÉCHEC'} ({_date(controle['date'])})"
    corps = f"""<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Connexion iGPSPORT</title>
<style>body{{font:16px system-ui;max-width:26rem;margin:2rem auto;padding:0 1rem}}
input,button{{font:inherit;width:100%;box-sizing:border-box;padding:.6rem;margin:.3rem 0}}
.m{{border-left:4px solid #c60;padding:.5rem}}small{{color:#666}}</style>
<h1>Connexion iGPSPORT</h1>
{f'<p class="m">{e(message)}</p>' if message else ''}
<p>{e(situation)}<br><small>Jeton valable jusqu'au {e(_date(etat['jeton_valable_jusqu_au']))}<br>
Dernière connexion réussie : {e(_date(etat['dernier_succes']))}<br>
Contrôle quotidien : {e(bilan)}</small></p>
<form method="post" action="/connexion">
<input type="hidden" name="csrf" value="{e(csrf)}">
<label>E-mail iGPSPORT<input type="email" name="email" autocomplete="username"></label>
<label>Mot de passe<input type="password" name="mot_de_passe" autocomplete="current-password"></label>
<button name="action" value="connecter">Se connecter</button>
<button name="action" value="oublier">Effacer les identifiants</button>
</form>
<p><small>Projet non officiel, non affilié à iGPSPORT. Les identifiants sont chiffrés sur ce serveur.</small></p>
</html>"""
    reponse = HTMLResponse(corps, statut, headers=_ENTETES)
    reponse.set_cookie("__Host-csrf", csrf, max_age=3600, path="/", secure=True, httponly=True,
                       samesite="strict")
    return reponse


def creer_application(config, gestionnaire, client, controle, cle_de_signature=None):
    mcp = MCPServer("igpsport", instructions=(
        "Données iGPSPORT via une API non officielle. Demande l'accord de l'utilisateur avant "
        "toute écriture. Ne demande jamais son mot de passe : renvoie vers la page de connexion."))
    outils.enregistrer(mcp, config, gestionnaire, client, controle)
    telechargements = stockage.Telechargements(config.donnees)
    essais = []

    @mcp.custom_route("/healthz", methods=["GET"])
    async def sante(request):
        return PlainTextResponse("ok")

    @mcp.custom_route("/", methods=["GET"])
    async def racine(request):
        return RedirectResponse("/connexion")

    @mcp.custom_route("/connexion", methods=["GET", "POST"])
    async def connexion(request):
        def afficher(message="", statut=200):
            csrf = request.cookies.get("__Host-csrf") or secrets.token_urlsafe(24)
            return _page(gestionnaire.etat(), controle.dernier(), csrf, message, statut)

        if request.method == "GET":
            return afficher()
        formulaire = await request.form(max_files=0, max_fields=10)
        cookie = request.cookies.get("__Host-csrf", "")
        origine = request.headers.get("origin")
        if (not cookie or not hmac.compare_digest(cookie.encode(), str(formulaire.get("csrf", "")).encode())
                or (origine and origine != config.url_publique)):
            return afficher("Formulaire expiré : recharge la page.", 403)
        if formulaire.get("action") == "oublier":
            await run_in_threadpool(gestionnaire.oublier)
            return afficher("Identifiants effacés.")
        instant = time.time()
        essais[:] = [t for t in essais if t > instant - FENETRE]
        if len(essais) >= MAX_ESSAIS:
            return afficher("Trop d'essais : attends un quart d'heure.", 429)
        email = str(formulaire.get("email", "")).strip()
        mot_de_passe = str(formulaire.get("mot_de_passe", ""))
        if not email or not mot_de_passe:
            return afficher("E-mail et mot de passe obligatoires.", 400)
        essais.append(instant)
        try:
            await run_in_threadpool(gestionnaire.enregistrer, email, mot_de_passe)
        except ApiError as exc:
            return afficher(f"Échec : {exc}", 400)
        return afficher("Connexion réussie.")

    @mcp.custom_route("/fichiers/{jeton}", methods=["GET"])
    async def fichier(request):
        trouve = telechargements.trouver(request.path_params["jeton"])
        if not trouve:
            return PlainTextResponse("Lien expiré ou inconnu.", 404)
        chemin, nom = trouve
        return FileResponse(chemin, filename=nom, media_type="application/octet-stream",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    hote = urlsplit(config.url_publique).netloc
    securite = TransportSecuritySettings(
        allowed_hosts=[hote, f"{hote}:443", "127.0.0.1:*", "localhost:*"],
        allowed_origins=[config.url_publique, "https://claude.ai"])
    application = mcp.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, json_response=True,
        transport_security=securite)
    return VerifierAccess(application, config, cle_de_signature)
