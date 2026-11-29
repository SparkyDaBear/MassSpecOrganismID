import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from FetchPXD import fetch_pride_project_and_files


def response(status, data=None):
    result = Mock()
    result.ok = status < 400
    result.status_code = status
    result.text = "server error"
    result.json.return_value = data
    return result


@patch("FetchPXD.time.sleep")
def test_retries_transient_file_page_failure(sleep):
    session = Mock()
    session.get.side_effect = [
        response(200, {"id": "PXD000265"}),
        response(500),
        response(200, [{"name": "sample.raw"}]),
        response(200, []),
    ]
    result = fetch_pride_project_and_files("PXD000265", session=session)
    assert result["files"] == [{"name": "sample.raw"}]
    assert session.get.call_count == 4
    sleep.assert_called_once_with(1)


@patch("FetchPXD.time.sleep")
def test_reports_http_error_after_retries(sleep):
    session = Mock()
    session.get.side_effect = [response(200, {}), response(500), response(500), response(500)]
    with pytest.raises(RuntimeError, match="files page 0 for PXD000265: 500"):
        fetch_pride_project_and_files("PXD000265", session=session)
    assert sleep.call_count == 2


@patch("FetchPXD.time.sleep")
def test_does_not_retry_permanent_http_error(sleep):
    session = Mock()
    session.get.return_value = response(404)
    with pytest.raises(RuntimeError, match="project PXD000265: 404"):
        fetch_pride_project_and_files("PXD000265", session=session)
    assert session.get.call_count == 1
    sleep.assert_not_called()


@patch("FetchPXD.time.sleep")
def test_retries_network_timeout(sleep):
    session = Mock()
    session.get.side_effect = [requests.Timeout("timed out"), response(200, {}), response(200, [])]
    assert fetch_pride_project_and_files("PXD000265", session=session)["files"] == []
    sleep.assert_called_once_with(1)
