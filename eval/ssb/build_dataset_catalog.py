"""Build the SSB dataset catalogue from the sample manifest (read-only).

Writes ``backend/app/ssb/dataset_catalog.json``: one entry per dataset family
with its source file, format, sample/source counts, cap, languages, timestamp,
coordinate and identifier fields, canonical/derived status, duplicate origin and
provenance. The runtime inventory (``app.ssb.query.dataset_inventory``) merges
this catalogue with what is actually ingested in the RAG registry.

    python eval/ssb/build_dataset_catalog.py ["D:\\Rag project\\CHINA\\SSB-RAG-Sample"]
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

DEFAULT = Path(r"D:\Rag project\CHINA\SSB-RAG-Sample")
OUT = Path(__file__).resolve().parents[2] / "backend" / "app" / "ssb" / "dataset_catalog.json"

FAMILY_FILES = {
    "observations": "observations/{kind}.jsonl",
    "vessels": "vessels/tracked-vessels.jsonl",
    "vessel_events": "vessels/events.jsonl",
    "area_contacts": "vessels/area-contacts.jsonl",
    "area_sweeps": "vessels/area-sweeps.jsonl",
    "vessel_tracks": "vessels/tracks.jsonl",
    "screening_alert_state": "vessels/screening-state.jsonl",
    "ais_contacts": "naval/ais-contacts.jsonl",
    "ship_sightings": "naval/ship-sightings.jsonl",
    "place_cache": "naval/place-cache.jsonl",
    "map_events": "maps/map-events.jsonl",
    "source_runs": "observations/source_runs.jsonl",
}

DESCRIPTIONS = {
    "observations/news": ("news items", "أخبار"),
    "observations/telegram": ("Telegram posts", "منشورات تليجرام"),
    "observations/taranis": ("Taranis / X items", "عناصر تيرانيس / إكس"),
    "observations/strike": ("strike reports", "تقارير ضربات"),
    "observations/conflict": ("conflict reports", "تقارير صراع"),
    "observations/maritime": ("maritime alerts", "تنبيهات بحرية"),
    "observations/alert": ("air-raid alerts", "تنبيهات غارات"),
    "observations/gps": ("GNSS interference cells", "خلايا تشويش GNSS"),
    "observations/gps-event": ("GNSS spoofing/jamming events", "أحداث انتحال/تشويش GNSS"),
    "observations/flight": ("aircraft positions", "مواقع الطائرات"),
    "observations/drone": ("drone tracks", "مسارات الطائرات المسيرة"),
    "observations/thermal": ("thermal detections", "رصد حراري"),
    "observations/ship": ("ship positions", "مواقع السفن"),
    "observations/market": ("market snapshots", "لقطات السوق"),
    "vessels/": ("tracked vessels", "سفن متتبعة"),
    "vessel_events/": ("vessel events", "أحداث السفن"),
    "area_contacts/": ("Egypt-waters AIS contacts", "جهات اتصال AIS في المياه المصرية"),
    "area_sweeps/": ("AIS area sweeps", "مسوحات مناطق AIS"),
    "ship_sightings/": ("naval ship sightings", "مشاهدات سفن بحرية"),
    "ais_contacts/": ("military AIS contacts", "جهات اتصال AIS عسكرية"),
    "screening_alert_state/": ("vessel screening states", "حالات فحص السفن"),
    "vessel_tracks/": ("downsampled AIS tracks", "مسارات AIS مختصرة"),
    "place_cache/": ("geocoded place names", "أسماء أماكن مرمزة"),
    "map_events/": ("map events", "أحداث الخريطة"),
    "source_runs/": ("collection-job health (operational)", "حالة وظائف الجمع (تشغيلية)"),
    "reports": ("generated reports (DOCX)", "تقارير منشأة (DOCX)"),
    "documentation": ("sample documentation", "توثيق العينة"),
    "structured tables": ("queryable structured tables", "جداول منظمة قابلة للاستعلام"),
}


def _csv_rows(path: Path) -> int:
    with path.open(encoding="utf-8", newline="") as fh:
        return sum(1 for _ in csv.reader(fh)) - 1


def _lang(text: str) -> str:
    ar = sum("\u0600" <= ch <= "\u06ff" for ch in text)
    en = sum(ch.isascii() and ch.isalpha() for ch in text)
    cy = sum("\u0400" <= ch <= "\u04ff" for ch in text)
    if cy > ar and cy > en:
        return "cyrillic"
    if ar > en:
        return "ar"
    if en > ar:
        return "en"
    return "mixed/none"


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    full = manifest["observations"]["fullCountsByKind"]
    caps = manifest["observations"]["sampledCaps"]
    docs = [
        json.loads(line)
        for line in (root / "documents.jsonl").open(encoding="utf-8")
        if line.strip()
    ]
    langs: dict[str, Counter[str]] = defaultdict(Counter)
    fields: dict[str, set[str]] = defaultdict(set)
    geo: Counter[str] = Counter()
    for d in docs:
        m = d["metadata"]
        fam = f"{m.get('collection')}/{m.get('kind') or ''}"
        langs[fam][_lang(d.get("text") or "")] += 1
        fields[fam].update(k for k, v in m.items() if v not in (None, "", [], {}))
        if m.get("lat") is not None:
            geo[fam] += 1
    families: Counter[str] = Counter()
    for d in docs:
        m = d["metadata"]
        families[f"{m.get('collection')}/{m.get('kind') or ''}"] += 1
    entries = []
    for fam, n in sorted(families.items()):
        coll, _, kind = fam.partition("/")
        en, ar = DESCRIPTIONS.get(fam, DESCRIPTIONS.get(f"{coll}/", (fam, fam)))
        fset = fields[fam]
        entries.append(
            {
                "dataset_id": fam,
                "dataset_name_en": en,
                "dataset_name_ar": ar,
                "source_file": (
                    FAMILY_FILES["observations"].format(kind=kind)
                    if coll == "observations"
                    else FAMILY_FILES.get(coll, "documents.jsonl")
                ),
                "source_type": "record_collection",
                "source_format": "jsonl",
                "available_count": n,
                "source_total": full.get(kind) if coll == "observations" else None,
                "sample_cap": caps.get(kind) if coll == "observations" else None,
                "language": dict(langs[fam]),
                "timestamp_fields": [f for f in ("occurred_at", "recorded_at") if f in fset],
                "coordinate_fields": ["lat", "lon"] if geo[fam] else [],
                "identifier_fields": [
                    f for f in ("id", "vessel_key", "mmsi", "imo", "external_id") if f in fset
                ],
                "canonical_or_derived": "canonical",
                "duplicate_of": "documents.jsonl",
                "ingestion_status": "not_ingested",
                "provenance": "documents.jsonl records; manifest.json fullCountsByKind/sampledCaps",
            }
        )
    extras = [
        {
            "dataset_id": "ais_fixes",
            "dataset_name_en": "AIS fixes",
            "dataset_name_ar": "نقاط AIS",
            "source_file": "vessels/fixes.csv",
            "source_type": "structured_table",
            "source_format": "csv",
            "available_count": _csv_rows(root / "vessels/fixes.csv"),
            "source_total": None,
            "sample_cap": None,
            "language": "n/a",
            "timestamp_fields": ["at"],
            "coordinate_fields": ["lat", "lon"],
            "identifier_fields": ["vessel_key", "mmsi"],
            "canonical_or_derived": "canonical",
            "duplicate_of": None,
            "ingestion_status": "not_ingested",
            "provenance": "vessels/fixes.csv (full stored AIS fixes for the sampled hulls)",
        },
        {
            "dataset_id": "locations_export",
            "dataset_name_en": "Flat location export",
            "dataset_name_ar": "تصدير المواقع المسطح",
            "source_file": "locations.csv",
            "source_type": "derived_export",
            "source_format": "csv",
            "available_count": _csv_rows(root / "locations.csv"),
            "source_total": None,
            "sample_cap": None,
            "language": "n/a",
            "timestamp_fields": ["occurred_at"],
            "coordinate_fields": ["lat", "lon"],
            "identifier_fields": ["id"],
            "canonical_or_derived": "derived",
            "duplicate_of": "documents.jsonl",
            "ingestion_status": "not_ingested",
            "provenance": "derived from geolocated records; id form and coverage are inconsistent",
        },
        {
            "dataset_id": "geojson_exports",
            "dataset_name_en": "GeoJSON point/map/track exports",
            "dataset_name_ar": "تصدير GeoJSON للنقاط والخريطة والمسارات",
            "source_file": "maps/*.geojson",
            "source_type": "derived_export",
            "source_format": "geojson",
            "available_count": manifest["totals"]["geojsonFeatures"],
            "source_total": None,
            "sample_cap": None,
            "language": "n/a",
            "timestamp_fields": ["occurred_at", "first_at", "last_at"],
            "coordinate_fields": ["coordinates"],
            "identifier_fields": ["id", "vessel_key", "mmsi"],
            "canonical_or_derived": "derived",
            "duplicate_of": "documents.jsonl",
            "ingestion_status": "not_ingested",
            "provenance": "maps/*.geojson (derived from the same records; vessel tracks are the only geometry detail)",
        },
        {
            "dataset_id": "reports",
            "dataset_name_en": "Generated reports (DOCX)",
            "dataset_name_ar": "تقارير منشأة (DOCX)",
            "source_file": "reports/",
            "source_type": "document",
            "source_format": "docx",
            "available_count": 11,
            "source_total": None,
            "sample_cap": None,
            "language": "ar+en",
            "timestamp_fields": [],
            "coordinate_fields": [],
            "identifier_fields": [],
            "canonical_or_derived": "canonical",
            "duplicate_of": None,
            "ingestion_status": "not_ingested",
            "provenance": "reports/*.docx (TXT exports and the guide PDF are documented duplicates)",
        },
        {
            "dataset_id": "documentation",
            "dataset_name_en": "Sample documentation",
            "dataset_name_ar": "توثيق العينة",
            "source_file": "README.md, DATA_DICTIONARY.md, schema.sql, reports/README.md",
            "source_type": "document",
            "source_format": "md+sql",
            "available_count": 4,
            "source_total": None,
            "sample_cap": None,
            "language": "en",
            "timestamp_fields": [],
            "coordinate_fields": [],
            "identifier_fields": [],
            "canonical_or_derived": "canonical",
            "duplicate_of": None,
            "ingestion_status": "not_ingested",
            "provenance": "top-level documentation files",
        },
    ]
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "sample_root": str(root),
        "sample_generated_at": manifest.get("generatedAt"),
        "sample_scale": manifest.get("scale"),
        "source_project_root": manifest.get("projectRoot"),
        "note": (
            "Available counts are the sample's own counts. For observations the "
            "upstream SSB store totals (source_total) are larger than the sample "
            "(sample_cap); never present a sample count as an upstream total."
        ),
        "descriptions": {k: {"en": v[0], "ar": v[1]} for k, v in DESCRIPTIONS.items()},
        "datasets": entries + extras,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT} with {len(payload['datasets'])} datasets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
