"""SSB administrative document access (Phase 2.7)."""

from __future__ import annotations

import uuid
from typing import Any

from app.api.deps import CurrentUser
from app.api.documents import can_see
from app.db.models import Document, User
from app.services.rbac import (
    PERMISSIONS,
    SEED_ROLES,
    can_view_all_ssb,
    ssb_role_ids,
)


class _FakeSession:
    """Minimal Session stand-in: only the two calls the helper makes."""

    def __init__(self, *, permitted: bool, ssb_roles: list[int] | None = None) -> None:
        self.permitted = permitted
        self.ssb_roles = ssb_roles or []
        self.scalars_called = False

    def scalar(self, _stmt: Any) -> int | None:
        return 1 if self.permitted else None

    def scalars(self, _stmt: Any) -> list[int]:
        self.scalars_called = True
        assert self.permitted, "role list must only be read for an SSB administrator"
        return list(self.ssb_roles)


def _user(permissions: set[str], role_ids: list[int]) -> CurrentUser:
    return CurrentUser(
        User(id=uuid.uuid4(), username="u", password_hash="x"), permissions, role_ids
    )


def _doc(key: str, roles: list[int] | None = None) -> Document:
    from app.db.models import Role

    return Document(
        id=uuid.uuid4(),
        document_key=key,
        title=key,
        roles=[Role(id=r, name=f"r{r}") for r in roles or []],
    )


def test_ssb_admin_permission_is_seeded_for_admin_and_super_admin() -> None:
    assert "view_all_ssb_documents" in PERMISSIONS
    admin = SEED_ROLES["admin"][1]
    super_admin = SEED_ROLES["super_admin"][1]
    assert "view_all_ssb_documents" in admin
    assert "view_all_ssb_documents" in super_admin
    for role in ("chat_user", "uploader", "auditor"):
        assert "view_all_ssb_documents" not in SEED_ROLES[role][1]
    # `ssb` is a deployment-specific role, not part of the seed: nothing grants it.
    assert "ssb" not in SEED_ROLES


def test_ssb_role_ids_expands_for_an_ssb_administrator() -> None:
    session = _FakeSession(permitted=True, ssb_roles=[1, 2, 4])
    assert ssb_role_ids(session, [2]) == [1, 2, 4]  # type: ignore[arg-type]
    assert session.scalars_called


def test_ssb_role_ids_keeps_roles_for_other_users() -> None:
    session = _FakeSession(permitted=False)
    assert ssb_role_ids(session, [4]) == [4]  # type: ignore[arg-type]
    assert not session.scalars_called


def test_ssb_role_ids_with_no_roles_is_empty() -> None:
    session = _FakeSession(permitted=True, ssb_roles=[1, 2, 4])
    assert ssb_role_ids(session, []) == []  # type: ignore[arg-type]
    assert not session.scalars_called


def test_can_view_all_ssb_reads_the_permission_union() -> None:
    assert can_view_all_ssb(_FakeSession(permitted=True), [2])  # type: ignore[arg-type]
    assert not can_view_all_ssb(_FakeSession(permitted=False), [2])  # type: ignore[arg-type]
    assert not can_view_all_ssb(_FakeSession(permitted=True), [])  # type: ignore[arg-type]


def test_can_see_ssb_document_with_the_scoped_permission() -> None:
    cu = _user({"view_all_ssb_documents"}, [2])
    assert can_see(cu, _doc("ssb:obs:news:1"))
    # ... but the same permission must not open non-SSB documents.
    assert not can_see(cu, _doc("hr/policy_v1.docx"))


def test_can_see_keeps_grant_based_access_for_chat_user() -> None:
    chat = _user({"chat"}, [4])
    assert can_see(chat, _doc("ssb:obs:news:1", roles=[4]))
    assert not can_see(chat, _doc("ssb:obs:news:2", roles=[1, 2]))
    # A grant on a role the user does not hold never helps.
    assert not can_see(chat, _doc("ssb:obs:news:3", roles=[2]))


def test_can_see_ssb_permission_does_not_apply_to_ssb_role_without_it() -> None:
    ssb = _user({"upload_document", "chat"}, [6])
    assert not can_see(ssb, _doc("ssb:obs:news:1", roles=[4]))


def test_can_see_global_admin_permission_still_covers_everything() -> None:
    root = _user({"view_all_documents_admin"}, [1])
    assert can_see(root, _doc("ssb:obs:news:1"))
    assert can_see(root, _doc("hr/policy_v1.docx"))


def test_can_see_uploader_sees_only_own_documents() -> None:
    up = _user({"upload_document"}, [3])
    own = _doc("upload/x")
    own.created_by = up.id
    assert can_see(up, own)
    assert not can_see(up, _doc("upload/y"))


# --------------------------------------------------------------------------- retrieval
class _FakeClient:
    def __init__(self) -> None:
        self.filters: list[Any] = []

    def query_points(self, _collection: str, **kwargs: Any) -> Any:
        self.filters.append(kwargs["query_filter"])
        import types

        return types.SimpleNamespace(points=[])


class _FakeEmbedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0, 0.0] for _ in texts]


def _allowed(flt: Any) -> list[int]:
    for cond in flt.must:
        if getattr(cond, "key", None) == "allowed_role_ids":
            return list(cond.match.any)
    raise AssertionError("no allowed_role_ids condition")


def test_retrieval_expands_roles_only_for_the_ssb_corpus(
    monkeypatch: Any,
) -> None:
    import contextlib

    from app.core.settings import Settings
    from app.retrieval import search as S

    monkeypatch.setattr(S, "query_vector", lambda _q: ([], []))
    monkeypatch.setattr(S, "ssb_role_ids", lambda _s, _roles: [1, 2, 4])
    client = _FakeClient()
    retriever = S.Retriever(
        Settings(), client, _FakeEmbedder(), None, lambda: contextlib.nullcontext(object())
    )

    retriever.search("vessel MSC LEA II", [2], corpus=S.SSB, rerank=False, expand=False)
    assert _allowed(client.filters[0]) == [1, 2, 4]

    client.filters.clear()
    retriever.search("vessel MSC LEA II", [2], corpus=S.MAIN, rerank=False, expand=False)
    assert _allowed(client.filters[0]) == [2]

    # Without an explicit corpus each family is queried separately: only SSB widens.
    client.filters.clear()
    retriever.search("vessel MSC LEA II", [2], rerank=False, expand=False)
    assert [_allowed(f) for f in client.filters] == [[2], [1, 2, 4]]
