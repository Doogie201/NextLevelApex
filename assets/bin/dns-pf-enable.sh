#!/bin/sh
set -eu

# Own the component's PF enable reference without widening the child-policy
# guard. This root process consumes only fixed root-owned system paths.
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH
LC_ALL=C
export LC_ALL
umask 077

readonly SELF="/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh"
readonly ANCHOR_NAME="com.nextlevelapex.dns"
readonly ANCHOR_FILE="/etc/pf.anchors/com.nextlevelapex.dns"
readonly MAIN_FILE="/etc/pf.conf"
readonly TOKEN_FILE="/var/run/com.nextlevelapex.dns-pf.token"
readonly LOCK_FILE="/var/run/com.nextlevelapex.dns-pf-enable.lock"
readonly TAG="com.nextlevelapex.dns-pf-enable"

new_token=""
token_committed=false

log()
{
    /usr/bin/logger -t "$TAG" -- "$*"
}

# Invoked indirectly by the signal/exit trap.
# shellcheck disable=SC2317
release_uncommitted_token()
{
    if [ -n "$new_token" ] && [ "$token_committed" = false ]; then
        # A signal can arrive immediately after the atomic rename but before
        # the next shell assignment. Treat an exact safely persisted token as
        # committed so cleanup never publishes a token it has already released.
        persisted_metadata="$({
            /usr/bin/stat -f '%Su:%Sg:%Lp' "$TOKEN_FILE" 2>/dev/null
        } || true)"
        if [ -f "$TOKEN_FILE" ] && [ ! -L "$TOKEN_FILE" ] &&
            [ "$persisted_metadata" = "root:wheel:600" ] &&
            [ "$(/bin/cat "$TOKEN_FILE" 2>/dev/null || true)" = "$new_token" ]; then
            return
        fi
        if ! /sbin/pfctl -X "$new_token" >/dev/null 2>&1; then
            log "ERROR: could not release an uncommitted PF enable token"
        fi
    fi
}

fail()
{
    /usr/bin/printf 'ERROR: %s\n' "$*" >&2
    log "ERROR: $*"
    exit 1
}

trap release_uncommitted_token EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

[ "$(/usr/bin/id -u)" -eq 0 ] || fail "must run as root"

validate_root_file()
{
    candidate="$1"
    expected_mode="$2"
    [ -f "$candidate" ] || fail "missing root-owned file: $candidate"
    [ ! -L "$candidate" ] || fail "refusing symlinked file: $candidate"
    observed="$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$candidate")"
    [ "$observed" = "root:wheel:${expected_mode}" ] ||
        fail "unsafe file metadata for $candidate: $observed"
}

normalized_config()
{
    /usr/bin/sed \
        -e 's/[[:space:]]*#.*$//' \
        -e 's/^[[:space:]]*//' \
        -e 's/[[:space:]]*$//' "$1" |
        /usr/bin/awk 'NF'
}

validate_anchor_contract()
{
    expected_policy='pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.2 port 53 keep state (if-bound, tcp.first 8, tcp.established 8, tcp.closing 8, udp.first 8, udp.single 8, udp.multiple 8)
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 15053 keep state (if-bound, tcp.first 8, tcp.established 8, tcp.closing 8, udp.first 8, udp.single 8, udp.multiple 8)
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 5053 keep state (if-bound, tcp.first 8, tcp.established 8, tcp.closing 8, udp.first 8, udp.single 8, udp.multiple 8)
pass out quick on bridge100 inet proto { tcp udp } from any to 192.168.64.2 port 53 keep state (if-bound)
block return out quick on ! lo0 inet proto { tcp udp } from any to any port 53
block return out quick on ! lo0 inet6 proto { tcp udp } from any to any port 53'
    [ "$(normalized_config "$ANCHOR_FILE")" = "$expected_policy" ] ||
        fail "root-owned DNS child policy is not exact"
}

main_config_contract()
{
    /usr/bin/awk '
        {
            line=$0
            sub(/^[[:space:]]+/, "", line)
            sub(/[[:space:]]+$/, "", line)
            if (line == "anchor \"com.nextlevelapex.dns\"") {
                custom_filter++
                if (!custom_filter_line) custom_filter_line=NR
            } else if (line == "anchor \"com.apple/*\"") {
                apple_filter++
                if (!apple_filter_line) apple_filter_line=NR
            } else if (line == "rdr-anchor \"com.nextlevelapex.dns\"") {
                custom_rdr++
                if (!custom_rdr_line) custom_rdr_line=NR
            } else if (line == "rdr-anchor \"com.apple/*\"") {
                apple_rdr++
                if (!apple_rdr_line) apple_rdr_line=NR
            } else if (line == "load anchor \"com.nextlevelapex.dns\" from \"/etc/pf.anchors/com.nextlevelapex.dns\"") {
                custom_load++
            }
            if (index(line, "com.nextlevelapex.dns")) custom_references++
        }
        END {
            valid = custom_filter == 1 && apple_filter == 1 &&
                custom_filter_line < apple_filter_line && custom_load == 1 &&
                custom_rdr <= 1 && custom_references == 2 + custom_rdr
            if (custom_rdr == 1) {
                valid = valid && apple_rdr == 1 && custom_rdr_line < apple_rdr_line
            }
            exit(valid ? 0 : 1)
        }
    ' "$MAIN_FILE"
}

live_main_filter_contract()
{
    /usr/bin/awk '
        {
            line=$0
            sub(/^[[:space:]]+/, "", line)
            sub(/[[:space:]]+$/, "", line)
            if (line == "anchor \"com.nextlevelapex.dns\"" ||
                line == "anchor \"com.nextlevelapex.dns\" all") {
                custom++
                if (!custom_line) custom_line=NR
            }
            if (line == "anchor \"com.apple/*\"" ||
                line == "anchor \"com.apple/*\" all") {
                apple++
                if (!apple_line) apple_line=NR
            }
        }
        END { exit(custom == 1 && apple >= 1 && custom_line < apple_line ? 0 : 1) }
    '
}

