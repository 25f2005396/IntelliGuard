"""Says in words why something was reported. States what was observed, never what anyone intends."""

from app.rules.engine import Finding, Zone

TITLES = {
    "zone_entry": "Restricted zone entry",
    "loitering": "Loitering",
    "boundary_crossing": "Boundary crossing",
}


def summary(finding: Finding) -> str:
    details = finding.details
    who = f"{finding.class_name.capitalize()} {finding.track_number}"
    name = f"“{finding.rule.name}”"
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


def limitations(finding: Finding) -> list[str]:
    """What the reader should keep in mind about this particular finding."""
    details, notes = finding.details, []
    if details["box"][3] >= 0.99:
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
