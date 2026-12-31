"""The exact first line of a call, written per agent in DIDM.

Sarvam translates the opening line saved in the agent and speaks the translation ("Hello" becomes "नमस्ते").
A line saved here is sent with each call as app_overrides.initial_bot_message instead, with its {{variables}}
already filled in. It needs no Sarvam login, commit or new version.
"""
import re

EXACT_OPENINGS = "sarvam_exact_openings"  # organization settings: {agent id: text}
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
PERSON_NAMES = {"lead_name", "user_name", "trainee_name", "student_name", "customer_name", "name"}


def speakable_name(value) -> str:
    """The name, or "" when it is an email address, a phone number or has no letters."""
    text = str(value or "").strip()
    return text if "@" not in text and any(c.isalpha() for c in text) else ""


def exact_opening(org, agent_id: str) -> str:
    return str(((org.settings or {}).get(EXACT_OPENINGS) or {}).get(agent_id) or "")


def render_opening(text: str, variables: dict, defaults: dict | None = None) -> str | None:
    """The line to speak, or None to leave the agent's own opening. A missing person's name is left out of the
    sentence; any other missing value would break it, so then the agent's own opening is used."""
    values = {**(defaults or {}), **{k: v for k, v in variables.items() if str(v or "").strip()}}
    for name in set(PLACEHOLDER.findall(text)):
        value = values.get(name)
        if name in PERSON_NAMES:
            values[name] = speakable_name(value)
        elif not str(value or "").strip():
            return None
    line = PLACEHOLDER.sub(lambda m: str(values[m.group(1)]).strip(), text)
    line = re.sub(r"\s+([,.!?।])", r"\1", " ".join(line.split()))
    line = re.sub(r",(?=[,.!?।])", "", line).lstrip(" ,.!?।")
    return line[:1000] or None


def call_opening(session, agent_id: str | None, variables: dict) -> str | None:
    from .saas.models import Agent, AgentVersion, Organization
    agent = session.get(Agent, agent_id) if agent_id else None
    text = exact_opening(session.get(Organization, agent.organization_id), agent.id) if agent else ""
    if not text:
        return None
    version = session.get(AgentVersion, agent.published_version_id) if agent.published_version_id else None
    defaults = {v["name"]: v["default"] for v in (version.variable_schema if version else None) or []
                if isinstance(v, dict) and "name" in v and "default" in v}
    return render_opening(text, variables, defaults)
