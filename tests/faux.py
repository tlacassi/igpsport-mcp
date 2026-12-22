"""Faux iGPSPORT en mémoire. Toutes les données sont inventées."""

import base64
import copy
import json
import time

from cryptography.fernet import Fernet

from igpsport_mcp import config as reglages

MOT_DE_PASSE = "mot-de-passe-factice"
EMAIL = "cycliste@example.test"


def faux_jeton(duree=604800, numero=1):
    charge = base64.urlsafe_b64encode(json.dumps(
        {"exp": int(time.time()) + duree, "memberid": "42", "n": numero}).encode()).decode().rstrip("=")
    return f"aaa.{charge}.bbb"


class Reponse:
    def __init__(self, corps=None, statut=200, contenu=None):
        self.status_code, self._corps = statut, corps
        self.content = contenu if contenu is not None else json.dumps(corps).encode()

    def json(self):
        if self._corps is None:
            raise ValueError
        return self._corps


class FauxIgpsport:
    def __init__(self):
        self.connexions = 0
        self.mot_de_passe = MOT_DE_PASSE
        self.panne = False
        self.jetons_rejetes = set()
        self.appels = []
        zones = [{"start": 0, "end": 110}, {"start": 110, "end": 150}, {"start": 150, "end": 2000}]
        self.profil = {"member": {"ftp": 200, "mhr": 190, "lthr": 170, "weight": 70.0},
                       "power": zones, "heartRate": [{"start": 0, "end": 190}]}
        self.compte = {"cityId": 7, "birthDate": "2000-01-01", "sex": 1, "height": 180,
                       "nickName": "Test", "weight": 70.0, "email": EMAIL}
        self.seances = {"11": {"id": 11, "title": "Sweet spot", "structure": []}}
        self.objectifs = [{"type": 0, "target": 1000.0, "enable": True}]
        self.parcours = {31: "Boucle inventée", 32: "Col inventé"}

    def poster_connexion(self, url, json=None, **kwargs):
        self.connexions += 1
        if self.panne:
            return Reponse({"code": 1}, 503)
        if json["password"] != self.mot_de_passe:
            return Reponse({"code": 401001, "message": "refusé"})
        return Reponse({"code": 0, "data": {"access_token": faux_jeton(numero=self.connexions)}})

    def request(self, method, url, headers=None, params=None, json=None, **kwargs):
        jeton = headers["Authorization"].split()[1]
        if jeton in self.jetons_rejetes:
            return Reponse({"code": 401}, 401)
        chemin = url.split("/service", 1)[1]
        self.appels.append((method, chemin))
        ok = lambda data: Reponse({"code": 0, "data": copy.deepcopy(data)})
        if chemin.endswith("/UserIntervalInfo"):
            return ok(self.profil)
        if chemin.endswith("/UpdatePersonalIntervalInfo"):
            self.profil = copy.deepcopy(json)
            for zone in self.profil["power"] + self.profil["heartRate"]:
                zone["id"] = zone.get("id", 0) + 1  # comme iGPSPORT : lignes recréées
            return ok(None)
        if chemin.endswith("/UserInfo"):
            return ok(self.compte)
        if chemin.endswith("/UpdatePersonalUserInfo"):
            self.compte.update(weight=json["weight"], cityId=json["areaId"])
            return ok(None)
        if chemin.endswith("/queryMyActivity"):
            jour = time.strftime("%Y.%m.%d")
            return ok({"pageNo": 1, "totalPage": 1, "totalRows": 1,
                       "rows": [{"rideId": 5, "title": "Sortie", "startTime": jour}]})
        if chemin.endswith("/queryActivityDetail/5"):
            return ok({"rideId": 5, "title": "Sortie", "pwrTSS": 84.0, "fitUrl": "https://x.test/a.fit"})
        if chemin.endswith("/CustomWorkout"):
            return ok({"items": [{"workoutId": int(k), "title": v["title"]} for k, v in self.seances.items()]})
        if chemin.endswith("/GetWorkOutDetail"):
            return ok(self.seances[str(params["id"])])
        if chemin.endswith("/CustomWorkOutDel"):
            del self.seances[str(params["id"])]
            return ok(None)
        if chemin.endswith("/GetTrainingGoals"):
            return ok(self.objectifs)
        if chemin.endswith("/myRoadBook"):
            return ok([{"roadId": k, "title": v} for k, v in self.parcours.items()])
        if "/detailsRoutes/" in chemin:
            titre = self.parcours[int(chemin.rsplit("/", 1)[1])]
            return ok({"summary": {"isMine": True, "title": titre}, "routeInfo": {"tracks": []}})
        if "/deleteRoadBook/" in chemin:
            del self.parcours[int(chemin.rsplit("/", 1)[1])]
            return ok(None)
        return Reponse({"code": 404, "message": "inconnu"}, 404)


def configuration(dossier, **env):
    cle = dossier / "cle"
    cle.write_bytes(Fernet.generate_key())
    base = {"IGP_DATA": str(dossier / "data"), "IGP_KEY_FILE": str(cle),
            "IGP_PUBLIC_URL": "https://igp.example.test", "CF_ACCESS_TEAM_DOMAIN": "eq.example.test",
            "CF_ACCESS_AUD": "aud-test", "IGP_ALLOWED_EMAILS": EMAIL}
    base.update(env)
    return reglages.depuis_environnement(base)
