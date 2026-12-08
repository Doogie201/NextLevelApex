#!/bin/sh
# Historical one-time bootstrap snapshot, retained for audit and regression tests.
# Its deployment-specific pins intentionally do not track current assets. It is
# not a maintenance entry point. Use scripts/build_dns_reliability_bundle.py and
# the reviewed, externally hash-verified launcher for an existing installation.
set -eu

PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH
LC_ALL=C
export LC_ALL
unset CDPATH ENV BASH_ENV PERL5LIB PERL5OPT
umask 077

readonly OWNER_USER="marcussmith"
readonly OWNER_UID="501"
readonly SELF="/var/root/nextlevelapex-secure-root-plane-install.sh"
readonly EXPECTED_SELF_SHA256="${1:-}"
readonly SERVICE_NAME="Wi-Fi"
readonly ROUTE_INTERFACE="en0"
readonly RECOVERY_DNS="192.168.64.2"
readonly FRONTDOOR_DNS="127.0.0.2"
readonly REPO="/Users/marcussmith/Dev/Projects/NextLevelApex"
readonly COREDNS_SOURCE="/opt/homebrew/Cellar/coredns/1.14.6/bin/coredns"
readonly COREDNS_SHA256="b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
readonly FRONTDOOR_CONFIG_SOURCE="$REPO/assets/coredns/Corefile-frontdoor"
readonly FRONTDOOR_CONFIG_SHA256="6a748e43107abdbf9b16338a9af1579a2c1ec97b8007d500b0e48a179c6bb015"
readonly FRONTDOOR_PLIST_SOURCE="$REPO/assets/launch_daemons/com.nextlevelapex.coredns-frontdoor.plist"
readonly FRONTDOOR_PLIST_SHA256="9f5e70889c963c0a7feb91c305bb7a3dcca77b55a3c3f81bb3ae35b2018086ad"
readonly ALIAS_PLIST_SOURCE="$REPO/assets/launch_daemons/com.nextlevelapex.lo0-alias.plist"
readonly ALIAS_PLIST_SHA256="c69bddb2c18f247feff39f753869106aedd58a7042c57d8b4b880f0cf9d3043d"
readonly PF_ANCHOR_SOURCE="$REPO/assets/pf/com.nextlevelapex.dns"
readonly PF_ANCHOR_SHA256="e561ed52c5f8278aafa4adc0f0a6e723afad062e033e291db2fcee16d2df798e"
readonly PF_FALLBACK_SOURCE="$REPO/assets/pf/com.nextlevelapex.dns-fallback"
readonly PF_FALLBACK_SHA256="29c5f5836b0d82ee62eb44ccb425aad5020f8463fc5cd31f1e06a5236bdbfb6b"
readonly PF_GUARD_SOURCE="$REPO/assets/bin/dns-pf-ensure.sh"
readonly PF_GUARD_SHA256="a21837029b729ec4c59dd22bc82175dbf2af9b5a27562071db5572064e95849f"
readonly PF_GUARD_PLIST_SOURCE="$REPO/assets/launch_daemons/com.nextlevelapex.dns-pf.plist"
readonly PF_GUARD_PLIST_SHA256="c7f5f84158e83232bb01aa1b78d6d41898a2f53906ae8b4525bf389c00b4e702"
readonly PF_ENABLE_SOURCE="$REPO/assets/bin/dns-pf-enable.sh"
readonly PF_ENABLE_SHA256="30490ece8f8946bc1a5672fc96d4a6022e5d4feca4e499eddcdb7b9a72483055"
readonly PF_ENABLE_PLIST_SOURCE="$REPO/assets/launch_daemons/com.nextlevelapex.dns-pf-enable.plist"
readonly PF_ENABLE_PLIST_SHA256="30302c7bc888e64dc1b9af0e7b1bba46c863e01d092e92e765d4288529a66090"

readonly SUPPORT_DIR="/Library/Application Support/NextLevelApex"
readonly ROOT_BIN_DIR="$SUPPORT_DIR/bin"
readonly FRONTDOOR_DIR="$SUPPORT_DIR/coredns-frontdoor"
readonly LOG_DIR="/Library/Logs/NextLevelApex"
readonly BACKUP_ROOT="$SUPPORT_DIR/backups"
readonly TARGET_COREDNS="$FRONTDOOR_DIR/coredns"
readonly TARGET_FRONTDOOR_CONFIG="$FRONTDOOR_DIR/Corefile"
readonly TARGET_FRONTDOOR_PLIST="/Library/LaunchDaemons/com.nextlevelapex.coredns-frontdoor.plist"
readonly TARGET_ALIAS_PLIST="/Library/LaunchDaemons/com.nextlevelapex.lo0-alias.plist"
readonly TARGET_PF_ANCHOR="/etc/pf.anchors/com.nextlevelapex.dns"
readonly TARGET_PF_FALLBACK="/etc/pf.anchors/com.nextlevelapex.dns-fallback"
readonly TARGET_PF_GUARD="$ROOT_BIN_DIR/dns-pf-ensure.sh"
readonly TARGET_PF_GUARD_PLIST="/Library/LaunchDaemons/com.nextlevelapex.dns-pf.plist"
readonly TARGET_PF_ENABLE="$ROOT_BIN_DIR/dns-pf-enable.sh"
readonly TARGET_PF_ENABLE_PLIST="/Library/LaunchDaemons/com.nextlevelapex.dns-pf-enable.plist"
readonly TARGET_SUDOERS="/etc/sudoers.d/nextlevelapex"
readonly PF_TOKEN="/var/run/com.nextlevelapex.dns-pf.token"
readonly FRONTDOOR_LABEL="system/com.nextlevelapex.coredns-frontdoor"
readonly ALIAS_LABEL="system/com.nextlevelapex.lo0-alias"
readonly PF_GUARD_LABEL="system/com.nextlevelapex.dns-pf"
readonly PF_ENABLE_LABEL="system/com.nextlevelapex.dns-pf-enable"
readonly PRIMARY_LABEL="gui/${OWNER_UID}/com.nextlevelapex.coredns"
readonly PRIMARY_PLIST="/Users/marcussmith/Library/LaunchAgents/com.nextlevelapex.coredns.plist"
readonly PRIMARY_PLIST_SHA256="cb8013254b10ab5ffe6017818fda8dbe737fa5d7ebca0f849aa07f20b363f129"
readonly PRIMARY_BIN="/opt/homebrew/bin/coredns"
readonly PRIMARY_BIN_LINK="../Cellar/coredns/1.14.6/bin/coredns"
readonly PRIMARY_CONFIG="/Users/marcussmith/Library/Application Support/NextLevelApex/coredns/Corefile"
readonly PRIMARY_CONFIG_SHA256="4a28bf63e89eeab2f21e71fe5f1c92564952203a3fddee2bed780f52f472e5be"
readonly DNSCRYPT_LABEL="gui/${OWNER_UID}/com.local.doh"
readonly DNSCRYPT_PLIST="/Users/marcussmith/Library/LaunchAgents/com.local.doh.plist"
readonly DNSCRYPT_PLIST_SHA256="9785576482e00d4439ebae0f548a2050222607f969bc0382c9143b56f0ac8736"
readonly DNSCRYPT_BIN="/opt/homebrew/sbin/dnscrypt-proxy"
readonly DNSCRYPT_BIN_LINK="../Cellar/dnscrypt-proxy/2.1.16/sbin/dnscrypt-proxy"
readonly DNSCRYPT_BIN_SHA256="7450bd312c579070c50c6a4e599b9d6fbda8121865f8bfd2376ca1cb2c895cd4"
readonly DNSCRYPT_CONFIG="/Users/marcussmith/Library/Application Support/NextLevelApex/dnscrypt-proxy/dnscrypt-proxy.toml"
readonly DNSCRYPT_CONFIG_SHA256="18d55d623a7d468d875f05ef6c88fb83480a92e408e4bb05392430827b92c06e"
readonly OUTAGE_DNS_TIMEOUT_SECONDS="5"
readonly SYSTEM_RESOLVER_API_TIMEOUT_SECONDS="5"
# Single proof ceiling: 6 DNS probes x 5s + two 5s-DNS/10s-HTTPS attempts,
# plus setup. Dual proof adds bounded system resolution and the dnscrypt resume
# proof before primary resume. These guards retain conservative scheduling room.
readonly SINGLE_OUTAGE_RESUME_WATCHDOG_SECONDS="90"
readonly DUAL_OUTAGE_RESUME_WATCHDOG_SECONDS="150"

success=false
resolver_mutated=false
frontdoor_proven=false
frontdoor_required_for_recovery=false
root_plane_mutated=false
primary_stopped=false
primary_pid=""
primary_start=""
primary_command=""
resume_watchdog_pid=""
dnscrypt_stopped=false
dnscrypt_pid=""
dnscrypt_start=""
dnscrypt_command=""
dnscrypt_resume_watchdog_pid=""
outage_proof_step="not-started"
system_proof_step="not-started"
alias_was_present=false
frontdoor_was_loaded=false
alias_was_loaded=false
pf_guard_was_loaded=false
pf_enable_was_loaded=false
stage=""
backup_dir=""

sha256()
{
    /usr/bin/shasum -a 256 "$1" | /usr/bin/awk '{print $1}'
}

fail()
{
    /usr/bin/printf 'ROOT_PLANE_ERROR=%s\n' "$*" >&2
    exit 1
}

flush_dns()
{
    /usr/bin/dscacheutil -flushcache >/dev/null 2>&1 || true
    /usr/bin/killall -HUP mDNSResponder >/dev/null 2>&1 || true
}

public_ipv4_answer()
{
    /usr/bin/awk '
        function public_ipv4(value, octets, count) {
            count=split(value, octets, ".")
            if (count != 4) return 0
            for (i=1; i<=4; i++) {
                if (octets[i] !~ /^[0-9]+$/ || octets[i] < 0 || octets[i] > 255) return 0
            }
            if (octets[1] == 0 || octets[1] == 10 || octets[1] == 127) return 0
            if (octets[1] == 169 && octets[2] == 254) return 0
            if (octets[1] == 172 && octets[2] >= 16 && octets[2] <= 31) return 0
            if (octets[1] == 192 && octets[2] == 168) return 0
            if (octets[1] >= 224) return 0
            return 1
        }
        public_ipv4($0) { found=1 }
        END { exit(found ? 0 : 1) }
    '
}

