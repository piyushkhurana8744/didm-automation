"""Edit a Sarvam agent's script (intro message + state instructions) from DIDM through the Voice Agents MCP.

Flow: read the agent (`agents` get) -> write the draft (`configure_agent`, which merges objects key by key and
replaces lists whole) -> commit the draft (`agents` commit), which freezes a new immutable app version.

Sarvam documents the tool names but not every argument name, so the argument shape is read at runtime from the
tool's inputSchema (`tools/list`) instead of being hard-coded. Any rejection is passed back verbatim; Sarvam leaves
the draft unchanged when it rejects a write.
"""
import copy
import json
import time

import httpx

from .sarvam_mcp import SarvamMCPError, _load, _rpc, normalize_agent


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

    def call(self, name: str, arguments: dict):
        result, _ = _rpc(self.http, self.url, self.token, "tools/call", {"name": name, "arguments": arguments},
                         self._next(), self.sid, self.protocol)
        texts = [x.get("text", "") for x in result.get("content", []) if x.get("type") == "text"]
        if result.get("isError"):
            raise SarvamMCPError("Sarvam rejected the request: " + ("\n".join(texts).strip()[:1500] or "no reason given"))
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        joined = "\n".join(texts)
        try:
            return json.loads(joined)
        except json.JSONDecodeError:
            return {"text": joined}


# ---------- locating the script inside the agent config ----------
def _unwrap(raw):
    """(path to the config root, config dict). The agent may come as {agent: {config: {...}}} etc."""
    path, value = [], raw
    if isinstance(value, dict) and isinstance(value.get("agent"), dict):
        path, value = ["agent"], value["agent"]
    for key in ("config", "configuration", "draft"):
        if isinstance(value, dict) and isinstance(value.get(key), dict):
            return path + [key], value[key]
    return path, value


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
    root_path, config = _unwrap(raw)
    out = {"intro": None, "intro_languages": None, "states": [], "global_prompt": None, "found": {}}
    p, intro = _find(config, "intro_message_config")
    if p is not None and isinstance(intro, dict):
        audio = intro.get("audio", intro.get("text", intro.get("message")))
        key = "audio" if "audio" in intro else "text" if "text" in intro else "message" if "message" in intro else "audio"
        out["found"]["intro"] = p + [key]
        if isinstance(audio, dict):
            out["intro_languages"] = {str(k): str(v) for k, v in audio.items() if isinstance(v, (str, int, float))}
        else:
            out["intro"] = "" if audio is None else str(audio)
    agent_path, agent_config = _find(config, "agent_config")
    search_in, base = (agent_config, agent_path) if isinstance(agent_config, dict) else (config, [])
    sp, states = _find(search_in, "states")
    if sp is not None:
        out["found"]["states"] = base + sp
        items = states.items() if isinstance(states, dict) else (
            (str(s.get("name") or s.get("id") or i), s) for i, s in enumerate(states) if isinstance(s, dict))
        for name, state in items:
            if isinstance(state, dict):
                out["states"].append({"name": str(name), "instructions": str(state.get("instructions") or "")})
    if isinstance(agent_config, dict):
        for key in GLOBAL_PROMPT_KEYS:
            if isinstance(agent_config.get(key), str):
                out["global_prompt"] = agent_config[key]
                out["found"]["global_prompt"] = agent_path + [key]
                break
    out["root"] = root_path
    return out


