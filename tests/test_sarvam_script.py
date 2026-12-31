"""Editing a Sarvam agent's script from DIDM. FakeSarvam enforces the rules of Sarvam's own tool descriptions and
agents playbook: a bare get is a summary, prompts change only through prompt_edits, unknown keys are refused."""
import copy
import hashlib
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from app.saas import sarvam_mcp, sarvam_script
from tests.test_agents import world, publish_agent, assign  # noqa: F401
from tests.test_saas import saas  # noqa: F401

SECRET = "test-only-secret-that-is-at-least-thirty-two-characters"
URL = "https://mcp.test/voice-agents"
APP = "DIDM-MIDM-P-0f0b3589-1390"


def config(**states):
    return {"channel_type": "v2v", "name": "DIDM MIDM Pitch - Sarika",
            "intro_message_config": {"audio": "Namaste, main Sarika", "multilingual_audio": {"Hindi": "नमस्ते"}},
            "llm_config": {"agent_config": {
                "initial_state_name": "start", "global_prompt": None,
                "states": {k: {"instructions": v, "goal": "keep me"} for k, v in (states or {"start": "Pitch MIDM only."}).items()},
                "agent_variables": {
                    "lead_name": {"name": "lead_name", "value": "Manan", "description": "who is called"},
                    "course_interest": {"name": "course_interest", "value": ""},
                    "lead_note": {"name": "lead_note", "value": "", "type": "string"},
                    "agent_name": {"name": "agent_name", "value": "Sarika"},
                    "lead_score": {"name": "lead_score", "type": "float"},
                    "disposition": {"name": "disposition", "type": "enum", "one_of": ["hot", "cold"],
                                    "update_post_interaction": True, "post_interaction_prompt": "?"}}}}}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class Refused(Exception):
    pass


class FakeSarvam:
    """form: how the JSON answer is wrapped. versions 1-2 are committed; the draft is number 3."""
    def __init__(self, form="structured", **states):
        self.form, self.draft, self.calls = form, config(**states), []
        self.versions = {1: copy.deepcopy(self.draft), 2: copy.deepcopy(self.draft)}

    @property
    def states(self):
        return self.draft["llm_config"]["agent_config"]["states"]

    def agents(self, operation, id, params=None):
        assert id == APP
        params = params or {}
        if operation == "get":
            if set(params) - {"include", "app_version"}:
                raise Refused("unknown key")
            record = self.draft
            if "app_version" in params:
                if params["app_version"] not in self.versions:
                    raise Refused("not_found")
                record = self.versions[params["app_version"]]
            out = {"id": id, "actions_available": ["commit", "x"]}
            include = params.get("include")
            if not include:
                texts = {k: v["instructions"] for k, v in record["llm_config"]["agent_config"]["states"].items()}
                out["prompt"] = {"initial_state_name": "start", "states": {k: len(v) for k, v in texts.items()},
                                 "global_prompt_chars": None, "global_prompt_sha": None,
                                 "state_prompt_sha": {k: sha(v) for k, v in texts.items()}}
            for part in include or []:
                if part == "config":
                    out["config"] = record
                elif part == "versions":
                    out["versions"] = [{"app_version": n} for n in self.versions] + [
                        {"app_version": max(self.versions) + 1, "is_draft": True}]
                else:
                    raise Refused(f"unknown include {part}")
            return out
        if operation == "commit":
            if set(params) - {"app_version_description", "source_app_version", "version_filter"}:
                raise Refused("unknown key")
            n = max(self.versions) + 1
            self.versions[n] = copy.deepcopy(self.draft)
            return {"id": id, "app_version": n}
        raise Refused("unknown operation")

    def configure_agent(self, agent_id, config=None, prompt_edits=None, prompt_append=None, prompt_scope=None,
                        expected_prompt_sha=None):
        assert agent_id == APP and not (prompt_edits and prompt_append)
        draft = copy.deepcopy(self.draft)
        states = draft["llm_config"]["agent_config"]["states"]
        if config:
            if set(config) - {"intro_message_config"}:
                raise Refused("prompt text inside config is refused")
            draft["intro_message_config"].update(config["intro_message_config"])
            draft["intro_message_config"]["multilingual_audio"] = {"Hindi": "hi:" + draft["intro_message_config"]["audio"]}
        if prompt_edits or prompt_append:
            if len(states) == 1 and prompt_scope:
                raise Refused("this workspace has one state: prompt_scope is refused")
            if len(states) > 1 and not prompt_scope:
                raise Refused("prompt_scope is required")
            state = states[prompt_scope.split(":")[1] if prompt_scope else "start"]
            if expected_prompt_sha and expected_prompt_sha != sha(state["instructions"]):
                raise Refused("prompt changed")
            for edit in prompt_edits or []:
                if state["instructions"].count(edit["old_text"]) != 1:
                    raise Refused("old_text must match once")
                state["instructions"] = state["instructions"].replace(edit["old_text"], edit["new_text"])
            if prompt_append:
                state["instructions"] = (state["instructions"] + "\n\n" + prompt_append).strip()
            if "{{unknown}}" in state["instructions"]:
                raise Refused("prompt refers to a variable the config does not define: unknown")
        self.draft = draft
        return {"changed": ["prompt"], "not_applied": []}

    def __call__(self, request):
        body = json.loads(request.content or b"{}")
        method = body.get("method")
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18"}
        elif method == "tools/list":
            result = {"tools": [{"name": "agents", "description": "d"}, {"name": "configure_agent"}]}
        elif method == "resources/read":
            result = {"contents": [{"text": "guide"}]}
        else:
            name, args = body["params"]["name"], body["params"]["arguments"]
            self.calls.append((name, copy.deepcopy(args)))
            try:
                out = getattr(self, name)(**args)
                text = json.dumps(out)
                result = {"structured": {"structuredContent": out, "content": [{"type": "text", "text": text}]},
                          "result_string": {"structuredContent": {"result": text}},
                          "text": {"content": [{"type": "text", "text": text}]}}[self.form]
            except Refused as exc:
                result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": result},
                              headers={"mcp-session-id": "sid"})

    @property
    def http(self):
        return httpx.Client(transport=httpx.MockTransport(self))

    def writes(self):
        return [a for n, a in self.calls if n == "configure_agent"]