dns_answer()
{
    server="$1"
    port="$2"
    transport="$3"
    timeout_seconds="${4:-2}"
    tcp_arg="+notcp"
    [ "$transport" = tcp ] && tcp_arg="+tcp"
    answer="$(
        /usr/bin/dig "$tcp_arg" "+time=$timeout_seconds" +tries=1 +short \
            @"$server" -p "$port" example.com A 2>/dev/null
    )" || return 1
    /usr/bin/printf '%s\n' "$answer" | public_ipv4_answer
}

dnssec_servfail()
{
    server="$1"
    port="$2"
    transport="$3"
    timeout_seconds="${4:-2}"
    tcp_arg="+notcp"
    [ "$transport" = tcp ] && tcp_arg="+tcp"
    /usr/bin/dig "$tcp_arg" "+time=$timeout_seconds" +tries=1 \
        @"$server" -p "$port" dnssec-failed.org A 2>/dev/null |
        /usr/bin/grep -Eq 'status: SERVFAIL,'
}

dnssec_valid_signed_answer()
{
    server="$1"
    port="$2"
    transport="$3"
    timeout_seconds="${4:-2}"
    tcp_arg="+notcp"
    [ "$transport" = tcp ] && tcp_arg="+tcp"
    output="$(
        /usr/bin/dig "$tcp_arg" "+time=$timeout_seconds" +tries=1 +dnssec \
            +noall +comments +answer @"$server" -p "$port" cloudflare.com A 2>/dev/null
    )" || return 1
    /usr/bin/printf '%s\n' "$output" |
        /usr/bin/grep -Eq '^;; ->>HEADER<<- .* status: NOERROR,' || return 1
    /usr/bin/printf '%s\n' "$output" |
        /usr/bin/grep -Eq '^;; flags: .* ad( |;)' || return 1
    /usr/bin/printf '%s\n' "$output" |
        /usr/bin/awk '$4 == "A" { print $5 }' |
        public_ipv4_answer
}

filtering_exact()
{
    server="$1"
    port="$2"
    transport="$3"
    tcp_arg="+notcp"
    [ "$transport" = tcp ] && tcp_arg="+tcp"
    answer="$(
        /usr/bin/dig "$tcp_arg" +time=2 +tries=1 +short \
            @"$server" -p "$port" doubleclick.net A 2>/dev/null
    )" || return 1
    [ "$answer" = "0.0.0.0" ]
}

ai_endpoint_via_dns()
{
    server="$1"
    port="$2"
    host="$3"
    path="$4"
    timeout_seconds="${5:-2}"
    api_ip="$(
        /usr/bin/dig "+time=$timeout_seconds" +tries=1 +short @"$server" -p "$port" \
            "$host" A 2>/dev/null | public_ipv4_answer_and_print
    )" || return 1
    [ -n "$api_ip" ] || return 1
    http_status="$(
        /usr/bin/curl --disable --noproxy '*' --silent --show-error \
            --output /dev/null --write-out '%{http_code}' \
            --connect-timeout 4 --max-time 10 --proto '=https' --tlsv1.2 \
            --header 'Authorization:' --resolve "${host}:443:${api_ip}" \
            "https://${host}${path}" 2>/dev/null
    )" || return 1
    case "$http_status" in
        401|403) return 0 ;;
        *) return 1 ;;
    esac
}

public_ipv4_answer_and_print()
{
    /usr/bin/awk '
        function public_ipv4(value, octets, count) {
            count=split(value, octets, ".")
            if (count != 4) return 0
            for (i=1; i<=4; i++) {
                if (octets[i] !~ /^[0-9]+$/ || octets[i] < 0 || octets[i] > 255) return 0
            }
            if (octets[1] == 0 || octets[1] == 10 || octets[1] == 127) return 0
            if (octets[1] == 169 && octets[2] == 254) return 0
            if (octets[1] == 172 && octets[2] >= 16 && octets[2] <= 31) return 0
            if (octets[1] == 192 && octets[2] == 168) return 0
            if (octets[1] >= 224) return 0
            return 1
        }
        public_ipv4($0) { print; exit }
    '
}

ai_reachable_via_dns()
{
    server="$1"
    port="$2"
    timeout_seconds="${3:-2}"
    ai_endpoint_via_dns "$server" "$port" api.openai.com /v1/models "$timeout_seconds" ||
        ai_endpoint_via_dns "$server" "$port" api.anthropic.com /v1/models "$timeout_seconds"
}

ai_reachable_system()
{
    for endpoint in \
        https://api.openai.com/v1/models \
        https://api.anthropic.com/v1/models; do
        http_status="$(
            /usr/bin/curl --disable --noproxy '*' --silent --show-error \
                --output /dev/null --write-out '%{http_code}' \
                --connect-timeout 4 --max-time 10 --proto '=https' --tlsv1.2 \
                --header 'Authorization:' "$endpoint" 2>/dev/null
        )" || http_status=""
        case "$http_status" in
            401|403) return 0 ;;
        esac
    done
    return 1
}

bounded_system_host_lookup()
{
    lookup_name="$1"
    /usr/bin/perl -e '
        use strict;
        use warnings;
        my ($seconds, $name) = @ARGV;
        exit 125 unless defined($seconds) && $seconds =~ /^[1-9][0-9]*$/;
        exit 125 unless defined($name) && $name =~ /^[A-Za-z0-9.-]+$/;
        alarm($seconds);
        exec { "/usr/bin/dscacheutil" }
            "/usr/bin/dscacheutil", "-q", "host", "-a", "name", $name;
        exit 126;
    ' "$SYSTEM_RESOLVER_API_TIMEOUT_SECONDS" "$lookup_name"
}

system_dns_and_ai_proven()
{
    expected_server="$1"
    timeout_seconds="${2:-2}"
    system_proof_step="resolver-selection"
    [ "$(/usr/sbin/networksetup -getdnsservers "$SERVICE_NAME")" = "$expected_server" ] || return 1
    system_proof_step="dns-udp"
    dns_answer "$expected_server" 53 udp "$timeout_seconds" || return 1
    system_proof_step="dns-tcp"
    dns_answer "$expected_server" 53 tcp "$timeout_seconds" || return 1
    system_proof_step="default-dig"
    default_result="$(/usr/bin/dig "+time=$timeout_seconds" +tries=1 example.com A 2>/dev/null)" || return 1
    /usr/bin/printf '%s\n' "$default_result" | /usr/bin/grep -Fq "SERVER: $expected_server#53" || return 1
    /usr/bin/printf '%s\n' "$default_result" | /usr/bin/awk '
        /^;; ANSWER SECTION:/ { answer=1; next }
        answer && $4 == "A" { print $5 }
    ' | public_ipv4_answer || return 1
    system_proof_step="resolver-api"
    bounded_system_host_lookup example.com 2>/dev/null |
        /usr/bin/grep -Eq 'ip_address: ([0-9]{1,3}\.){3}[0-9]{1,3}' || return 1
    system_proof_step="ai-https"
    ai_reachable_system
}

set_system_dns_and_prove()
{
    target_server="$1"
    /usr/sbin/networksetup -setdnsservers "$SERVICE_NAME" "$target_server" >/dev/null 2>&1 || return 1
    flush_dns
    system_dns_and_ai_proven "$target_server"
}

bridge_route_exact()
{
    [ "$(/sbin/route -n get "$RECOVERY_DNS" 2>/dev/null | /usr/bin/awk '/interface:/ {print $2; exit}')" = "bridge100" ]
}

public_dns_blocked()
{
    transport="$1"
    tcp_arg="+notcp"
    [ "$transport" = tcp ] && tcp_arg="+tcp"
    set +e
    output="$(
        /usr/bin/dig "$tcp_arg" +time=1 +tries=1 @1.1.1.1 example.com A 2>&1
    )"
    query_rc=$?
    set -e
    [ "$query_rc" -ne 0 ] &&
        ! /usr/bin/printf '%s\n' "$output" | /usr/bin/grep -Eq 'status: [A-Z0-9]+,'
}

no_active_scoped_tunnel_dns()
{
    dns_state="$(/usr/sbin/scutil --dns 2>/dev/null)" || return 1
    set +e
    /usr/bin/printf '%s\n' "$dns_state" | /usr/bin/awk '
        function finish_resolver() {
            if (in_resolver && scoped && tunnel && reachable) found=1
            scoped=0; tunnel=0; reachable=0
        }
        /^resolver #[0-9]+/ { finish_resolver(); in_resolver=1; next }
        !in_resolver { next }
        /^[[:space:]]*flags[[:space:]]*:/ &&
          $0 ~ /(^|[[:space:],\(])Scoped([[:space:],\)]|$)/ { scoped=1 }
        /^[[:space:]]*if_index[[:space:]]*:/ &&
          $0 ~ /\((utun|tun|tap|ppp|ipsec)[0-9]*\)/ { tunnel=1 }
        /^[[:space:]]*interface[[:space:]]*:/ &&
          $0 ~ /:[[:space:]]*(utun|tun|tap|ppp|ipsec)[0-9]*([[:space:]]|$)/ { tunnel=1 }
        /^[[:space:]]*reach[[:space:]]*:/ && $0 ~ /\(Reachable[^)]*\)/ { reachable=1 }
        END { finish_resolver(); exit(found ? 0 : 1) }
    '
    parser_rc=$?
    set -e
    [ "$parser_rc" -eq 1 ]
}

detect_active_service()
{
    observed_interface="$(
        /sbin/route -n get default 2>/dev/null |
            /usr/bin/awk '/interface:/ {print $2; exit}'
    )"
    [ "$observed_interface" = "$ROUTE_INTERFACE" ] || return 1
    service_order="$(/usr/sbin/networksetup -listnetworkserviceorder 2>/dev/null)" || return 1
    matches="$(
        /usr/bin/printf '%s\n' "$service_order" |
            /usr/bin/awk -v expected_device="$observed_interface" '
                /^\((\*|[0-9]+)\)[[:space:]]/ {
                    service=$0
                    disabled=($0 ~ /^\(\*\)/)
                    sub(/^\((\*|[0-9]+)\)[[:space:]]*/, "", service)
                    next
                }
                /Device:[[:space:]]*[^)]+\)/ {
                    device=$0
                    sub(/^.*Device:[[:space:]]*/, "", device)
                    sub(/\).*$/, "", device)
                    if (device == expected_device && !disabled) print service
                }
            '
    )"
    [ "$matches" = "$SERVICE_NAME" ]
}

restore_bridge_dns()
{
    bridge_route_exact || return 1
    dns_answer "$RECOVERY_DNS" 53 udp || return 1
    dns_answer "$RECOVERY_DNS" 53 tcp || return 1
    set_system_dns_and_prove "$RECOVERY_DNS"
}

