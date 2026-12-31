"""Read and edit a Sarvam agent's script (opening line + instructions) through the Voice Agents MCP.

Sarvam's rules, from its own tool descriptions and sarvam://playbooks/agents:
- a bare `agents get` returns only a prompt summary; the text needs params.include = ["config"]
- prompt text is changed with configure_agent.prompt_edits (exact old text -> new text), never through config
- the opening line is config.intro_message_config.audio; saving it regenerates every language's translation
- writes go to the draft; `agents commit` freezes the draft as a new version; get can read a pinned version
"""
import html
import json
import re
import time

import httpx

from .sarvam_mcp import SarvamMCPError, _load, _rpc


def _client() -> httpx.Client:  # replaced in tests
    return httpx.Client(timeout=60)

GLOBAL_PROMPT_KEYS = ("global_prompt", "system_prompt", "instructions", "prompt")


class MCPSession:
    def __init__(self, org, secret: str, mcp_url: str, client: httpx.Client | None = None):
        stored = _load(org, secret)
        if not stored.get("access_token") or int(stored.get("expires_at") or 0) <= time.time() + 30:
            raise SarvamMCPError("Sarvam is not connected (or the daily login expired). "
                                 "Go to Agents → Connect Sarvam, then try again.")
        self.url, self.token = mcp_url, stored["access_token"]
        self.http = client or _client()
        init, self.sid = _rpc(self.http, self.url, self.token, "initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "didm-agent-script", "version": "1.0"}}, 1)
        self.protocol = init.get("protocolVersion", "2025-06-18")
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json, text/event-stream",
                   "Content-Type": "application/json", "MCP-Protocol-Version": self.protocol}
        if self.sid:
            headers["Mcp-Session-Id"] = self.sid
        self.http.post(self.url, headers=headers,
                       json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        self._id, self._tools = 1, None

    def _next(self) -> int:
        self._id += 1
        return self._id

    def tools(self) -> dict:
        if self._tools is None:
            result, _ = _rpc(self.http, self.url, self.token, "tools/list", {}, self._next(), self.sid, self.protocol)
            self._tools = {t.get("name"): t for t in result.get("tools", []) if isinstance(t, dict)}
        return self._tools

    def call_all(self, name: str, arguments: dict) -> list:
        """Every form the answer came in (structured, then text), with JSON held inside strings decoded."""
        result, _ = _rpc(self.http, self.url, self.token, "tools/call", {"name": name, "arguments": arguments},
                         self._next(), self.sid, self.protocol)
        texts = []
        for item in result.get("content") or []:
            if item.get("type") == "text":
                texts.append(item.get("text") or "")
            elif item.get("type") == "resource":
                texts.append((item.get("resource") or {}).get("text") or "")
        if result.get("isError"):
            raise SarvamMCPError("Sarvam rejected the request: " + ("\n".join(texts).strip()[:1500] or "no reason given"))
        out = []
        if result.get("structuredContent") is not None:
            out.append(decode(result["structuredContent"]))
        for text in ["\n".join(texts), *(texts if len(texts) > 1 else [])]:
            value = decode(text)
            if text.strip():
                out.append({"text": value} if isinstance(value, str) else value)
        return out or [{}]

    def call(self, name: str, arguments: dict):
        return self.call_all(name, arguments)[0]


def decode(value):
    """MCP servers often return JSON as a string, sometimes inside {"result": "..."}; open it at every level."""
    if isinstance(value, str):
        text = value.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
        text = fenced.group(1) if fenced else text
        if text[:1] in "{[" and text[-1:] in "}]":
            try:
                parsed = json.loads(text)
            except ValueError:
                return value
            return decode(parsed) if isinstance(parsed, (dict, list)) else value
        return value
    if isinstance(value, dict):
        return {k: decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value


# ---------- locating the script inside the agent config ----------
def _unwrap(raw):
    """(path to the config root, config dict): the object that directly holds llm_config / intro_message_config.
    A draft is preferred over a committed copy, because the draft is what gets edited."""
    starts = []
    draft_path, draft = _find(raw, "draft")
    if isinstance(draft, dict):
        starts.append((draft_path, draft))
    starts.append(([], raw))
    for path, node in starts:
        for key in ("llm_config", "intro_message_config"):
            found, _ = _find(node, key)
            if found is not None:
                parent = found[:-1]
                return path + parent, _get(node, parent)
    return [], raw if isinstance(raw, dict) else {}


def _find(node, key: str, path=()):
    """First (path, value) where a dict has `key` (breadth first, so the shallowest match wins)."""
    queue = [(tuple(path), node)]
    while queue:
        here, value = queue.pop(0)
        if isinstance(value, dict):
            if key in value:
                return list(here) + [key], value[key]
            queue += [(here + (k,), v) for k, v in value.items() if isinstance(v, (dict, list))]
        elif isinstance(value, list):
            queue += [(here + (i,), v) for i, v in enumerate(value) if isinstance(v, (dict, list))]
    return None, None


def _get(node, path):
    for p in path:
        node = node[p]
    return node


def extract_script(raw) -> dict:
    """What the editor shows. has_instructions is False when only a summary came back."""
    _, config = _unwrap(raw)
    out = {"intro": None, "intro_spoken": {}, "states": [], "global_prompt": None}
    _, intro = _find(config, "intro_message_config")
    if isinstance(intro, dict) and isinstance(intro.get("audio"), (str, type(None))) and "audio" in intro:
        out["intro"] = intro["audio"] or ""
        for key, value in intro.items():  # per-language text Sarvam generates from the opening line
            if key.startswith("multilingual_audio") and isinstance(value, dict):
                for lang, text in value.items():
                    if isinstance(text, str) and 0 < len(text) <= 3000 and not text.startswith("http"):
                        out["intro_spoken"].setdefault(str(lang), text)
    _, agent_config = _find(config, "agent_config")
    if isinstance(agent_config, dict):
        states = agent_config.get("states")
        for name, state in (states.items() if isinstance(states, dict) else ()):
            if isinstance(state, dict) and isinstance(state.get("instructions", ""), (str, type(None))):
                out["states"].append({"name": str(name), "instructions": state.get("instructions") or ""})
        if isinstance(agent_config.get("global_prompt"), str) and agent_config["global_prompt"]:
            out["global_prompt"] = agent_config["global_prompt"]
    return out


def has_instructions(script: dict) -> bool:
    return bool(script["states"] or script["global_prompt"])


def sarvam_variables(raw) -> list[dict]:
    """The agent's call-start inputs as a DIDM variable schema. Values Sarvam fills after the call are left out.
    Sarvam's test values (a lead_name of "Manan") are not copied as defaults: DIDM would send them on real calls.
    agent_name is the exception, so the agent keeps its own name instead of the DIDM registration's name."""
    _, agent_config = _find(_unwrap(raw)[1], "agent_config")
    variables = (agent_config or {}).get("agent_variables") if isinstance(agent_config, dict) else None
    out = []
    for name, item in (variables.items() if isinstance(variables, dict) else ()):
        if not isinstance(item, dict) or item.get("update_post_interaction") or not re.fullmatch(r"[a-z_][a-z0-9_]{0,63}", name):
            continue
        kind = {"integer": "integer", "float": "number", "boolean": "boolean", "enum": "enum"}.get(item.get("type"), "string")
        options = list(dict.fromkeys(x for x in item.get("one_of") or [] if isinstance(x, str) and 0 < len(x) <= 200))[:50]
        row = {"name": name, "type": "string" if kind == "enum" and not options else kind, "required": False}
        if row["type"] == "enum":
            row["options"] = options
        if item.get("description"):
            row["description"] = str(item["description"])[:500]
        if name == "agent_name" and row["type"] == "string" and item.get("value"):
            row["default"] = str(item["value"])[:200]
        out.append(row)
    return out[:50]


def _number(item) -> int | None:
    if isinstance(item, dict):
        if (item.get("is_draft") or item.get("is_committed") is False or item.get("committed") is False
                or "draft" in (item.get("status"), item.get("state"))):
            return None
        item = next((item[k] for k in ("app_version", "version", "version_number") if k in item), None)
    return item if isinstance(item, int) and not isinstance(item, bool) and item >= 1 else None


def committed_versions(raw) -> set[int]:
    _, node = _find(raw, "versions")
    if isinstance(node, dict):
        node = next((v for v in node.values() if isinstance(v, list)), [])
    return {n for n in map(_number, node if isinstance(node, list) else []) if n}


def _same(a, b) -> bool:
    """Equal apart from what Sarvam normalises when it stores text (spacing, HTML entities, backslash escapes)."""
    def norm(x):
        return " ".join(re.sub(r"\\(?=\W)", "", html.unescape(x or "")).split())
    return norm(a) == norm(b)


# ---------- reading the agent ----------
def _read(session: MCPSession, app_id: str, include: list[str], version: int | None = None):
    params: dict = {"include": include}
    if version is not None:
        params["app_version"] = version
    answers = session.call_all("agents", {"operation": "get", "id": app_id, "params": params})
    return next((a for a in answers if has_instructions(extract_script(a))), answers[0])


def _prompt_shas(session: MCPSession, app_id: str) -> dict:
    """{state name: sha, "": global sha}: Sarvam's fingerprint of each prompt, to notice edits made elsewhere."""
    _, prompt = _find(session.call("agents", {"operation": "get", "id": app_id}), "prompt")
    prompt = prompt if isinstance(prompt, dict) else {}
    states = prompt.get("state_prompt_sha")
    return {**(states if isinstance(states, dict) else {}), "": prompt.get("global_prompt_sha")}


def _script(session: MCPSession, app_id: str) -> tuple[dict, dict]:
    raw = _read(session, app_id, ["config"])
    script = extract_script(raw)
    if has_instructions(script):
        shas = _prompt_shas(session, app_id)
        for state in script["states"]:
            state["sha"] = shas.get(state["name"])
        script["global_sha"] = shas.get("")
    return raw, script


def _shape(value, depth: int = 0):
    """Field names and types only, never the values: safe to show and share."""
    if isinstance(value, dict):
        return {str(k): _shape(v, depth + 1) for k, v in list(value.items())[:40]} if depth < 6 else "object"
    if isinstance(value, list):
        return [_shape(value[0], depth + 1), f"{len(value)} items"] if value and depth < 6 else f"list({len(value)})"
    if isinstance(value, str):
        # Not JSON (YAML, Markdown...): the field names at the start of its lines still tell the format.
        names = re.findall(r"(?m)^[ \t]*(?:- )?[\"*]*([a-z][a-z0-9_]{1,40})[\"*]*[ \t]*[:=]", value) if len(value) > 200 else []
        return f"text({len(value)})" + (f" fields: {', '.join(dict.fromkeys(names[:80]))}" if names else "")
    return type(value).__name__


def _diagnostic(session: MCPSession, raw) -> str:
    tools = session.tools()
    info = {"answer": _shape(raw), "tools": {}}
    for name in ("agents", "configure_agent"):
        tool = tools.get(name)
        info["tools"][name] = None if tool is None else {
            "description": str(tool.get("description") or "")[:3000],
            "arguments": tool.get("inputSchema") or tool.get("input_schema")}
    try:
        guide, _ = _rpc(session.http, session.url, session.token, "resources/read",
                        {"uri": "sarvam://playbooks/agents"}, session._next(), session.sid, session.protocol)
        info["sarvam_guide"] = "\n".join(str(x.get("text") or "") for x in guide.get("contents") or [])[:15_000]
    except (SarvamMCPError, httpx.HTTPError, ValueError) as exc:
        info["sarvam_guide"] = f"not available: {exc}"
    # Each part is capped on its own, so a long tool schema cannot push the guide out.
    info["tools"] = {k: json.dumps(v, ensure_ascii=False)[:12_000] for k, v in info["tools"].items()}
    return json.dumps(info, ensure_ascii=False, indent=1)


# ---------- public operations ----------
def fetch_agent(org, secret: str, mcp_url: str, app_id: str, client=None) -> dict:
    """Name, version and call-start variables, to register the agent in DIDM."""
    raw = _read(MCPSession(org, secret, mcp_url, client), app_id, ["config", "versions"])
    _, config = _unwrap(raw)
    if not has_instructions(extract_script(raw)):
        raise SarvamMCPError("Sarvam did not return this agent's configuration.")
    outer = raw if isinstance(raw, dict) else {}

    def text(*keys):
        return next((str(d[k]) for d in (outer, config) for k in keys if isinstance(d.get(k), str) and d[k]), "")
    return {"provider_app_id": app_id, "name": text("name", "app_name") or app_id, "description": text("description"),
            "provider_app_version": max(committed_versions(raw), default=None), "variable_schema": sarvam_variables(raw)}


def read_script(org, secret: str, mcp_url: str, app_id: str, client=None) -> dict:
    session = MCPSession(org, secret, mcp_url, client)
    raw, script = _script(session, app_id)
    if not has_instructions(script):
        script["diagnostic"] = _diagnostic(session, raw)
    return script


def save_script(org, secret: str, mcp_url: str, app_id: str, intro: str | None = None, states=None,
                global_prompt: str | None = None, global_sha: str | None = None, client=None) -> tuple[dict, dict, str | None]:
    """Writes only what changed to the Sarvam draft. Returns (script before, script after, warning)."""
    session = MCPSession(org, secret, mcp_url, client)
    _, before = _script(session, app_id)
    if not has_instructions(before):
        raise SarvamMCPError("The script could not be read from Sarvam, so nothing was saved.")
    current = {s["name"]: s for s in before["states"]}
    edits = []  # (scope, old text, new text, sha the editor loaded, sha now)
    for s in states or []:
        if s["name"] not in current:
            raise SarvamMCPError(f"Unknown state: {s['name']}. Reload from Sarvam.")
        now = current[s["name"]]
        # The scope is refused in single-state workspaces and required when there are several states.
        scope = f"state:{s['name']}" if len(current) > 1 else None
        edits.append((scope, now["instructions"], s["instructions"], s.get("sha"), now.get("sha")))
    if global_prompt is not None and before["global_prompt"] is not None:
        edits.append(("global", before["global_prompt"], global_prompt, global_sha, before.get("global_sha")))
    edits = [e for e in edits if e[1] != e[2]]
    for _, _, new, loaded, now in edits:
        if not new.strip():
            raise SarvamMCPError("The instructions cannot be empty.")
        if loaded and now and loaded != now:
            raise SarvamMCPError("These instructions were changed at Sarvam after you opened them, so nothing was saved. "
                                 "Copy your text, press Reload from Sarvam, and add it again.")
    calls = []
    for scope, old, new, _, sha in edits:
        args = {"agent_id": app_id}
        if old.strip():
            args["prompt_edits"] = [{"old_text": old, "new_text": new}]
        else:
            args["prompt_append"] = new
        if scope:
            args["prompt_scope"] = scope
        if sha:
            args["expected_prompt_sha"] = sha
        calls.append(args)
    if intro is not None and intro != before["intro"]:
        if not intro.strip():
            raise SarvamMCPError("The opening line cannot be empty.")
        if not calls:
            calls.append({"agent_id": app_id})
        calls[0]["config"] = {"intro_message_config": {"audio": intro}}
    if not calls:
        return before, before, None
    notes = []
    for i, args in enumerate(calls):
        try:
            result = session.call("configure_agent", args)
        except SarvamMCPError as exc:
            if i == 0:
                raise
            notes.append(f"Part of the script was not saved: {exc}")
            break
        _, skipped = _find(result, "not_applied")
        for item in skipped if isinstance(skipped, list) else []:
            notes.append(json.dumps(item, ensure_ascii=False) if isinstance(item, dict) else str(item))
    # Compare what Sarvam stored with what was asked for, instead of trusting an "ok".
    _, after = _script(session, app_id)
    stored = {s["name"]: s["instructions"] for s in after["states"]}
    wrong = [s["name"] for s in states or [] if not _same(stored.get(s["name"]), s["instructions"])]
    if intro is not None and not _same(after["intro"], intro):
        wrong.append("opening line")
    if global_prompt is not None and before["global_prompt"] is not None and not _same(after["global_prompt"], global_prompt):
        wrong.append("global prompt")
    if not wrong:
        # Calls speak the translation, not this text: one that did not change would still say the old greeting.
        old = [lang for lang, said in after["intro_spoken"].items()
               if after["intro"] != before["intro"] and before["intro_spoken"].get(lang) == said
               and not _same(said, after["intro"])]
        return before, after, (f"The opening line was saved, but Sarvam did not change what it says in: {', '.join(old)}. "
                               "Calls in these languages would still say the old line. Check the spoken text under "
                               "the opening line before you commit.") if old else None
    return before, after, (f"Sarvam did not store this as you wrote it: {', '.join(wrong)}. Check the text below before "
                           "committing. " + " ".join(notes)).strip()[:1500]


def commit_script(org, secret: str, mcp_url: str, app_id: str, message: str = "", known_version: int | None = None,
                  client=None) -> tuple[int, list[dict]]:
    """Freezes the draft. Returns (new version number, its call-start variables)."""
    session = MCPSession(org, secret, mcp_url, client)
    raw = _read(session, app_id, ["config", "versions"])
    draft, earlier = extract_script(raw), committed_versions(raw)
    if not has_instructions(draft):
        raise SarvamMCPError("The script could not be read from Sarvam, so nothing was committed.")
    result = session.call("agents", {"operation": "commit", "id": app_id, "params": {
        "app_version_description": message or "Script changed from DIDM"}})
    # After a commit the draft gets the next number, so the committed version is the smallest new one.
    candidates = {_number(_find(result, k)[1]) for k in ("app_version", "committed_version", "version")}
    candidates |= committed_versions(session.call("agents", {"operation": "get", "id": app_id,
                                                             "params": {"include": ["versions"]}})) - earlier
    candidates = {n for n in candidates if n and n > (known_version or 0)}
    if not candidates:
        raise SarvamMCPError("Sarvam accepted the commit but did not report the new version number. Check the "
                             "version in Sarvam and set it in a new draft here.")
    version = min(candidates)
    frozen = _read(session, app_id, ["config"], version)
    if any(extract_script(frozen)[k] != draft[k] for k in ("intro", "states", "global_prompt")):
        raise SarvamMCPError(f"Sarvam committed version {version}, but its script is not the one shown here. DIDM still "
                             "uses the old version. Check version numbers in Sarvam before publishing.")
    return version, sarvam_variables(frozen)
