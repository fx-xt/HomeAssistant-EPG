"""Focused regression tests for issues #26, #46, #47, and #49."""

import ast
import datetime
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

COMPONENT = Path(__file__).parents[1] / "custom_components" / "epg"


def _tree(filename: str) -> ast.Module:
    return ast.parse((COMPONENT / filename).read_text())


def _function(filename: str, name: str):
    return next(
        node
        for node in ast.walk(_tree(filename))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def _xmltv_module():
    module_spec = importlib.util.spec_from_file_location(
        "xmltv", COMPONENT / "xmltv.py"
    )
    xmltv = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(xmltv)
    return xmltv


def _config_flow_function(name: str):
    function = _function("config_flow.py", name)
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {"urlsplit": urlsplit}
    exec(compile(ast.fix_missing_locations(module), "config_flow.py", "exec"), namespace)
    return namespace[name]


def test_xmltv_url_field_uses_a_serializable_string_validator():
    function = _function("config_flow.py", "_base_schema")
    source = ast.unparse(function)

    assert "cv.url" not in source
    assert "): str" in source


def test_full_schedule_is_enabled_by_default_for_new_entries():
    source = ast.unparse(_function("config_flow.py", "_base_schema"))

    assert "defaults.get('full_schedule', True)" in source


def test_xmltv_url_validation_accepts_user_supplied_http_addresses():
    is_valid = _config_flow_function("_valid_xmltv_url")

    assert is_valid("http://192.168.1.2:9191/output/epg")
    assert is_valid("https://epg.example.test/xmltv.xml")
    assert not is_valid("ftp://epg.example.test/guide.xml")
    assert not is_valid("http:///guide.xml")
    assert not is_valid("http://epg.example.test:invalid/guide.xml")


def test_channel_selection_defaults_to_all_and_preserves_explicit_empty():
    default_channels = _config_flow_function("_default_selected_channels")
    channels = {"A (2.1)": "2.1", "B (2.2)": "2.2"}

    assert default_channels(channels, None) == ["2.1", "2.2"]
    assert default_channels(channels, []) == []


def test_channel_options_use_ids_as_validated_values_and_names_as_labels():
    channel_options = _config_flow_function("_channel_options")

    assert channel_options({"News (4.1)": "4.1"}) == {"4.1": "News (4.1)"}


def test_xmltv_requests_send_user_agent():
    for filename, function_name in (
        ("config_flow.py", "fetch_channel_list"),
        ("sensor.py", "_async_update_data"),
    ):
        function = _function(filename, function_name)
        requests = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "session"
            and node.func.attr == "get"
        ]
        assert len(requests) == 1
        assert any(keyword.arg == "headers" for keyword in requests[0].keywords)


def test_selected_channels_has_safe_default():
    source = (COMPONENT / "__init__.py").read_text()
    assert 'entry.options.get("selected_channels", [])' in source
    assert 'entry.options["selected_channels"]' not in source


def test_programme_date_is_an_iso_string():
    function = _function("sensor.py", "_format_programme")
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {"datetime": datetime, "timedelta": datetime.timedelta}
    exec(compile(ast.fix_missing_locations(module), "sensor.py", "exec"), namespace)
    result = namespace["_format_programme"](
        {"title": "News", "start": "12:30", "end": "13:00"}, "today", "One"
    )
    assert result["date"] == datetime.date.today().isoformat()
    assert isinstance(result["date"], str)


def test_xmltv_channel_parser_maps_display_names_to_ids():
    channels = _xmltv_module().parse_xmltv_channels(
        """<tv>
          <channel id="news.hd"><display-name>News HD</display-name></channel>
          <channel id="sports"><display-name>Sports</display-name></channel>
        </tv>"""
    )

    assert channels == {
        "News HD (news.hd)": "news.hd",
        "Sports (sports)": "sports",
    }


def test_xmltv_channels_are_sorted_naturally_by_channel_id():
    channels = _xmltv_module().parse_xmltv_channels(
        """<tv>
          <channel id="10.1"><display-name>Ten</display-name></channel>
          <channel id="2.10"><display-name>Two Ten</display-name></channel>
          <channel id="2.2"><display-name>Two Two</display-name></channel>
          <channel id="1.10"><display-name>One Ten</display-name></channel>
          <channel id="2.1"><display-name>Two One</display-name></channel>
        </tv>"""
    )

    assert list(channels.values()) == ["1.10", "2.1", "2.2", "2.10", "10.1"]


