"""Contrôle quotidien en LECTURE SEULE : les adresses répondent-elles toujours comme prévu ?

Seuls des GET sont faits. Le résultat ne contient aucune donnée du compte.
"""

import threading
import time

from . import stockage
from .session import ApiError, ConnexionRequise

INTERVALLE = 24 * 3600


class Controle:
    def __init__(self, config, client):
        self._chemin = config.donnees / "controle.json"
        self._client = client
        self._arret = threading.Event()

    def dernier(self):
        return stockage.lire_json(self._chemin, None)

    def _verifications(self):
        c = self._client
        return {
            "profil": lambda: c.profil()["member"],
            "compte": lambda: c.compte()["weight"],
            "sorties": lambda: c.sorties(1, 1)["rows"],
            "seances": c.seances,
            "parcours": lambda: c.parcours(1, 1)["items"],
            "objectifs": c.objectifs,
        }

    def executer(self):
        resultats = {}
        for nom, verification in self._verifications().items():
            try:
                verification()
                resultats[nom] = "ok"
            except ConnexionRequise as exc:
                resultats[nom] = str(exc)
                break  # inutile d'insister : pas de boucle de connexion
            except ApiError as exc:
                resultats[nom] = str(exc)
            except (KeyError, TypeError, ValueError):
                resultats[nom] = "réponse différente de ce qui est attendu"
        bilan = {"date": int(time.time()), "ok": all(v == "ok" for v in resultats.values()),
                 "details": resultats}
        stockage.ecrire_json(self._chemin, bilan)
        return bilan

    def demarrer(self):
        def boucle():
            attente = 60
            while not self._arret.wait(attente):
                dernier = self.dernier() or {}
                if time.time() - dernier.get("date", 0) >= INTERVALLE:
                    try:
                        self.executer()
                    except OSError:
                        pass
                attente = 3600

        threading.Thread(target=boucle, daemon=True).start()
