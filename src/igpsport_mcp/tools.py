"""MCP tools. Every change or deletion goes through prepare_* and then confirm."""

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

from . import storage, training
from .session import ApiError

CODE_LIFETIME = 600
MAX_DETAILS = 150
ROUTES_PER_PAGE = 20
_READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
_PREPARE = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
_CREATE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
_DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)


class Confirmations:
    """Single-use codes, valid 10 minutes, tied to the state read at preparation."""

    def __init__(self, backups, now=time.time):
        self._backups = backups
        self._now = now
        self._pending = {}
        self._lock = threading.Lock()

    def prepare(self, kind, read, apply, preview):
        """read() -> (fingerprint, content to back up); apply() sends and reads back."""
        fingerprint, _ = read()
        code = secrets.token_hex(4)
        with self._lock:
            now = self._now()
            self._pending = {k: v for k, v in self._pending.items() if v[0] > now}
            self._pending[code] = (now + CODE_LIFETIME, kind, json.dumps(fingerprint, sort_keys=True),
                                   read, apply)
        return {"code": code, **preview, "sent": False,
                "instruction": "Show this change to the user and call confirm with this code "
                               "only if they agree."}

    def confirm(self, code):
        with self._lock:
            request = self._pending.pop(code, None)
        if not request or request[0] <= self._now():
            raise ValueError("unknown, expired or already used code: prepare again")
        _, kind, fingerprint, read, apply = request
        current, content = read()
        if json.dumps(current, sort_keys=True) != fingerprint:
            raise ValueError("the data changed since the preparation: prepare again")
        name = self._backups.create(kind, content)
        try:
            result = apply()
        except ApiError as exc:
            raise ApiError(f"{exc} (backup: {name}). Check the state before retrying.") from None
        return {"action": kind, "backup": name, **result}


def _without_urls(value):
    """Removes addresses (signed or not), images and member ids."""
    if isinstance(value, dict):
        return {k: _without_urls(v) for k, v in value.items()
                if not any(m in k.lower() for m in ("url", "icon", "image", "thumbnail", "memberid",
                                                    "avatar", "img", "trackjsonpath"))}
    if isinstance(value, list):
        return [_without_urls(v) for v in value]
    return value


def _without_ids(zones):
    """iGPSPORT recreates the zone rows on every update, so their ids change."""
    if isinstance(zones, list):
        return [{k: v for k, v in z.items() if k != "id"} for z in zones]
    return zones


def _account_payload(account):
    """Body expected by UpdatePersonalUserInfo, built from UserInfo."""
    gender = account.get("gender", account.get("sex"))
    fields = {"areaId": account.get("cityId"), "birthDate": account.get("birthDate"), "gender": gender,
              "height": account.get("height"), "nickName": account.get("nickName"),
              "weight": account.get("weight")}
    missing = [k for k, v in fields.items() if v is None]
    if missing:
        # Sending an empty field could erase it from the account.
        raise ValueError(f"incomplete profile ({', '.join(missing)}): change the weight in the app")
    return fields


def _checked_gpx(text):
    if len(text.encode("utf-8")) > 2 * 1024 * 1024:
        raise ValueError("GPX too large (2 MB at most)")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("GPX refused (DOCTYPE not allowed)")
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        raise ValueError("unreadable GPX") from None
    points = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] in ("trkpt", "rtept")]
    if root.tag.rsplit("}", 1)[-1] != "gpx" or len(points) < 2:
        raise ValueError("this is not a GPX file with a track")
    return text.encode("utf-8")


