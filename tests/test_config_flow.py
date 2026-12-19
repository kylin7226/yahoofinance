"""Tests for the Yahoo Finance UI configuration flow."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_IMPORT, SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.yahoofinance.config_flow import YahooFinanceConnectionError
from custom_components.yahoofinance.const import (
    CONF_DECIMAL_PLACES,
    CONF_INCLUDE_OVERNIGHT_VALUES,
    CONF_SCAN_INTERVAL,
    CONF_SHOW_TRENDING_ICON,
    CONF_SYMBOLS,
    CONF_TARGET_CURRENCY,
    DEFAULT_OPTIONS,
    DEFAULT_SCAN_INTERVAL_OPTION,
    DOMAIN,
)

SETUP_ENTRY = "custom_components.yahoofinance.async_setup_entry"
VALIDATE = "custom_components.yahoofinance.config_flow.async_validate_symbols"


async def _init_user_flow(hass: HomeAssistant) -> dict:
    """Start a user config flow."""
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def test_user_flow_success(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """A valid set of symbols creates a config entry."""
    result = await _init_user_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with (
        patch(VALIDATE, AsyncMock(return_value=[])),
        patch(SETUP_ENTRY, AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_SYMBOLS: "600519.SS\n9988.HK, BABA",
                "display_names": "贵州茅台\n阿里巴巴（港股）\n阿里巴巴（美股）",
                CONF_TARGET_CURRENCY: "CNY",
                CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_OPTION,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    symbols = result["data"][CONF_SYMBOLS]
    assert [item["symbol"] for item in symbols] == ["600519.SS", "9988.HK", "BABA"]
    assert [item["name"] for item in symbols] == [
        "贵州茅台",
        "阿里巴巴（港股）",
        "阿里巴巴（美股）",
    ]
    assert result["options"][CONF_TARGET_CURRENCY] == "CNY"
    assert result["options"][CONF_SCAN_INTERVAL] == DEFAULT_SCAN_INTERVAL_OPTION


async def test_user_flow_duplicate_symbols(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """Duplicate symbols are removed before validation."""
    result = await _init_user_flow(hass)
    with patch(VALIDATE, AsyncMock(return_value=[])) as mock_validate:
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SYMBOLS: "BABA, baba, BABA"}
        )
    assert mock_validate.call_args.args[1] == ["BABA"]


@pytest.mark.parametrize(
    ("symbols", "validate_result", "error", "placeholder"),
    [
        ("", [], "empty_symbols", None),
        ("BAD SYMBOL!", [], "invalid_symbol", "SYMBOL!"),
        ("BABA,XYZ", ["XYZ"], "invalid_symbol", "XYZ"),
    ],
)
async def test_user_flow_symbol_errors(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    symbols,
    validate_result,
    error,
    placeholder,
) -> None:
    """Invalid or unknown symbols stay on the form with a translated error."""
    result = await _init_user_flow(hass)
    with patch(VALIDATE, AsyncMock(return_value=validate_result)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SYMBOLS: symbols}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"]["base"] == error
    if placeholder:
        assert placeholder in result["description_placeholders"]["symbols"]


async def test_user_flow_cannot_connect(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """A Yahoo Finance outage is reported as cannot_connect."""
    result = await _init_user_flow(hass)
    with patch(VALIDATE, AsyncMock(side_effect=YahooFinanceConnectionError)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SYMBOLS: "BABA"}
        )
    assert result["errors"]["base"] == "cannot_connect"


async def test_user_flow_already_configured(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """Only one Yahoo Finance entry can be created from the UI."""
    existing = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, data={CONF_SYMBOLS: ["BABA"]})
    existing.add_to_hass(hass)

    result = await _init_user_flow(hass)
    with patch(VALIDATE, AsyncMock(return_value=[])):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SYMBOLS: "600519.SS"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_import_flow(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """Legacy YAML configuration is imported into an entry without network validation."""
    with patch(SETUP_ENTRY, AsyncMock(return_value=True)):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data={
                CONF_SYMBOLS: [
                    {
                        "symbol": "BABA",
                        CONF_TARGET_CURRENCY: None,
                        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_OPTION,
                        "no_unit": False,
                    }
                ],
                **DEFAULT_OPTIONS,
                CONF_TARGET_CURRENCY: None,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_SYMBOLS][0]["symbol"] == "BABA"


async def test_options_flow(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """The options page updates decimal places and attribute toggles."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SYMBOLS: ["BABA"]},
        options=dict(DEFAULT_OPTIONS),
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    with patch(SETUP_ENTRY, AsyncMock(return_value=True)):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_OPTION,
                CONF_TARGET_CURRENCY: "HKD",
                CONF_DECIMAL_PLACES: 3,
                CONF_SHOW_TRENDING_ICON: True,
                CONF_INCLUDE_OVERNIGHT_VALUES: True,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DECIMAL_PLACES] == 3
    assert result["data"][CONF_SHOW_TRENDING_ICON] is True
    assert result["data"][CONF_INCLUDE_OVERNIGHT_VALUES] is True
    assert result["data"][CONF_TARGET_CURRENCY] == "HKD"


async def test_reconfigure_flow(
    hass: HomeAssistant, enable_custom_integrations: None
) -> None:
    """Reconfigure replaces the tracked symbol list and reloads the entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SYMBOLS: ["BABA"]},
        options=dict(DEFAULT_OPTIONS),
        unique_id=DOMAIN,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
        data=None,
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with (
        patch(VALIDATE, AsyncMock(return_value=[])),
        patch(SETUP_ENTRY, AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_SYMBOLS: "600519.SS,9988.HK",
                CONF_TARGET_CURRENCY: "",
                CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_OPTION,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert [item["symbol"] for item in entry.data[CONF_SYMBOLS]] == [
        "600519.SS",
        "9988.HK",
    ]