def _nest(path, value) -> dict:
    out = value
    for p in reversed(path):
        out = {p: out}
    return out


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = _merge(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


def build_patch(raw, intro=None, intro_languages=None, states=None, global_prompt=None) -> dict:
    """A partial config (relative to the config root) that changes only what was edited."""
    script = extract_script(raw)
    _, config = _unwrap(raw)
    patch: dict = {}
    found = script["found"]
    if intro is not None or intro_languages is not None:
        if "intro" not in found:
            raise SarvamMCPError("This agent has no intro message (intro_message_config) to change.")
        value = {k: str(v) for k, v in intro_languages.items()} if intro_languages is not None else intro
        path = found["intro"]
        if isinstance(value, dict):
            # Keep languages not sent; a dict merges key by key anyway, this just makes it explicit.
            value = {**(script["intro_languages"] or {}), **value}
        patch = _merge(patch, _nest(path, value))
    if states:
        if "states" not in found:
            raise SarvamMCPError("This agent has no states to change.")
        path = found["states"]
        current = _get(config, path)
        wanted = {s["name"]: s["instructions"] for s in states}
        if isinstance(current, dict):
            unknown = set(wanted) - set(current)
            if unknown:
                raise SarvamMCPError(f"Unknown state(s): {', '.join(sorted(unknown))}. Load the script again.")
            value = {name: {"instructions": text} for name, text in wanted.items()
                     if str(current[name].get("instructions") or "") != text}
        else:
            # A list is replaced whole: send every state, changing only the instructions.
            value = copy.deepcopy(current)
            names = [str(s.get("name") or s.get("id") or i) for i, s in enumerate(value)]
            unknown = set(wanted) - set(names)
            if unknown:
                raise SarvamMCPError(f"Unknown state(s): {', '.join(sorted(unknown))}. Load the script again.")
            for item, name in zip(value, names):
                if name in wanted and isinstance(item, dict):
                    item["instructions"] = wanted[name]
        if value:
            patch = _merge(patch, _nest(path, value))
    if global_prompt is not None:
        if "global_prompt" not in found:
            raise SarvamMCPError("This agent has no global prompt to change.")
        patch = _merge(patch, _nest(found["global_prompt"], global_prompt))
    return patch


# ---------- tool argument shapes ----------
def _props(tool: dict | None) -> dict:
    schema = (tool or {}).get("inputSchema") or (tool or {}).get("input_schema") or {}
    return schema.get("properties") or {}


def _operation(props: dict, wanted: tuple[str, ...]) -> str | None:
    op = props.get("operation") or {}
    choices = op.get("enum") or [x.get("const") for x in op.get("oneOf", []) if isinstance(x, dict)] or []
    for w in wanted:
        if w in choices:
            return w
    for w in wanted:
        hit = next((c for c in choices if isinstance(c, str) and w in c), None)
        if hit:
            return hit
    return wanted[0] if "operation" in props else None


def _id_key(props: dict) -> str:
    return next((k for k in ("id", "agent_id", "app_id") if k in props), "id")


def update_args(tools: dict, app_id: str, patch: dict) -> tuple[str, dict]:
    tool = tools.get("configure_agent")
    if tool is None:
        props = _props(tools.get("agents"))
        return "agents", {"operation": _operation(props, ("update", "update_draft", "edit")) or "update",
                          "id": app_id, "params": patch}
    props = _props(tool)
    args: dict = {_id_key(props): app_id}
    op = _operation(props, ("update", "edit", "patch"))
    if op:
        args["operation"] = op
    body_key = next((k for k in ("config", "agent_config", "params", "body", "draft", "changes", "patch", "agent")
                     if k in props and k not in args), None)
    if body_key:
        args[body_key] = patch
    else:
        args.update(patch)  # typed body: config sections are top-level properties
    return "configure_agent", args


def commit_args(tools: dict, app_id: str, message: str) -> dict:
    props = _props(tools.get("agents"))
    args = {"operation": _operation(props, ("commit", "commit_draft")) or "commit", _id_key(props) or "id": app_id}
    params = props.get("params", {}).get("properties", {}) if isinstance(props.get("params"), dict) else {}
    note_key = next((k for k in ("message", "commit_message", "description", "notes") if k in params), None)
    if note_key and message:
        args["params"] = {note_key: message}
    return args


def _version_in(value) -> int | None:
    for key in ("app_version", "committed_version", "version_number", "latest_committed_version", "version"):
        path, found = _find(value, key)
        if isinstance(found, dict):
            found = found.get("version") or found.get("number")
        if isinstance(found, int) and not isinstance(found, bool) and found >= 1:
            return found
    return None


# ---------- public operations ----------
def read_script(org, secret: str, mcp_url: str, app_id: str, client=None) -> tuple[dict, dict]:
    session = MCPSession(org, secret, mcp_url, client)
    raw = session.call("agents", {"operation": "get", "id": app_id})
    return raw, {**extract_script(raw), "latest_version": normalize_agent(raw, app_id).get("provider_app_version")}


def save_script(org, secret: str, mcp_url: str, app_id: str, client=None, **changes) -> tuple[dict, dict]:
    """Returns (script before, script after)."""
    session = MCPSession(org, secret, mcp_url, client)
    raw = session.call("agents", {"operation": "get", "id": app_id})
    before = extract_script(raw)
    patch = build_patch(raw, **changes)
    if not patch:
        return before, before
    name, args = update_args(session.tools(), app_id, patch)
    session.call(name, args)
    after_raw = session.call("agents", {"operation": "get", "id": app_id})
    return before, extract_script(after_raw)


def commit_script(org, secret: str, mcp_url: str, app_id: str, message: str = "", client=None) -> int:
    session = MCPSession(org, secret, mcp_url, client)
    before = normalize_agent(session.call("agents", {"operation": "get", "id": app_id}), app_id).get("provider_app_version")
    result = session.call("agents", commit_args(session.tools(), app_id, message))
    version = _version_in(result)
    if version is None:
        version = normalize_agent(session.call("agents", {"operation": "get", "id": app_id}), app_id).get("provider_app_version")
    if not isinstance(version, int) or (isinstance(before, int) and version <= before):
        raise SarvamMCPError("Sarvam accepted the commit but did not report the new version number. Check the "
                             "version in Sarvam and set it in a new draft here.")
    return version
