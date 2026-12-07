"""A text refused as a possible secret says what it looked like and in which line, never the value; plain words about
authentication are not secrets."""

import pytest

from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.infra.security import SecretWarning, reject_secrets

KEY = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"
GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


@pytest.mark.parametrize("text", [
    "bearer sessions expire after 24 hours",                       # what an analyst wrote about a sign-in design
    "Use a token: JWT in the header",
    "the password = hunter2",
    "Every request carries a Bearer token in the Authorization header.",
    {"note": "API_KEY: whatever"},
    "Hash each password before saving it; keep the secret in an environment variable.",
])
def test_ordinary_words_about_authentication_are_not_secrets(text):
    reject_secrets(text)


@pytest.mark.parametrize("text, rule", [
    (f"export KEY={KEY}", "API key (sk-)"),
    (f"remote: {GITHUB}", "GitHub token"),
    ("Authorization: Bearer " + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4", "bearer token"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----", "private key"),
    ('password = "Zx81vQmL0pR4tY7uW2eH9"', "password or key written as text"),
])
def test_what_looks_like_a_real_credential_is_a_warning_that_says_what_and_where_but_not_the_value(text, rule):
    with pytest.raises(SecretWarning) as caught:
        reject_secrets({"note": text})
    said = str(caught.value)
    assert said.startswith("Possible secret detected") and rule in said
    assert isinstance(caught.value, BridgeError)
    for value in (KEY, GITHUB, "A1b2C3d4E5f6G7h8I9j0K1l2M3n4", "Zx81vQmL0pR4tY7uW2eH9"):
        assert value not in said and all(value not in item["text"] for item in caught.value.found)
    assert caught.value.found[0]["rule"] == rule


def test_the_warning_shows_the_line_it_was_in(bridge):
    with pytest.raises(SecretWarning) as caught:
        reject_secrets("First line is fine.\nexport KEY=" + KEY + " and then more words.\nLast line.")
    assert "export KEY=" in caught.value.found[0]["text"] and "Last line" not in caught.value.found[0]["text"]


def test_in_the_console_a_text_that_looks_like_a_secret_is_a_warning_the_person_can_send_anyway(bridge, human):
    from starlette.testclient import TestClient

    from ccc_mcp.interfaces.web import create_app

    client = TestClient(create_app(bridge.home, token="t"), headers={"X-CCC-UI-Token": "t"})
    version = client.get("/api/projects/demo/memory").json()["version"]
    said = {"base_version": version, "changes": {"next_action": f"Set it with export KEY={KEY}"}}

    warned = client.post("/api/projects/demo/memory", json=said)

    assert warned.status_code == 400 and warned.json()["secret_warning"] is True
    assert warned.json()["found"][0]["rule"] == "API key (sk-)" and KEY not in warned.text
    assert client.get("/api/projects/demo/memory").json()["version"] == version, "nothing was saved yet"
    sent = client.post("/api/projects/demo/memory", json={**said, "confirm_secret": True})
    assert sent.status_code == 200 and KEY in sent.json()["next_action"]
    # the person's word covers that one request only
    again = client.post("/api/projects/demo/memory", json={
        "base_version": version + 1, "changes": {"summary": f"and again {KEY}"}})
    assert again.status_code == 400 and again.json()["secret_warning"] is True


def test_a_context_that_says_bearer_sessions_does_not_stop_the_work_that_follows(bridge, human):
    """What an analyst wrote once must not make every later step fail with a secret warning the person did not cause."""
    version = bridge.project_memory("demo")["version"]
    bridge.save_project_memory("demo", version, {"summary": "Sign-in: bearer sessions expire after 24 hours."})
    again = bridge.project_memory("demo")

    saved = bridge.save_project_memory("demo", again["version"], {"next_action": "Build the sign-in endpoint."})

    assert saved["next_action"] == "Build the sign-in endpoint."
