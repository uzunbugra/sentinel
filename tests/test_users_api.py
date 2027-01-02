# SentinelFlow - User administration tests (SF-604)

import importlib.util

import pytest
from loguru import logger
from test_api_auth import auth_client  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("sqlalchemy") is None, reason="sqlalchemy not installed"
)

USERS = "/api/v1/users"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
PASSWORD = "Yeni-Parola-1"
NEW = {
    "username": "yeni_analist",
    "email": "yeni@example.com",
    "password": PASSWORD,
    "full_name": "Yeni Analist",
    "role": "analyst",
}


class Api:
    """The test client, signed in as an admin."""

    def __init__(self, client) -> None:
        from sentinelflow.api.app import app
        from sentinelflow.api.deps import get_db_session
        from sentinelflow.auth.service import AuthService
        from sentinelflow.contracts import UserCreate, UserRole

        self.client = client
        self.session = next(app.dependency_overrides[get_db_session]())
        service = AuthService(self.session)
        admin = service.register(
            UserCreate(
                username="admin1",
                email="admin@example.com",
                password="Admin1234",
                full_name="Admin User",
                role=UserRole.ADMIN,
            )
        )
        self.session.commit()
        self.admin_id = admin.user_id
        self.headers = self.bearer(service._create_access_token(admin))

    @staticmethod
    def bearer(token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    def get(self, path=USERS, **kw):
        return self.client.get(path, headers=self.headers, **kw)

    def post(self, path=USERS, **kw):
        return self.client.post(path, headers=self.headers, **kw)

    def patch(self, user_id: str, **body):
        return self.client.patch(f"{USERS}/{user_id}", headers=self.headers, json=body)

    def login(self, username=NEW["username"], password=PASSWORD):
        return self.client.post(LOGIN, json={"username": username, "password": password})

    def id_of(self, username: str) -> str:
        return next(u["user_id"] for u in self.get().json() if u["username"] == username)


@pytest.fixture()
def api(auth_client) -> Api:  # noqa: F811
    return Api(auth_client[0])


@pytest.fixture()
def log_lines():
    lines: list[str] = []
    sink = logger.add(lines.append, level="DEBUG")
    yield lines
    logger.remove(sink)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", USERS),
        ("POST", USERS),
        ("PATCH", f"{USERS}/USR-1"),
        ("POST", f"{USERS}/USR-1/reset-password"),
    ],
)
def test_only_admins_have_access(auth_client, method: str, path: str) -> None:  # noqa: F811
    client, viewer, analyst = auth_client
    assert client.request(method, path).status_code == 401
    for token in (viewer, analyst):
        assert client.request(method, path, headers=Api.bearer(token)).status_code == 403


def test_list_has_every_account_and_no_password(api: Api) -> None:
    response = api.get()
    assert [u["username"] for u in response.json()] == ["admin1", "analyst1", "viewer1"]
    assert "password" not in response.text


def test_created_user_signs_in_with_the_given_role(api: Api, monkeypatch) -> None:
    monkeypatch.setenv("SENTINELFLOW_REGISTRATION_ENABLED", "false")
    created = api.post(json=NEW)
    assert created.status_code == 201
    assert created.json()["role"] == "analyst"
    assert api.login().status_code == 200


@pytest.mark.parametrize(
    ("change", "code"),
    [({"email": "baska@example.com"}, "username_taken"), ({"username": "baska"}, "email_taken")],
)
def test_taken_name_or_address_is_a_conflict(api: Api, change: dict, code: str) -> None:
    api.post(json=NEW)
    response = api.post(json={**NEW, **change})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == code


def test_role_change_applies_to_the_running_session(api: Api) -> None:
    api.post(json=NEW)
    token = api.login().json()["access_token"]
    assert api.patch(api.id_of(NEW["username"]), role="viewer").json()["role"] == "viewer"
    assert api.client.get(ME, headers=api.bearer(token)).json()["role"] == "viewer"


def test_closed_account_loses_its_sessions_and_can_be_reopened(api: Api) -> None:
    api.post(json=NEW)
    tokens = api.login().json()
    user_id = api.id_of(NEW["username"])
    refresh = {"refresh_token": tokens["refresh_token"]}

    closed = api.patch(user_id, active=False)
    assert closed.json()["status"] == "inactive"
    assert api.client.get(ME, headers=api.bearer(tokens["access_token"])).status_code == 401
    assert api.client.post("/api/v1/auth/refresh", json=refresh).status_code == 401
    assert api.login().status_code == 401

    assert api.patch(user_id, active=True).json()["status"] == "active"
    assert api.login().status_code == 200
    # The refresh token from before the closing stays revoked.
    assert api.client.post("/api/v1/auth/refresh", json=refresh).status_code == 401


@pytest.mark.parametrize("change", [{"active": False}, {"role": "analyst"}])
def test_last_admin_cannot_be_closed_or_demoted(api: Api, change: dict) -> None:
    response = api.patch(api.admin_id, **change)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "last_admin"
    assert api.get().status_code == 200


def test_closed_admin_does_not_count_as_a_second_admin(api: Api) -> None:
    api.post(json={**NEW, "role": "admin"})
    other = api.id_of(NEW["username"])
    assert api.patch(other, active=False).status_code == 200
    assert api.patch(api.admin_id, role="viewer").status_code == 409
    assert api.patch(other, active=True).status_code == 200
    assert api.patch(api.admin_id, role="viewer").status_code == 200


def test_password_reset(api: Api) -> None:
    api.post(json=NEW)
    refresh = {"refresh_token": api.login().json()["refresh_token"]}
    user_id = api.id_of(NEW["username"])

    response = api.post(
        f"{USERS}/{user_id}/reset-password", json={"new_password": "Baska-Parola-2"}
    )
    assert response.status_code == 204
    assert response.content == b""
    assert api.client.post("/api/v1/auth/refresh", json=refresh).status_code == 401
    assert api.login().status_code == 401
    assert api.login(password="Baska-Parola-2").status_code == 200


def test_unknown_user_is_404(api: Api) -> None:
    assert api.patch("USR-YOK", active=False).status_code == 404
    path = f"{USERS}/USR-YOK/reset-password"
    assert api.post(path, json={"new_password": PASSWORD}).status_code == 404


def test_empty_change_is_refused(api: Api) -> None:
    assert api.patch(api.admin_id).status_code == 422


def test_password_is_in_no_response_and_no_log_line(api: Api, log_lines: list[str]) -> None:
    """Also not in a 422, where FastAPI repeats the input by default."""
    weak = "gizliparola"
    responses = [
        api.post(json=NEW),
        api.post(json=NEW),  # 409
        api.post(json={**NEW, "password": weak}),
        api.post(json={"password": PASSWORD}),  # missing fields: the whole body is the input
        api.post(f"{USERS}/{api.admin_id}/reset-password", json={"new_password": weak}),
        api.client.post("/api/v1/auth/register", json={**NEW, "password": weak}),
    ]
    assert [r.status_code for r in responses] == [201, 409, 422, 422, 422, 422]
    seen = "".join([r.text for r in responses] + [str(line) for line in log_lines])
    assert weak not in seen
    assert PASSWORD not in seen
    assert responses[2].json()["detail"][0]["loc"] == ["body", "password"]


def test_a_password_with_a_nul_character_is_no_server_error(api):
    """bcrypt refuses it with an exception of its own."""
    assert api.post(json={**NEW, "password": "Parola-1\x00"}).status_code == 422
    response = api.client.post(LOGIN, json={"username": "admin1", "password": "Admin1234\x00"})
    assert response.status_code == 401
