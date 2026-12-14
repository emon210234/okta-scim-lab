import pytest

import scim_server

AUTH = {"Authorization": f"Bearer {scim_server.TOKEN}"}
USERS = "/scim/v2/Users"


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Each test gets its own empty users.json and scim.log.
    monkeypatch.setattr(scim_server, "DB_FILE", str(tmp_path / "users.json"))
    monkeypatch.setattr(scim_server, "LOG_FILE", str(tmp_path / "scim.log"))
    return scim_server.app.test_client()


def create(client, user_name="test.alice@example.com", **extra):
    return client.post(USERS, headers=AUTH, json={"userName": user_name, **extra})


def test_missing_or_wrong_token_is_401(client):
    assert client.get(USERS).status_code == 401
    assert client.get(USERS, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_create_returns_201_and_keeps_password_out_of_log(client):
    resp = create(client, password="Sup3r-secret!")
    assert resp.status_code == 201
    assert resp.get_json()["id"]
    with open(scim_server.LOG_FILE, encoding="utf-8") as f:
        assert "Sup3r-secret!" not in f.read()


def test_duplicate_username_is_409_case_insensitive(client):
    create(client, "test.bob@example.com")
    assert create(client, "TEST.BOB@EXAMPLE.COM").status_code == 409


def test_filter_finds_user_by_username(client):
    create(client, "test.alice@example.com")
    create(client, "test.bob@example.com")
    resp = client.get(USERS, headers=AUTH, query_string={"filter": 'userName eq "TEST.Bob@example.com"'})
    body = resp.get_json()
    assert body["totalResults"] == 1
    assert body["Resources"][0]["userName"] == "test.bob@example.com"


def test_patch_deactivates_user(client):
    uid = create(client).get_json()["id"]
    resp = client.patch(f"{USERS}/{uid}", headers=AUTH, json={
        "schemas": [scim_server.PATCH_SCHEMA],
        "Operations": [{"op": "replace", "value": {"active": False}}],
    })
    assert resp.status_code == 200
    assert resp.get_json()["active"] is False


@pytest.mark.parametrize("args", [{"startIndex": "abc"}, {"count": "x"}, {"startIndex": "-1"}, {"count": "-5"}])
def test_bad_paging_values_are_400(client, args):
    assert client.get(USERS, headers=AUTH, query_string=args).status_code == 400


def test_patch_and_put_cannot_change_id(client):
    uid = create(client).get_json()["id"]
    client.patch(f"{USERS}/{uid}", headers=AUTH, json={"Operations": [
        {"op": "replace", "path": "id", "value": "hijacked"},
        {"op": "replace", "value": {"id": "hijacked-too"}},
    ]})
    client.put(f"{USERS}/{uid}", headers=AUTH, json={"id": "hijacked-3", "userName": "test.alice@example.com"})
    assert client.get(f"{USERS}/{uid}", headers=AUTH).get_json()["id"] == uid
    assert client.get(f"{USERS}/hijacked", headers=AUTH).status_code == 404