def org():
    o = SimpleNamespace(settings={})
    sarvam_mcp._save(o, SECRET, {"access_token": "t", "expires_at": int(time.time()) + 3600})
    return o


def read(fake):
    return sarvam_script.read_script(org(), SECRET, URL, APP, fake.http)


def save(fake, **kw):
    return sarvam_script.save_script(org(), SECRET, URL, APP, client=fake.http, **kw)


def commit(fake, **kw):
    return sarvam_script.commit_script(org(), SECRET, URL, APP, client=fake.http, **kw)


@pytest.mark.parametrize("form", ["structured", "result_string", "text"])
def test_full_script_is_read_whatever_the_wrapping(form):
    script = read(FakeSarvam(form))
    assert script["intro"] == "Namaste, main Sarika" and script["intro_spoken"] == {"Hindi": "नमस्ते"}
    assert script["states"] == [{"name": "start", "instructions": "Pitch MIDM only.", "sha": sha("Pitch MIDM only.")}]
    assert script["global_prompt"] is None and "diagnostic" not in script


def test_save_sends_one_exact_edit_and_the_intro_together():
    fake = FakeSarvam()
    new = "## Persona\nAsk Diploma or Certification first."
    before, after, warning = save(fake, intro="Diploma ya Certification?",
                                  states=[{"name": "start", "instructions": new, "sha": sha("Pitch MIDM only.")}])
    assert fake.writes() == [{"agent_id": APP, "prompt_edits": [{"old_text": "Pitch MIDM only.", "new_text": new}],
                              "expected_prompt_sha": sha("Pitch MIDM only."),
                              "config": {"intro_message_config": {"audio": "Diploma ya Certification?"}}}]
    assert warning is None and before["intro"] == "Namaste, main Sarika"
    assert after["states"][0]["instructions"] == new and after["intro_spoken"]["Hindi"].startswith("hi:")
    assert fake.states["start"]["goal"] == "keep me"
    # Saving the same text again writes nothing.
    fake.calls.clear()
    save(fake, intro="Diploma ya Certification?", states=[{"name": "start", "instructions": new}])
    assert not fake.writes()


def test_several_states_are_scoped_and_an_empty_prompt_is_appended():
    fake = FakeSarvam(start="Hello.", end="")
    _, after, warning = save(fake, states=[{"name": "start", "instructions": "Hi."}, {"name": "end", "instructions": "Bye."}])
    assert warning is None and [s["instructions"] for s in after["states"]] == ["Hi.", "Bye."]
    assert [w["prompt_scope"] for w in fake.writes()] == ["state:start", "state:end"]


def test_edits_made_elsewhere_empty_text_and_refusals_change_nothing():
    fake = FakeSarvam()
    for states, words in (([{"name": "start", "instructions": "x", "sha": "older"}], "changed at Sarvam"),
                          ([{"name": "start", "instructions": "  "}], "cannot be empty"),
                          ([{"name": "nope", "instructions": "x"}], "Unknown state"),
                          ([{"name": "start", "instructions": "Hi {{unknown}}"}], "does not define")):
        with pytest.raises(sarvam_mcp.SarvamMCPError, match=words):
            save(fake, states=states)
    assert fake.states["start"]["instructions"] == "Pitch MIDM only."


