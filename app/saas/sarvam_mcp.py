"""Read-only Sarvam Voice Agents MCP OAuth and metadata lookup.

OAuth state and the 24-hour access token are organization scoped and encrypted inside Organization.settings.
The implementation uses standards-level HTTP so the main application does not need to keep an OAuth coroutine
alive between the browser redirect and callback.
"""
import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken


KEY = "sarvam_mcp"


class SarvamMCPError(RuntimeError):
    pass


def _fernet(secret: str) -> Fernet:
    if not secret:
        raise SarvamMCPError("Sarvam auto-fetch is not configured. Set SARVAM_MCP_ENCRYPTION_KEY.")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def _load(org, secret: str) -> dict:
    value = (org.settings or {}).get(KEY)
    if not value:
        return {}
    try:
        return json.loads(_fernet(secret).decrypt(value.encode()).decode())
    except (InvalidToken, ValueError, json.JSONDecodeError):
        raise SarvamMCPError("The stored Sarvam connection cannot be read. Reconnect Sarvam.")


def _save(org, secret: str, value: dict) -> None:
    settings = dict(org.settings or {})
    settings[KEY] = _fernet(secret).encrypt(json.dumps(value, separators=(",", ":")).encode()).decode()
    org.settings = settings


def connection_status(org, secret: str) -> dict:
    try:
        data = _load(org, secret)
    except SarvamMCPError as exc:
        return {"configured": bool(secret), "connected": False, "detail": str(exc)}
    expiry = int(data.get("expires_at") or 0)
    return {"configured": bool(secret), "connected": bool(data.get("access_token") and expiry > time.time() + 30),
            "expires_at": expiry or None}


def _json(resp: httpx.Response, label: str) -> dict:
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if not 200 <= resp.status_code < 300:
        detail = data.get("error_description") or data.get("detail") or data.get("error") or resp.text
        raise SarvamMCPError(f"Sarvam {label} failed ({resp.status_code}): {str(detail)[:300]}")
    return data


def _metadata(client: httpx.Client, mcp_url: str) -> tuple[dict, dict]:
    parsed = urlparse(mcp_url)
    resource_url = f"{parsed.scheme}://{parsed.netloc}/.well-known/oauth-protected-resource{parsed.path}"
    resource = _json(client.get(resource_url), "OAuth discovery")
    servers = resource.get("authorization_servers") or []
    if not servers:
        raise SarvamMCPError("Sarvam OAuth discovery did not return an authorization server.")
    issuer = str(servers[0]).rstrip("/")
    auth = _json(client.get(f"{issuer}/.well-known/oauth-authorization-server"), "OAuth discovery")
    return resource, auth


LOGIN_SECONDS = 600
MAX_OPEN_LOGINS = 5


def _open_logins(data: dict) -> list[dict]:
    """Unfinished logins that have not expired, oldest first (older rows stored a single dict)."""
    pending = data.get("pending") or []
    pending = [pending] if isinstance(pending, dict) else pending
    return [p for p in pending if time.time() - int(p.get("created_at") or 0) <= LOGIN_SECONDS]


def _login_for(data: dict, state: str) -> dict | None:
    return next((p for p in _open_logins(data)
                 if state and secrets.compare_digest(state.encode(), str(p.get("state") or "").encode())), None)


