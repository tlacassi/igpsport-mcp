"""Outils MCP. Toute modification ou suppression passe par preparer_* puis confirmer."""

import datetime
import functools
import json
import secrets
import threading
import time
import xml.etree.ElementTree as ET
from typing import Literal, Optional

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import metier, stockage
from .session import ApiError

VALIDITE_CODE = 600
MAX_DETAILS = 150
_LECTURE = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
_PREPARATION = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
_CREATION = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
_DESTRUCTION = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)


class Confirmations:
    """Codes à usage unique, valables 10 minutes, liés à l'état lu à la préparation."""

    def __init__(self, sauvegardes, maintenant=time.time):
        self._sauvegardes = sauvegardes
        self._maintenant = maintenant
        self._attente = {}
        self._verrou = threading.Lock()

    def preparer(self, genre, lire, appliquer, apercu):
        """lire() -> (empreinte, contenu à sauvegarder) ; appliquer() envoie et relit."""
        empreinte, _ = lire()
        code = secrets.token_hex(4)
        with self._verrou:
            limite = self._maintenant()
            self._attente = {k: v for k, v in self._attente.items() if v[0] > limite}
            self._attente[code] = (limite + VALIDITE_CODE, genre, json.dumps(empreinte, sort_keys=True),
                                   lire, appliquer)
        return {"code": code, **apercu, "envoye": False,
                "consigne": "Montre ce changement à l'utilisateur et n'appelle confirmer "
                            "avec ce code que s'il est d'accord."}

    def confirmer(self, code):
        with self._verrou:
            demande = self._attente.pop(code, None)
        if not demande or demande[0] <= self._maintenant():
            raise ValueError("code inconnu, expiré ou déjà utilisé : refais la préparation")
        _, genre, empreinte, lire, appliquer = demande
        actuelle, contenu = lire()
        if json.dumps(actuelle, sort_keys=True) != empreinte:
            raise ValueError("les données ont changé depuis la préparation : refais-la")
        nom = self._sauvegardes.creer(genre, contenu)
        try:
            resultat = appliquer()
        except ApiError as exc:
            raise ApiError(f"{exc} (sauvegarde : {nom}). Vérifie l'état avant de réessayer.") from None
        return {"action": genre, "sauvegarde": nom, **resultat}


def _sans_adresses(objet):
    """Retire les adresses (signées ou non), images et identifiants de membre."""
    if isinstance(objet, dict):
        return {k: _sans_adresses(v) for k, v in objet.items()
                if not any(m in k.lower() for m in ("url", "icon", "image", "thumbnail", "memberid",
                                                    "avatar", "img", "trackjsonpath"))}
    if isinstance(objet, list):
        return [_sans_adresses(v) for v in objet]
    return objet


def _sans_ids(zones):
    """iGPSPORT recrée les lignes de zones à chaque envoi : leurs identifiants changent."""
    if isinstance(zones, list):
        return [{k: v for k, v in z.items() if k != "id"} for z in zones]
    return zones


def _charge_compte(compte):
    """Corps attendu par UpdatePersonalUserInfo, construit à partir de UserInfo."""
    genre = compte.get("gender", compte.get("sex"))
    champs = {"areaId": compte.get("cityId"), "birthDate": compte.get("birthDate"), "gender": genre,
              "height": compte.get("height"), "nickName": compte.get("nickName"),
              "weight": compte.get("weight")}
    manquants = [k for k, v in champs.items() if v is None]
    if manquants:
        # Envoyer un champ vide pourrait l'effacer du compte.
        raise ValueError(f"profil incomplet ({', '.join(manquants)}) : change le poids dans l'application")
    return champs


def _verifier_gpx(texte):
    if len(texte.encode("utf-8")) > 2 * 1024 * 1024:
        raise ValueError("GPX trop gros (2 Mo au plus)")
    if "<!DOCTYPE" in texte or "<!ENTITY" in texte:
        raise ValueError("GPX refusé (DOCTYPE interdit)")
    try:
        racine = ET.fromstring(texte.encode("utf-8"))
    except ET.ParseError:
        raise ValueError("GPX illisible") from None
    points = [e for e in racine.iter() if e.tag.rsplit("}", 1)[-1] in ("trkpt", "rtept")]
    if racine.tag.rsplit("}", 1)[-1] != "gpx" or len(points) < 2:
        raise ValueError("ce n'est pas un GPX avec un tracé")
    return texte.encode("utf-8")


