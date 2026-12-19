"""Tests for Yahoo Finance component setup and config-entry support."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.yahoofinance import (
    async_setup,
    async_setup_entry,
    build_domain_config,
    build_entry_config,
    convert_to_float,
)
from custom_components.yahoofinance.api import resolve_scan_interval
from custom_components.yahoofinance.const import (
    CONF_DECIMAL_PLACES,
    CONF_INCLUDE_OVERNIGHT_VALUES,
    CONF_SYMBOLS,
    DEFAULT_CONF_DECIMAL_PLACES,
    DEFAULT_OPTIONS,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_OPTION,
    DOMAIN,
    MANUAL_SCAN_INTERVAL,
    MINIMUM_SCAN_INTERVAL,
    SERVICE_REFRESH,
)
from custom_components.yahoofinance.coordinator import YahooFinanceRuntimeData
from custom_components.yahoofinance.dataclasses import SymbolDefinition

from . import TEST_SYMBOL

SAMPLE_CONFIG = {DOMAIN: {CONF_SYMBOLS: [TEST_SYMBOL]}}


@pytest.mark.parametrize(
    "domain_config",
    [
        {CONF_SYMBOLS: ["xyz"], CONF_SCAN_INTERVAL: "a"},
        {
            CONF_SYMBOLS: ["xyz"],
            CONF_SCAN_INTERVAL: MINIMUM_SCAN_INTERVAL + timedelta(seconds=-1),
        },
        {CONF_SYMBOLS: ["xyz"], CONF_SCAN_INTERVAL: None},
    ],
)
async def test_invalid_global_scan_interval(
    hass: HomeAssistant, domain_config, enable_custom_integrations: None
) -> None:
    """Check for invalid scan_interval in YAML."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, DOMAIN, {DOMAIN: domain_config}) is False


@pytest.mark.parametrize(
    ("domain_config", "expected_interval"),
    [
        ({CONF_SYMBOLS: ["xyz"]}, DEFAULT_SCAN_INTERVAL),
        ({CONF_SYMBOLS: [{"symbol": "xyz"}]}, DEFAULT_SCAN_INTERVAL),
        (
            {CONF_SYMBOLS: ["xyz"], CONF_SCAN_INTERVAL: 3600},
            timedelta(hours=1),
        ),
        (
            {CONF_SYMBOLS: ["xyz"], CONF_SCAN_INTERVAL: MANUAL_SCAN_INTERVAL},
            MANUAL_SCAN_INTERVAL,
        ),
        (
            {
                CONF_SYMBOLS: [{"symbol": "xyz", "scan_interval": MANUAL_SCAN_INTERVAL}],
                CONF_SCAN_INTERVAL: 3600,
            },
            MANUAL_SCAN_INTERVAL,
        ),
    ],
)
def test_build_domain_config_scan_interval(domain_config, expected_interval) -> None:
    """YAML scan intervals are resolved and applied to each symbol."""
    config = build_domain_config({DOMAIN: domain_config})
    assert config[CONF_SCAN_INTERVAL] == resolve_scan_interval(
        domain_config.get(CONF_SCAN_INTERVAL)
    )
    assert all(
        symbol.scan_interval == expected_interval for symbol in config[CONF_SYMBOLS]
    )
    assert config[CONF_DECIMAL_PLACES] == DEFAULT_CONF_DECIMAL_PLACES


