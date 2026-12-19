"""The Yahoo Finance integration.

https://github.com/kylin7226/yahoofinance
"""

import contextlib
from datetime import timedelta
from typing import Any

import homeassistant.helpers.config_validation as cv
import probatio
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.const import CONF_NAME, CONF_SCAN_INTERVAL, SERVICE_RELOAD
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.reload import async_integration_yaml_config
from homeassistant.helpers.typing import ConfigType

from .api import resolve_scan_interval, scan_interval_to_option
from .const import (
    CONF_DECIMAL_PLACES,
    CONF_INCLUDE_DIVIDEND_VALUES,
    CONF_INCLUDE_FIFTY_DAY_VALUES,
    CONF_INCLUDE_FIFTY_TWO_WEEK_VALUES,
    CONF_INCLUDE_OVERNIGHT_VALUES,
    CONF_INCLUDE_POST_VALUES,
    CONF_INCLUDE_PRE_VALUES,
    CONF_INCLUDE_TWO_HUNDRED_DAY_VALUES,
    CONF_NO_UNIT,
    CONF_SHOW_CURRENCY_SYMBOL_AS_UNIT,
    CONF_SHOW_OFF_MARKET_VALUES,
    CONF_SHOW_TRENDING_ICON,
    CONF_SYMBOL,
    CONF_SYMBOLS,
    CONF_TARGET_CURRENCY,
    DEFAULT_CONF_DECIMAL_PLACES,
    DEFAULT_CONF_INCLUDE_DIVIDEND_VALUES,
    DEFAULT_CONF_INCLUDE_FIFTY_DAY_VALUES,
    DEFAULT_CONF_INCLUDE_FIFTY_TWO_WEEK_VALUES,
    DEFAULT_CONF_INCLUDE_OVERNIGHT_VALUES,
    DEFAULT_CONF_INCLUDE_POST_VALUES,
    DEFAULT_CONF_INCLUDE_PRE_VALUES,
    DEFAULT_CONF_INCLUDE_TWO_HUNDRED_DAY_VALUES,
    DEFAULT_CONF_NO_UNIT,
    DEFAULT_CONF_SHOW_CURRENCY_SYMBOL_AS_UNIT,
    DEFAULT_CONF_SHOW_OFF_MARKET_VALUES,
    DEFAULT_CONF_SHOW_TRENDING_ICON,
    DEFAULT_OPTIONS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    MANUAL_SCAN_INTERVAL,
    MAX_LINE_SIZE,
    MINIMUM_SCAN_INTERVAL,
    PLATFORMS,
    SERVICE_REFRESH,
)
from .coordinator import (
    CrumbCoordinator,
    YahooFinanceConfigEntry,
    YahooFinanceRuntimeData,
    YahooSymbolUpdateCoordinator,
)
from .dataclasses import SymbolDefinition

BASIC_SYMBOL_SCHEMA = probatio.All(cv.string, probatio.Upper)


def minimum_scan_interval(value: timedelta) -> timedelta:
    """Validate scan_interval is the minimum value."""
    if value < MINIMUM_SCAN_INTERVAL:
        raise probatio.Invalid(
            f"Scan interval should be at least {MINIMUM_SCAN_INTERVAL.total_seconds()} seconds"
        )
    return value


MANUAL_SCAN_INTERVAL_SCHEMA = probatio.All(probatio.Lower, MANUAL_SCAN_INTERVAL)
CUSTOM_SCAN_INTERVAL_SCHEMA = probatio.All(cv.time_period, minimum_scan_interval)
SCAN_INTERVAL_SCHEMA = probatio.Any(
    MANUAL_SCAN_INTERVAL_SCHEMA, CUSTOM_SCAN_INTERVAL_SCHEMA
)

COMPLEX_SYMBOL_SCHEMA = probatio.All(
    dict,
    probatio.Schema(
        {
            probatio.Required("symbol"): BASIC_SYMBOL_SCHEMA,
            probatio.Optional(CONF_NAME): cv.string,
            probatio.Optional(CONF_TARGET_CURRENCY): BASIC_SYMBOL_SCHEMA,
            probatio.Optional(CONF_SCAN_INTERVAL): SCAN_INTERVAL_SCHEMA,
            probatio.Optional(CONF_NO_UNIT, default=DEFAULT_CONF_NO_UNIT): cv.boolean,
        }
    ),
)

