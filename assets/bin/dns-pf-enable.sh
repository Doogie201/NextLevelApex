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
readonly REPAIR_DIR="/var/backups/com.nextlevelapex.dns-pf-attachment"

new_token=""
token_committed=false
repair_pending=false
repair_disk_changed=false
repair_live_changed=false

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

# Recovery is intentionally narrower than PF's grammar: unknown main rules
# require an operator, never an automatic rewrite of a VPN or another policy.
disk_attachment_state()
{
    if main_config_contract; then
        printf '%s\n' present
    elif [ "$(normalized_config "$MAIN_FILE")" = 'scrub-anchor "com.apple/*"
nat-anchor "com.apple/*"
rdr-anchor "com.apple/*"
dummynet-anchor "com.apple/*"
anchor "com.apple/*"
load anchor "com.apple" from "/etc/pf.anchors/com.apple"' ]; then
        printf '%s\n' missing
    else
        return 1
    fi
}

live_attachment_state()
{
    /usr/bin/awk '
        /^scrub-anchor "com.apple\/\*" all fragment reassemble$/ {next}
        /^scrub-anchor "com.apple.internet-sharing" all fragment reassemble$/ {next}
        /^anchor "com.apple.internet-sharing" all$/ {next}
        /^anchor "com.nextlevelapex.dns" all$/ {custom++; if (apple) bad=1; next}
        /^anchor "com.apple\/\*" all$/ {apple++; next}
        {bad=1}
        END {
            if (bad || apple != 1 || custom > 1) exit 1
            print (custom == 1 ? "present" : "missing")
        }
    '
}

rollback_attachment()
{
    [ "$repair_pending" = true ] || return 0
    rollback_ok=true
    # Never overwrite a concurrent, unrecognized policy change during rollback.
    if [ "$repair_live_changed" = true ]; then
        current="$(/sbin/pfctl -sr 2>/dev/null)" || current=unreadable
        if [ "$current" = "$(cat "$REPAIR_DIR/filter.after")" ] ||
           [ "$current" = "$(cat "$REPAIR_DIR/filter.before")" ]; then
            /sbin/pfctl -R -f "$REPAIR_DIR/filter.before" >/dev/null 2>&1 || rollback_ok=false
        else
            rollback_ok=false
        fi
        # Keep an already-loaded canonical child: detaching it restores main
        # behavior without racing the separate child guard or clearing states.
    fi
    if [ "$repair_disk_changed" = true ]; then
        if /usr/bin/cmp -s "$MAIN_FILE" "$REPAIR_DIR/main.after" ||
           /usr/bin/cmp -s "$MAIN_FILE" "$REPAIR_DIR/main.before"; then
            /usr/bin/install -o root -g wheel -m 644 "$REPAIR_DIR/main.before" "$MAIN_FILE" || rollback_ok=false
        else
            rollback_ok=false
        fi
    fi
    [ "$(/sbin/pfctl -sr 2>/dev/null)" = "$(cat "$REPAIR_DIR/filter.before")" ] || rollback_ok=false
    [ "$(/sbin/pfctl -sn 2>/dev/null)" = "$(cat "$REPAIR_DIR/nat.before")" ] || rollback_ok=false
    /usr/bin/cmp -s "$MAIN_FILE" "$REPAIR_DIR/main.before" || rollback_ok=false
    printf 'failed rollback_ok=%s\n' "$rollback_ok" > "$REPAIR_DIR/status"
    log "attachment_repair_failed rollback_ok=$rollback_ok automatic_retry=blocked backup=$REPAIR_DIR"
}

repair_missing_attachment()
{
    validate_root_file "$MAIN_FILE" 644
    validate_root_file "$ANCHOR_FILE" 644
    validate_anchor_contract
    disk_state="$(disk_attachment_state)" || fail "ambiguous on-disk PF attachment; manual review required"
    filter_before="$(/sbin/pfctl -sr 2>/dev/null)" || fail "cannot snapshot live main filter"
    # Healthy, non-stock policies are not rewritten or unnecessarily rejected.
    if [ "$disk_state" = present ] &&
       printf '%s\n' "$filter_before" | live_main_filter_contract; then
        return 0
    fi
    live_state="$(printf '%s\n' "$filter_before" | live_attachment_state)" ||
        fail "ambiguous live PF attachment; manual review required"
    nat_before="$(/sbin/pfctl -sn 2>/dev/null)" || fail "cannot snapshot live NAT"
    child_before="$(/sbin/pfctl -a "$ANCHOR_NAME" -sr 2>/dev/null)" || fail "cannot snapshot DNS child"
    child_nat_before="$(/sbin/pfctl -a "$ANCHOR_NAME" -sn 2>/dev/null)" || fail "cannot snapshot DNS child NAT"
    [ -z "$child_nat_before" ] || fail "unexpected DNS child NAT; manual review required"
    desired="$(/sbin/pfctl -vnf "$ANCHOR_FILE" 2>/dev/null)" || fail "child policy does not parse"
    desired_filter="$(printf '%s\n' "$desired" | /usr/bin/awk '/^(pass|block) /')"
    [ -n "$desired_filter" ] || fail "empty parsed child policy"
    [ -z "$child_before" ] || [ "$child_before" = "$desired_filter" ] ||
        fail "conflicting live DNS child; manual review required"
    [ "$(/usr/bin/wc -c < "$MAIN_FILE")" -le 65536 ] || fail "main config exceeds repair size budget"
    [ "${#nat_before}" -le 65536 ] || fail "NAT snapshot exceeds repair size budget"

    # One fixed, root-private rollback slot; failures latch instead of looping.
    if [ -e "$REPAIR_DIR" ] || [ -L "$REPAIR_DIR" ]; then
        [ -d "$REPAIR_DIR" ] && [ ! -L "$REPAIR_DIR" ] &&
            [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$REPAIR_DIR")" = root:wheel:700 ] ||
            fail "unsafe attachment backup directory"
        validate_root_file "$REPAIR_DIR/status" 600
        [ "$(cat "$REPAIR_DIR/status")" = complete ] ||
            fail "previous attachment repair incomplete; automatic retry blocked"
        for item in "$REPAIR_DIR"/*; do
            [ -f "$item" ] && [ ! -L "$item" ] || fail "unsafe attachment backup entry"
        done
    else
        /bin/mkdir -m 700 "$REPAIR_DIR"
    fi
    printf '%s\n' preparing > "$REPAIR_DIR/status"
    /bin/cp -p "$MAIN_FILE" "$REPAIR_DIR/main.before"
    printf '%s\n' "$filter_before" > "$REPAIR_DIR/filter.before"
    printf '%s\n' "$nat_before" > "$REPAIR_DIR/nat.before"
    printf '%s\n' "$child_before" > "$REPAIR_DIR/child.before"
    printf '%s\n' "$child_nat_before" > "$REPAIR_DIR/child-nat.before"
    if [ "$disk_state" = missing ]; then
        /usr/bin/awk '
            /^[[:space:]]*anchor "com.apple\/\*"[[:space:]]*$/ {
                print "anchor \"com.nextlevelapex.dns\""
                print "load anchor \"com.nextlevelapex.dns\" from \"/etc/pf.anchors/com.nextlevelapex.dns\""
            }
            {print}
        ' "$MAIN_FILE" > "$REPAIR_DIR/main.after"
    else
        /bin/cp "$MAIN_FILE" "$REPAIR_DIR/main.after"
    fi
    if [ "$live_state" = missing ]; then
        printf '%s\n' "$filter_before" | /usr/bin/awk '
            /^anchor "com.apple\/\*" all$/ {print "anchor \"com.nextlevelapex.dns\" all"}
            {print}
        ' > "$REPAIR_DIR/filter.after"
    else
        printf '%s\n' "$filter_before" > "$REPAIR_DIR/filter.after"
    fi
    /sbin/pfctl -vnf "$REPAIR_DIR/main.after" >/dev/null 2>&1 || fail "proposed main config fails syntax check"
    /sbin/pfctl -vnf "$REPAIR_DIR/filter.after" >/dev/null 2>&1 || fail "proposed live filter fails syntax check"
    /usr/bin/cmp -s "$MAIN_FILE" "$REPAIR_DIR/main.before" &&
        [ "$(/sbin/pfctl -sr 2>/dev/null)" = "$filter_before" ] &&
        [ "$(/sbin/pfctl -sn 2>/dev/null)" = "$nat_before" ] || fail "PF changed during preparation"
    repair_pending=true
    if [ "$disk_state" = missing ]; then
        repair_disk_changed=true
        /usr/bin/install -o root -g wheel -m 644 "$REPAIR_DIR/main.after" "$MAIN_FILE"
    fi
    # Load only our child, then attach it using a filter-only transaction.
    # Never reload main NAT/options, flush PF, or remove established states.
    /sbin/pfctl -a "$ANCHOR_NAME" -f "$ANCHOR_FILE" >/dev/null 2>&1 || fail "child load failed"
    if [ "$live_state" = missing ]; then
        [ "$(/sbin/pfctl -sr 2>/dev/null)" = "$filter_before" ] || fail "main filter changed before attachment"
        repair_live_changed=true
        /sbin/pfctl -R -f "$REPAIR_DIR/filter.after" >/dev/null 2>&1 || fail "main attachment load failed"
    fi
    prove_policy_ready
    [ "$(/sbin/pfctl -sr 2>/dev/null)" = "$(cat "$REPAIR_DIR/filter.after")" ] &&
        [ "$(/sbin/pfctl -sn 2>/dev/null)" = "$nat_before" ] || fail "post-repair filter or NAT preservation failed"
    printf '%s\n' complete > "$REPAIR_DIR/status"
    repair_pending=false
    log "attachment_repair_complete disk_before=$disk_state live_before=$live_state nat_preserved=true backup=$REPAIR_DIR"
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
    repair_missing_attachment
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

trap 'rollback_attachment; release_uncommitted_token' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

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
