"""Helpers for reading XMLTV feeds."""

from __future__ import annotations

import re
from xml.etree import ElementTree


def _natural_sort_key(value: str) -> tuple[tuple[int, int | str], ...]:
    """Sort identifiers by their numeric components and then text."""
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", value)
    )


def parse_xmltv_channels(xmltv: str) -> dict[str, str]:
    """Return channel selection labels mapped to XMLTV channel IDs."""
    try:
        root = ElementTree.fromstring(xmltv)
    except ElementTree.ParseError as error:
        raise ValueError("Invalid XMLTV document") from error

    if root.tag.rsplit("}", 1)[-1] != "tv":
        raise ValueError("The XML document is not an XMLTV feed")

    channels = {}
    for channel in root.iter():
        if channel.tag.rsplit("}", 1)[-1] != "channel":
            continue
        channel_id = channel.get("id")
        if not channel_id:
            continue

        display_name = next(
            (
                name.text.strip()
                for name in channel
                if name.tag.rsplit("}", 1)[-1] == "display-name"
                and name.text
                and name.text.strip()
            ),
            channel_id,
        )
        channels[f"{display_name} ({channel_id})"] = channel_id

    return dict(
        sorted(
            channels.items(),
            key=lambda item: _natural_sort_key(item[1]),
        )
    )
