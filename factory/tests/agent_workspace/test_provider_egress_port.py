"""A provider URL without a port allows its scheme's port only, not both web ports of that host (F-03)."""
import pytest

from factory.agent_workspace._envelope import provider_egress_host


@pytest.mark.parametrize("url,expected", [
    ("http://box.lan/v1", "box.lan:80"),
    ("https://box.lan/v1", "box.lan:443"),
    ("http://box.lan:8081/v1", "box.lan:8081"),
])
def test_the_entry_names_the_port_the_url_will_use(url, expected):
    assert provider_egress_host({"OPENAI_BASE_URL": url}) == expected
