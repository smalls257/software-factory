from unittest.mock import patch

from click.testing import CliRunner

from factory_sdk.cli import main
from factory_sdk.doctor import ProbeResult, ProbeStatus


def test_doctor_command_all_pass():
    fake_results = [
        ProbeResult(name=f"probe{i}", status=ProbeStatus.PASS, detail="ok", remediation="")
        for i in range(3)
    ]
    with patch("factory_sdk.cli.run_all_probes", return_value=fake_results):
        result = CliRunner().invoke(main, ["doctor"])
    assert result.exit_code == 0
    assert "PASS" in result.output
    assert "All preconditions OK" in result.output


def test_doctor_command_any_fail_exits_nonzero():
    fake_results = [
        ProbeResult(name="probe1", status=ProbeStatus.PASS, detail="ok", remediation=""),
        ProbeResult(name="probe2", status=ProbeStatus.FAIL, detail="bad",
                    remediation="do this thing"),
    ]
    with patch("factory_sdk.cli.run_all_probes", return_value=fake_results):
        result = CliRunner().invoke(main, ["doctor"])
    assert result.exit_code == 1
    assert "FAIL" in result.output
    assert "do this thing" in result.output


def test_dev_command_dispatches_to_cmd_dev():
    with patch("factory_sdk.cli.cmd_dev", return_value=0) as m:
        result = CliRunner().invoke(main, ["dev"])
    assert result.exit_code == 0
    m.assert_called_once()


def test_dev_command_propagates_failure_exit_code():
    with patch("factory_sdk.cli.cmd_dev", return_value=1):
        result = CliRunner().invoke(main, ["dev"])
    assert result.exit_code == 1
