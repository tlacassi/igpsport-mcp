"""Fichiers du volume de données : écriture atomique, coffre chiffré, sauvegardes, téléchargements."""

import datetime
import json
import os
import re
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken

DUREE_TELECHARGEMENT = 3600


def ecrire(chemin, contenu):
    """Écrit en une fois, lisible par le seul propriétaire."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_name(f".{chemin.name}.{secrets.token_hex(4)}")
    descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descripteur, "wb") as f:
        f.write(contenu)
    os.replace(temporaire, chemin)


def lire_json(chemin, defaut):
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


def ecrire_json(chemin, donnees):
    ecrire(chemin, json.dumps(donnees, ensure_ascii=False, indent=1).encode("utf-8"))


class Coffre:
    """Identifiants et jeton chiffrés (Fernet). La clé vit hors du volume de données."""

    def __init__(self, donnees, fichier_cle):
        self._chemin = donnees / "coffre.bin"
        self._fichier_cle = fichier_cle

    def _fernet(self):
        return Fernet(self._fichier_cle.read_bytes().strip())

    def lire(self):
        try:
            chiffre = self._chemin.read_bytes()
        except FileNotFoundError:
            return {}
        try:
            return json.loads(self._fernet().decrypt(chiffre))
        except (InvalidToken, ValueError):
            return {}  # clé changée ou fichier abîmé : il faudra ressaisir les identifiants

    def ecrire(self, contenu):
        ecrire(self._chemin, self._fernet().encrypt(json.dumps(contenu).encode()))

    def effacer(self):
        self._chemin.unlink(missing_ok=True)


class Sauvegardes:
    def __init__(self, donnees):
        self._dossier = donnees / "sauvegardes"

    def creer(self, genre, contenu):
        horodatage = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        nom = f"{genre}-{horodatage}.json"
        ecrire_json(self._dossier / nom, contenu)
        return nom

    def lister(self):
        return sorted((p.name for p in self._dossier.glob("*.json")), reverse=True)

    def lire(self, nom):
        if not re.fullmatch(r"[a-z0-9-]+\.json", nom) or nom not in self.lister():
            raise ValueError("sauvegarde inconnue")
        return lire_json(self._dossier / nom, None)


class Telechargements:
    """Fichiers temporaires servis par /fichiers/<jeton>, derrière Cloudflare Access."""

    def __init__(self, donnees):
        self._dossier = donnees / "temp"

    def purger(self):
        limite = time.time() - DUREE_TELECHARGEMENT
        for chemin in self._dossier.glob("*"):
            if chemin.stat().st_mtime < limite:
                chemin.unlink(missing_ok=True)

    def deposer(self, nom, contenu):
        self.purger()
        nom = re.sub(r"[^A-Za-z0-9._-]", "_", nom)[:80]
        jeton = secrets.token_urlsafe(18)
        ecrire(self._dossier / f"{jeton}~{nom}", contenu)
        return jeton

    def trouver(self, jeton):
        if not re.fullmatch(r"[A-Za-z0-9_-]{24}", jeton):
            return None
        self.purger()
        for chemin in self._dossier.glob(f"{jeton}~*"):
            return chemin, chemin.name.split("~", 1)[1]
        return None
