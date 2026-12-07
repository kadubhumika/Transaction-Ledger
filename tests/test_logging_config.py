
import json
import logging

from backend.logging_config import JSONFormatter


def test_json_formatter_outputs_valid_json():
    record = logging.LogRecord(
        name="ledger.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Test message",
        args=(),
        exc_info=None,
    )

    result = json.loads(JSONFormatter().format(record))

    assert result["level"] == "INFO"
    assert result["logger"] == "ledger.test"
    assert result["message"] == "Test message"
    assert "timestamp" in result


def test_json_formatter_includes_exception():
    try:
        raise ValueError("Test error")
    except ValueError:
        import sys
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="ledger.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=20,
        msg="Operation failed",
        args=(),
        exc_info=exc_info,
    )

    result = json.loads(JSONFormatter().format(record))

    assert result["level"] == "ERROR"
    assert "ValueError: Test error" in result["exception"]
