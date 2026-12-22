"""Calculs sans réseau : séances, profil, analyse FIT, charge d'entraînement."""

import datetime
import io
import json
import uuid
import xml.sax.saxutils as sax

import fitdecode

# --- construction d'une séance ----------------------------------------------

_INTENSITES = {"echauffement": "WarmUp", "actif": "Active",
               "repos": "Rest", "retour_au_calme": "CoolDown"}


def _plage(bloc, cle):
    valeur = bloc.get(cle)
    if valeur is None:
        return None
    if (not isinstance(valeur, list) or len(valeur) != 2
            or not all(isinstance(v, int) and v > 0 for v in valeur) or valeur[0] > valeur[1]):
        raise ValueError(f"{cle} doit être [min, max] en entiers positifs")
    return valeur


def _bloc(bloc, dans_repetition=False):
    if not isinstance(bloc, dict):
        raise ValueError("chaque bloc doit être un objet")
    if "repetitions" in bloc:
        n, etapes = bloc.get("repetitions"), bloc.get("etapes")
        if dans_repetition or not isinstance(n, int) or n < 1 or not etapes:
            raise ValueError("répétition invalide (repetitions >= 1, etapes, pas d'imbrication)")
        return {
            "type": "Repetition", "name": str(bloc.get("nom", "Répétition"))[:64],
            "uuid": str(uuid.uuid4()), "intensityClass": "Active", "openDuration": "false",
            "length": {"unit": "Repetition", "value": n},
            "steps": [_bloc(e, True) for e in etapes],
        }
    secondes, intensite = bloc.get("secondes"), bloc.get("intensite", "actif")
    if not isinstance(secondes, int) or secondes < 1:
        raise ValueError("secondes doit être un entier positif")
    if intensite not in _INTENSITES:
        raise ValueError(f"intensite doit être parmi {', '.join(_INTENSITES)}")
    etape = {
        "type": "Step", "name": str(bloc.get("nom", "Étape"))[:64], "uuid": str(uuid.uuid4()),
        "intensityClass": _INTENSITES[intensite], "openDuration": "false",
        "length": {"unit": "Second", "value": secondes},
    }
    watts, cadence = _plage(bloc, "watts"), _plage(bloc, "cadence")
    if watts:
        etape["intensityTarget"] = {"unit": "PowerCustom", "minValue": watts[0],
                                    "maxValue": watts[1], "value": 0}
    if cadence:
        etape["cadenceTarget"] = {"unit": "Cadence", "minValue": cadence[0], "maxValue": cadence[1]}
    return etape


def _duree(etapes):
    return sum(e["length"]["value"] * _duree(e["steps"]) if e["type"] == "Repetition"
               else e["length"]["value"] for e in etapes)


def construire_seance(titre, description, blocs):
    if not titre.strip() or not blocs:
        raise ValueError("il faut un titre et au moins un bloc")
    structure = [_bloc(b) for b in blocs]
    return {"data": {
        "title": titre.strip()[:64], "description": description[:500],
        "totalTime": _duree(structure), "workoutType": "bike", "sportBigType": 1,
        "allowDeletion": True, "structure": structure,
    }}


def seance_en_zwo(seance, ftp):
    """Fichier .zwo (puissance en fraction de la FTP). Les cibles FC ne sont pas reprises."""
    lignes = []

    def ajouter(etapes):
        for e in etapes:
            if e.get("type") == "Repetition":
                for _ in range(int(e["length"]["value"])):
                    ajouter(e.get("steps") or [])
                continue
            duree = int(e["length"]["value"])
            cible = e.get("intensityTarget") or {}
            unite, puissance = cible.get("unit"), None
            if unite in ("PowerCustom", "PercentOfFTP"):
                milieu = (cible.get("minValue", 0) + cible.get("maxValue", 0)) / 2
                if unite == "PercentOfFTP":
                    puissance = milieu / 100
                elif ftp:
                    puissance = milieu / ftp
            cadence = e.get("cadenceTarget") or {}
            attribut = ""
            if cadence.get("minValue"):
                attribut = f' Cadence="{round((cadence["minValue"] + cadence["maxValue"]) / 2)}"'
            if puissance:
                lignes.append(f'    <SteadyState Duration="{duree}" Power="{puissance:.3f}"{attribut}/>')
            else:
                lignes.append(f'    <FreeRide Duration="{duree}"{attribut}/>')

    ajouter(seance.get("structure") or [])
    return "\n".join([
        "<workout_file>", f"  <name>{sax.escape(str(seance.get('title', '')))}</name>",
        f"  <description>{sax.escape(str(seance.get('description') or ''))}</description>",
        "  <sportType>bike</sportType>", "  <workout>", *lignes, "  </workout>",
        "</workout_file>", ""])


