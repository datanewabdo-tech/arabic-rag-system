"""Phase 3.1.2A - global identity-safety post-check."""

from __future__ import annotations

from app.generation.identity_guard import (
    AMBIGUOUS,
    CONFLICT,
    NAME_ONLY,
    already_labelled,
    identity_findings,
    render,
)
from app.ssb.inventory import (
    Inventory,
    Observation,
    assemble,
    normalize_imo,
    normalize_mmsi,
    normalize_name,
    observe,
)


def _obs(rid: str, *, dataset: str = "tracked-vessels", name: str | None = None, mmsi=None, imo=None) -> Observation:
    original, normalized = normalize_name(name)
    return Observation(
        dataset=dataset,
        record_id=rid,
        document_key=f"ssb:table:{dataset}",
        file_name=f"{dataset}.csv",
        sheet="input",
        table="u1_t1",
        name_original=original,
        name_normalized=normalized,
        mmsi=normalize_mmsi(mmsi),
        imo=normalize_imo(imo),
    )


def _index(*observations: Observation) -> Inventory:
    inv = Inventory()
    for o in observations:
        observe(inv, o)
    return assemble(inv)


class _Rows:
    def __init__(self, rows: list[tuple]) -> None:
        self.rows = rows

    def all(self) -> list[tuple]:
        return self.rows


class _PermSession:
    """Just enough Session for the permission fingerprint."""

    def __init__(self, doc_roles: list[tuple], role_perms: list[tuple]) -> None:
        self._results = [doc_roles, role_perms]
        self.calls = 0

    def execute(self, _stmt: object) -> _Rows:
        rows = self._results[self.calls % len(self._results)]
        self.calls += 1
        return _Rows(rows)


def test_name_index_cache_is_permission_aware(monkeypatch) -> None:
    from app.ssb import inventory as INV

    monkeypatch.setattr(INV, "_NAME_INDEX_CACHE", {})
    builds = []
    monkeypatch.setattr(
        INV,
        "load_source_rows",
        lambda *a, **k: builds.append(1) or [],
    )
    session = _PermSession([("doc-a", 4)], [(4, 1)])
    INV.name_identity_index(session, [4], object())  # type: ignore[arg-type]
    INV.name_identity_index(session, [4], object())  # type: ignore[arg-type]
    assert len(builds) == 1  # second call served from the cache
    # A permission change changes the fingerprint and forces a rebuild.
    changed = _PermSession([("doc-a", 4), ("doc-b", 2)], [(4, 1)])
    INV.name_identity_index(changed, [4], object())  # type: ignore[arg-type]
    assert len(builds) == 2


LEA = _index(_obs("v1", name="MSC LEA II", mmsi="636018325", imo="9162643"))
AURORA = _index(
    _obs("a", name="AURORA", mmsi="247411410"),
    _obs("b", name="AURORA", mmsi="668116291"),
)
CONFLICTED = _index(
    _obs("a", dataset="area-contacts", name="COPERNICO_", mmsi="341596002", imo="9046083"),
    _obs("b", dataset="area-contacts", name="COPERNICO_", mmsi="511100295", imo="9046083"),
)
SIGHTING = _index(_obs("s", dataset="ship-sightings", name="JS Ukushima"))


def test_generic_document_answer_gets_name_only_label() -> None:
    answer = "The report mentions MSC LEA II near the Red Sea."
    findings = identity_findings(answer, "Red Sea maritime report text.", LEA)
    assert [f.category for f in findings] == [NAME_ONLY]
    text = render(findings, "en")
    assert "NAME-ONLY LEAD" in text and "NOT IDENTITY" in text
    assert "MSC LEA II" in text


def test_metadata_name_only_vessel_mention_is_labelled() -> None:
    findings = identity_findings("Sighting of JS Ukushima in Plymouth.", "", SIGHTING)
    assert [f.category for f in findings] == [NAME_ONLY]


def test_valid_identifier_relationship_is_not_labelled() -> None:
    answer = "MSC LEA II (MMSI 636018325) was last seen at 38.45, 15.69."
    assert identity_findings(answer, "tracked-vessels row mmsi:636018325", LEA) == []


def test_ambiguous_name_lists_candidates_and_never_selects() -> None:
    findings = identity_findings("AURORA was observed near the canal.", "", AURORA)
    assert len(findings) == 1 and findings[0].category == AMBIGUOUS
    assert len(findings[0].candidates) == 2
    text = render(findings, "en")
    assert "AMBIGUOUS NAME" in text and "2 candidate identities" in text
    assert "cannot identify a unique vessel" in text


def test_conflicting_identifiers_are_labelled_do_not_merge() -> None:
    findings = identity_findings("COPERNICO_ appears twice.", "IMO 9046083", CONFLICTED)
    assert [f.category for f in findings] == [CONFLICT]
    text = render(findings, "en")
    assert "IDENTITY CONFLICT" in text and "DO NOT MERGE" in text


def test_time_window_association_is_not_relabelled() -> None:
    answer = (
        "POSSIBLE ASSOCIATION - NOT CONFIRMED: MSC LEA II and X were within 2 km "
        "and 10 minutes."
    )
    assert already_labelled(answer)
    # the guard is skipped by the pipeline when a label is already present


def test_arabic_name_only_label() -> None:
    findings = identity_findings("ذكر التقرير السفينة MSC LEA II في البحر الأحمر.", "", LEA)
    text = render(findings, "ar")
    assert "لا يثبت الهوية" in text and "MSC LEA II" in text


def test_unrelated_proper_noun_is_not_a_vessel() -> None:
    assert identity_findings("The Suez Canal is closed.", "", LEA) == []


def test_multiple_vessels_with_different_categories() -> None:
    inv = _index(
        _obs("v1", name="MSC LEA II", mmsi="636018325", imo="9162643"),
        _obs("a", name="AURORA", mmsi="247411410"),
        _obs("b", name="AURORA", mmsi="668116291"),
        _obs("c", dataset="area-contacts", name="COPERNICO_", mmsi="341596002", imo="9046083"),
        _obs("d", dataset="area-contacts", name="COPERNICO_", mmsi="511100295", imo="9046083"),
    )
    answer = "MSC LEA II was seen; AURORA was seen; COPERNICO_ has IMO 9046083."
    categories = {f.category for f in identity_findings(answer, "", inv)}
    assert categories == {NAME_ONLY, AMBIGUOUS, CONFLICT}
    text = render(identity_findings(answer, "", inv), "en")
    assert "NAME-ONLY LEAD" in text and "AMBIGUOUS NAME" in text and "IDENTITY CONFLICT" in text
