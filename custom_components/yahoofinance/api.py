"""Shared helpers for Yahoo Finance symbol handling and quote requests."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .const import (
    BASE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_OPTION,
    LOGGER,
    MAX_LINE_SIZE,
    SCAN_INTERVAL_OPTIONS,
    SYMBOL_DISPLAY_NAMES,
    SYMBOL_PATTERN,
    USER_AGENTS_FOR_XHR,
    XHR_REQUEST_HEADERS,
)
from .coordinator import REQUEST_TIMEOUT, CrumbCoordinator


class YahooFinanceConnectionError(Exception):
    """Raised when Yahoo Finance cannot be reached or returns unusable data."""


def parse_symbols(value: str | list[Any] | tuple[Any, ...] | None) -> list[str]:
    """Parse a UI text field or a YAML list into unique, upper-case symbols."""
    if value is None:
        return []
    if isinstance(value, str):
        raw_items: list[Any] = re.split(r"[,;\n\r\t ]+", value.strip())
    elif isinstance(value, (list, tuple)):
        raw_items = list(value)
    else:
        raw_items = [value]

    symbols: list[str] = []
    for item in raw_items:
        if isinstance(item, dict):
            item = item.get("symbol", "")
        symbol = str(item or "").strip().upper()
        if symbol and symbol not in symbols:
            symbols.append(symbol)
    return symbols


def invalid_symbols(symbols: list[str]) -> list[str]:
    """Return symbols which do not look like usable Yahoo Finance symbols."""
    return [symbol for symbol in symbols if not SYMBOL_PATTERN.fullmatch(symbol)]


def parse_display_names(value: str | None, symbols: list[str]) -> dict[str, str]:
    """Pair newline-separated display names with symbols by position."""
    if not value:
        return {}
    lines = [line.strip() for line in value.splitlines()]
    return {
        symbol: lines[index]
        for index, symbol in enumerate(symbols)
        if index < len(lines) and lines[index]
    }


def suggested_display_name(symbol: str, language: str) -> str:
    """Return a built-in friendly name for common symbols, if available."""
    names = SYMBOL_DISPLAY_NAMES.get(symbol)
    if not names:
        return ""
    if language.lower().startswith("zh"):
        return names.get("zh") or names.get("en", "")
    return names.get("en", "")


def resolve_scan_interval(value: Any) -> timedelta | str:
    """Turn a stored scan interval option into a coordinator interval."""
    if value is None:
        return DEFAULT_SCAN_INTERVAL
    if isinstance(value, timedelta):
        return value
    if isinstance(value, (int, float)):
        return timedelta(seconds=value)
    if value in SCAN_INTERVAL_OPTIONS:
        return SCAN_INTERVAL_OPTIONS[value]
    LOGGER.warning("Unknown scan interval %r, using the default", value)
    return DEFAULT_SCAN_INTERVAL


def scan_interval_to_option(value: Any) -> str:
    """Turn a YAML/stored interval into the string used by the options flow."""
    if isinstance(value, timedelta):
        for option, interval in SCAN_INTERVAL_OPTIONS.items():
            if interval == value:
                return option
        return DEFAULT_SCAN_INTERVAL_OPTION
    if value in SCAN_INTERVAL_OPTIONS:
        return value
    return DEFAULT_SCAN_INTERVAL_OPTION


async def async_fetch_quotes(
    hass: HomeAssistant, symbols: list[str]
) -> dict[str, Any] | None:
    """Fetch raw quote JSON using the same crumb/cookie flow as the coordinator.

    A dedicated short-lived session is used so a config flow validation does not
    disturb the session owned by a running config entry.
    """
    if not symbols:
        return None

    websession = async_create_clientsession(
        hass, max_field_size=MAX_LINE_SIZE, max_line_size=MAX_LINE_SIZE
    )
    crumb_coordinator = CrumbCoordinator(hass, websession)
    try:
        crumb = await crumb_coordinator.try_get_crumb_cookies()
        if not crumb:
            return None

        url = f"{BASE}{','.join(symbols)}&crumb={crumb}"
        user_agents = (crumb_coordinator.preferred_user_agent, *USER_AGENTS_FOR_XHR)
        for user_agent in user_agents:
            if not user_agent:
                continue
            headers = {**XHR_REQUEST_HEADERS, "user-agent": user_agent}
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with websession.get(
                    url, headers=headers, cookies=crumb_coordinator.cookies
                ) as response:
                    if response.status == 200:
                        return await response.json()
                    if response.status != 429:
                        LOGGER.warning(
                            "Quote request returned status %s for %s",
                            response.status,
                            symbols,
                        )
                        return None
        return None
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        LOGGER.warning("Unable to fetch quotes for %s: %s", symbols, err)
        return None
    finally:
        await websession.close()


async def async_validate_symbols(hass: HomeAssistant, symbols: list[str]) -> list[str]:
    """Return symbols Yahoo Finance did not recognise.

    Raises YahooFinanceConnectionError when Yahoo cannot be reached at all, so
    the config flow can distinguish a connectivity problem from a bad symbol.
    """
    quotes = await async_fetch_quotes(hass, symbols)
    if not quotes or "quoteResponse" not in quotes:
        raise YahooFinanceConnectionError

    quote_response = quotes["quoteResponse"]
    if quote_response.get("error"):
        raise YahooFinanceConnectionError

    results = quote_response.get("result") or []
    found = {item.get("symbol") for item in results}
    return [symbol for symbol in symbols if symbol not in found]
