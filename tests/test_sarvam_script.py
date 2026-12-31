"""Editing a Sarvam agent's intro and instructions from DIDM (through a fake Voice Agents MCP)."""
import copy
import json
import time

import httpx
import pytest

from app.saas import sarvam_mcp, sarvam_script
from app.saas.sarvam_script import build_patch, commit_args, extract_script, update_args
from tests.test_agents import world, publish_agent  # noqa: F401
from tests.test_saas import saas  # noqa: F401

SECRET = "test-only-secret-that-is-at-least-thirty-two-characters"

AGENT = {"agent": {"name": "DIDM MIDM Pitch - Sarika", "latest_committed_version": 2, "config": {
    "variables": [{"name": "lead_name", "type": "string"}],
    "intro_message_config": {"audio": "Namaste, main Sarika, MIDM ke baare mein..."},
    "llm_config": {"agent_config": {"states": {
        "start": {"instructions": "Pitch MIDM only.", "next": ["end"]},
        "end": {"instructions": "Say bye."}}}}}}}

TOOLS = [
    {"name": "agents", "inputSchema": {"type": "object", "properties": {
        "operation": {"type": "string", "enum": ["list", "get", "commit", "translate"]},
        "id": {"type": "string"}, "params": {"type": "object"}}}},
    {"name": "configure_agent", "inputSchema": {"type": "object", "properties": {
        "operation": {"type": "string", "enum": ["create", "update", "clone"]},
        "id": {"type": "string"}, "config": {"type": "object"}}}},
]


def _merge(a, b):
    for k, v in b.items():
        if isinstance(a.get(k), dict) and isinstance(v, dict):
            _merge(a[k], v)
        else:
            a[k] = v


class FakeSarvam:
    def __init__(self, agent=AGENT):
        self.agent, self.calls = copy.deepcopy(agent), []

    def __call__(self, request):
        body = json.loads(request.content or b"{}")
        method, rid = body.get("method"), body.get("id")
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2025-06-18"}},
                                  headers={"mcp-session-id": "sid"})
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
        if method == "resources/read":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": rid, "result": {"contents": [{"text": "guide"}]}})
        name, args = body["params"]["name"], body["params"]["arguments"]
        self.calls.append((name, args))
        if name == "agents" and args["operation"] == "get":
            out = self.agent
        elif name == "configure_agent":
            _merge(self.agent["agent"]["config"], args["config"])
            out = {"ok": True}
        elif name == "agents" and args["operation"] == "commit":
            self.agent["agent"]["latest_committed_version"] += 1
            out = {"committed": True, "app_version": self.agent["agent"]["latest_committed_version"]}
        else:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": rid, "result": {
                "isError": True, "content": [{"type": "text", "text": "unknown operation"}]}})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rid, "result": {"structuredContent": out}})


def test_extract_and_patch_only_change_what_was_edited():
    script = extract_script(AGENT)
    assert script["intro"].startswith("Namaste")
    assert [s["name"] for s in script["states"]] == ["start", "end"]
    patch = build_patch(AGENT, intro="Diploma ya Certification?",
                        states=[{"name": "start", "instructions": "Ask Diploma or Certification first."},
                                {"name": "end", "instructions": "Say bye."}])
    assert patch == {"intro_message_config": {"audio": "Diploma ya Certification?"},
                     "llm_config": {"agent_config": {"states": {"start": {"instructions": "Ask Diploma or Certification first."}}}}}
    with pytest.raises(sarvam_mcp.SarvamMCPError):
        build_patch(AGENT, states=[{"name": "nope", "instructions": "x"}])


def test_list_states_are_sent_whole_and_language_intros_kept():
    agent = {"config": {"intro_message_config": {"audio": {"hi-IN": "Namaste", "en-IN": "Hello"}},
                        "llm_config": {"agent_config": {"states": [
                            {"name": "start", "instructions": "old", "tools": ["x"]}, {"name": "end", "instructions": "bye"}]}}}}
    patch = build_patch(agent, intro_languages={"hi-IN": "Namaste ji"},
                        states=[{"name": "start", "instructions": "new"}])
    assert patch["intro_message_config"]["audio"] == {"hi-IN": "Namaste ji", "en-IN": "Hello"}
    assert patch["llm_config"]["agent_config"]["states"] == [
        {"name": "start", "instructions": "new", "tools": ["x"]}, {"name": "end", "instructions": "bye"}]