restore_frontdoor_dns()
{
    [ "$frontdoor_proven" = true ] || return 1
    dns_answer "$FRONTDOOR_DNS" 53 udp || return 1
    dns_answer "$FRONTDOOR_DNS" 53 tcp || return 1
    set_system_dns_and_prove "$FRONTDOOR_DNS"
}

loaded_arguments()
{
    /usr/bin/awk '
        /^[[:space:]]*arguments = \{$/ { active=1; next }
        active && /^[[:space:]]*\}$/ { exit }
        active { sub(/^[[:space:]]*/, ""); if (length) print }
    '
}

prove_user_file()
{
    user_file="$1"
    expected_mode="$2"
    expected_hash="$3"
    [ -f "$user_file" ] && [ ! -L "$user_file" ] || return 1
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$user_file")" = "$OWNER_USER:staff:$expected_mode" ] || return 1
    [ "$(sha256 "$user_file")" = "$expected_hash" ]
}

prove_homebrew_binary()
{
    binary_link="$1"
    expected_link="$2"
    expected_hash="$3"
    [ -L "$binary_link" ] || return 1
    [ "$(/usr/bin/readlink "$binary_link")" = "$expected_link" ] || return 1
    binary_target="$(/bin/realpath "$binary_link" 2>/dev/null)" || return 1
    [ -f "$binary_target" ] && [ ! -L "$binary_target" ] || return 1
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$binary_target")" = "$OWNER_USER:admin:555" ] || return 1
    [ "$(sha256 "$binary_target")" = "$expected_hash" ]
}

prove_primary_identity()
{
    prove_user_file "$PRIMARY_PLIST" 644 "$PRIMARY_PLIST_SHA256" || return 1
    prove_user_file "$PRIMARY_CONFIG" 600 "$PRIMARY_CONFIG_SHA256" || return 1
    prove_homebrew_binary "$PRIMARY_BIN" "$PRIMARY_BIN_LINK" "$COREDNS_SHA256" || return 1
    primary_state="$(/bin/launchctl print "$PRIMARY_LABEL" 2>/dev/null)" || return 1
    [ "$({ /usr/bin/printf '%s\n' "$primary_state" | /usr/bin/sed -n 's/^[[:space:]]*path = //p' | /usr/bin/head -n 1; } || true)" = "$PRIMARY_PLIST" ] || return 1
    [ "$({ /usr/bin/printf '%s\n' "$primary_state" | /usr/bin/sed -n 's/^[[:space:]]*program = //p' | /usr/bin/head -n 1; } || true)" = "$PRIMARY_BIN" ] || return 1
    expected_primary_arguments="$(/usr/bin/printf '%s\n' "$PRIMARY_BIN" -conf "$PRIMARY_CONFIG")"
    [ "$(/usr/bin/printf '%s\n' "$primary_state" | loaded_arguments)" = "$expected_primary_arguments" ] || return 1
    /usr/bin/printf '%s\n' "$primary_state" |
        /usr/bin/grep -Eq '^[[:space:]]*state = running$' || return 1
    primary_pid="$({ /usr/bin/printf '%s\n' "$primary_state" | /usr/bin/sed -n 's/^[[:space:]]*pid = //p' | /usr/bin/head -n 1; } || true)"
    case "$primary_pid" in ""|*[!0-9]*) return 1 ;; esac
    [ "$(/bin/ps -o uid= -p "$primary_pid" 2>/dev/null | /usr/bin/awk '{print $1}')" = "$OWNER_UID" ] || return 1
    primary_start="$(/bin/ps -o lstart= -p "$primary_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" || return 1
    primary_command="$(/bin/ps -o command= -p "$primary_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" || return 1
    [ -n "$primary_start" ] || return 1
    [ "$primary_command" = "$PRIMARY_BIN -conf $PRIMARY_CONFIG" ]
}

same_primary_instance()
{
    current_state="$(/bin/launchctl print "$PRIMARY_LABEL" 2>/dev/null)" || return 1
    current_pid="$({ /usr/bin/printf '%s\n' "$current_state" | /usr/bin/sed -n 's/^[[:space:]]*pid = //p' | /usr/bin/head -n 1; } || true)"
    [ "$current_pid" = "$primary_pid" ] || return 1
    [ "$(/bin/ps -o uid= -p "$primary_pid" 2>/dev/null | /usr/bin/awk '{print $1}')" = "$OWNER_UID" ] || return 1
    [ "$(/bin/ps -o lstart= -p "$primary_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" = "$primary_start" ] || return 1
    [ "$(/bin/ps -o command= -p "$primary_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" = "$primary_command" ]
}

cancel_resume_watchdog()
{
    case "$resume_watchdog_pid" in
        ""|*[!0-9]*) resume_watchdog_pid=""; return 0 ;;
    esac
    /bin/kill "$resume_watchdog_pid" >/dev/null 2>&1 || true
    wait "$resume_watchdog_pid" >/dev/null 2>&1 || true
    resume_watchdog_pid=""
}

arm_resume_watchdog()
{
    watchdog_delay_seconds="${1:-}"
    case "$watchdog_delay_seconds" in ""|*[!0-9]*|0) return 1 ;; esac
    same_primary_instance || return 1
    # SecurityAgent provides no controlling console, so macOS nohup exits 127.
    # Detach all descriptors below and make the child ignore HUP itself.
    /bin/sh -c '
        trap "" HUP
        delay_seconds="$1"
        label="$2"
        wanted_pid="$3"
        wanted_start="$4"
        wanted_command="$5"
        wanted_uid="$6"
        /bin/sleep "$delay_seconds"
        state="$(/bin/launchctl print "$label" 2>/dev/null)" || exit 0
        current_pid="$({
            /usr/bin/printf "%s\n" "$state" |
                /usr/bin/sed -n "s/^[[:space:]]*pid = //p" |
                /usr/bin/head -n 1
        } || true)"
        [ "$current_pid" = "$wanted_pid" ] || exit 0
        current_uid="$(/bin/ps -o uid= -p "$wanted_pid" 2>/dev/null | /usr/bin/awk "{print \$1}")"
        current_start="$(/bin/ps -o lstart= -p "$wanted_pid" 2>/dev/null | /usr/bin/sed "s/^[[:space:]]*//;s/[[:space:]]*\$//")"
        current_command="$(/bin/ps -o command= -p "$wanted_pid" 2>/dev/null | /usr/bin/sed "s/^[[:space:]]*//;s/[[:space:]]*\$//")"
        [ "$current_uid" = "$wanted_uid" ] || exit 0
        [ "$current_start" = "$wanted_start" ] || exit 0
        [ "$current_command" = "$wanted_command" ] || exit 0
        /bin/kill -CONT "$wanted_pid" >/dev/null 2>&1 || true
    ' nextlevelapex-primary-resume \
        "$watchdog_delay_seconds" "$PRIMARY_LABEL" "$primary_pid" \
        "$primary_start" "$primary_command" "$OWNER_UID" \
        </dev/null >/dev/null 2>&1 &
    resume_watchdog_pid=$!
    /bin/sleep 1
    /bin/kill -0 "$resume_watchdog_pid" >/dev/null 2>&1
}

resume_primary_if_needed()
{
    [ "$primary_stopped" = true ] || { cancel_resume_watchdog; return 0; }
    same_primary_instance || return 1
    /bin/kill -CONT "$primary_pid" >/dev/null 2>&1 || return 1
    primary_stopped=false
    cancel_resume_watchdog
    /bin/sleep 1
    prove_primary_identity || return 1
    dns_answer 127.0.0.1 15053 udp || return 1
    dns_answer 127.0.0.1 15053 tcp
}

same_dnscrypt_instance()
{
    current_dnscrypt_state="$(/bin/launchctl print "$DNSCRYPT_LABEL" 2>/dev/null)" || return 1
    current_dnscrypt_pid="$({ /usr/bin/printf '%s\n' "$current_dnscrypt_state" | /usr/bin/sed -n 's/^[[:space:]]*pid = //p' | /usr/bin/head -n 1; } || true)"
    [ "$current_dnscrypt_pid" = "$dnscrypt_pid" ] || return 1
    [ "$(/bin/ps -o uid= -p "$dnscrypt_pid" 2>/dev/null | /usr/bin/awk '{print $1}')" = "$OWNER_UID" ] || return 1
    [ "$(/bin/ps -o lstart= -p "$dnscrypt_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" = "$dnscrypt_start" ] || return 1
    [ "$(/bin/ps -o command= -p "$dnscrypt_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" = "$dnscrypt_command" ]
}

cancel_dnscrypt_resume_watchdog()
{
    case "$dnscrypt_resume_watchdog_pid" in
        ""|*[!0-9]*) dnscrypt_resume_watchdog_pid=""; return 0 ;;
    esac
    /bin/kill "$dnscrypt_resume_watchdog_pid" >/dev/null 2>&1 || true
    wait "$dnscrypt_resume_watchdog_pid" >/dev/null 2>&1 || true
    dnscrypt_resume_watchdog_pid=""
}

arm_dnscrypt_resume_watchdog()
{
    watchdog_delay_seconds="${1:-}"
    case "$watchdog_delay_seconds" in ""|*[!0-9]*|0) return 1 ;; esac
    same_dnscrypt_instance || return 1
    # SecurityAgent provides no controlling console, so macOS nohup exits 127.
    # Detach all descriptors below and make the child ignore HUP itself.
    /bin/sh -c '
        trap "" HUP
        delay_seconds="$1"
        label="$2"
        wanted_pid="$3"
        wanted_start="$4"
        wanted_command="$5"
        wanted_uid="$6"
        /bin/sleep "$delay_seconds"
        state="$(/bin/launchctl print "$label" 2>/dev/null)" || exit 0
        current_pid="$({
            /usr/bin/printf "%s\n" "$state" |
                /usr/bin/sed -n "s/^[[:space:]]*pid = //p" |
                /usr/bin/head -n 1
        } || true)"
        [ "$current_pid" = "$wanted_pid" ] || exit 0
        current_uid="$(/bin/ps -o uid= -p "$wanted_pid" 2>/dev/null | /usr/bin/awk "{print \$1}")"
        current_start="$(/bin/ps -o lstart= -p "$wanted_pid" 2>/dev/null | /usr/bin/sed "s/^[[:space:]]*//;s/[[:space:]]*\$//")"
        current_command="$(/bin/ps -o command= -p "$wanted_pid" 2>/dev/null | /usr/bin/sed "s/^[[:space:]]*//;s/[[:space:]]*\$//")"
        [ "$current_uid" = "$wanted_uid" ] || exit 0
        [ "$current_start" = "$wanted_start" ] || exit 0
        [ "$current_command" = "$wanted_command" ] || exit 0
        /bin/kill -CONT "$wanted_pid" >/dev/null 2>&1 || true
    ' nextlevelapex-dnscrypt-resume \
        "$watchdog_delay_seconds" "$DNSCRYPT_LABEL" "$dnscrypt_pid" \
        "$dnscrypt_start" "$dnscrypt_command" "$OWNER_UID" \
        </dev/null >/dev/null 2>&1 &
    dnscrypt_resume_watchdog_pid=$!
    /bin/sleep 1
    /bin/kill -0 "$dnscrypt_resume_watchdog_pid" >/dev/null 2>&1
}