def test_xmltv_channel_parser_rejects_malformed_xml():
    try:
        _xmltv_module().parse_xmltv_channels("<tv>")
    except ValueError:
        pass
    else:
        raise AssertionError("Malformed XMLTV should be rejected")


def test_current_programme_attributes_are_exposed():
    function = _function("sensor.py", "extra_state_attributes")
    assigned_keys = {
        node.slice.value
        for node in ast.walk(function)
        if isinstance(node, ast.Subscript)
        and isinstance(node.ctx, ast.Store)
        and isinstance(node.value, ast.Name)
        and node.value.id == "ret"
        and isinstance(node.slice, ast.Constant)
    }
    assert {"title", "start_time", "end_time"} <= assigned_keys


def test_channel_can_find_programme_at_requested_timezone_aware_time():
    function = next(
        node
        for node in ast.walk(_tree("guide_classes.py"))
        if isinstance(node, ast.FunctionDef) and node.name == "get_programme_at"
    )
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {"datetime": datetime.datetime}
    exec(
        compile(ast.fix_missing_locations(module), "guide_classes.py", "exec"),
        namespace,
    )

    class FakeProgramme:
        def __init__(self, start, stop):
            self._start = start
            self._stop = stop
            self.title = "Evening News"
            self.desc = "Local and national headlines."
            self.sub_title = "Sunday edition"

    class FakeChannel:
        _time_zone = datetime.timezone(datetime.timedelta(hours=-6))
        _programmes = [
            FakeProgramme(
                datetime.datetime(2026, 12, 21, 3, tzinfo=datetime.timezone.utc),
                datetime.datetime(2026, 12, 21, 4, tzinfo=datetime.timezone.utc),
            )
        ]

    get_programme_at = namespace["get_programme_at"]
    result = get_programme_at(
        FakeChannel(),
        datetime.datetime(
            2026, 12, 20, 21, tzinfo=datetime.timezone(datetime.timedelta(hours=-6))
        ),
    )

    assert result["title"] == "Evening News"
    assert result["description"] == "Local and national headlines."
    assert result["start_datetime"] == "2026-12-20T21:00:00-06:00"
    assert get_programme_at(
        FakeChannel(),
        datetime.datetime(
            2026, 12, 20, 22, tzinfo=datetime.timezone(datetime.timedelta(hours=-6))
        ),
    ) is None


def test_epg_llm_tool_is_restricted_to_the_assist_api_and_exposed_channels():
    source = (COMPONENT / "llm.py").read_text()

    assert 'api_id != llm.LLM_API_ASSIST' in source
    assert "async_should_expose(hass, assistant, entity_id)" in source
    assert 'name = f"{DOMAIN}__get_programme"' in source
    assert 'name = f"{DOMAIN}__search_programmes"' in source
    assert "_lookup_programme(channels, channel_query, requested_at)" in source
    assert "include_current = not after_value" in source
    assert "_search_programmes(" in source


def test_llm_lookup_returns_the_programme_for_a_channel_and_local_time():
    from typing import Any
    from zoneinfo import ZoneInfo

    nodes = [
        node
        for node in ast.walk(_tree("llm.py"))
        if isinstance(node, ast.FunctionDef)
        and node.name
        in {
            "_channel_matches",
            "_matching_channels",
            "_resolve_channel",
            "_lookup_programme",
        }
    ]
    module = ast.Module(body=nodes, type_ignores=[])

    class FakeChannel:
        id = "4.1"

        def name(self):
            return "FOX WDAF Kansas City MO"

        def get_programme_at(self, at):
            return {
                "title": "FOX 4 News at 9 PM",
                "description": "Local news.",
                "subtitle": "Sunday edition",
                "start_datetime": "2026-12-20T21:00:00-06:00",
                "end_datetime": "2026-12-20T22:00:00-06:00",
            }

    coordinator = SimpleNamespace(
        hass=SimpleNamespace(config=SimpleNamespace(time_zone="America/Chicago"))
    )
    namespace = {
        "Any": Any,
        "Channel": FakeChannel,
        "EpgDataUpdateCoordinator": type("FakeCoordinator", (), {}),
        "HomeAssistantError": ValueError,
        "datetime": datetime.datetime,
        "dt_util": SimpleNamespace(get_time_zone=ZoneInfo),
        "re": __import__("re"),
    }
    exec(
        compile(ast.fix_missing_locations(module), "llm.py", "exec"),
        namespace,
    )

    result = namespace["_lookup_programme"](
        [(coordinator, FakeChannel())],
        "Fox 4",
        datetime.datetime(
            2026,
            12,
            20,
            21,
            tzinfo=ZoneInfo("America/Chicago"),
        ),
    )

    assert result["found"] is True
    assert result["title"] == "FOX 4 News at 9 PM"
    assert result["channel_id"] == "4.1"
    assert result["requested_at"] == "2026-12-20T21:00:00-06:00"
    try:
        namespace["_resolve_channel"]([(coordinator, FakeChannel())], "Unknown")
    except ValueError as err:
        assert "'Unknown'" in str(err)
    else:
        raise AssertionError("An unmatched channel should raise an informative error")


