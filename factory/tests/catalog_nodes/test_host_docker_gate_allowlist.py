"""F-20: the compose gate permits known-safe keys instead of denying known-bad ones.

Each case is a way a template author could reach the host that a denylist of the obvious
options misses; the allowlist must refuse every one of them.
"""
import pytest

from factory.catalog_nodes._host_docker_gate import compose_violations

SAFE = """\
services:
  app:
    image: demo:1
    user: "65534:65534"
    mem_limit: 512m
"""


@pytest.mark.parametrize("fragment", [
    "    env_file: [/etc/factory/secrets.env]\n",
    "    extra_hosts: ['metadata:169.254.169.254']\n",
    "    security_opt: ['seccomp:unconfined']\n",
    "    security_opt: ['apparmor:unconfined']\n",
    "    sysctls: {net.ipv4.ip_forward: 1}\n",
    "    volumes_from: [container:other]\n",
    "    network_mode: container:other\n",
    "    extends: {file: /etc/other.yml, service: x}\n",
    "    cgroup_parent: /\n",
    "    ports: ['8080:80']\n",
    "    ports: ['0.0.0.0:8080:80']\n",
    "    secrets: [host_secret]\n",
    "    configs: [host_config]\n",
    "    build: {context: /}\n",
])
def test_a_service_key_or_value_outside_the_allowlist_is_refused(fragment):
    assert compose_violations(SAFE + fragment)


@pytest.mark.parametrize("extra", [
    "include: [/etc/other-compose.yml]\n",
    "secrets: {host_secret: {file: /etc/shadow}}\n",
    "configs: {host_config: {file: /etc/passwd}}\n",
    "volumes:\n  data:\n    driver_opts: {type: none, o: bind, device: /}\n",
    "volumes:\n  data:\n    external: true\n",
    "networks:\n  lan:\n    driver: host\n",
    "networks:\n  lan:\n    external: true\n",
])
def test_a_top_level_section_that_can_reach_the_host_is_refused(extra):
    assert compose_violations(SAFE + extra)


def test_a_named_volume_defined_plainly_is_fine():
    assert compose_violations(SAFE + "    volumes:\n      - data:/data\nvolumes:\n  data:\n") == []


def test_loopback_published_ports_and_container_only_ports_are_fine():
    assert compose_violations(SAFE + "    ports: ['127.0.0.1:8080:80', '9000']\n") == []
    assert compose_violations(SAFE + "    expose: ['80']\n") == []


def test_the_no_new_privileges_option_is_fine():
    assert compose_violations(SAFE + "    security_opt: ['no-new-privileges:true']\n    cap_drop: [ALL]\n") == []