resume_dnscrypt_if_needed()
{
    [ "$dnscrypt_stopped" = true ] || { cancel_dnscrypt_resume_watchdog; return 0; }
    same_dnscrypt_instance || return 1
    /bin/kill -CONT "$dnscrypt_pid" >/dev/null 2>&1 || return 1
    dnscrypt_stopped=false
    cancel_dnscrypt_resume_watchdog
    /bin/sleep 1
    prove_dnscrypt_identity
}

prove_dnscrypt_identity()
{
    prove_user_file "$DNSCRYPT_PLIST" 644 "$DNSCRYPT_PLIST_SHA256" || return 1
    prove_user_file "$DNSCRYPT_CONFIG" 600 "$DNSCRYPT_CONFIG_SHA256" || return 1
    prove_homebrew_binary "$DNSCRYPT_BIN" "$DNSCRYPT_BIN_LINK" "$DNSCRYPT_BIN_SHA256" || return 1
    dnscrypt_state="$(/bin/launchctl print "$DNSCRYPT_LABEL" 2>/dev/null)" || return 1
    [ "$({ /usr/bin/printf '%s\n' "$dnscrypt_state" | /usr/bin/sed -n 's/^[[:space:]]*path = //p' | /usr/bin/head -n 1; } || true)" = "$DNSCRYPT_PLIST" ] || return 1
    [ "$({ /usr/bin/printf '%s\n' "$dnscrypt_state" | /usr/bin/sed -n 's/^[[:space:]]*program = //p' | /usr/bin/head -n 1; } || true)" = "$DNSCRYPT_BIN" ] || return 1
    expected_dnscrypt_arguments="$(/usr/bin/printf '%s\n' "$DNSCRYPT_BIN" -config "$DNSCRYPT_CONFIG" -logfile-truncate)"
    [ "$(/usr/bin/printf '%s\n' "$dnscrypt_state" | loaded_arguments)" = "$expected_dnscrypt_arguments" ] || return 1
    /usr/bin/printf '%s\n' "$dnscrypt_state" |
        /usr/bin/grep -Eq '^[[:space:]]*state = running$' || return 1
    dnscrypt_pid="$({ /usr/bin/printf '%s\n' "$dnscrypt_state" | /usr/bin/sed -n 's/^[[:space:]]*pid = //p' | /usr/bin/head -n 1; } || true)"
    case "$dnscrypt_pid" in ""|*[!0-9]*) return 1 ;; esac
    [ "$(/bin/ps -o uid= -p "$dnscrypt_pid" 2>/dev/null | /usr/bin/awk '{print $1}')" = "$OWNER_UID" ] || return 1
    dnscrypt_start="$(/bin/ps -o lstart= -p "$dnscrypt_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" || return 1
    dnscrypt_command="$(/bin/ps -o command= -p "$dnscrypt_pid" 2>/dev/null | /usr/bin/sed 's/^[[:space:]]*//;s/[[:space:]]*$//')" || return 1
    [ -n "$dnscrypt_start" ] || return 1
    [ "$dnscrypt_command" = "$DNSCRYPT_BIN -config $DNSCRYPT_CONFIG -logfile-truncate" ] || return 1
    dns_answer 127.0.0.1 5053 udp || return 1
    dns_answer 127.0.0.1 5053 tcp || return 1
    dnssec_servfail 127.0.0.1 5053 udp || return 1
    dnssec_servfail 127.0.0.1 5053 tcp || return 1
    ai_reachable_via_dns 127.0.0.1 5053
}

restore_one_target()
{
    restore_target="$1"
    restore_name="$2"
    restore_source="$backup_dir/$restore_name"
    if [ -L "$restore_target" ] || { [ -e "$restore_target" ] && [ ! -f "$restore_target" ]; }; then
        return 1
    fi
    if [ -f "$restore_source" ] && [ ! -L "$restore_source" ]; then
        restore_stage="${restore_target}.rollback.$$"
        [ ! -e "$restore_stage" ] && [ ! -L "$restore_stage" ] || return 1
        /bin/cp -p "$restore_source" "$restore_stage" || return 1
        /usr/bin/cmp -s "$restore_source" "$restore_stage" || return 1
        /bin/mv -f "$restore_stage" "$restore_target" || return 1
        /usr/bin/cmp -s "$restore_source" "$restore_target" || return 1
    else
        /bin/rm -f -- "$restore_target" || return 1
    fi
}

rollback_root_plane()
{
    [ "$root_plane_mutated" = true ] || return 0
    [ -n "$backup_dir" ] && [ -d "$backup_dir" ] && [ ! -L "$backup_dir" ] || return 1

    rollback_status=0
    /bin/launchctl bootout "$PF_GUARD_LABEL" >/dev/null 2>&1 || true
    /bin/launchctl bootout "$PF_ENABLE_LABEL" >/dev/null 2>&1 || true
    /bin/launchctl bootout "$FRONTDOOR_LABEL" >/dev/null 2>&1 || true
    /bin/launchctl bootout "$ALIAS_LABEL" >/dev/null 2>&1 || true

    previous_token=""
    if [ -f "$backup_dir/dns-pf.token" ] && [ ! -L "$backup_dir/dns-pf.token" ]; then
        previous_token="$(/bin/cat "$backup_dir/dns-pf.token" 2>/dev/null || true)"
    fi
    if [ -f "$PF_TOKEN" ] && [ ! -L "$PF_TOKEN" ]; then
        rollback_token="$(/bin/cat "$PF_TOKEN" 2>/dev/null || true)"
        case "$rollback_token" in
            ""|*[!0-9]*) rollback_status=1 ;;
            *)
                if [ "$rollback_token" != "$previous_token" ]; then
                    /sbin/pfctl -X "$rollback_token" >/dev/null 2>&1 || rollback_status=1
                fi
                ;;
        esac
    fi

    restore_one_target "$TARGET_COREDNS" coredns || rollback_status=1
    restore_one_target "$TARGET_FRONTDOOR_CONFIG" Corefile || rollback_status=1
    restore_one_target "$TARGET_FRONTDOOR_PLIST" com.nextlevelapex.coredns-frontdoor.plist || rollback_status=1
    restore_one_target "$TARGET_ALIAS_PLIST" com.nextlevelapex.lo0-alias.plist || rollback_status=1
    restore_one_target "$TARGET_PF_ANCHOR" com.nextlevelapex.dns || rollback_status=1
    restore_one_target "$TARGET_PF_FALLBACK" com.nextlevelapex.dns-fallback || rollback_status=1
    restore_one_target "$TARGET_PF_GUARD" dns-pf-ensure.sh || rollback_status=1
    restore_one_target "$TARGET_PF_GUARD_PLIST" com.nextlevelapex.dns-pf.plist || rollback_status=1
    restore_one_target "$TARGET_PF_ENABLE" dns-pf-enable.sh || rollback_status=1
    restore_one_target "$TARGET_PF_ENABLE_PLIST" com.nextlevelapex.dns-pf-enable.plist || rollback_status=1
    restore_one_target "$TARGET_SUDOERS" sudoers.nextlevelapex || rollback_status=1
    restore_one_target "$PF_TOKEN" dns-pf.token || rollback_status=1
    for retired_name in \
        98-nextlevelapex-frontdoor-setup \
        99-claude-dns-diag \
        nextlevelapex-networksetup; do
        restore_one_target "/etc/sudoers.d/$retired_name" "retired.$retired_name" || rollback_status=1
    done
    /usr/sbin/visudo -cf /etc/sudoers >/dev/null 2>&1 || rollback_status=1

    if [ -f "$TARGET_PF_ANCHOR" ] && [ ! -L "$TARGET_PF_ANCHOR" ] &&
        /sbin/pfctl -vnf "$TARGET_PF_ANCHOR" >/dev/null 2>&1; then
        /sbin/pfctl -a com.nextlevelapex.dns -f "$TARGET_PF_ANCHOR" >/dev/null 2>&1 || rollback_status=1
    else
        /sbin/pfctl -a com.nextlevelapex.dns -F all >/dev/null 2>&1 || rollback_status=1
    fi

    if [ "$alias_was_present" != true ]; then
        /sbin/ifconfig lo0 -alias "$FRONTDOOR_DNS" >/dev/null 2>&1 || rollback_status=1
    fi
    if [ "$alias_was_loaded" = true ]; then
        /bin/launchctl bootstrap system "$TARGET_ALIAS_PLIST" >/dev/null 2>&1 || rollback_status=1
    fi
    if [ "$frontdoor_was_loaded" = true ]; then
        /bin/launchctl bootstrap system "$TARGET_FRONTDOOR_PLIST" >/dev/null 2>&1 || rollback_status=1
    fi
    if [ "$pf_enable_was_loaded" = true ]; then
        /bin/launchctl bootstrap system "$TARGET_PF_ENABLE_PLIST" >/dev/null 2>&1 || rollback_status=1
    fi
    if [ "$pf_guard_was_loaded" = true ]; then
        /bin/launchctl bootstrap system "$TARGET_PF_GUARD_PLIST" >/dev/null 2>&1 || rollback_status=1
    fi
    /bin/sleep 1
    if [ "$alias_was_loaded" = true ]; then
        loaded_job_path_is_expected_or_absent "$ALIAS_LABEL" "$TARGET_ALIAS_PLIST" || rollback_status=1
        /bin/launchctl print "$ALIAS_LABEL" >/dev/null 2>&1 || rollback_status=1
    fi
    if [ "$frontdoor_was_loaded" = true ]; then
        loaded_job_path_is_expected_or_absent "$FRONTDOOR_LABEL" "$TARGET_FRONTDOOR_PLIST" || rollback_status=1
        /bin/launchctl print "$FRONTDOOR_LABEL" >/dev/null 2>&1 || rollback_status=1
    fi
    if [ "$pf_enable_was_loaded" = true ]; then
        loaded_job_path_is_expected_or_absent "$PF_ENABLE_LABEL" "$TARGET_PF_ENABLE_PLIST" || rollback_status=1
        /bin/launchctl print "$PF_ENABLE_LABEL" >/dev/null 2>&1 || rollback_status=1
    fi
    if [ "$pf_guard_was_loaded" = true ]; then
        loaded_job_path_is_expected_or_absent "$PF_GUARD_LABEL" "$TARGET_PF_GUARD_PLIST" || rollback_status=1
        /bin/launchctl print "$PF_GUARD_LABEL" >/dev/null 2>&1 || rollback_status=1
    fi
    rollback_desired_rules="$(/sbin/pfctl -vnf "$TARGET_PF_ANCHOR" 2>/dev/null || true)"
    rollback_desired_filter="$({
        /usr/bin/printf '%s\n' "$rollback_desired_rules" |
            /usr/bin/awk '/^(pass|block) /'
    } || true)"
    rollback_desired_nat="$({
        /usr/bin/printf '%s\n' "$rollback_desired_rules" |
            /usr/bin/awk '/^(rdr|nat|binat) /'
    } || true)"
    rollback_live_filter="$(/sbin/pfctl -a com.nextlevelapex.dns -sr 2>/dev/null || true)"
    rollback_live_nat="$(/sbin/pfctl -a com.nextlevelapex.dns -sn 2>/dev/null || true)"
    if [ -z "$rollback_desired_filter" ] || [ -n "$rollback_desired_nat" ] ||
        [ "$rollback_live_filter" != "$rollback_desired_filter" ] || [ -n "$rollback_live_nat" ]; then
        rollback_status=1
    fi
    [ "$rollback_status" -eq 0 ] || return 1
    root_plane_mutated=false
}