def test_tool_arguments_follow_the_published_input_schema():
    tools = {t["name"]: t for t in TOOLS}
    assert update_args(tools, "app-1", {"a": 1}) == ("configure_agent", {"id": "app-1", "operation": "update", "config": {"a": 1}})
    assert commit_args(tools, "app-1", "msg") == {"operation": "commit", "id": "app-1"}
    typed = {"configure_agent": {"inputSchema": {"properties": {"agent_id": {}, "llm_config": {}, "intro_message_config": {}}}}}
    assert update_args(typed, "app-1", {"llm_config": {"x": 1}}) == ("configure_agent", {"agent_id": "app-1", "llm_config": {"x": 1}})


def test_owner_edits_commits_and_publishes_from_didm(world, monkeypatch):
    from app.db import SessionLocal
    from app.saas.models import Agent, AgentVersion, Organization
    a = world.a
    agent_id, _ = publish_agent(a, app_id="DIDM-MIDM-P-0f0b3589-1390")
    world.app.state.settings.sarvam_mcp_encryption_key = SECRET
    with SessionLocal() as db:
        org = db.get(Organization, a.id)
        sarvam_mcp._save(org, SECRET, {"access_token": "token", "expires_at": int(time.time()) + 3600})
        db.commit()
    fake = FakeSarvam()
    monkeypatch.setattr(sarvam_script, "_client", lambda: httpx.Client(transport=httpx.MockTransport(fake)))
    base = f"{a.base}/agents/{agent_id}/sarvam-script"

    loaded = a.owner.get(base)
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()["intro"].startswith("Namaste") and loaded.json()["latest_version"] == 2

    saved = a.owner.put(base, {"intro": "Namaste! Diploma ya Certification?",
                               "states": [{"name": "start", "instructions": "Always ask Diploma or Certification first."}]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["changed"] and saved.json()["intro"] == "Namaste! Diploma ya Certification?"
    assert saved.json()["backups"][0]["intro"].startswith("Namaste, main Sarika")  # old script kept
    assert fake.agent["agent"]["config"]["llm_config"]["agent_config"]["states"]["start"]["next"] == ["end"]

    committed = a.owner.post(base + "/commit", {"message": "Course selection first"})
    assert committed.status_code == 200, committed.text
    assert committed.json()["app_version"] == 3
    with SessionLocal() as db:
        ag = db.get(Agent, agent_id)
        assert db.get(AgentVersion, ag.published_version_id).provider_app_version == 3

    # Trainees cannot read or change scripts; Sarvam errors come back readable.
    assert a.trainee.get(base).status_code == 403
    bad = a.owner.put(base, {"states": [{"name": "missing", "instructions": "x"}]})
    assert bad.status_code == 502 and "Unknown state" in bad.json()["detail"]


def test_complete_endpoint_accepts_pasted_loopback_address(world, monkeypatch):
    from app.db import SessionLocal
    from app.saas.models import Organization
    a = world.a
    world.app.state.settings.sarvam_mcp_encryption_key = SECRET
    with SessionLocal() as db:
        org = db.get(Organization, a.id)
        sarvam_mcp._save(org, SECRET, {"client": {"client_id": "cid"}, "pending": {
            "state": "st8", "verifier": "v", "redirect_uri": sarvam_mcp.LOOPBACK_REDIRECT,
            "token_endpoint": "https://login.test/token", "created_at": int(time.time())}})
        db.commit()
    real_client = httpx.Client
    monkeypatch.setattr(sarvam_mcp.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"access_token": "tok", "expires_in": 86400}))))
    url = f"{a.base}/integrations/sarvam/complete"
    bad = a.owner.post(url, {"url": "http://127.0.0.1:8976/sarvam/callback?code=x&state=wrong"})
    assert bad.status_code == 422 and "state" in bad.json()["detail"]
    ok = a.owner.post(url, {"url": f"{sarvam_mcp.LOOPBACK_REDIRECT}?code=abc&state=st8"})
    assert ok.status_code == 200, ok.text
    assert a.owner.get(f"{a.base}/integrations/sarvam/status").json()["connected"] is True
    assert a.trainee.post(url, {"url": "x?code=a&state=b"}).status_code == 403


