# ~/Projects/NextLevelApex/nextlevelapex/core/config.py

import json
import sys
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema import Draft7Validator

from nextlevelapex.core.logger import LoggerProxy

try:
    schema_path = resources.files("nextlevelapex.schema").joinpath("config.v1.schema.json")
    with schema_path.open("r", encoding="utf-8") as f:
        SCHEMA = json.load(f)
except (json.JSONDecodeError, OSError) as e:
    # Log the error but we can't use LoggerProxy yet because it might not be fully initialized
    print(f"CRITICAL: Failed to load configuration schema: {e}", file=sys.stderr)
    raise RuntimeError(f"Application cannot start without a valid schema: {e}") from e

log = LoggerProxy(__name__)

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "nextlevelapex" / "config.json"
CANONICAL_DOH_METHOD = "host_dnscrypt_proxy"
LEGACY_DOH_METHODS = {"host_cloudflared", "pihole_builtin", "none"}

# Define a basic default structure in case the file is missing
# In a more robust version, this might be loaded from templates/default_config.json
# DEFAULT_CONFIG_DATA = {
#     "install_brew": True,
#     "update_brew_on_run": True,
#     "brew_formulae": [
#         "mise",
#         "docker",
#         "colima",
#         "jq",
#         "ollama",
#         "eza",
#         "bat",
#         "fd",
#         "ripgrep",
#         "zoxide",
#         "git-delta",
#         "zellij",
#         "fzf",
#     ],
#     "brew_casks": ["warp", "raycast", "font-meslo-lg-nerd-font"],
#     "mise_global_tools": {  # Tools managed by mise globally
#         "python": "3.11.9",  # Match .tool-versions used for dev env
#         "poetry": "1.8.2",  # Match .tool-versions
#         "node": "lts",
#         "rust": "stable",
#         "go": "1.22",  # Example, adjust as needed
#     },
#     "configure_shell_activation": True,  # For Mise/other tools if needed
#     "shell_config_file": "~/.zshrc",  # File to add activation lines to
#     "add_aliases": True,
#     "aliases": {
#         "lpm-on": "sudo powermetrics -q --lowpowermode on",
#         "lpm-off": "sudo powermetrics -q --lowpowermode off",
#     },
#     "setup_security": True,
#     # ... add placeholders for other sections: networking, ollama, etc.
# }

# grab the un-hooked "properties" validator
_default_properties = Draft7Validator.VALIDATORS["properties"]


def _set_defaults(validator, properties, instance, schema):
    """
    jsonschema hook: whenever a property has a 'default', insert it,
    then delegate to the original Draft7 `properties` validator.
    """
    # only apply to dicts
    if not isinstance(instance, dict):
        return
    # inject any defaults
    for prop, subschema in properties.items():
        if "default" in subschema:
            instance.setdefault(prop, subschema["default"])


# after


def _validate_properties(validator, properties, instance, schema):
    """
    Generator function to validate properties using the default properties validator.
    """
    yield from _default_properties(validator, properties, instance, schema)


def _deep_update(base: dict[str, Any], updates: dict[str, Any]) -> None:
    """
    Recursively update base with updates (mutates base).
    """
    for k, v in updates.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v


