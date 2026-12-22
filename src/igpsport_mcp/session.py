"""Connexion à iGPSPORT : réutilise le jeton, se reconnecte une fois, jamais en boucle.

- Le jeton (7 jours) est réutilisé jusqu'à 5 minutes avant sa fin.
- Mot de passe refusé : plus aucun essai tant que les identifiants ne sont pas ressaisis.
- Panne réseau ou serveur : pause de 15 minutes.
- Garde-fou : au plus 4 connexions automatiques par heure.

Le refresh token renvoyé par iGPSPORT n'est pas utilisé ni conservé.
"""

import base64
import json
import threading
import time

import requests

from . import stockage

URL_CONNEXION = "https://prod.en.igpsport.com/service/auth/account/login"
MARGE = 300
PAUSE = 900
MAX_PAR_HEURE = 4
TIMEOUT = 30


class ApiError(Exception):
    """Erreur dont le message peut être montré à l'utilisateur (jamais de secret dedans)."""


class ConnexionRequise(ApiError):
    pass


class IdentifiantsRefuses(ApiError):
    pass


def claims(jeton):
    """Contenu du JWT, sans vérification de signature (sert seulement à lire exp et memberid)."""
    try:
        partie = jeton.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(partie + "=" * (-len(partie) % 4)))
    except (IndexError, ValueError):
        return {}


def se_connecter(email, mot_de_passe, poster=requests.post):
    """Une seule requête de connexion. Renvoie (jeton, expiration en secondes Unix)."""
    try:
        reponse = poster(URL_CONNEXION, timeout=TIMEOUT, allow_redirects=False,
                         json={"appId": "igpsport-web", "username": email, "password": mot_de_passe})
        corps = reponse.json()
    except (requests.RequestException, ValueError) as exc:
        raise ApiError(f"iGPSPORT injoignable ({type(exc).__name__})") from None
    if reponse.status_code >= 500 or reponse.status_code == 429 or not isinstance(corps, dict):
        raise ApiError(f"iGPSPORT indisponible (HTTP {reponse.status_code})")
    donnees = corps.get("data")
    jeton = donnees.get("access_token") if isinstance(donnees, dict) else None
    if not jeton:
        # Le message du serveur n'est pas repris : il pourrait répéter ce qui a été envoyé.
        raise IdentifiantsRefuses(f"connexion refusée par iGPSPORT (code {corps.get('code')})")
    fin = claims(jeton).get("exp") or time.time() + int(donnees.get("expires_in") or 3600)
    return jeton, int(fin)


class Gestionnaire:
    def __init__(self, config, poster=requests.post, maintenant=time.time):
        self.config = config
        self.coffre = stockage.Coffre(config.donnees, config.fichier_cle)
        self._chemin_etat = config.donnees / "connexion.json"
        self._poster = poster
        self._maintenant = maintenant
        self._verrou = threading.RLock()

    # --- état ----------------------------------------------------------------
    def _etat(self):
        return stockage.lire_json(self._chemin_etat, {})

    def _noter(self, **champs):
        etat = self._etat()
        etat.update(champs)
        stockage.ecrire_json(self._chemin_etat, etat)

    def _message(self, raison):
        return f"{raison}. Ouvre {self.config.url_connexion} pour vérifier la connexion."

    def etat(self):
        etat, coffre = self._etat(), self.coffre.lire()
        email = coffre.get("email", "")
        nom, _, domaine = email.partition("@")
        return {
            "identifiants_enregistres": bool(email),
            "compte": f"{nom[:2]}***@{domaine}" if email else None,
            "jeton_valable_jusqu_au": coffre.get("fin") if coffre.get("jeton") else None,
            "dernier_succes": etat.get("dernier_succes"),
            "derniere_erreur": etat.get("erreur"),
            "bloque": bool(etat.get("refus")),
            "prochain_essai_possible": etat.get("pause_jusqu_a"),
        }

    # --- actions -------------------------------------------------------------
    def enregistrer(self, email, mot_de_passe):
        """Saisie par l'utilisateur : un essai, et on n'enregistre que s'il réussit."""
        with self._verrou:
            jeton, fin = se_connecter(email, mot_de_passe, self._poster)
            self.coffre.ecrire({"email": email, "mot_de_passe": mot_de_passe,
                                "jeton": jeton, "fin": fin})
            self._noter(refus=False, pause_jusqu_a=None, erreur=None,
                        dernier_succes=int(self._maintenant()), essais=[])

    def oublier(self):
        with self._verrou:
            self.coffre.effacer()
            self._chemin_etat.unlink(missing_ok=True)

    def jeton(self, rejete=None):
        """Jeton utilisable. `rejete` : jeton que l'API vient de refuser, à remplacer."""
        with self._verrou:
            coffre = self.coffre.lire()
            actuel = coffre.get("jeton")
            if actuel and actuel != rejete and coffre.get("fin", 0) - MARGE > self._maintenant():
                return actuel
            if not coffre.get("email"):
                raise ConnexionRequise(self._message("Aucun identifiant iGPSPORT enregistré"))
            etat, instant = self._etat(), self._maintenant()
            if etat.get("refus"):
                raise ConnexionRequise(self._message(
                    "iGPSPORT a refusé les identifiants ; aucun nouvel essai automatique"))
            if (etat.get("pause_jusqu_a") or 0) > instant:
                raise ConnexionRequise(self._message(
                    "Connexion en pause après un échec récent (15 minutes au plus)"))
            essais = [t for t in etat.get("essais", []) if t > instant - 3600]
            if len(essais) >= MAX_PAR_HEURE:
                raise ConnexionRequise(self._message("Trop de reconnexions en une heure"))
            self._noter(essais=essais + [int(instant)])
            try:
                jeton, fin = se_connecter(coffre["email"], coffre["mot_de_passe"], self._poster)
            except IdentifiantsRefuses as exc:
                self._noter(refus=True, erreur=str(exc))
                raise ConnexionRequise(self._message(str(exc))) from None
            except ApiError as exc:
                self._noter(pause_jusqu_a=int(instant) + PAUSE, erreur=str(exc))
                raise ConnexionRequise(self._message(str(exc))) from None
            coffre.update(jeton=jeton, fin=fin)
            self.coffre.ecrire(coffre)
            self._noter(erreur=None, pause_jusqu_a=None, dernier_succes=int(instant))
            return jeton