def begin(org, secret: str, mcp_url: str, redirect_uri: str, client: httpx.Client | None = None) -> str:
    http = client or httpx.Client(timeout=20)
    resource, auth = _metadata(http, mcp_url)
    registration = auth.get("registration_endpoint")
    if not registration:
        raise SarvamMCPError("Sarvam OAuth does not advertise dynamic client registration.")
    existing = _load(org, secret)
    client_info = existing.get("client") or {}
    # A client is registered for exactly one redirect URI; register again when the redirect changes.
    if not client_info.get("client_id") or client_info.get("didm_redirect_uri", redirect_uri) != redirect_uri:
        client_info = _json(http.post(registration, json={
            "client_name": "DIDM Agent Registry", "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code"], "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }), "client registration")
        client_info["didm_redirect_uri"] = redirect_uri
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    scope = " ".join(resource.get("scopes_supported") or auth.get("scopes_supported") or [])
    pending = {"state": state, "verifier": verifier, "redirect_uri": redirect_uri,
               "token_endpoint": auth.get("token_endpoint"), "created_at": int(time.time()),
               "client": client_info}
    # Keep the last few unfinished logins: pressing Connect again must not void a tab that is already open.
    # A connection that still works is kept too, until the new login replaces it.
    _save(org, secret, {**existing, "client": client_info,
                        "pending": (_open_logins(existing) + [pending])[-MAX_OPEN_LOGINS:]})
    query = {"response_type": "code", "client_id": client_info["client_id"], "redirect_uri": redirect_uri,
             "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
             "resource": mcp_url}
    if scope:
        query["scope"] = scope
    return f"{auth['authorization_endpoint']}?{urlencode(query)}"


# Sarvam only registers redirect URIs on loopback (or ones it allow-lists). A hosted DIDM therefore uses a
# loopback redirect: the browser lands on a page that does not load, and the user pastes that address back.
LOOPBACK_REDIRECT = "http://127.0.0.1:8976/sarvam/callback"


def begin_any(org, secret: str, mcp_url: str, web_redirect: str, loopback_redirect: str = LOOPBACK_REDIRECT,
              client: httpx.Client | None = None) -> tuple[str, bool]:
    """(authorization URL, manual). manual=True: the user must paste the final address back into DIDM."""
    # Always try the normal redirect first, so it takes over by itself once Sarvam allow-lists DIDM.
    try:
        return begin(org, secret, mcp_url, web_redirect, client), False
    except SarvamMCPError as exc:
        if "redirect_uri" not in str(exc) and "(400)" not in str(exc):
            raise
    return begin(org, secret, mcp_url, loopback_redirect, client), True


def code_from_pasted(value: str) -> tuple[str, str]:
    """The pasted address (or just its query) -> (code, state)."""
    text = (value or "").strip()
    query = parse_qs(urlparse(text).query if "?" in text or "://" in text else text.lstrip("?"))
    if query.get("error"):
        raise SarvamMCPError("Sarvam login was not approved: " + query["error"][0])
    code, state = (query.get("code") or [""])[0], (query.get("state") or [""])[0]
    if not code or not state:
        raise SarvamMCPError("Paste the full address from the tab Sarvam opened after you approved "
                             "(it starts with http://127.0.0.1 and contains code= and state=).")
    return code, state


def callback(org, secret: str, code: str, state: str, client: httpx.Client | None = None) -> None:
    data = _load(org, secret)
    pending = _login_for(data, state)
    if pending is None:
        raise SarvamMCPError("This Sarvam login state is too old or was already used. Press Connect Sarvam, open the "
                             "login from the new link, and paste the address of that new tab within 10 minutes.")
    client_info = pending.get("client") or data.get("client") or {}
    body = {"grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
            "client_id": client_info["client_id"], "code_verifier": pending["verifier"]}
    if client_info.get("client_secret"):
        body["client_secret"] = client_info["client_secret"]
    token = _json((client or httpx.Client(timeout=20)).post(pending["token_endpoint"], data=body), "token exchange")
    expires = int(time.time()) + int(token.get("expires_in") or 86400)
    _save(org, secret, {"client": client_info, "access_token": token["access_token"], "expires_at": expires})


def org_for_state(orgs, secret: str, state: str):
    for org in orgs:
        try:
            if _login_for(_load(org, secret), state):
                return org
        except SarvamMCPError:
            continue
    return None


def _rpc(client: httpx.Client, url: str, token: str, method: str, params: dict, rpc_id: int,
         session_id: str | None = None, protocol_version: str | None = None) -> tuple[dict, str | None]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream",
               "Content-Type": "application/json"}
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    if protocol_version:
        headers["MCP-Protocol-Version"] = protocol_version
    resp = client.post(url, headers=headers, json={"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params})
    if resp.status_code == 401:
        raise SarvamMCPError("Sarvam login expired. Reconnect Sarvam.")
    if not 200 <= resp.status_code < 300:
        raise SarvamMCPError(f"Sarvam MCP failed ({resp.status_code}).")
    raw = resp.text
    if "text/event-stream" in resp.headers.get("content-type", ""):
        messages = [line[6:] for line in raw.splitlines() if line.startswith("data: ")]
        raw = messages[-1] if messages else "{}"
    payload = json.loads(raw or "{}")
    if payload.get("error"):
        raise SarvamMCPError(str(payload["error"].get("message") or "Sarvam MCP request failed."))
    return payload.get("result") or {}, resp.headers.get("mcp-session-id") or session_id


def fetch_agent(org, secret: str, mcp_url: str, app_id: str, client: httpx.Client | None = None) -> dict:
    stored = _load(org, secret)
    if not stored.get("access_token") or int(stored.get("expires_at") or 0) <= time.time() + 30:
        raise SarvamMCPError("Connect Sarvam to fetch agent details.")
    http = client or httpx.Client(timeout=30)
    init, sid = _rpc(http, mcp_url, stored["access_token"], "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "didm-agent-registry", "version": "1.0"}}, 1)
    headers = {"Authorization": f"Bearer {stored['access_token']}", "Accept": "application/json, text/event-stream",
               "Content-Type": "application/json", "MCP-Protocol-Version": init.get("protocolVersion", "2025-06-18")}
    if sid:
        headers["Mcp-Session-Id"] = sid
    http.post(mcp_url, headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
    protocol = init.get("protocolVersion", "2025-06-18")
    result, _ = _rpc(http, mcp_url, stored["access_token"], "tools/call",
                     {"name": "agents", "arguments": {"operation": "get", "id": app_id}}, 2, sid, protocol)
    content = result.get("structuredContent")
    if content is None:
        texts = [x.get("text", "") for x in result.get("content", []) if x.get("type") == "text"]
        try:
            content = json.loads("\n".join(texts))
        except json.JSONDecodeError:
            raise SarvamMCPError("Sarvam returned agent details in an unsupported format.")
    return normalize_agent(content, app_id)


def normalize_agent(value, app_id: str) -> dict:
    if isinstance(value, dict) and isinstance(value.get("agent"), dict):
        value = value["agent"]
    if not isinstance(value, dict):
        raise SarvamMCPError("Sarvam did not return this agent.")
    config = value.get("config") or value.get("configuration") or value.get("draft") or value
    variables = config.get("variables") or value.get("variables") or []
    schema = []
    if isinstance(variables, dict):
        variables = [{"name": k, **(v if isinstance(v, dict) else {"default": v})} for k, v in variables.items()]
    for item in variables if isinstance(variables, list) else []:
        if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                or not re.fullmatch(r"[a-z_][a-z0-9_]{0,63}", item["name"])):
            continue
        typ = str(item.get("type") or item.get("data_type") or "string").lower()
        typ = "enum" if typ in ("select", "choice") else typ
        if typ not in ("string", "number", "integer", "boolean", "enum"):
            typ = "string"
        row = {"name": item["name"], "type": typ, "required": bool(item.get("required", False))}
        for src, dst in (("description", "description"), ("default", "default"), ("options", "options"),
                         ("enum_values", "options")):
            if src in item:
                row[dst] = item[src]
        schema.append(row)
    version = value.get("latest_committed_version") or value.get("app_version") or value.get("version")
    if isinstance(version, dict):
        version = version.get("version") or version.get("number")
    return {"provider_app_id": app_id, "name": str(value.get("name") or config.get("name") or app_id),
            "description": str(value.get("description") or config.get("description") or ""),
            "provider_app_version": version if isinstance(version, int) else None, "variable_schema": schema}
