#!/bin/sh
set -eu

PATH="/usr/bin:/bin:/usr/sbin:/sbin"
export PATH
umask 077

usage()
{
    printf '%s\n' \
        "Usage: dns-watchdog-reconcile.sh [--check|--install]" \
        "  --check    Compare repository assets with the installed watchdogs (default)." \
        "  --install  Back up and atomically install assets; does not reload launchd."
}

fail()
{
    printf 'dns-watchdog-reconcile: ERROR: %s\n' "$*" >&2
    exit 1
}

mode="${1:---check}"
case "$mode" in
    --check|--install) ;;
    -h|--help)
        usage
        exit 0
        ;;
    *)
        usage >&2
        exit 64
        ;;
esac

SCRIPT_DIR="$(
    CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P
)" || fail "could not resolve the asset directory"
readonly SCRIPT_DIR
ASSETS_DIR="$(dirname -- "$SCRIPT_DIR")"
readonly ASSETS_DIR
readonly SOURCE_HEALTH="$SCRIPT_DIR/dns-stack-healthcheck.sh"
readonly SOURCE_SELFHEAL="$SCRIPT_DIR/dns-stack-selfheal.sh"
readonly SOURCE_LEASE="$SCRIPT_DIR/nextlevelapex-dns-cutover-lease.sh"
readonly SOURCE_SUPERVISOR="$SCRIPT_DIR/nextlevelapex-dns-process-supervisor.sh"
readonly SOURCE_PLIST="$ASSETS_DIR/launch_agents/com.nextlevelapex.dns-health.plist.j2"
readonly SOURCE_SELFHEAL_PLIST="$ASSETS_DIR/launch_agents/com.nextlevelapex.dns-selfheal.plist.j2"
readonly SOURCE_FRONTDOOR_CONFIG="$ASSETS_DIR/coredns/Corefile-frontdoor"
readonly SOURCE_FRONTDOOR_PLIST="$ASSETS_DIR/launch_daemons/com.nextlevelapex.coredns-frontdoor.plist"
readonly SOURCE_ALIAS_PLIST="$ASSETS_DIR/launch_daemons/com.nextlevelapex.lo0-alias.plist"
readonly SOURCE_PF_ANCHOR="$ASSETS_DIR/pf/com.nextlevelapex.dns"
readonly SOURCE_PF_GUARD="$SCRIPT_DIR/dns-pf-ensure.sh"
readonly SOURCE_PF_GUARD_PLIST="$ASSETS_DIR/launch_daemons/com.nextlevelapex.dns-pf.plist"
readonly SOURCE_PF_ENABLE="$SCRIPT_DIR/dns-pf-enable.sh"
readonly SOURCE_PF_ENABLE_PLIST="$ASSETS_DIR/launch_daemons/com.nextlevelapex.dns-pf-enable.plist"
readonly INSTALL_ROOT="$HOME/Library/Application Support/NextLevelApex"
readonly INSTALL_BIN="$INSTALL_ROOT/bin"
readonly INSTALLED_HEALTH="$INSTALL_BIN/dns-stack-healthcheck.sh"
readonly INSTALLED_SELFHEAL="$INSTALL_BIN/dns-stack-selfheal.sh"
readonly INSTALLED_LEASE="$INSTALL_BIN/nextlevelapex-dns-cutover-lease.sh"
readonly INSTALLED_SUPERVISOR="$INSTALL_BIN/nextlevelapex-dns-process-supervisor.sh"
readonly INSTALLED_PLIST="$HOME/Library/LaunchAgents/com.nextlevelapex.dns-health.plist"
readonly INSTALLED_SELFHEAL_PLIST="$HOME/Library/LaunchAgents/com.nextlevelapex.dns-selfheal.plist"
readonly HEALTH_LOG="$HOME/Library/Logs/NextLevelApex/dns-health.launchd.log"
readonly SELFHEAL_LOG="$HOME/Library/Logs/NextLevelApex/dns-selfheal.launchd.log"
readonly CUTOVER_SENTINEL="$INSTALL_ROOT/.dns-cutover-in-progress"
readonly CUTOVER_OWNER_MARKER="nextlevelapex-dns-cutover"
readonly CUTOVER_MAX_LEASE_SECONDS=7200
readonly FRONTDOOR_ROOT="/Library/Application Support/NextLevelApex/coredns-frontdoor"
readonly INSTALLED_FRONTDOOR_BIN="$FRONTDOOR_ROOT/coredns"
readonly INSTALLED_FRONTDOOR_CONFIG="$FRONTDOOR_ROOT/Corefile"
readonly INSTALLED_FRONTDOOR_PLIST="/Library/LaunchDaemons/com.nextlevelapex.coredns-frontdoor.plist"
readonly INSTALLED_ALIAS_PLIST="/Library/LaunchDaemons/com.nextlevelapex.lo0-alias.plist"
readonly FRONTDOOR_BIN_SHA256="b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
readonly INSTALLED_PF_ANCHOR="/etc/pf.anchors/com.nextlevelapex.dns"
readonly INSTALLED_PF_GUARD="/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh"
readonly INSTALLED_PF_GUARD_PLIST="/Library/LaunchDaemons/com.nextlevelapex.dns-pf.plist"
readonly INSTALLED_PF_ENABLE="/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh"
readonly INSTALLED_PF_ENABLE_PLIST="/Library/LaunchDaemons/com.nextlevelapex.dns-pf-enable.plist"
readonly PF_ENABLE_TOKEN_FILE="/var/run/com.nextlevelapex.dns-pf.token"
# BEGIN GENERATED DNS SOURCE PINS
# Run scripts/sync_dns_contracts.py --write after editing canonical assets.
readonly SOURCE_FRONTDOOR_CONFIG_SHA256="3dafa298f24e6aa97d11e4970b92b3bd188bede11c371e3e035ebeed3989be98"
readonly SOURCE_FRONTDOOR_PLIST_SHA256="9f5e70889c963c0a7feb91c305bb7a3dcca77b55a3c3f81bb3ae35b2018086ad"
readonly SOURCE_ALIAS_PLIST_SHA256="dc0d9a143cda606944f2417a5bb1483410b3979ebd6e80bcd81d0d18ac88f65e"
readonly SOURCE_PF_ANCHOR_SHA256="0cffd4b9cfcc695f6f2ed40b514268e41930d705ee1cf8448e3b8f46946fd260"
readonly SOURCE_PF_GUARD_SHA256="00bed6818ef8fb24fb40fb1b4f560be72b50bd51026d3ba5d9680d43448d8997"
readonly SOURCE_PF_GUARD_PLIST_SHA256="ab440eccc4ca21370b8d2ab9b68ccc95fdfb8e27a35e4feea6a9469556189057"
readonly SOURCE_PF_ENABLE_SHA256="abc570fd567703c7ef3424f0f58a19d628f42aa6860a0b5a624f1afc511abb62"
readonly SOURCE_PF_ENABLE_PLIST_SHA256="a636ca5c906ead126d470f099345fe86f7f80e2acf78aae755f2162516aa5d77"
# END GENERATED DNS SOURCE PINS

TEMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/nlx-dns-watchdog.XXXXXX")" ||
    fail "could not create a private staging directory"
readonly TEMP_DIR
readonly RENDERED_PLIST="$TEMP_DIR/com.nextlevelapex.dns-health.plist"
readonly RENDERED_SELFHEAL_PLIST="$TEMP_DIR/com.nextlevelapex.dns-selfheal.plist"
INSTALL_TRANSACTION_ACTIVE=false
INSTALL_ROLLBACK_FAILED=false
HEALTH_STAGE=""
SELFHEAL_STAGE=""
LEASE_STAGE=""
SUPERVISOR_STAGE=""
PLIST_STAGE=""
SELFHEAL_PLIST_STAGE=""

cleanup()
{
    cleanup_status=$?
    trap - EXIT HUP INT TERM
    if [ "$INSTALL_TRANSACTION_ACTIVE" = "true" ]; then
        if ! rollback_install_transaction; then
            INSTALL_ROLLBACK_FAILED=true
            printf '%s\n' \
                "dns-watchdog-reconcile: CRITICAL: install failed and the prior installed set could not be fully restored" >&2
        else
            printf '%s\n' \
                "dns-watchdog-reconcile: install failed; prior installed set restored" >&2
        fi
    fi
    for cleanup_stage in "$HEALTH_STAGE" "$SELFHEAL_STAGE" "$LEASE_STAGE" \
        "$SUPERVISOR_STAGE" "$PLIST_STAGE" "$SELFHEAL_PLIST_STAGE"; do
        [ -n "$cleanup_stage" ] && rm -f -- "$cleanup_stage"
    done
    rm -rf -- "$TEMP_DIR"
    if [ "$INSTALL_ROLLBACK_FAILED" = "true" ]; then
        exit 70
    fi
    exit "$cleanup_status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

for source_file in "$SOURCE_HEALTH" "$SOURCE_SELFHEAL" "$SOURCE_LEASE" "$SOURCE_SUPERVISOR" \
    "$SOURCE_PLIST" "$SOURCE_SELFHEAL_PLIST" \
    "$SOURCE_FRONTDOOR_CONFIG" "$SOURCE_FRONTDOOR_PLIST" "$SOURCE_ALIAS_PLIST" \
    "$SOURCE_PF_ANCHOR" "$SOURCE_PF_GUARD" "$SOURCE_PF_GUARD_PLIST" \
    "$SOURCE_PF_ENABLE" "$SOURCE_PF_ENABLE_PLIST"; do
    if [ ! -f "$source_file" ] || [ -L "$source_file" ]; then
        fail "missing or unsafe source asset: $source_file"
    fi
done

sed_escape()
{
    printf '%s' "$1" | sed 's/[&|\\]/\\&/g'
}

health_path_escaped="$(sed_escape "$INSTALLED_HEALTH")"
supervisor_path_escaped="$(sed_escape "$INSTALLED_SUPERVISOR")"
working_directory_escaped="$(sed_escape "$HOME")"
log_path_escaped="$(sed_escape "$HEALTH_LOG")"
selfheal_path_escaped="$(sed_escape "$INSTALLED_SELFHEAL")"
selfheal_log_path_escaped="$(sed_escape "$SELFHEAL_LOG")"
sed \
    -e "s|{{ HEALTHCHECK_PATH }}|${health_path_escaped}|g" \
    -e "s|{{ SUPERVISOR_PATH }}|${supervisor_path_escaped}|g" \
    -e "s|{{ WORKING_DIRECTORY }}|${working_directory_escaped}|g" \
    -e "s|{{ LOG_PATH }}|${log_path_escaped}|g" \
    "$SOURCE_PLIST" > "$RENDERED_PLIST"
plutil -lint "$RENDERED_PLIST" >/dev/null ||
    fail "rendered health LaunchAgent is not a valid plist"
sed \
    -e "s|{{ SELFHEAL_PATH }}|${selfheal_path_escaped}|g" \
    -e "s|{{ SUPERVISOR_PATH }}|${supervisor_path_escaped}|g" \
    -e "s|{{ WORKING_DIRECTORY }}|${working_directory_escaped}|g" \
    -e "s|{{ LOG_PATH }}|${selfheal_log_path_escaped}|g" \
    "$SOURCE_SELFHEAL_PLIST" > "$RENDERED_SELFHEAL_PLIST"
plutil -lint "$RENDERED_SELFHEAL_PLIST" >/dev/null ||
    fail "rendered self-heal LaunchAgent is not a valid plist"

require_safe_target()
{
    target="$1"
    if [ -L "$target" ]; then
        fail "refusing symlink target: $target"
    fi
    if [ -e "$target" ] && [ ! -f "$target" ]; then
        fail "refusing non-regular target: $target"
    fi
}

sha256()
{
    shasum -a 256 "$1" | awk '{print $1}'
}

# BEGIN GENERATED DNS SOURCE CHECKS
# Run scripts/sync_dns_contracts.py --write after editing canonical assets.
check_generated_source_hashes()
{
    [ "$(sha256 "$SOURCE_FRONTDOOR_CONFIG")" = "$SOURCE_FRONTDOOR_CONFIG_SHA256" ] ||
        fail "generated source hash drift: SOURCE_FRONTDOOR_CONFIG; run scripts/sync_dns_contracts.py --write"
    [ "$(sha256 "$SOURCE_FRONTDOOR_PLIST")" = "$SOURCE_FRONTDOOR_PLIST_SHA256" ] ||
        fail "generated source hash drift: SOURCE_FRONTDOOR_PLIST; run scripts/sync_dns_contracts.py --write"
    [ "$(sha256 "$SOURCE_ALIAS_PLIST")" = "$SOURCE_ALIAS_PLIST_SHA256" ] ||
        fail "generated source hash drift: SOURCE_ALIAS_PLIST; run scripts/sync_dns_contracts.py --write"
    [ "$(sha256 "$SOURCE_PF_ANCHOR")" = "$SOURCE_PF_ANCHOR_SHA256" ] ||
        fail "generated source hash drift: SOURCE_PF_ANCHOR; run scripts/sync_dns_contracts.py --write"
    [ "$(sha256 "$SOURCE_PF_GUARD")" = "$SOURCE_PF_GUARD_SHA256" ] ||
        fail "generated source hash drift: SOURCE_PF_GUARD; run scripts/sync_dns_contracts.py --write"
    [ "$(sha256 "$SOURCE_PF_GUARD_PLIST")" = "$SOURCE_PF_GUARD_PLIST_SHA256" ] ||
        fail "generated source hash drift: SOURCE_PF_GUARD_PLIST; run scripts/sync_dns_contracts.py --write"
    [ "$(sha256 "$SOURCE_PF_ENABLE")" = "$SOURCE_PF_ENABLE_SHA256" ] ||
        fail "generated source hash drift: SOURCE_PF_ENABLE; run scripts/sync_dns_contracts.py --write"
    [ "$(sha256 "$SOURCE_PF_ENABLE_PLIST")" = "$SOURCE_PF_ENABLE_PLIST_SHA256" ] ||
        fail "generated source hash drift: SOURCE_PF_ENABLE_PLIST; run scripts/sync_dns_contracts.py --write"
}
check_generated_source_hashes
# END GENERATED DNS SOURCE CHECKS

test_cutover_lease()
{
    [ -f "$CUTOVER_SENTINEL" ] && [ ! -L "$CUTOVER_SENTINEL" ] || return 1
    [ "$(stat -f %Su "$CUTOVER_SENTINEL" 2>/dev/null || true)" = "$(id -un)" ] &&
        [ "$(stat -f %Lp "$CUTOVER_SENTINEL" 2>/dev/null || true)" = "600" ] ||
        return 1
    lease_values="$(
        awk -F= '
            {
                line_count++
                if (NF != 2) {
                    invalid=1
                    next
                }
                if ($1 == "version" && !seen_version++) version=$2
                else if ($1 == "owner_pid" && !seen_owner_pid++) owner_pid=$2
                else if ($1 == "owner_started_epoch" && !seen_owner_started++) owner_started=$2
                else if ($1 == "lease_token" && !seen_token++) token=$2
                else if ($1 == "created_epoch" && !seen_created++) created=$2
                else if ($1 == "expires_epoch" && !seen_expires++) expires=$2
                else invalid=1
            }
            END {
                valid = line_count == 6 &&
                    seen_version == 1 &&
                    seen_owner_pid == 1 &&
                    seen_owner_started == 1 &&
                    seen_token == 1 &&
                    seen_created == 1 &&
                    seen_expires == 1 &&
                    !invalid
                if (!valid) exit 1
                print version, owner_pid, owner_started, token, created, expires
            }
        ' "$CUTOVER_SENTINEL"
    )" || return 1
    set -f
    # shellcheck disable=SC2086
    set -- $lease_values
    set +f
    [ "$#" -eq 6 ] || return 1
    lease_version="$1"
    lease_owner_pid="$2"
    lease_owner_started="$3"
    lease_token="$4"
    lease_created="$5"
    lease_expires="$6"
    [ "$lease_version" = "1" ] || return 1
    case "$lease_owner_pid:$lease_owner_started:$lease_created:$lease_expires" in
        *[!0-9:]*|:*|*::*|*:) return 1 ;;
    esac
    case "$lease_token" in
        *[!0-9a-f]*|"") return 1 ;;
    esac
    [ "${#lease_token}" -ge 32 ] && [ "${#lease_token}" -le 64 ] || return 1
    [ "${NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID:-}" = "$lease_owner_pid" ] &&
        [ "${NEXTLEVELAPEX_DNS_CUTOVER_TOKEN:-}" = "$lease_token" ] ||
        return 1
    lease_now="$(date +%s)"
    [ "$lease_owner_started" -le "$lease_created" ] &&
        [ "$lease_created" -le $(( lease_now + 30 )) ] &&
        [ "$lease_expires" -gt "$lease_created" ] &&
        [ "$lease_expires" -ge "$lease_now" ] &&
        [ $(( lease_expires - lease_created )) -le "$CUTOVER_MAX_LEASE_SECONDS" ] &&
        [ $(( lease_now - lease_owner_started )) -le "$CUTOVER_MAX_LEASE_SECONDS" ] ||
        return 1
    lease_mtime="$(stat -f %m "$CUTOVER_SENTINEL" 2>/dev/null || printf '0')"
    case "$lease_mtime" in
        *[!0-9]*|"") return 1 ;;
    esac
    lease_mtime_delta=$(( lease_mtime - lease_created ))
    [ "$lease_mtime_delta" -lt 0 ] &&
        lease_mtime_delta=$(( -lease_mtime_delta ))
    [ "$lease_mtime_delta" -le 30 ] || return 1
    kill -0 "$lease_owner_pid" 2>/dev/null || return 1
    lease_owner_lstart="$(LC_ALL=C ps -p "$lease_owner_pid" -o lstart= 2>/dev/null || true)"
    lease_actual_started="$(
        LC_ALL=C date -j -f '%a %b %e %T %Y' "$lease_owner_lstart" '+%s' 2>/dev/null ||
            true
    )"
    [ "$lease_actual_started" = "$lease_owner_started" ] || return 1
    lease_owner_command="$(ps -p "$lease_owner_pid" -o command= 2>/dev/null || true)"
    printf '%s' "$lease_owner_command" | grep -Fq "$CUTOVER_OWNER_MARKER" &&
        printf '%s' "$lease_owner_command" | grep -Fq "$lease_token"
}