def migrate_legacy_dns_config(config: Any) -> bool:
    """Migrate retired or newly constrained DNS fields before strict validation.

    The old runtime enforced the host proxy even when ``doh_method`` contained one
    of the other legacy enum values. Mapping all legacy values to the one supported
    DNSCrypt Proxy path therefore preserves effective behavior. The user file is
    intentionally not rewritten as a side effect of loading it.
    """

    if not isinstance(config, dict):
        return False

    networking = config.get("networking")
    if not isinstance(networking, dict):
        return False

    changed = False
    doh_method = networking.get("doh_method")
    if doh_method is not None and doh_method != CANONICAL_DOH_METHOD:
        networking["doh_method"] = CANONICAL_DOH_METHOD
        changed = True

    canonical_networking = {
        "resolver_ip": "192.168.64.2",
        "system_resolver_ip": "127.0.0.2",
    }
    for key, value in canonical_networking.items():
        if key in networking and networking[key] != value:
            networking[key] = value
            changed = True

    canonical_nested: dict[str, dict[str, Any]] = {
        "pihole": {
            "upstream": "host.docker.internal#5053",
            "loopback_ip": "127.0.0.1",
            "loopback_port": 53053,
        },
        "dnscrypt_proxy_host_agent": {
            "enable": True,
            "listen_address": "127.0.0.1",
            "listen_port": 5053,
        },
        "coredns_host_agent": {
            "enable": True,
            "listen_address": "127.0.0.1",
            "listen_port": 15053,
            "required_version": "1.14.6",
        },
    }
    for section, values in canonical_nested.items():
        nested = networking.get(section)
        if not isinstance(nested, dict):
            continue
        for key, value in values.items():
            if key in nested and nested[key] != value:
                nested[key] = value
                changed = True

    legacy_agent = networking.pop("cloudflared_host_agent", None)
    if legacy_agent is not None:
        changed = True
        if "dnscrypt_proxy_host_agent" not in networking:
            # Cloudflared-specific binary, release, checksum, and upstream fields
            # are deliberately not transferable to DNSCrypt Proxy.
            migrated_agent: dict[str, Any] = {"enable": True}
            if isinstance(legacy_agent, dict):
                if legacy_agent.get("listen_address") == "127.0.0.1":
                    migrated_agent["listen_address"] = "127.0.0.1"
                if legacy_agent.get("listen_port") == 5053:
                    migrated_agent["listen_port"] = 5053
            networking["dnscrypt_proxy_host_agent"] = migrated_agent

    return changed


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """
    Loads and validates configuration against our JSON Schema.
    Fills in any missing properties with the schema’s own default values.
    """
    log.info(f"Attempting to load configuration from: {config_path}")

    # 1) Start with an empty dict
    config: dict[str, Any] = {}

    # 2) Build two validators:
    #    - inject_validator: uses _set_defaults to populate defaults
    #    - final_validator: pure Draft7Validator for actual validation
    validator_cls = jsonschema.validators.extend(
        jsonschema.Draft7Validator,
        {"properties": _set_defaults},
    )
    inject_validator = validator_cls(SCHEMA)
    final_validator = jsonschema.Draft7Validator(SCHEMA)

    # 3) Run through inject_validator to fill in schema defaults (no errors raised)
    for _ in inject_validator.iter_errors(config):
        pass

    # 4) Overlay user file if it exists
    if config_path.is_file():
        try:
            user_config = json.loads(config_path.read_text())
            if migrate_legacy_dns_config(user_config):
                log.warning(
                    "Migrated retired Cloudflared DNS settings to the canonical "
                    "DNSCrypt Proxy schema in memory."
                )
            # Validate the user’s partial config (and pick up any new defaults)
            final_validator.validate(user_config)
        except json.JSONDecodeError as e:
            log.error(f"Error parsing JSON: {e}")
            log.warning("Using schema defaults only.")
            return config
        except jsonschema.ValidationError as e:
            log.error(f"Configuration validation error: {e.message}")
            log.warning("Falling back to schema defaults.")
            return config

        # Merge user values onto our defaults
        _deep_update(config, user_config)

        # Now validate the merged config
        try:
            final_validator.validate(config)
        except jsonschema.ValidationError as e:
            log.error(f"Merged configuration failed schema validation: {e.message}")
            raise

        log.info("Configuration loaded and validated.")
        return config

    # 5) No user file: return just schema defaults
    log.warning(f"No config at {config_path}; using schema defaults.")
    return config


def generate_default_config(config_path: Path = DEFAULT_CONFIG_PATH) -> bool:
    if config_path.is_file():
        log.info("Config already exists; skipping.")
        return True

    config_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Ensure load_config logic has built-in defaults
        defaults = load_config(config_path)  # with no file → schema defaults
        config_path.write_text(json.dumps(defaults, indent=4))
        log.info("Default configuration file created.")
        return True
    except Exception as e:
        log.error(f"Failed to write default config: {e}")
        return False


# Example of how to add a command to generate config in main.py:
# @app.command()
# def generate_config(
#    force: Annotated[bool, typer.Option("--force", help="Overwrite existing config file.")] = False,
# ):
#    """Generates a default config file at ~/.config/nextlevelapex/config.json"""
#    config_path = DEFAULT_CONFIG_PATH
#    if force and config_path.is_file():
#        log.warning(f"Overwriting existing config file at {config_path}")
#        config_path.unlink()
#    if config_loader.generate_default_config(config_path):
#       typer.echo(f"Default config generated at {config_path}")
#    else:
#       typer.echo(f"Failed to generate config file.", err=True)
