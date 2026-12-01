import pytest

from backend.library import create_app


ADMIN_PASSWORD = "test-admin-password"
MEMBER_PASSWORD = "test-member-password"
PROFILE_KEYS = {"id", "username", "display_name", "role", "is_active"}


@pytest.fixture
def app(tmp_path):
    config = {"TESTING": True, "SECRET_KEY": "test-only-secret", "DATABASE": str(tmp_path / "library.sqlite3")}
    app = create_app(config)
    create_account_from_cli(app, "admin", "Administrator", "admin", ADMIN_PASSWORD)
    return app


def create_account_from_cli(app, username, display_name, role, password):
    result = app.test_cli_runner().invoke(
        args=["create-user", "--username", username, "--display-name", display_name, "--role", role],
        input=f"{password}\n{password}\n",
    )
    assert result.exit_code == 0, result.output
    assert password not in result.output


def session_state(client):
    return client.get("/api/session").get_json()


def with_csrf(token):
    return {"X-CSRF-Token": token}


def login(client, username, password):
    return client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers=with_csrf(session_state(client)["csrf_token"]),
    )


@pytest.fixture
def admin(app):
    client = app.test_client()
    response = login(client, "admin", ADMIN_PASSWORD)
    assert response.status_code == 200
    return client, response.get_json()["csrf_token"]


def create_account(admin, username, role, *, active=True):
    client, token = admin
    response = client.post(
        "/api/users",
        json={
            "username": username,
            "display_name": username.title(),
            "password": MEMBER_PASSWORD,
            "role": role,
            "is_active": active,
        },
        headers=with_csrf(token),
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def test_session_rotates_csrf_on_login_and_logout(app):
    client = app.test_client()
    session = client.get("/api/session")
    assert session.headers["Cache-Control"] == "no-store"
    assert "HttpOnly" in session.headers["Set-Cookie"]
    assert "SameSite=Lax" in session.headers["Set-Cookie"]
    anonymous = session.get_json()
    assert anonymous["user"] is None
    assert client.get("/api/users").status_code == 401

    credentials = {"username": " ADMIN ", "password": ADMIN_PASSWORD}
    assert client.post("/api/auth/login", json=credentials).status_code == 403
    attempt = client.post("/api/auth/login", json=credentials, headers=with_csrf(anonymous["csrf_token"]))
    assert attempt.status_code == 200
    signed_in = attempt.get_json()
    assert signed_in["user"]["role"] == "admin"
    assert set(signed_in["user"]) == PROFILE_KEYS
    assert signed_in["csrf_token"] != anonymous["csrf_token"]
    session_cookie = client.get_cookie(app.config["SESSION_COOKIE_NAME"])

    assert client.post("/api/auth/logout", headers=with_csrf(anonymous["csrf_token"])).status_code == 403
    logout = client.post("/api/auth/logout", headers=with_csrf(signed_in["csrf_token"]))
    assert logout.status_code == 200
    assert logout.get_json()["csrf_token"] != signed_in["csrf_token"]
    assert logout.get_json()["user"] is None
    assert client.get("/api/users").status_code == 401

    stale_session = app.test_client()
    stale_session.set_cookie(session_cookie.key, session_cookie.value)
    assert stale_session.get("/api/users").status_code == 401


def test_only_staff_can_read_member_directory_and_only_admins_manage_accounts(app, admin):
    staff = create_account(admin, "librarian", "librarian")
    member = create_account(admin, "active-reader", "member")
    create_account(admin, "inactive-reader", "member", active=False)
    assert set(staff) == PROFILE_KEYS

    librarian = app.test_client()
    assert login(librarian, staff["username"], MEMBER_PASSWORD).status_code == 200
    assert librarian.get("/api/members").get_json() == [member]
    assert librarian.get("/api/users").status_code == 403

    reader = app.test_client()
    assert login(reader, member["username"], MEMBER_PASSWORD).status_code == 200
    assert reader.get("/api/members").status_code == 403
    assert reader.get("/api/users").status_code == 403

    manager, token = admin
    duplicate = manager.post(
        "/api/users",
        json={**member, "username": " ACTIVE-READER ", "password": MEMBER_PASSWORD},
        headers=with_csrf(token),
    )
    assert duplicate.status_code == 409
    invalid = manager.put(f"/api/users/{member['id']}", json={**member, "is_active": 1}, headers=with_csrf(token))
    assert invalid.status_code == 400
    assert all(set(profile) == PROFILE_KEYS for profile in manager.get("/api/users").get_json())


def test_admin_cannot_demote_or_deactivate_own_account(admin):
    manager, token = admin
    profile = session_state(manager)["user"]
    path = f"/api/users/{profile['id']}"
    assert manager.put(path, json={**profile, "role": "member"}, headers=with_csrf(token)).status_code == 409
    create_account(admin, "other-admin", "admin")
    blocked = manager.put(path, json={**profile, "is_active": False}, headers=with_csrf(token))
    assert blocked.status_code == 409
    assert session_state(manager)["user"] == profile


def test_deactivation_immediately_invalidates_existing_session(app, admin):
    member = create_account(admin, "reader", "member")
    client = app.test_client()
    assert login(client, member["username"], MEMBER_PASSWORD).status_code == 200
    assert session_state(client)["user"] == member

    manager, token = admin
    path = f"/api/users/{member['id']}"
    assert manager.put(path, json={**member, "is_active": False}, headers=with_csrf(token)).status_code == 200
    assert session_state(client)["user"] is None
    assert login(app.test_client(), member["username"], MEMBER_PASSWORD).status_code == 401
    assert manager.put(path, json=member, headers=with_csrf(token)).status_code == 200
    assert session_state(client)["user"] is None
    assert login(client, member["username"], MEMBER_PASSWORD).status_code == 200


def test_change_password_rotates_session_and_invalidates_other_sessions(app, admin):
    client, token = admin
    other_session = app.test_client()
    assert login(other_session, "admin", ADMIN_PASSWORD).status_code == 200
    next_password = "new-test-password"

    rejected = client.post(
        "/api/auth/password",
        headers=with_csrf(token),
        json={"current_password": "incorrect", "new_password": next_password},
    )
    assert rejected.status_code == 400
    changed = client.post(
        "/api/auth/password",
        headers=with_csrf(token),
        json={"current_password": ADMIN_PASSWORD, "new_password": next_password},
    )
    assert changed.status_code == 200
    assert changed.get_json()["user"]["username"] == "admin"
    assert changed.get_json()["csrf_token"] != token
    assert session_state(other_session)["user"] is None
    assert login(other_session, "admin", ADMIN_PASSWORD).status_code == 401
    assert login(other_session, "admin", next_password).status_code == 200


def test_generated_installation_secret_is_reused_on_restart(tmp_path, monkeypatch):
    monkeypatch.delenv("LIBRARY_SECRET_KEY", raising=False)
    config = {"TESTING": True, "DATABASE": str(tmp_path / "library.sqlite3")}
    first_app = create_app(config)
    restarted_app = create_app(config)
    assert first_app.secret_key
    assert restarted_app.secret_key == first_app.secret_key
    other_app = create_app({**config, "DATABASE": str(tmp_path / "other.sqlite3")})
    assert other_app.secret_key != first_app.secret_key