check_script()
{
    source_file="$1"
    installed_file="$2"
    label="$3"

    require_safe_target "$installed_file"
    [ -f "$installed_file" ] || fail "$label is not installed"
    [ "$(stat -f %Su "$installed_file")" = "$(id -un)" ] ||
        fail "$label is not owned by the current user"
    [ "$(stat -f %Lp "$installed_file")" = "700" ] ||
        fail "$label mode is not 700"
    cmp -s "$source_file" "$installed_file" ||
        fail "$label content drift: source=$(sha256 "$source_file") installed=$(sha256 "$installed_file")"
}

check_plist()
{
    require_safe_target "$INSTALLED_PLIST"
    [ -f "$INSTALLED_PLIST" ] || fail "health LaunchAgent is not installed"
    [ "$(stat -f %Su "$INSTALLED_PLIST")" = "$(id -un)" ] ||
        fail "health LaunchAgent is not owned by the current user"
    [ "$(stat -f %Lp "$INSTALLED_PLIST")" = "644" ] ||
        fail "health LaunchAgent mode is not 644"
    plutil -lint "$INSTALLED_PLIST" >/dev/null ||
        fail "installed health LaunchAgent is invalid"
    cmp -s "$RENDERED_PLIST" "$INSTALLED_PLIST" ||
        fail "health LaunchAgent content differs from the rendered source asset"
    [ "$(plutil -extract Label raw -o - "$INSTALLED_PLIST")" = "com.nextlevelapex.dns-health" ] ||
        fail "health LaunchAgent label mismatch"
    [ "$(plutil -extract ProgramArguments.0 raw -o - "$INSTALLED_PLIST")" = "$INSTALLED_SUPERVISOR" ] ||
        fail "health LaunchAgent supervisor mismatch"
    [ "$(plutil -extract ProgramArguments.1 raw -o - "$INSTALLED_PLIST")" = "--timeout" ] ||
        fail "health LaunchAgent timeout flag mismatch"
    [ "$(plutil -extract ProgramArguments.2 raw -o - "$INSTALLED_PLIST")" = "270" ] ||
        fail "health LaunchAgent hard deadline mismatch"
    [ "$(plutil -extract ProgramArguments.3 raw -o - "$INSTALLED_PLIST")" = "--" ] ||
        fail "health LaunchAgent command separator mismatch"
    [ "$(plutil -extract ProgramArguments.4 raw -o - "$INSTALLED_PLIST")" = "/bin/zsh" ] ||
        fail "health LaunchAgent interpreter mismatch"
    [ "$(plutil -extract ProgramArguments.5 raw -o - "$INSTALLED_PLIST")" = "$INSTALLED_HEALTH" ] ||
        fail "health LaunchAgent script path mismatch"
    [ "$(plutil -extract StartInterval raw -o - "$INSTALLED_PLIST")" = "300" ] ||
        fail "health LaunchAgent interval mismatch"
}

