"""Réglages lus dans l'environnement. Aucun secret ici : seulement des chemins et des noms."""

import os
import pathlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    donnees: pathlib.Path
    fichier_cle: pathlib.Path
    url_publique: str
    equipe_access: str
    aud_access: str
    emails_autorises: tuple
    lecture_seule: bool

    @property
    def url_connexion(self):
        return f"{self.url_publique}/connexion"

    @property
    def access_configure(self):
        return bool(self.equipe_access and self.aud_access and self.emails_autorises)


def depuis_environnement(env=None):
    env = os.environ if env is None else env
    equipe = env.get("CF_ACCESS_TEAM_DOMAIN", "").strip().rstrip("/")
    if equipe and not equipe.startswith("https://"):
        equipe = f"https://{equipe}"
    return Config(
        donnees=pathlib.Path(env.get("IGP_DATA", "/data")),
        fichier_cle=pathlib.Path(env.get("IGP_KEY_FILE", "/run/secrets/igp_key")),
        url_publique=env.get("IGP_PUBLIC_URL", "http://localhost:8000").strip().rstrip("/"),
        equipe_access=equipe,
        aud_access=env.get("CF_ACCESS_AUD", "").strip(),
        emails_autorises=tuple(
            e.strip().lower() for e in env.get("IGP_ALLOWED_EMAILS", "").split(",") if e.strip()),
        lecture_seule=env.get("IGP_LECTURE_SEULE", "0").strip() == "1",
    )
