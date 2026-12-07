"""The work brain's API fallbacks (#964, #975): plain drafts and web runs. Moved from workbrain.py (#1729)."""

from __future__ import annotations

from .usage import API, WORK, UsageLedger
from .workbrain_base import (
    WEB_FETCH_BETA,
    WEB_PAUSES,
    WEB_SEARCH_USD,
    ApiGenerate,
    ApiWebGenerate,
    WebLimits,
    WorkBrainUnavailable,
)


def api_generate(client, model: str, ledger: UsageLedger) -> ApiGenerate:
    """The API fallback: one call with `model`, recorded as api/work."""
    async def generate(system: str, user: str, max_tokens: int) -> tuple[str, object]:
        response = await client.beta.messages.create(
            model=model, max_tokens=max_tokens, messages=[{"role": "user", "content": user}],
            **({"system": system} if system else {}))
        await ledger.record_api_usage(model, getattr(response, "usage", None), kind=WORK)
        usage = getattr(response, "usage", None)
        return "".join(b.text for b in response.content if getattr(b, "type", "") == "text"), usage

    return generate


def web_tools(limits: WebLimits) -> list[dict]:
    """The API's server-side web tools, capped and kept to `limits.domains`. web_fetch only opens URLs already
    in the conversation, so a page can't make it open an address of its own."""
    domains = list(limits.domains)
    return [{"type": "web_search_20250305", "name": "web_search", "max_uses": limits.max_searches,
             "allowed_domains": domains},
            {"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": limits.max_fetches,
             "allowed_domains": domains, "max_content_tokens": limits.max_page_tokens}]


def api_web_generate(client, model: str, ledger: UsageLedger) -> ApiWebGenerate:
    """The API fallback for a web run, recorded as api/work with the searches' cost."""
    async def generate(system: str, user: str, max_tokens: int, limits: WebLimits) -> str:
        messages: list[dict] = [{"role": "user", "content": user}]
        text = ""
        for _ in range(WEB_PAUSES + 1):
            try:
                response = await client.beta.messages.create(
                    model=model, max_tokens=max_tokens, system=system, messages=messages,
                    tools=web_tools(limits), betas=[WEB_FETCH_BETA])
            except TypeError:  # an SDK too old for these arguments
                raise WorkBrainUnavailable("no web") from None
            except Exception as exc:
                if getattr(exc, "status_code", None) == 400:  # the model or account refuses the web tools
                    raise WorkBrainUnavailable("no web") from None
                raise
            usage = getattr(response, "usage", None)
            await ledger.record_api_usage(model, usage, kind=WORK)
            searches = getattr(getattr(usage, "server_tool_use", None), "web_search_requests", 0)
            if isinstance(searches, int) and searches > 0:
                await ledger.record(source=API, kind=WORK, model=model, cost_usd=searches * WEB_SEARCH_USD)
            content = list(getattr(response, "content", None) or [])
            text += "".join(b.text for b in content if getattr(b, "type", "") == "text")
            if getattr(response, "stop_reason", "") != "pause_turn":
                return text
            messages = [*messages, {"role": "assistant", "content": content}]
        return text

    return generate
