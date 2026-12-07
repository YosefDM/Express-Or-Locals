"""What the caller hears."""
import re

GREETING = "Parkway update, checking traffic now."
CLOSED = "The Parkway line is closed on Shabbos. Good Shabbos."

PLACES = {"lakewood": "To Lakewood", "monsey": "To Monsey"}


def _minutes(n):
    n = max(1, round(n))
    return f"{n} minute" if n == 1 else f"{n} minutes"


def age_phrase(age_min):
    if age_min < 1:
        return "just now"
    if age_min < 60:
        return f"{_minutes(age_min)} ago"
    hours = round(age_min / 60)
    return "1 hour ago" if hours == 1 else f"{hours} hours ago"


def reason_text(decision):
    if decision.reason == "clear":
        return "No delays on the locals."
    if decision.reason == "express_faster":
        return f"Express is {_minutes(decision.minutes)} faster."
    if decision.reason == "locals_delay":
        return f"The locals are about {_minutes(decision.minutes)} slower than normal."
    if decision.reason == "no_gain":
        return "The locals have delays, but the express isn't much faster."
    if decision.reason == "both_delay":
        if decision.minutes <= 1:
            return "Both have delays, about the same."
        return f"Both have delays. The {decision.choice} is {_minutes(decision.minutes)} faster."
    return ""


def direction_segments(direction, decision):
    """(text, is_data) pieces; is_data parts can be read in a different voice."""
    if decision is None:
        return [(f"{PLACES[direction]}:", False), ("no current information.", True)]
    return [(f"{PLACES[direction]}: take the", False), (f"{decision.choice}.", True), (reason_text(decision), True)]


def direction_text(direction, decision):
    return join(direction_segments(direction, decision))


def message_segments(parts, age_min, outdated, show_age=True):
    """parts: list of (direction, Decision or None). age_min: None if nothing is known."""
    if age_min is None:
        return [("Sorry, there is no traffic information right now. Please try again later.", False)]
    segs = [("Updated", False), (f"{age_phrase(age_min)}.", True)] if show_age else []
    if outdated:
        segs.append(("This information is outdated.", False))
    for d, dec in parts:
        segs += direction_segments(d, dec)
    return segs


def join(segments):
    return " ".join(t for t, _ in segments)


def full_message(parts, age_min, outdated, show_age=True):
    return join(message_segments(parts, age_min, outdated, show_age))


MAX_CLIP_MINUTES = 60


def data_phrases():
    """Every changing phrase the line can say; tools/make_clips.py records each one."""
    out = ["just now.", "no current information.", "locals.", "express.",
           "The locals have delays, but the express isn't much faster.",
           "No delays on the locals.", "Both have delays, about the same."]
    for n in range(1, MAX_CLIP_MINUTES + 1):
        m = _minutes(n)
        out += [f"{m} ago.", f"Express is {m} faster.", f"The locals are about {m} slower than normal.",
                f"Both have delays. The locals is {m} faster.", f"Both have delays. The express is {m} faster."]
    out += [f"{age_phrase(h * 60)}." for h in range(1, 8)]
    return out


def clip_name(text):
    """File name of the recording of a data phrase, e.g. 'express-is-6-minutes-faster.mp3'."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") + ".mp3"
