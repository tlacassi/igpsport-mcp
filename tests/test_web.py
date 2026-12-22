"""HTTP security and MCP tools end to end, with a fake Access key."""

import json
import re
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from fake import EMAIL, PASSWORD, FakeIgpsport, configuration
from igpsport_mcp.client import Client
from igpsport_mcp.monitor import Monitor
from igpsport_mcp.session import SessionManager
from igpsport_mcp.web import create_application

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
BASE = "https://igp.example.test"


def access_token(**changes):
    content = {"email": EMAIL, "aud": "aud-test", "iss": "https://team.example.test",
               "exp": int(time.time()) + 300, **changes}
    return jwt.encode(content, KEY, algorithm="RS256")


def build(tmp_path, **env):
    fake = FakeIgpsport()
    config = configuration(tmp_path, **env)
    session = SessionManager(config, post=fake.post_sign_in)
    client = Client(session, fake)
    monitor = Monitor(config, client)
    application = create_application(config, session, client, monitor,
                                     signing_key=lambda _: KEY.public_key())
    return fake, session, monitor, application


@pytest.fixture
def web(tmp_path):
    fake, session, monitor, application = build(tmp_path)
    with TestClient(application, base_url=BASE) as browser:
        browser.headers["cf-access-jwt-assertion"] = access_token()
        yield fake, session, monitor, browser


@pytest.mark.parametrize("header", [
    None, "anything", access_token(email="other@example.test"), access_token(aud="other"),
    access_token(iss="https://pirate.example.test"), access_token(exp=1)])
def test_access_denied(web, header):
    browser = web[3]
    del browser.headers["cf-access-jwt-assertion"]
    headers = {"cf-access-jwt-assertion": header} if header else {}
    for path in ("/login", "/mcp", "/files/x"):
        assert browser.get(path, headers=headers).status_code == 403
    assert browser.get("/healthz").status_code == 200


def test_everything_closed_without_access_configuration(tmp_path):
    application = build(tmp_path, CF_ACCESS_AUD="")[3]
    with TestClient(application, base_url=BASE) as browser:
        assert browser.get("/login").status_code == 503
        assert browser.get("/healthz").status_code == 200


def submit(browser, password, csrf=None):
    page = browser.get("/login").text
    csrf = csrf or re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return browser.post("/login", data={"csrf": csrf, "action": "login", "email": EMAIL, "password": password})


def test_login_csrf_and_rate_limit(web):
    fake, _, _, browser = web
    assert submit(browser, PASSWORD, csrf="wrong").status_code == 403
    assert fake.sign_ins == 0
    response = submit(browser, PASSWORD)
    assert response.status_code == 200 and "Signed in." in response.text
    assert PASSWORD not in response.text
    for _ in range(4):
        assert submit(browser, "wrong").status_code == 400
    assert submit(browser, "wrong").status_code == 429
    assert fake.sign_ins == 5


def call(browser, tool_name, /, **arguments):
    response = browser.post("/mcp", headers={"accept": "application/json, text/event-stream"}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments}})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    text = result["content"][0]["text"]
    return (False, text) if result.get("isError") else (True, json.loads(text))


def test_message_with_link_when_signed_out(web):
    success, text = call(web[3], "get_profile")
    assert not success and f"{BASE}/login" in text


def test_two_step_deletion(web):
    fake, session, _, browser = web
    session.save_credentials(EMAIL, PASSWORD)
    _, prepared = call(browser, "prepare_workout_delete", workout_id="11")
    assert "11" in fake.workouts
    _, done = call(browser, "confirm", code=prepared["code"])
    assert done["verified"] and "11" not in fake.workouts
    _, backup = call(browser, "read_backup", name=done["backup"])
    assert backup["content"]["title"] == "Sweet spot"
    assert not call(browser, "confirm", code=prepared["code"])[0]


def test_change_refused_if_data_moved(web):
    fake, session, _, browser = web
    session.save_credentials(EMAIL, PASSWORD)
    _, prepared = call(browser, "prepare_power_change", ftp=220)
    fake.profile["member"]["ftp"] = 205
    assert not call(browser, "confirm", code=prepared["code"])[0]
    assert fake.profile["member"]["ftp"] == 205


def test_weight_and_power(web):
    fake, session, _, browser = web
    session.save_credentials(EMAIL, PASSWORD)
    for name, arguments in (("prepare_weight_change", {"weight_kg": 68}),
                            ("prepare_power_change", {"ftp": 220})):
        _, prepared = call(browser, name, **arguments)
        assert call(browser, "confirm", code=prepared["code"])[1]["as_expected"]
    assert fake.account["weight"] == 68 and fake.account["cityId"] == 7


def test_own_routes_and_deletion(web):
    fake, session, _, browser = web
    session.save_credentials(EMAIL, PASSWORD)
    _, listing = call(browser, "list_routes")
    assert [r["roadId"] for r in listing["routes"]] == [31, 32] and not listing["more"]
    _, prepared = call(browser, "prepare_route_delete", route_id=31)
    _, done = call(browser, "confirm", code=prepared["code"])
    assert done["gone_from_list"] and list(fake.routes) == [32]


def test_read_only(tmp_path):
    fake, session, _, application = build(tmp_path, IGP_READ_ONLY="1")
    session.save_credentials(EMAIL, PASSWORD)
    with TestClient(application, base_url=BASE) as browser:
        browser.headers["cf-access-jwt-assertion"] = access_token()
        for name, arguments in (("prepare_weight_change", {"weight_kg": 68}),
                                ("create_workout", {"title": "x", "blocks": [{"seconds": 60}]}),
                                ("confirm", {"code": "0"})):
            success, text = call(browser, name, **arguments)
            assert not success and "read-only" in text
    assert all(method == "GET" for method, _ in fake.calls)


def test_training_load_and_check_are_read_only(web):
    fake, session, monitor, browser = web
    session.save_credentials(EMAIL, PASSWORD)
    _, load = call(browser, "get_training_load", days=14)
    assert load["current"]["tss"] == 84 and load["complete"]
    assert monitor.run()["ok"]
    assert all(method == "GET" for method, _ in fake.calls)


def test_file_link(web):
    _, session, _, browser = web
    session.save_credentials(EMAIL, PASSWORD)
    _, link = call(browser, "export_workout", workout_id="11", file_format="json")
    response = browser.get(link["link"].removeprefix(BASE))
    assert response.status_code == 200 and b"Sweet spot" in response.content
    assert browser.get("/files/" + "a" * 24).status_code == 404
