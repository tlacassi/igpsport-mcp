import datetime

import pytest

from faux import FauxIgpsport
from igpsport_mcp import metier


def test_zones_mises_a_l_echelle():
    nouveau = metier.preparer_profil(FauxIgpsport().profil, ftp=220)
    assert [z["end"] for z in nouveau["power"]] == [121, 165, 2000]


@pytest.mark.parametrize("arguments", [{}, {"ftp": 20}, {"bornes": [200, 100]}, {"fc_max": 300}])
def test_profil_refuse(arguments):
    with pytest.raises(ValueError):
        metier.preparer_profil(FauxIgpsport().profil, **arguments)


def test_seance_et_zwo():
    seance = metier.construire_seance("Test <&>", "", [
        {"repetitions": 2, "etapes": [{"secondes": 60, "watts": [190, 210], "cadence": [88, 92]},
                                      {"secondes": 30, "intensite": "repos"}]}])["data"]
    assert seance["totalTime"] == 180
    zwo = metier.seance_en_zwo(seance, 200)
    assert zwo.count("SteadyState") == 2 and 'Power="1.000"' in zwo and "&lt;&amp;&gt;" in zwo


def test_charge():
    debut = datetime.date(2030, 1, 1)
    courbe = metier.charge({debut: 100.0}, debut, debut + datetime.timedelta(days=1))
    assert courbe[0]["ctl"] == 2.4 and courbe[0]["atl"] == 14.3 and courbe[0]["tsb"] == 0
    assert courbe[1]["tsb"] < 0


def test_analyse():
    t0 = datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc)
    points = [(t0 + datetime.timedelta(seconds=i), {"power": 200, "heart_rate": 140, "cadence": 90})
              for i in range(120)]
    bilan = metier.analyser_enregistrements(points, FauxIgpsport().profil, 1)
    assert bilan["puissance_normalisee"] == 200 and bilan["intensite_if"] == 1.0
    assert bilan["decouplage_pct"] == 0 and len(bilan["blocs"]) == 2
