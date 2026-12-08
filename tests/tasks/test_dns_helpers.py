import json

import nextlevelapex.tasks.dns_helpers as dns
from nextlevelapex.core.task import Severity


def fake_run_factory(mapper):
    """Return an exact argv-to-result stub for the helper subprocess wrapper."""

    def _fake_run(cmd, timeout=5):
        _ = timeout
        key = " ".join(cmd)
        if key in mapper:
            return mapper[key]
        return (1, "", f"missing stub for: {key}")

    return _fake_run


def test_dnscrypt_proxy_healthy_over_udp_and_tcp(monkeypatch):
    monkeypatch.setattr(dns, "_cmd_exists", lambda name: name == "dig")
    mapping = {
        "dig +time=2 +tries=1 +short @127.0.0.1 -p 5053 example.com": (
            0,
            "93.184.216.34",
            "",
        ),
        "dig +tcp +time=2 +tries=1 +short @127.0.0.1 -p 5053 example.com": (
            0,
            "93.184.216.34",
            "",
        ),
    }
    monkeypatch.setattr(dns, "_run", fake_run_factory(mapping))

    result = dns.dnscrypt_proxy_status_check()

    assert result.success is True
    assert any(
        level == Severity.INFO and "over UDP and TCP" in message
        for level, message in result.messages
    )


def test_dnscrypt_proxy_fails_when_tcp_probe_fails(monkeypatch):
    monkeypatch.setattr(dns, "_cmd_exists", lambda name: name == "dig")
    mapping = {
        "dig +time=2 +tries=1 +short @127.0.0.1 -p 5053 example.com": (
            0,
            "93.184.216.34",
            "",
        ),
        "dig +tcp +time=2 +tries=1 +short @127.0.0.1 -p 5053 example.com": (
            9,
            "",
            "timeout",
        ),
    }
    monkeypatch.setattr(dns, "_run", fake_run_factory(mapping))

    result = dns.dnscrypt_proxy_status_check()

    assert result.success is False
    assert any(
        level == Severity.ERROR and "TCP DNS probe" in message for level, message in result.messages
    )


def test_dnscrypt_proxy_reports_missing_dig(monkeypatch):
    monkeypatch.setattr(dns, "_cmd_exists", lambda _name: False)

    result = dns.dnscrypt_proxy_status_check()

    assert result.success is False
    assert any(level == Severity.HINT for level, _message in result.messages)


def test_pihole_container_helper_happy_path(monkeypatch):
    inspect_json = json.dumps(
        [
            {
                "State": {
                    "Running": True,
                    "Health": {
                        "Status": "healthy",
                        "Log": [{"Status": "healthy", "ExitCode": 0, "Output": "ok"}],
                    },
                },
                "Config": {"Image": "pihole/pihole:latest"},
                "NetworkSettings": {"Networks": {"bridge": {}}},
                "HostConfig": {"RestartPolicy": {"Name": "always"}},
            }
        ]
    )
    monkeypatch.setattr(dns, "_engine_name", lambda: "docker")
    mapping = {
        "docker context show": (0, "colima", ""),
        "docker inspect pihole": (0, inspect_json, ""),
    }
    monkeypatch.setattr(dns, "_run", fake_run_factory(mapping))

    result = dns.pihole_status_check()

    assert result.success is True
    assert any(
        level == Severity.INFO and "Health: healthy" in message
        for level, message in result.messages
    )


def test_dns_sanity_flags_retired_host_daemon(monkeypatch):
    monkeypatch.setattr(dns.platform, "system", lambda: "Linux")
    mapping = {
        "ps aux": (0, "root 1 0 0 cloudflared --something\n", ""),
        "ss -tunlp": (
            0,
            'udp UNCONN 0 0 0.0.0.0:53 0.0.0.0:* users:(("dnsmasq"))',
            "",
        ),
    }
    monkeypatch.setattr(dns, "_run", fake_run_factory(mapping))

    result = dns.dns_sanity_check()

    assert result.success is False
    assert any(
        level == Severity.ERROR and "port 53" in message for level, message in result.messages
    )