def test_text_sarvam_stores_differently_is_reported():
    class Trims(FakeSarvam):
        def configure_agent(self, **kw):
            super().configure_agent(**kw)
            self.states["start"]["instructions"] = "Something else"
            return {"changed": [], "not_applied": [{"path": "p", "reason": "value_changed_by_platform"}]}
    before, after, warning = save(Trims(), states=[{"name": "start", "instructions": "New"}])
    assert before != after and "start" in warning and "value_changed_by_platform" in warning


def test_commit_returns_the_frozen_version_not_the_next_draft():
    class OnlyDraftNumber(FakeSarvam):  # says nothing about the version, and lists the draft without a flag
        def agents(self, operation, id, params=None):
            out = super().agents(operation, id, params)
            if operation == "commit":
                return {"ok": True}
            for item in out.get("versions", []):
                item.pop("is_draft", None)
            return out
    class Unflagged(FakeSarvam):  # reports the version, but lists the draft like any other version
        def agents(self, operation, id, params=None):
            out = super().agents(operation, id, params)
            for item in out.get("versions", []):
                item.pop("is_draft", None)
            return out
    assert commit(FakeSarvam(), known_version=2)[0] == 3
    assert commit(Unflagged(), known_version=2)[0] == 3
    # Only the next draft (4) looks new here: refuse rather than publish a version that is still being edited.
    with pytest.raises(sarvam_mcp.SarvamMCPError):
        commit(OnlyDraftNumber(), known_version=2)


def test_summary_only_answer_gives_details_and_never_commits():
    class SummaryOnly(FakeSarvam):
        def agents(self, operation, id, params=None):
            return super().agents(operation, id, None if operation == "get" else params)
    fake = SummaryOnly()
    details = json.loads(read(fake)["diagnostic"])
    assert details["answer"]["prompt"]["states"] == {"start": "int"} and details["sarvam_guide"] == "guide"
    with pytest.raises(sarvam_mcp.SarvamMCPError, match="nothing was committed"):
        commit(fake)
    assert len(fake.versions) == 2


def test_fetch_returns_call_start_variables_that_pass_didm_validation():
    from app.saas.agents import schema_problems
    found = sarvam_script.fetch_agent(org(), SECRET, URL, APP, FakeSarvam().http)
    assert found["name"] == "DIDM MIDM Pitch - Sarika" and found["provider_app_version"] == 2
    schema = {v["name"]: v for v in found["variable_schema"]}
    assert set(schema) == {"lead_name", "course_interest", "lead_note", "agent_name", "lead_score"}  # not disposition
    assert "default" not in schema["lead_name"] and schema["agent_name"]["default"] == "Sarika"
    assert schema["lead_score"]["type"] == "number" and schema_problems(found["variable_schema"]) == []


