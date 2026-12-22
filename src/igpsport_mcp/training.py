"""Calculations without network: workouts, profile, FIT analysis, training load."""

import datetime
import io
import json
import uuid
import xml.sax.saxutils as sax

import fitdecode

# --- building a workout -----------------------------------------------------

_INTENSITIES = {"warmup": "WarmUp", "active": "Active", "rest": "Rest", "cooldown": "CoolDown"}


def _range(block, key):
    value = block.get(key)
    if value is None:
        return None
    if (not isinstance(value, list) or len(value) != 2
            or not all(isinstance(v, int) and v > 0 for v in value) or value[0] > value[1]):
        raise ValueError(f"{key} must be [min, max] with positive integers")
    return value


def _block(block, inside_repeat=False):
    if not isinstance(block, dict):
        raise ValueError("each block must be an object")
    if "repeat" in block:
        count, steps = block.get("repeat"), block.get("steps")
        if inside_repeat or not isinstance(count, int) or count < 1 or not steps:
            raise ValueError("invalid repetition (repeat >= 1, steps, no nesting)")
        return {
            "type": "Repetition", "name": str(block.get("name", "Repeat"))[:64],
            "uuid": str(uuid.uuid4()), "intensityClass": "Active", "openDuration": "false",
            "length": {"unit": "Repetition", "value": count},
            "steps": [_block(s, True) for s in steps],
        }
    seconds, intensity = block.get("seconds"), block.get("intensity", "active")
    if not isinstance(seconds, int) or seconds < 1:
        raise ValueError("seconds must be a positive integer")
    if intensity not in _INTENSITIES:
        raise ValueError(f"intensity must be one of {', '.join(_INTENSITIES)}")
    step = {
        "type": "Step", "name": str(block.get("name", "Step"))[:64], "uuid": str(uuid.uuid4()),
        "intensityClass": _INTENSITIES[intensity], "openDuration": "false",
        "length": {"unit": "Second", "value": seconds},
    }
    watts, cadence = _range(block, "watts"), _range(block, "cadence")
    if watts:
        step["intensityTarget"] = {"unit": "PowerCustom", "minValue": watts[0],
                                   "maxValue": watts[1], "value": 0}
    if cadence:
        step["cadenceTarget"] = {"unit": "Cadence", "minValue": cadence[0], "maxValue": cadence[1]}
    return step


def _duration(steps):
    return sum(s["length"]["value"] * _duration(s["steps"]) if s["type"] == "Repetition"
               else s["length"]["value"] for s in steps)


def build_workout(title, description, blocks):
    if not title.strip() or not blocks:
        raise ValueError("a title and at least one block are required")
    structure = [_block(b) for b in blocks]
    return {"data": {
        "title": title.strip()[:64], "description": description[:500],
        "totalTime": _duration(structure), "workoutType": "bike", "sportBigType": 1,
        "allowDeletion": True, "structure": structure,
    }}


def workout_to_zwo(workout, ftp):
    """.zwo file (power as a fraction of FTP). Heart-rate targets are not carried over."""
    lines = []

    def add(steps):
        for s in steps:
            if s.get("type") == "Repetition":
                for _ in range(int(s["length"]["value"])):
                    add(s.get("steps") or [])
                continue
            seconds = int(s["length"]["value"])
            target = s.get("intensityTarget") or {}
            unit, power = target.get("unit"), None
            if unit in ("PowerCustom", "PercentOfFTP"):
                middle = (target.get("minValue", 0) + target.get("maxValue", 0)) / 2
                if unit == "PercentOfFTP":
                    power = middle / 100
                elif ftp:
                    power = middle / ftp
            cadence = s.get("cadenceTarget") or {}
            attribute = ""
            if cadence.get("minValue"):
                attribute = f' Cadence="{round((cadence["minValue"] + cadence["maxValue"]) / 2)}"'
            if power:
                lines.append(f'    <SteadyState Duration="{seconds}" Power="{power:.3f}"{attribute}/>')
            else:
                lines.append(f'    <FreeRide Duration="{seconds}"{attribute}/>')

    add(workout.get("structure") or [])
    return "\n".join([
        "<workout_file>", f"  <name>{sax.escape(str(workout.get('title', '')))}</name>",
        f"  <description>{sax.escape(str(workout.get('description') or ''))}</description>",
        "  <sportType>bike</sportType>", "  <workout>", *lines, "  </workout>",
        "</workout_file>", ""])


# --- FTP and zones ----------------------------------------------------------

def prepare_profile(profile, ftp=None, bounds=None, rescale=True, max_hr=None, threshold_hr=None):
    """Copy of the profile with the changes. bounds: upper limit of every zone but the last."""
    new = json.loads(json.dumps(profile))
    member, zones = new["member"], new.get("power") or []
    old_ftp = member.get("ftp")
    if ftp is None and bounds is None and max_hr is None and threshold_hr is None:
        raise ValueError("give an FTP, zone bounds, a max HR or a threshold HR")
    if max_hr is not None:
        if not 120 <= max_hr <= 230:
            raise ValueError("max HR outside 120-230 bpm")
        member["mhr"] = max_hr
    if threshold_hr is not None:
        if not 80 <= threshold_hr <= (member.get("mhr") or 230):
            raise ValueError("threshold HR out of range (80 to max HR)")
        member["lthr"] = threshold_hr
    if ftp is not None:
        if not 50 <= ftp <= 600:
            raise ValueError("FTP outside 50-600 W")
        member["ftp"] = ftp
        if bounds is None and rescale:
            if not old_ftp or not zones:
                raise ValueError("current FTP or zones missing: give the bounds")
            bounds = [round(z["end"] * ftp / old_ftp) for z in zones[:-1]]
    if bounds is not None:
        if not zones or len(bounds) != len(zones) - 1:
            raise ValueError(f"exactly {max(len(zones) - 1, 0)} bounds are required")
        ends = list(bounds) + [zones[-1]["end"]]
        if ends[0] <= 0 or any(b <= a for a, b in zip(ends, ends[1:])):
            raise ValueError("bounds must be positive and strictly increasing")
        start = 0
        for zone, end in zip(zones, ends):
            zone["start"], zone["end"] = start, end
            start = end
    return new


