#!/bin/sh
set -eu

# This process runs as root. Keep every executable and input it consumes on a
# root-owned system path; do not inspect, source, or execute anything from a
# user's home directory or Homebrew prefix here.
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH

readonly ANCHOR_NAME="com.nextlevelapex.dns"
readonly ANCHOR_FILE="/etc/pf.anchors/com.nextlevelapex.dns"
readonly MODE_FILE="/var/run/com.nextlevelapex.dns-pf.mode"
readonly TAG="com.nextlevelapex.dns-pf"

log()
{
    /usr/bin/logger -t "$TAG" -- "$*"
}

fail()
{
    /usr/bin/printf 'ERROR: %s\n' "$*" >&2
    log "ERROR: $*"
    exit 1
}

[ "$(/usr/bin/id -u)" -eq 0 ] || fail "must run as root"

normalized_config()
{
    /usr/bin/sed \
        -e 's/[[:space:]]*#.*$//' \
        -e 's/^[[:space:]]*//' \
        -e 's/[[:space:]]*$//' "$1" |
        /usr/bin/awk 'NF'
}

validate_root_file()
{
    candidate="$1"
    [ -f "$candidate" ] || fail "missing root-owned file: $candidate"
    [ ! -L "$candidate" ] || fail "refusing symlinked file: $candidate"
    owner="$(/usr/bin/stat -f '%Su:%Sg' "$candidate")"
    mode="$(/usr/bin/stat -f '%Lp' "$candidate")"
    [ "$owner" = "root:wheel" ] || fail "unsafe file owner for $candidate: $owner"
    case "$mode" in
        600|640|644) ;;
        *) fail "unsafe file mode for $candidate: $mode" ;;
    esac
}

validate_policy_contract()
{
    candidate="$1"
    expected_policy='pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.2 port 53 keep state (if-bound, tcp.first 8, tcp.established 8, tcp.closing 8, udp.first 8, udp.single 8, udp.multiple 8)
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 15053 keep state (if-bound, tcp.first 8, tcp.established 8, tcp.closing 8, udp.first 8, udp.single 8, udp.multiple 8)
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 5053 keep state (if-bound, tcp.first 8, tcp.established 8, tcp.closing 8, udp.first 8, udp.single 8, udp.multiple 8)
pass out quick on bridge100 inet proto { tcp udp } from any to 192.168.64.2 port 53 keep state (if-bound)
block return out quick on ! lo0 inet proto { tcp udp } from any to any port 53
block return out quick on ! lo0 inet6 proto { tcp udp } from any to any port 53'
    [ "$(normalized_config "$candidate")" = "$expected_policy" ] ||
        fail "root-owned DNS child policy is not the exact front-door policy"

    parsed_policy="$(/sbin/pfctl -vnf "$candidate" 2>/dev/null)" ||
        fail "DNS child policy syntax validation failed"
    parsed_rdr="$({
        /usr/bin/printf '%s\n' "$parsed_policy" |
            /usr/bin/awk '/^(rdr|nat|binat) /'
    } || true)"
    [ -z "$parsed_rdr" ] || fail "DNS child policy must have an empty NAT ruleset"
}

main_filter_attachment_ok()
{
    /usr/bin/awk -v anchor_name="$ANCHOR_NAME" '
        BEGIN {
            wanted = "anchor \"" anchor_name "\""
        }
        {
            line=$0
            sub(/^[[:space:]]+/, "", line)
            sub(/[[:space:]]+$/, "", line)
            if (line == wanted || line == wanted " all") count++
        }
        END { exit(count == 1 ? 0 : 1) }
    '
}

write_observed_mode()
{
    old_umask="$(umask)"
    umask 077
    mode_stage="${MODE_FILE}.$$"
    if ! {
        /usr/bin/printf '%s\n' 'frontdoor' >"$mode_stage" &&
            /usr/sbin/chown root:wheel "$mode_stage" &&
            /bin/chmod 0600 "$mode_stage" &&
            /bin/mv -f "$mode_stage" "$MODE_FILE"
    }; then
        /bin/rm -f "$mode_stage"
        umask "$old_umask"
        fail "could not publish observed PF mode"
    fi
    umask "$old_umask"
}

validate_root_file "$ANCHOR_FILE"
validate_policy_contract "$ANCHOR_FILE"

main_filter_rules="$(/sbin/pfctl -sr 2>/dev/null)" ||
    fail "could not inspect the live main PF filter ruleset"
if ! /usr/bin/printf '%s\n' "$main_filter_rules" |
    main_filter_attachment_ok; then
    fail "live main PF filter attachment is missing or duplicated; refusing to reload /etc/pf.conf"
fi

desired_rules="$(/sbin/pfctl -vnf "$ANCHOR_FILE" 2>/dev/null)" ||
    fail "could not normalize the DNS child policy"
desired_filter_rules="$({
    /usr/bin/printf '%s\n' "$desired_rules" |
        /usr/bin/awk '/^(pass|block) /'
} || true)"
desired_rdr_rules="$({
    /usr/bin/printf '%s\n' "$desired_rules" |
        /usr/bin/awk '/^(rdr|nat|binat) /'
} || true)"
[ -n "$desired_filter_rules" ] || fail "normalized DNS child filter policy is empty"
[ -z "$desired_rdr_rules" ] || fail "normalized DNS child NAT policy is not empty"

live_filter_rules="$(/sbin/pfctl -a "$ANCHOR_NAME" -sr 2>/dev/null || true)"
live_rdr_rules="$(/sbin/pfctl -a "$ANCHOR_NAME" -sn 2>/dev/null || true)"

if [ "$live_filter_rules" != "$desired_filter_rules" ] ||
    [ -n "$live_rdr_rules" ]; then
    # This is the guard's only PF mutation. Loading a root-owned file into its
    # own child anchor atomically replaces that child's filter and NAT rules;
    # it never reloads the global ruleset, enables PF, or touches another anchor.
    /sbin/pfctl -a "$ANCHOR_NAME" -f "$ANCHOR_FILE" >/dev/null ||
        fail "could not repair the DNS child anchor"

    repaired_filter_rules="$(/sbin/pfctl -a "$ANCHOR_NAME" -sr 2>/dev/null)" ||
        fail "could not inspect the repaired DNS child filter rules"
    repaired_rdr_rules="$(/sbin/pfctl -a "$ANCHOR_NAME" -sn 2>/dev/null)" ||
        fail "could not inspect the repaired DNS child NAT rules"
    [ "$repaired_filter_rules" = "$desired_filter_rules" ] ||
        fail "repaired DNS child filter rules are not exact"
    [ -z "$repaired_rdr_rules" ] ||
        fail "repaired DNS child NAT rules are not empty"
    log "repaired fixed front-door DNS child policy"
fi

/sbin/pfctl -s info 2>/dev/null |
    /usr/bin/grep -Eq '^Status:[[:space:]]+Enabled' ||
    fail "PF is disabled; the separate enable-token owner must restore enforcement"

write_observed_mode
exit 0