check_selfheal_plist()
{
    require_safe_target "$INSTALLED_SELFHEAL_PLIST"
    [ -f "$INSTALLED_SELFHEAL_PLIST" ] || fail "self-heal LaunchAgent is not installed"
    [ "$(stat -f %Su "$INSTALLED_SELFHEAL_PLIST")" = "$(id -un)" ] ||
        fail "self-heal LaunchAgent is not owned by the current user"
    [ "$(stat -f %Lp "$INSTALLED_SELFHEAL_PLIST")" = "644" ] ||
        fail "self-heal LaunchAgent mode is not 644"
    plutil -lint "$INSTALLED_SELFHEAL_PLIST" >/dev/null ||
        fail "installed self-heal LaunchAgent is invalid"
    cmp -s "$RENDERED_SELFHEAL_PLIST" "$INSTALLED_SELFHEAL_PLIST" ||
        fail "self-heal LaunchAgent content differs from the rendered source asset"
    [ "$(plutil -extract Label raw -o - "$INSTALLED_SELFHEAL_PLIST")" = "com.nextlevelapex.dns-selfheal" ] ||
        fail "self-heal LaunchAgent label mismatch"
    [ "$(plutil -extract ProgramArguments.0 raw -o - "$INSTALLED_SELFHEAL_PLIST")" = "$INSTALLED_SUPERVISOR" ] ||
        fail "self-heal LaunchAgent supervisor mismatch"
    [ "$(plutil -extract ProgramArguments.1 raw -o - "$INSTALLED_SELFHEAL_PLIST")" = "--timeout" ] ||
        fail "self-heal LaunchAgent timeout flag mismatch"
    [ "$(plutil -extract ProgramArguments.2 raw -o - "$INSTALLED_SELFHEAL_PLIST")" = "300" ] ||
        fail "self-heal LaunchAgent hard deadline mismatch"
    [ "$(plutil -extract ProgramArguments.3 raw -o - "$INSTALLED_SELFHEAL_PLIST")" = "--" ] ||
        fail "self-heal LaunchAgent command separator mismatch"
    [ "$(plutil -extract ProgramArguments.4 raw -o - "$INSTALLED_SELFHEAL_PLIST")" = "/bin/zsh" ] ||
        fail "self-heal LaunchAgent interpreter mismatch"
    [ "$(plutil -extract ProgramArguments.5 raw -o - "$INSTALLED_SELFHEAL_PLIST")" = "$INSTALLED_SELFHEAL" ] ||
        fail "self-heal LaunchAgent script path mismatch"
}

check_root_asset()
{
    source_file="$1"
    installed_file="$2"
    expected_mode="$3"
    label="$4"

    require_safe_target "$installed_file"
    [ -f "$installed_file" ] || fail "$label is not installed"
    [ "$(stat -f %Su "$installed_file")" = "root" ] ||
        fail "$label is not root-owned"
    [ "$(stat -f %Sg "$installed_file")" = "wheel" ] ||
        fail "$label group is not wheel"
    [ "$(stat -f %Lp "$installed_file")" = "$expected_mode" ] ||
        fail "$label mode is not $expected_mode"
    cmp -s "$source_file" "$installed_file" ||
        fail "$label content drift: source=$(sha256 "$source_file") installed=$(sha256 "$installed_file")"
}

