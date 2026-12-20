"""Helpers for reading XMLTV feeds."""

from __future__ import annotations

from xml.etree import ElementTree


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

    return channels
