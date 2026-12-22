"""Calls to the unofficial iGPSPORT API (international region).

Every endpoint comes from github.com/jorge-huxley/intervalssync (MIT), from
github.com/dengxuhui/igpsport-mcp (MIT) or from the public code of app.igpsport.com.
iGPSPORT documents none of them. See docs/endpoints.md for what has been verified.
"""

import requests

from .session import ApiError, claims

BASE = "https://prod.en.igpsport.com/service"
MOBILE = f"{BASE}/mobile/api"
ACTIVITY = f"{BASE}/web-gateway/web-analyze/activity"
STATS = f"{BASE}/sportg/sporth"
ROUTES = f"{BASE}/web-gateway/roadbook4j/web-road-book"
SEGMENTS = f"{BASE}/web-gateway/segments4j/segments"
TIMEOUT = 30
MAX_SIZE = 30 * 1024 * 1024


class Client:
    def __init__(self, session, http=None):
        self._session = session
        self._http = http or requests.Session()

    # --- transport -----------------------------------------------------------
    def _headers(self, token, extra):
        headers = {
            "Authorization": f"Bearer {token}", "Accept": "application/json",
            "Accept-Language": "en", "User-Agent": "igpsport-mcp/2.0",
            "qiwu-app-version": "8.06.36", "timezone": "UTC",
        }
        member = str(claims(token).get("memberid", ""))
        if member.isdigit():
            headers["qiwu-uid"] = member
        headers.update(extra or {})
        return headers

    def _send(self, method, url, extra=None, **kwargs):
        """One request; if the token is rejected (401), one new sign-in and one retry."""
        token = self._session.token()
        for attempt in (1, 2):
            try:
                response = self._http.request(
                    method, url, headers=self._headers(token, extra), timeout=TIMEOUT,
                    allow_redirects=False, **kwargs)
            except requests.RequestException as exc:
                raise ApiError(f"network error ({type(exc).__name__})") from None
            if response.status_code != 401 or attempt == 2:
                return response
            token = self._session.token(rejected=token)

    def _call(self, method, url, **kwargs):
        response = self._send(method, url, **kwargs)
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise ApiError(f"HTTP {response.status_code}: unexpected response")
        if response.status_code != 200 or body.get("code", 0) not in (0, None):
            message = str(body.get("message") or "no message")[:200]
            raise ApiError(f"HTTP {response.status_code}, code {body.get('code')}: {message}")
        return body.get("data")

    def _object(self, method, url, **kwargs):
        data = self._call(method, url, **kwargs)
        if not isinstance(data, dict):
            raise ApiError("empty or unexpected response")
        return data

    def _list(self, method, url, **kwargs):
        data = self._call(method, url, **kwargs)
        if not isinstance(data, list):
            raise ApiError("unexpected response")
        return data

    def _download(self, url):
        """Signed address given by the API: called without the token."""
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ApiError("no download address")
        try:
            response = requests.get(url, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise ApiError(f"network error ({type(exc).__name__})") from None
        if response.status_code != 200 or len(response.content) > MAX_SIZE:
            raise ApiError("download failed")
        return response.content

    # --- activities ----------------------------------------------------------
    def activities(self, page=1, size=10):
        return self._object("GET", f"{ACTIVITY}/queryMyActivity",
                            params={"pageNo": page, "pageSize": size, "reqType": 0, "sort": 1})

    def activity(self, activity_id):
        return self._object("GET", f"{ACTIVITY}/queryActivityDetail/{int(activity_id)}")

    def laps(self, activity_id):
        return self._list("GET", f"{ACTIVITY}/queryActivityLap/{int(activity_id)}")

    def fit(self, activity_id):
        url = self.activity(activity_id).get("fitUrl")
        if not url:
            url = self._call("GET", f"{ACTIVITY}/getDownloadUrl/{int(activity_id)}")
        content = self._download(url)
        if content[8:12] != b".FIT":
            raise ApiError("the downloaded file is not a FIT file")
        return content

    def export(self, activity_id, file_format):
        path = {"gpx": "exportGpx", "tcx": "exportTcx"}[file_format]
        response = self._send("GET", f"{ACTIVITY}/{path}/{int(activity_id)}")
        if response.status_code != 200 or not response.content.lstrip().startswith(b"<?xml"):
            raise ApiError(f"{file_format} export unavailable (HTTP {response.status_code})")
        return response.content

    def rename_activity(self, activity_id, title):
        self._call("PUT", f"{ACTIVITY}/update", json={"rideId": int(activity_id), "title": title})

    # --- account, profile, statistics ----------------------------------------
    def account(self):
        return self._object("GET", f"{MOBILE}/User/UserInfo")

    def update_account(self, payload):
        self._call("POST", f"{MOBILE}/User/UpdatePersonalUserInfo", json=payload)

    def profile(self):
        data = self._object("GET", f"{MOBILE}/v2/User/UserIntervalInfo")
        for block in [data] + [data.get(k) for k in
                               ("data", "intervalInfo", "userIntervalInfo", "personalIntervalInfo")]:
            if isinstance(block, dict) and isinstance(block.get("member"), dict):
                return block
        raise ApiError("profile not found in the response")

    def update_profile(self, profile):
        self._call("POST", f"{MOBILE}/User/UpdatePersonalIntervalInfo", json=profile)

    def statistics(self, date, sport):
        return self._object(
            "GET", f"{STATS}/memberRecordPlus/getMemberDataStatisticsV4",
            params={"distanceUnit": 0, "time": date, "type": 2, "bigSportType": sport},
            extra={"platform": "web"})

    def goals(self):
        return self._list("GET", f"{MOBILE}/TrainingGoal/GetTrainingGoals")

    def goal_progress(self):
        return self._list("GET", f"{STATS}/activity/getTrainingGoalStatistics")

    def update_goals(self, goals):
        self._call("POST", f"{MOBILE}/TrainingGoal/SetTrainingGoals", json=goals)

    # --- workouts ------------------------------------------------------------
    def workouts(self):
        page, size, found = 1, 50, {}
        while True:
            data = self._call("GET", f"{MOBILE}/WorkOut/CustomWorkout",
                              params={"PageIndex": page, "PageSize": size})
            items = (data.get("items") if isinstance(data, dict) else None) or []
            before = len(found)
            for item in items:
                key = item.get("workoutId") or item.get("id")
                if key is not None:
                    found[str(key)] = item.get("title")
            if len(items) < size or len(found) == before:
                return [{"id": k, "title": v} for k, v in found.items()]
            page += 1

    def workout(self, workout_id):
        return self._object("GET", f"{MOBILE}/WorkOut/GetWorkOutDetail", params={"id": int(workout_id)})

    def create_workout(self, workout):
        data = self._call("POST", f"{MOBILE}/WorkOut/EditCustomWorkOut", json=workout)
        key = data.get("workoutId") if isinstance(data, dict) else None
        if key is None:
            raise ApiError("no workoutId in the response")
        return str(key)

    def update_workout(self, workout_id, workout):
        data = dict(workout["data"], id=str(int(workout_id)))
        self._call("POST", f"{MOBILE}/WorkOut/EditCustomWorkOut", json={"data": data})

    def delete_workout(self, workout_id):
        self._call("POST", f"{MOBILE}/WorkOut/CustomWorkOutDel",
                   params={"id": int(workout_id)}, json={})

    # --- routes --------------------------------------------------------------
    def routes(self, page=1, size=20):
        """The account's own routes. RouteListForWeb returns the public catalogue instead."""
        return self._list("GET", f"{ROUTES}/myRoadBook", params={"pageNo": page, "pageSize": size})

    def route(self, route_id):
        return self._object("GET", f"{ROUTES}/detailsRoutes/{int(route_id)}")

    def import_route(self, title, description, gpx):
        upload = self._object("GET", f"{BASE}/sportg/third-party-server/oss/getSignedUrl",
                              params={"fileExtension": ".gpx"})
        url = upload.get("signedUrl")
        if not isinstance(url, str) or not url.startswith("https://") or not upload.get("ossId"):
            raise ApiError("no upload address")
        try:
            response = requests.put(url, data=gpx, timeout=TIMEOUT)  # without the token
        except requests.RequestException as exc:
            raise ApiError(f"network error ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise ApiError(f"file upload refused (HTTP {response.status_code})")
        self._call("POST", f"{ROUTES}/uploadOssGenerateRoutes",
                   json={"fileName": f"{title}.gpx", "fileId": upload["ossId"],
                         "title": title, "description": description})

    def delete_route(self, route_id):
        self._call("DELETE", f"{ROUTES}/deleteRoadBook/{int(route_id)}")

    # --- segments ------------------------------------------------------------
    def segments(self, kind, page=1):
        path = {"favorites": "queryMyCollect", "created": "queryMyCreate"}[kind]
        return self._object("GET", f"{SEGMENTS}/{path}", params={"pageNo": page, "pageSize": 20})

    def segment(self, segment_id):
        return self._object("GET", f"{SEGMENTS}/detail/{int(segment_id)}")
