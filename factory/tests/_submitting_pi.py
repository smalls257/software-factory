"""A pi stand-in that hands its report over the way the shared submit server does: by writing it to
the output file the runner names, never as prose the runner has to parse."""

from pathlib import Path

from factory.agents.backends.pi import PIResult


def submitting_pi(report_text: str, seen: dict | None = None):
    def run_pi_direct(**kwargs):
        if seen is not None:
            seen.update(kwargs)
        output = Path(kwargs["output_file"])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report_text)
        return PIResult(text="Submitted.", tokens=1, status="completed", returncode=0, raw_stderr="")
    return run_pi_direct


def host_runs_unisolated(monkeypatch) -> None:
    # The runner pre-creates the output directory as the agent user under unix_user isolation.
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