prove_frontdoor_encrypted_fallback()
{
    outage_proof_step="primary-identity"
    prove_primary_identity || return 1
    outage_proof_step="dnscrypt-identity"
    prove_dnscrypt_identity || return 1
    outage_proof_step="primary-resume-watchdog"
    arm_resume_watchdog "$SINGLE_OUTAGE_RESUME_WATCHDOG_SECONDS" || return 1
    primary_stopped=true
    outage_proof_step="primary-stop-signal"
    /bin/kill -STOP "$primary_pid" || return 1
    /bin/sleep 1
    outage_proof_step="primary-stopped-state"
    /bin/ps -o state= -p "$primary_pid" 2>/dev/null |
        /usr/bin/grep -Eq '[Tt]' || return 1
    outage_proof_step="frontdoor-a-udp"
    dns_answer "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-a-tcp"
    dns_answer "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-valid-udp"
    dnssec_valid_signed_answer "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-valid-tcp"
    dnssec_valid_signed_answer "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-bogus-udp"
    dnssec_servfail "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-bogus-tcp"
    dnssec_servfail "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-ai"
    ai_reachable_via_dns "$FRONTDOOR_DNS" 53 "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="primary-remained-stopped"
    /bin/ps -o state= -p "$primary_pid" 2>/dev/null |
        /usr/bin/grep -Eq '[Tt]' || return 1
    outage_proof_step="primary-resume"
    resume_primary_if_needed || return 1
    outage_proof_step="filtering-udp-after-resume"
    filtering_exact "$FRONTDOOR_DNS" 53 udp || return 1
    outage_proof_step="filtering-tcp-after-resume"
    filtering_exact "$FRONTDOOR_DNS" 53 tcp
}

prove_full_user_plane_dot_fallback()
{
    outage_proof_step="primary-identity"
    prove_primary_identity || return 1
    outage_proof_step="dnscrypt-identity"
    prove_dnscrypt_identity || return 1
    outage_proof_step="primary-resume-watchdog"
    arm_resume_watchdog "$DUAL_OUTAGE_RESUME_WATCHDOG_SECONDS" || return 1
    outage_proof_step="dnscrypt-resume-watchdog"
    arm_dnscrypt_resume_watchdog "$DUAL_OUTAGE_RESUME_WATCHDOG_SECONDS" || return 1

    primary_stopped=true
    outage_proof_step="primary-stop-signal"
    /bin/kill -STOP "$primary_pid" || return 1
    dnscrypt_stopped=true
    outage_proof_step="dnscrypt-stop-signal"
    /bin/kill -STOP "$dnscrypt_pid" || return 1
    /bin/sleep 1
    outage_proof_step="primary-stopped-state"
    /bin/ps -o state= -p "$primary_pid" 2>/dev/null |
        /usr/bin/grep -Eq '[Tt]' || return 1
    outage_proof_step="dnscrypt-stopped-state"
    /bin/ps -o state= -p "$dnscrypt_pid" 2>/dev/null |
        /usr/bin/grep -Eq '[Tt]' || return 1

    outage_proof_step="frontdoor-a-udp"
    dns_answer "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-a-tcp"
    dns_answer "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-valid-udp"
    dnssec_valid_signed_answer "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-valid-tcp"
    dnssec_valid_signed_answer "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-bogus-udp"
    dnssec_servfail "$FRONTDOOR_DNS" 53 udp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-dnssec-bogus-tcp"
    dnssec_servfail "$FRONTDOOR_DNS" 53 tcp "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="frontdoor-ai"
    ai_reachable_via_dns "$FRONTDOOR_DNS" 53 "$OUTAGE_DNS_TIMEOUT_SECONDS" || return 1
    outage_proof_step="system-dns-and-ai"
    if ! system_dns_and_ai_proven "$FRONTDOOR_DNS" "$OUTAGE_DNS_TIMEOUT_SECONDS"; then
        outage_proof_step="system-dns-and-ai-$system_proof_step"
        return 1
    fi
    outage_proof_step="primary-remained-stopped"
    /bin/ps -o state= -p "$primary_pid" 2>/dev/null |
        /usr/bin/grep -Eq '[Tt]' || return 1
    outage_proof_step="dnscrypt-remained-stopped"
    /bin/ps -o state= -p "$dnscrypt_pid" 2>/dev/null |
        /usr/bin/grep -Eq '[Tt]' || return 1

    outage_proof_step="dnscrypt-resume"
    resume_dnscrypt_if_needed || return 1
    outage_proof_step="primary-resume"
    resume_primary_if_needed || return 1
    outage_proof_step="filtering-udp-after-resume"
    filtering_exact "$FRONTDOOR_DNS" 53 udp || return 1
    outage_proof_step="filtering-tcp-after-resume"
    filtering_exact "$FRONTDOOR_DNS" 53 tcp || return 1
    outage_proof_step="system-dns-and-ai-after-resume"
    if ! system_dns_and_ai_proven "$FRONTDOOR_DNS"; then
        outage_proof_step="system-dns-and-ai-after-resume-$system_proof_step"
        return 1
    fi
}

prove_pf_launchdaemon()
{
    prove_label="$1"
    prove_plist="$2"
    prove_program="$3"
    prove_state="$(/bin/launchctl print "$prove_label" 2>/dev/null)" || return 1
    prove_path="$({
        /usr/bin/printf '%s\n' "$prove_state" |
            /usr/bin/sed -n 's/^[[:space:]]*path = //p' |
            /usr/bin/head -n 1
    } || true)"
    prove_loaded_program="$({
        /usr/bin/printf '%s\n' "$prove_state" |
            /usr/bin/sed -n 's/^[[:space:]]*program = //p' |
            /usr/bin/head -n 1
    } || true)"
    prove_arguments="$({
        /usr/bin/printf '%s\n' "$prove_state" |
            /usr/bin/awk '
                /^[[:space:]]*arguments = \{$/ { active=1; next }
                active && /^[[:space:]]*\}$/ { exit }
                active { sub(/^[[:space:]]*/, ""); if (length) print }
            '
    } || true)"
    [ "$prove_path" = "$prove_plist" ] || return 1
    [ "$prove_loaded_program" = "$prove_program" ] || return 1
    [ "$prove_arguments" = "$prove_program" ] || return 1
    /usr/bin/printf '%s\n' "$prove_state" |
        /usr/bin/grep -Fq 'run interval = 10 seconds' || return 1
    /usr/bin/printf '%s\n' "$prove_state" |
        /usr/bin/grep -Eq '^[[:space:]]*(state = running|last exit code = 0)$'
}

loaded_job_path_is_expected_or_absent()
{
    expected_label="$1"
    expected_path="$2"
    if expected_state="$(/bin/launchctl print "$expected_label" 2>/dev/null)"; then
        observed_path="$({
            /usr/bin/printf '%s\n' "$expected_state" |
                /usr/bin/sed -n 's/^[[:space:]]*path = //p' |
                /usr/bin/head -n 1
        } || true)"
        [ "$observed_path" = "$expected_path" ] || return 1
    fi
}

installed_frontdoor_recovery_exact()
{
    [ -f "$TARGET_COREDNS" ] && [ ! -L "$TARGET_COREDNS" ] || return 1
    [ -f "$TARGET_FRONTDOOR_CONFIG" ] && [ ! -L "$TARGET_FRONTDOOR_CONFIG" ] || return 1
    [ -f "$TARGET_FRONTDOOR_PLIST" ] && [ ! -L "$TARGET_FRONTDOOR_PLIST" ] || return 1
    [ -f "$TARGET_ALIAS_PLIST" ] && [ ! -L "$TARGET_ALIAS_PLIST" ] || return 1
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$TARGET_COREDNS")" = "root:wheel:555" ] || return 1
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$TARGET_FRONTDOOR_CONFIG")" = "root:wheel:644" ] || return 1
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$TARGET_FRONTDOOR_PLIST")" = "root:wheel:644" ] || return 1
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$TARGET_ALIAS_PLIST")" = "root:wheel:644" ] || return 1
    [ "$(sha256 "$TARGET_COREDNS")" = "$COREDNS_SHA256" ] || return 1
    [ "$(sha256 "$TARGET_FRONTDOOR_CONFIG")" = "$FRONTDOOR_CONFIG_SHA256" ] || return 1
    [ "$(sha256 "$TARGET_FRONTDOOR_PLIST")" = "$FRONTDOOR_PLIST_SHA256" ] || return 1
    [ "$(sha256 "$TARGET_ALIAS_PLIST")" = "$ALIAS_PLIST_SHA256" ] || return 1
    loaded_job_path_is_expected_or_absent "$FRONTDOOR_LABEL" "$TARGET_FRONTDOOR_PLIST" || return 1
    loaded_job_path_is_expected_or_absent "$ALIAS_LABEL" "$TARGET_ALIAS_PLIST" || return 1
    installed_frontdoor_state="$(/bin/launchctl print "$FRONTDOOR_LABEL" 2>/dev/null)" || return 1
    /bin/launchctl print "$ALIAS_LABEL" >/dev/null 2>&1 || return 1
    [ "$({ /usr/bin/printf '%s\n' "$installed_frontdoor_state" | /usr/bin/sed -n 's/^[[:space:]]*program = //p' | /usr/bin/head -n 1; } || true)" = "$TARGET_COREDNS" ] || return 1
    expected_installed_frontdoor_arguments="$(/usr/bin/printf '%s\n' "$TARGET_COREDNS" -conf "$TARGET_FRONTDOOR_CONFIG")"
    [ "$(/usr/bin/printf '%s\n' "$installed_frontdoor_state" | loaded_arguments)" = "$expected_installed_frontdoor_arguments" ] || return 1
    /usr/bin/printf '%s\n' "$installed_frontdoor_state" |
        /usr/bin/grep -Eq '^[[:space:]]*state = running$' || return 1
    /sbin/ifconfig lo0 | /usr/bin/grep -q "inet $FRONTDOOR_DNS " || return 1
    dns_answer "$FRONTDOOR_DNS" 53 udp || return 1
    dns_answer "$FRONTDOOR_DNS" 53 tcp || return 1
    dnssec_servfail "$FRONTDOOR_DNS" 53 udp || return 1
    dnssec_servfail "$FRONTDOOR_DNS" 53 tcp || return 1
    ai_reachable_via_dns "$FRONTDOOR_DNS" 53
}

