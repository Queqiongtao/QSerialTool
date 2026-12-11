"""测试 JSON 配置存储与 CSV/TXT 日志输出。"""

import csv
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import pytest

from qserialtool.domain import (
    DEFAULT_LINE_ENDING,
    DEFAULT_RECEIVE_BUFFER_BYTES,
    MAX_QUICK_COMMANDS,
    AppConfig,
    LogIOError,
    LogRecord,
    QuickCommand,
    SerialConfig,
    SessionPreferences,
)
from qserialtool.infrastructure import CsvLogSink, JsonConfigStore, TxtLogSink


def _record() -> LogRecord:
    return LogRecord.from_bytes(
        timestamp_utc=datetime(2026, 10, 1, 12, 0, 0, 123000, tzinfo=timezone.utc),
        direction="rx",
        raw=b"hello,world",
        encoding="utf-8",
        session_id="session-1",
    )


def _app_config() -> AppConfig:
    preferences = SessionPreferences(
        title="COM1",
        config=SerialConfig(port="COM1", baudrate=9600),
        display_mode="hex",
        show_timestamp=False,
        show_rx=False,
        show_tx=True,
        autoscroll=False,
        auto_log_enabled=True,
        auto_log_format="txt",
        auto_log_directory="/tmp/logs",
        send_history=("one", "two"),
        send_mode="hex",
        line_ending="crlf",
        periodic_interval_ms=250,
        view_mode="terminal",
        wrap_enabled=False,
        terminal_timestamp=True,
        terminal_input_mode="raw",
    )
    return AppConfig(
        schema_version=1,
        theme="dark",
        window_geometry="geometry",
        window_state="state",
        active_session_index=0,
        sessions=(preferences,),
        sidebar_visible=False,
        sidebar_width=360,
        content_splitter_state="splitter-state",
        data_font_size=16,
        receive_buffer_bytes=64 * 1024 * 1024,
        quick_commands=(
            QuickCommand("重启设备", "AT+RESET"),
            QuickCommand("测试帧", "AA 55", "hex"),
        ),
        quick_send_visible=True,
    )


def test_json_config_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    store = JsonConfigStore(path)

    store.save(_app_config())

    assert store.load() == _app_config()


def test_json_config_backs_up_corrupt_file(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{broken", encoding="utf-8")
    store = JsonConfigStore(path)

    assert store.load() is None
    assert len(list(tmp_path.glob("settings.corrupt.*.json"))) == 1


def test_json_config_rejects_unknown_schema(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    store = JsonConfigStore(path)

    assert store.load() is None
    assert list(tmp_path.glob("settings.corrupt.*.json"))


def test_json_config_defaults_view_mode_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["sessions"][0]["view_mode"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.sessions[0].view_mode == "split"


def test_json_config_defaults_terminal_input_mode_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["sessions"][0]["terminal_input_mode"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.sessions[0].terminal_input_mode == "raw"


def test_json_config_keeps_explicit_line_terminal_input_mode(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    payload["sessions"][0]["terminal_input_mode"] = "line"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.sessions[0].terminal_input_mode == "line"


def test_json_config_defaults_receive_buffer_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["receive_buffer_bytes"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.receive_buffer_bytes == DEFAULT_RECEIVE_BUFFER_BYTES == 32 * 1024 * 1024


def test_json_config_defaults_line_ending_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["sessions"][0]["line_ending"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.sessions[0].line_ending == DEFAULT_LINE_ENDING == "lf"


def test_json_config_preserves_explicit_no_line_ending(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    payload["sessions"][0]["line_ending"] = "none"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.sessions[0].line_ending == "none"


def test_json_config_defaults_data_font_size_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["data_font_size"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.data_font_size == 0


def test_json_config_defaults_wrap_enabled_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["sessions"][0]["wrap_enabled"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.sessions[0].wrap_enabled is True


def test_json_config_defaults_quick_commands_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["quick_commands"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.quick_commands == ()


def test_json_config_defaults_quick_send_visible_for_legacy_files(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    del payload["quick_send_visible"]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.quick_send_visible is False


def test_json_config_migrates_quick_command_names(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    payload["quick_commands"] = [
        {"content": "AT", "mode": "text"},
        {"content": "AT", "mode": "text"},
        {"name": "重启设备", "content": "RESET", "mode": "text"},
    ]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert [command.name for command in loaded.quick_commands] == [
        "AT",
        "AT (2)",
        "重启设备",
    ]


def test_json_config_skips_invalid_quick_commands(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    payload["quick_commands"] = [
        {"content": "AT", "mode": "text"},
        {"content": "", "mode": "text"},
        {"content": "GG", "mode": "hex"},
        "broken",
        {"content": "AA 55", "mode": "hex"},
    ]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert loaded.quick_commands == (
        QuickCommand("AT", "AT"),
        QuickCommand("AA 55", "AA 55", "hex"),
    )


def test_json_config_truncates_quick_commands_to_limit(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    payload = asdict(_app_config())
    payload["quick_commands"] = [
        {"content": f"command-{index}", "mode": "text"} for index in range(MAX_QUICK_COMMANDS + 5)
    ]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    store = JsonConfigStore(path)

    loaded = store.load()

    assert loaded is not None
    assert len(loaded.quick_commands) == MAX_QUICK_COMMANDS


def test_csv_log_sink_writes_expected_fields(tmp_path: Path) -> None:
    record = _record()
    path = tmp_path / "data.csv"
    sink = CsvLogSink()
    sink.open(path)
    sink.write(record)
    written = sink.bytes_written
    sink.close()
    assert written > 0
    assert sink.bytes_written == written

    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1
    row = rows[0]
    # 时间戳按运行环境本地时区写入，断言必须与机器时区无关：与 UTC 时刻往返一致。
    assert datetime.fromisoformat(row["timestamp"]) == record.timestamp_utc
    assert row["direction"] == "RX"
    assert row["encoding"] == "utf-8"
    assert row["text"] == "hello,world"
    assert row["hex"] == "68 65 6C 6C 6F 2C 77 6F 72 6C 64"


def test_txt_log_sink_writes_readable_line(tmp_path: Path) -> None:
    path = tmp_path / "data.txt"
    sink = TxtLogSink()
    sink.open(path)
    sink.write(_record())
    written = sink.bytes_written
    sink.close()
    assert written > 0
    assert sink.bytes_written == written

    content = path.read_text(encoding="utf-8")
    assert "RX" in content
    assert "hello,world" in content
    assert "68 65 6C 6C 6F" in content or "hello,world" in content


def test_log_sinks_reject_write_before_open(tmp_path: Path) -> None:
    with pytest.raises(LogIOError):
        CsvLogSink().write(_record())
    with pytest.raises(LogIOError):
        TxtLogSink().write(_record())