def enregistrer(mcp, config, gestionnaire, client, controle):
    sauvegardes = stockage.Sauvegardes(config.donnees)
    telechargements = stockage.Telechargements(config.donnees)
    confirmations = Confirmations(sauvegardes)
    cache_charge = config.donnees / "charge.json"
    verrou_charge = threading.Lock()

    def outil(annotations):
        def decorer(fonction):
            @functools.wraps(fonction)
            def enveloppe(*args, **kwargs):
                try:
                    return fonction(*args, **kwargs)
                except (ApiError, ValueError) as exc:
                    raise ToolError(str(exc)) from None
                except (KeyError, TypeError) as exc:
                    raise ToolError(f"réponse iGPSPORT inattendue ({type(exc).__name__}) : "
                                    "l'API a peut-être changé") from None
            mcp.tool(annotations=annotations)(enveloppe)
            return enveloppe
        return decorer

    def ecriture_permise():
        if config.lecture_seule:
            raise ValueError("serveur en lecture seule (IGP_LECTURE_SEULE=1) : aucune écriture")

    def preparer(genre, lire, appliquer, apercu):
        ecriture_permise()
        return confirmations.preparer(genre, lire, appliquer, apercu)

    def lien(nom, contenu):
        jeton = telechargements.deposer(nom, contenu)
        return {"fichier": nom, "octets": len(contenu),
                "lien": f"{config.url_publique}/fichiers/{jeton}", "valable": "1 heure"}

    # --- lecture -------------------------------------------------------------
    @outil(_LECTURE)
    def etat_connexion() -> dict:
        """État de la connexion à iGPSPORT, lien vers la page de connexion, dernier contrôle."""
        return {**gestionnaire.etat(), "page": config.url_connexion,
                "lecture_seule": config.lecture_seule, "dernier_controle": controle.dernier()}

    @outil(_LECTURE)
    def lire_profil() -> dict:
        """FTP, fréquences cardiaques, poids et zones."""
        return metier.resumer_profil(client.profil())

    @outil(_LECTURE)
    def lire_compte() -> dict:
        """Poids, taille, vélo, VO2max et cumuls du compte."""
        compte = client.compte()
        champs = ("weight", "height", "bikeWeight", "bikeWheelSize", "vO2max", "ftp", "mhr", "lthr",
                  "rideNum", "rideDistance", "rideTime", "rideCalorie")
        return {c: compte.get(c) for c in champs}

    @outil(_LECTURE)
    def lister_sorties(nombre: int = 10, page: int = 1) -> dict:
        """Sorties enregistrées, la plus récente d'abord (50 au plus par page)."""
        donnees = client.sorties(max(1, page), max(1, min(nombre, 50)))
        return {"page": donnees.get("pageNo"), "pages": donnees.get("totalPage"),
                "total": donnees.get("totalRows"), "sorties": _sans_adresses(donnees.get("rows") or [])}

    @outil(_LECTURE)
    def detail_sortie(sortie_id: int) -> dict:
        """Détail d'une sortie (rideId) : moyennes, NP, IF, TSS, zones, meilleures puissances."""
        return _sans_adresses(client.sortie(sortie_id))

    @outil(_LECTURE)
    def tours_sortie(sortie_id: int) -> list[dict]:
        """Tours d'une sortie."""
        return client.tours(sortie_id)

    @outil(_LECTURE)
    def analyser_sortie(sortie_id: int, minutes_par_bloc: int = 5) -> dict:
        """Analyse le fichier FIT : puissance, FC, cadence, découplage, zones, blocs."""
        return metier.analyser_fit(client.fit(sortie_id), client.profil(), minutes_par_bloc)

    @outil(_LECTURE)
    def telecharger_sortie(sortie_id: int, format: Literal["fit", "gpx", "tcx"] = "fit") -> dict:
        """Prépare un lien temporaire vers le fichier d'une sortie (contient les positions GPS)."""
        contenu = client.fit(sortie_id) if format == "fit" else client.export(sortie_id, format)
        return lien(f"sortie-{int(sortie_id)}.{format}", contenu)

    @outil(_LECTURE)
    def statistiques(date: Optional[str] = None,
                     sport: Literal["tous", "velo", "course"] = "tous") -> dict:
        """Statistiques iGPSPORT de l'année contenant `date` (AAAA-MM-JJ) : totaux, mois, records."""
        jour = datetime.date.fromisoformat(date) if date else datetime.date.today()
        code = {"tous": -1, "velo": 0, "course": 1}[sport]
        return _sans_adresses(client.statistiques(jour.isoformat(), code))

    @outil(_LECTURE)
    def objectifs_entrainement() -> dict:
        """Objectifs d'entraînement et avancement. Le sens des numéros de type n'est pas documenté."""
        return {"objectifs": client.objectifs(), "avancement": client.suivi_objectifs()}

    @outil(_LECTURE)
    def tendance_charge(jours: int = 42) -> dict:
        """Charge d'entraînement : TSS par jour, CTL, ATL, TSB.

        Calculée par ce serveur à partir du TSS de chaque sortie donné par iGPSPORT.
        Les sorties sans puissance n'ont pas de TSS et comptent pour zéro.
        """
        jours = max(7, min(jours, 365))
        fin = datetime.date.today()
        debut = fin - datetime.timedelta(days=jours + 84)  # amorçage des moyennes
        par_jour, sans_tss, appels, page, complet = {}, 0, 0, 1, True
        with verrou_charge:
            cache = stockage.lire_json(cache_charge, {})
            while True:
                donnees = client.sorties(page, 20)
                lignes = donnees.get("rows") or []
                for ligne in lignes:
                    jour = metier.date_sortie(ligne["startTime"])
                    if jour < debut:
                        continue
                    cle = str(ligne["rideId"])
                    if cle not in cache:
                        if appels >= MAX_DETAILS:
                            complet = False
                            continue
                        appels += 1
                        cache[cle] = client.sortie(ligne["rideId"]).get("pwrTSS")
                    if cache[cle]:
                        par_jour[jour] = par_jour.get(jour, 0.0) + float(cache[cle])
                    else:
                        sans_tss += 1
                fini = not lignes or page >= (donnees.get("totalPage") or 0)
                if fini or metier.date_sortie(lignes[-1]["startTime"]) < debut:
                    break
                page += 1
            stockage.ecrire_json(cache_charge, cache)
        courbe = metier.charge(par_jour, debut, fin)[-jours:]
        return {"actuel": courbe[-1], "jours": courbe, "sorties_sans_tss": sans_tss,
                "complet": complet,
                "note": None if complet else "Historique partiel : rappelle l'outil pour le compléter."}

    @outil(_LECTURE)
    def lister_parcours(page: int = 1) -> dict:
        """Parcours enregistrés sur le compte, 20 par page (identifiant : roadId)."""
        lignes = client.parcours(max(1, page))
        return {"page": max(1, page), "suite": len(lignes) == 20, "parcours": _sans_adresses(lignes)}

    @outil(_LECTURE)
    def detail_parcours(parcours_id: int) -> dict:
        """Résumé d'un parcours (roadId de lister_parcours)."""
        donnees = client.un_parcours(parcours_id)
        points = (donnees.get("routeInfo") or {}).get("tracks") or []
        return {"resume": _sans_adresses(donnees.get("summary")), "points_du_trace": len(points)}

    @outil(_LECTURE)
    def lister_segments(genre: Literal["favoris", "crees"] = "favoris", page: int = 1) -> dict:
        """Segments mis en favori ou créés par l'utilisateur."""
        return _sans_adresses(client.segments(genre, max(1, page)))

    @outil(_LECTURE)
    def detail_segment(segment_id: int) -> dict:
        """Détail d'un segment (adresse non vérifiée sur un compte réel)."""
        return _sans_adresses(client.segment(segment_id))

    @outil(_LECTURE)
    def lister_seances() -> list[dict]:
        """Séances personnalisées du compte."""
        return client.seances()

    def existante(seance_id):
        for seance in client.seances():
            if seance["id"] == str(seance_id):
                return seance
        raise ValueError("aucune séance personnalisée avec cet identifiant")

    @outil(_LECTURE)
    def lire_seance(seance_id: str) -> dict:
        """Contenu d'une séance personnalisée."""
        existante(seance_id)
        return _sans_adresses(client.seance(seance_id))

    @outil(_LECTURE)
    def exporter_seance(seance_id: str, format: Literal["json", "zwo"] = "zwo") -> dict:
        """Exporte une séance (conversion faite par ce serveur) et donne un lien temporaire."""
        existante(seance_id)
        seance = client.seance(seance_id)
        if format == "json":
            contenu = json.dumps(seance, ensure_ascii=False, indent=2)
        else:
            contenu = metier.seance_en_zwo(seance, client.profil()["member"].get("ftp"))
        return lien(f"seance-{int(seance_id)}.{format}", contenu.encode("utf-8"))

    @outil(_LECTURE)
    def lister_sauvegardes() -> list[str]:
        """Sauvegardes faites avant chaque modification ou suppression."""
        return sauvegardes.lister()[:100]

    @outil(_LECTURE)
    def lire_sauvegarde(nom: str) -> dict:
        """Contenu d'une sauvegarde, pour remettre les anciennes valeurs."""
        return {"contenu": _sans_adresses(sauvegardes.lire(nom))}

    # --- créations -----------------------------------------------------------
    @outil(_CREATION)
    def creer_seance(titre: str, blocs: list[dict], description: str = "") -> dict:
        """Crée une NOUVELLE séance vélo sur le compte. Demande l'accord de l'utilisateur avant.

        blocs : étapes {"nom", "secondes", "watts": [min, max], "cadence": [min, max],
        "intensite": "echauffement"|"actif"|"repos"|"retour_au_calme"} ou répétitions
        {"nom", "repetitions": n, "etapes": [étapes]}. watts et cadence sont facultatifs.
        En cas d'erreur, vérifie avec lister_seances avant de réessayer.
        """
        ecriture_permise()
        seance = metier.construire_seance(titre, description, blocs)
        cle = client.creer_seance(seance)
        try:
            verifiee = any(s["id"] == cle for s in client.seances())
        except ApiError:
            verifiee = False
        return {"id": cle, "titre": seance["data"]["title"],
                "duree_s": seance["data"]["totalTime"], "verifiee_dans_la_liste": verifiee}

    @outil(_CREATION)
    def importer_parcours(titre: str, gpx: str, description: str = "") -> dict:
        """Ajoute un NOUVEAU parcours à partir du texte d'un fichier GPX. Accord de l'utilisateur requis."""
        ecriture_permise()
        titre = titre.strip()[:50]
        if not titre:
            raise ValueError("il faut un titre")
        client.importer_parcours(titre, description[:500], _verifier_gpx(gpx))
        return {"importe": titre, "a_verifier_avec": "lister_parcours"}

    # --- modifications et suppressions, en deux temps -------------------------
    @outil(_PREPARATION)
    def preparer_changement_puissance(
        ftp: Optional[int] = None, bornes_zones_w: Optional[list[int]] = None,
        recalculer_zones: bool = True, fc_max: Optional[int] = None,
        fc_seuil: Optional[int] = None,
    ) -> dict:
        """Prépare un changement de FTP, zones de puissance, FC max ou FC seuil, SANS rien envoyer.

        bornes_zones_w : limites hautes (watts) de toutes les zones sauf la dernière.
        Les zones cardiaques ne sont pas recalculées : vérifie-les après l'envoi.
        """
        arguments = (ftp, bornes_zones_w, recalculer_zones, fc_max, fc_seuil)

        def lire():
            profil = client.profil()
            membre = profil["member"]
            etat = {"ftp": membre.get("ftp"), "fc_max": membre.get("mhr"),
                    "fc_seuil": membre.get("lthr"), "power": profil.get("power"),
                    "heartRate": profil.get("heartRate")}
            return etat, etat

        def appliquer():
            avant = client.profil()
            voulu = metier.preparer_profil(avant, *arguments)
            client.modifier_profil(voulu)
            apres = client.profil()
            autres = sorted(k for k in set(avant["member"]) | set(apres["member"])
                            if k not in ("ftp", "mhr", "lthr")
                            and avant["member"].get(k) != apres["member"].get(k))
            if _sans_ids(avant.get("heartRate")) != _sans_ids(apres.get("heartRate")):
                autres.append("zones cardiaques")
            conforme = (_sans_ids(apres.get("power")) == _sans_ids(voulu.get("power")) and all(
                apres["member"].get(k) == voulu["member"].get(k) for k in ("ftp", "mhr", "lthr")))
            return {"conforme": conforme, "autres_champs_modifies": autres,
                    "profil": metier.resumer_profil(apres)}

        profil = client.profil()
        voulu = metier.preparer_profil(profil, *arguments)
        return preparer("profil", lire, appliquer,
                        {"avant": metier.resumer_profil(profil), "apres": metier.resumer_profil(voulu)})

    @outil(_PREPARATION)
    def preparer_changement_poids(poids_kg: int) -> dict:
        """Prépare un changement de poids (kilos entiers), SANS rien envoyer."""
        if not 30 <= poids_kg <= 200:
            raise ValueError("poids hors de la plage 30-200 kg")

        def lire():
            etat = _charge_compte(client.compte())
            return etat, etat

        def appliquer():
            avant = _charge_compte(client.compte())
            client.modifier_compte(dict(avant, weight=float(poids_kg)))
            apres = _charge_compte(client.compte())
            autres = [k for k in avant if k != "weight" and avant[k] != apres[k]]
            return {"conforme": round(float(apres["weight"])) == poids_kg,
                    "autres_champs_modifies": autres, "poids": apres["weight"]}

        actuel = lire()[0]["weight"]
        return preparer("poids", lire, appliquer, {"avant_kg": actuel, "apres_kg": poids_kg})

    @outil(_PREPARATION)
    def preparer_objectifs(objectifs: list[dict]) -> dict:
        """Prépare un changement d'objectifs : [{"type", "target", "enable"}], SANS rien envoyer.

        Seuls les types déjà présents (voir objectifs_entrainement) sont modifiables.
        """
        def fusion(actuels):
            par_type = {o["type"]: dict(o) for o in actuels}
            for voulu in objectifs:
                cible = par_type.get(voulu.get("type"))
                if cible is None:
                    raise ValueError("type d'objectif inconnu")
                if "target" in voulu:
                    if not isinstance(voulu["target"], (int, float)) or voulu["target"] < 0:
                        raise ValueError("target doit être un nombre positif")
                    cible["target"] = voulu["target"]
                if "enable" in voulu:
                    cible["enable"] = bool(voulu["enable"])
            return list(par_type.values())

        def lire():
            etat = client.objectifs()
            return etat, etat

        def appliquer():
            voulu = fusion(client.objectifs())
            client.modifier_objectifs(voulu)
            apres = client.objectifs()
            return {"conforme": apres == voulu, "objectifs": apres}

        actuels = client.objectifs()
        return preparer("objectifs", lire, appliquer, {"avant": actuels, "apres": fusion(actuels)})

    @outil(_PREPARATION)
    def preparer_modification_seance(seance_id: str, titre: str, blocs: list[dict],
                                     description: str = "") -> dict:
        """Prépare le remplacement d'une séance (format de creer_seance), SANS rien envoyer."""
        seance = metier.construire_seance(titre, description, blocs)

        def lire():
            existante(seance_id)
            detail = client.seance(seance_id)
            return detail, detail

        def appliquer():
            client.modifier_seance(seance_id, seance)
            return {"id": str(seance_id), "titre": existante(seance_id)["titre"]}

        return preparer("seance", lire, appliquer,
                        {"avant": existante(seance_id), "apres": {
                            "titre": seance["data"]["title"], "duree_s": seance["data"]["totalTime"]}})

    @outil(_PREPARATION)
    def preparer_suppression_seance(seance_id: str) -> dict:
        """Prépare la suppression d'une séance, SANS rien supprimer."""
        def lire():
            existante(seance_id)
            detail = client.seance(seance_id)
            return detail, detail

        def appliquer():
            client.supprimer_seance(seance_id)
            return {"verifiee": all(s["id"] != str(seance_id) for s in client.seances())}

        return preparer("seance-supprimee", lire, appliquer, {"a_supprimer": existante(seance_id)})

    @outil(_PREPARATION)
    def preparer_suppression_parcours(parcours_id: int) -> dict:
        """Prépare la suppression d'un de tes parcours, SANS rien supprimer."""
        def lire():
            donnees = client.un_parcours(parcours_id)
            resume = donnees["summary"]
            if not resume.get("isMine"):
                raise ValueError("ce parcours n'est pas à toi")
            return {c: resume.get(c) for c in ("title", "distance", "descr")}, donnees

        def appliquer():
            client.supprimer_parcours(parcours_id)
            for page in range(1, 51):
                lignes = client.parcours(page)
                if any(str(p.get("roadId")) == str(parcours_id) for p in lignes):
                    return {"absent_de_la_liste": False}
                if len(lignes) < 20:
                    break
            return {"absent_de_la_liste": True}

        return preparer("parcours-supprime", lire, appliquer,
                        {"a_supprimer": lire()[0],
                         "attention": "La sauvegarde garde le tracé mais ne restaure pas seule le parcours."})

    @outil(_PREPARATION)
    def preparer_renommage_sortie(sortie_id: int, titre: str) -> dict:
        """Prépare le changement de titre d'une sortie, SANS rien envoyer."""
        titre = titre.strip()[:100]
        if not titre:
            raise ValueError("il faut un titre")

        def lire():
            etat = {"rideId": int(sortie_id), "title": client.sortie(sortie_id)["title"]}
            return etat, etat

        def appliquer():
            client.renommer_sortie(sortie_id, titre)
            return {"conforme": client.sortie(sortie_id)["title"] == titre}

        return preparer("titre-sortie", lire, appliquer,
                        {"avant": lire()[0]["title"], "apres": titre})

    @outil(_DESTRUCTION)
    def confirmer(code: str) -> dict:
        """Exécute un changement préparé, après accord explicite de l'utilisateur. Sauvegarde d'abord."""
        ecriture_permise()
        return confirmations.confirmer(code)