def test_llm_search_results_are_chronological_and_capped():
    from typing import Any

    function = _function("llm.py", "_search_programmes")
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {
        "Any": Any,
        "Channel": object,
        "EpgDataUpdateCoordinator": object,
        "datetime": datetime.datetime,
    }
    exec(
        compile(ast.fix_missing_locations(module), "llm.py", "exec"),
        namespace,
    )

    class FakeChannel:
        id = "4.1"

        def name(self):
            return "FOX"

        def search_programmes(
            self, query, after, before, include_current=False
        ):
            return [
                {
                    "title": f"Show {index}",
                    "description": "Description",
                    "subtitle": "Episode",
                    "start_datetime": (
                        datetime.datetime(2026, 12, 21, 12, tzinfo=datetime.timezone.utc)
                        + datetime.timedelta(hours=index)
                    ).isoformat(),
                    "end_datetime": (
                        datetime.datetime(2026, 12, 21, 13, tzinfo=datetime.timezone.utc)
                        + datetime.timedelta(hours=index)
                    ).isoformat(),
                }
                for index in reversed(range(11))
            ]

    after = datetime.datetime(2026, 12, 21, tzinfo=datetime.timezone.utc)
    result = namespace["_search_programmes"](
        [(SimpleNamespace(), FakeChannel())], "Show", after, None
    )

    assert result["total_matches"] == 11
    assert result["truncated"] is True
    assert len(result["results"]) == 10
    assert result["results"][0]["title"] == "Show 0"
    assert "description" in result["results"][0]


def test_channel_search_finds_future_programmes_by_description_and_date_range():
    function = next(
        node
        for node in ast.walk(_tree("guide_classes.py"))
        if isinstance(node, ast.FunctionDef) and node.name == "search_programmes"
    )
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {"datetime": datetime.datetime, "re": __import__("re")}
    exec(
        compile(ast.fix_missing_locations(module), "guide_classes.py", "exec"),
        namespace,
    )

    zone = datetime.timezone(datetime.timedelta(hours=-6))

    class FakeProgramme:
        def __init__(self, start, title, description):
            self._start = start
            self._stop = start + datetime.timedelta(hours=1)
            self.title = title
            self.desc = description
            self.sub_title = ""

    class FakeChannel:
        _time_zone = zone
        _programmes = [
            FakeProgramme(
                datetime.datetime(2026, 12, 20, 15, tzinfo=zone),
                "Chiefs Replay",
                "Kansas City game",
            ),
            FakeProgramme(
                datetime.datetime(2026, 12, 21, 19, 15, tzinfo=zone),
                "Live: NFL Football",
                "The Chiefs host the Patriots.",
            ),
            FakeProgramme(
                datetime.datetime(2026, 12, 22, 18, tzinfo=zone),
                "Chiefs Weekly",
                "Team news and analysis.",
            ),
            FakeProgramme(
                datetime.datetime(2026, 12, 23, 18, tzinfo=zone),
                "Chiefs Later",
                "More team coverage.",
            ),
        ]

    search_programmes = namespace["search_programmes"]
    results = search_programmes(
        FakeChannel(),
        "Chiefs",
        datetime.datetime(2026, 12, 20, 16, tzinfo=zone),
        datetime.datetime(2026, 12, 23, tzinfo=zone),
    )

    assert [result["title"] for result in results] == [
        "Live: NFL Football",
        "Chiefs Weekly",
    ]
    assert results[0]["start_datetime"] == "2026-12-21T19:15:00-06:00"


