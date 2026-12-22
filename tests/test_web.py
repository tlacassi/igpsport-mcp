"""Sécurité HTTP et outils MCP de bout en bout, avec une fausse clé Access."""

import json
import re
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from faux import EMAIL, MOT_DE_PASSE, FauxIgpsport, configuration
from igpsport_mcp.client import Client
from igpsport_mcp.controle import Controle
from igpsport_mcp.session import Gestionnaire
from igpsport_mcp.web import creer_application

CLE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
BASE = "https://igp.example.test"


def jeton_access(**changes):
    contenu = {"email": EMAIL, "aud": "aud-test", "iss": "https://eq.example.test",
               "exp": int(time.time()) + 300, **changes}
    return jwt.encode(contenu, CLE, algorithm="RS256")


def monter(tmp_path, **env):
    faux = FauxIgpsport()
    config = configuration(tmp_path, **env)
    gestionnaire = Gestionnaire(config, poster=faux.poster_connexion)
    client = Client(gestionnaire, faux)
    controle = Controle(config, client)
    application = creer_application(config, gestionnaire, client, controle,
                                    cle_de_signature=lambda _: CLE.public_key())
    return faux, gestionnaire, controle, application


@pytest.fixture
def web(tmp_path):
    faux, gestionnaire, controle, application = monter(tmp_path)
    with TestClient(application, base_url=BASE) as navigateur:
        navigateur.headers["cf-access-jwt-assertion"] = jeton_access()
        yield faux, gestionnaire, controle, navigateur


@pytest.mark.parametrize("entete", [
    None, "n-importe-quoi", jeton_access(email="autre@example.test"), jeton_access(aud="autre"),
    jeton_access(iss="https://pirate.example.test"), jeton_access(exp=1)])
def test_acces_refuse(web, entete):
    navigateur = web[3]
    del navigateur.headers["cf-access-jwt-assertion"]
    entetes = {"cf-access-jwt-assertion": entete} if entete else {}
    for chemin in ("/connexion", "/mcp", "/fichiers/x"):
        assert navigateur.get(chemin, headers=entetes).status_code == 403
    assert navigateur.get("/healthz").status_code == 200


def test_sans_access_configure_tout_est_ferme(tmp_path):
    application = monter(tmp_path, CF_ACCESS_AUD="")[3]
    with TestClient(application, base_url=BASE) as navigateur:
        assert navigateur.get("/connexion").status_code == 503
        assert navigateur.get("/healthz").status_code == 200


def saisir(navigateur, mot_de_passe, csrf=None):
    page = navigateur.get("/connexion").text
    csrf = csrf or re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return navigateur.post("/connexion", data={
        "csrf": csrf, "action": "connecter", "email": EMAIL, "mot_de_passe": mot_de_passe})


def test_connexion_csrf_et_limite(web):
    faux, _, _, navigateur = web
    assert saisir(navigateur, MOT_DE_PASSE, csrf="faux").status_code == 403
    assert faux.connexions == 0
    reponse = saisir(navigateur, MOT_DE_PASSE)
    assert reponse.status_code == 200 and "réussie" in reponse.text
    assert MOT_DE_PASSE not in reponse.text
    for _ in range(4):
        assert saisir(navigateur, "mauvais").status_code == 400
    assert saisir(navigateur, "mauvais").status_code == 429
    assert faux.connexions == 5


