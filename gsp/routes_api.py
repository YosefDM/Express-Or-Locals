"""Google Routes API (Compute Routes). Every request uses live traffic, so it bills as Pro.

Do not add travelAdvisory / speedReadingIntervals to the field mask or toll info:
those bill as Enterprise (1,000 free per month).
"""
import json
from dataclasses import dataclass

import requests

ENDPOINT = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = ",".join([
    "routes.duration",
    "routes.staticDuration",
    "routes.distanceMeters",
    "routes.polyline.encodedPolyline",
])

DIRECTIONS = ("lakewood", "monsey")   # lakewood = southbound, monsey = northbound
ROADWAYS = ("locals", "express")


class RouteError(Exception):
    pass


@dataclass
class RouteResult:
    duration_s: float        # with live traffic
    static_s: float          # with no traffic
    distance_m: int
    polyline: str


def load_routes(path):
    with open(path) as f:
        routes = json.load(f)
    for direction in DIRECTIONS:
        for roadway in ROADWAYS:
            r = routes.get(direction, {}).get(roadway)
            if not r:
                raise ValueError(f"{path}: missing {direction}.{roadway}")
            for p in [r.get("origin"), r.get("destination"), *r.get("via", [])]:
                if not p or p.get("lat") is None or p.get("lng") is None:
                    raise ValueError(f"{path}: {direction}.{roadway} has a point without coordinates")
    return routes


def _waypoint(point):
    loc = {"latLng": {"latitude": point["lat"], "longitude": point["lng"]}}
    if point.get("heading") is not None:
        loc["heading"] = int(point["heading"])
    return {"location": loc}


def build_body(route):
    return {
        "origin": _waypoint(route["origin"]),
        "destination": _waypoint(route["destination"]),
        "intermediates": [dict(_waypoint(p), via=True) for p in route.get("via", [])],
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE",
        "computeAlternativeRoutes": False,
    }


def _seconds(value):
    return float(str(value).rstrip("s"))


def compute_route(route, api_key, timeout=8, session=None):
    session = session or requests
    resp = session.post(
        ENDPOINT,
        json=build_body(route),
        headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": FIELD_MASK},
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RouteError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    routes = resp.json().get("routes") or []
    if not routes:
        raise RouteError("no route returned")
    r = routes[0]
    duration = _seconds(r["duration"])
    return RouteResult(
        duration_s=duration,
        static_s=_seconds(r.get("staticDuration", r["duration"])),
        distance_m=int(r.get("distanceMeters", 0)),
        polyline=r.get("polyline", {}).get("encodedPolyline", ""),
    )


def decode_polyline(encoded):
    """Google encoded polyline -> list of (lat, lng)."""
    points, index, lat, lng = [], 0, 0, 0
    while index < len(encoded):
        for is_lng in (False, True):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if is_lng:
                lng += delta
            else:
                lat += delta
        points.append((lat / 1e5, lng / 1e5))
    return points