install_frontdoor_recovery_plane()
{
    [ "$frontdoor_proven" = true ] || return 1
    [ -n "$stage" ] && [ -d "$stage" ] && [ ! -L "$stage" ] || return 1
    root_plane_mutated=true
    /bin/launchctl bootout "$FRONTDOOR_LABEL" >/dev/null 2>&1 || true
    /bin/launchctl bootout "$ALIAS_LABEL" >/dev/null 2>&1 || true
    atomic_install "$stage/coredns" "$TARGET_COREDNS" 0555 "$COREDNS_SHA256" || return 1
    atomic_install "$stage/Corefile" "$TARGET_FRONTDOOR_CONFIG" 0644 "$FRONTDOOR_CONFIG_SHA256" || return 1
    atomic_install "$stage/frontdoor.plist" "$TARGET_FRONTDOOR_PLIST" 0644 "$FRONTDOOR_PLIST_SHA256" || return 1
    atomic_install "$stage/alias.plist" "$TARGET_ALIAS_PLIST" 0644 "$ALIAS_PLIST_SHA256" || return 1
    /bin/launchctl bootstrap system "$TARGET_ALIAS_PLIST" >/dev/null 2>&1 || return 1
    /bin/launchctl bootstrap system "$TARGET_FRONTDOOR_PLIST" >/dev/null 2>&1 || return 1
    /bin/sleep 2
    installed_frontdoor_recovery_exact || return 1
    resolver_mutated=true
    set_system_dns_and_prove "$FRONTDOOR_DNS" || return 1
    resolver_mutated=false
    frontdoor_required_for_recovery=true
}

cleanup()
{
    exit_status=$?
    trap - EXIT HUP INT TERM
    set +e
    if ! resume_dnscrypt_if_needed; then
        /usr/bin/printf '%s\n' 'ROOT_PLANE_ROLLBACK=CRITICAL-dnscrypt-backend-remains-suspended' >&2
    fi
    if ! resume_primary_if_needed; then
        /usr/bin/printf '%s\n' 'ROOT_PLANE_ROLLBACK=CRITICAL-primary-backend-remains-suspended' >&2
    fi
    if [ "$success" != true ] && { [ "$resolver_mutated" = true ] || [ "$root_plane_mutated" = true ]; }; then
        if restore_bridge_dns; then
            resolver_mutated=false
            frontdoor_required_for_recovery=false
            /usr/bin/printf '%s\n' 'ROOT_PLANE_ROLLBACK=bridge-system-dns-and-ai-restored-and-verified' >&2
        elif restore_frontdoor_dns; then
            resolver_mutated=false
            frontdoor_required_for_recovery=true
            /usr/bin/printf '%s\n' 'ROOT_PLANE_ROLLBACK=bridge-unavailable-system-frontdoor-and-ai-retained' >&2
        else
            frontdoor_required_for_recovery=true
            /usr/bin/printf '%s\n' 'ROOT_PLANE_ROLLBACK=CRITICAL-neither-bridge-nor-frontdoor-system-recovery-proven' >&2
        fi
        if [ "$root_plane_mutated" = true ] && [ "$frontdoor_required_for_recovery" != true ]; then
            if rollback_root_plane; then
                if restore_bridge_dns; then
                    /usr/bin/printf '%s\n' 'ROOT_PLANE_FILES=previous-state-restored-and-system-ai-reproved' >&2
                elif install_frontdoor_recovery_plane; then
                    /usr/bin/printf '%s\n' 'ROOT_PLANE_FILES=frontdoor-reinstalled-after-post-rollback-bridge-loss' >&2
                else
                    /usr/bin/printf '%s\n' 'ROOT_PLANE_FILES=CRITICAL-post-rollback-recovery-unproven' >&2
                fi
            else
                /usr/bin/printf '%s\n' 'ROOT_PLANE_FILES=CRITICAL-rollback-incomplete' >&2
            fi
        elif [ "$root_plane_mutated" = true ]; then
            /usr/bin/printf '%s\n' 'ROOT_PLANE_FILES=retained-and-retry-reconcilable-to-preserve-proven-internet' >&2
        fi
    fi
    case "$stage" in
        /var/root/nextlevelapex-root-plane.*) /bin/rm -rf -- "$stage" ;;
    esac
    exit "$exit_status"
}

trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

[ "$#" -eq 1 ] || fail "installer requires one pinned self hash"
/usr/bin/printf '%s\n' "$EXPECTED_SELF_SHA256" |
    /usr/bin/grep -Eq '^[0-9a-f]{64}$' || fail "installer self hash is malformed"
[ "$(/usr/bin/id -u)" -eq 0 ] || fail "installer must run as root"
[ "$0" = "$SELF" ] || fail "installer must execute from its canonical root-only path"
if [ ! -f "$SELF" ] || [ -L "$SELF" ]; then
    fail "installer self path is unsafe"
fi
[ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$SELF")" = "root:wheel:500" ] ||
    fail "installer self metadata is unsafe"
[ "$(sha256 "$SELF")" = "$EXPECTED_SELF_SHA256" ] || fail "installer self hash mismatch"
[ "$(/usr/bin/id -u "$OWNER_USER")" = "$OWNER_UID" ] || fail "owner identity changed"
detect_active_service || fail "default route does not map uniquely to expected Wi-Fi/en0"
no_active_scoped_tunnel_dns || fail "active scoped tunnel DNS exists or cannot be inspected"
loaded_job_path_is_expected_or_absent "$FRONTDOOR_LABEL" "$TARGET_FRONTDOOR_PLIST" ||
    fail "frontdoor label is loaded from an unexpected path"
loaded_job_path_is_expected_or_absent "$ALIAS_LABEL" "$TARGET_ALIAS_PLIST" ||
    fail "loopback alias label is loaded from an unexpected path"
loaded_job_path_is_expected_or_absent "$PF_GUARD_LABEL" "$TARGET_PF_GUARD_PLIST" ||
    fail "PF child guard label is loaded from an unexpected path"
loaded_job_path_is_expected_or_absent "$PF_ENABLE_LABEL" "$TARGET_PF_ENABLE_PLIST" ||
    fail "PF enable owner label is loaded from an unexpected path"
if /bin/launchctl print "$FRONTDOOR_LABEL" >/dev/null 2>&1; then frontdoor_was_loaded=true; fi
if /bin/launchctl print "$ALIAS_LABEL" >/dev/null 2>&1; then alias_was_loaded=true; fi
if /bin/launchctl print "$PF_GUARD_LABEL" >/dev/null 2>&1; then pf_guard_was_loaded=true; fi
if /bin/launchctl print "$PF_ENABLE_LABEL" >/dev/null 2>&1; then pf_enable_was_loaded=true; fi
if /sbin/ifconfig lo0 | /usr/bin/grep -q "inet $FRONTDOOR_DNS "; then
    alias_was_present=true
fi
current_resolver="$(/usr/sbin/networksetup -getdnsservers "$SERVICE_NAME")"
case "$current_resolver" in
    "$RECOVERY_DNS") ;;
    "$FRONTDOOR_DNS")
        installed_frontdoor_recovery_exact || fail "existing frontdoor recovery plane is not exact"
        system_dns_and_ai_proven "$FRONTDOOR_DNS" || fail "existing frontdoor recovery DNS cannot reach AI"
        frontdoor_proven=true
        resolver_mutated=true
        restore_bridge_dns || fail "could not move existing recovery state to the proven bridge snapshot"
        resolver_mutated=false
        ;;
    *) fail "current resolver is neither the bridge snapshot nor the dedicated frontdoor" ;;
esac
bridge_route_exact || fail "Pi-hole recovery address is not routed through bridge100"
dns_answer "$RECOVERY_DNS" 53 udp || fail "bridge DNS UDP preflight failed"
dns_answer "$RECOVERY_DNS" 53 tcp || fail "bridge DNS TCP preflight failed"
dns_answer 127.0.0.1 15053 udp || fail "CoreDNS backend UDP preflight failed"
dns_answer 127.0.0.1 15053 tcp || fail "CoreDNS backend TCP preflight failed"
dns_answer 127.0.0.1 5053 udp || fail "DNSCrypt UDP preflight failed"
dns_answer 127.0.0.1 5053 tcp || fail "DNSCrypt TCP preflight failed"
dnssec_servfail 127.0.0.1 5053 udp || fail "DNSCrypt DNSSEC UDP preflight failed"
dnssec_servfail 127.0.0.1 5053 tcp || fail "DNSCrypt DNSSEC TCP preflight failed"
ai_reachable_via_dns "$RECOVERY_DNS" 53 || fail "AI HTTPS is not reachable through recovery DNS"
prove_primary_identity || fail "primary CoreDNS identity preflight failed"
prove_dnscrypt_identity || fail "encrypted DNSCrypt identity preflight failed"
if [ ! -f "$TARGET_PF_ANCHOR" ] || [ -L "$TARGET_PF_ANCHOR" ] ||
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$TARGET_PF_ANCHOR")" != "root:wheel:644" ]; then
    fail "preinstall PF child file is unsafe"
