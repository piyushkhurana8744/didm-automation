import json
from types import SimpleNamespace

import httpx

from app.saas.sarvam_mcp import callback, connection_status, normalize_agent


SECRET = "test-only-secret-that-is-at-least-thirty-two-characters"


def test_normalize_agent_metadata_and_variables():
    out = normalize_agent({"agent": {"name": "Ananya", "description": "Admissions",
        "latest_committed_version": 7, "config": {"variables": [
            {"name": "user_name", "data_type": "String", "default": "friend"},
            {"name": "disposition", "type": "choice", "enum_values": ["yes", "no"]},
            {"name": "Bad Name", "type": "string"},
        ]}}}, "agent-1")
    assert out["name"] == "Ananya"
    assert out["provider_app_version"] == 7
    assert [v["name"] for v in out["variable_schema"]] == ["user_name", "disposition"]
    assert out["variable_schema"][1]["type"] == "enum"


def test_callback_stores_short_lived_connection(monkeypatch):
    from app.saas import sarvam_mcp
    org = SimpleNamespace(settings={})
    sarvam_mcp._save(org, SECRET, {"client": {"client_id": "cid"}, "pending": {
        "state": "right", "verifier": "v", "redirect_uri": "https://didm.test/callback",
        "token_endpoint": "https://login.test/token", "created_at": 1000}})
    monkeypatch.setattr(sarvam_mcp.time, "time", lambda: 1010)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"access_token": "token", "expires_in": 60}))
    callback(org, SECRET, "code", "right", httpx.Client(transport=transport))
    assert connection_status(org, SECRET)["connected"] is True


def test_hosted_redirect_rejected_falls_back_to_loopback_and_pasted_address_connects(monkeypatch):
    from urllib.parse import parse_qs, urlparse
    import pytest
    from app.saas import sarvam_mcp
    org = SimpleNamespace(settings={})
    registered = []

    def handler(req):
        path = req.url.path
        if path.endswith("oauth-protected-resource") or "oauth-protected-resource" in path:
            return httpx.Response(200, json={"authorization_servers": ["https://login.test"], "scopes_supported": ["agents"]})
        if "oauth-authorization-server" in path or "openid-configuration" in path:
            return httpx.Response(200, json={"authorization_endpoint": "https://login.test/authorize",
                                             "token_endpoint": "https://login.test/token",
                                             "registration_endpoint": "https://login.test/register"})
        if path == "/register":
            uri = json.loads(req.content)["redirect_uris"][0]
            registered.append(uri)
            if not uri.startswith("http://127.0.0.1"):
                return httpx.Response(400, json={"error": f"no redirect_uri may be registered: '{uri}'"})
            return httpx.Response(201, json={"client_id": "loop-client"})
        if path == "/token":
            assert parse_qs(req.content.decode())["redirect_uri"] == [sarvam_mcp.LOOPBACK_REDIRECT]
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 86400})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    url, manual = sarvam_mcp.begin_any(org, SECRET, "https://mcp.test/voice-agents",
                                       "https://didm.test/api/v1/organizations/o/integrations/sarvam/callback", client=client)
    assert manual and registered[-1] == sarvam_mcp.LOOPBACK_REDIRECT
    state = parse_qs(urlparse(url).query)["state"][0]
    with pytest.raises(sarvam_mcp.SarvamMCPError):
        sarvam_mcp.code_from_pasted("http://127.0.0.1:8976/sarvam/callback")
    code, got_state = sarvam_mcp.code_from_pasted(f"{sarvam_mcp.LOOPBACK_REDIRECT}?code=abc&state={state}")
    sarvam_mcp.callback(org, SECRET, code, got_state, client)
    assert connection_status(org, SECRET)["connected"] is True
