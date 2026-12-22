import time

import pytest

from fake import EMAIL, PASSWORD, FakeIgpsport, Response, configuration
from igpsport_mcp.client import Client
from igpsport_mcp.session import LoginRequired, SessionManager


@pytest.fixture
def world(tmp_path):
    fake, clock = FakeIgpsport(), [time.time()]
    session = SessionManager(configuration(tmp_path), post=fake.post_sign_in, now=lambda: clock[0])
    return fake, session, clock


def test_token_reused_and_nothing_in_clear_text(world, tmp_path):
    fake, session, _ = world
    session.save_credentials(EMAIL, PASSWORD)
    for _ in range(5):
        Client(session, fake).profile()
    assert fake.sign_ins == 1
    for path in (tmp_path / "data").rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            assert PASSWORD.encode() not in content and EMAIL.encode() not in content


def test_expired_token_renewed_once(world):
    fake, session, clock = world
    session.save_credentials(EMAIL, PASSWORD)
    clock[0] += 8 * 86400
    session.token()
    assert fake.sign_ins == 2


def test_rejection_blocks_without_looping(world):
    fake, session, clock = world
    session.save_credentials(EMAIL, PASSWORD)
    fake.password, clock[0] = "other", clock[0] + 8 * 86400
    for _ in range(3):
        with pytest.raises(LoginRequired, match="https://igp.example.test/login"):
            session.token()
    assert fake.sign_ins == 2 and session.status()["blocked"]
    session.save_credentials(EMAIL, "other")
    assert not session.status()["blocked"]


def test_outage_pauses(world):
    fake, session, clock = world
    session.save_credentials(EMAIL, PASSWORD)
    fake.outage, clock[0] = True, clock[0] + 8 * 86400
    for _ in range(3):
        with pytest.raises(LoginRequired):
            session.token()
    assert fake.sign_ins == 2
    fake.outage, clock[0] = False, clock[0] + 901
    session.token()
    assert fake.sign_ins == 3


def test_401_signs_in_again_once(world):
    fake, session, _ = world
    session.save_credentials(EMAIL, PASSWORD)
    fake.rejected_tokens.add(session.token())
    Client(session, fake).profile()
    assert fake.sign_ins == 2


def test_permanent_401_does_not_loop(world):
    fake, session, _ = world
    session.save_credentials(EMAIL, PASSWORD)

    class Always401:
        def request(self, *args, **kwargs):
            return Response({"code": 401}, 401)

    client = Client(session, Always401())
    for _ in range(10):
        with pytest.raises(Exception):
            client.profile()
    assert fake.sign_ins <= 1 + 4
