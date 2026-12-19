"""Config flow for the Yahoo Finance integration."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

from .api import (
    YahooFinanceConnectionError,
    async_validate_symbols,
    invalid_symbols,
    parse_display_names,
    parse_symbols,
    suggested_display_name,
)
from .const import (
    CONF_DECIMAL_PLACES,
    CONF_DISPLAY_NAMES,
    CONF_INCLUDE_DIVIDEND_VALUES,
    CONF_INCLUDE_FIFTY_DAY_VALUES,
    CONF_INCLUDE_FIFTY_TWO_WEEK_VALUES,
    CONF_INCLUDE_OVERNIGHT_VALUES,
    CONF_INCLUDE_POST_VALUES,
    CONF_INCLUDE_PRE_VALUES,
    CONF_INCLUDE_TWO_HUNDRED_DAY_VALUES,
    CONF_SCAN_INTERVAL,
    CONF_SHOW_CURRENCY_SYMBOL_AS_UNIT,
    CONF_SHOW_OFF_MARKET_VALUES,
    CONF_SHOW_TRENDING_ICON,
    CONF_SYMBOL,
    CONF_SYMBOLS,
    CONF_TARGET_CURRENCY,
    DEFAULT_OPTIONS,
    DEFAULT_SCAN_INTERVAL_OPTION,
    DOMAIN,
    SCAN_INTERVAL_OPTIONS,
)
from .coordinator import YahooFinanceConfigEntry


def _symbols_selector() -> selector.TextSelector:
    """Return the multi-line symbol field."""
    return selector.TextSelector(
        selector.TextSelectorConfig(multiline=True)
    )


def _scan_interval_selector() -> selector.SelectSelector:
    """Return the scan interval drop-down."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=list(SCAN_INTERVAL_OPTIONS),
            mode=selector.SelectSelectorMode.DROPDOWN,
            translation_key="scan_interval",
        )
    )


def _currency_selector() -> selector.TextSelector:
    """Return an optional target currency field."""
    return selector.TextSelector(
        selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
    )


USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_SYMBOLS): _symbols_selector(),
        probatio.Optional(CONF_DISPLAY_NAMES, default=""): _symbols_selector(),
        probatio.Optional(CONF_TARGET_CURRENCY, default=""): _currency_selector(),
        probatio.Optional(
            CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL_OPTION
        ): _scan_interval_selector(),
    }
)

OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Optional(
            CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL_OPTION
        ): _scan_interval_selector(),
        probatio.Optional(CONF_TARGET_CURRENCY, default=""): _currency_selector(),
        probatio.Optional(
            CONF_DECIMAL_PLACES, default=DEFAULT_OPTIONS[CONF_DECIMAL_PLACES]
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=-1, max=6, step=1, mode=selector.NumberSelectorMode.BOX
            )
        ),
        probatio.Optional(
            CONF_SHOW_TRENDING_ICON,
            default=DEFAULT_OPTIONS[CONF_SHOW_TRENDING_ICON],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_SHOW_CURRENCY_SYMBOL_AS_UNIT,
            default=DEFAULT_OPTIONS[CONF_SHOW_CURRENCY_SYMBOL_AS_UNIT],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_SHOW_OFF_MARKET_VALUES,
            default=DEFAULT_OPTIONS[CONF_SHOW_OFF_MARKET_VALUES],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_INCLUDE_FIFTY_DAY_VALUES,
            default=DEFAULT_OPTIONS[CONF_INCLUDE_FIFTY_DAY_VALUES],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_INCLUDE_OVERNIGHT_VALUES,
            default=DEFAULT_OPTIONS[CONF_INCLUDE_OVERNIGHT_VALUES],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_INCLUDE_POST_VALUES,
            default=DEFAULT_OPTIONS[CONF_INCLUDE_POST_VALUES],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_INCLUDE_PRE_VALUES,
            default=DEFAULT_OPTIONS[CONF_INCLUDE_PRE_VALUES],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_INCLUDE_TWO_HUNDRED_DAY_VALUES,
            default=DEFAULT_OPTIONS[CONF_INCLUDE_TWO_HUNDRED_DAY_VALUES],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_INCLUDE_FIFTY_TWO_WEEK_VALUES,
            default=DEFAULT_OPTIONS[CONF_INCLUDE_FIFTY_TWO_WEEK_VALUES],
        ): selector.BooleanSelector(),
        probatio.Optional(
            CONF_INCLUDE_DIVIDEND_VALUES,
            default=DEFAULT_OPTIONS[CONF_INCLUDE_DIVIDEND_VALUES],
        ): selector.BooleanSelector(),
    }
)


class YahooFinanceConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle Yahoo Finance config flows."""

    VERSION = 1

    async def _async_validate(
        self, symbols: list[str]
    ) -> tuple[dict[str, str], list[str]]:
        """Validate symbol syntax and availability against Yahoo Finance."""
        errors: dict[str, str] = {}
        if not symbols:
            return {"base": "empty_symbols"}, symbols

        bad_format = invalid_symbols(symbols)
        if bad_format:
            return {
                "base": "invalid_symbol",
            }, bad_format

        try:
            missing = await async_validate_symbols(self.hass, symbols)
        except YahooFinanceConnectionError:
            return {"base": "cannot_connect"}, symbols
        if missing:
            return {"base": "invalid_symbol"}, missing
        return errors, []

    def _entry_data(
        self, user_input: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Build entry data and options from the submitted form."""
        symbols = parse_symbols(user_input[CONF_SYMBOLS])
        names = parse_display_names(user_input.get(CONF_DISPLAY_NAMES), symbols)
        symbol_data = [
            {CONF_SYMBOL: symbol, CONF_NAME: names.get(symbol, "")}
            for symbol in symbols
        ]
        currency = str(user_input.get(CONF_TARGET_CURRENCY) or "").strip().upper()
        options = {
            **DEFAULT_OPTIONS,
            CONF_SCAN_INTERVAL: user_input.get(
                CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_OPTION
            ),
            CONF_TARGET_CURRENCY: currency or None,
        }
        return {CONF_SYMBOLS: symbol_data}, options

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial UI configuration."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        if user_input is not None:
            data, options = self._entry_data(user_input)
            errors, problem_symbols = await self._async_validate(
                parse_symbols(user_input[CONF_SYMBOLS])
            )
            if problem_symbols:
                placeholders["symbols"] = ", ".join(problem_symbols)
            if not errors:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Yahoo Finance", data=data, options=options
                )

        return self.async_show_form(
            step_id="user",
            data_schema=USER_SCHEMA,
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_import(
        self, import_data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Import a legacy configuration.yaml entry."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        options = {
            key: import_data[key] for key in DEFAULT_OPTIONS if key in import_data
        }
        options[CONF_TARGET_CURRENCY] = import_data.get(CONF_TARGET_CURRENCY) or None
        data = {CONF_SYMBOLS: import_data.get(CONF_SYMBOLS, [])}
        return self.async_create_entry(
            title="Yahoo Finance", data=data, options=options
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow changing the tracked symbols from the UI."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        if user_input is not None:
            data, options = self._entry_data(user_input)
            errors, problem_symbols = await self._async_validate(
                parse_symbols(user_input[CONF_SYMBOLS])
            )
            if problem_symbols:
                placeholders["symbols"] = ", ".join(problem_symbols)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data=data,
                    options={**entry.options, **options},
                )

        current_symbols = entry.data.get(CONF_SYMBOLS, [])
        if all(isinstance(item, str) for item in current_symbols):
            symbol_text = "\n".join(current_symbols)
            symbol_items = current_symbols
        else:
            symbol_text = "\n".join(item.get("symbol", "") for item in current_symbols)
            symbol_items = current_symbols

        language = getattr(self.hass.config, "language", "en")
        name_lines = []
        for item in symbol_items:
            symbol = item if isinstance(item, str) else item.get("symbol", "")
            name = "" if isinstance(item, str) else (item.get(CONF_NAME) or "")
            name_lines.append(name or suggested_display_name(symbol, language))

        schema = probatio.Schema(
            {
                probatio.Required(CONF_SYMBOLS, default=symbol_text): _symbols_selector(),
                probatio.Optional(
                    CONF_DISPLAY_NAMES, default="\n".join(name_lines)
                ): _symbols_selector(),
                probatio.Optional(
                    CONF_TARGET_CURRENCY,
                    default=entry.options.get(CONF_TARGET_CURRENCY) or "",
                ): _currency_selector(),
                probatio.Optional(
                    CONF_SCAN_INTERVAL,
                    default=entry.options.get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_OPTION
                    ),
                ): _scan_interval_selector(),
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: YahooFinanceConfigEntry,
    ) -> YahooFinanceOptionsFlow:
        """Return the UI options flow."""
        return YahooFinanceOptionsFlow()


class YahooFinanceOptionsFlow(OptionsFlowWithReload):
    """Handle Yahoo Finance options (the configuration page)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and process the options form."""
        if user_input is not None:
            cleaned = {
                key: (value or None) if key == CONF_TARGET_CURRENCY else value
                for key, value in user_input.items()
            }
            return self.async_create_entry(title="", data=cleaned)

        current = {**DEFAULT_OPTIONS, **self.config_entry.options}
        return self.async_show_form(
            step_id="init", data_schema=_options_schema(current)
        )


def _options_schema(current: dict[str, Any]) -> probatio.Schema:
    """Build an options schema with defaults taken from the config entry."""
    fields = {}
    for marker in OPTIONS_SCHEMA.schema:
        key = marker.schema
        default = current.get(key, marker.default())
        if key == CONF_TARGET_CURRENCY:
            default = current.get(key) or ""
        fields[probatio.Optional(key, default=default)] = OPTIONS_SCHEMA.schema[marker]
    return probatio.Schema(fields)
