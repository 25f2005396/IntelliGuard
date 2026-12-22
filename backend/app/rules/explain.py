"""Says in words why something was reported. States what was observed, never what anyone intends."""

from collections.abc import Callable
from typing import Any

from app.rules.engine import Finding, Zone

TITLES = {
    "zone_entry": "Restricted zone entry",
    "loitering": "Loitering",
    "boundary_crossing": "Boundary crossing",
    "fall": "Possible fall",
    "running": "Running",
    "sudden_movement": "Sudden movement",
    "inactivity": "No movement",
    "unattended_item": "Unattended item",
    "item_removed": "Item removed",
    "anomaly": "Unusual movement",
    "camera_offline": "Camera offline",
}


def summary(finding: Finding) -> str:
    details = finding.details
    who = f"{finding.class_name.capitalize()} {finding.track_number}"
    name = f"“{finding.rule.name}”"
    if finding.type in _ACTIVITIES:
        text = _ACTIVITIES[finding.type](who, details)
        return f"{text} “{details['schedule']}” was active." if details["schedule"] else text
    if finding.type == "boundary_crossing":
        way = "in the prohibited direction" if details["prohibited"] != "both" else ""
        text = f"{who} crossed the boundary {name} {way}".rstrip() + "."
    elif finding.type == "loitering":
        text = (
            f"{who} stayed in the zone {name} for {_duration(details['dwell_seconds'])}. "
            f"The limit is {_duration(details['dwell_limit'])}."
        )
    elif details["schedule_began"]:
        return f"{who} was inside the restricted zone {name} when “{details['schedule']}” began."
    elif details["appeared"]:
        text = f"{who} was already inside the restricted zone {name} when first seen."
    else:
        text = f"{who} moved from outside to inside the restricted zone {name}."
    return f"{text} “{details['schedule']}” was active." if details["schedule"] else text


def _unattended(who: str, details: dict[str, Any]) -> str:
    text = f"{who} stood alone for {_duration(details['seconds'])}."
    owner = details["owner"]
    return f"{text} Person {owner} had been with it." if owner else text


def _removed(who: str, details: dict[str, Any]) -> str:
    text = f"{who} is no longer where it stood."
    if near := details["last_near"]:
        text += f" Last close to it: person {', '.join(str(n) for n in near)}."
    return text


def _unusual(who: str, details: dict[str, Any]) -> str:
    parts = [_compare(r) for r in details["reasons"]]
    text = f"{who} moved in a way that is rare for this camera."
    return f"{text} {'. '.join(parts)}." if parts else text


def _compare(reason: dict[str, Any]) -> str:
    if reason["low"] is None:
        return f"{reason['label']}: {reason['value']}"
    unit = {"duration": " s"}.get(reason["feature"], "")
    usual = f"{reason['low']:g} to {reason['high']:g}{unit}"
    return f"{reason['label']}: {reason['value']:g}{unit}, usually {usual}"


_ACTIVITIES: dict[str, Callable[[str, dict[str, Any]], str]] = {
    "fall": lambda who, d: f"{who} went down quickly and stayed down.",
    "running": lambda who, d: f"{who} ran for {_duration(d['seconds'])}.",
    "sudden_movement": lambda who, d: f"{who} moved arms or legs suddenly after being calm.",
    "inactivity": lambda who, d: f"{who} did not move for {_duration(d['seconds'])}.",
    "unattended_item": _unattended,
    "item_removed": _removed,
    "anomaly": _unusual,
}
_NOTES = {
    "fall": "Lying down quickly on purpose can look the same.",
    "running": "Speed is estimated from the picture, in body heights per second.",
    "sudden_movement": "Experimental. Waving or exercise can look the same.",
    "inactivity": "Someone who sits or works quietly also hardly moves.",
    "unattended_item": "The owner may be close by but out of view.",
    "anomaly": "Rare does not mean wrong. The comparison knows nothing about reasons.",
    "item_removed": "The detector may have missed the item although it is still there.",
}


def limitations(finding: Finding) -> list[str]:
    """What the reader should keep in mind about this particular finding."""
    details, notes = finding.details, []
    if finding.type in _NOTES:
        notes.append(_NOTES[finding.type])
        if finding.type == "unattended_item" and not details["owner"]:
            notes.append("Nobody was seen with it, so it may have been there all along.")
        if "pose" in details and not details["pose"]:
            notes.append("The joints were not visible, so the outline of the body was used.")
        if finding.type == "anomaly":
            share = f"{details['flagged_rate']:.1%}"
            notes.append(f"About {share} of normal movement is reported as well.")
            notes.append("Judged after the object had left, so there is no video of it.")
    elif details["box"][3] >= 0.99:
        notes.append(
            "The feet are outside the picture, so the position on the ground is estimated."
        )
    if details.get("earlier_numbers"):
        numbers = ", ".join(str(n) for n in details["earlier_numbers"])
        notes.append(
            f"Tracking was interrupted for {details['hidden_seconds']} s. Someone nearby continued "
            f"as a new track (earlier {numbers}), which is assumed to be the same one."
        )
    if isinstance(finding.rule, Zone) and details.get("appeared"):
        notes.append("The way in was not seen.")
    if finding.confidence < 0.5:
        notes.append("The detector was less than 50% confident about the type of object.")
    return notes


def _duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 120:
        return f"{seconds} seconds"
    minutes, rest = divmod(seconds, 60)
    return f"{minutes} minutes" + (f" {rest} seconds" if rest else "")