fi
preinstall_desired_filter="$(/sbin/pfctl -vnf "$TARGET_PF_ANCHOR" 2>/dev/null | /usr/bin/awk '/^(pass|block) /')"
preinstall_desired_nat="$(/sbin/pfctl -vnf "$TARGET_PF_ANCHOR" 2>/dev/null | /usr/bin/awk '/^(rdr|nat|binat) /')"
preinstall_live_filter="$(/sbin/pfctl -a com.nextlevelapex.dns -sr 2>/dev/null)"
preinstall_live_nat="$(/sbin/pfctl -a com.nextlevelapex.dns -sn 2>/dev/null)"
if [ -z "$preinstall_desired_filter" ] || [ -n "$preinstall_desired_nat" ] ||
    [ "$preinstall_live_filter" != "$preinstall_desired_filter" ] || [ -n "$preinstall_live_nat" ]; then
    fail "preinstall on-disk and live PF child states are not congruent"
fi
/usr/bin/printf '%s\n' "$preinstall_desired_filter" |
    /usr/bin/grep -Fq 'to 127.0.0.2 port = 53' || fail "preinstall PF rollback lacks the frontdoor path"
/usr/bin/printf '%s\n' "$preinstall_desired_filter" |
    /usr/bin/grep -Fq 'on bridge100' || fail "preinstall PF rollback lacks the bridge path"

stage="$(/usr/bin/mktemp -d /var/root/nextlevelapex-root-plane.XXXXXXXX)"
case "$stage" in
    /var/root/nextlevelapex-root-plane.*) ;;
    *) fail "unsafe root staging directory" ;;
esac
/usr/sbin/chown root:wheel "$stage"
/bin/chmod 0700 "$stage"

stage_asset()
{
    source_file="$1"
    expected_hash="$2"
    staged_name="$3"
    staged_mode="$4"
    if [ ! -f "$source_file" ] || [ -L "$source_file" ]; then
        fail "unsafe source asset: $source_file"
    fi
    [ "$(sha256 "$source_file")" = "$expected_hash" ] || fail "source hash drift: $source_file"
    /usr/bin/install -o root -g wheel -m "$staged_mode" "$source_file" "$stage/$staged_name"
    [ "$(sha256 "$stage/$staged_name")" = "$expected_hash" ] || fail "staged hash mismatch: $staged_name"
}

stage_asset "$COREDNS_SOURCE" "$COREDNS_SHA256" coredns 0555
stage_asset "$FRONTDOOR_CONFIG_SOURCE" "$FRONTDOOR_CONFIG_SHA256" Corefile 0644
stage_asset "$FRONTDOOR_PLIST_SOURCE" "$FRONTDOOR_PLIST_SHA256" frontdoor.plist 0644
stage_asset "$ALIAS_PLIST_SOURCE" "$ALIAS_PLIST_SHA256" alias.plist 0644
stage_asset "$PF_ANCHOR_SOURCE" "$PF_ANCHOR_SHA256" pf-anchor 0644
stage_asset "$PF_FALLBACK_SOURCE" "$PF_FALLBACK_SHA256" pf-fallback 0644
stage_asset "$PF_GUARD_SOURCE" "$PF_GUARD_SHA256" pf-guard 0755
stage_asset "$PF_GUARD_PLIST_SOURCE" "$PF_GUARD_PLIST_SHA256" pf-guard.plist 0644
stage_asset "$PF_ENABLE_SOURCE" "$PF_ENABLE_SHA256" pf-enable 0755
stage_asset "$PF_ENABLE_PLIST_SOURCE" "$PF_ENABLE_PLIST_SHA256" pf-enable.plist 0644

for plist in frontdoor.plist alias.plist pf-guard.plist pf-enable.plist; do
    /usr/bin/plutil -lint "$stage/$plist" >/dev/null || fail "invalid staged plist: $plist"
done
/bin/sh -n "$stage/pf-guard" || fail "invalid staged PF guard shell"
/bin/sh -n "$stage/pf-enable" || fail "invalid staged PF enable shell"
/sbin/pfctl -vnf "$stage/pf-anchor" >/dev/null 2>&1 || fail "invalid staged PF policy"
/sbin/pfctl -vnf /etc/pf.conf >/dev/null 2>&1 || fail "main PF config does not parse"

sudoers_service="$SERVICE_NAME"
sudoers_stage="$stage/nextlevelapex.sudoers"
/usr/bin/printf '%s\n' \
    "$OWNER_USER ALL=(root) NOPASSWD: /usr/libexec/ApplicationFirewall/socketfilterfw --setstealthmode on, /usr/sbin/networksetup -setdnsservers $sudoers_service 127.0.0.2, /usr/sbin/networksetup -setdnsservers $sudoers_service 192.168.64.2, /usr/sbin/networksetup -setdnsservers $sudoers_service Empty, /sbin/pfctl -s info, /sbin/pfctl -sn, /sbin/pfctl -sr, /sbin/pfctl -a com.nextlevelapex.dns -sn, /sbin/pfctl -a com.nextlevelapex.dns -sr, /sbin/pfctl -s References, /bin/cat /var/run/com.nextlevelapex.dns-pf.token" \
    >"$sudoers_stage"
/usr/sbin/chown root:wheel "$sudoers_stage"
/bin/chmod 0440 "$sudoers_stage"
/usr/sbin/visudo -cf "$sudoers_stage" >/dev/null || fail "staged sudoers fragment is invalid"

for directory in "$SUPPORT_DIR" "$ROOT_BIN_DIR" "$FRONTDOOR_DIR" "$LOG_DIR" "$BACKUP_ROOT"; do
    if [ -L "$directory" ] || { [ -e "$directory" ] && [ ! -d "$directory" ]; }; then
        fail "unsafe target directory: $directory"
    fi
done
/bin/mkdir -p "$ROOT_BIN_DIR" "$FRONTDOOR_DIR" "$LOG_DIR" "$BACKUP_ROOT"
/usr/sbin/chown root:wheel "$SUPPORT_DIR" "$ROOT_BIN_DIR" "$FRONTDOOR_DIR" "$LOG_DIR" "$BACKUP_ROOT"
/bin/chmod 0755 "$SUPPORT_DIR" "$ROOT_BIN_DIR" "$FRONTDOOR_DIR" "$LOG_DIR"
/bin/chmod 0700 "$BACKUP_ROOT"

stamp="$(/bin/date -u +%Y%m%dT%H%M%SZ)"
backup_dir="$BACKUP_ROOT/root-plane-${stamp}-$$"
/bin/mkdir "$backup_dir"
/usr/sbin/chown root:wheel "$backup_dir"
/bin/chmod 0700 "$backup_dir"

safe_existing_target()
{
    target="$1"
    if [ -L "$target" ] || { [ -e "$target" ] && [ ! -f "$target" ]; }; then
        fail "unsafe existing target: $target"
    fi
}

backup_target()
{
    target="$1"
    name="$2"
    safe_existing_target "$target"
    if [ -f "$target" ]; then
        /bin/cp -p "$target" "$backup_dir/$name"
        /usr/bin/cmp -s "$target" "$backup_dir/$name" || fail "backup verification failed: $target"
    fi
}

backup_target "$TARGET_COREDNS" coredns
backup_target "$TARGET_FRONTDOOR_CONFIG" Corefile
backup_target "$TARGET_FRONTDOOR_PLIST" com.nextlevelapex.coredns-frontdoor.plist
backup_target "$TARGET_ALIAS_PLIST" com.nextlevelapex.lo0-alias.plist
backup_target "$TARGET_PF_ANCHOR" com.nextlevelapex.dns
backup_target "$TARGET_PF_FALLBACK" com.nextlevelapex.dns-fallback
backup_target "$TARGET_PF_GUARD" dns-pf-ensure.sh
backup_target "$TARGET_PF_GUARD_PLIST" com.nextlevelapex.dns-pf.plist
backup_target "$TARGET_PF_ENABLE" dns-pf-enable.sh
backup_target "$TARGET_PF_ENABLE_PLIST" com.nextlevelapex.dns-pf-enable.plist
backup_target "$TARGET_SUDOERS" sudoers.nextlevelapex
backup_target "$PF_TOKEN" dns-pf.token
for old_sudoers in \
    /etc/sudoers.d/98-nextlevelapex-frontdoor-setup \
    /etc/sudoers.d/99-claude-dns-diag \
    /etc/sudoers.d/nextlevelapex-networksetup; do
    backup_target "$old_sudoers" "retired.$(/usr/bin/basename "$old_sudoers")"
done

atomic_install()
{
    staged_file="$1"
    target="$2"
    target_mode="$3"
    target_hash="$4"
    safe_existing_target "$target"
    target_stage="${target}.new.$$"
    if [ -e "$target_stage" ] || [ -L "$target_stage" ]; then
        fail "unsafe target stage: $target_stage"
    fi
    /usr/bin/install -o root -g wheel -m "$target_mode" "$staged_file" "$target_stage"
    [ "$(sha256 "$target_stage")" = "$target_hash" ] || fail "target-stage hash mismatch: $target"
    /bin/mv -f "$target_stage" "$target"
    [ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$target")" = "root:wheel:${target_mode#0}" ] ||
        fail "target metadata mismatch: $target"
    [ "$(sha256 "$target")" = "$target_hash" ] || fail "installed hash mismatch: $target"
}

root_plane_mutated=true
/bin/launchctl bootout "$PF_GUARD_LABEL" >/dev/null 2>&1 || true
/bin/launchctl bootout "$PF_ENABLE_LABEL" >/dev/null 2>&1 || true
/bin/launchctl bootout "$FRONTDOOR_LABEL" >/dev/null 2>&1 || true
/bin/launchctl bootout "$ALIAS_LABEL" >/dev/null 2>&1 || true