check_root_frontdoor()
{
    require_safe_target "$INSTALLED_FRONTDOOR_BIN"
    [ -f "$INSTALLED_FRONTDOOR_BIN" ] || fail "root frontdoor binary is not installed"
    if [ "$(stat -f %Su "$INSTALLED_FRONTDOOR_BIN")" != "root" ] ||
        [ "$(stat -f %Sg "$INSTALLED_FRONTDOOR_BIN")" != "wheel" ] ||
        [ "$(stat -f %Lp "$INSTALLED_FRONTDOOR_BIN")" != "555" ]; then
        fail "root frontdoor binary ownership or mode is unsafe"
    fi
    [ "$(sha256 "$INSTALLED_FRONTDOOR_BIN")" = "$FRONTDOOR_BIN_SHA256" ] ||
        fail "root frontdoor binary hash mismatch"
    check_root_asset "$SOURCE_FRONTDOOR_CONFIG" "$INSTALLED_FRONTDOOR_CONFIG" 644 \
        "root frontdoor Corefile"
    check_root_asset "$SOURCE_FRONTDOOR_PLIST" "$INSTALLED_FRONTDOOR_PLIST" 644 \
        "root frontdoor LaunchDaemon"
    check_root_asset "$SOURCE_ALIAS_PLIST" "$INSTALLED_ALIAS_PLIST" 644 \
        "loopback alias LaunchDaemon"
}

check_root_pf_assets()
{
    check_root_asset "$SOURCE_PF_ANCHOR" "$INSTALLED_PF_ANCHOR" 644 \
        "PF child anchor"
    check_root_asset "$SOURCE_PF_GUARD" "$INSTALLED_PF_GUARD" 755 \
        "PF root guard"
    check_root_asset "$SOURCE_PF_GUARD_PLIST" "$INSTALLED_PF_GUARD_PLIST" 644 \
        "PF root guard LaunchDaemon"
    check_root_asset "$SOURCE_PF_ENABLE" "$INSTALLED_PF_ENABLE" 755 \
        "PF enable-token owner"
    check_root_asset "$SOURCE_PF_ENABLE_PLIST" "$INSTALLED_PF_ENABLE_PLIST" 644 \
        "PF enable-token owner LaunchDaemon"
    check_pf_enable_token_reference
}

check_pf_enable_token_reference()
{
    require_safe_target "$PF_ENABLE_TOKEN_FILE"
    [ -f "$PF_ENABLE_TOKEN_FILE" ] || fail "PF enable ownership token is absent"
    if [ "$(stat -f %Su "$PF_ENABLE_TOKEN_FILE")" != "root" ] ||
        [ "$(stat -f %Sg "$PF_ENABLE_TOKEN_FILE")" != "wheel" ] ||
        [ "$(stat -f %Lp "$PF_ENABLE_TOKEN_FILE")" != "600" ]; then
        fail "PF enable ownership token metadata is unsafe"
    fi
    token="$(sudo -n /bin/cat "$PF_ENABLE_TOKEN_FILE" 2>/dev/null)" ||
        fail "PF enable ownership token is not readable through exact sudo policy"
    case "$token" in
        ""|*[!0-9]*) fail "PF enable ownership token is not one decimal token" ;;
    esac
    token_lines="$(
        sudo -n /bin/cat "$PF_ENABLE_TOKEN_FILE" 2>/dev/null |
            awk 'END { print NR }'
    )" || fail "PF enable ownership token line count is unreadable"
    [ "$token_lines" = "1" ] || fail "PF enable ownership token is not exactly one line"
    references="$(sudo -n /sbin/pfctl -s References 2>/dev/null)" ||
        fail "PF references are not readable through exact sudo policy"
    printf '%s\n' "$references" |
        awk -v wanted="$token" '
            /^[[:space:]]*[0-9]+[[:space:]]/ {
                for (field=2; field<=NF; field++) {
                    if ($field == wanted) found=1
                }
            }
            END { exit(found ? 0 : 1) }
        ' || fail "persisted PF enable token is absent from live kernel references"
}

check_pf_enable_loaded_state()
{
    enable_state="$(launchctl print system/com.nextlevelapex.dns-pf-enable 2>/dev/null)" ||
        fail "PF enable-token owner LaunchDaemon is not loaded"
    enable_path="$(
        printf '%s\n' "$enable_state" |
            sed -n 's/^[[:space:]]*path = //p' |
            head -n 1
    )"
    enable_program="$(
        printf '%s\n' "$enable_state" |
            sed -n 's/^[[:space:]]*program = //p' |
            head -n 1
    )"
    enable_arguments="$(
        printf '%s\n' "$enable_state" |
            awk '
                /^[[:space:]]*arguments = \{$/ { active=1; next }
                active && /^[[:space:]]*\}$/ { exit }
                active { sub(/^[[:space:]]*/, ""); if (length) print }
            '
    )"
    enable_interval="$(
        printf '%s\n' "$enable_state" |
            sed -n 's/^[[:space:]]*run interval = \([0-9][0-9]*\) seconds$/\1/p' |
            head -n 1
    )"
    [ "$enable_path" = "$INSTALLED_PF_ENABLE_PLIST" ] ||
        fail "loaded PF enable-token owner plist path is stale"
    [ "$enable_program" = "$INSTALLED_PF_ENABLE" ] ||
        fail "loaded PF enable-token owner program is stale"
    [ "$enable_arguments" = "$INSTALLED_PF_ENABLE" ] ||
        fail "loaded PF enable-token owner arguments are stale"
    [ "$enable_interval" = "300" ] ||
        fail "loaded PF enable-token owner interval is stale"
    printf '%s\n' "$enable_state" |
        grep -Eq '^[[:space:]]*(state = running|last exit code = 0)$' ||
        fail "loaded PF enable-token owner is neither running nor last-successful"
}

