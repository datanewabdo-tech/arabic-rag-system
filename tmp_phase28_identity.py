"""Phase 2.8 read-only identity analysis over the ingested SSB structured tables.

Separates verified identifier evidence from name-only mentions, counts unique
identities by union-find over co-occurring MMSI/IMO, and reports conflicts and
cross-dataset coverage. Writes nothing.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

import duckdb
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import get_engine

MMSI_RE = re.compile(r"^\d{9}$")
IMO_RE = re.compile(r"^\d{7}$")
TABLE_KEYS = (
    "ssb:table:fixes",
    "ssb:table:tracked-vessels",
    "ssb:table:vessel-events",
    "ssb:table:ship-sightings",
    "ssb:table:ais-contacts",
    "ssb:table:area-contacts",
    "ssb:table:screening-state",
    "ssb:table:map-events",
)


def norm_id(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s or None


def imo_valid(v: str) -> bool:
    if not IMO_RE.match(v):
        return False
    d = [int(c) for c in v]
    return d[6] == sum(d[i] * (7 - i) for i in range(6)) % 10


def norm_name(v: Any) -> str | None:
    if v is None:
        return None
    s = unicodedata.normalize("NFKC", str(v))
    s = " ".join(s.split()).casefold()
    return s or None


def parse_key(v: Any) -> tuple[str, str] | None:
    if v is None:
        return None
    s = str(v).strip().lower()
    for prefix in ("mmsi:", "imo:"):
        if s.startswith(prefix):
            return prefix[:-1], s[len(prefix):].strip()
    return None


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra

    def groups(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for x in list(self.parent):
            out[self.find(x)].add(x)
        return out


def main() -> int:
    s = Settings()
    engine = get_engine(s)
    root = s.storage_root
    with engine.connect() as c:
        recs = c.execute(
            text(
                "SELECT d.document_key, dv.id FROM tables t "
                "JOIN document_versions dv ON dv.id=t.version_id "
                "JOIN documents d ON d.id=dv.document_id "
                "WHERE d.document_key = ANY(:keys) AND d.deleted_at IS NULL "
                "ORDER BY d.document_key"
            ),
            {"keys": list(TABLE_KEYS)},
        ).all()
    out: dict[str, Any] = {}
    rows_by_ds: dict[str, list[dict[str, Any]]] = {}
    total_rows = 0
    for key, version_id in recs:
        path = root / "derived" / str(version_id) / "tables.duckdb"
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{path.as_posix()}' AS v (READ_ONLY)")
            t = con.execute("SHOW TABLES FROM v").fetchone()[0]
            cur = con.execute(f'SELECT * FROM v."{t}"')
            cols = [d[0] for d in cur.description or []]
            rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        finally:
            con.close()
        rows_by_ds[key] = rows
        total_rows += len(rows)
    out["records_examined"] = total_rows
    out["rows_per_dataset"] = {k.split(":")[-1]: len(v) for k, v in rows_by_ds.items()}
    out["total_rows_flagged"] = {
        k.split(":")[-1]: sum(1 for r in v if str(r.get("is_total_row")).lower() == "true")
        for k, v in rows_by_ds.items()
    }

    # identifier values per dataset
    per_ds: dict[str, dict[str, set[str]]] = {}
    for key, rows in rows_by_ds.items():
        ds = key.split(":")[-1]
        mmsi: set[str] = set()
        imo: set[str] = set()
        names: set[str] = set()
        calls: set[str] = set()
        key_mmsi: set[str] = set()
        key_imo: set[str] = set()
        for r in rows:
            m = norm_id(r.get("mmsi"))
            if m:
                mmsi.add(m)
            i = norm_id(r.get("imo"))
            if i:
                imo.add(i)
            n = norm_name(r.get("name") or r.get("ship"))
            if n:
                names.add(n)
            cs = norm_id(r.get("callsign"))
            if cs:
                calls.add(cs)
            pk = parse_key(r.get("vessel_key") or r.get("key"))
            if pk:
                (key_mmsi if pk[0] == "mmsi" else key_imo).add(pk[1])
        per_ds[ds] = {
            "mmsi": mmsi,
            "imo": imo,
            "names": names,
            "callsigns": calls,
            "key_mmsi": key_mmsi,
            "key_imo": key_imo,
        }
    out["per_dataset"] = {
        ds: {k: len(v) for k, v in vals.items()} for ds, vals in per_ds.items()
    }

    all_mmsi = set().union(*(v["mmsi"] | v["key_mmsi"] for v in per_ds.values()))
    all_imo = set().union(*(v["imo"] | v["key_imo"] for v in per_ds.values()))
    out["all_mmsi"] = {
        "distinct": len(all_mmsi),
        "valid": len([m for m in all_mmsi if MMSI_RE.match(m)]),
        "invalid": sorted(m for m in all_mmsi if not MMSI_RE.match(m))[:20],
        "shorter_than_9_digits": sorted(m for m in all_mmsi if len(m) < 9)[:20],
    }
    out["all_imo"] = {
        "distinct": len(all_imo),
        "valid_check_digit": len([i for i in all_imo if imo_valid(i)]),
        "invalid": sorted(i for i in all_imo if not imo_valid(i))[:20],
    }
    all_names = set().union(*(v["names"] for v in per_ds.values()))
    out["all_names"] = {"distinct_normalized": len(all_names)}

    # co-occurrence evidence: (mmsi, imo) pairs from the same row
    uf = UnionFind()
    for node in [f"mmsi:{m}" for m in all_mmsi] + [f"imo:{i}" for i in all_imo]:
        uf.find(node)
    pair_rows = 0
    for key, rows in rows_by_ds.items():
        for r in rows:
            m = norm_id(r.get("mmsi"))
            i = norm_id(r.get("imo"))
            pk = parse_key(r.get("vessel_key") or r.get("key"))
            if pk and pk[0] == "mmsi":
                m = m or pk[1]
            if pk and pk[0] == "imo":
                i = i or pk[1]
            if m and i:
                uf.union(f"mmsi:{m}", f"imo:{i}")
                pair_rows += 1
    groups = uf.groups()
    multi = {
        "groups_with_several_mmsi": sum(
            1 for g in groups.values() if len([x for x in g if x.startswith("mmsi:")]) > 1
        ),
        "groups_with_several_imo": sum(
            1 for g in groups.values() if len([x for x in g if x.startswith("imo:")]) > 1
        ),
    }
    out["identity_components"] = {
        "rows_with_mmsi_and_imo": pair_rows,
        "components_with_identifier": sum(
            1 for g in groups.values() if any(x.startswith(("mmsi:", "imo:")) for x in g)
        ),
        **multi,
        "examples_multi": [
            sorted(g)
            for g in groups.values()
            if len([x for x in g if x.startswith(("mmsi:", "imo:"))]) > 2
        ][:5],
    }

    # conflicts: one MMSI with several IMOs / one IMO with several MMSIs / one name with several ids
    mmsi_imos: dict[str, set[str]] = defaultdict(set)
    imo_mmsis: dict[str, set[str]] = defaultdict(set)
    name_ids: dict[str, set[str]] = defaultdict(set)
    for key, rows in rows_by_ds.items():
        for r in rows:
            m = norm_id(r.get("mmsi"))
            i = norm_id(r.get("imo"))
            n = norm_name(r.get("name") or r.get("ship"))
            if m and i:
                mmsi_imos[m].add(i)
                imo_mmsis[i].add(m)
            if n:
                if m:
                    name_ids[n].add(f"mmsi:{m}")
                if i:
                    name_ids[n].add(f"imo:{i}")
    out["conflicts"] = {
        "mmsi_with_several_imo": {k: sorted(v) for k, v in mmsi_imos.items() if len(v) > 1},
        "imo_with_several_mmsi": {k: sorted(v) for k, v in imo_mmsis.items() if len(v) > 1},
        "name_with_several_identifiers": {
            k: sorted(v) for k, v in name_ids.items() if len(v) > 1
        },
    }
    out["conflicts_counts"] = {k: len(v) for k, v in out["conflicts"].items()}

    # name-only mentions: rows with a name and no identifier in the same row
    name_only: dict[str, int] = {}
    named_with_id: dict[str, int] = {}
    for key, rows in rows_by_ds.items():
        ds = key.split(":")[-1]
        no = with_id = 0
        for r in rows:
            n = norm_name(r.get("name") or r.get("ship"))
            if not n:
                continue
            has = bool(norm_id(r.get("mmsi")) or norm_id(r.get("imo")) or parse_key(r.get("vessel_key") or r.get("key")))
            if has:
                with_id += 1
            else:
                no += 1
        name_only[ds] = no
        named_with_id[ds] = with_id
    out["name_mentions"] = {"name_only_rows": name_only, "named_rows_with_identifier": named_with_id}

    # cross-dataset appearance of MMSI
    mmsi_ds: dict[str, set[str]] = defaultdict(set)
    for ds, vals in per_ds.items():
        for m in vals["mmsi"] | vals["key_mmsi"]:
            mmsi_ds[m].add(ds)
    dist = Counter(len(v) for v in mmsi_ds.values())
    out["mmsi_dataset_spread"] = {
        "datasets_per_mmsi": dict(sorted(dist.items())),
        "examples_in_3_plus": {k: sorted(v) for k, v in list(mmsi_ds.items()) if len(v) >= 3} and dict(list({k: sorted(v) for k, v in mmsi_ds.items() if len(v) >= 3}.items())[:5]),
    }

    # event keys that resolve to an identifier seen elsewhere
    ev = per_ds.get("vessel-events", {})
    ev_keys = ev.get("key_mmsi", set()) | ev.get("key_imo", set())
    out["events_keys"] = {
        "mmsi_keys": len(ev.get("key_mmsi", set())),
        "imo_keys": len(ev.get("key_imo", set())),
        "mmsi_not_in_tracked_or_fixes": len(
            ev.get("key_mmsi", set()) - (per_ds.get("tracked-vessels", {}).get("mmsi", set()) | per_ds.get("fixes", {}).get("mmsi", set()))
        ),
    }
    # unique-vessel summary
    valid_mmsi = {m for m in all_mmsi if MMSI_RE.match(m)}
    valid_imo = {i for i in all_imo if imo_valid(i)}
    out["summary"] = {
        "confirmed_identifier_components": out["identity_components"]["components_with_identifier"],
        "distinct_valid_mmsi": len(valid_mmsi),
        "distinct_valid_imo": len(valid_imo),
        "invalid_mmsi_values": len([m for m in all_mmsi if not MMSI_RE.match(m)]),
        "invalid_imo_values": len([i for i in all_imo if not imo_valid(i)]),
        "name_only_mentions": sum(name_only.values()),
        "identity_conflicts": sum(out["conflicts_counts"].values()),
    }
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
