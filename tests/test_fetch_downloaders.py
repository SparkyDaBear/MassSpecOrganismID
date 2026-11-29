import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import FetchPXD as fetch


@pytest.mark.parametrize(
    "wrapper,client,code,option",
    [
        (fetch.download_ftp_file_wget, "wget", 4, "--tries=10"),
        (fetch.download_ftp_file_aria2c, "aria2c", 5, "--max-tries=10"),
    ],
)
def test_retry_budget_and_protocol_fallback(wrapper, client, code, option):
    failure = subprocess.CalledProcessError(code, client, stderr="network failure")
    success = subprocess.CompletedProcess(client, 0, stdout="")
    with patch.object(fetch.time, "sleep"), patch.object(
        fetch.subprocess, "run", side_effect=[failure] * 6 + [success]
    ) as run:
        wrapper("ftp://example.org/sample.raw", "/tmp/sample.raw")
    commands = [call.args[0] for call in run.call_args_list]
    assert len(commands) == 7
    assert all(cmd[0] == client and option in cmd for cmd in commands)
    assert [cmd[-1] for cmd in commands] == [
        "https://example.org/sample.raw"
    ] * 6 + ["ftp://example.org/sample.raw"]


@pytest.mark.parametrize("flag,aria2c", [("--use_wget", False), ("--use_aria2c", True), ("", False)])
def test_cli_selects_downloader(monkeypatch, tmp_path, flag, aria2c):
    args = ["FetchPXD.py", "--PXD", "PXD000001", "--central_mzml_dir", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args + ([flag] if flag else []))
    with patch.object(fetch, "processes_pxds") as process:
        fetch.main()
    assert process.call_args.args[2] is aria2c
    assert process.call_args.kwargs["use_globus"] is False


@pytest.mark.parametrize("conflict", ["--use_aria2c", "--globus"])
def test_cli_rejects_conflicting_downloader(monkeypatch, conflict):
    monkeypatch.setattr(sys, "argv", ["FetchPXD.py", "--use_wget", conflict])
    with pytest.raises(SystemExit) as exc:
        fetch.main()
    assert exc.value.code == 2
