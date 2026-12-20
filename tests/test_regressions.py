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


def test_compact_assist_attributes_keep_only_current_and_next_programme_data():
    function = _function("sensor.py", "_compact_channel_attributes")
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {}
    exec(
        compile(ast.fix_missing_locations(module), "sensor.py", "exec"),
        namespace,
    )

    class FakeChannel:
        id = "4.1"

        def get_current_programme(self):
            return SimpleNamespace(
                title="Current show", start_hour="15:00", end_hour="16:00"
            )

        def get_next_programme(self):
            return SimpleNamespace(
                title="Next show",
                start_hour="16:00",
                end_hour="17:00",
            )

        def name(self):
            return "Channel 4"

    attributes = namespace["_compact_channel_attributes"](FakeChannel())

    assert attributes["title"] == "Current show"
    assert attributes["next_program_title"] == "Next show"
    assert attributes["next_program_start_time"] == "16:00"
    assert not {
        "today",
        "tomorrow",
        "desc",
        "sub_title",
        "next_program_desc",
    } & attributes.keys()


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
    assert "ChannelAssistSensor" in source
    assert "assist_sensors" in source
