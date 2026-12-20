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
    return llm_component.LLMTools(
        tools=[GetProgrammeTool(), SearchProgrammesTool()]
    )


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
    """Match a channel ID, display name, or combination of name and number."""
    normalized_query = query.casefold().strip()
    if normalized_query in {channel.id.casefold(), channel.name().casefold()}:
        return True
    query_tokens = set(re.findall(r"[\w]+", normalized_query))
    channel_tokens = set(
        re.findall(r"[\w]+", f"{channel.name()} {channel.id}".casefold())
    )
    return bool(query_tokens) and query_tokens.issubset(channel_tokens)


def _matching_channels(
    channels: list[tuple[EpgDataUpdateCoordinator, Channel]], query: str
) -> list[tuple[EpgDataUpdateCoordinator, Channel]]:
    """Return exposed channels matching a channel ID or display name."""
    return [
        (coordinator, channel)
        for coordinator, channel in channels
        if _channel_matches(query, channel)
    ]


def _resolve_channel(
    channels: list[tuple[EpgDataUpdateCoordinator, Channel]], query: str
) -> tuple[EpgDataUpdateCoordinator, Channel]:
    """Resolve a single exposed channel or raise an informative error."""
    matches = _matching_channels(channels, query)
    if not matches:
        available_channels = ", ".join(
            f"{channel.name()} ({channel.id})"
            for _, channel in channels[:20]
        )
        if len(channels) > 20:
            available_channels += f", and {len(channels) - 20} more"
        available_message = (
            f" Available exposed channels: {available_channels}."
            if available_channels
            else " No EPG channels are exposed to Assist."
        )
        raise HomeAssistantError(
            f"No exposed EPG channel matched '{query}'.{available_message} "
            "Use its channel ID or display name."
        )
    if len(matches) > 1:
        matching_channels = ", ".join(
            f"{channel.name()} ({channel.id})" for _, channel in matches
        )
        raise HomeAssistantError(
            "More than one exposed EPG channel matched. Specify one of these channel "
            f"IDs: {matching_channels}."
        )
    return matches[0]


def _lookup_programme(
    channels: list[tuple[EpgDataUpdateCoordinator, Channel]],
    channel_query: str,
    requested_at: datetime,
) -> dict[str, Any]:
    """Look up one programme on a channel available to the assistant."""
    coordinator, channel = _resolve_channel(channels, channel_query)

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
        "specific time, including right now. Only use it when the user gave a "
        "specific time or asked what is airing now; do not invent a time. For a "
        "show, team, or topic use "
        "epg__search_programmes. For a channel and day without a time, search that "
        "day's schedule instead. Pass the channel ID or display name and the "
        "requested date and time as ISO 8601 in Home Assistant's local timezone."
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


class SearchProgrammesTool(llm.Tool):
    """Search upcoming EPG listings by title, description, channel, and date."""

    name = f"{DOMAIN}__search_programmes"
    title = "Search upcoming TV programmes"
    description = (
        "Find current or future airing times for a show, team, event, or topic. Pass "
        "concise distinctive words in query; optionally restrict by channel ID/name "
        "and an ISO 8601 after/before time window. With no after bound, include a "
        "programme that is airing now as well as future airings. For future-only "
        "results, pass an after time. With no query, pass a channel and a date window "
        "to list that channel's schedule. Do not invent a specific time when the user "
        "only names a day. Results are limited to the ten soonest matches; narrow the "
        "date window or query if more are needed."
    )
    integration = DOMAIN
    annotations = llm.ToolAnnotations(
        read_only=True,
        destructive=False,
        idempotent=True,
        open_world=False,
    )
    parameters = probatio.Schema(
        {
            probatio.Optional("query"): str,
            probatio.Optional("channel"): str,
            probatio.Optional("after"): str,
            probatio.Optional("before"): str,
        }
    )

    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:
        """Search exposed channels for future schedule entries."""
        if not llm_context.assistant:
            raise HomeAssistantError("No Assist assistant context is available.")

        args = tool_input.tool_args
        query = args.get("query", "").strip()
        channel_query = args.get("channel", "").strip()
        after_value = args.get("after")
        before_value = args.get("before")
        if not query and (not channel_query or not (after_value or before_value)):
            raise HomeAssistantError(
                "Provide a show or topic to search for, or specify a channel and "
                "date window to list its schedule."
            )

        after = (
            _parse_requested_time(hass, after_value)
            if after_value
            else dt_util.now()
        )
        include_current = not after_value
        before = (
            _parse_requested_time(hass, before_value)
            if before_value
            else None
        )
        if before is not None and before <= after:
            raise HomeAssistantError(
                "The end of the search window must be after its start."
            )

        channels = _get_exposed_channels(hass, llm_context.assistant)
        if channel_query:
            channels = [_resolve_channel(channels, channel_query)]
        return llm.ToolResult(
            data=_search_programmes(
                channels, query, after, before, include_current
            )
        )


def _search_programmes(
    channels: list[tuple[EpgDataUpdateCoordinator, Channel]],
    query: str,
    after: datetime,
    before: datetime | None,
    include_current: bool = False,
) -> dict[str, Any]:
    """Search current and future listings, returning a bounded result set."""
    results = []
    for _, channel in channels:
        for programme in channel.search_programmes(
            query, after, before, include_current
        ):
            start = datetime.fromisoformat(programme["start_datetime"])
            end = datetime.fromisoformat(programme["end_datetime"])
            result = {
                "channel_id": channel.id,
                "channel_name": channel.name(),
                "currently_airing": include_current and start <= after < end,
                **programme,
            }
            if not query:
                result.pop("description", None)
                result.pop("subtitle", None)
            results.append(result)

    results.sort(
        key=lambda item: datetime.fromisoformat(item["start_datetime"])
    )
    return {
        "found": bool(results),
        "query": query or None,
        "after": after.isoformat(),
        "before": before.isoformat() if before else None,
        "total_matches": len(results),
        "truncated": len(results) > 10,
        "results": results[:10],
    }
