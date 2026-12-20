from homeassistant.util import dt as dt_util
from datetime import datetime, date, timedelta
from bs4 import BeautifulSoup
import re
import time
import logging
import pytz

_LOGGER = logging.getLogger(__name__)


class Programme:
    def __init__(self, start, stop, title, sub_title, desc, time_zone) -> None:
        """Initialize the sensor."""

        self._start = datetime.strptime(start, "%Y%m%d%H%M%S %z")
        self._stop = datetime.strptime(stop, "%Y%m%d%H%M%S %z")
        self.start_hour = self._start.astimezone(time_zone).strftime("%H:%M")
        self.end_hour = self._stop.astimezone(time_zone).strftime("%H:%M")
        self.title = title
        self.desc = desc
        self.sub_title = sub_title
        _LOGGER.debug(
            f"{self.title}\n{self.desc}\nstart: {self._start}now: {self._stop} start_hour: {self.start_hour} end_hour: {self.end_hour}"
        )

    def title(self):
        """Return the title of the program."""
        return self.title

    def start_time_local_str(self) -> str:
        """Return the start time in local timezone."""
        return self._start.astimezone(self._time_zone).strftime("%H:%M")

    def end_time_local_str(self) -> str:
        """Return the start time in local timezone."""
        return self._end.astimezone(self._time_zone).strftime("%H:%M")

    def desc(self):
        """Return the description of the program."""
        return self.desc

    def sub_title(self):
        """Return the sub_title of the program."""
        return self.sub_title


class Channel:
    """Represents a TV channel with its associated programs and metadata."""

    def __init__(self, id, name, icon, lang, time_zone, ignore_offset) -> None:
        """Initialize the sensor."""
        self._programmes = []
        self._name = name
        self.id = id
        self._icon = icon
        self._lang = lang
        self._time_zone = time_zone
        self._ignore_offset = ignore_offset

    def name(self) -> str:
        return self._name

    def id(self) -> str:
        return self.id

    def icon(self) -> str:
        return self._icon

    def add_programme(self, programme) -> None:
        """Initialize the sensor."""
        self._programmes.append(programme)

    def get_programmes(self) -> dict[str, str]:
        ret = {}
        for programme in self._programmes:
            ret[programme.title] = (
                f"\n\tdesc: {programme.desc}\n\tstart: {programme.start_hour}\n\tend: {programme.end_hour}"
            )
        return ret

    def get_programmes_by_start(self) -> dict[str, str]:
        ret = {}
        for programme in self._programmes:
            ret[programme.start_hour] = (
                "{ " + f'"title":{programme.title},"desc":  {programme.desc}  ' + " }"
            )
        return ret

    def get_programmes_from_now_by_end(self) -> dict[str, str]:
        ret = {}
        now = datetime.now(self._time_zone)
        for programme in self._programmes:
            if programme._stop >= now:
                ret[programme.start_hour] = (
                    "{ "
                    + f'"title":{programme.title},"desc":  {programme.desc}  '
                    + " }"
                )
        return ret

    def get_programmes_for_today(self) -> dict[str, str]:
        ret = {}
        ret["today"] = {}

        now = datetime.now(self._time_zone)

        for programme in self._programmes:
            if programme._stop >= now and programme._start.astimezone(self._time_zone).date() == now.date():
                obj = {}
                obj["title"] = programme.title
                obj["desc"] = programme.desc
                obj["sub_title"] = programme.sub_title

                obj["start"] = programme.start_hour
                obj["end"] = programme.end_hour
                ret["today"][programme.start_hour] = obj
        return ret

    def get_programmes_per_day(self) -> dict[str, str]:
        ret = {}
        ret["today"] = {}
        ret["tomorrow"] = {}
        now = datetime.now(self._time_zone)
        tomorrow = now + timedelta(days=1)

        for programme in self._programmes:
            if programme._stop >= now:
                prog_date = programme._start.astimezone(self._time_zone).date()
                if prog_date == now.date():
                    obj = {}
                    obj["title"] = programme.title
                    obj["desc"] = programme.desc
                    obj["sub_title"] = programme.sub_title

                    obj["start"] = programme.start_hour
                    obj["end"] = programme.end_hour
                    ret["today"][programme.start_hour] = obj
                elif prog_date == tomorrow.date():
                    obj = {}
                    obj["title"] = programme.title
                    obj["desc"] = programme.desc
                    obj["sub_title"] = programme.sub_title
                    obj["start"] = programme.start_hour
                    obj["end"] = programme.end_hour
                    ret["tomorrow"][programme.start_hour] = obj

        return ret

    def get_current_programme(self) -> Programme:
        now = datetime.now(self._time_zone)
        return next(
            (
                programme
                for programme in self._programmes
                if programme._start <= now <= programme._stop
            ),
            None,
        )

    def get_next_programme(self) -> Programme:
        current = self.get_current_programme()
        if current is None:
            return None
        return next(
            (
                programme
                for programme in self._programmes
                if programme._start == current._stop
            ),
            None,
        )

    def get_programme_at(self, at: datetime) -> dict[str, str] | None:
        """Return the programme airing at a timezone-aware datetime."""
        programme = next(
            (
                item
                for item in self._programmes
                if item._start <= at < item._stop
            ),
            None,
        )
        if programme is None:
            return None

        return {
            "title": programme.title,
            "description": programme.desc or "No description",
            "subtitle": programme.sub_title or "No subtitle",
            "start_datetime": programme._start.astimezone(
                self._time_zone
            ).isoformat(),
            "end_datetime": programme._stop.astimezone(self._time_zone).isoformat(),
        }

    def search_programmes(
        self,
        query: str,
        after: datetime,
        before: datetime | None = None,
        include_current: bool = False,
    ) -> list[dict[str, str]]:
        """Find matching programmes within a time window."""
        normalized_query = query.casefold().strip()
        ignored_terms = {
            "airing",
            "game",
            "is",
            "on",
            "program",
            "programme",
            "search",
            "series",
            "show",
            "the",
            "tv",
            "upcoming",
            "what",
            "when",
        }
        query_tokens = {
            token
            for token in re.findall(r"[\w]+", normalized_query)
            if token not in ignored_terms
        }
        compact_query = re.sub(r"[\W_]+", "", normalized_query)
        matches = []
        for programme in self._programmes:
            is_current = programme._start <= after < programme._stop
            if (programme._start < after and not (include_current and is_current)) or (
                before is not None and programme._start >= before
            ):
                continue

            searchable_text = (
                f"{programme.title} {programme.desc} {programme.sub_title}"
            ).casefold()
            searchable_tokens = set(re.findall(r"[\w]+", searchable_text))
            compact_text = re.sub(r"[\W_]+", "", searchable_text)
            query_matches = (
                normalized_query in searchable_text
                or bool(compact_query) and compact_query in compact_text
                or bool(query_tokens)
                and query_tokens.issubset(searchable_tokens)
            )
            if normalized_query and not query_matches:
                continue

            matches.append(
                {
                    "title": programme.title,
                    "description": programme.desc or "No description",
                    "subtitle": programme.sub_title or "No subtitle",
                    "start_datetime": programme._start.astimezone(
                        self._time_zone
                    ).isoformat(),
                    "end_datetime": programme._stop.astimezone(
                        self._time_zone
                    ).isoformat(),
                }
            )
        return matches

    def get_current_title(self) -> str:
        p = self.get_current_programme()
        if p is None:
            return "Currently Unavailable"
        return p.title

    def get_current_desc(self) -> str:
        p = self.get_current_programme()
        if p is None:
            return "Currently Unavailable"
        return p.desc

    def get_current_subtitle(self) -> str:
        p = self.get_current_programme()
        if p is None:
            return "Currently Unavailable"
        return p.sub_title


