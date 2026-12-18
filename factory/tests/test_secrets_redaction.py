import io
import logging

from factory.secrets.redaction import install_redaction_filter


def test_redaction_masks_known_secret_values():
    logger = logging.getLogger("test.redact")
    logger.handlers.clear()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

    install_redaction_filter(logger, secret_values=["hunter2", "ssh-rsa AAAA"])

    logger.info("config uses hunter2 and key ssh-rsa AAAA for auth")
    out = stream.getvalue()
    assert "hunter2" not in out
    assert "ssh-rsa AAAA" not in out
    assert "***REDACTED***" in out


def test_redaction_is_noop_when_no_secrets():
    logger = logging.getLogger("test.redact.none")
    logger.handlers.clear()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    install_redaction_filter(logger, secret_values=[])
    logger.info("no secrets here")
    assert stream.getvalue().strip() == "no secrets here"