def test_owner_edits_commits_and_publishes_from_didm(world, monkeypatch):
    from app.db import SessionLocal
    from app.saas.models import Agent, AgentVersion, Organization
    a = world.a
    agent_id, _ = publish_agent(a, app_id=APP, schema=[])
    world.app.state.settings.sarvam_mcp_encryption_key = SECRET
    with SessionLocal() as db:
        sarvam_mcp._save(db.get(Organization, a.id), SECRET, {"access_token": "t", "expires_at": int(time.time()) + 3600})
        first = db.get(AgentVersion, db.get(Agent, agent_id).published_version_id).provider_app_version
        db.commit()
    fake = FakeSarvam()
    while max(fake.versions) < first:
        fake.versions[max(fake.versions) + 1] = copy.deepcopy(fake.draft)
    monkeypatch.setattr(sarvam_script, "_client", lambda: fake.http)
    base = f"{a.base}/agents/{agent_id}/sarvam-script"
    loaded = a.owner.get(base)
    assert loaded.status_code == 200, loaded.text
    state = loaded.json()["states"][0]
    saved = a.owner.put(base, {"intro": "Diploma ya Certification?", "states": [{**state, "instructions": "Ask first."}]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["changed"] and saved.json()["warning"] is None
    assert saved.json()["backups"][0]["states"] == [{"name": "start", "instructions": "Pitch MIDM only."}]
    expected = max(fake.versions) + 1
    done = a.owner.post(base + "/commit", {"message": "Course selection first"})
    assert done.status_code == 200, done.text
    assert done.json()["app_version"] == expected and "course_interest" in done.json()["variables_added"]
    with SessionLocal() as db:
        v = db.get(AgentVersion, db.get(Agent, agent_id).published_version_id)
        assert v.provider_app_version == expected and len(v.variable_schema) == 5
    assert a.trainee.get(base).status_code == 403
    assert a.owner.put(base, {"states": [{"name": "x", "instructions": "x"}]}).status_code == 502
    looked = a.owner.get(f"{a.base}/integrations/sarvam/agents/{APP}")
    assert looked.status_code == 200 and looked.json()["provider_app_version"] == expected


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


def test_assigned_people_edit_and_publish_only_while_the_owner_allows_it(world, monkeypatch):
    from app.db import SessionLocal
    from app.saas.models import Agent, AgentVersion, Organization
    a = world.a
    agent_id, _ = publish_agent(a, app_id=APP, schema=[])
    given = assign(a, a.owner, [agent_id], [a.user_id("trainee@alpha.in")]).json()["created"][0]["id"]
    world.app.state.settings.sarvam_mcp_encryption_key = SECRET
    with SessionLocal() as db:
        sarvam_mcp._save(db.get(Organization, a.id), SECRET, {"access_token": "t", "expires_at": int(time.time()) + 3600})
        first = db.get(AgentVersion, db.get(Agent, agent_id).published_version_id).provider_app_version
        db.commit()
    fake = FakeSarvam()
    while max(fake.versions) < first:
        fake.versions[max(fake.versions) + 1] = copy.deepcopy(fake.draft)
    monkeypatch.setattr(sarvam_script, "_client", lambda: fake.http)
    mine, admin = f"{a.base}/my/agents/{agent_id}/sarvam-script", f"{a.base}/agents/{agent_id}/sarvam-script"

    # Off by default, and only an owner or admin can turn it on.
    assert a.trainee.get(mine).status_code == 403
    assert a.trainee.get(f"{a.base}/my/agents/{agent_id}").json()["script_editable"] is False
    assert a.trainee.put(admin + "/access", {"assigned_can_edit": True}).status_code == 403
    assert a.owner.put(admin + "/access", {"assigned_can_edit": True}).status_code == 200
    assert a.owner.get(f"{a.base}/agents/{agent_id}").json()["script_shared"] is True
    assert a.trainee.get(f"{a.base}/my/agents/{agent_id}").json()["script_editable"] is True

    state = a.trainee.get(mine).json()["states"][0]
    saved = a.trainee.put(mine, {"intro": "Namaste ji", "states": [{**state, "instructions": "Ask first."}]})
    assert saved.status_code == 200 and saved.json()["intro"] == "Namaste ji", saved.text
    done = a.trainee.post(mine + "/commit", {"message": "x"})
    assert done.status_code == 200 and done.json()["app_version"] == max(fake.versions), done.text
    with SessionLocal() as db:
        assert db.get(AgentVersion, db.get(Agent, agent_id).published_version_id).provider_app_version == max(fake.versions)
        settings = db.get(Organization, a.id).settings
        assert {"sarvam_mcp", "sarvam_script_shared", "sarvam_script_backups"} <= set(settings)

    # Not for people without the agent, not through the admin routes, and gone when access ends.
    assert a.trainee2.get(mine).status_code == 404
    assert a.trainee2.put(mine, {"intro": "x"}).status_code == 404
    assert a.trainee.put(admin, {"intro": "x"}).status_code == 403
    assert a.owner.put(admin + "/access", {"assigned_can_edit": False}).status_code == 200
    assert a.trainee.put(mine, {"intro": "x"}).status_code == 403
    assert a.owner.put(admin + "/access", {"assigned_can_edit": True}).status_code == 200
    assert a.owner.post(f"{a.base}/assignments/{given}/revoke").status_code == 200
    assert a.trainee.post(mine + "/commit", {}).status_code == 404


def test_a_translation_left_behind_by_a_new_opening_line_is_reported():
    class Stale(FakeSarvam):
        def configure_agent(self, **kw):
            said = copy.deepcopy(self.draft["intro_message_config"]["multilingual_audio"])
            out = super().configure_agent(**kw)
            self.draft["intro_message_config"]["multilingual_audio"] = said
            return out

    _, after, warning = save(FakeSarvam(), intro="Good morning")
    assert warning is None and after["intro_spoken"] == {"Hindi": "hi:Good morning"}
    _, after, warning = save(Stale(), intro="Good morning")
    assert after["intro"] == "Good morning" and "Hindi" in warning and "old line" in warning
    # Editing only the instructions leaves the translation alone, which is right.
    assert save(Stale(), states=[{"name": "start", "instructions": "Ask first."}])[2] is None