def outil(navigateur, nom_outil, /, **arguments):
    reponse = navigateur.post("/mcp", headers={"accept": "application/json, text/event-stream"}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": nom_outil, "arguments": arguments}})
    assert reponse.status_code == 200, reponse.text
    resultat = reponse.json()["result"]
    texte = resultat["content"][0]["text"]
    return (False, texte) if resultat.get("isError") else (True, json.loads(texte))


def test_message_avec_lien_si_non_connecte(web):
    reussi, texte = outil(web[3], "lire_profil")
    assert not reussi and f"{BASE}/connexion" in texte


def test_suppression_en_deux_temps(web):
    faux, gestionnaire, _, navigateur = web
    gestionnaire.enregistrer(EMAIL, MOT_DE_PASSE)
    _, prepare = outil(navigateur, "preparer_suppression_seance", seance_id="11")
    assert "11" in faux.seances
    _, fait = outil(navigateur, "confirmer", code=prepare["code"])
    assert fait["verifiee"] and "11" not in faux.seances
    _, sauvegarde = outil(navigateur, "lire_sauvegarde", nom=fait["sauvegarde"])
    assert sauvegarde["contenu"]["title"] == "Sweet spot"
    assert not outil(navigateur, "confirmer", code=prepare["code"])[0]


def test_changement_refuse_si_les_donnees_ont_bouge(web):
    faux, gestionnaire, _, navigateur = web
    gestionnaire.enregistrer(EMAIL, MOT_DE_PASSE)
    _, prepare = outil(navigateur, "preparer_changement_puissance", ftp=220)
    faux.profil["member"]["ftp"] = 205
    assert not outil(navigateur, "confirmer", code=prepare["code"])[0]
    assert faux.profil["member"]["ftp"] == 205


def test_poids_puissance_objectifs(web):
    faux, gestionnaire, _, navigateur = web
    gestionnaire.enregistrer(EMAIL, MOT_DE_PASSE)
    for nom, arguments in (("preparer_changement_poids", {"poids_kg": 68}),
                           ("preparer_changement_puissance", {"ftp": 220})):
        _, prepare = outil(navigateur, nom, **arguments)
        assert outil(navigateur, "confirmer", code=prepare["code"])[1]["conforme"]
    assert faux.compte["weight"] == 68 and faux.compte["cityId"] == 7


def test_parcours_du_compte_et_suppression(web):
    faux, gestionnaire, _, navigateur = web
    gestionnaire.enregistrer(EMAIL, MOT_DE_PASSE)
    _, liste = outil(navigateur, "lister_parcours")
    assert [p["roadId"] for p in liste["parcours"]] == [31, 32] and not liste["suite"]
    _, prepare = outil(navigateur, "preparer_suppression_parcours", parcours_id=31)
    _, fait = outil(navigateur, "confirmer", code=prepare["code"])
    assert fait["absent_de_la_liste"] and list(faux.parcours) == [32]


def test_lecture_seule(tmp_path):
    faux, gestionnaire, _, application = monter(tmp_path, IGP_LECTURE_SEULE="1")
    gestionnaire.enregistrer(EMAIL, MOT_DE_PASSE)
    with TestClient(application, base_url=BASE) as navigateur:
        navigateur.headers["cf-access-jwt-assertion"] = jeton_access()
        for nom, arguments in (("preparer_changement_poids", {"poids_kg": 68}),
                               ("creer_seance", {"titre": "x", "blocs": [{"secondes": 60}]}),
                               ("confirmer", {"code": "0"})):
            reussi, texte = outil(navigateur, nom, **arguments)
            assert not reussi and "lecture seule" in texte
    assert all(methode == "GET" for methode, _ in faux.appels)


def test_charge_et_controle_en_lecture(web):
    faux, gestionnaire, controle, navigateur = web
    gestionnaire.enregistrer(EMAIL, MOT_DE_PASSE)
    _, charge = outil(navigateur, "tendance_charge", jours=14)
    assert charge["actuel"]["tss"] == 84 and charge["complet"]
    assert controle.executer()["ok"]
    assert all(methode == "GET" for methode, _ in faux.appels)


def test_lien_de_fichier(web):
    _, gestionnaire, _, navigateur = web
    gestionnaire.enregistrer(EMAIL, MOT_DE_PASSE)
    _, lien = outil(navigateur, "exporter_seance", seance_id="11", format="json")
    reponse = navigateur.get(lien["lien"].removeprefix(BASE))
    assert reponse.status_code == 200 and b"Sweet spot" in reponse.content
    assert navigateur.get("/fichiers/" + "a" * 24).status_code == 404