check_selfheal_loaded_state()
{
    selfheal_state="$(launchctl print "gui/$(id -u)/com.nextlevelapex.dns-selfheal" 2>/dev/null)" ||
        fail "self-heal LaunchAgent is not loaded"
    selfheal_loaded_path="$(
        printf '%s\n' "$selfheal_state" |
            sed -n 's/^[[:space:]]*path = //p' |
            head -n 1
    )"
    selfheal_loaded_program="$(
        printf '%s\n' "$selfheal_state" |
            sed -n 's/^[[:space:]]*program = //p' |
            head -n 1
    )"
    selfheal_loaded_arguments="$(
        printf '%s\n' "$selfheal_state" |
            awk '
                /^[[:space:]]*arguments = \{$/ { active=1; next }
                active && /^[[:space:]]*\}$/ { exit }
                active { sub(/^[[:space:]]*/, ""); if (length) print }
            '
    )"
    selfheal_expected_arguments="$(printf '%s\n%s\n%s\n%s\n%s\n%s' \
        "$INSTALLED_SUPERVISOR" "--timeout" "300" "--" "/bin/zsh" \
        "$INSTALLED_SELFHEAL")"
    selfheal_loaded_working_directory="$(
        printf '%s\n' "$selfheal_state" |
            sed -n 's/^[[:space:]]*working directory = //p' |
            head -n 1
    )"
    selfheal_loaded_stdout="$(
        printf '%s\n' "$selfheal_state" |
            sed -n 's/^[[:space:]]*stdout path = //p' |
            head -n 1
    )"
    selfheal_loaded_stderr="$(
        printf '%s\n' "$selfheal_state" |
            sed -n 's/^[[:space:]]*stderr path = //p' |
            head -n 1
    )"
    selfheal_loaded_path_env="$(
        printf '%s\n' "$selfheal_state" |
            awk '
                /^[[:space:]]*environment = \{$/ { active=1; next }
                active && /^[[:space:]]*\}$/ { exit }
                active && /^[[:space:]]*PATH => / {
                    sub(/^[[:space:]]*PATH => /, "")
                    print
                    exit
                }
            '
    )"

    [ "$selfheal_loaded_path" = "$INSTALLED_SELFHEAL_PLIST" ] ||
        fail "loaded self-heal LaunchAgent plist path is stale"
    [ "$selfheal_loaded_program" = "$INSTALLED_SUPERVISOR" ] ||
        fail "loaded self-heal LaunchAgent program is stale"
    [ "$selfheal_loaded_arguments" = "$selfheal_expected_arguments" ] ||
        fail "loaded self-heal LaunchAgent arguments are stale"
    [ "$selfheal_loaded_working_directory" = "$HOME" ] ||
        fail "loaded self-heal LaunchAgent working directory is stale"
    if [ "$selfheal_loaded_stdout" != "$SELFHEAL_LOG" ] ||
        [ "$selfheal_loaded_stderr" != "$SELFHEAL_LOG" ]; then
        fail "loaded self-heal LaunchAgent log paths are stale"
    fi
    [ "$selfheal_loaded_path_env" = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" ] ||
        fail "loaded self-heal LaunchAgent PATH is stale"
}

check_system_job_loaded_state()
{
    system_label="$1"
    system_plist="$2"
    system_program="$3"
    system_expected_arguments="$4"
    system_expected_interval="$5"
    system_state_requirement="$6"
    system_state="$(launchctl print "system/$system_label" 2>/dev/null)" ||
        fail "$system_label LaunchDaemon is not loaded"
    system_loaded_path="$(
        printf '%s\n' "$system_state" |
            sed -n 's/^[[:space:]]*path = //p' |
            head -n 1
    )"
    system_loaded_program="$(
        printf '%s\n' "$system_state" |
            sed -n 's/^[[:space:]]*program = //p' |
            head -n 1
    )"
    system_loaded_arguments="$(
        printf '%s\n' "$system_state" |
            awk '
                /^[[:space:]]*arguments = \{$/ { active=1; next }
                active && /^[[:space:]]*\}$/ { exit }
                active { sub(/^[[:space:]]*/, ""); if (length) print }
            '
    )"
    system_loaded_interval="$(
        printf '%s\n' "$system_state" |
            sed -n 's/^[[:space:]]*run interval = \([0-9][0-9]*\) seconds$/\1/p' |
            head -n 1
    )"

    [ "$system_loaded_path" = "$system_plist" ] ||
        fail "$system_label loaded plist path is stale"
    [ "$system_loaded_program" = "$system_program" ] ||
        fail "$system_label loaded program is stale"
    [ "$system_loaded_arguments" = "$system_expected_arguments" ] ||
        fail "$system_label loaded arguments are stale"
    [ "$system_loaded_interval" = "$system_expected_interval" ] ||
        fail "$system_label loaded interval is stale"
    case "$system_state_requirement" in
        running)
            printf '%s\n' "$system_state" |
                grep -Eq '^[[:space:]]*state = running$' ||
                fail "$system_label is not running"
            ;;
        running-or-success)
            printf '%s\n' "$system_state" |
                grep -Eq '^[[:space:]]*(state = running|last exit code = 0)$' ||
                fail "$system_label is neither running nor last-successful"
            ;;
        *) fail "internal state requirement is invalid for $system_label" ;;
    esac
}

check_root_loaded_state()
{
    frontdoor_arguments="$(printf '%s\n%s\n%s' \
        "$INSTALLED_FRONTDOOR_BIN" "-conf" "$INSTALLED_FRONTDOOR_CONFIG")"
    alias_command='/sbin/ifconfig lo0 | /usr/bin/grep -q "inet 127.0.0.2 " || /sbin/ifconfig lo0 alias 127.0.0.2 up'
    alias_arguments="$(printf '%s\n%s\n%s' "/bin/sh" "-c" "$alias_command")"

    check_system_job_loaded_state \
        "com.nextlevelapex.coredns-frontdoor" "$INSTALLED_FRONTDOOR_PLIST" \
        "$INSTALLED_FRONTDOOR_BIN" "$frontdoor_arguments" "" "running"
    check_system_job_loaded_state \
        "com.nextlevelapex.lo0-alias" "$INSTALLED_ALIAS_PLIST" "/bin/sh" \
        "$alias_arguments" "300" "running-or-success"
    check_system_job_loaded_state \
        "com.nextlevelapex.dns-pf" "$INSTALLED_PF_GUARD_PLIST" \
        "$INSTALLED_PF_GUARD" "$INSTALLED_PF_GUARD" "300" "running-or-success"
}