def register(mcp, config, session, client, monitor):
    backups = storage.Backups(config.data_dir)
    downloads = storage.Downloads(config.data_dir)
    confirmations = Confirmations(backups)
    load_cache = config.data_dir / "load.json"
    load_lock = threading.Lock()

    def tool(annotations):
        def decorate(function):
            @functools.wraps(function)
            def wrapper(*args, **kwargs):
                try:
                    return function(*args, **kwargs)
                except (ApiError, ValueError) as exc:
                    raise ToolError(str(exc)) from None
                except (KeyError, TypeError) as exc:
                    raise ToolError(f"unexpected iGPSPORT response ({type(exc).__name__}): "
                                    "the API may have changed") from None
            mcp.tool(annotations=annotations)(wrapper)
            return wrapper
        return decorate

    def writes_allowed():
        if config.read_only:
            raise ValueError("server is read-only (IGP_READ_ONLY=1): nothing is written")

    def prepare(kind, read, apply, preview):
        writes_allowed()
        return confirmations.prepare(kind, read, apply, preview)

    def link(name, content):
        token = downloads.add(name, content)
        return {"file": name, "bytes": len(content),
                "link": f"{config.public_url}/files/{token}", "valid_for": "1 hour"}

    # --- reading -------------------------------------------------------------
    @tool(_READ)
    def connection_status() -> dict:
        """State of the iGPSPORT connection, sign-in page link and last daily check."""
        return {**session.status(), "page": config.login_url,
                "read_only": config.read_only, "last_check": monitor.last()}

    @tool(_READ)
    def get_profile() -> dict:
        """FTP, heart rates, weight and zones."""
        return training.summarize_profile(client.profile())

    @tool(_READ)
    def get_account() -> dict:
        """Weight, height, bike, VO2max and lifetime totals of the account."""
        account = client.account()
        fields = ("weight", "height", "bikeWeight", "bikeWheelSize", "vO2max", "ftp", "mhr", "lthr",
                  "rideNum", "rideDistance", "rideTime", "rideCalorie")
        return {f: account.get(f) for f in fields}

    @tool(_READ)
    def list_activities(count: int = 10, page: int = 1) -> dict:
        """Recorded activities, most recent first (50 per page at most)."""
        data = client.activities(max(1, page), max(1, min(count, 50)))
        return {"page": data.get("pageNo"), "pages": data.get("totalPage"),
                "total": data.get("totalRows"), "activities": _without_urls(data.get("rows") or [])}

    @tool(_READ)
    def get_activity(activity_id: int) -> dict:
        """Detail of an activity (rideId): averages, NP, IF, TSS, zones, best powers."""
        return _without_urls(client.activity(activity_id))

    @tool(_READ)
    def get_activity_laps(activity_id: int) -> list[dict]:
        """Laps of an activity."""
        return client.laps(activity_id)

    @tool(_READ)
    def analyze_activity(activity_id: int, minutes_per_block: int = 5) -> dict:
        """Analyzes the FIT file: power, HR, cadence, decoupling, zones, blocks."""
        return training.analyze_fit(client.fit(activity_id), client.profile(), minutes_per_block)

    @tool(_READ)
    def download_activity(activity_id: int, file_format: Literal["fit", "gpx", "tcx"] = "fit") -> dict:
        """Temporary link to the file of an activity (contains GPS positions)."""
        content = client.fit(activity_id) if file_format == "fit" else client.export(activity_id, file_format)
        return link(f"activity-{int(activity_id)}.{file_format}", content)

    @tool(_READ)
    def get_statistics(date: Optional[str] = None,
                       sport: Literal["all", "cycling", "running"] = "all") -> dict:
        """iGPSPORT statistics for the year containing `date` (YYYY-MM-DD): totals, months, records."""
        day = datetime.date.fromisoformat(date) if date else datetime.date.today()
        code = {"all": -1, "cycling": 0, "running": 1}[sport]
        return _without_urls(client.statistics(day.isoformat(), code))

    @tool(_READ)
    def get_training_goals() -> dict:
        """Training goals and progress. The meaning of the type numbers is not documented."""
        return {"goals": client.goals(), "progress": client.goal_progress()}

    @tool(_READ)
    def get_training_load(days: int = 42) -> dict:
        """Training load: TSS per day, CTL, ATL, TSB.

        Computed by this server from the TSS iGPSPORT gives for each activity.
        Activities without power have no TSS and count as zero.
        """
        days = max(7, min(days, 365))
        end = datetime.date.today()
        start = end - datetime.timedelta(days=days + 84)  # warm-up of the averages
        per_day, without_tss, calls, page, complete = {}, 0, 0, 1, True
        with load_lock:
            cache = storage.read_json(load_cache, {})
            while True:
                data = client.activities(page, 20)
                rows = data.get("rows") or []
                for row in rows:
                    day = training.activity_date(row["startTime"])
                    if day < start:
                        continue
                    key = str(row["rideId"])
                    if key not in cache:
                        if calls >= MAX_DETAILS:
                            complete = False
                            continue
                        calls += 1
                        cache[key] = client.activity(row["rideId"]).get("pwrTSS")
                    if cache[key]:
                        per_day[day] = per_day.get(day, 0.0) + float(cache[key])
                    else:
                        without_tss += 1
                last_page = not rows or page >= (data.get("totalPage") or 0)
                if last_page or training.activity_date(rows[-1]["startTime"]) < start:
                    break
                page += 1
            storage.write_json(load_cache, cache)
        curve = training.training_load(per_day, start, end)[-days:]
        return {"current": curve[-1], "days": curve, "activities_without_tss": without_tss,
                "complete": complete,
                "note": None if complete else "Partial history: call the tool again to complete it."}

    @tool(_READ)
    def list_routes(page: int = 1) -> dict:
        """Routes saved on the account, 20 per page (identifier: roadId)."""
        rows = client.routes(max(1, page), ROUTES_PER_PAGE)
        return {"page": max(1, page), "more": len(rows) == ROUTES_PER_PAGE, "routes": _without_urls(rows)}

    @tool(_READ)
    def get_route(route_id: int) -> dict:
        """Summary of a route (roadId from list_routes)."""
        data = client.route(route_id)
        points = (data.get("routeInfo") or {}).get("tracks") or []
        return {"summary": _without_urls(data.get("summary")), "track_points": len(points)}

    @tool(_READ)
    def list_segments(kind: Literal["favorites", "created"] = "favorites", page: int = 1) -> dict:
        """Segments the user marked as favorite or created."""
        return _without_urls(client.segments(kind, max(1, page)))

    @tool(_READ)
    def get_segment(segment_id: int) -> dict:
        """Detail of a segment (endpoint not verified on a real account)."""
        return _without_urls(client.segment(segment_id))

    @tool(_READ)
    def list_workouts() -> list[dict]:
        """Custom workouts of the account."""
        return client.workouts()

    def existing(workout_id):
        for workout in client.workouts():
            if workout["id"] == str(workout_id):
                return workout
        raise ValueError("no custom workout with this id")

    @tool(_READ)
    def get_workout(workout_id: str) -> dict:
        """Content of a custom workout."""
        existing(workout_id)
        return _without_urls(client.workout(workout_id))

    @tool(_READ)
    def export_workout(workout_id: str, file_format: Literal["json", "zwo"] = "zwo") -> dict:
        """Exports a workout (converted by this server) and gives a temporary link."""
        existing(workout_id)
        workout = client.workout(workout_id)
        if file_format == "json":
            content = json.dumps(workout, ensure_ascii=False, indent=2)
        else:
            content = training.workout_to_zwo(workout, client.profile()["member"].get("ftp"))
        return link(f"workout-{int(workout_id)}.{file_format}", content.encode("utf-8"))

    @tool(_READ)
    def list_backups() -> list[str]:
        """Backups made before each change or deletion."""
        return backups.names()[:100]

    @tool(_READ)
    def read_backup(name: str) -> dict:
        """Content of a backup, to restore previous values."""
        return {"content": _without_urls(backups.read(name))}

    # --- creations -----------------------------------------------------------
    @tool(_CREATE)
    def create_workout(title: str, blocks: list[dict], description: str = "") -> dict:
        """Creates a NEW cycling workout on the account. Ask the user for agreement first.

        blocks: steps {"name", "seconds", "watts": [min, max], "cadence": [min, max],
        "intensity": "warmup"|"active"|"rest"|"cooldown"} or repetitions
        {"name", "repeat": n, "steps": [steps]}. watts and cadence are optional.
        On error, check with list_workouts before retrying.
        """
        writes_allowed()
        workout = training.build_workout(title, description, blocks)
        key = client.create_workout(workout)
        try:
            verified = any(w["id"] == key for w in client.workouts())
        except ApiError:
            verified = False
        return {"id": key, "title": workout["data"]["title"],
                "duration_s": workout["data"]["totalTime"], "found_in_list": verified}

    @tool(_CREATE)
    def import_route(title: str, gpx: str, description: str = "") -> dict:
        """Adds a NEW route from the text of a GPX file. User agreement required."""
        writes_allowed()
        title = title.strip()[:50]
        if not title:
            raise ValueError("a title is required")
        client.import_route(title, description[:500], _checked_gpx(gpx))
        return {"imported": title, "check_with": "list_routes"}

    # --- changes and deletions, in two steps ----------------------------------
    @tool(_PREPARE)
    def prepare_power_change(
        ftp: Optional[int] = None, zone_bounds_w: Optional[list[int]] = None,
        rescale_zones: bool = True, max_hr: Optional[int] = None,
        threshold_hr: Optional[int] = None,
    ) -> dict:
        """Prepares a change of FTP, power zones, max HR or threshold HR; sends NOTHING.

        zone_bounds_w: upper limit (watts) of every zone but the last.
        Heart-rate zones are not recalculated: check them after sending.
        """
        arguments = (ftp, zone_bounds_w, rescale_zones, max_hr, threshold_hr)

        def read():
            profile = client.profile()
            member = profile["member"]
            state = {"ftp": member.get("ftp"), "max_hr": member.get("mhr"),
                     "threshold_hr": member.get("lthr"), "power": profile.get("power"),
                     "heartRate": profile.get("heartRate")}
            return state, state

        def apply():
            before = client.profile()
            wanted = training.prepare_profile(before, *arguments)
            client.update_profile(wanted)
            after = client.profile()
            others = sorted(k for k in set(before["member"]) | set(after["member"])
                            if k not in ("ftp", "mhr", "lthr")
                            and before["member"].get(k) != after["member"].get(k))
            if _without_ids(before.get("heartRate")) != _without_ids(after.get("heartRate")):
                others.append("heart-rate zones")
            matches = (_without_ids(after.get("power")) == _without_ids(wanted.get("power")) and all(
                after["member"].get(k) == wanted["member"].get(k) for k in ("ftp", "mhr", "lthr")))
            return {"as_expected": matches, "other_fields_changed": others,
                    "profile": training.summarize_profile(after)}

        profile = client.profile()
        wanted = training.prepare_profile(profile, *arguments)
        return prepare("profile", read, apply,
                       {"before": training.summarize_profile(profile),
                        "after": training.summarize_profile(wanted)})

    @tool(_PREPARE)
    def prepare_weight_change(weight_kg: int) -> dict:
        """Prepares a weight change (whole kilograms); sends NOTHING."""
        if not 30 <= weight_kg <= 200:
            raise ValueError("weight outside 30-200 kg")

        def read():
            state = _account_payload(client.account())
            return state, state

        def apply():
            before = _account_payload(client.account())
            client.update_account(dict(before, weight=float(weight_kg)))
            after = _account_payload(client.account())
            others = [k for k in before if k != "weight" and before[k] != after[k]]
            return {"as_expected": round(float(after["weight"])) == weight_kg,
                    "other_fields_changed": others, "weight": after["weight"]}

        current = read()[0]["weight"]
        return prepare("weight", read, apply, {"before_kg": current, "after_kg": weight_kg})

    @tool(_PREPARE)
    def prepare_goals_change(goals: list[dict]) -> dict:
        """Prepares a change of training goals: [{"type", "target", "enable"}]; sends NOTHING.

        Only types that already exist (see get_training_goals) can be changed.
        """
        def merge(current):
            by_type = {g["type"]: dict(g) for g in current}
            for wanted in goals:
                target = by_type.get(wanted.get("type"))
                if target is None:
                    raise ValueError("unknown goal type")
                if "target" in wanted:
                    if not isinstance(wanted["target"], (int, float)) or wanted["target"] < 0:
                        raise ValueError("target must be a positive number")
                    target["target"] = wanted["target"]
                if "enable" in wanted:
                    target["enable"] = bool(wanted["enable"])
            return list(by_type.values())

        def read():
            state = client.goals()
            return state, state

        def apply():
            wanted = merge(client.goals())
            client.update_goals(wanted)
            after = client.goals()
            return {"as_expected": after == wanted, "goals": after}

        current = client.goals()
        return prepare("goals", read, apply, {"before": current, "after": merge(current)})

    @tool(_PREPARE)
    def prepare_workout_update(workout_id: str, title: str, blocks: list[dict],
                               description: str = "") -> dict:
        """Prepares the replacement of a workout (same format as create_workout); sends NOTHING."""
        workout = training.build_workout(title, description, blocks)

        def read():
            existing(workout_id)
            detail = client.workout(workout_id)
            return detail, detail

        def apply():
            client.update_workout(workout_id, workout)
            return {"id": str(workout_id), "title": existing(workout_id)["title"]}

        return prepare("workout", read, apply,
                       {"before": existing(workout_id), "after": {
                           "title": workout["data"]["title"], "duration_s": workout["data"]["totalTime"]}})

    @tool(_PREPARE)
    def prepare_workout_delete(workout_id: str) -> dict:
        """Prepares the deletion of a workout; deletes NOTHING."""
        def read():
            existing(workout_id)
            detail = client.workout(workout_id)
            return detail, detail

        def apply():
            client.delete_workout(workout_id)
            return {"verified": all(w["id"] != str(workout_id) for w in client.workouts())}

        return prepare("workout-deleted", read, apply, {"to_delete": existing(workout_id)})

    @tool(_PREPARE)
    def prepare_route_delete(route_id: int) -> dict:
        """Prepares the deletion of one of your routes; deletes NOTHING."""
        def read():
            data = client.route(route_id)
            summary = data["summary"]
            if not summary.get("isMine"):
                raise ValueError("this route is not yours")
            return {k: summary.get(k) for k in ("title", "distance", "descr")}, data

        def apply():
            client.delete_route(route_id)
            for page in range(1, 51):
                rows = client.routes(page, ROUTES_PER_PAGE)
                if any(str(r.get("roadId")) == str(route_id) for r in rows):
                    return {"gone_from_list": False}
                if len(rows) < ROUTES_PER_PAGE:
                    break
            return {"gone_from_list": True}

        return prepare("route-deleted", read, apply,
                       {"to_delete": read()[0],
                        "warning": "The backup keeps the track but cannot restore the route by itself."})

    @tool(_PREPARE)
    def prepare_activity_rename(activity_id: int, title: str) -> dict:
        """Prepares a change of activity title; sends NOTHING."""
        title = title.strip()[:100]
        if not title:
            raise ValueError("a title is required")

        def read():
            state = {"rideId": int(activity_id), "title": client.activity(activity_id)["title"]}
            return state, state

        def apply():
            client.rename_activity(activity_id, title)
            return {"as_expected": client.activity(activity_id)["title"] == title}

        return prepare("activity-title", read, apply, {"before": read()[0]["title"], "after": title})

    @tool(_DESTRUCTIVE)
    def confirm(code: str) -> dict:
        """Runs a prepared change after the user's explicit agreement. Backs up first."""
        writes_allowed()
        return confirmations.confirm(code)