def summarize_profile(profile):
    member = profile["member"]

    def zones(key):
        return [f"Z{i}: {z.get('start')}-{z.get('end')}" for i, z in enumerate(profile.get(key) or [], 1)]

    return {"ftp": member.get("ftp"), "threshold_hr": member.get("lthr"), "max_hr": member.get("mhr"),
            "weight": member.get("weight"), "power_zones_w": zones("power"),
            "heart_rate_zones_bpm": zones("heartRate")}


# --- FIT file analysis ------------------------------------------------------

_FIELDS = ("power", "heart_rate", "cadence")


def _records(content):
    with fitdecode.FitReader(io.BytesIO(content)) as reader:
        for frame in reader:
            if frame.frame_type == fitdecode.FIT_FRAME_DATA and frame.name == "record":
                instant = frame.get_value("timestamp", fallback=None)
                if instant is not None:
                    yield instant, {f: frame.get_value(f, fallback=None) for f in _FIELDS}


def _average(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values)) if values else None


def _stats(rows):
    result = {}
    for field, name in zip(_FIELDS, ("watts", "hr", "cadence")):
        values = [row[field] for row in rows]
        result[name] = _average(values)
        if field != "cadence":
            result[name + "_max"] = max((v for v in values if v is not None), default=None)
    return result


def normalized_power(watts):
    watts = [w or 0 for w in watts]
    if len(watts) < 30 or not any(watts):
        return None
    total, fourth_powers = sum(watts[:30]), []
    for i in range(30, len(watts) + 1):
        fourth_powers.append((total / 30) ** 4)
        if i < len(watts):
            total += watts[i] - watts[i - 30]
    return round((sum(fourth_powers) / len(fourth_powers)) ** 0.25)


def _minutes_in_zones(rows, field, zones):
    seconds = [0] * len(zones)
    for row in rows:
        value = row[field]
        if value is None or not zones:
            continue
        rank = next((i for i, z in enumerate(zones) if value <= z["end"]), len(zones) - 1)
        seconds[rank] += 1
    return {f"Z{i}": round(s / 60, 1) for i, s in enumerate(seconds, 1)}


def analyze_records(records, profile, minutes_per_block=5):
    """Values over the recorded seconds (one point per second, pauses excluded)."""
    per_second, previous = {}, None
    for instant, values in records:
        if previous is not None:
            gap = int((instant - previous[0]).total_seconds())
            for offset in range(1, gap if gap <= 10 else 1):  # smart recording
                per_second[int(previous[0].timestamp()) + offset] = previous[1]
        per_second[int(instant.timestamp())] = values
        previous = (instant, values)
    rows = [per_second[s] for s in sorted(per_second)]
    if not rows:
        raise ValueError("no record in the file")
    size, half = max(1, minutes_per_block) * 60, len(rows) // 2
    first, second = (_stats(rows[:half]), _stats(rows[half:])) if half else ({}, {})
    drift = None
    if all(s.get(k) for s in (first, second) for k in ("watts", "hr")):
        drift = round(100 * (1 - (second["watts"] / second["hr"]) / (first["watts"] / first["hr"])), 1)
    member = profile.get("member", {})
    np_watts = normalized_power([row["power"] for row in rows])
    return {
        "duration_min": round(len(rows) / 60, 1), **_stats(rows),
        "normalized_power": np_watts,
        "intensity_factor": round(np_watts / member["ftp"], 2) if np_watts and member.get("ftp") else None,
        "decoupling_pct": drift,
        "minutes_in_power_zones": _minutes_in_zones(rows, "power", profile.get("power") or []),
        "minutes_in_hr_zones": _minutes_in_zones(rows, "heart_rate", profile.get("heartRate") or []),
        "blocks": [dict(minute=i // 60, **_stats(rows[i:i + size]))
                   for i in range(0, len(rows), size)],
    }


def analyze_fit(content, profile, minutes_per_block=5):
    return analyze_records(_records(content), profile, minutes_per_block)


# --- training load ----------------------------------------------------------

def activity_date(text):
    """Date of an activity as the API returns it (YYYY.MM.DD)."""
    return datetime.date.fromisoformat(str(text)[:10].replace(".", "-"))


def training_load(tss_per_day, start, end):
    """CTL (42 days), ATL (7 days) and TSB (previous day's CTL - ATL), starting from zero."""
    ctl = atl = 0.0
    day, rows = start, []
    while day <= end:
        tss = tss_per_day.get(day, 0.0)
        form = ctl - atl
        ctl += (tss - ctl) / 42
        atl += (tss - atl) / 7
        rows.append({"date": day.isoformat(), "tss": round(tss), "ctl": round(ctl, 1),
                     "atl": round(atl, 1), "tsb": round(form, 1)})
        day += datetime.timedelta(days=1)
    return rows
