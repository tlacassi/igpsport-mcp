"""Appels à l'API non officielle iGPSPORT (région internationale).

Chaque adresse vient de github.com/jorge-huxley/intervalssync (MIT), de
github.com/dengxuhui/igpsport-mcp (MIT) ou du code public de app.igpsport.com.
Aucune n'est documentée par iGPSPORT. Voir docs/endpoints.md pour ce qui est vérifié.
"""

import requests

from .session import ApiError, claims

BASE = "https://prod.en.igpsport.com/service"
MOBILE = f"{BASE}/mobile/api"
ACTIVITE = f"{BASE}/web-gateway/web-analyze/activity"
STATS = f"{BASE}/sportg/sporth"
PARCOURS = f"{BASE}/web-gateway/roadbook4j/web-road-book"
SEGMENTS = f"{BASE}/web-gateway/segments4j/segments"
TIMEOUT = 30
TAILLE_MAX = 30 * 1024 * 1024


class Client:
    def __init__(self, gestionnaire, http=None):
        self._gestionnaire = gestionnaire
        self._http = http or requests.Session()

    # --- transport -----------------------------------------------------------
    def _entetes(self, jeton, extra):
        entetes = {
            "Authorization": f"Bearer {jeton}", "Accept": "application/json",
            "Accept-Language": "en", "User-Agent": "igpsport-mcp/1.0",
            "qiwu-app-version": "8.06.36", "timezone": "UTC",
        }
        membre = str(claims(jeton).get("memberid", ""))
        if membre.isdigit():
            entetes["qiwu-uid"] = membre
        entetes.update(extra or {})
        return entetes

    def _envoyer(self, methode, url, extra=None, **kwargs):
        """Une requête ; si le jeton est rejeté (401), une seule reconnexion puis un seul renvoi."""
        jeton = self._gestionnaire.jeton()
        for essai in (1, 2):
            try:
                reponse = self._http.request(
                    methode, url, headers=self._entetes(jeton, extra), timeout=TIMEOUT,
                    allow_redirects=False, **kwargs)
            except requests.RequestException as exc:
                raise ApiError(f"erreur réseau ({type(exc).__name__})") from None
            if reponse.status_code != 401 or essai == 2:
                return reponse
            jeton = self._gestionnaire.jeton(rejete=jeton)

    def _appel(self, methode, url, **kwargs):
        reponse = self._envoyer(methode, url, **kwargs)
        try:
            corps = reponse.json()
        except ValueError:
            corps = None
        if not isinstance(corps, dict):
            raise ApiError(f"HTTP {reponse.status_code} : réponse inattendue")
        if reponse.status_code != 200 or corps.get("code", 0) not in (0, None):
            message = str(corps.get("message") or "aucun message")[:200]
            raise ApiError(f"HTTP {reponse.status_code}, code {corps.get('code')} : {message}")
        return corps.get("data")

    def _objet(self, methode, url, **kwargs):
        donnees = self._appel(methode, url, **kwargs)
        if not isinstance(donnees, dict):
            raise ApiError("réponse vide ou inattendue")
        return donnees

    def _liste(self, methode, url, **kwargs):
        donnees = self._appel(methode, url, **kwargs)
        if not isinstance(donnees, list):
            raise ApiError("réponse inattendue")
        return donnees

    def _telecharger(self, url):
        """Adresse signée fournie par l'API : appelée sans le jeton."""
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ApiError("aucune adresse de téléchargement")
        try:
            reponse = requests.get(url, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise ApiError(f"erreur réseau ({type(exc).__name__})") from None
        if reponse.status_code != 200 or len(reponse.content) > TAILLE_MAX:
            raise ApiError("téléchargement impossible")
        return reponse.content

    # --- sorties -------------------------------------------------------------
    def sorties(self, page=1, taille=10):
        return self._objet("GET", f"{ACTIVITE}/queryMyActivity",
                           params={"pageNo": page, "pageSize": taille, "reqType": 0, "sort": 1})

    def sortie(self, ride_id):
        return self._objet("GET", f"{ACTIVITE}/queryActivityDetail/{int(ride_id)}")

    def tours(self, ride_id):
        return self._liste("GET", f"{ACTIVITE}/queryActivityLap/{int(ride_id)}")

    def fit(self, ride_id):
        url = self.sortie(ride_id).get("fitUrl")
        if not url:
            url = self._appel("GET", f"{ACTIVITE}/getDownloadUrl/{int(ride_id)}")
        contenu = self._telecharger(url)
        if contenu[8:12] != b".FIT":
            raise ApiError("le fichier téléchargé n'est pas un FIT")
        return contenu

    def export(self, ride_id, format_):
        chemin = {"gpx": "exportGpx", "tcx": "exportTcx"}[format_]
        reponse = self._envoyer("GET", f"{ACTIVITE}/{chemin}/{int(ride_id)}")
        if reponse.status_code != 200 or not reponse.content.lstrip().startswith(b"<?xml"):
            raise ApiError(f"export {format_} indisponible (HTTP {reponse.status_code})")
        return reponse.content

    def renommer_sortie(self, ride_id, titre):
        self._appel("PUT", f"{ACTIVITE}/update", json={"rideId": int(ride_id), "title": titre})

    # --- compte, profil, statistiques ----------------------------------------
    def compte(self):
        return self._objet("GET", f"{MOBILE}/User/UserInfo")

    def modifier_compte(self, charge):
        self._appel("POST", f"{MOBILE}/User/UpdatePersonalUserInfo", json=charge)

    def profil(self):
        donnees = self._objet("GET", f"{MOBILE}/v2/User/UserIntervalInfo")
        for bloc in [donnees] + [donnees.get(c) for c in
                                 ("data", "intervalInfo", "userIntervalInfo", "personalIntervalInfo")]:
            if isinstance(bloc, dict) and isinstance(bloc.get("member"), dict):
                return bloc
        raise ApiError("profil introuvable dans la réponse")

    def modifier_profil(self, profil):
        self._appel("POST", f"{MOBILE}/User/UpdatePersonalIntervalInfo", json=profil)

    def statistiques(self, date, sport):
        return self._objet(
            "GET", f"{STATS}/memberRecordPlus/getMemberDataStatisticsV4",
            params={"distanceUnit": 0, "time": date, "type": 2, "bigSportType": sport},
            extra={"platform": "web"})

    def objectifs(self):
        return self._liste("GET", f"{MOBILE}/TrainingGoal/GetTrainingGoals")

    def suivi_objectifs(self):
        return self._liste("GET", f"{STATS}/activity/getTrainingGoalStatistics")

    def modifier_objectifs(self, objectifs):
        self._appel("POST", f"{MOBILE}/TrainingGoal/SetTrainingGoals", json=objectifs)

    # --- séances -------------------------------------------------------------
    def seances(self):
        page, taille, trouvees = 1, 50, {}
        while True:
            donnees = self._appel("GET", f"{MOBILE}/WorkOut/CustomWorkout",
                                  params={"PageIndex": page, "PageSize": taille})
            elements = (donnees.get("items") if isinstance(donnees, dict) else None) or []
            avant = len(trouvees)
            for element in elements:
                cle = element.get("workoutId") or element.get("id")
                if cle is not None:
                    trouvees[str(cle)] = element.get("title")
            if len(elements) < taille or len(trouvees) == avant:
                return [{"id": k, "titre": v} for k, v in trouvees.items()]
            page += 1

    def seance(self, seance_id):
        return self._objet("GET", f"{MOBILE}/WorkOut/GetWorkOutDetail", params={"id": int(seance_id)})

    def creer_seance(self, seance):
        donnees = self._appel("POST", f"{MOBILE}/WorkOut/EditCustomWorkOut", json=seance)
        cle = donnees.get("workoutId") if isinstance(donnees, dict) else None
        if cle is None:
            raise ApiError("aucun workoutId dans la réponse")
        return str(cle)

    def modifier_seance(self, seance_id, seance):
        data = dict(seance["data"], id=str(int(seance_id)))
        self._appel("POST", f"{MOBILE}/WorkOut/EditCustomWorkOut", json={"data": data})

    def supprimer_seance(self, seance_id):
        self._appel("POST", f"{MOBILE}/WorkOut/CustomWorkOutDel",
                    params={"id": int(seance_id)}, json={})

    # --- parcours ------------------------------------------------------------
    def parcours(self, page=1, taille=20):
        """Parcours du compte. RouteListForWeb, lui, donne le catalogue public."""
        return self._liste("GET", f"{PARCOURS}/myRoadBook",
                           params={"pageNo": page, "pageSize": taille})

    def un_parcours(self, parcours_id):
        return self._objet("GET", f"{PARCOURS}/detailsRoutes/{int(parcours_id)}")

    def importer_parcours(self, titre, description, gpx):
        depot = self._objet("GET", f"{BASE}/sportg/third-party-server/oss/getSignedUrl",
                            params={"fileExtension": ".gpx"})
        url = depot.get("signedUrl")
        if not isinstance(url, str) or not url.startswith("https://") or not depot.get("ossId"):
            raise ApiError("adresse de dépôt absente")
        try:
            reponse = requests.put(url, data=gpx, timeout=TIMEOUT)  # sans le jeton
        except requests.RequestException as exc:
            raise ApiError(f"erreur réseau ({type(exc).__name__})") from None
        if reponse.status_code != 200:
            raise ApiError(f"dépôt du fichier refusé (HTTP {reponse.status_code})")
        self._appel("POST", f"{PARCOURS}/uploadOssGenerateRoutes",
                    json={"fileName": f"{titre}.gpx", "fileId": depot["ossId"],
                          "title": titre, "description": description})

    def supprimer_parcours(self, parcours_id):
        self._appel("DELETE", f"{PARCOURS}/deleteRoadBook/{int(parcours_id)}")

    # --- segments ------------------------------------------------------------
    def segments(self, genre, page=1):
        chemin = {"favoris": "queryMyCollect", "crees": "queryMyCreate"}[genre]
        return self._objet("GET", f"{SEGMENTS}/{chemin}", params={"pageNo": page, "pageSize": 20})

    def segment(self, segment_id):
        return self._objet("GET", f"{SEGMENTS}/detail/{int(segment_id)}")
