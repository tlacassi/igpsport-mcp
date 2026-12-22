"""Fake in-memory iGPSPORT. All data is made up."""

import base64
import copy
import json
import time

from cryptography.fernet import Fernet

from igpsport_mcp import config as settings

PASSWORD = "fake-password"
EMAIL = "rider@example.test"


def fake_token(lifetime=604800, number=1):
    claims = base64.urlsafe_b64encode(json.dumps(
        {"exp": int(time.time()) + lifetime, "memberid": "42", "n": number}).encode()).decode().rstrip("=")
    return f"aaa.{claims}.bbb"


class Response:
    def __init__(self, body=None, status=200, content=None):
        self.status_code, self._body = status, body
        self.content = content if content is not None else json.dumps(body).encode()

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


class FakeIgpsport:
    def __init__(self):
        self.sign_ins = 0
        self.password = PASSWORD
        self.outage = False
        self.rejected_tokens = set()
        self.calls = []
        zones = [{"start": 0, "end": 110}, {"start": 110, "end": 150}, {"start": 150, "end": 2000}]
        self.profile = {"member": {"ftp": 200, "mhr": 190, "lthr": 170, "weight": 70.0},
                        "power": zones, "heartRate": [{"start": 0, "end": 190}]}
        self.account = {"cityId": 7, "birthDate": "2000-01-01", "sex": 1, "height": 180,
                        "nickName": "Test", "weight": 70.0, "email": EMAIL}
        self.workouts = {"11": {"id": 11, "title": "Sweet spot", "structure": []}}
        self.goals = [{"type": 0, "target": 1000.0, "enable": True}]
        self.routes = {31: "Made-up loop", 32: "Made-up climb"}

    def post_sign_in(self, url, json=None, **kwargs):
        self.sign_ins += 1
        if self.outage:
            return Response({"code": 1}, 503)
        if json["password"] != self.password:
            return Response({"code": 401001, "message": "refused"})
        return Response({"code": 0, "data": {"access_token": fake_token(number=self.sign_ins)}})

    def request(self, method, url, headers=None, params=None, json=None, **kwargs):
        token = headers["Authorization"].split()[1]
        if token in self.rejected_tokens:
            return Response({"code": 401}, 401)
        path = url.split("/service", 1)[1]
        self.calls.append((method, path))
        ok = lambda data: Response({"code": 0, "data": copy.deepcopy(data)})
        if path.endswith("/UserIntervalInfo"):
            return ok(self.profile)
        if path.endswith("/UpdatePersonalIntervalInfo"):
            self.profile = copy.deepcopy(json)
            for zone in self.profile["power"] + self.profile["heartRate"]:
                zone["id"] = zone.get("id", 0) + 1  # like iGPSPORT: rows are recreated
            return ok(None)
        if path.endswith("/UserInfo"):
            return ok(self.account)
        if path.endswith("/UpdatePersonalUserInfo"):
            self.account.update(weight=json["weight"], cityId=json["areaId"])
            return ok(None)
        if path.endswith("/queryMyActivity"):
            day = time.strftime("%Y.%m.%d")
            return ok({"pageNo": 1, "totalPage": 1, "totalRows": 1,
                       "rows": [{"rideId": 5, "title": "Ride", "startTime": day}]})
        if path.endswith("/queryActivityDetail/5"):
            return ok({"rideId": 5, "title": "Ride", "pwrTSS": 84.0, "fitUrl": "https://x.test/a.fit"})
        if path.endswith("/CustomWorkout"):
            return ok({"items": [{"workoutId": int(k), "title": v["title"]} for k, v in self.workouts.items()]})
        if path.endswith("/GetWorkOutDetail"):
            return ok(self.workouts[str(params["id"])])
        if path.endswith("/CustomWorkOutDel"):
            del self.workouts[str(params["id"])]
            return ok(None)
        if path.endswith("/GetTrainingGoals"):
            return ok(self.goals)
        if path.endswith("/myRoadBook"):
            return ok([{"roadId": k, "title": v} for k, v in self.routes.items()])
        if "/detailsRoutes/" in path:
            title = self.routes[int(path.rsplit("/", 1)[1])]
            return ok({"summary": {"isMine": True, "title": title}, "routeInfo": {"tracks": []}})
        if "/deleteRoadBook/" in path:
            del self.routes[int(path.rsplit("/", 1)[1])]
            return ok(None)
        return Response({"code": 404, "message": "unknown"}, 404)


def configuration(folder, **env):
    key = folder / "key"
    key.write_bytes(Fernet.generate_key())
    base = {"IGP_DATA": str(folder / "data"), "IGP_KEY_FILE": str(key),
            "IGP_PUBLIC_URL": "https://igp.example.test", "CF_ACCESS_TEAM_DOMAIN": "team.example.test",
            "CF_ACCESS_AUD": "aud-test", "IGP_ALLOWED_EMAILS": EMAIL}
    base.update(env)
    return settings.from_environment(base)