# Legacy YAML schema; configuration.yaml is imported into a config entry.
CONFIG_SCHEMA = probatio.Schema(
    {
        DOMAIN: probatio.Schema(
            {
                probatio.Required(CONF_SYMBOLS): probatio.All(
                    probatio.EnsureList(),
                    [probatio.Any(BASIC_SYMBOL_SCHEMA, COMPLEX_SYMBOL_SCHEMA)],
                ),
                probatio.Optional(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                ): SCAN_INTERVAL_SCHEMA,
                probatio.Optional(CONF_TARGET_CURRENCY): probatio.All(
                    cv.string, probatio.Upper
                ),
                probatio.Optional(
                    CONF_SHOW_TRENDING_ICON, default=DEFAULT_CONF_SHOW_TRENDING_ICON
                ): cv.boolean,
                probatio.Optional(
                    CONF_SHOW_CURRENCY_SYMBOL_AS_UNIT,
                    default=DEFAULT_CONF_SHOW_CURRENCY_SYMBOL_AS_UNIT,
                ): cv.boolean,
                probatio.Optional(
                    CONF_DECIMAL_PLACES, default=DEFAULT_CONF_DECIMAL_PLACES
                ): probatio.Coerce(int),
                probatio.Optional(
                    CONF_INCLUDE_FIFTY_DAY_VALUES,
                    default=DEFAULT_CONF_INCLUDE_FIFTY_DAY_VALUES,
                ): cv.boolean,
                probatio.Optional(
                    CONF_INCLUDE_OVERNIGHT_VALUES,
                    default=DEFAULT_CONF_INCLUDE_OVERNIGHT_VALUES,
                ): cv.boolean,
                probatio.Optional(
                    CONF_INCLUDE_POST_VALUES, default=DEFAULT_CONF_INCLUDE_POST_VALUES
                ): cv.boolean,
                probatio.Optional(
                    CONF_INCLUDE_PRE_VALUES, default=DEFAULT_CONF_INCLUDE_PRE_VALUES
                ): cv.boolean,
                probatio.Optional(
                    CONF_INCLUDE_TWO_HUNDRED_DAY_VALUES,
                    default=DEFAULT_CONF_INCLUDE_TWO_HUNDRED_DAY_VALUES,
                ): cv.boolean,
                probatio.Optional(
                    CONF_INCLUDE_FIFTY_TWO_WEEK_VALUES,
                    default=DEFAULT_CONF_INCLUDE_FIFTY_TWO_WEEK_VALUES,
                ): cv.boolean,
                probatio.Optional(
                    CONF_INCLUDE_DIVIDEND_VALUES,
                    default=DEFAULT_CONF_INCLUDE_DIVIDEND_VALUES,
                ): cv.boolean,
                probatio.Optional(
                    CONF_SHOW_OFF_MARKET_VALUES,
                    default=DEFAULT_CONF_SHOW_OFF_MARKET_VALUES,
                ): cv.boolean,
            }
        )
    },
    # The complete HA configuration is passed down to `async_setup`, allow extra keys.
    extra=probatio.ALLOW_EXTRA,
)


def normalize_input_symbols(defined_symbols: list) -> list[SymbolDefinition]:
    """Normalize input and remove duplicates."""
    symbols: set[str] = set()
    symbol_definitions: list[SymbolDefinition] = []

    for value in defined_symbols:
        if isinstance(value, str):
            symbol = value.strip().upper()
            target_currency = None
            scan_interval = None
            no_unit = DEFAULT_CONF_NO_UNIT
            display_name = None
        else:
            symbol = str(value.get(CONF_SYMBOL, "")).strip().upper()
            target_currency = value.get(CONF_TARGET_CURRENCY)
            scan_interval = value.get(CONF_SCAN_INTERVAL)
            no_unit = value.get(CONF_NO_UNIT, DEFAULT_CONF_NO_UNIT)
            display_name = value.get(CONF_NAME)

        if not symbol or symbol in symbols:
            continue
        symbols.add(symbol)
        symbol_definitions.append(
            SymbolDefinition(
                symbol,
                target_currency=target_currency,
                scan_interval=scan_interval,
                no_unit=no_unit,
                name=display_name,
            )
        )

    return symbol_definitions


def build_domain_config(config: ConfigType) -> dict[str, Any]:
    """Build a sensor-ready config from a validated YAML domain config."""
    domain_config = dict(config.get(DOMAIN, {}))
    symbol_definitions = normalize_input_symbols(domain_config.get(CONF_SYMBOLS, []))
    global_scan_interval = resolve_scan_interval(domain_config.get(CONF_SCAN_INTERVAL))

    for symbol in symbol_definitions:
        symbol.scan_interval = resolve_scan_interval(symbol.scan_interval or global_scan_interval)

    domain_config[CONF_SYMBOLS] = symbol_definitions
    domain_config[CONF_SCAN_INTERVAL] = global_scan_interval
    for key, default in DEFAULT_OPTIONS.items():
        domain_config.setdefault(key, default)
    domain_config[CONF_SCAN_INTERVAL] = global_scan_interval
    return domain_config


def build_entry_config(entry: YahooFinanceConfigEntry) -> dict[str, Any]:
    """Build a sensor-ready config from a config entry's data and options."""
    options = {**DEFAULT_OPTIONS, **entry.options}
    symbol_definitions = normalize_input_symbols(entry.data.get(CONF_SYMBOLS, []))
    global_currency = options.get(CONF_TARGET_CURRENCY)
    global_interval = resolve_scan_interval(options.get(CONF_SCAN_INTERVAL))

    for symbol in symbol_definitions:
        if symbol.target_currency is None:
            symbol.target_currency = global_currency
        if symbol.scan_interval is None:
            symbol.scan_interval = global_interval
        else:
            symbol.scan_interval = resolve_scan_interval(symbol.scan_interval)

    config = dict(options)
    config[CONF_SCAN_INTERVAL] = global_interval
    config[CONF_SYMBOLS] = symbol_definitions
    return config


