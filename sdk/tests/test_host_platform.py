"""Native Windows is refused before any file is written; WSL2 (which reports linux) is untouched."""
import sys

import pytest
from click.testing import CliRunner

import factory_sdk.cli as cli
import factory_sdk.cli_env as cli_env
from pathlib import Path

from factory_sdk.host_platform import native_windows_refusal, windows_drive_mount_refusal


def test_native_windows_is_refused_with_the_wsl2_route():
    reason = native_windows_refusal("win32")
    assert reason is not None and "WSL2" in reason and "/mnt/c" in reason


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_supported_hosts_are_not_refused(platform):
    assert native_windows_refusal(platform) is None


@pytest.mark.parametrize("command", ["init", "doctor", "dev"])
def test_the_host_commands_stop_on_native_windows(command, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli.main, [command])
    assert result.exit_code != 0
    assert "WSL2" in result.output
    assert list(tmp_path.iterdir()) == []


def test_authoring_commands_still_work_on_native_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    result = CliRunner().invoke(cli.main, ["--help"])
    assert result.exit_code == 0


WSL2_BANNER = "Linux version 5.15.0-microsoft-standard-WSL2"
# Real mountinfo shape: mount point is field 5, the filesystem type follows " - ".
MOUNTINFO = (
    "24 1 8:16 / / rw,relatime - ext4 /dev/sdb rw\n"
    "30 24 0:27 / /mnt/c rw,noatime - 9p C:\\134 rw,aname=drvfs\n"
    "31 24 0:28 / /win/d rw,noatime - drvfs D:\\134 rw\n"
    "32 24 0:29 / /mnt/wsl rw,relatime - tmpfs tmpfs rw\n"
    "33 24 0:30 / /mnt/my\\040drive rw,noatime - 9p E:\\134 rw\n"
)


@pytest.mark.parametrize("path", ["/mnt/c/work/software-factory", "/mnt/c", "/win/d/repo", "/mnt/my drive/repo"])
def test_a_wsl2_clone_on_a_windows_drive_is_refused_by_filesystem_type_naming_the_path(path):
    reason = windows_drive_mount_refusal(Path(path), WSL2_BANNER, MOUNTINFO)
    assert reason is not None and path in reason


def test_a_symlinked_checkout_is_judged_by_where_it_really_lives(tmp_path):
    link = tmp_path / "checkout"
    link.symlink_to("/mnt/c")
    mountinfo = MOUNTINFO + f"40 24 0:31 / {tmp_path.resolve()} rw - ext4 /dev/sdb rw\n"
    assert windows_drive_mount_refusal(link, WSL2_BANNER, mountinfo) is not None


@pytest.mark.parametrize("path,banner", [
    ("/home/me/software-factory", WSL2_BANNER),
    ("/mnt/wsl/shared", WSL2_BANNER),
    ("/mnt/c/anything", "Linux version 6.8.0-generic"),
    ("/mnt/cdrom", WSL2_BANNER),
])
def test_other_paths_and_non_wsl_kernels_are_not_refused(path, banner):
    assert windows_drive_mount_refusal(Path(path), banner, MOUNTINFO) is None


def test_the_host_commands_stop_on_a_windows_drive_mount(monkeypatch, tmp_path):
    monkeypatch.setattr(cli_env, "windows_drive_mount_refusal", lambda path: "on a Windows drive")
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli.main, ["init"])
    assert result.exit_code != 0 and "on a Windows drive" in result.output
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("bad", ["cwd", "repo_root", "secrets_dir"])
def test_every_path_the_stack_depends_on_is_checked_not_only_the_cwd(bad, monkeypatch, tmp_path):
    # cwd sits below the repo root, so a check on one of them cannot be satisfied by the other.
    root, cwd, home = tmp_path.resolve(), (tmp_path / "work" / "deep").resolve(), tmp_path.resolve() / "home"
    cwd.mkdir(parents=True)
    (root / "docker-compose.yml").touch()
    (root / ".env.example").touch()
    monkeypatch.setattr(cli_env.Path, "home", lambda: home)
    monkeypatch.chdir(cwd)
    flagged = {"cwd": cwd, "repo_root": root, "secrets_dir": home / ".software-factory"}[bad]
    monkeypatch.setattr(cli_env, "windows_drive_mount_refusal", lambda path: "on a Windows drive" if path == flagged else None)
    result = CliRunner().invoke(cli.main, ["init"])
    assert result.exit_code != 0 and "on a Windows drive" in result.output


def test_a_wsl2_kernel_whose_mounts_cannot_be_read_is_refused_not_assumed_fine():
    # "microsoft" in the banner means drvfs/9p can exist; with no mount table there is no proof the path is not on one.
    reason = windows_drive_mount_refusal(Path("/home/me/software-factory"), WSL2_BANNER, "")
    assert reason is not None and "mountinfo" in reason
