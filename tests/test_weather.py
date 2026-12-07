import asyncio
import datetime as dt

import aiohttp

from arvex.brain import WEB_SEARCH_TOOL, Brain
from arvex.tools import Tier, ToolContext, ToolRegistry, WeatherTool

from .fakes import FakeClient, FakeStream, tool_round, tool_use

# Recorded Open-Meteo responses (trimmed).
GEO_COLOMBO = {"results": [{"name": "Colombo", "country": "Sri Lanka", "latitude": 6.93, "longitude": 79.85}]}
GEO_PARIS = {"results": [{"name": "Paris", "country": "France", "latitude": 48.85, "longitude": 2.35}]}
FORECAST = {
    "current": {"temperature_2m": 29.4, "weather_code": 2},
    "daily": {"temperature_2m_max": [31.2], "temperature_2m_min": [24.6]},
}


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self.payload = payload

    async def __aenter__(self):
        if isinstance(self.payload, BaseException):
            raise self.payload
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        return self.payload


class FakeSession:
    """Answers by URL and records the requests. No network."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def get(self, url, params=None):
        self.requests.append((url, params))
        for fragment, (status, payload) in self.routes.items():
            if fragment in url:
                if isinstance(payload, dict) and "results" in payload and isinstance(params, dict):
                    name = params.get("name")
                    payload = {"results": [r for r in payload["results"] if r["name"] == name]}
                return FakeResponse(status, payload)
        raise AssertionError(url)


def tool_with(routes, city=None):
    session = FakeSession(routes)
    return WeatherTool(city, session_factory=lambda: session), session


async def run(tool, **args):
    return await tool.run(args, ToolContext())


def test_weather_for_home_city():
    tool, session = tool_with({"geocoding": (200, GEO_COLOMBO), "forecast": (200, FORECAST)}, city="Colombo")
    result = asyncio.run(run(tool))
    assert result.ok
    assert result.text == "Colombo, Sri Lanka: now 29 C, partly cloudy. Today high 31, low 25."
    assert tool.tier is Tier.SAFE


def test_other_city_overrides_default_and_geocode_is_cached():
    tool, session = tool_with({"geocoding": (200, GEO_PARIS), "forecast": (200, FORECAST)}, city="Colombo")
    first = asyncio.run(run(tool, city="Paris"))
    asyncio.run(run(tool, city="paris"))
    assert first.text.startswith("Paris, France")
    assert sum("geocoding" in url for url, _ in session.requests) == 1


def test_no_city_asks_instead_of_guessing():
    tool, session = tool_with({})
    result = asyncio.run(run(tool))
    assert not result.ok and "Ask the user which city" in result.text
    assert session.requests == []


def test_unknown_city():
    tool, _ = tool_with({"geocoding": (200, {})})
    result = asyncio.run(run(tool, city="Nowhereville"))
    assert not result.ok and "City not found: Nowhereville" in result.text


def test_http_error_and_timeout_and_bad_json():
    for routes in (
        {"geocoding": (503, {})},
        {"geocoding": (200, asyncio.TimeoutError())},
        {"geocoding": (200, aiohttp.ClientConnectionError())},
        {"geocoding": (200, GEO_COLOMBO), "forecast": (200, {"current": {}})},
    ):
        tool, _ = tool_with(routes, city="Colombo")
        result = asyncio.run(run(tool))
        assert not result.ok and "can't reach the web" in result.text


def test_brain_sends_search_tool_unless_off():
    registry = ToolRegistry()
    registry.register(WeatherTool("Colombo"))
    on = Brain(FakeClient([["Hi."]]), "m", tools=registry, web_search=True)
    off = Brain(FakeClient([["Hi."]]), "m", tools=registry, web_search=False)
    assert WEB_SEARCH_TOOL in on._request([])["tools"]
    assert [t["name"] for t in off._request([])["tools"]] == ["get_weather"]
    assert "tools" not in Brain(FakeClient([]), "m")._request([])


def test_brain_passes_through_search_blocks_and_pause_turn():
    server_use = type("B", (), {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {}})()
    search_result = type("B", (), {"type": "web_search_tool_result", "tool_use_id": "s1", "content": []})()
    client = FakeClient([
        FakeStream([], stop_reason="pause_turn", content=[server_use, search_result]),
        ["Three headlines, sir."],
    ])
    brain = Brain(client, "m", web_search=True)

    async def go():
        return [t async for t in brain.reply("news?", now=dt.datetime(2026, 10, 25, 9, 0))]

    assert "".join(asyncio.run(go())) == "Three headlines, sir."
    assert client.requests[1]["messages"][-1]["content"] == [server_use, search_result]
    assert brain.history[-1] == {"role": "assistant", "content": "Three headlines, sir."}


def test_brain_runs_weather_tool_and_reports_failure_to_claude():
    tool, _ = tool_with({"geocoding": (503, {})}, city="Colombo")
    registry = ToolRegistry()
    registry.register(tool)
    client = FakeClient([tool_round(tool_use("t1", "get_weather")), ["I can't reach the web right now."]])
    brain = Brain(client, "m", tools=registry)

    async def go():
        return [t async for t in brain.reply("weather?", now=dt.datetime(2026, 10, 25, 9, 0))]

    asyncio.run(go())
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "can't reach the web" in result["content"]