# --- FTP et zones -----------------------------------------------------------

def preparer_profil(profil, ftp=None, bornes=None, recalculer=True, fc_max=None, fc_seuil=None):
    """Copie du profil avec les changements. bornes : limites hautes de toutes les zones sauf la dernière."""
    nouveau = json.loads(json.dumps(profil))
    membre, zones = nouveau["member"], nouveau.get("power") or []
    ancienne = membre.get("ftp")
    if ftp is None and bornes is None and fc_max is None and fc_seuil is None:
        raise ValueError("indique une FTP, des bornes de zones, une FC max ou une FC seuil")
    if fc_max is not None:
        if not 120 <= fc_max <= 230:
            raise ValueError("FC max hors de la plage 120-230 bpm")
        membre["mhr"] = fc_max
    if fc_seuil is not None:
        if not 80 <= fc_seuil <= (membre.get("mhr") or 230):
            raise ValueError("FC seuil hors plage (80 à FC max)")
        membre["lthr"] = fc_seuil
    if ftp is not None:
        if not 50 <= ftp <= 600:
            raise ValueError("FTP hors de la plage 50-600 W")
        membre["ftp"] = ftp
        if bornes is None and recalculer:
            if not ancienne or not zones:
                raise ValueError("FTP ou zones actuelles absentes : fournis les bornes")
            bornes = [round(z["end"] * ftp / ancienne) for z in zones[:-1]]
    if bornes is not None:
        if not zones or len(bornes) != len(zones) - 1:
            raise ValueError(f"il faut exactement {max(len(zones) - 1, 0)} bornes")
        fins = list(bornes) + [zones[-1]["end"]]
        if fins[0] <= 0 or any(b <= a for a, b in zip(fins, fins[1:])):
            raise ValueError("les bornes doivent être positives et strictement croissantes")
        debut = 0
        for zone, fin in zip(zones, fins):
            zone["start"], zone["end"] = debut, fin
            debut = fin
    return nouveau


def resumer_profil(profil):
    membre = profil["member"]

    def zones(cle):
        return [f"Z{i} : {z.get('start')}-{z.get('end')}" for i, z in enumerate(profil.get(cle) or [], 1)]

    return {"ftp": membre.get("ftp"), "lthr": membre.get("lthr"), "fc_max": membre.get("mhr"),
            "poids": membre.get("weight"), "zones_puissance_w": zones("power"),
            "zones_cardiaques_bpm": zones("heartRate")}


# --- analyse d'un fichier FIT -------------------------------------------------

_CHAMPS = ("power", "heart_rate", "cadence")


def _enregistrements(contenu):
    with fitdecode.FitReader(io.BytesIO(contenu)) as lecteur:
        for trame in lecteur:
            if trame.frame_type == fitdecode.FIT_FRAME_DATA and trame.name == "record":
                instant = trame.get_value("timestamp", fallback=None)
                if instant is not None:
                    yield instant, {c: trame.get_value(c, fallback=None) for c in _CHAMPS}


def _moyenne(valeurs):
    valeurs = [v for v in valeurs if v is not None]
    return round(sum(valeurs) / len(valeurs)) if valeurs else None


def _stats(lignes):
    sortie = {}
    for cle, nom in zip(_CHAMPS, ("watts", "fc", "cadence")):
        valeurs = [ligne[cle] for ligne in lignes]
        sortie[nom] = _moyenne(valeurs)
        if cle != "cadence":
            sortie[nom + "_max"] = max((v for v in valeurs if v is not None), default=None)
    return sortie