class Guide:
    TIMEZONE = None

    def __init__(self, text, selected_channels, time_zone, ignore_offset=False) -> None:
        """Initialize the class"""
        self._channels = []
        self.TIMEZONE = time_zone
        soup = BeautifulSoup(text, "xml")
        _LOGGER.debug(f"TIMEZONE: {time_zone}")

        for channel in soup.find_all("channel"):
            channel_id = channel.get("id")
            if not channel_id:
                continue
            display_name = channel.find("display-name")
            display_name = (
                display_name.get_text(strip=True)
                if display_name
                else channel_id
            )
            lang = None
            icon = None
            if (
                selected_channels == "ALL"
                or display_name in selected_channels
                or channel_id in selected_channels
            ):
                children = channel.findChildren()
                for child in children:
                    if child.name == "display-name":
                        display_name = child.get_text(strip=True)
                        lang = child.get("lang")
                        continue
                    if child.name == "icon":
                        icon = child.get("src")
                        continue
                _channel = Channel(
                    channel_id, display_name, icon, lang, time_zone, ignore_offset
                )
                _LOGGER.debug("setting channel %s", display_name)
                for prog in soup.find_all("programme", {"channel": channel_id}):
                    children = prog.findChildren()
                    title = "Not Available"
                    desc = ""
                    sub_title = ""
                    for child in children:
                        if child.name == "title":
                            title = child.text
                            continue
                        if child.name == "desc":
                            desc = child.text
                            continue
                        if child.name.lower() == "sub-title":
                            sub_title = child.text
                            continue
                    _prog = Programme(
                        prog["start"], prog["stop"], title, sub_title, desc, time_zone
                    )
                    _channel.add_programme(_prog)
                self.add_cahnnel(_channel)

    def add_cahnnel(self, channel) -> None:
        """Initialize the sensor."""
        self._channels.append(channel)

    def get_channel_by_id(self, id) -> Channel:
        return next((channel for channel in self._channels if channel.id == id), None)

    def channels(self):
        return self._channels
