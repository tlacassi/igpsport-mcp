import time

import pytest

from faux import EMAIL, MOT_DE_PASSE, FauxIgpsport, configuration
from igpsport_mcp.client import Client
from igpsport_mcp.session import ConnexionRequise, Gestionnaire


@pytest.fixture
def monde(tmp_path):
    faux, horloge = FauxIgpsport(), [time.time()]
    gestionnaire = Gestionnaire(configuration(tmp_path), poster=faux.poster_connexion,
                                maintenant=lambda: horloge[0])
    return faux, gestionnaire, horloge


def test_jeton_reutilise_et_rien_en_clair(monde, tmp_path):
    faux, g, _ = monde
    g.enregistrer(EMAIL, MOT_DE_PASSE)
    for _ in range(5):
        Client(g, faux).profil()
    assert faux.connexions == 1
    for chemin in (tmp_path / "data").rglob("*"):
        if chemin.is_file():
            contenu = chemin.read_bytes()
            assert MOT_DE_PASSE.encode() not in contenu and EMAIL.encode() not in contenu


def test_jeton_expire_renouvele_une_fois(monde):
    faux, g, horloge = monde
    g.enregistrer(EMAIL, MOT_DE_PASSE)
    horloge[0] += 8 * 86400
    g.jeton()
    assert faux.connexions == 2


def test_refus_bloque_sans_boucle(monde):
    faux, g, horloge = monde
    g.enregistrer(EMAIL, MOT_DE_PASSE)
    faux.mot_de_passe, horloge[0] = "autre", horloge[0] + 8 * 86400
    for _ in range(3):
        with pytest.raises(ConnexionRequise, match="https://igp.example.test/connexion"):
            g.jeton()
    assert faux.connexions == 2 and g.etat()["bloque"]
    g.enregistrer(EMAIL, "autre")
    assert not g.etat()["bloque"]


def test_panne_met_en_pause(monde):
    faux, g, horloge = monde
    g.enregistrer(EMAIL, MOT_DE_PASSE)
    faux.panne, horloge[0] = True, horloge[0] + 8 * 86400
    for _ in range(3):
        with pytest.raises(ConnexionRequise):
            g.jeton()
    assert faux.connexions == 2
    faux.panne, horloge[0] = False, horloge[0] + 901
    g.jeton()
    assert faux.connexions == 3


def test_401_reconnecte_une_seule_fois(monde):
    faux, g, _ = monde
    g.enregistrer(EMAIL, MOT_DE_PASSE)
    faux.jetons_rejetes.add(g.jeton())
    Client(g, faux).profil()
    assert faux.connexions == 2


def test_401_permanent_ne_boucle_pas(monde):
    faux, g, _ = monde
    g.enregistrer(EMAIL, MOT_DE_PASSE)

    class Toujours401:
        def request(self, *a, **k):
            from faux import Reponse
            return Reponse({"code": 401}, 401)

    client = Client(g, Toujours401())
    for _ in range(10):
        with pytest.raises(Exception):
            client.profil()
    assert faux.connexions <= 1 + 4