def puissance_normalisee(watts):
    watts = [w or 0 for w in watts]
    if len(watts) < 30 or not any(watts):
        return None
    total, puissances4 = sum(watts[:30]), []
    for i in range(30, len(watts) + 1):
        puissances4.append((total / 30) ** 4)
        if i < len(watts):
            total += watts[i] - watts[i - 30]
    return round((sum(puissances4) / len(puissances4)) ** 0.25)


def _minutes_zones(lignes, cle, zones):
    secondes = [0] * len(zones)
    for ligne in lignes:
        valeur = ligne[cle]
        if valeur is None or not zones:
            continue
        rang = next((i for i, z in enumerate(zones) if valeur <= z["end"]), len(zones) - 1)
        secondes[rang] += 1
    return {f"Z{i}": round(s / 60, 1) for i, s in enumerate(secondes, 1)}


def analyser_enregistrements(enregistrements, profil, minutes_par_bloc=5):
    """Valeurs sur les secondes enregistrées (un point par seconde, pauses exclues)."""
    par_seconde, precedent = {}, None
    for instant, valeurs in enregistrements:
        if precedent is not None:
            ecart = int((instant - precedent[0]).total_seconds())
            for decalage in range(1, ecart if ecart <= 10 else 1):  # enregistrement intelligent
                par_seconde[int(precedent[0].timestamp()) + decalage] = precedent[1]
        par_seconde[int(instant.timestamp())] = valeurs
        precedent = (instant, valeurs)
    lignes = [par_seconde[c] for c in sorted(par_seconde)]
    if not lignes:
        raise ValueError("aucun enregistrement dans le fichier")
    taille, moitie = max(1, minutes_par_bloc) * 60, len(lignes) // 2
    premiere, seconde = (_stats(lignes[:moitie]), _stats(lignes[moitie:])) if moitie else ({}, {})
    derive = None
    if all(s.get(c) for s in (premiere, seconde) for c in ("watts", "fc")):
        derive = round(100 * (1 - (seconde["watts"] / seconde["fc"])
                              / (premiere["watts"] / premiere["fc"])), 1)
    membre = profil.get("member", {})
    np_watts = puissance_normalisee([ligne["power"] for ligne in lignes])
    return {
        "duree_min": round(len(lignes) / 60, 1), **_stats(lignes),
        "puissance_normalisee": np_watts,
        "intensite_if": round(np_watts / membre["ftp"], 2) if np_watts and membre.get("ftp") else None,
        "decouplage_pct": derive,
        "minutes_zones_puissance": _minutes_zones(lignes, "power", profil.get("power") or []),
        "minutes_zones_fc": _minutes_zones(lignes, "heart_rate", profil.get("heartRate") or []),
        "blocs": [dict(minute=i // 60, **_stats(lignes[i:i + taille]))
                  for i in range(0, len(lignes), taille)],
    }


def analyser_fit(contenu, profil, minutes_par_bloc=5):
    return analyser_enregistrements(_enregistrements(contenu), profil, minutes_par_bloc)


# --- charge d'entraînement -----------------------------------------------------

def date_sortie(texte):
    """Date d'une sortie telle que l'API la donne (AAAA.MM.JJ)."""
    return datetime.date.fromisoformat(str(texte)[:10].replace(".", "-"))


def charge(tss_par_jour, debut, fin):
    """CTL (42 jours), ATL (7 jours) et TSB (CTL - ATL de la veille), à partir de zéro."""
    ctl = atl = 0.0
    jour, lignes = debut, []
    while jour <= fin:
        tss = tss_par_jour.get(jour, 0.0)
        forme = ctl - atl
        ctl += (tss - ctl) / 42
        atl += (tss - atl) / 7
        lignes.append({"date": jour.isoformat(), "tss": round(tss), "ctl": round(ctl, 1),
                       "atl": round(atl, 1), "tsb": round(forme, 1)})
        jour += datetime.timedelta(days=1)
    return lignes