def _async_register_services(hass: HomeAssistant) -> None:
    """Register the integration's actions once."""

    async def handle_refresh_symbols(_call: ServiceCall) -> None:
        """Refresh all symbols."""
        LOGGER.info("Processing refresh_symbols")
        for entry in hass.config_entries.async_entries(DOMAIN):
            runtime = getattr(entry, "runtime_data", None)
            if runtime is None:
                continue
            for coordinator in runtime.coordinators.values():
                await coordinator.async_refresh()

    async def handle_reload(_call: ServiceCall) -> None:
        """Reload all config entries."""
        reload_config = None
        with contextlib.suppress(HomeAssistantError):
            reload_config = await async_integration_yaml_config(hass, DOMAIN)
        if reload_config is not None and DOMAIN in reload_config:
            # Re-import changed YAML; the import flow aborts when unchanged.
            hass.async_create_task(
                hass.config_entries.flow.async_init(
                    DOMAIN,
                    context={"source": SOURCE_IMPORT},
                    data=_yaml_to_import_data(reload_config),
                )
            )
        for entry in list(hass.config_entries.async_entries(DOMAIN)):
            await hass.config_entries.async_reload(entry.entry_id)

    if not hass.services.has_service(DOMAIN, SERVICE_REFRESH):
        hass.services.async_register(DOMAIN, SERVICE_REFRESH, handle_refresh_symbols)
    if not hass.services.has_service(DOMAIN, SERVICE_RELOAD):
        hass.services.async_register(DOMAIN, SERVICE_RELOAD, handle_reload)


def _yaml_to_import_data(config: ConfigType) -> dict[str, Any]:
    """Convert validated YAML into JSON-serialisable config-entry data."""
    domain_config = build_domain_config(config)
    data: dict[str, Any] = {
        CONF_SYMBOLS: [
            {
                CONF_SYMBOL: symbol.symbol,
                CONF_NAME: symbol.name,
                CONF_TARGET_CURRENCY: symbol.target_currency,
                CONF_SCAN_INTERVAL: scan_interval_to_option(symbol.scan_interval),
                CONF_NO_UNIT: symbol.no_unit,
            }
            for symbol in domain_config[CONF_SYMBOLS]
        ],
        CONF_TARGET_CURRENCY: domain_config.get(CONF_TARGET_CURRENCY),
    }
    for key in DEFAULT_OPTIONS:
        if key == CONF_SCAN_INTERVAL:
            data[key] = scan_interval_to_option(domain_config[CONF_SCAN_INTERVAL])
        else:
            data[key] = domain_config.get(key, DEFAULT_OPTIONS[key])
    return data


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the component and import legacy YAML configuration."""
    _async_register_services(hass)

    if DOMAIN not in config:
        return True

    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data=_yaml_to_import_data(config),
        )
    )
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: YahooFinanceConfigEntry
) -> bool:
    """Set up Yahoo Finance from a config entry."""
    config = build_entry_config(entry)
    symbols_by_interval: dict[timedelta | str, list[str]] = {}

    for symbol in config[CONF_SYMBOLS]:
        symbols_by_interval.setdefault(symbol.scan_interval, []).append(symbol.symbol)

    websession = async_create_clientsession(
        hass, max_field_size=MAX_LINE_SIZE, max_line_size=MAX_LINE_SIZE
    )
    crumb_coordinator = CrumbCoordinator.get_static_instance(hass, websession)
    crumb = await crumb_coordinator.try_get_crumb_cookies()
    if crumb is None:
        raise ConfigEntryNotReady("Unable to obtain Yahoo Finance crumb/cookies")

    coordinators: dict[timedelta | str, YahooSymbolUpdateCoordinator] = {}
    for interval, symbols in symbols_by_interval.items():
        LOGGER.info(
            "Creating coordinator with scan interval %s for symbols %s",
            interval,
            symbols,
        )
        coordinator = YahooSymbolUpdateCoordinator(
            symbols,
            hass,
            interval,
            crumb_coordinator,
            websession,
            config_entry=entry,
            include_overnight_values=config.get(
                CONF_INCLUDE_OVERNIGHT_VALUES, DEFAULT_CONF_INCLUDE_OVERNIGHT_VALUES
            ),
        )
        await coordinator.async_config_entry_first_refresh()
        coordinators[interval] = coordinator

    entry.runtime_data = YahooFinanceRuntimeData(coordinators, config)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: YahooFinanceConfigEntry
) -> bool:
    """Unload a Yahoo Finance config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        entry.runtime_data = YahooFinanceRuntimeData()
    return unloaded


def convert_to_float(value: Any) -> float | None:
    """Convert specified value to float."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