def test_programme_search_can_include_a_matching_show_already_airing():
    function = next(
        node
        for node in ast.walk(_tree("guide_classes.py"))
        if isinstance(node, ast.FunctionDef) and node.name == "search_programmes"
    )
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {"datetime": datetime.datetime, "re": __import__("re")}
    exec(
        compile(ast.fix_missing_locations(module), "guide_classes.py", "exec"),
        namespace,
    )

    zone = datetime.timezone(datetime.timedelta(hours=-6))

    class FakeProgramme:
        _start = datetime.datetime(2026, 12, 20, 16, tzinfo=zone)
        _stop = datetime.datetime(2026, 12, 20, 17, tzinfo=zone)
        title = "S.W.A.T."
        desc = "The team responds to an emergency."
        sub_title = "Cuchillo"

    class FakeChannel:
        _time_zone = zone
        _programmes = [FakeProgramme()]

    search_programmes = namespace["search_programmes"]
    now = datetime.datetime(2026, 12, 20, 16, 48, tzinfo=zone)

    current_results = search_programmes(
        FakeChannel(), "S.W.A.T show", now, include_current=True
    )
    future_only_results = search_programmes(
        FakeChannel(), "S.W.A.T show", now, include_current=False
    )

    assert len(current_results) == 1
    assert current_results[0]["title"] == "S.W.A.T."
    assert future_only_results == []


def test_llm_lookup_interprets_offset_free_datetime_in_home_assistant_timezone():
    from zoneinfo import ZoneInfo

    function = _function("llm.py", "_parse_requested_time")
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {
        "datetime": datetime.datetime,
        "dt_util": SimpleNamespace(get_time_zone=ZoneInfo),
        "HomeAssistant": object,
        "HomeAssistantError": ValueError,
    }
    exec(
        compile(ast.fix_missing_locations(module), "llm.py", "exec"),
        namespace,
    )
    hass = SimpleNamespace(
        config=SimpleNamespace(time_zone="America/Chicago")
    )

    parsed = namespace["_parse_requested_time"](hass, "2026-12-20T21:00:00")

    assert parsed.isoformat() == "2026-12-20T21:00:00-06:00"


def test_regular_sensor_keeps_full_schedule_and_descriptions():
    function = _function("sensor.py", "extra_state_attributes")
    function.decorator_list = []
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {}
    exec(
        compile(ast.fix_missing_locations(module), "sensor.py", "exec"),
        namespace,
    )

    class FakeChannel:
        id = "4.1"

        def get_programmes_per_day(self):
            return {"today": {"15:00": {"title": "Current"}}, "tomorrow": {}}

        def get_programmes_for_today(self):
            return {"today": {"15:00": {"title": "Current"}}}

        def get_current_desc(self):
            return "Current description"

        def get_current_subtitle(self):
            return "Current episode"

        def get_current_programme(self):
            return SimpleNamespace(
                title="Current show",
                start_hour="15:00",
                end_hour="16:00",
            )

        def get_next_programme(self):
            return SimpleNamespace(
                title="Next show",
                start_hour="16:00",
                end_hour="17:00",
                desc="Next description",
                sub_title="Next episode",
            )

        def name(self):
            return "Channel 4"

        def icon(self):
            return None

    class FakeSensor:
        _channel_data = FakeChannel()
        _config_options = {"full_schedule": True, "compact_attributes": True}

    attributes = namespace["extra_state_attributes"](FakeSensor())

    assert "tomorrow" in attributes
    assert attributes["desc"] == "Current description"
    assert attributes["next_program_desc"] == "Next description"


def test_first_refresh_runs_as_a_background_task():
    function = _function("sensor.py", "_initialize_coordinator")
    calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)]
    assert any(
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "async_create_background_task"
        for call in calls
    )
    assert not any(
        isinstance(node, ast.Await)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "async_config_entry_first_refresh"
        for node in ast.walk(function)
    )


def test_selected_channel_entities_do_not_wait_for_coordinator_data():
    function = _function("sensor.py", "_create_entities")
    source = ast.unparse(function)
    assert "config_options.get('selected_channels', [])" in source
    assert "channel.id if channel else channel_id" in source
    assert "ChannelSensor" in source
    assert "ChannelAssistSensor" not in source
