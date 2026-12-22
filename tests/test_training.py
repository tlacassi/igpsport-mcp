import datetime

import pytest

from fake import FakeIgpsport
from igpsport_mcp import training


def test_zones_are_rescaled():
    new = training.prepare_profile(FakeIgpsport().profile, ftp=220)
    assert [z["end"] for z in new["power"]] == [121, 165, 2000]


@pytest.mark.parametrize("arguments", [{}, {"ftp": 20}, {"bounds": [200, 100]}, {"max_hr": 300}])
def test_profile_refused(arguments):
    with pytest.raises(ValueError):
        training.prepare_profile(FakeIgpsport().profile, **arguments)


def test_workout_and_zwo():
    workout = training.build_workout("Test <&>", "", [
        {"repeat": 2, "steps": [{"seconds": 60, "watts": [190, 210], "cadence": [88, 92]},
                                {"seconds": 30, "intensity": "rest"}]}])["data"]
    assert workout["totalTime"] == 180
    zwo = training.workout_to_zwo(workout, 200)
    assert zwo.count("SteadyState") == 2 and 'Power="1.000"' in zwo and "&lt;&amp;&gt;" in zwo


def test_training_load():
    start = datetime.date(2030, 1, 1)
    curve = training.training_load({start: 100.0}, start, start + datetime.timedelta(days=1))
    assert curve[0]["ctl"] == 2.4 and curve[0]["atl"] == 14.3 and curve[0]["tsb"] == 0
    assert curve[1]["tsb"] < 0


def test_analysis():
    t0 = datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc)
    points = [(t0 + datetime.timedelta(seconds=i), {"power": 200, "heart_rate": 140, "cadence": 90})
              for i in range(120)]
    report = training.analyze_records(points, FakeIgpsport().profile, 1)
    assert report["normalized_power"] == 200 and report["intensity_factor"] == 1.0
    assert report["decoupling_pct"] == 0 and len(report["blocks"]) == 2