prove_policy_ready()
{
    validate_root_file "$MAIN_FILE" 644
    validate_root_file "$ANCHOR_FILE" 644
    validate_anchor_contract
    /sbin/pfctl -vnf "$MAIN_FILE" >/dev/null 2>&1 ||
        fail "on-disk main PF configuration does not parse"
    main_config_contract || fail "on-disk main PF attachment contract is not exact"

    main_filter="$(/sbin/pfctl -sr 2>/dev/null)" ||
        fail "could not inspect the live main PF filter rules"
    /usr/bin/printf '%s\n' "$main_filter" | live_main_filter_contract ||
        fail "live main PF filter attachment is missing, duplicated, or late"

    desired="$(/sbin/pfctl -vnf "$ANCHOR_FILE" 2>/dev/null)" ||
        fail "could not normalize the DNS child policy"
    desired_filter="$({
        /usr/bin/printf '%s\n' "$desired" | /usr/bin/awk '/^(pass|block) /'
    } || true)"
    desired_nat="$({
        /usr/bin/printf '%s\n' "$desired" | /usr/bin/awk '/^(rdr|nat|binat) /'
    } || true)"
    live_filter="$(/sbin/pfctl -a "$ANCHOR_NAME" -sr 2>/dev/null || true)"
    live_nat="$(/sbin/pfctl -a "$ANCHOR_NAME" -sn 2>/dev/null || true)"
    if [ -z "$desired_filter" ] || [ -n "$desired_nat" ] ||
        [ "$live_filter" != "$desired_filter" ] || [ -n "$live_nat" ]; then
        fail "exact live DNS child filter with empty NAT is required before PF enable ownership"
    fi
}

token_in_references()
{
    wanted_token="$1"
    /sbin/pfctl -s References 2>/dev/null |
        /usr/bin/awk -v wanted="$wanted_token" '
            /^[[:space:]]*[0-9]+[[:space:]]/ {
                for (field=2; field<=NF; field++) {
                    if ($field == wanted) found=1
                }
            }
            END { exit(found ? 0 : 1) }
        '
}

validate_token_file_if_present()
{
    [ -e "$TOKEN_FILE" ] || [ -L "$TOKEN_FILE" ] || return 1
    validate_root_file "$TOKEN_FILE" 600
    stored_token="$(/bin/cat "$TOKEN_FILE")"
    case "$stored_token" in
        ""|*[!0-9]*) fail "PF enable token file is malformed" ;;
    esac
    token_in_references "$stored_token"
}

publish_token()
{
    token_value="$1"
    token_stage="${TOKEN_FILE}.$$"
    if [ -e "$token_stage" ] || [ -L "$token_stage" ]; then
        fail "unsafe PF token staging path exists"
    fi
    /usr/bin/printf '%s\n' "$token_value" >"$token_stage"
    /usr/sbin/chown root:wheel "$token_stage"
    /bin/chmod 0600 "$token_stage"
    /bin/mv -f "$token_stage" "$TOKEN_FILE"
    validate_root_file "$TOKEN_FILE" 600
    [ "$(/bin/cat "$TOKEN_FILE")" = "$token_value" ] ||
        fail "persisted PF enable token changed"
}

own_pf_enable_reference()
{
    prove_policy_ready

    if validate_token_file_if_present; then
        /sbin/pfctl -s info 2>/dev/null |
            /usr/bin/grep -Eq '^Status:[[:space:]]+Enabled' ||
            fail "validated PF ownership token exists but PF is disabled"
        log "validated existing PF enable ownership token"
        return 0
    fi

    enable_output="$(/sbin/pfctl -E 2>&1)" || fail "could not acquire PF enable reference"
    new_token="$({
        /usr/bin/printf '%s\n' "$enable_output" |
            /usr/bin/awk '$1 == "Token" && $2 == ":" {print $3; exit}'
    } || true)"
    case "$new_token" in
        ""|*[!0-9]*) fail "PF enabled without a valid ownership token" ;;
    esac

    prove_policy_ready
    /sbin/pfctl -s info 2>/dev/null |
        /usr/bin/grep -Eq '^Status:[[:space:]]+Enabled' ||
        fail "PF is not enabled after acquiring ownership"
    token_in_references "$new_token" ||
        fail "new PF ownership token is absent from kernel references"
    publish_token "$new_token"
    token_committed=true
    log "acquired and persisted PF enable ownership token"
}

prepare_lock_file()
{
    if [ -e "$LOCK_FILE" ] || [ -L "$LOCK_FILE" ]; then
        validate_root_file "$LOCK_FILE" 600
        return
    fi
    : >"$LOCK_FILE"
    /usr/sbin/chown root:wheel "$LOCK_FILE"
    /bin/chmod 0600 "$LOCK_FILE"
    validate_root_file "$LOCK_FILE" 600
}

case "${1:-}" in
    "")
        [ "$0" = "$SELF" ] || fail "must execute the installed root-owned PF enable owner"
        validate_root_file "$SELF" 755
        prepare_lock_file
        /usr/bin/lockf -s -t 10 -k "$LOCK_FILE" "$SELF" --locked ||
            fail "could not reconcile PF enable ownership under the kernel lock"
        ;;
    --locked)
        [ "$#" -eq 1 ] || fail "unexpected arguments"
        [ "$0" = "$SELF" ] || fail "lock worker path is not canonical"
        validate_root_file "$SELF" 755
        own_pf_enable_reference
        ;;
    *) fail "unexpected arguments" ;;
esac

exit 0