def _org():
    from types import SimpleNamespace
    org = SimpleNamespace(settings={})
    sarvam_mcp._save(org, SECRET, {"access_token": "t", "expires_at": int(time.time()) + 3600})
    return org


class Wrapped(FakeSarvam):
    """Answers like a server that returns JSON text, optionally wrapped as {"result": "<json>"}."""
    def __init__(self, form):
        super().__init__(); self.form = form

    def __call__(self, request):
        resp = super().__call__(request)
        body = json.loads(request.content or b"{}")
        if body.get("method") != "tools/call":
            return resp
        payload = resp.json()
        out = payload["result"].get("structuredContent")
        if out is None:
            return resp
        text = json.dumps(out)
        payload["result"] = {
            "result_string": {"structuredContent": {"result": text}, "content": [{"type": "text", "text": text}]},
            "summary_structured": {"structuredContent": {"ok": True}, "content": [{"type": "text", "text": text}]},
            "fenced": {"content": [{"type": "text", "text": "```json\n" + text + "\n```"}]},
        }[self.form]
        return httpx.Response(200, json=payload)


@pytest.mark.parametrize("form", ["result_string", "summary_structured", "fenced"])
def test_script_is_found_however_the_json_is_wrapped(form):
    org, fake = _org(), Wrapped(form)
    http = httpx.Client(transport=httpx.MockTransport(fake))
    _, script = sarvam_script.read_script(org, SECRET, "https://mcp.test/v", "app-1", http)
    assert script["intro"].startswith("Namaste") and script["latest_version"] == 2
    _, after = sarvam_script.save_script(org, SECRET, "https://mcp.test/v", "app-1", http, intro="New line")
    assert after["intro"] == "New line"
    assert next(a for n, a in fake.calls if n == "configure_agent")["config"] == {"intro_message_config": {"audio": "New line"}}


def test_unreadable_script_is_explained_and_never_committed():
    org = _org()
    fake = FakeSarvam({"agent": {"name": "Sarika", "secret_note": "private words"}})
    http = httpx.Client(transport=httpx.MockTransport(fake))
    _, script = sarvam_script.read_script(org, SECRET, "https://mcp.test/v", "app-1", http)
    assert "secret_note" in script["diagnostic"] and "private words" not in script["diagnostic"]
    assert "configure_agent" in script["diagnostic"]
    with pytest.raises(sarvam_mcp.SarvamMCPError, match="nothing was committed"):
        sarvam_script.commit_script(org, SECRET, "https://mcp.test/v", "app-1", client=http)
    assert not [a for _, a in fake.calls if a["operation"] == "commit"]


def test_save_that_sarvam_ignores_is_reported():
    class Ignores(FakeSarvam):
        def __call__(self, request):
            keep = copy.deepcopy(self.agent)
            resp = super().__call__(request)
            self.agent = keep
            return resp
    http = httpx.Client(transport=httpx.MockTransport(Ignores()))
    with pytest.raises(sarvam_mcp.SarvamMCPError, match="does not match"):
        sarvam_script.save_script(_org(), SECRET, "https://mcp.test/v", "app-1", http, intro="New line")


@pytest.mark.parametrize("states", [["start", "end"], {"start": {"next": ["end"]}}, {}, None])
def test_summary_that_only_names_the_states_is_not_taken_for_a_script(states):
    """Seen live: `states` was present without any text, so the page showed neither script nor details."""
    fake = FakeSarvam({"agent": {"name": "Sarika", "config": {
        "intro_message_config": {"audio": "Namaste"}, "llm_config": {"agent_config": {"states": states}}}}})
    http = httpx.Client(transport=httpx.MockTransport(fake))
    _, script = sarvam_script.read_script(_org(), SECRET, "https://mcp.test/v", "app-1", http)
    details = json.loads(script["diagnostic"])
    assert details["answer"] and "configure_agent" in details["tools"] and "sarvam_guide" in details
    with pytest.raises(sarvam_mcp.SarvamMCPError, match="nothing was committed"):
        sarvam_script.commit_script(_org(), SECRET, "https://mcp.test/v", "app-1", client=http)