report_hashes()
{
    printf 'WATCHDOG_ASSETS=ok HEALTH_SHA256=%s SELFHEAL_SHA256=%s LEASE_SHA256=%s SUPERVISOR_SHA256=%s PLIST_SHA256=%s SELFHEAL_PLIST_SHA256=%s FRONTDOOR_BIN_SHA256=%s FRONTDOOR_CONFIG_SHA256=%s PF_ANCHOR_SHA256=%s PF_GUARD_SHA256=%s PF_GUARD_PLIST_SHA256=%s PF_ENABLE_SHA256=%s PF_ENABLE_PLIST_SHA256=%s\n' \
        "$(sha256 "$INSTALLED_HEALTH")" \
        "$(sha256 "$INSTALLED_SELFHEAL")" \
        "$(sha256 "$INSTALLED_LEASE")" \
        "$(sha256 "$INSTALLED_SUPERVISOR")" \
        "$(sha256 "$INSTALLED_PLIST")" \
        "$(sha256 "$INSTALLED_SELFHEAL_PLIST")" \
        "$(sha256 "$INSTALLED_FRONTDOOR_BIN")" \
        "$(sha256 "$INSTALLED_FRONTDOOR_CONFIG")" \
        "$(sha256 "$INSTALLED_PF_ANCHOR")" \
        "$(sha256 "$INSTALLED_PF_GUARD")" \
        "$(sha256 "$INSTALLED_PF_GUARD_PLIST")" \
        "$(sha256 "$INSTALLED_PF_ENABLE")" \
        "$(sha256 "$INSTALLED_PF_ENABLE_PLIST")"
}

check_content()
{
    check_script "$SOURCE_HEALTH" "$INSTALLED_HEALTH" "health watchdog"
    check_script "$SOURCE_SELFHEAL" "$INSTALLED_SELFHEAL" "self-heal watchdog"
    check_script "$SOURCE_LEASE" "$INSTALLED_LEASE" "cutover lease wrapper"
    check_script "$SOURCE_SUPERVISOR" "$INSTALLED_SUPERVISOR" "health process supervisor"
    check_plist
    check_selfheal_plist
    check_root_frontdoor
    check_root_pf_assets
}

check_loaded_state()
{
    if command -v launchctl >/dev/null 2>&1; then
        loaded_state="$(launchctl print "gui/$(id -u)/com.nextlevelapex.dns-health" 2>/dev/null)" ||
            fail "health LaunchAgent is not loaded"
        loaded_path="$(
            printf '%s\n' "$loaded_state" |
                sed -n 's/^[[:space:]]*path = //p' |
                head -n 1
        )"
        loaded_program="$(
            printf '%s\n' "$loaded_state" |
                sed -n 's/^[[:space:]]*program = //p' |
                head -n 1
        )"
        loaded_arguments="$(
            printf '%s\n' "$loaded_state" |
                awk '
                    /^[[:space:]]*arguments = \{$/ { in_arguments = 1; next }
                    in_arguments && /^[[:space:]]*\}$/ { exit }
                    in_arguments {
                        sub(/^[[:space:]]*/, "")
                        if (length) print
                    }
                '
        )"
        expected_arguments="$(printf '%s\n%s\n%s\n%s\n%s\n%s' \
            "$INSTALLED_SUPERVISOR" "--timeout" "270" "--" "/bin/zsh" \
            "$INSTALLED_HEALTH")"
        loaded_working_directory="$(
            printf '%s\n' "$loaded_state" |
                sed -n 's/^[[:space:]]*working directory = //p' |
                head -n 1
        )"
        loaded_stdout="$(
            printf '%s\n' "$loaded_state" |
                sed -n 's/^[[:space:]]*stdout path = //p' |
                head -n 1
        )"
        loaded_stderr="$(
            printf '%s\n' "$loaded_state" |
                sed -n 's/^[[:space:]]*stderr path = //p' |
                head -n 1
        )"
        loaded_path_env="$(
            printf '%s\n' "$loaded_state" |
                awk '
                    /^[[:space:]]*environment = \{$/ { in_environment = 1; next }
                    in_environment && /^[[:space:]]*\}$/ { exit }
                    in_environment && /^[[:space:]]*PATH => / {
                        sub(/^[[:space:]]*PATH => /, "")
                        print
                        exit
                    }
                '
        )"
        loaded_interval="$(
            printf '%s\n' "$loaded_state" |
                sed -n 's/^[[:space:]]*run interval = \([0-9][0-9]*\) seconds$/\1/p' |
                head -n 1
        )"

        [ "$loaded_path" = "$INSTALLED_PLIST" ] ||
            fail "loaded health LaunchAgent plist path is stale"
        [ "$loaded_program" = "$INSTALLED_SUPERVISOR" ] ||
            fail "loaded health LaunchAgent program is stale"
        [ "$loaded_arguments" = "$expected_arguments" ] ||
            fail "loaded health LaunchAgent arguments are stale"
        [ "$loaded_working_directory" = "$HOME" ] ||
            fail "loaded health LaunchAgent working directory is stale"
        if [ "$loaded_stdout" != "$HEALTH_LOG" ] ||
            [ "$loaded_stderr" != "$HEALTH_LOG" ]; then
            fail "loaded health LaunchAgent log paths are stale"
        fi
        [ "$loaded_path_env" = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" ] ||
            fail "loaded health LaunchAgent PATH is stale"
        [ "$loaded_interval" = "300" ] ||
            fail "loaded health LaunchAgent interval is stale"
        printf '%s\n' "$loaded_state" |
            grep -Eq '^[[:space:]]*(state = running|last exit code = 0)$' ||
            fail "loaded health LaunchAgent is neither running nor last-successful"
        check_selfheal_loaded_state
        check_root_loaded_state
        check_pf_enable_loaded_state
    fi
}

if [ "$mode" = "--check" ]; then
    check_content
    check_loaded_state
    report_hashes
    exit 0
fi

test_cutover_lease ||
    fail "--install requires a live canonical cutover lease"