def test_build_entry_config_merges_options() -> None:
    """Config-entry options are merged with the stored symbol list."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SYMBOLS: ["baba", "600519.ss"]},
        options={
            CONF_DECIMAL_PLACES: 3,
            CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_OPTION,
            "target_currency": "CNY",
        },
    )
    config = build_entry_config(entry)
    assert config[CONF_DECIMAL_PLACES] == 3
    assert config[CONF_SCAN_INTERVAL] == DEFAULT_SCAN_INTERVAL
    assert [symbol.symbol for symbol in config[CONF_SYMBOLS]] == ["BABA", "600519.SS"]
    assert all(symbol.target_currency == "CNY" for symbol in config[CONF_SYMBOLS])


@pytest.mark.parametrize(
    ("sym1", "sym2", "expected"),
    [
        (SymbolDefinition("ABC"), SymbolDefinition("ABC"), True),
        (SymbolDefinition("ABC"), SymbolDefinition("DEF"), False),
        (
            SymbolDefinition("ABC", target_currency="USD"),
            SymbolDefinition("ABC", target_currency="USD"),
            True,
        ),
        (
            SymbolDefinition("ABC", target_currency="USD"),
            SymbolDefinition("ABC", target_currency="EUR"),
            False,
        ),
        (
            SymbolDefinition("ABC", scan_interval=timedelta(seconds=20)),
            SymbolDefinition("ABC", scan_interval=timedelta(seconds=20)),
            True,
        ),
        (
            SymbolDefinition("ABC", scan_interval=timedelta(seconds=20)),
            SymbolDefinition("ABC", scan_interval=timedelta(seconds=10)),
            False,
        ),
    ],
)
def test_symbol_definition_comparison(
    sym1: SymbolDefinition, sym2: SymbolDefinition, expected: bool
) -> None:
    """Test SymbolDefinition instance comparison."""
    if expected:
        assert sym1 == sym2
        assert hash(sym1) == hash(sym2)
        assert str(sym1) == str(sym2)
    else:
        assert sym1 != sym2
        assert hash(sym1) != hash(sym2)
        assert str(sym1) != str(sym2)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (1642118400, 1642118400),
        ("1646870400", 1646870400),
        ("164687040 0", None),
    ],
)
def test_convert_to_float(value, expected) -> None:
    """Tests float conversion."""
    assert convert_to_float(value) == expected


async def test_setup_entry(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """Config entry setup creates a coordinator and forwards the sensor platform."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SYMBOLS: ["BABA", "600519.SS", "9988.HK"]},
        options=dict(DEFAULT_OPTIONS),
    )
    entry.add_to_hass(hass)

    mock_coordinator = MagicMock()
    mock_coordinator.async_config_entry_first_refresh = AsyncMock()

    with (
        patch(
            "custom_components.yahoofinance.async_create_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.yahoofinance.CrumbCoordinator.get_static_instance"
        ) as mock_get_instance,
        patch(
            "custom_components.yahoofinance.YahooSymbolUpdateCoordinator",
            return_value=mock_coordinator,
        ) as mock_ctor,
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
        ) as mock_forward,
    ):
        mock_get_instance.return_value.try_get_crumb_cookies = AsyncMock(
            return_value="crumb"
        )
        assert await async_setup_entry(hass, entry)

    assert mock_ctor.call_count == 1
    assert mock_coordinator.async_config_entry_first_refresh.await_count == 1
    assert mock_forward.called
    assert list(entry.runtime_data.coordinators) == [DEFAULT_SCAN_INTERVAL]
    assert set(mock_ctor.call_args.args[0]) == {"BABA", "600519.SS", "9988.HK"}


async def test_setup_entry_crumb_failure_raises_not_ready(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """Missing crumb/cookies makes Home Assistant retry setup."""
    from homeassistant.exceptions import ConfigEntryNotReady

    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_SYMBOLS: ["BABA"]}, options=dict(DEFAULT_OPTIONS)
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.yahoofinance.async_create_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.yahoofinance.CrumbCoordinator.get_static_instance"
        ) as mock_get_instance,
    ):
        mock_get_instance.return_value.try_get_crumb_cookies = AsyncMock(
            return_value=None
        )
        with pytest.raises(ConfigEntryNotReady):
            await async_setup_entry(hass, entry)


async def test_refresh_symbols_service(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """refresh_symbols refreshes coordinators from all loaded config entries."""
    await async_setup(hass, {})

    coordinator = MagicMock()
    coordinator.async_refresh = AsyncMock()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SYMBOLS: [TEST_SYMBOL]},
        options=dict(DEFAULT_OPTIONS),
    )
    entry.runtime_data = YahooFinanceRuntimeData(
        {DEFAULT_SCAN_INTERVAL: coordinator}, {}
    )
    entry.add_to_hass(hass)

    await hass.services.async_call(DOMAIN, SERVICE_REFRESH, {}, blocking=True)
    assert coordinator.async_refresh.await_count == 1


async def test_setup_entry_passes_overnight_option(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """The overnight option is forwarded to the coordinator."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SYMBOLS: ["BABA"]},
        options={**DEFAULT_OPTIONS, CONF_INCLUDE_OVERNIGHT_VALUES: True},
    )
    entry.add_to_hass(hass)

    mock_coordinator = MagicMock()
    mock_coordinator.async_config_entry_first_refresh = AsyncMock()

    with (
        patch(
            "custom_components.yahoofinance.async_create_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.yahoofinance.CrumbCoordinator.get_static_instance"
        ) as mock_get_instance,
        patch(
            "custom_components.yahoofinance.YahooSymbolUpdateCoordinator",
            return_value=mock_coordinator,
        ) as mock_ctor,
        patch.object(
            hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
        ),
    ):
        mock_get_instance.return_value.try_get_crumb_cookies = AsyncMock(
            return_value="crumb"
        )
        assert await async_setup_entry(hass, entry)

    assert mock_ctor.call_args.kwargs["include_overnight_values"] is True
