"""LLM tools for the EPG integration."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import probatio
from homeassistant.components import llm as llm_component
from homeassistant.components.homeassistant import async_should_expose
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .guide_classes import Channel, Guide
from .sensor import EpgDataUpdateCoordinator


@callback
def async_get_tools(
    hass: HomeAssistant, llm_context: llm.LLMContext, api_id: str
) -> llm_component.LLMTools | None:
    """Offer EPG lookup to Assist when a channel sensor is exposed."""
    if api_id != llm.LLM_API_ASSIST or not llm_context.assistant:
        return None
    if not _get_exposed_channels(hass, llm_context.assistant):
        return None
    return llm_component.LLMTools(tools=[GetProgrammeTool()])


def _get_exposed_channels(
    hass: HomeAssistant, assistant: str
) -> list[tuple[EpgDataUpdateCoordinator, Channel]]:
    """Return configured channels whose sensors are exposed to this assistant."""
    registry = er.async_get(hass)
    exposed_channels = []
    for coordinator in hass.data.get(DOMAIN, {}).values():
        if not isinstance(coordinator, EpgDataUpdateCoordinator):
            continue
        guide = coordinator.data
        if not isinstance(guide, Guide):
            continue
        for channel in guide.channels():
            unique_id = f"{coordinator.config_entry.entry_id}_{channel.id}"
            entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
            if entity_id and async_should_expose(hass, assistant, entity_id):
                exposed_channels.append((coordinator, channel))
    return exposed_channels


def _parse_requested_time(hass: HomeAssistant, value: str) -> datetime:
    """Parse an ISO datetime, interpreting an offset-free value in HA's timezone."""
    try:
        requested_at = datetime.fromisoformat(value)
    except ValueError as err:
        raise HomeAssistantError(
            "The requested time must be an ISO 8601 date and time."
        ) from err

    if requested_at.tzinfo is None:
        time_zone = dt_util.get_time_zone(hass.config.time_zone)
        if time_zone is None:
            raise HomeAssistantError(
                "Set a Home Assistant timezone before looking up EPG programmes."
            )
        requested_at = requested_at.replace(tzinfo=time_zone)
    return requested_at


def _channel_matches(query: str, channel: Channel) -> bool:
    """Match an exact channel ID/name or an ID mentioned in a natural-language label."""
    normalized_query = query.casefold().strip()
    if normalized_query in {channel.id.casefold(), channel.name().casefold()}:
        return True
    return bool(
        re.search(
            rf"(?<![\w]){re.escape(channel.id.casefold())}(?![\w])",
            normalized_query,
        )
    )


def _lookup_programme(
    channels: list[tuple[EpgDataUpdateCoordinator, Channel]],
    channel_query: str,
    requested_at: datetime,
) -> dict[str, Any]:
    """Look up one programme on a channel available to the assistant."""
    matches = [
        (coordinator, channel)
        for coordinator, channel in channels
        if _channel_matches(channel_query, channel)
    ]
    if not matches:
        raise HomeAssistantError(
            "No exposed EPG channel matched. Expose that channel's sensor to Assist "
            "and use its channel ID or display name."
        )
    if len(matches) > 1:
        raise HomeAssistantError(
            "More than one exposed EPG channel matched. Specify its exact channel ID."
        )

    coordinator, channel = matches[0]
    time_zone = dt_util.get_time_zone(coordinator.hass.config.time_zone)
    if time_zone is None:
        raise HomeAssistantError(
            "Set a Home Assistant timezone before looking up EPG programmes."
        )
    requested_local = requested_at.astimezone(time_zone)
    programme = channel.get_programme_at(requested_at)
    if programme is None:
        return {
            "found": False,
            "channel_id": channel.id,
            "channel_name": channel.name(),
            "requested_at": requested_local.isoformat(),
            "message": "The XMLTV feed has no programme listed at that time.",
        }

    return {
        "found": True,
        "channel_id": channel.id,
        "channel_name": channel.name(),
        "requested_at": requested_local.isoformat(),
        **programme,
    }


class GetProgrammeTool(llm.Tool):
    """Look up the EPG programme at a specific time."""

    name = f"{DOMAIN}__get_programme"
    title = "Look up a TV programme"
    description = (
        "Use this tool to answer which programme is scheduled on a TV channel at a "
        "specific time, including future times. Do not infer the schedule from the "
        "sensor's current state. Pass the channel ID (for example 4.1) or its exact "
        "display name. Pass the requested date and time as ISO 8601; interpret "
        "relative dates and times in Home Assistant's local timezone."
    )
    integration = DOMAIN
    annotations = llm.ToolAnnotations(
        read_only=True,
        destructive=False,
        idempotent=True,
        open_world=False,
    )
    parameters = probatio.Schema({"channel": str, "at": str})

    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:
        """Return the programme airing at the requested time."""
        if not llm_context.assistant:
            raise HomeAssistantError("No Assist assistant context is available.")

        channel_query = tool_input.tool_args["channel"]
        requested_at = _parse_requested_time(hass, tool_input.tool_args["at"])
        channels = _get_exposed_channels(hass, llm_context.assistant)
        return llm.ToolResult(
            data=_lookup_programme(channels, channel_query, requested_at)
        )
