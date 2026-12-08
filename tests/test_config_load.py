import json
from pathlib import Path

from nextlevelapex.core.config import load_config, migrate_legacy_dns_config


def test_load_generated_config(tmp_path: Path):
    config_path = tmp_path / "config.json"
    config_data = {
        "script_behavior": {},
        "system": {},
        "security": {},
        "homebrew": {"formulae": [], "casks": []},
        "developer_tools": {},
        "networking": {},
        "local_ai": {},
        "automation_agents": {},
        "optional_apps": {},
    }
    config_path.write_text(json.dumps(config_data))
    result = load_config(config_path)
    assert isinstance(result, dict)
    assert "system" in result


def test_migrate_legacy_dns_config_preserves_effective_canonical_path():
    config = {
        "script_behavior": {"update_brew_on_run": False},
        "networking": {
            "doh_method": "pihole_builtin",
            "cloudflared_host_agent": {
                "enable": False,
                "binary_path": "/opt/homebrew/bin/cloudflared",
                "listen_address": "127.0.0.1",
                "listen_port": 5053,
                "upstreams": ["https://1.1.1.1/dns-query"],
            },
        },
    }

    changed = migrate_legacy_dns_config(config)

    assert changed is True
    assert config["script_behavior"]["update_brew_on_run"] is False
    assert config["networking"]["doh_method"] == "host_dnscrypt_proxy"
    assert "cloudflared_host_agent" not in config["networking"]
    assert config["networking"]["dnscrypt_proxy_host_agent"] == {
        "enable": True,
        "listen_address": "127.0.0.1",
        "listen_port": 5053,
    }


def test_load_config_migrates_before_strict_validation_without_rewriting_user_file(
    tmp_path: Path,
):
    config_path = tmp_path / "config.json"
    legacy = {
        "script_behavior": {"update_brew_on_run": False},
        "system": {},
        "security": {},
        "homebrew": {"formulae": [], "casks": []},
        "developer_tools": {},
        "networking": {
            "enable": True,
            "doh_method": "host_cloudflared",
            "cloudflared_host_agent": {"enable": True},
        },
        "local_ai": {},
        "automation_agents": {},
        "optional_apps": {},
    }
    config_path.write_text(json.dumps(legacy), encoding="utf-8")

    result = load_config(config_path)

    assert result["script_behavior"]["update_brew_on_run"] is False
    assert result["networking"]["doh_method"] == "host_dnscrypt_proxy"
    assert result["networking"]["dnscrypt_proxy_host_agent"]["enable"] is True
    assert json.loads(config_path.read_text(encoding="utf-8")) == legacy


def test_migration_preserves_explicit_dnscrypt_proxy_settings():
    config = {
        "networking": {
            "doh_method": "host_cloudflared",
            "cloudflared_host_agent": {"listen_port": 5053},
            "dnscrypt_proxy_host_agent": {
                "binary_path": "/custom/dnscrypt-proxy",
            },
        }
    }

    assert migrate_legacy_dns_config(config) is True
    assert config["networking"]["dnscrypt_proxy_host_agent"] == {
        "binary_path": "/custom/dnscrypt-proxy"
    }


def test_load_config_canonicalizes_constrained_dns_fields_without_losing_unrelated_settings(
    tmp_path: Path,
):
    config_path = tmp_path / "config.json"
    config = {
        "script_behavior": {"update_brew_on_run": False},
        "system": {},
        "security": {},
        "homebrew": {"formulae": [], "casks": []},
        "developer_tools": {
            "docker_runtime": {
                "provider": "colima",
                "colima": {"cpu": 6},
            }
        },
        "networking": {
            "resolver_ip": "10.0.0.53",
            "system_resolver_ip": "10.0.0.1",
            "doh_method": "unexpected-legacy-value",
            "pihole": {
                "upstream": "1.1.1.1",
                "loopback_ip": "0.0.0.0",
                "loopback_port": 5300,
                "custom_blacklist": ["telemetry.example"],
            },
            "dnscrypt_proxy_host_agent": {
                "enable": False,
                "listen_address": "0.0.0.0",
                "listen_port": 5353,
            },
            "coredns_host_agent": {
                "enable": False,
                "listen_address": "0.0.0.0",
                "listen_port": 53,
                "required_version": "1.11.1",
            },
        },
        "local_ai": {},
        "automation_agents": {},
        "optional_apps": {},
    }
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = load_config(config_path)

    assert result["script_behavior"]["update_brew_on_run"] is False
    assert result["developer_tools"]["docker_runtime"]["colima"]["cpu"] == 6
    assert result["networking"]["resolver_ip"] == "192.168.64.2"
    assert result["networking"]["system_resolver_ip"] == "127.0.0.2"
    assert result["networking"]["doh_method"] == "host_dnscrypt_proxy"
    assert result["networking"]["pihole"]["upstream"] == "host.docker.internal#5053"
    assert result["networking"]["pihole"]["loopback_ip"] == "127.0.0.1"
    assert result["networking"]["pihole"]["loopback_port"] == 53053
    assert result["networking"]["pihole"]["custom_blacklist"] == ["telemetry.example"]
    assert result["networking"]["dnscrypt_proxy_host_agent"]["enable"] is True
    assert result["networking"]["dnscrypt_proxy_host_agent"]["listen_address"] == "127.0.0.1"
    assert result["networking"]["dnscrypt_proxy_host_agent"]["listen_port"] == 5053
    assert result["networking"]["coredns_host_agent"]["enable"] is True
    assert result["networking"]["coredns_host_agent"]["listen_address"] == "127.0.0.1"
    assert result["networking"]["coredns_host_agent"]["listen_port"] == 15053
    assert result["networking"]["coredns_host_agent"]["required_version"] == "1.14.6"
