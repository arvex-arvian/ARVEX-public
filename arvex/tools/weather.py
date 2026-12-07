"""Weather from Open-Meteo (no key). Read-only; the city is the only thing sent."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import aiohttp

from .base import Tier, Tool, ToolContext, ToolResult

log = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HTTP_TIMEOUT = 6.0
UNREACHABLE = "Could not reach the weather service. Tell the user plainly you can't reach the web right now."

# WMO weather codes, in words.
WEATHER_CODES = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "foggy", 48: "foggy", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
    77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers",
    85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
    99: "thunderstorms with hail",
}


@dataclass(frozen=True)
class Forecast:
    place: str  # "Melbourne, Australia"
    now: int  # degrees Celsius, rounded
    sky: str  # "partly cloudy"
    high: int
    low: int


class WeatherTool(Tool):
    name = "get_weather"
    description = (
        "Get the current weather and today's high and low for a city. Leave city out to use the "
        "user's home city. Say temperatures in words, for example 'twenty-nine degrees Celsius'. "
        "If the result says to ask which city, ask; never guess a city."
    )
    input_schema = {
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name, e.g. Paris. Optional."}},
    }
    tier = Tier.SAFE
    timeout = 8.0

    def __init__(self, default_city: str | None = None, session_factory=None) -> None:
        self.default_city = (default_city or "").strip()
        self._session_factory = session_factory or (
            lambda: aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT)))
        self._geocoded: dict[str, tuple[float, float, str]] = {}

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        city = str(args.get("city") or "").strip() or self.default_city
        if not city:
            return ToolResult("No city set. Ask the user which city.", ok=False)
        try:
            found = await self.forecast(city)
        except WeatherUnreachable:
            return ToolResult(UNREACHABLE, ok=False)
        if found is None:
            return ToolResult(f"City not found: {city[:60]}. Ask which city.", ok=False)
        return ToolResult(f"{found.place}: now {found.now} C, {found.sky}. Today high {found.high}, low {found.low}.")

    async def forecast(self, city: str) -> Forecast | None:
        """Now and today's high and low. None when the city isn't found; WeatherUnreachable when offline."""
        try:
            async with self._session_factory() as session:
                place = await self._locate(session, city)
                if place is None:
                    return None
                lat, lon, label = place
                data = await _get_json(session, FORECAST_URL, {
                    "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 1,
                    "current": "temperature_2m,weather_code",
                    "daily": "temperature_2m_max,temperature_2m_min",
                })
            current, daily = data["current"], data["daily"]
            sky = WEATHER_CODES.get(int(current["weather_code"]), "unsettled")
            return Forecast(label, round(float(current["temperature_2m"])), sky,
                            round(float(daily["temperature_2m_max"][0])), round(float(daily["temperature_2m_min"][0])))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
            # Details stay in the local log; the city is not logged.
            log.warning("Weather lookup failed (%s)", type(exc).__name__)
            raise WeatherUnreachable from None

    async def _locate(self, session, city: str) -> tuple[float, float, str] | None:
        key = city.casefold()
        if key not in self._geocoded:
            data = await _get_json(session, GEOCODE_URL, {"name": city, "count": 1, "language": "en"})
            results = data.get("results") or []
            if not results:
                return None
            hit = results[0]
            label = ", ".join(str(p) for p in (hit.get("name"), hit.get("country")) if p)
            self._geocoded[key] = (float(hit["latitude"]), float(hit["longitude"]), label or city)
        return self._geocoded[key]


async def _get_json(session, url: str, params: dict) -> dict:
    async with session.get(url, params=params) as resp:
        if resp.status != 200:
            raise aiohttp.ClientError(f"HTTP {resp.status}")
        data = await resp.json()
    if not isinstance(data, dict):
        raise ValueError("unexpected response")
    return data


class WeatherUnreachable(Exception):
    """The weather service didn't answer or answered something unusable."""
