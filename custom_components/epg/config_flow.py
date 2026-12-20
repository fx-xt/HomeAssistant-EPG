"""Config flow for the EPG integration."""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN, REQUEST_HEADERS
from .xmltv import parse_xmltv_channels

_LOGGER = logging.getLogger(__name__)


def _base_schema(defaults: dict | None = None) -> vol.Schema:
    """Build the URL and schedule settings schema."""
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required("xmltv_url", default=defaults.get("xmltv_url", "")): str,
            vol.Required(
                "full_schedule", default=defaults.get("full_schedule", False)
            ): bool,
            vol.Required(
                "assist_sensors",
                default=defaults.get(
                    "assist_sensors", defaults.get("compact_attributes", False)
                ),
            ): bool,
            vol.Required(
                "ignore_timezone_offset",
                default=defaults.get("ignore_timezone_offset", False),
            ): bool,
        }
    )


def _valid_xmltv_url(url: str) -> bool:
    """Return whether the feed URL is an absolute HTTP(S) URL."""
    try:
        parsed_url = urlsplit(url)
        parsed_url.port
    except ValueError:
        return False
    return parsed_url.scheme in {"http", "https"} and bool(parsed_url.hostname)


def _default_selected_channels(
    channels: dict[str, str], selected: list[str] | None
) -> list[str]:
    """Select all channels for a new entry, preserving explicit selections."""
    return list(channels.values()) if selected is None else selected


def _channel_options(channels: dict[str, str]) -> dict[str, str]:
    """Map channel IDs to display labels for multi-select validation."""
    return {channel_id: label for label, channel_id in channels.items()}


def _channels_schema(channels: dict[str, str], selected: list[str] | None = None):
    """Build the channel selection schema."""
    return vol.Schema(
        {
            vol.Required(
                "channels",
                default=_default_selected_channels(channels, selected),
            ): cv.multi_select(_channel_options(channels))
        }
    )


async def fetch_channel_list(hass: HomeAssistant, url: str) -> str | None:
    """Fetch the XMLTV document from the configured server."""
    _LOGGER.debug("Requesting XMLTV feed")
    session = async_get_clientsession(hass)
    try:
        response = await session.get(url, headers=REQUEST_HEADERS)
        response.raise_for_status()
        data = await response.text()
        _LOGGER.debug("Received XMLTV feed response (%d bytes)", len(data))
        return data
    except (aiohttp.ClientError, TimeoutError) as error:
        _LOGGER.error(
            "XMLTV feed request failed (%s, HTTP status %s).",
            type(error).__name__,
            getattr(error, "status", "unknown"),
        )
        return None


async def _fetch_channels(hass: HomeAssistant, url: str) -> dict[str, str] | None:
    """Fetch channel IDs and display names from the XMLTV feed."""
    data = await fetch_channel_list(hass, url)
    if data is None:
        return None
    try:
        channels = parse_xmltv_channels(data)
    except ValueError:
        _LOGGER.warning("The configured URL did not return valid XMLTV data.")
        return {}
    _LOGGER.info("Discovered %d channels in XMLTV feed", len(channels))
    return channels


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for EPG."""

    VERSION = 1

    def __init__(self) -> None:
        self.user_data: dict = {}
        self.available_channels: dict[str, str] = {}

    async def async_step_user(self, user_input=None):
        """Handle the initial setup step."""
        errors = {}
        if user_input is not None:
            if not _valid_xmltv_url(user_input["xmltv_url"]):
                errors["base"] = "invalid_url"
            else:
                self.available_channels = await _fetch_channels(
                    self.hass, user_input["xmltv_url"]
                )
                if self.available_channels is None:
                    errors["base"] = "cannot_connect"
                elif not self.available_channels:
                    errors["base"] = "invalid_feed"
                else:
                    self.user_data.update(user_input)
                    return await self.async_step_channels()

        return self.async_show_form(
            step_id="user",
            data_schema=_base_schema(),
            errors=errors,
        )

    async def async_step_channels(self, user_input=None):
        """Handle the channel selection step."""
        if user_input is not None:
            self.user_data["selected_channels"] = user_input["channels"]
            host = urlsplit(self.user_data["xmltv_url"]).hostname or "XMLTV"
            return self.async_create_entry(
                title=f"EPG ({host})",
                data=self.user_data,
                options=self.user_data,
            )

        return self.async_show_form(
            step_id="channels",
            data_schema=_channels_schema(self.available_channels),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Return the options flow handler."""
        return EPGOptionsFlowHandler(config_entry)


class EPGOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options for the EPG integration."""

    def __init__(self, config_entry) -> None:
        self._entry = config_entry
        self.user_data: dict = {}
        self.available_channels: dict[str, str] = {}

    async def async_step_init(self, user_input=None):
        """Manage integration options."""
        if user_input is not None:
            if not _valid_xmltv_url(user_input["xmltv_url"]):
                return self.async_show_form(
                    step_id="init",
                    data_schema=_base_schema(user_input),
                    errors={"base": "invalid_url"},
                )
            self.user_data.update(user_input)
            return await self.async_step_channels()

        current = {
            **self._entry.data,
            **self._entry.options,
        }
        return self.async_show_form(
            step_id="init",
            data_schema=_base_schema(current),
        )

    async def async_step_channels(self, user_input=None):
        """Manage the channel selection."""
        errors = {}
        if not self.available_channels:
            self.available_channels = await _fetch_channels(
                self.hass, self.user_data["xmltv_url"]
            )
            if self.available_channels is None:
                errors["base"] = "cannot_connect"
            elif not self.available_channels:
                errors["base"] = "invalid_feed"

        if errors:
            return self.async_show_form(
                step_id="init",
                data_schema=_base_schema(self.user_data),
                errors=errors,
            )

        if user_input is not None:
            self.user_data["selected_channels"] = user_input["channels"]
            self.hass.config_entries.async_update_entry(
                self._entry,
                data={**self._entry.data, "xmltv_url": self.user_data["xmltv_url"]},
                options=self.user_data,
            )
            await self.hass.config_entries.async_reload(self._entry.entry_id)
            return self.async_create_entry(title="", data=self.user_data)

        selected = self.user_data.get(
            "selected_channels", self._entry.options.get("selected_channels")
        )
        return self.async_show_form(
            step_id="channels",
            data_schema=_channels_schema(
                self.available_channels,
                None
                if selected is None
                else [
                    channel_id
                    for channel_id in selected
                    if channel_id in self.available_channels.values()
                ],
            ),
        )