atomic_install "$stage/coredns" "$TARGET_COREDNS" 0555 "$COREDNS_SHA256"
atomic_install "$stage/Corefile" "$TARGET_FRONTDOOR_CONFIG" 0644 "$FRONTDOOR_CONFIG_SHA256"
atomic_install "$stage/frontdoor.plist" "$TARGET_FRONTDOOR_PLIST" 0644 "$FRONTDOOR_PLIST_SHA256"
atomic_install "$stage/alias.plist" "$TARGET_ALIAS_PLIST" 0644 "$ALIAS_PLIST_SHA256"
atomic_install "$stage/pf-anchor" "$TARGET_PF_ANCHOR" 0644 "$PF_ANCHOR_SHA256"
atomic_install "$stage/pf-fallback" "$TARGET_PF_FALLBACK" 0644 "$PF_FALLBACK_SHA256"
atomic_install "$stage/pf-guard" "$TARGET_PF_GUARD" 0755 "$PF_GUARD_SHA256"
atomic_install "$stage/pf-guard.plist" "$TARGET_PF_GUARD_PLIST" 0644 "$PF_GUARD_PLIST_SHA256"
atomic_install "$stage/pf-enable" "$TARGET_PF_ENABLE" 0755 "$PF_ENABLE_SHA256"
atomic_install "$stage/pf-enable.plist" "$TARGET_PF_ENABLE_PLIST" 0644 "$PF_ENABLE_PLIST_SHA256"
atomic_install "$sudoers_stage" "$TARGET_SUDOERS" 0440 "$(sha256 "$sudoers_stage")"
/usr/sbin/visudo -cf /etc/sudoers >/dev/null || fail "installed sudoers policy is invalid"
for old_sudoers in \
    /etc/sudoers.d/98-nextlevelapex-frontdoor-setup \
    /etc/sudoers.d/99-claude-dns-diag \
    /etc/sudoers.d/nextlevelapex-networksetup; do
    if [ -f "$old_sudoers" ] && [ ! -L "$old_sudoers" ]; then
        /bin/rm -f "$old_sudoers"
    fi
done
/usr/sbin/visudo -cf /etc/sudoers >/dev/null || fail "sudoers invalid after retiring temporary rules"

/bin/launchctl bootstrap system "$TARGET_ALIAS_PLIST" || fail "could not bootstrap loopback alias"
/bin/launchctl bootstrap system "$TARGET_FRONTDOOR_PLIST" || fail "could not bootstrap root frontdoor"
/bin/sleep 2
/sbin/ifconfig lo0 | /usr/bin/grep -q "inet $FRONTDOOR_DNS " || fail "loopback alias is absent"
frontdoor_state="$(/bin/launchctl print "$FRONTDOOR_LABEL" 2>/dev/null)" || fail "frontdoor job is absent"
/usr/bin/printf '%s\n' "$frontdoor_state" | /usr/bin/grep -Eq '^[[:space:]]*state = running$' || fail "frontdoor is not running"
/usr/bin/printf '%s\n' "$frontdoor_state" | /usr/bin/grep -Fq "program = $TARGET_COREDNS" || fail "frontdoor program identity mismatch"
dns_answer "$FRONTDOOR_DNS" 53 udp || fail "frontdoor UDP proof failed"
dns_answer "$FRONTDOOR_DNS" 53 tcp || fail "frontdoor TCP proof failed"
dnssec_servfail "$FRONTDOOR_DNS" 53 udp || fail "frontdoor DNSSEC UDP proof failed"
dnssec_servfail "$FRONTDOOR_DNS" 53 tcp || fail "frontdoor DNSSEC TCP proof failed"
filtering_exact "$FRONTDOOR_DNS" 53 udp || fail "frontdoor UDP filtering proof failed"
filtering_exact "$FRONTDOOR_DNS" 53 tcp || fail "frontdoor TCP filtering proof failed"
ai_reachable_via_dns "$FRONTDOOR_DNS" 53 || fail "AI HTTPS is not reachable through frontdoor DNS"
outage_proof_step="not-started"
prove_frontdoor_encrypted_fallback ||
    fail "frontdoor encrypted fallback outage proof failed at $outage_proof_step"
frontdoor_proven=true

set +e
"$TARGET_PF_GUARD"
initial_guard_rc=$?
set -e
if [ "$initial_guard_rc" -ne 0 ]; then
    /sbin/pfctl -s info 2>/dev/null |
        /usr/bin/grep -Eq '^Status:[[:space:]]+Disabled' ||
        fail "static PF child reconciliation failed while PF was enabled"
    disabled_desired_filter="$(/sbin/pfctl -vnf "$TARGET_PF_ANCHOR" 2>/dev/null | /usr/bin/awk '/^(pass|block) /')"
    disabled_live_filter="$(/sbin/pfctl -a com.nextlevelapex.dns -sr 2>/dev/null)"
    disabled_live_nat="$(/sbin/pfctl -a com.nextlevelapex.dns -sn 2>/dev/null)"
    if [ -z "$disabled_desired_filter" ] || [ "$disabled_live_filter" != "$disabled_desired_filter" ] ||
        [ -n "$disabled_live_nat" ]; then
        fail "PF-disabled child repair was not exact"
    fi
fi
"$TARGET_PF_ENABLE" || fail "PF enable-token ownership failed"
"$TARGET_PF_GUARD" || fail "static PF child reconciliation failed after PF enable ownership"
/bin/launchctl bootstrap system "$TARGET_PF_ENABLE_PLIST" || fail "could not bootstrap PF enable owner"
/bin/launchctl bootstrap system "$TARGET_PF_GUARD_PLIST" || fail "could not bootstrap PF child guard"
/bin/sleep 1
prove_pf_launchdaemon "$PF_ENABLE_LABEL" "$TARGET_PF_ENABLE_PLIST" "$TARGET_PF_ENABLE" ||
    fail "PF enable owner loaded-state proof failed"
prove_pf_launchdaemon "$PF_GUARD_LABEL" "$TARGET_PF_GUARD_PLIST" "$TARGET_PF_GUARD" ||
    fail "PF child guard loaded-state proof failed"
/sbin/pfctl -s info 2>/dev/null | /usr/bin/grep -Eq '^Status:[[:space:]]+Enabled' || fail "PF is not enabled"
desired_filter="$(/sbin/pfctl -vnf "$TARGET_PF_ANCHOR" 2>/dev/null | /usr/bin/awk '/^(pass|block) /')"
live_filter="$(/sbin/pfctl -a com.nextlevelapex.dns -sr 2>/dev/null)"
live_nat="$(/sbin/pfctl -a com.nextlevelapex.dns -sn 2>/dev/null)"
if [ -z "$desired_filter" ] || [ "$live_filter" != "$desired_filter" ]; then
    fail "live PF child filter is not exact"
fi
[ -z "$live_nat" ] || fail "live PF child NAT is not empty"
if [ ! -f "$PF_TOKEN" ] || [ -L "$PF_TOKEN" ]; then
    fail "PF ownership token is absent"
fi
[ "$(/usr/bin/stat -f '%Su:%Sg:%Lp' "$PF_TOKEN")" = "root:wheel:600" ] || fail "PF token metadata mismatch"
pf_token_value="$(/bin/cat "$PF_TOKEN")"
case "$pf_token_value" in ""|*[!0-9]*) fail "PF token is malformed" ;; esac
/sbin/pfctl -s References 2>/dev/null | /usr/bin/awk -v wanted="$pf_token_value" '
    /^[[:space:]]*[0-9]+[[:space:]]/ {
        for (field=2; field<=NF; field++) if ($field == wanted) found=1
    }
    END { exit(found ? 0 : 1) }
' || fail "PF ownership token is absent from kernel references"
public_dns_blocked udp || fail "public plaintext UDP DNS was not blocked"
public_dns_blocked tcp || fail "public plaintext TCP DNS was not blocked"
bridge_route_exact || fail "bridge route changed during PF installation"
dns_answer "$RECOVERY_DNS" 53 udp || fail "bridge UDP DNS failed after PF installation"
dns_answer "$RECOVERY_DNS" 53 tcp || fail "bridge TCP DNS failed after PF installation"

detect_active_service || fail "active network service changed before cutover"
no_active_scoped_tunnel_dns || fail "scoped tunnel DNS appeared before cutover"
[ "$(/usr/sbin/networksetup -getdnsservers "$SERVICE_NAME")" = "$RECOVERY_DNS" ] || fail "resolver snapshot changed before cutover"
dns_answer "$FRONTDOOR_DNS" 53 udp || fail "frontdoor changed before cutover"
dns_answer "$FRONTDOOR_DNS" 53 tcp || fail "frontdoor changed before cutover"
ai_reachable_via_dns "$FRONTDOOR_DNS" 53 || fail "AI HTTPS changed before cutover"
detect_active_service || fail "active network service changed immediately before cutover"
no_active_scoped_tunnel_dns || fail "scoped tunnel DNS appeared immediately before cutover"
[ "$(/usr/sbin/networksetup -getdnsservers "$SERVICE_NAME")" = "$RECOVERY_DNS" ] ||
    fail "resolver snapshot changed immediately before cutover"
resolver_mutated=true
/usr/sbin/networksetup -setdnsservers "$SERVICE_NAME" "$FRONTDOOR_DNS" || fail "resolver cutover command failed"
flush_dns
[ "$(/usr/sbin/networksetup -getdnsservers "$SERVICE_NAME")" = "$FRONTDOOR_DNS" ] || fail "resolver cutover verification failed"
detect_active_service || fail "active service changed after cutover"
no_active_scoped_tunnel_dns || fail "scoped tunnel DNS appeared after cutover"
dns_answer "$FRONTDOOR_DNS" 53 udp || fail "frontdoor UDP failed after cutover"
dns_answer "$FRONTDOOR_DNS" 53 tcp || fail "frontdoor TCP failed after cutover"
filtering_exact "$FRONTDOOR_DNS" 53 udp || fail "filtering failed after cutover"
filtering_exact "$FRONTDOOR_DNS" 53 tcp || fail "TCP filtering failed after cutover"
default_answer="$(/usr/bin/dig +time=2 +tries=1 +short example.com A 2>/dev/null)" || fail "system DNS query failed"
/usr/bin/printf '%s\n' "$default_answer" | public_ipv4_answer || fail "system DNS did not return a public address"
/usr/bin/dig +time=2 +tries=1 example.com A 2>/dev/null | /usr/bin/grep -Fq "SERVER: $FRONTDOOR_DNS#53" || fail "system dig did not use the frontdoor"
bounded_system_host_lookup example.com 2>/dev/null | /usr/bin/grep -Eq 'ip_address: ([0-9]{1,3}\.){3}[0-9]{1,3}' || fail "macOS resolver API failed"
ai_reachable_system || fail "AI HTTPS failed after system cutover"
public_dns_blocked udp || fail "public UDP DNS escaped after cutover"
public_dns_blocked tcp || fail "public TCP DNS escaped after cutover"
outage_proof_step="not-started"
prove_full_user_plane_dot_fallback ||
    fail "full user-plane outage did not retain encrypted DoT Internet at $outage_proof_step"

success=true
/usr/bin/printf 'ROOT_PLANE_INSTALL=complete DNS=%s BACKUP=%s PF_TOKEN=%s\n' \
    "$FRONTDOOR_DNS" "$backup_dir" "$pf_token_value"
/bin/rm -f -- "$0" >/dev/null 2>&1 || true
exit 0
