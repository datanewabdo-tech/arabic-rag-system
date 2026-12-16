"""Deterministic vessel/AIS functions over SSB structured data.

Every number an SSB answer states about positions, counts, distance, speed,
gaps, visits or proximity is computed here from the stored rows - never by the
LLM. Coordinates are WGS84; distances are great-circle (haversine) kilometres.

Honesty rules baked into the results:
* distance is measured along the available fixes and reports how many were used;
  a sparse track is labelled sparse and never presented as a complete route;
* speed comes from recorded SOG values only, with the observation count;
* a gap reports the last fix before it, the first after it and the duration -
  never a cause, intent or concealment claim;
* no position is interpolated and presented as observed.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

EARTH_RADIUS_KM = 6371.0088


@dataclass(frozen=True)
class Fix:
    """One recorded AIS position."""

    vessel_key: str
    mmsi: str
    at: datetime
    lat: float
    lon: float
    sog: float | None = None
    cog: float | None = None
    heading: float | None = None
    nav_status: int | None = None
    source: str | None = None


@dataclass(frozen=True)
class Vessel:
    """Vessel identity as stored by SSB."""

    key: str
    mmsi: str | None = None
    imo: str | None = None
    name: str | None = None
    flag: str | None = None
    ship_type: str | None = None


def parse_time(value: str | datetime | None) -> datetime | None:
    """ISO timestamp (``Z`` or offset) -> aware UTC datetime."""
    if value is None or isinstance(value, datetime):
        return value
    v = str(value).strip()
    if not v:
        return None
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    dt = datetime.fromisoformat(v)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _num(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_fixes(rows: list[dict[str, Any]]) -> list[Fix]:
    """Rows (column -> value, from the fixes table) -> fixes ordered by time."""
    out: list[Fix] = []
    for r in rows:
        try:
            at = parse_time(r.get("at"))
        except ValueError:  # one malformed row must not break a whole query
            continue
        lat, lon = _num(r.get("lat")), _num(r.get("lon"))
        if at is None or lat is None or lon is None:
            continue
        out.append(
            Fix(
                vessel_key=str(r.get("vessel_key") or ""),
                mmsi=str(r.get("mmsi") or ""),
                at=at,
                lat=lat,
                lon=lon,
                sog=_num(r.get("sog")),
                cog=_num(r.get("cog")),
                heading=_num(r.get("heading")),
                nav_status=int(r["nav_status"]) if _num(r.get("nav_status")) is not None else None,
                source=str(r["source"]) if r.get("source") else None,
            )
        )
    return ordered(out)


def ordered(fixes: list[Fix]) -> list[Fix]:
    return sorted(fixes, key=lambda f: f.at)


def in_range(
    fixes: list[Fix], start: datetime | None = None, end: datetime | None = None
) -> list[Fix]:
    """Fixes with ``start <= at < end`` (missing bound = open)."""
    return [f for f in fixes if (start is None or f.at >= start) and (end is None or f.at < end)]


def count_fixes(fixes: list[Fix]) -> int:
    return len(fixes)


def first_position(fixes: list[Fix]) -> Fix | None:
    return fixes[0] if fixes else None


def last_position(fixes: list[Fix]) -> Fix | None:
    return fixes[-1] if fixes else None


def nearest_position(fixes: list[Fix], when: datetime) -> Fix | None:
    """Observed fix closest in time to ``when`` (never an interpolation)."""
    return min(fixes, key=lambda f: abs((f.at - when).total_seconds())) if fixes else None


def movement_history(fixes: list[Fix]) -> list[Fix]:
    """Chronological observed positions (the track as recorded)."""
    return ordered(fixes)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def distance_summary(fixes: list[Fix]) -> dict[str, Any]:
    """Distance along the observed track vs. straight line between endpoints."""
    if len(fixes) < 2:
        return {
            "track_km": 0.0,
            "straight_km": 0.0,
            "fixes_used": len(fixes),
            "method": "haversine over consecutive observed fixes",
            "sparse": True,
        }
    track = sum(
        haversine_km(a.lat, a.lon, b.lat, b.lon) for a, b in zip(fixes, fixes[1:], strict=False)
    )
    straight = haversine_km(fixes[0].lat, fixes[0].lon, fixes[-1].lat, fixes[-1].lon)
    gaps = detect_gaps(fixes, threshold_minutes=360)
    return {
        "track_km": round(track, 3),
        "straight_km": round(straight, 3),
        "fixes_used": len(fixes),
        "method": "haversine over consecutive observed fixes",
        "sparse": len(fixes) < 3 or bool(gaps),
        "gaps": len(gaps),
    }


def speed_summary(fixes: list[Fix]) -> dict[str, Any]:
    """Statistics of the recorded SOG values (kn), never derived from positions."""
    sogs = [f.sog for f in fixes if f.sog is not None]
    if not sogs:
        return {
            "observations": 0,
            "min_kn": None,
            "max_kn": None,
            "mean_kn": None,
            "median_kn": None,
        }
    return {
        "observations": len(sogs),
        "min_kn": round(min(sogs), 2),
        "max_kn": round(max(sogs), 2),
        "mean_kn": round(statistics.fmean(sogs), 2),
        "median_kn": round(statistics.median(sogs), 2),
    }


def detect_gaps(fixes: list[Fix], threshold_minutes: float = 360) -> list[dict[str, Any]]:
    """Intervals between consecutive fixes longer than ``threshold_minutes``."""
    out: list[dict[str, Any]] = []
    for before, after in zip(fixes, fixes[1:], strict=False):
        minutes = (after.at - before.at).total_seconds() / 60
        if minutes > threshold_minutes:
            out.append({"before": before, "after": after, "minutes": round(minutes, 1)})
    return out


def time_span(fixes: list[Fix]) -> dict[str, Any]:
    """Observed span, covered span and the unobserved time inside it."""
    if not fixes:
        return {"first": None, "last": None, "covered_hours": 0.0, "gap_hours": 0.0}
    covered = (fixes[-1].at - fixes[0].at).total_seconds() / 3600
    gaps = sum(g["minutes"] for g in detect_gaps(fixes, threshold_minutes=60)) / 60
    return {
        "first": fixes[0].at,
        "last": fixes[-1].at,
        "covered_hours": round(covered, 2),
        "gap_hours": round(gaps, 2),
    }


def _cluster_visits(fixes: list[Fix], radius_km: float) -> list[dict[str, Any]]:
    """Sequential stay clusters: consecutive fixes within ``radius_km`` of the anchor."""
    visits: list[dict[str, Any]] = []
    for f in fixes:
        if visits:
            cur = visits[-1]
            if haversine_km(cur["lat"], cur["lon"], f.lat, f.lon) <= radius_km:
                cur["last_at"] = f.at
                cur["fixes"] += 1
                cur["lat"] = (cur["lat"] * (cur["fixes"] - 1) + f.lat) / cur["fixes"]
                cur["lon"] = (cur["lon"] * (cur["fixes"] - 1) + f.lon) / cur["fixes"]
                continue
        visits.append({"lat": f.lat, "lon": f.lon, "first_at": f.at, "last_at": f.at, "fixes": 1})
    return visits


def visited_locations(fixes: list[Fix], radius_km: float = 1.0) -> list[dict[str, Any]]:
    """Distinct stay areas in chronological order."""
    merged: list[dict[str, Any]] = []
    for v in _cluster_visits(fixes, radius_km):
        for m in merged:
            if haversine_km(m["lat"], m["lon"], v["lat"], v["lon"]) <= radius_km:
                m["visits"] += 1
                m["last_at"] = v["last_at"]
                m["first_at"] = min(m["first_at"], v["first_at"])
                break
        else:
            merged.append({**v, "visits": 1})
    return merged


def revisited_locations(fixes: list[Fix], radius_km: float = 1.0) -> list[dict[str, Any]]:
    """Areas the vessel returned to more than once."""
    return [v for v in visited_locations(fixes, radius_km) if v["visits"] > 1]


def vessel_aggregates(fixes: list[Fix], gap_threshold_minutes: float = 360) -> dict[str, Any]:
    """Corpus-wide AIS statistics from the actual fixes.

    Unique vessels are counted by ``vessel_key``; MMSIs separately (a vessel can
    lack one); IMO lives on the vessel records, not on the fixes. Times are the
    recorded fix timestamps and the result is always a SAMPLE description.
    """
    ordered_fixes = ordered(fixes)
    by_vessel: dict[str, list[Fix]] = {}
    for f in ordered_fixes:
        by_vessel.setdefault(f.vessel_key, []).append(f)
    counts = {k: len(v) for k, v in by_vessel.items()}
    max_gap = {
        k: max((g["minutes"] for g in detect_gaps(v, gap_threshold_minutes)), default=0.0)
        for k, v in by_vessel.items()
    }
    values = sorted(counts.values())
    return {
        "fixes": len(ordered_fixes),
        "vessels": len(by_vessel),
        "mmsi": len({f.mmsi for f in ordered_fixes if f.mmsi}),
        "first": ordered_fixes[0].at if ordered_fixes else None,
        "last": ordered_fixes[-1].at if ordered_fixes else None,
        "counts": counts,
        "max_gap_minutes": max_gap,
        "per_vessel_min": values[0] if values else 0,
        "per_vessel_median": statistics.median(values) if values else 0,
        "per_vessel_max": values[-1] if values else 0,
    }


def rank_vessels(
    counts: dict[str, int], n: int = 5, *, fewest: bool = False
) -> list[tuple[str, int]]:
    """The n vessels with the most (or fewest) fixes; ties keep a stable order."""
    return sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=not fewest)[:n]


def last_seen_by_vessel(fixes: list[Fix]) -> dict[str, datetime]:
    out: dict[str, datetime] = {}
    for f in ordered(fixes):
        out[f.vessel_key] = f.at
    return out


def count_events(rows: list[dict[str, Any]], kind: str | None = None) -> dict[str, Any]:
    """Counts of vessel-event rows, for one kind or all of them.

    ``kind`` must already be the stored value (``ais_gap``); normalisation of the
    user's wording ("AIS gap") happens in the caller, against the stored kinds.
    """
    kinds: dict[str, int] = {}
    for r in rows:
        k = str(r.get("kind") or "").strip()
        if k:
            kinds[k] = kinds.get(k, 0) + 1
    if kind is None:
        return {
            "kind": None,
            "count": sum(kinds.values()),
            "by_kind": dict(sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))),
        }
    return {"kind": kind, "count": kinds.get(kind, 0), "by_kind": kinds}


def activity_by_day(fixes: list[Fix]) -> dict[str, int]:
    """Fix count per UTC day."""
    out: dict[str, int] = {}
    for f in fixes:
        day = f.at.date().isoformat()
        out[day] = out.get(day, 0) + 1
    return dict(sorted(out.items()))


def in_bbox(
    fixes: list[Fix], min_lat: float, min_lon: float, max_lat: float, max_lon: float
) -> list[Fix]:
    """Fixes inside a bounding box (a documented area, never an invented polygon)."""
    return [f for f in fixes if min_lat <= f.lat <= max_lat and min_lon <= f.lon <= max_lon]


def within_radius(fixes: list[Fix], lat: float, lon: float, radius_km: float) -> list[Fix]:
    """Fixes within ``radius_km`` (great-circle) of a point."""
    return [f for f in fixes if haversine_km(lat, lon, f.lat, f.lon) <= radius_km]


def nearest_fix_to_point(fixes: list[Fix], lat: float, lon: float) -> Fix | None:
    """Observed fix closest to a point (no interpolation)."""
    return min(fixes, key=lambda f: haversine_km(lat, lon, f.lat, f.lon)) if fixes else None


def count_by_grid_cell(fixes: list[Fix], cell_deg: float = 1.0) -> dict[str, int]:
    """Fix count per grid cell (``lat,lon`` of the cell's lower-left corner)."""
    out: dict[str, int] = {}
    for f in fixes:
        key = f"{math.floor(f.lat / cell_deg) * cell_deg:.0f},{math.floor(f.lon / cell_deg) * cell_deg:.0f}"
        out[key] = out.get(key, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def vessel_proximity(
    a_fixes: list[Fix],
    b_fixes: list[Fix],
    *,
    max_delta_minutes: float = 30,
    radius_km: float = 2.0,
) -> list[dict[str, Any]]:
    """Pairs of A/B fixes close in BOTH time and space (never region-only matches)."""
    out: list[dict[str, Any]] = []
    b_sorted = ordered(b_fixes)
    for a in ordered(a_fixes):
        for b in b_sorted:
            minutes = abs((b.at - a.at).total_seconds()) / 60
            if minutes > max_delta_minutes:
                continue
            km = haversine_km(a.lat, a.lon, b.lat, b.lon)
            if km <= radius_km:
                out.append(
                    {
                        "a": a,
                        "b": b,
                        "minutes": round(minutes, 1),
                        "km": round(km, 3),
                    }
                )
    return out


def resolve_vessel(vessels: list[Vessel], query: str) -> tuple[Vessel | None, list[Vessel]]:
    """Resolve a vessel by MMSI/IMO/exact name first, then unique name fragment.

    Returns ``(match, candidates)``: ``match`` is None when nothing or more than
    one vessel matches - the caller must then ask for clarification instead of
    guessing.
    """
    q = (query or "").strip()
    if not q:
        return None, []
    digits = "".join(ch for ch in q if ch.isdigit())
    if len(digits) == 9:
        hits = [v for v in vessels if v.mmsi == digits]
        return (hits[0] if len(hits) == 1 else None), hits
    if len(digits) == 7:
        hits = [v for v in vessels if v.imo == digits]
        return (hits[0] if len(hits) == 1 else None), hits
    low = q.lower()
    exact = [v for v in vessels if (v.name or "").lower() == low]
    if len(exact) == 1:
        return exact[0], exact
    partial = [v for v in vessels if low and low in (v.name or "").lower()]
    return (partial[0] if len(partial) == 1 else None), partial