# A user-watchdog update is safe only while the independent privileged
# recovery plane is already exact and loaded. Prove it before creating a
# preimage or touching an installed target, then prove it again inside the
# rollback transaction after the final rename.
check_root_frontdoor
check_root_pf_assets
check_root_loaded_state
check_pf_enable_loaded_state

for directory in "$INSTALL_ROOT" "$INSTALL_BIN" "$HOME/Library/LaunchAgents"; do
    [ ! -L "$directory" ] || fail "refusing symlink directory: $directory"
done
mkdir -p "$INSTALL_BIN" "$HOME/Library/LaunchAgents"

timestamp="$(date -u '+%Y%m%dT%H%M%SZ')"
backup_dir="$INSTALL_ROOT/backups/watchdog-reconcile-${timestamp}"
[ ! -e "$backup_dir" ] || fail "backup path already exists: $backup_dir"
mkdir -p "$backup_dir"

for target in "$INSTALLED_HEALTH" "$INSTALLED_SELFHEAL" "$INSTALLED_LEASE" \
    "$INSTALLED_SUPERVISOR" "$INSTALLED_PLIST" "$INSTALLED_SELFHEAL_PLIST"; do
    require_safe_target "$target"
    backup_name="$(basename -- "$target")"
    if [ -f "$target" ]; then
        cp -p "$target" "$backup_dir/$backup_name"
        cmp -s "$target" "$backup_dir/$backup_name" ||
            fail "backup validation failed for $target"
    else
        : > "$backup_dir/.absent-$backup_name"
        chmod 600 "$backup_dir/.absent-$backup_name"
    fi
done

stage_install()
{
    source_file="$1"
    target="$2"
    mode_bits="$3"
    stage="$4"

    if [ -e "$stage" ] || [ -L "$stage" ]; then
        fail "unsafe staging path exists: $stage"
    fi
    install -m "$mode_bits" "$source_file" "$stage"
    cmp -s "$source_file" "$stage" ||
        fail "staging validation failed for $target"
}

restore_installed_target()
{
    restore_target="$1"
    restore_name="$(basename -- "$restore_target")"
    restore_backup="$backup_dir/$restore_name"
    restore_absent="$backup_dir/.absent-$restore_name"
    restore_stage="${restore_target}.rollback.$$"

    [ ! -L "$restore_target" ] &&
        { [ ! -e "$restore_target" ] || [ -f "$restore_target" ]; } ||
        return 1
    [ ! -e "$restore_stage" ] && [ ! -L "$restore_stage" ] || return 1
    if [ -f "$restore_backup" ] && [ ! -L "$restore_backup" ]; then
        cp -p "$restore_backup" "$restore_stage" || return 1
        cmp -s "$restore_backup" "$restore_stage" || return 1
        mv -f "$restore_stage" "$restore_target" || return 1
        cmp -s "$restore_backup" "$restore_target" || return 1
        return 0
    fi
    [ -f "$restore_absent" ] && [ ! -L "$restore_absent" ] || return 1
    rm -f -- "$restore_target"
    [ ! -e "$restore_target" ] && [ ! -L "$restore_target" ]
}

rollback_install_transaction()
{
    rollback_status=0
    restore_installed_target "$INSTALLED_HEALTH" || rollback_status=1
    restore_installed_target "$INSTALLED_SELFHEAL" || rollback_status=1
    restore_installed_target "$INSTALLED_LEASE" || rollback_status=1
    restore_installed_target "$INSTALLED_SUPERVISOR" || rollback_status=1
    restore_installed_target "$INSTALLED_PLIST" || rollback_status=1
    restore_installed_target "$INSTALLED_SELFHEAL_PLIST" || rollback_status=1
    [ "$rollback_status" -eq 0 ]
}

HEALTH_STAGE="${INSTALLED_HEALTH}.tmp.$$"
SELFHEAL_STAGE="${INSTALLED_SELFHEAL}.tmp.$$"
LEASE_STAGE="${INSTALLED_LEASE}.tmp.$$"
SUPERVISOR_STAGE="${INSTALLED_SUPERVISOR}.tmp.$$"
PLIST_STAGE="${INSTALLED_PLIST}.tmp.$$"
SELFHEAL_PLIST_STAGE="${INSTALLED_SELFHEAL_PLIST}.tmp.$$"
stage_install "$SOURCE_HEALTH" "$INSTALLED_HEALTH" 700 "$HEALTH_STAGE"
stage_install "$SOURCE_SELFHEAL" "$INSTALLED_SELFHEAL" 700 "$SELFHEAL_STAGE"
stage_install "$SOURCE_LEASE" "$INSTALLED_LEASE" 700 "$LEASE_STAGE"
stage_install "$SOURCE_SUPERVISOR" "$INSTALLED_SUPERVISOR" 700 "$SUPERVISOR_STAGE"
stage_install "$RENDERED_PLIST" "$INSTALLED_PLIST" 644 "$PLIST_STAGE"
stage_install "$RENDERED_SELFHEAL_PLIST" "$INSTALLED_SELFHEAL_PLIST" 644 \
    "$SELFHEAL_PLIST_STAGE"

commit_staged_target()
{
    commit_stage="$1"
    commit_target="$2"
    test_cutover_lease ||
        fail "cutover lease was lost before installed-file mutation"
    mv -f "$commit_stage" "$commit_target"
}

INSTALL_TRANSACTION_ACTIVE=true
commit_staged_target "$SUPERVISOR_STAGE" "$INSTALLED_SUPERVISOR"
commit_staged_target "$SELFHEAL_STAGE" "$INSTALLED_SELFHEAL"
commit_staged_target "$LEASE_STAGE" "$INSTALLED_LEASE"
commit_staged_target "$SELFHEAL_PLIST_STAGE" "$INSTALLED_SELFHEAL_PLIST"
commit_staged_target "$PLIST_STAGE" "$INSTALLED_PLIST"
commit_staged_target "$HEALTH_STAGE" "$INSTALLED_HEALTH"
check_content
check_root_loaded_state
check_pf_enable_loaded_state
INSTALL_TRANSACTION_ACTIVE=false
report_hashes
printf 'WATCHDOG_INSTALL=complete BACKUP=%s LAUNCHD_RELOAD=not_performed ACTIVATION=required\n' \
    "$backup_dir"
