"""Phase 5 API tests: every endpoint, including permission-denied cases.

Real PostgreSQL (the compose service; skipped when unreachable). The vector index,
ingestion queue and answer pipeline are fakes, so no models load.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.api.main import create_app
from app.api.services import ChatLimiter, Services
from app.core.security import hash_password
from app.core.settings import Settings
from app.db.models import (
    AuditLog,
    Document,
    DocumentVersion,
    Role,
    Unit,
    UnitType,
    User,
    VersionStatus,
)
from app.db.session import session_scope
from app.generation.pipeline import Answer, SourceRef
from app.services.rbac import seed_rbac
from app.services.storage import LocalStorage

PASSWORD = "Str0ng-Passw0rd!"


# --------------------------------------------------------------------------- fakes
@dataclass
class FakeIndex:
    """Records index operations."""

    deleted: list[uuid.UUID] = field(default_factory=list)
    roles: dict[uuid.UUID, list[int]] = field(default_factory=dict)

    def delete_version(self, version_id: uuid.UUID) -> None:
        self.deleted.append(version_id)

    def set_roles(self, document_id: uuid.UUID, role_ids: list[int]) -> None:
        self.roles[document_id] = role_ids


class FakePipeline:
    """Answers from the 'visible' sources only: the roles decide, like the real filter."""

    model_label = "fake:model"

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[int], Any]] = []
        self.secret_role: int | None = None

    def answer(
        self,
        question: str,
        role_ids: list[int],
        history: list[tuple[str, str]] | None = None,
        previous_language: str | None = None,
    ) -> Answer:
        self.calls.append((question, role_ids, history))
        lang = "ar" if any("\u0600" <= c <= "ۿ" for c in question) else "en"
        if "boom" in question:
            raise RuntimeError("pipeline exploded")
        if "secret" in question and self.secret_role not in role_ids:
            text_ = (
                "لم يتم العثور على هذه المعلومة في المستندات المتاحة."
                if lang == "ar"
                else "This information was not found in the available documents."
            )
            return Answer(question, question, lang, "fact", text_, True, [], [])
        if "state probe" in question:
            return Answer(
                question,
                question,
                lang,
                "fact",
                "INSUFFICIENT REFERENT: no item was provided.",
                True,
                [],
                [],
                answer_state="missing_input",
            )
        src = SourceRef(
            n=1,
            kind="section",
            file_name="policy.docx",
            version_id=str(uuid.uuid4()),
            document_id=str(uuid.uuid4()),
            page=2,
            text="The leave notice is 14 days.",
        )
        return Answer(
            question,
            question,
            lang,
            "fact",
            "The notice period is 14 days [1].",
            False,
            [src],
            [1],
            timings_ms={"total": 1234.5},
        )


@dataclass
class Env:
    """Test client plus handles on the fakes."""

    client: TestClient
    settings: Settings
    index: FakeIndex
    pipeline: FakePipeline
    enqueued: list[uuid.UUID]
    tokens: dict[str, str]

    def h(self, user: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[user]}"}


USERS = {
    "root": ["super_admin"],
    "boss": ["admin"],
    "up": ["uploader"],
    "chat": ["chat_user"],
    "aud": ["auditor"],
    "hr1": ["chat_user", "hr"],
}


@pytest.fixture
def env(db_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Env]:
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-secret-" + "x" * 40)
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")  # TestClient talks plain HTTP
    settings = Settings()
    with session_scope(settings) as s:
        s.execute(
            text(
                "TRUNCATE users, user_roles, role_permissions, permissions, refresh_tokens, "
                "auth_sessions, "
                "conversations, messages, feedback, audit_log, eval_sets, eval_items, eval_runs, "
                "app_settings CASCADE"
            )
        )
        seed_rbac(s)
        s.add(Role(name="hr", description="HR documents"))
        s.flush()
        roles = {r.name: r for r in s.scalars(select(Role))}
        for name, rs in USERS.items():
            s.add(
                User(
                    username=name,
                    display_name=name.upper(),
                    password_hash=hash_password(PASSWORD),
                    roles=[roles[r] for r in rs],
                )
            )
    index, pipe, queued = FakeIndex(), FakePipeline(), []
    services = Services(
        storage=LocalStorage(settings.storage_root),
        index_factory=lambda: index,
        enqueue=lambda vid: queued.append(vid) or "job",
        pipeline_factory=lambda: pipe,
        limiter=ChatLimiter(2, 5),
        eval_starter=_sync_eval,
    )
    app = create_app(settings, services)
    with TestClient(app) as client:
        tokens = {}
        for name in USERS:
            r = client.post("/api/auth/login", json={"username": name, "password": PASSWORD})
            assert r.status_code == 200, r.text
            tokens[name] = r.json()["access_token"]
        with session_scope(settings) as s:
            pipe.secret_role = s.scalar(select(Role.id).where(Role.name == "hr"))
        yield Env(client, settings, index, pipe, queued, tokens)


def _sync_eval(svc: Services, run_id: uuid.UUID, role_ids: list[int]) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.services.evaluation import run_evaluation

    factory = sessionmaker(bind=get_engine(get_settings()), expire_on_commit=False)
    run_evaluation(factory, svc.pipeline(), run_id, role_ids)


def _events(body: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def _audit(settings: Settings, action: str) -> list[AuditLog]:
    with session_scope(settings) as s:
        return list(s.scalars(select(AuditLog).where(AuditLog.action == action)))


# --------------------------------------------------------------------------- auth
def test_health_and_config(env: Env) -> None:
    assert env.client.get("/api/health").json()["database"] == "ok"
    assert env.client.get("/api/config").json()["ui_default_language"] == "ar"
    assert env.client.get("/api/openapi.json").status_code == 200


def _browser(env: Env) -> TestClient:
    """A separate client = a separate browser (own cookie jar)."""
    return TestClient(env.client.app)


def _login(c: TestClient, user: str = "chat", password: str = PASSWORD) -> dict[str, Any]:
    r = c.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def test_login_me_refresh_logout(env: Env) -> None:
    c = _browser(env)
    r = _login(c)
    assert "refresh_token" not in r  # never in the body: httpOnly cookie only
    assert c.cookies.get("rag_csrf") == r["csrf_token"]
    me = c.get("/api/auth/me", headers={"Authorization": f"Bearer {r['access_token']}"}).json()
    assert me["roles"] == ["chat_user"] and "chat" in me["permissions"]
    assert "manage_users" not in me["permissions"]
    old_refresh = c.cookies.get("rag_refresh")
    r2 = c.post("/api/auth/refresh", headers={"X-CSRF-Token": r["csrf_token"]})
    assert r2.status_code == 200 and r2.json()["access_token"]
    assert c.cookies.get("rag_refresh") != old_refresh  # rotated
    # replaying the rotated cookie (stolen copy) ends the whole session
    thief = _browser(env)
    thief.cookies.set("rag_refresh", old_refresh or "", path="/api/auth")
    assert (
        thief.post("/api/auth/refresh", headers={"X-CSRF-Token": r["csrf_token"]}).status_code
        == 401
    )
    assert (
        c.post("/api/auth/refresh", headers={"X-CSRF-Token": r2.json()["csrf_token"]}).status_code
        == 401
    )
    h = {"Authorization": f"Bearer {r2.json()['access_token']}"}
    assert c.get("/api/auth/me", headers=h).status_code == 401  # session revoked
    # logout ends the session at once (access tokens stop working) and clears cookies
    c2 = _browser(env)
    r3 = _login(c2)
    h3 = {"Authorization": f"Bearer {r3['access_token']}"}
    assert (
        c2.post("/api/auth/logout", headers={"X-CSRF-Token": r3["csrf_token"]}).status_code == 204
    )
    assert c2.get("/api/auth/me", headers=h3).json()["detail"] == "session_expired"
    assert not c2.cookies.get("rag_refresh")
    assert (
        c2.post("/api/auth/refresh", headers={"X-CSRF-Token": r3["csrf_token"]}).status_code == 401
    )


def test_cookie_flags(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.settings.auth.cookie_secure = True
    try:
        r = env.client.post("/api/auth/login", json={"username": "chat", "password": PASSWORD})
    finally:
        env.settings.auth.cookie_secure = False
    cookies = {h.split("=", 1)[0]: h.lower() for h in r.headers.get_list("set-cookie")}
    refresh, csrf = cookies["rag_refresh"], cookies["rag_csrf"]
    assert "httponly" in refresh and "secure" in refresh and "samesite=strict" in refresh
    assert "path=/api/auth" in refresh
    assert "httponly" not in csrf and "secure" in csrf and "samesite=strict" in csrf
    for c in (refresh, csrf):  # session cookies: gone when the browser closes
        assert "max-age" not in c and "expires" not in c


def test_csrf_required(env: Env) -> None:
    c = _browser(env)
    r = _login(c)
    assert c.post("/api/auth/refresh").status_code == 403
    assert (
        c.post("/api/auth/refresh", headers={"X-CSRF-Token": "forged"}).json()["detail"]
        == "csrf_failed"
    )
    assert c.post("/api/auth/logout", headers={"X-CSRF-Token": "forged"}).status_code == 403
    # a token from another session does not fit this cookie
    other = _login(_browser(env))
    assert (
        c.post("/api/auth/refresh", headers={"X-CSRF-Token": other["csrf_token"]}).status_code
        == 403
    )
    assert c.post("/api/auth/refresh", headers={"X-CSRF-Token": r["csrf_token"]}).status_code == 200
    assert _browser(env).post("/api/auth/refresh").json()["detail"] == "not_authenticated"


def test_idle_timeout(env: Env) -> None:
    from datetime import UTC, datetime, timedelta

    from app.db.models import AuthSession

    c = _browser(env)
    r = _login(c)
    h = {"Authorization": f"Bearer {r['access_token']}"}
    assert c.get("/api/auth/me", headers=h).status_code == 200
    idle = env.settings.auth.idle_timeout_minutes
    with session_scope(env.settings) as s:
        for a in s.scalars(select(AuthSession).where(AuthSession.revoked_at.is_(None))):
            a.last_seen_at = datetime.now(UTC) - timedelta(minutes=idle + 1)
    assert c.get("/api/auth/me", headers=h).json()["detail"] == "session_expired"
    assert c.post("/api/auth/refresh", headers={"X-CSRF-Token": r["csrf_token"]}).status_code == 401
    with session_scope(env.settings) as s:
        assert s.scalars(select(AuthSession.revoked_reason)).all().count("idle") >= 1


def test_password_change_ends_other_sessions(env: Env) -> None:
    a, b = _browser(env), _browser(env)
    ra, rb = _login(a), _login(b)
    ha = {"Authorization": f"Bearer {ra['access_token']}"}
    hb = {"Authorization": f"Bearer {rb['access_token']}"}
    body = {"current_password": PASSWORD, "new_password": "An0ther-Good-One"}
    assert a.post("/api/auth/password", json=body, headers=ha).status_code == 204
    assert a.get("/api/auth/me", headers=ha).status_code == 200  # this browser stays in
    assert b.get("/api/auth/me", headers=hb).json()["detail"] == "session_expired"


def test_unauthenticated_and_bad_token(env: Env) -> None:
    assert env.client.get("/api/auth/me").status_code == 401
    bad = {"Authorization": "Bearer not-a-jwt"}
    assert env.client.get("/api/auth/me", headers=bad).status_code == 401
    assert env.client.get("/api/conversations", headers=bad).status_code == 401


def test_lockout_after_repeated_failures(env: Env) -> None:
    c = env.client
    for _ in range(env.settings.auth.lockout_threshold):
        assert (
            c.post("/api/auth/login", json={"username": "aud", "password": "wrong"}).status_code
            == 401
        )
    assert (
        c.post("/api/auth/login", json={"username": "aud", "password": PASSWORD}).status_code == 423
    )
    assert _audit(env.settings, "account_locked")
    # an admin unlocks
    uid = next(
        u["id"] for u in c.get("/api/users", headers=env.h("boss")).json() if u["username"] == "aud"
    )
    assert (
        c.patch(f"/api/users/{uid}", json={"unlock": True}, headers=env.h("boss")).status_code
        == 200
    )
    assert (
        c.post("/api/auth/login", json={"username": "aud", "password": PASSWORD}).status_code == 200
    )


def test_password_change_policy(env: Env) -> None:
    c, h = env.client, env.h("chat")
    r = c.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "short"},
        headers=h,
    )
    assert r.status_code == 422 and any(p.startswith("min_length") for p in r.json()["detail"])
    assert (
        c.post(
            "/api/auth/password",
            json={"current_password": "nope", "new_password": "An0ther-Good-One"},
            headers=h,
        ).status_code
        == 400
    )
    assert (
        c.post(
            "/api/auth/password",
            json={"current_password": PASSWORD, "new_password": "An0ther-Good-One"},
            headers=h,
        ).status_code
        == 204
    )
    assert (
        c.post(
            "/api/auth/login", json={"username": "chat", "password": "An0ther-Good-One"}
        ).status_code
        == 200
    )


def test_profile_language(env: Env) -> None:
    r = env.client.patch("/api/auth/me", json={"ui_language": "en"}, headers=env.h("chat"))
    assert r.json()["ui_language"] == "en"
    assert (
        env.client.patch(
            "/api/auth/me", json={"ui_language": "fr"}, headers=env.h("chat")
        ).status_code
        == 422
    )


# --------------------------------------------------------------------------- users / roles
def test_users_admin_and_denied(env: Env) -> None:
    c = env.client
    for who in ("chat", "up", "aud"):
        assert c.get("/api/users", headers=env.h(who)).status_code == 403
        assert c.post("/api/users", json={}, headers=env.h(who)).status_code in (403, 422)
    body = {"username": "new.user", "password": "Temp-Passw0rd-1", "roles": ["chat_user"]}
    r = c.post("/api/users", json=body, headers=env.h("boss"))
    assert r.status_code == 201 and r.json()["must_change_password"]
    assert c.post("/api/users", json=body, headers=env.h("boss")).status_code == 409
    weak = {**body, "username": "weak", "password": "aaaaaaaaaaaa"}
    assert c.post("/api/users", json=weak, headers=env.h("boss")).status_code == 422
    unknown = {**body, "username": "x2", "roles": ["nope"]}
    assert c.post("/api/users", json=unknown, headers=env.h("boss")).status_code == 422
    uid = r.json()["id"]
    r = c.patch(
        f"/api/users/{uid}", json={"roles": ["uploader"], "is_active": False}, headers=env.h("boss")
    )
    assert r.json()["roles"] == ["uploader"] and not r.json()["is_active"]
    assert (
        c.post(
            "/api/auth/login", json={"username": "new.user", "password": "Temp-Passw0rd-1"}
        ).status_code
        == 401
    )
    assert (
        c.post(
            f"/api/users/{uid}/password",
            json={"password": "Reset-Passw0rd-9"},
            headers=env.h("boss"),
        ).status_code
        == 204
    )
    assert (
        c.post(
            f"/api/users/{uid}/password",
            json={"password": "Reset-Passw0rd-9"},
            headers=env.h("chat"),
        ).status_code
        == 403
    )
    me = c.get("/api/auth/me", headers=env.h("boss")).json()
    assert (
        c.patch(
            f"/api/users/{me['id']}", json={"is_active": False}, headers=env.h("boss")
        ).status_code
        == 400
    )
    assert c.patch(f"/api/users/{uuid.uuid4()}", json={}, headers=env.h("boss")).status_code == 404
    assert _audit(env.settings, "user_roles_changed")


def test_roles_and_permissions(env: Env) -> None:
    c = env.client
    assert (
        c.get("/api/permissions", headers=env.h("boss")).status_code == 403
    )  # admin: no manage_roles
    perms = c.get("/api/permissions", headers=env.h("root")).json()
    assert {"chat", "manage_settings"} <= {p["name"] for p in perms}
    r = c.post("/api/roles", json={"name": "legal", "permissions": ["chat"]}, headers=env.h("root"))
    assert r.status_code == 201
    rid = r.json()["id"]
    assert (
        c.post(
            "/api/roles", json={"name": "bad", "permissions": ["fly"]}, headers=env.h("root")
        ).status_code
        == 422
    )
    r = c.patch(
        f"/api/roles/{rid}",
        json={"permissions": ["chat", "view_own_history"]},
        headers=env.h("root"),
    )
    assert r.json()["permissions"] == ["chat", "view_own_history"]
    sa = next(
        x for x in c.get("/api/roles", headers=env.h("root")).json() if x["name"] == "super_admin"
    )
    assert (
        c.patch(
            f"/api/roles/{sa['id']}", json={"permissions": []}, headers=env.h("root")
        ).status_code
        == 400
    )
    assert c.delete(f"/api/roles/{sa['id']}", headers=env.h("root")).status_code == 409
    assert c.delete(f"/api/roles/{rid}", headers=env.h("chat")).status_code == 403
    assert c.delete(f"/api/roles/{rid}", headers=env.h("root")).status_code == 204
    assert c.get("/api/roles", headers=env.h("up")).status_code == 200  # uploader picks visibility
    assert c.get("/api/roles", headers=env.h("chat")).status_code == 403
    assert _audit(env.settings, "role_permissions_changed")


# --------------------------------------------------------------------------- documents
def _upload(env: Env, user: str, name: str, data: bytes, roles: list[str] | None = None) -> Any:
    form = {"roles": roles} if roles else {}
    return env.client.post(
        "/api/documents",
        files=[("files", (name, data, "text/plain"))],
        data=form,
        headers=env.h(user),
    )


def _make_ready(env: Env, version_id: str) -> str:
    """Pretend the worker processed the version: one unit with text, latest."""
    with session_scope(env.settings) as s:
        v = s.get(DocumentVersion, uuid.UUID(version_id))
        assert v is not None
        v.status, v.is_latest, v.unit_count = VersionStatus.READY, True, 1
        u = Unit(
            version_id=v.id,
            ordinal=1,
            unit_type=UnitType.PAGE,
            page=1,
            markdown="Leave notice: 14 days.",
            quality_score=0.95,
        )
        s.add(u)
        s.flush()
        return str(u.id)


def test_documents_lifecycle(env: Env) -> None:
    c = env.client
    assert _upload(env, "chat", "a.txt", b"x").status_code == 403
    r = _upload(env, "up", "policy.txt", b"Leave notice is 14 days.")
    assert r.status_code == 201
    res = r.json()[0]
    assert res["outcome"] == "new_document" and env.enqueued == [uuid.UUID(res["version_id"])]
    assert (
        _upload(env, "up", "copy.txt", b"Leave notice is 14 days.").json()[0]["outcome"]
        == "duplicate"
    )
    assert _upload(env, "up", "empty.txt", b"").json()[0]["outcome"] == "rejected"
    doc_id, vid = res["document_id"], res["version_id"]
    unit_id = _make_ready(env, vid)

    # visible to chat_user (default visibility), not to the auditor (no matching role)
    lst = c.get("/api/documents", headers=env.h("chat")).json()
    assert [d["id"] for d in lst["items"]] == [doc_id] and lst["items"][0]["latest"][
        "status"
    ] == "ready"
    assert c.get("/api/documents", headers=env.h("aud")).json()["total"] == 0
    assert c.get(f"/api/documents/{doc_id}", headers=env.h("aud")).status_code == 404
    assert c.get("/api/documents?q=policy", headers=env.h("root")).json()["total"] == 1
    assert c.get("/api/documents?state=ready", headers=env.h("root")).json()["total"] == 1
    assert c.get("/api/documents?state=bogus", headers=env.h("root")).status_code == 422

    det = c.get(f"/api/documents/{doc_id}", headers=env.h("chat")).json()
    assert det["versions"][0]["version_no"] == 1
    units = c.get(f"/api/versions/{vid}/units", headers=env.h("chat")).json()
    assert units[0]["markdown"].startswith("Leave notice")
    assert (
        c.get(f"/api/versions/{vid}/locate?page=1", headers=env.h("chat")).json()["id"] == unit_id
    )
    assert c.get(f"/api/versions/{vid}/locate?page=9", headers=env.h("chat")).status_code == 404
    orig = c.get(f"/api/versions/{vid}/original", headers=env.h("chat"))
    assert orig.status_code == 200 and orig.content == b"Leave notice is 14 days."
    assert c.get(f"/api/versions/{vid}/original", headers=env.h("aud")).status_code == 404
    assert (
        c.get(f"/api/units/{unit_id}/image", headers=env.h("chat")).status_code == 404
    )  # no image

    # new version
    r = c.post(
        f"/api/documents/{doc_id}/versions",
        files={"file": ("policy.txt", b"v2: 21 days", "text/plain")},
        headers=env.h("up"),
    )
    assert r.status_code == 201 and r.json()["version_no"] == 2
    assert (
        c.post(
            f"/api/documents/{doc_id}/versions",
            files={"file": ("p.txt", b"v3", "text/plain")},
            headers=env.h("chat"),
        ).status_code
        == 403
    )

    # rename / re-process
    assert (
        c.patch(
            f"/api/documents/{doc_id}", json={"title": "Leave policy"}, headers=env.h("chat")
        ).status_code
        == 403
    )
    assert (
        c.patch(
            f"/api/documents/{doc_id}", json={"title": "Leave policy"}, headers=env.h("up")
        ).json()["title"]
        == "Leave policy"
    )
    assert (
        c.post(
            f"/api/versions/{vid}/reprocess", json={"from_stage": "nope"}, headers=env.h("up")
        ).status_code
        == 422
    )
    assert (
        c.post(
            f"/api/versions/{vid}/reprocess", json={"from_stage": "parse"}, headers=env.h("chat")
        ).status_code
        == 403
    )
    n = len(env.enqueued)
    assert (
        c.post(
            f"/api/versions/{vid}/reprocess", json={"from_stage": "parse"}, headers=env.h("up")
        ).status_code
        == 200
    )
    assert len(env.enqueued) == n + 1
    assert "parse" in c.get("/api/stages", headers=env.h("up")).json()

    # visibility: restricted to hr -> chat_user loses access; payloads updated
    assert (
        c.put(
            f"/api/documents/{doc_id}/visibility", json={"roles": ["hr"]}, headers=env.h("chat")
        ).status_code
        == 403
    )
    assert (
        c.put(
            f"/api/documents/{doc_id}/visibility", json={"roles": ["nope"]}, headers=env.h("up")
        ).status_code
        == 422
    )
    r = c.put(f"/api/documents/{doc_id}/visibility", json={"roles": ["hr"]}, headers=env.h("up"))
    assert r.status_code == 200 and r.json()["roles"] == ["hr"]  # the uploader manages it
    hr_id = next(
        x["id"] for x in c.get("/api/roles", headers=env.h("root")).json() if x["name"] == "hr"
    )
    assert env.index.roles[uuid.UUID(doc_id)] == [hr_id]
    assert c.get(f"/api/documents/{doc_id}", headers=env.h("chat")).status_code == 404
    assert c.get(f"/api/documents/{doc_id}", headers=env.h("hr1")).status_code == 200
    assert _audit(env.settings, "document_visibility_changed")

    # delete
    assert c.delete(f"/api/documents/{doc_id}", headers=env.h("hr1")).status_code == 403
    assert c.delete(f"/api/documents/{doc_id}", headers=env.h("root")).status_code == 204
    assert len(env.index.deleted) == 2
    with session_scope(env.settings) as s:
        assert s.get(Document, uuid.UUID(doc_id)) is None
    assert c.get(f"/api/documents/{doc_id}", headers=env.h("root")).status_code == 404
    assert _audit(env.settings, "document_deleted")



def test_ssb_documents_open_to_ssb_admins_only(env: Env) -> None:
    """Phase 2.7: the scoped SSB admin permission, not a global one, opens SSB files."""
    c = env.client
    ssb = _upload(env, "up", "ssb-note.txt", b"SSB note").json()[0]
    main = _upload(env, "up", "hr-note.txt", b"HR note").json()[0]
    with session_scope(env.settings) as s:
        d = s.get(Document, uuid.UUID(ssb["document_id"]))
        assert d is not None
        d.document_key = "ssb:obs:news:test-doc"
        v = s.get(DocumentVersion, uuid.UUID(ssb["version_id"]))
        assert v is not None
        v.status, v.is_latest, v.unit_count = VersionStatus.READY, True, 1
        s.add(
            Unit(
                version_id=v.id,
                ordinal=1,
                unit_type=UnitType.PAGE,
                page=1,
                markdown="SSB note",
                quality_score=0.9,
            )
        )

    def listed(user: str) -> set[str]:
        return {x["id"] for x in c.get("/api/documents", headers=env.h(user)).json()["items"]}

    # chat_user keeps its explicit grant; the auditor has none.
    assert ssb["document_id"] in listed("chat")
    assert ssb["document_id"] not in listed("aud")
    # the admin role sees every SSB document, but not the unrelated main document.
    assert ssb["document_id"] in listed("boss")
    assert main["document_id"] not in listed("boss")
    assert main["document_id"] in listed("chat")  # default visibility
    # super_admin already had global document admin.
    assert ssb["document_id"] in listed("root") and main["document_id"] in listed("root")
    # direct access to details and the original file follows the same rule.
    for user in ("boss", "root", "chat"):
        assert c.get(f"/api/documents/{ssb['document_id']}", headers=env.h(user)).status_code == 200
        orig = c.get(f"/api/versions/{ssb['version_id']}/original", headers=env.h(user))
        assert orig.status_code == 200 and orig.content == b"SSB note"
    assert c.get(f"/api/documents/{ssb['document_id']}", headers=env.h("aud")).status_code == 404
    assert (
        c.get(f"/api/versions/{ssb['version_id']}/original", headers=env.h("aud")).status_code
        == 404
    )
    # ... and the SSB permission never opens a non-SSB document.
    assert c.get(f"/api/documents/{main['document_id']}", headers=env.h("boss")).status_code == 404

def test_upload_visibility_requires_permission(env: Env) -> None:
    r = _upload(env, "up", "x.txt", b"abc", roles=["hr"])
    assert r.status_code == 201  # uploader holds set_document_visibility
    with session_scope(env.settings) as s:
        s.execute(
            text(
                "DELETE FROM role_permissions WHERE permission_id = "
                "(SELECT id FROM permissions WHERE name='set_document_visibility')"
            )
        )
    assert _upload(env, "up", "y.txt", b"def", roles=["hr"]).status_code == 403
    assert _upload(env, "up", "z.txt", b"ghi").status_code == 201  # default roles still fine


# --------------------------------------------------------------------------- chat
def _ask(
    env: Env, user: str, question: str, conv: str | None = None
) -> list[tuple[str, dict[str, Any]]]:
    body: dict[str, Any] = {"question": question}
    if conv:
        body["conversation_id"] = conv
    r = env.client.post("/api/chat", json=body, headers=env.h(user))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    return _events(r.text)


def test_chat_stream_history_feedback(env: Env) -> None:
    c = env.client
    assert c.post("/api/chat", json={"question": "hi"}, headers=env.h("aud")).status_code == 403
    ev = _ask(env, "chat", "What is the leave notice?")
    names = [e for e, _ in ev]
    assert names[0] == "conversation" and names[-1] == "done" and "answer" in names
    ans = dict(ev)["answer"]
    assert ans["sources"][0]["cited"] and ans["sources"][0]["page"] == 2
    conv = dict(ev)["conversation"]["id"]
    # follow-up gets the history
    _ask(env, "chat", "And for managers?", conv)
    assert env.pipeline.calls[-1][2][0] == ("user", "What is the leave notice?")
    # the asker's roles are passed to retrieval
    me_roles = env.pipeline.calls[-1][1]
    assert me_roles and env.pipeline.secret_role not in me_roles

    lst = c.get("/api/conversations", headers=env.h("chat")).json()
    assert lst["total"] == 1 and lst["items"][0]["title"] == "What is the leave notice?"
    det = c.get(f"/api/conversations/{conv}", headers=env.h("chat")).json()
    assert [m["role"] for m in det["messages"]] == ["user", "assistant"] * 2
    assert c.get(f"/api/conversations/{conv}", headers=env.h("hr1")).status_code == 404  # not owner
    assert (
        c.patch(
            f"/api/conversations/{conv}", json={"title": "Leave"}, headers=env.h("chat")
        ).json()["title"]
        == "Leave"
    )

    mid = det["messages"][1]["id"]
    assert (
        c.put(
            f"/api/messages/{mid}/feedback", json={"rating": 0}, headers=env.h("chat")
        ).status_code
        == 422
    )
    assert (
        c.put(
            f"/api/messages/{mid}/feedback",
            json={"rating": -1, "comment": "too short"},
            headers=env.h("chat"),
        ).json()["rating"]
        == -1
    )
    assert (
        c.put(f"/api/messages/{mid}/feedback", json={"rating": 1}, headers=env.h("hr1")).status_code
        == 404
    )
    assert (
        c.put(
            f"/api/messages/{det['messages'][0]['id']}/feedback",
            json={"rating": 1},
            headers=env.h("chat"),
        ).status_code
        == 404
    )
    det = c.get(f"/api/conversations/{conv}", headers=env.h("chat")).json()
    assert det["messages"][1]["feedback"] == {"rating": -1, "comment": "too short"}

    # question audit has metadata only
    rows = _audit(env.settings, "question_asked")
    assert rows and "leave" not in json.dumps(rows[0].details).lower()

    # continuing someone else's conversation is refused
    r = c.post("/api/chat", json={"question": "x", "conversation_id": conv}, headers=env.h("hr1"))
    assert r.status_code == 404


def test_permission_filter_is_the_users_roles(env: Env) -> None:
    ev = dict(_ask(env, "chat", "what is the secret salary?"))
    assert ev["answer"]["not_found"] is True and ev["answer"]["sources"] == []
    ev = dict(_ask(env, "hr1", "what is the secret salary?"))
    assert ev["answer"]["not_found"] is False


def test_chat_failure_is_stored(env: Env) -> None:
    ev = _ask(env, "chat", "boom")
    assert ("error", {"detail": "answer_failed"}) in ev
    conv = dict(ev)["conversation"]["id"]
    det = env.client.get(f"/api/conversations/{conv}", headers=env.h("chat")).json()
    assert det["messages"][-1]["error"] == "RuntimeError"


def test_answer_state_is_in_the_sse_payload(env: Env) -> None:
    """Phase 3.1.2C: the explicit answer state reaches the client (not stored)."""
    ev = dict(_ask(env, "chat", "state probe"))
    assert ev["answer"]["answer_state"] == "missing_input"
    assert ev["answer"]["not_found"] is True
    # A normal answer carries no state.
    ev = dict(_ask(env, "chat", "What is the leave notice?"))
    assert ev["answer"]["answer_state"] is None


def test_chat_status(env: Env) -> None:
    assert env.client.get("/api/chat/status", headers=env.h("chat")).json()["max_inflight"] == 2
    assert env.client.get("/api/chat/status", headers=env.h("aud")).status_code == 403


def test_soft_delete_and_admin_history(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    c = env.client
    conv = dict(_ask(env, "chat", "What is the leave notice?"))["conversation"]["id"]
    assert c.delete(f"/api/conversations/{conv}", headers=env.h("aud")).status_code == 403
    assert c.delete(f"/api/conversations/{conv}", headers=env.h("chat")).status_code == 204
    assert c.get("/api/conversations", headers=env.h("chat")).json()["total"] == 0
    assert c.get(f"/api/conversations/{conv}", headers=env.h("chat")).status_code == 404

    assert c.get("/api/admin/conversations", headers=env.h("chat")).status_code == 403
    # policy flag off: deleted conversations stay hidden from admins too
    assert (
        c.get("/api/admin/conversations?include_deleted=true", headers=env.h("aud")).json()["total"]
        == 0
    )
    assert c.get(f"/api/admin/conversations/{conv}", headers=env.h("boss")).status_code == 404
    env.settings.admin_can_view_deleted_history = True
    lst = c.get("/api/admin/conversations?include_deleted=true", headers=env.h("aud")).json()
    assert (
        lst["total"] == 1 and lst["items"][0]["deleted"] and lst["items"][0]["username"] == "chat"
    )
    det = c.get(f"/api/admin/conversations/{conv}", headers=env.h("aud")).json()
    assert det["messages"][0]["content"] == "What is the leave notice?"
    assert _audit(env.settings, "conversation_viewed")
    env.settings.admin_can_view_deleted_history = False


# --------------------------------------------------------------------------- admin
def test_audit_usage_feedback(env: Env) -> None:
    c = env.client
    ev = dict(_ask(env, "chat", "What is the leave notice?"))
    c.put(f"/api/messages/{ev['answer']['id']}/feedback", json={"rating": 1}, headers=env.h("chat"))
    assert c.get("/api/admin/audit", headers=env.h("chat")).status_code == 403
    assert c.get("/api/admin/audit", headers=env.h("up")).status_code == 403
    page = c.get("/api/admin/audit?action=login", headers=env.h("aud")).json()
    assert page["total"] >= len(USERS) and all(a["action"] == "login" for a in page["items"])
    assert "question_asked" in c.get("/api/admin/audit/actions", headers=env.h("boss")).json()
    assert c.get("/api/admin/usage", headers=env.h("chat")).status_code == 403
    u = c.get("/api/admin/usage", headers=env.h("boss")).json()
    assert u["questions"] == 1 and u["active_users"] == 1 and u["feedback"]["up"] == 1
    assert u["latency_s"]["p50"] == pytest.approx(1.2345)
    fb = c.get("/api/admin/feedback", headers=env.h("aud")).json()
    assert fb[0]["question"] == "What is the leave notice?" and fb[0]["rating"] == 1
    assert c.get("/api/admin/feedback", headers=env.h("chat")).status_code == 403


def test_settings_page(env: Env) -> None:
    c = env.client
    assert c.get("/api/admin/settings", headers=env.h("boss")).status_code == 403
    s = c.get("/api/admin/settings", headers=env.h("root")).json()
    assert s["editable"]["ui_default_language"] == "ar" and "llm" in s["effective"]
    assert "jwt" not in json.dumps(s).lower() and "password" not in json.dumps(s).lower()
    assert (
        c.put(
            "/api/admin/settings", json={"ui_default_language": "fr"}, headers=env.h("root")
        ).status_code
        == 422
    )
    assert (
        c.put("/api/admin/settings", json={"llm_model": "x"}, headers=env.h("root")).status_code
        == 422
    )
    assert (
        c.put(
            "/api/admin/settings", json={"default_document_roles": ["nope"]}, headers=env.h("root")
        ).status_code
        == 422
    )
    r = c.put(
        "/api/admin/settings",
        json={"ui_default_language": "en", "history_turns": 4},
        headers=env.h("root"),
    )
    assert r.status_code == 200 and r.json()["editable"]["history_turns"] == 4
    assert c.get("/api/config").json()["ui_default_language"] == "en"
    assert _audit(env.settings, "settings_changed")


# --------------------------------------------------------------------------- evaluation
def test_evaluation_sets_and_runs(env: Env) -> None:
    c = env.client
    body = {
        "name": "HR checks",
        "items": [
            {
                "question": "What is the leave notice?",
                "must_contain": ["14|fourteen"],
                "expected_files": ["policy.docx"],
            },
            {"question": "what is the secret salary?", "expect_not_found": True},
            {
                "question": "what is the secret salary?",
                "must_contain": ["14"],
                "role_names": ["hr"],
            },
        ],
    }
    assert c.post("/api/eval/sets", json=body, headers=env.h("chat")).status_code == 403
    assert c.post("/api/eval/sets", json=body, headers=env.h("aud")).status_code == 403
    bad = {
        "name": "x",
        "items": [{"question": "q", "expect_not_found": True, "must_contain": ["a"]}],
    }
    assert c.post("/api/eval/sets", json=bad, headers=env.h("root")).status_code == 422
    r = c.post("/api/eval/sets", json=body, headers=env.h("root"))
    assert r.status_code == 201
    sid = r.json()["id"]
    assert (
        c.get("/api/eval/sets", headers=env.h("aud")).json()[0]["items_count"] == 3
    )  # read-only ok
    assert c.post(f"/api/eval/sets/{sid}/runs", headers=env.h("aud")).status_code == 403
    run = c.post(f"/api/eval/sets/{sid}/runs", headers=env.h("root"))
    assert run.status_code == 202
    det = c.get(f"/api/eval/runs/{run.json()['id']}", headers=env.h("aud")).json()
    assert det["status"] == "finished" and det["progress"] == 3 and det["model"] == "fake:model"
    assert det["summary"]["accuracy"] == pytest.approx(1.0)
    assert det["summary"]["not_found_correct"] == pytest.approx(1.0)
    assert det["summary"]["citation_correct"] == pytest.approx(1.0)
    assert [r["correct"] for r in det["rows"]] == [True, True, True]
    assert len(c.get(f"/api/eval/runs?set_id={sid}", headers=env.h("root")).json()) == 1
    r = c.put(
        f"/api/eval/sets/{sid}", json={**body, "items": body["items"][:1]}, headers=env.h("root")
    )
    assert r.json()["items_count"] == 1
    assert c.get(f"/api/eval/sets/{sid}", headers=env.h("chat")).status_code == 403
    assert c.delete(f"/api/eval/sets/{sid}", headers=env.h("root")).status_code == 204
    assert c.get(f"/api/eval/sets/{sid}", headers=env.h("root")).status_code == 404
    assert _audit(env.settings, "eval_run_started")


def test_image_documents_serve_the_original(env: Env) -> None:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format="TIFF")
    r = env.client.post(
        "/api/documents",
        files=[("files", ("scan.tiff", buf.getvalue(), "image/tiff"))],
        headers=env.h("up"),
    )
    vid = r.json()[0]["version_id"]
    unit_id = _make_ready(env, vid)
    unit = env.client.get(f"/api/versions/{vid}/locate", headers=env.h("chat")).json()
    assert unit["id"] == unit_id and unit["has_image"]
    img = env.client.get(f"/api/units/{unit_id}/image", headers=env.h("chat"))
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert env.client.get(f"/api/units/{unit_id}/image", headers=env.h("aud")).status_code == 404


def test_citation_opens_rendered_office_page(env: Env) -> None:
    import io

    from PIL import Image

    from app.db.models import Chunk, ChunkKind, PageRender

    r = env.client.post(
        "/api/documents",
        files=[("files", ("policy.docx", b"PK fake", "application/octet-stream"))],
        headers=env.h("up"),
    )
    vid = r.json()[0]["version_id"]
    unit_id = _make_ready(env, vid)
    png = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(png, format="PNG")
    with session_scope(env.settings) as s:
        key = f"derived/{vid}/renders/2.png"
        Path(env.settings.storage_root, key).parent.mkdir(parents=True, exist_ok=True)
        Path(env.settings.storage_root, key).write_bytes(png.getvalue())
        pr = PageRender(
            version_id=uuid.UUID(vid),
            page_no=2,
            image_key=key,
            width_pt=595,
            height_pt=842,
            blocks=[{"text": "a", "bbox": [1, 2, 3, 4]}, {"text": "b", "bbox": [1, 5, 3, 8]}],
        )
        mapped = Chunk(
            version_id=uuid.UUID(vid),
            unit_id=uuid.UUID(unit_id),
            kind=ChunkKind.CHILD,
            ordinal=1,
            text="b",
            render_page=2,
            render_blocks=[1],
        )
        unmapped = Chunk(
            version_id=uuid.UUID(vid),
            unit_id=uuid.UUID(unit_id),
            kind=ChunkKind.CHILD,
            ordinal=2,
            text="c",
        )
        s.add_all([pr, mapped, unmapped])
        s.flush()
        ids = (str(mapped.id), str(unmapped.id))
    u = env.client.get(
        f"/api/versions/{vid}/locate?chunk={ids[1]}&chunk={ids[0]}", headers=env.h("chat")
    ).json()
    assert u["page"] == 2 and u["highlight"] == [1] and u["image_url"].startswith("/renders/")
    assert u["page_w_pt"] == 595 and [b["text"] for b in u["blocks"]] == ["a", "b"]
    img = env.client.get(f"/api/{u['image_url'].lstrip('/')}", headers=env.h("chat"))
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert (
        env.client.get(f"/api/{u['image_url'].lstrip('/')}", headers=env.h("aud")).status_code
        == 404
    )
    # an unmapped chunk falls back to the unit (extracted-text view)
    u2 = env.client.get(f"/api/versions/{vid}/locate?chunk={ids[1]}", headers=env.h("chat")).json()
    assert u2["image_url"] is None and u2["id"] == unit_id


def test_trash_mode(env: Env) -> None:
    from datetime import UTC, datetime, timedelta

    from app.api.main import purge_trash_once
    from app.db.models import TableRecord
    from app.generation.table_sql import permitted_tables

    c = env.client
    env.settings.document_delete_mode = "trash"
    try:
        res = _upload(env, "up", "policy.txt", b"Leave notice is 14 days.").json()[0]
        doc_id, vid = res["document_id"], res["version_id"]
        _make_ready(env, vid)
        with session_scope(env.settings) as s:
            s.add(TableRecord(version_id=uuid.UUID(vid), duckdb_table=f"{vid[:8]}_t", columns=[]))
        roles = c.get(f"/api/documents/{doc_id}", headers=env.h("root")).json()["roles"]
        assert c.get("/api/config").json()["document_delete_mode"] == "trash"

        assert c.delete(f"/api/documents/{doc_id}", headers=env.h("up")).status_code == 204
        assert env.index.roles[uuid.UUID(doc_id)] == []  # out of search at once
        assert env.index.deleted == []  # nothing destroyed yet
        assert c.get("/api/documents", headers=env.h("root")).json()["total"] == 0
        assert c.get(f"/api/documents/{doc_id}", headers=env.h("root")).status_code == 404
        assert c.get(f"/api/versions/{vid}/units", headers=env.h("root")).status_code == 404
        with session_scope(env.settings) as s:
            all_roles = [r.id for r in s.scalars(select(Role))]
            assert permitted_tables(s, all_roles) == []  # no SQL answers from it either
        t = c.get("/api/documents-trash", headers=env.h("up")).json()
        assert [x["id"] for x in t] == [doc_id] and t[0]["deleted_by"] == "up"
        assert c.get("/api/documents-trash", headers=env.h("chat")).status_code == 403
        again = _upload(env, "up", "copy.txt", b"Leave notice is 14 days.").json()[0]
        assert again["outcome"] == "in_trash" and again["document_id"] == doc_id

        assert c.post(f"/api/documents/{doc_id}/restore", headers=env.h("chat")).status_code == 403
        r = c.post(f"/api/documents/{doc_id}/restore", headers=env.h("up"))
        assert r.status_code == 200 and r.json()["roles"] == roles
        assert env.index.roles[uuid.UUID(doc_id)]  # visible again with its roles
        assert c.get(f"/api/documents/{doc_id}", headers=env.h("chat")).status_code == 200
        assert c.post(f"/api/documents/{doc_id}/restore", headers=env.h("up")).status_code == 404

        # empty from trash now
        c.delete(f"/api/documents/{doc_id}", headers=env.h("up"))
        assert (
            c.delete(f"/api/documents/{doc_id}?permanent=true", headers=env.h("up")).status_code
            == 204
        )
        assert env.index.deleted and c.get("/api/documents-trash", headers=env.h("up")).json() == []

        # purge after the retention period
        res2 = _upload(env, "up", "other.txt", b"Fleet cards renew quarterly.").json()[0]
        c.delete(f"/api/documents/{res2['document_id']}", headers=env.h("up"))
        assert purge_trash_once(c.app) == 0  # too recent
        with session_scope(env.settings) as s:
            d = s.get(Document, uuid.UUID(res2["document_id"]))
            assert d is not None
            d.deleted_at = datetime.now(UTC) - timedelta(days=env.settings.trash_retention_days + 1)
        assert purge_trash_once(c.app) == 1
        with session_scope(env.settings) as s:
            assert s.get(Document, uuid.UUID(res2["document_id"])) is None
        assert _audit(env.settings, "document_purged") and _audit(env.settings, "document_restored")
    finally:
        env.settings.document_delete_mode = "hard"
