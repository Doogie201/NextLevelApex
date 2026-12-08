#!/bin/zsh
set -u
set -o pipefail

PATH="/opt/homebrew/sbin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
umask 077

# Use the system DNS client: the legacy Homebrew dig fails in launchd context.
dig() { /usr/bin/dig "$@"; }

LOG_DIR="$HOME/Library/Logs/NextLevelApex"
LOG_FILE="$LOG_DIR/dns-health.log"
EVENT_LOG="$LOG_DIR/dns-health-events.jsonl"
STATE_FILE="$LOG_DIR/dns-health.state"
SELFHEAL_SCRIPT="$HOME/Library/Application Support/NextLevelApex/bin/dns-stack-selfheal.sh"
SELFHEAL_SUPERVISOR="$HOME/Library/Application Support/NextLevelApex/bin/nextlevelapex-dns-process-supervisor.sh"
SELFHEAL_LABEL="com.nextlevelapex.dns-selfheal"
SELFHEAL_PLIST="$HOME/Library/LaunchAgents/${SELFHEAL_LABEL}.plist"
SELFHEAL_LAUNCHD_LOG="$LOG_DIR/dns-selfheal.launchd.log"
LOCK_UID="$(id -u)"
LOCK_ROOT="$LOG_DIR/locks"
SELFHEAL_LOCK_FILE="$LOCK_ROOT/com.nextlevelapex.dns-selfheal.${LOCK_UID}.lockf"
SELFHEAL_WORKER_LOCK_FILE="$LOCK_ROOT/com.nextlevelapex.dns-selfheal-worker.${LOCK_UID}.lockf"
SELFHEAL_WORKER_OWNER_FILE="$LOCK_ROOT/com.nextlevelapex.dns-selfheal-worker.${LOCK_UID}.owner"
LOCK_FILE="$LOCK_ROOT/com.nextlevelapex.dns-health.${LOCK_UID}.lockf"

EXPECTED_RESOLVER="127.0.0.2"
SYSTEM_DNS_PORT="53"
FRONTDOOR_ADDRESS="127.0.0.2"
FRONTDOOR_PORT="53"
FRONTDOOR_LABEL="com.nextlevelapex.coredns-frontdoor"
FRONTDOOR_PLIST="/Library/LaunchDaemons/${FRONTDOOR_LABEL}.plist"
FRONTDOOR_ROOT="/Library/Application Support/NextLevelApex/coredns-frontdoor"
FRONTDOOR_BIN="${FRONTDOOR_ROOT}/coredns"
FRONTDOOR_CONFIG="${FRONTDOOR_ROOT}/Corefile"
FRONTDOOR_LOG="/Library/Logs/NextLevelApex/coredns-frontdoor.log"
FRONTDOOR_BIN_SHA256="b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
FRONTDOOR_CONFIG_SHA256="3dafa298f24e6aa97d11e4970b92b3bd188bede11c371e3e035ebeed3989be98"
LOOPBACK_ALIAS_LABEL="com.nextlevelapex.lo0-alias"
LOOPBACK_ALIAS_PLIST="/Library/LaunchDaemons/${LOOPBACK_ALIAS_LABEL}.plist"
COREDNS_ADDRESS="127.0.0.1"
COREDNS_PORT="15053"
COREDNS_VERSION="1.14.6"
COREDNS_LABEL="com.nextlevelapex.coredns"
COREDNS_PLIST="$HOME/Library/LaunchAgents/${COREDNS_LABEL}.plist"
COREDNS_BIN="/opt/homebrew/bin/coredns"
COREDNS_BIN_REAL="/opt/homebrew/Cellar/coredns/1.14.6/bin/coredns"
COREDNS_BIN_SHA256="b7ac3ea69f86bb837d3892ec9574aae47b0766cc139042a66d0a84dde4565d7e"
COREFILE="$HOME/Library/Application Support/NextLevelApex/coredns/Corefile"
PRIMARY_ADDRESS="192.168.64.2"
PRIMARY_PORT="53"
COLIMA_BRIDGE_ADDRESS="192.168.64.2"
DNSCRYPT_ADDRESS="127.0.0.1"
DNSCRYPT_PORT="5053"
DNSCRYPT_VERSION="2.1.16"
DNSCRYPT_BIN="/opt/homebrew/sbin/dnscrypt-proxy"
DNSCRYPT_BIN_REAL="/opt/homebrew/Cellar/dnscrypt-proxy/2.1.16/sbin/dnscrypt-proxy"
DNSCRYPT_BIN_SHA256="7450bd312c579070c50c6a4e599b9d6fbda8121865f8bfd2376ca1cb2c895cd4"
DNSCRYPT_LABEL="com.local.doh"
DNSCRYPT_PLIST="$HOME/Library/LaunchAgents/${DNSCRYPT_LABEL}.plist"
DNSCRYPT_CONFIG="$HOME/Library/Application Support/NextLevelApex/dnscrypt-proxy/dnscrypt-proxy.toml"
DNSCRYPT_LOG="$HOME/Library/Logs/NextLevelApex/dnscrypt-proxy.log"
DNSCRYPT_AGENT_LOG="$HOME/Library/Logs/com.local.doh.log"
FILTER_PROBE_DOMAIN="doubleclick.net"
EXPECTED_PIHOLE_UPSTREAM="host.docker.internal#5053"
EXPECTED_PIHOLE_IMAGE="pihole/pihole@sha256:ee348529cea9601df86ad94d62a39cad26117e1eac9e82d8876aa0ec7fe1ba27"
EXPECTED_PIHOLE_IMAGE_ID="sha256:ee348529cea9601df86ad94d62a39cad26117e1eac9e82d8876aa0ec7fe1ba27"
EXPECTED_PIHOLE_LABEL="dns-stack"
PIHOLE_PASSWORD_FILE="$HOME/.config/nextlevelapex/pihole_admin_password"
COLIMA_LABEL="sh.brew.colima"
PF_ANCHOR="com.nextlevelapex.dns"
PF_ANCHOR_FILE="/etc/pf.anchors/${PF_ANCHOR}"
PF_ANCHOR_SHA256="0cffd4b9cfcc695f6f2ed40b514268e41930d705ee1cf8448e3b8f46946fd260"
PF_CONFIG="/etc/pf.conf"
PF_GUARD_LABEL="com.nextlevelapex.dns-pf"
PF_GUARD_SCRIPT="/Library/Application Support/NextLevelApex/bin/dns-pf-ensure.sh"
PF_GUARD_SCRIPT_SHA256="00bed6818ef8fb24fb40fb1b4f560be72b50bd51026d3ba5d9680d43448d8997"
PF_GUARD_PLIST="/Library/LaunchDaemons/${PF_GUARD_LABEL}.plist"
PF_GUARD_PLIST_SHA256="ab440eccc4ca21370b8d2ab9b68ccc95fdfb8e27a35e4feea6a9469556189057"
PF_GUARD_LOG="/Library/Logs/NextLevelApex/dns-pf.log"
PF_ENABLE_LABEL="com.nextlevelapex.dns-pf-enable"
PF_ENABLE_SCRIPT="/Library/Application Support/NextLevelApex/bin/dns-pf-enable.sh"
PF_ENABLE_SCRIPT_SHA256="abc570fd567703c7ef3424f0f58a19d628f42aa6860a0b5a624f1afc511abb62"
PF_ENABLE_PLIST="/Library/LaunchDaemons/${PF_ENABLE_LABEL}.plist"
PF_ENABLE_PLIST_SHA256="a636ca5c906ead126d470f099345fe86f7f80e2acf78aae755f2162516aa5d77"
PF_ENABLE_LOG="/Library/Logs/NextLevelApex/dns-pf-enable.log"
PF_ENABLE_TOKEN_FILE="/var/run/com.nextlevelapex.dns-pf.token"
PLAINTEXT_PROBE_TARGET="1.1.1.1"
PLAINTEXT_IPV6_PROBE_TARGET="2606:4700:4700::1111"
CUTOVER_SENTINEL="$HOME/Library/Application Support/NextLevelApex/.dns-cutover-in-progress"
CUTOVER_GRACE_STATE="$LOG_DIR/dns-cutover-grace.logged"
CUTOVER_GRACE_LOCK="$LOG_DIR/.dns-cutover-grace-log.lock"
CUTOVER_OWNER_MARKER="nextlevelapex-dns-cutover"
CUTOVER_MAX_LEASE_SECONDS=7200

ALERT_INTERVAL_SECONDS=3600
MAX_LOG_BYTES=1048576
MAX_EVENT_BYTES=1048576
EXTERNAL_COMMAND_TIMEOUT_SECONDS=12

mkdir -p "$LOG_DIR"
[ ! -L "$LOCK_ROOT" ] || exit 73
mkdir -p "$LOCK_ROOT" || exit 73
[ -d "$LOCK_ROOT" ] || exit 73
chmod 700 "$LOCK_ROOT" || exit 73
[ "$(stat -f %Su "$LOCK_ROOT" 2>/dev/null || true)" = "$(id -un)" ] || exit 73
[ "$(stat -f %Lp "$LOCK_ROOT" 2>/dev/null || true)" = "700" ] || exit 73

compact_file() {
  local file="$1"
  local max_bytes="$2"
  local keep_lines="$3"
  local size tmp

  [ -f "$file" ] || return
  size="$(stat -f %z "$file" 2>/dev/null || printf '0')"
  if [[ "$size" =~ ^[0-9]+$ ]] && [ "$size" -gt "$max_bytes" ]; then
    tmp="${file}.tmp.$$"
    tail -n "$keep_lines" "$file" > "$tmp"
    if [ "$(stat -f %z "$tmp" 2>/dev/null || printf '0')" -gt "$max_bytes" ]; then
      tail -c "$max_bytes" "$tmp" > "${tmp}.small" && mv "${tmp}.small" "$tmp"
    fi
    mv "$tmp" "$file"
    rm -f "${tmp}.small"
  fi
}

log() {
  compact_file "$LOG_FILE" "$MAX_LOG_BYTES" 4000
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S %z')" "$1" >> "$LOG_FILE"
}

json_escape() {
  printf '%s' "$1" | awk '
    BEGIN { first = 1 }
    {
      gsub(/\\/, "\\\\")
      gsub(/"/, "\\\"")
      gsub(/\r/, "\\r")
      gsub(/\t/, "\\t")
      if (!first) printf "\\n"
      printf "%s", $0
      first = 0
    }
  '
}

join_notes() {
  local separator=""
  local output=""
  local item

  for item in "$@"; do
    output+="${separator}${item}"
    separator=";"
  done
  printf '%s' "$output"
}

emit_summary() {
  compact_file "$EVENT_LOG" "$MAX_EVENT_BYTES" 2000
  printf '{"timestamp":"%s","event":"health_summary","dns_mode":"%s","network_service":"%s","route_interface":"%s","resolver":"%s","frontdoor":"%s","coredns":"%s","primary":"%s","pihole":"%s","pihole_upstream":"%s","pihole_filtering":"%s","doh_proxy":"%s","pf":"%s","pf_mode":"%s","plaintext_dns":"%s","plaintext_dns_ipv6":"%s","system_dns":"%s","internet_ai":"%s","notes":"%s"}\n' \
    "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
    "$(json_escape "$dns_mode")" \
    "$(json_escape "$ACTIVE_NETWORK_SERVICE")" \
    "$(json_escape "$ACTIVE_ROUTE_INTERFACE")" \
    "$(json_escape "$resolver")" \
    "$(json_escape "$frontdoor")" \
    "$(json_escape "$coredns")" \
    "$(json_escape "$primary")" \
    "$(json_escape "$pihole")" \
    "$(json_escape "$pihole_upstream")" \
    "$(json_escape "$pihole_filtering")" \
    "$(json_escape "$doh_proxy")" \
    "$(json_escape "$pf_status")" \
    "$(json_escape "$pf_live_mode")" \
    "$(json_escape "$plaintext_dns")" \
    "$(json_escape "$plaintext_dns_ipv6")" \
    "$(json_escape "$system_dns")" \
    "$(json_escape "$internet_ai")" \
    "$(json_escape "$(join_notes "${notes[@]}")")" >> "$EVENT_LOG"
  compact_file "$EVENT_LOG" "$MAX_EVENT_BYTES" 2000
}

normalize_dns_servers() {
  printf '%s\n' "$1" |
    awk '
      {
        gsub(/^[[:space:]]+|[[:space:]]+$/, "")
        if (!length || /^There are(n.t| not) any DNS Servers set on /) next
        print
      }
    ' |
    paste -sd',' -
}

detect_active_network_service() {
  local service_order

  ACTIVE_ROUTE_INTERFACE="$(
    route -n get default 2>/dev/null |
      awk '/interface:/ {print $2; exit}'
  )"
  [ -n "$ACTIVE_ROUTE_INTERFACE" ] || return 1
  service_order="$(networksetup -listnetworkserviceorder 2>/dev/null || true)"
  ACTIVE_NETWORK_SERVICE="$(
    printf '%s\n' "$service_order" |
      awk -v expected_device="$ACTIVE_ROUTE_INTERFACE" '
        /^\((\*|[0-9]+)\)[[:space:]]/ {
          service = $0
          disabled = ($0 ~ /^\(\*\)/)
          sub(/^\((\*|[0-9]+)\)[[:space:]]*/, "", service)
          next
        }
        /Device:[[:space:]]*[^)]+\)/ {
          device = $0
          sub(/^.*Device:[[:space:]]*/, "", device)
          sub(/\).*$/, "", device)
          if (device == expected_device && !disabled) {
            matches++
            selected = service
          }
        }
        END {
          if (matches == 1) print selected
        }
      '
  )"
  [ -n "$ACTIVE_NETWORK_SERVICE" ] || return 1
  ACTIVE_SERVICE_RESOLVERS="$(
    normalize_dns_servers "$(
      networksetup -getdnsservers "$ACTIVE_NETWORK_SERVICE" 2>/dev/null || true
    )"
  )"
}

normalize_upstreams() {
  printf '%s' "$1" |
    tr '[],' '   ' |
    awk '{for (i = 1; i <= NF; i++) print $i}' |
    paste -sd',' -
}

run_bounded() {
  local timeout_seconds="$1"
  shift
  local command_pid timer_pid command_status marker

  marker="$(mktemp "${TMPDIR:-/tmp}/nlx-dns-health-timeout.XXXXXX")" || return 70
  rm -f "$marker"
  "$@" &
  command_pid=$!
  (
    timer_child_pid=""
    trap '
      trap - HUP INT TERM
      if [ -n "${timer_child_pid:-}" ]; then
        kill "$timer_child_pid" 2>/dev/null || true
        wait "$timer_child_pid" 2>/dev/null || true
      fi
      exit 0
    ' HUP INT TERM
    /bin/sleep "$timeout_seconds" &
    timer_child_pid=$!
    wait "$timer_child_pid" 2>/dev/null || exit 0
    timer_child_pid=""
    if kill -0 "$command_pid" 2>/dev/null; then
      : > "$marker"
      kill -TERM "$command_pid" 2>/dev/null || true
      /bin/sleep 2 &
      timer_child_pid=$!
      wait "$timer_child_pid" 2>/dev/null || exit 0
      timer_child_pid=""
      kill -KILL "$command_pid" 2>/dev/null || true
    fi
  ) </dev/null >/dev/null 2>&1 &
  timer_pid=$!
  wait "$command_pid"
  command_status=$?
  kill "$timer_pid" 2>/dev/null || true
  wait "$timer_pid" 2>/dev/null || true
  if [ -e "$marker" ]; then
    rm -f "$marker"
    return 124
  fi
  rm -f "$marker"
  return "$command_status"
}

docker_colima() {
  run_bounded "$EXTERNAL_COMMAND_TIMEOUT_SECONDS" docker --context colima "$@"
}

dns_probe_timeout() {
  # Two silent local stages can consume two seconds before encrypted fallback.
  # Match the five-second outage proof only at the canonical root front door.
  if [ "$1" = "$FRONTDOOR_ADDRESS" ] && [ "$2" = "$FRONTDOOR_PORT" ]; then
    printf '5\n'
  else
    printf '2\n'
  fi
}

dns_a_answer() {
  local server="$1"
  local port="$2"
  local transport="$3"
  local output query_timeout
  local -a transport_args

  transport_args=()
  [ "$transport" = "tcp" ] && transport_args=(+tcp)
  query_timeout="$(dns_probe_timeout "$server" "$port")"
  output="$(dig "${transport_args[@]}" +time="$query_timeout" +tries=1 +short @"$server" -p "$port" example.com A 2>/dev/null || true)"
  printf '%s\n' "$output" | grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}$'
}

dns_uncached_probe() {
  local server="$1"
  local port="$2"
  local transport probe_name output query_timeout
  local -a transport_args

  query_timeout="$(dns_probe_timeout "$server" "$port")"
  for transport in udp tcp; do
    transport_args=()
    [ "$transport" = "tcp" ] && transport_args=(+tcp)
    probe_name="nlx-$$-$(date +%s)-${transport}.example.com"
    output="$(
      dig "${transport_args[@]}" +time="$query_timeout" +tries=1 +noall +comments \
        @"$server" -p "$port" "$probe_name" A 2>/dev/null
    )" || return 1
    printf '%s\n' "$output" |
      grep -Eq 'status: (NOERROR|NXDOMAIN),' || return 1
  done
}

agent_loaded() {
  launchctl print "gui/$(id -u)/$1" >/dev/null 2>&1
}

plist_has_label() {
  local plist="$1"
  local expected_label="$2"
  local actual_label

  [ -f "$plist" ] && [ ! -L "$plist" ] || return 1
  plutil -lint "$plist" >/dev/null 2>&1 || return 1
  actual_label="$(plutil -extract Label raw -o - "$plist" 2>/dev/null || true)"
  [ "$actual_label" = "$expected_label" ]
}

plist_arg_equals() {
  local plist="$1"
  local index="$2"
  local expected="$3"
  local actual

  actual="$(plutil -extract "ProgramArguments.${index}" raw -o - "$plist" 2>/dev/null || true)"
  [ "$actual" = "$expected" ]
}

plist_arg_absent() {
  local plist="$1"
  local index="$2"

  ! plutil -extract "ProgramArguments.${index}" raw -o - "$plist" >/dev/null 2>&1
}

plist_key_count_equals() {
  local plist="$1"
  local expected="$2"

  [ "$(grep -Fc '<key>' "$plist" 2>/dev/null || true)" = "$expected" ]
}

user_owned_exact_mode() {
  local candidate="$1"
  local expected_mode="$2"
  local owner mode

  [ -f "$candidate" ] && [ ! -L "$candidate" ] || return 1
  owner="$(stat -f %Su "$candidate" 2>/dev/null || true)"
  mode="$(stat -f %Lp "$candidate" 2>/dev/null || true)"
  [ "$owner" = "$(id -un)" ] && [ "$mode" = "$expected_mode" ]
}

root_owned_not_writable_by_others() {
  local candidate="$1"
  local owner mode

  [ -f "$candidate" ] && [ ! -L "$candidate" ] || return 1
  owner="$(stat -f %Su "$candidate" 2>/dev/null || true)"
  mode="$(stat -f %Lp "$candidate" 2>/dev/null || true)"
  [ "$owner" = "root" ] && [[ "$mode" =~ ^[0-7][0145][0145]$ ]]
}

root_owned_exact_mode() {
  local candidate="$1"
  local expected_mode="$2"
  local owner group mode

  [ -e "$candidate" ] && [ ! -L "$candidate" ] || return 1
  owner="$(stat -f %Su "$candidate" 2>/dev/null || true)"
  group="$(stat -f %Sg "$candidate" 2>/dev/null || true)"
  mode="$(stat -f %Lp "$candidate" 2>/dev/null || true)"
  [ "$owner" = "root" ] && [ "$group" = "wheel" ] &&
    [ "$mode" = "$expected_mode" ]
}

sha256_is_exact() {
  local candidate="$1"
  local expected="$2"
  local actual

  actual="$(shasum -a 256 "$candidate" 2>/dev/null | awk '{print $1}')"
  [ "$actual" = "$expected" ]
}

homebrew_binary_is_exact() {
  local candidate="$1"
  local expected_target="$2"
  local expected_sha256="$3"
  local current_user link_owner link_type resolved
  local target_owner target_mode target_type

  [ -L "$candidate" ] || return 1
  current_user="$(id -un)"
  link_owner="$(stat -f %Su "$candidate" 2>/dev/null || true)"
  link_type="$(stat -f %HT "$candidate" 2>/dev/null || true)"
  case "$link_owner" in
    "$current_user"|root) ;;
    *) return 1 ;;
  esac
  [ "$link_type" = "Symbolic Link" ] || return 1

  resolved="$(/bin/realpath "$candidate" 2>/dev/null || true)"
  [ "$resolved" = "$expected_target" ] || return 1
  [ "$(/bin/realpath "$expected_target" 2>/dev/null || true)" = "$expected_target" ] ||
    return 1
  [ -f "$resolved" ] && [ ! -L "$resolved" ] && [ -x "$resolved" ] || return 1
  target_owner="$(stat -f %Su "$resolved" 2>/dev/null || true)"
  target_mode="$(stat -f %Lp "$resolved" 2>/dev/null || true)"
  target_type="$(stat -f %HT "$resolved" 2>/dev/null || true)"
  case "$target_owner" in
    "$current_user"|root) ;;
    *) return 1 ;;
  esac
  case "$target_mode" in
    [0-7][0145][0145]) ;;
    *) return 1 ;;
  esac
  [ "$target_type" = "Regular File" ] &&
    sha256_is_exact "$resolved" "$expected_sha256"
}

system_daemon_state() {
  launchctl print "system/$1" 2>/dev/null
}

system_daemon_command_equals() {
  local label="$1"
  local expected="$2"
  local launch_state pid command

  launch_state="$(system_daemon_state "$label")" || return 1
  pid="$(printf '%s\n' "$launch_state" | awk '/^[[:space:]]*pid = [0-9]+/ {print $3; exit}')"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  command="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  [ "$command" = "$expected" ]
}

test_frontdoor_config() {
  local actual expected

  root_owned_exact_mode "$FRONTDOOR_CONFIG" "644" || return 1
  sha256_is_exact "$FRONTDOOR_CONFIG" "$FRONTDOOR_CONFIG_SHA256" || return 1
  actual="$(sed 's/[[:space:]]*#.*$//' "$FRONTDOOR_CONFIG" | awk 'NF {$1=$1; print}')"
  expected=".:53 {
bind 127.0.0.2
errors
forward . 127.0.0.1:15053 127.0.0.1:5053 tls://1.1.1.1 tls://1.0.0.1 {
tls_servername cloudflare-dns.com
policy sequential
force_tcp
max_fails 1
health_check 1s
failfast_all_unhealthy_upstreams
max_connect_attempts 4
read_timeout 1s
expire 10s
next SERVFAIL REFUSED
}
forward . 127.0.0.1:5053 tls://1.1.1.1 tls://1.0.0.1 {
tls_servername cloudflare-dns.com
policy sequential
force_tcp
max_fails 1
health_check 1s
failfast_all_unhealthy_upstreams
max_connect_attempts 3
read_timeout 1s
expire 10s
next SERVFAIL REFUSED
}
forward . tls://1.1.1.1 tls://1.0.0.1 {
tls_servername cloudflare-dns.com
policy sequential
force_tcp
max_fails 1
health_check 1s
failfast_all_unhealthy_upstreams
max_connect_attempts 2
read_timeout 1s
expire 10s
}
}"
  [ "$actual" = "$expected" ]
}

test_loopback_alias_identity() {
  local launch_state loaded_path loaded_program loaded_arguments

  root_owned_exact_mode "$LOOPBACK_ALIAS_PLIST" "644" || return 1
  plist_has_label "$LOOPBACK_ALIAS_PLIST" "$LOOPBACK_ALIAS_LABEL" || return 1
  plist_arg_equals "$LOOPBACK_ALIAS_PLIST" "0" "/bin/sh" || return 1
  plist_arg_equals "$LOOPBACK_ALIAS_PLIST" "1" "-c" || return 1
  plist_arg_equals "$LOOPBACK_ALIAS_PLIST" "2" \
    '/sbin/ifconfig lo0 | /usr/bin/grep -q "inet 127.0.0.2 " || /sbin/ifconfig lo0 alias 127.0.0.2 up' || return 1
  plist_arg_absent "$LOOPBACK_ALIAS_PLIST" "3" || return 1
  launch_state="$(system_daemon_state "$LOOPBACK_ALIAS_LABEL")" || return 1
  loaded_path="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*path = //p' | head -n 1)"
  loaded_program="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*program = //p' | head -n 1)"
  loaded_arguments="$(
    printf '%s\n' "$launch_state" |
      awk '
        /^[[:space:]]*arguments = \{$/ { active = 1; next }
        active && /^[[:space:]]*\}$/ { exit }
        active { sub(/^[[:space:]]*/, ""); if (length) print }
      '
  )"
  [ "$loaded_path" = "$LOOPBACK_ALIAS_PLIST" ] &&
    [ "$loaded_program" = "/bin/sh" ] &&
    [ "$loaded_arguments" = "/bin/sh
-c
/sbin/ifconfig lo0 | /usr/bin/grep -q \"inet 127.0.0.2 \" || /sbin/ifconfig lo0 alias 127.0.0.2 up" ] &&
    printf '%s\n' "$launch_state" | grep -Eq '^[[:space:]]*(state = running|last exit code = 0)$' &&
    /sbin/ifconfig lo0 | grep -Eq '^[[:space:]]*inet 127\.0\.0\.2[[:space:]]'
}

test_frontdoor_static_identity() {
  root_owned_exact_mode "$FRONTDOOR_ROOT" "755" &&
    root_owned_exact_mode "$FRONTDOOR_BIN" "555" &&
    sha256_is_exact "$FRONTDOOR_BIN" "$FRONTDOOR_BIN_SHA256" &&
    root_owned_exact_mode "$FRONTDOOR_PLIST" "644" &&
    plist_has_label "$FRONTDOOR_PLIST" "$FRONTDOOR_LABEL" &&
    plist_arg_equals "$FRONTDOOR_PLIST" "0" "$FRONTDOOR_BIN" &&
    plist_arg_equals "$FRONTDOOR_PLIST" "1" "-conf" &&
    plist_arg_equals "$FRONTDOOR_PLIST" "2" "$FRONTDOOR_CONFIG" &&
    plist_arg_absent "$FRONTDOOR_PLIST" "3" &&
    [ "$(plutil -extract RunAtLoad raw -o - "$FRONTDOOR_PLIST" 2>/dev/null || true)" = "true" ] &&
    [ "$(plutil -extract KeepAlive raw -o - "$FRONTDOOR_PLIST" 2>/dev/null || true)" = "true" ] &&
    [ "$(plutil -extract StandardOutPath raw -o - "$FRONTDOOR_PLIST" 2>/dev/null || true)" = "$FRONTDOOR_LOG" ] &&
    [ "$(plutil -extract StandardErrorPath raw -o - "$FRONTDOOR_PLIST" 2>/dev/null || true)" = "$FRONTDOOR_LOG" ] &&
    test_frontdoor_config &&
    test_loopback_alias_identity
}

test_frontdoor_process_identity() {
  system_daemon_command_equals "$FRONTDOOR_LABEL" \
    "$FRONTDOOR_BIN -conf $FRONTDOOR_CONFIG"
}

test_frontdoor_runtime() {
  dns_a_answer "$FRONTDOOR_ADDRESS" "$FRONTDOOR_PORT" "udp" &&
    dns_a_answer "$FRONTDOOR_ADDRESS" "$FRONTDOOR_PORT" "tcp" &&
    dns_uncached_probe "$FRONTDOOR_ADDRESS" "$FRONTDOOR_PORT"
}

test_frontdoor_identity() {
  test_frontdoor_static_identity && test_frontdoor_process_identity
}

agent_command_equals() {
  local label="$1"
  local expected="$2"
  local pid command

  pid="$(launchctl print "gui/$(id -u)/${label}" 2>/dev/null | awk '/^[[:space:]]*pid = [0-9]+/ {print $3; exit}')"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  command="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  [ "$command" = "$expected" ]
}

kickstart_agent() {
  local label="$1"
  local plist="$2"
  local note_prefix="$3"
  local uid

  uid="$(id -u)"
  if ! plist_has_label "$plist" "$label"; then
    notes+=("${note_prefix}_plist_invalid")
    return 1
  fi
  if agent_loaded "$label"; then
    if launchctl kickstart -k "gui/${uid}/${label}" >/dev/null 2>&1; then
      notes+=("${note_prefix}_kickstarted")
      return 0
    fi
    notes+=("${note_prefix}_kickstart_failed")
    return 1
  fi
  if launchctl bootstrap "gui/${uid}" "$plist" >/dev/null 2>&1; then
    notes+=("${note_prefix}_bootstrapped")
    return 0
  fi
  notes+=("${note_prefix}_bootstrap_failed")
  return 1
}

normalize_managed_config() {
  sed \
    -e 's/[[:space:]]*#.*$//' \
    -e 's/^[[:space:]]*//' \
    -e 's/[[:space:]]*$//' "$1" |
    awk 'NF'
}

test_dnscrypt_config() {
  local actual expected

  user_owned_exact_mode "$DNSCRYPT_CONFIG" "600" || return 1
  actual="$(normalize_managed_config "$DNSCRYPT_CONFIG")"
  expected="server_names = ['cloudflare-doh-1', 'cloudflare-doh-2']
listen_addresses = [\"127.0.0.1:5053\"]
max_clients = 250
ipv4_servers = true
ipv6_servers = false
dnscrypt_servers = false
doh_servers = true
odoh_servers = false
require_dnssec = false
require_nolog = true
require_nofilter = true
disabled_server_names = []
force_tcp = false
http3 = false
timeout = 5000
keepalive = 30
lb_strategy = 'p2'
log_level = 2
log_file = \"${DNSCRYPT_LOG}\"
log_file_latest = true
log_files_max_size = 1
log_files_max_age = 7
log_files_max_backups = 1
cert_refresh_delay = 240
ignore_system_dns = true
netprobe_timeout = 10
netprobe_address = '1.1.1.1:443'
block_ipv6 = false
cache = true
cache_size = 4096
cache_min_ttl = 2400
cache_max_ttl = 86400
cache_neg_min_ttl = 60
cache_neg_max_ttl = 600
[query_log]
file = ''
format = 'tsv'
[nx_log]
file = ''
format = 'tsv'
[sources]
[static]
[static.'cloudflare-doh-1']
stamp = 'sdns://AgcAAAAAAAAABzEuMC4wLjEAEmRucy5jbG91ZGZsYXJlLmNvbQovZG5zLXF1ZXJ5'
[static.'cloudflare-doh-2']
stamp = 'sdns://AgcAAAAAAAAADjEwNC4xNi4xMzIuMjI5ABJkbnMuY2xvdWRmbGFyZS5jb20KL2Rucy1xdWVyeQ'"
  [ "$actual" = "$expected" ]
}

test_dnscrypt_static_identity() {
  homebrew_binary_is_exact \
    "$DNSCRYPT_BIN" "$DNSCRYPT_BIN_REAL" "$DNSCRYPT_BIN_SHA256" &&
    [ "$("$DNSCRYPT_BIN" -version 2>/dev/null | head -n 1)" = "$DNSCRYPT_VERSION" ] &&
    user_owned_exact_mode "$DNSCRYPT_PLIST" "644" &&
    plist_has_label "$DNSCRYPT_PLIST" "$DNSCRYPT_LABEL" &&
    plist_key_count_equals "$DNSCRYPT_PLIST" "6" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "0" "$DNSCRYPT_BIN" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "1" "-config" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "2" "$DNSCRYPT_CONFIG" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "3" "-logfile-truncate" &&
    plist_arg_absent "$DNSCRYPT_PLIST" "4" &&
    [ "$(plutil -extract RunAtLoad raw -o - "$DNSCRYPT_PLIST" 2>/dev/null || true)" = "true" ] &&
    [ "$(plutil -extract KeepAlive raw -o - "$DNSCRYPT_PLIST" 2>/dev/null || true)" = "true" ] &&
    [ "$(plutil -extract StandardOutPath raw -o - "$DNSCRYPT_PLIST" 2>/dev/null || true)" = "$DNSCRYPT_AGENT_LOG" ] &&
    [ "$(plutil -extract StandardErrorPath raw -o - "$DNSCRYPT_PLIST" 2>/dev/null || true)" = "$DNSCRYPT_AGENT_LOG" ] &&
    test_dnscrypt_config
}

test_dnscrypt_process_identity() {
  agent_loaded "$DNSCRYPT_LABEL" &&
    agent_command_equals "$DNSCRYPT_LABEL" \
      "$DNSCRYPT_BIN -config ${DNSCRYPT_CONFIG} -logfile-truncate"
}

test_dnscrypt_identity() {
  test_dnscrypt_static_identity &&
    test_dnscrypt_process_identity
}

test_dnscrypt_runtime() {
  dns_a_answer "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" "udp" &&
    dns_a_answer "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" "tcp" &&
    dns_uncached_probe "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT"
}

test_dnscrypt_https_socket() {
  local pid

  dns_a_answer "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" "udp" >/dev/null 2>&1 || return 1
  pid="$(pgrep -f "^${DNSCRYPT_BIN} -config ${DNSCRYPT_CONFIG}" | head -n 1)"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  lsof -nP -a -p "$pid" -iTCP -sTCP:ESTABLISHED 2>/dev/null |
    grep -Eq -- '->[0-9a-fA-F:.]+:443'
}

test_coredns_config() {
  local actual expected

  [ -f "$COREFILE" ] && [ ! -L "$COREFILE" ] || return 1
  actual="$(sed 's/[[:space:]]*#.*$//' "$COREFILE" | awk 'NF {$1=$1; print}')"
  expected=".:15053 {
bind 127.0.0.1
errors
forward . 192.168.64.2:53 {
policy sequential
force_tcp
max_fails 1
health_check 1s
failfast_all_unhealthy_upstreams
max_connect_attempts 1
read_timeout 1s
expire 10s
}
}"
  [ "$actual" = "$expected" ]
}

test_coredns_static_identity() {
  local version

  homebrew_binary_is_exact \
    "$COREDNS_BIN" "$COREDNS_BIN_REAL" "$COREDNS_BIN_SHA256" || return 1
  version="$("$COREDNS_BIN" -version 2>&1 | awk -F- '/^CoreDNS-/ {print $2; exit}')"
  [ "$version" = "$COREDNS_VERSION" ] &&
    plist_has_label "$COREDNS_PLIST" "$COREDNS_LABEL" &&
    plist_arg_equals "$COREDNS_PLIST" "0" "$COREDNS_BIN" &&
    plist_arg_equals "$COREDNS_PLIST" "1" "-conf" &&
    plist_arg_equals "$COREDNS_PLIST" "2" "$COREFILE" &&
    plist_arg_absent "$COREDNS_PLIST" "3" &&
    test_coredns_config
}

test_coredns_process_identity() {
  agent_loaded "$COREDNS_LABEL" &&
    agent_command_equals "$COREDNS_LABEL" "$COREDNS_BIN -conf $COREFILE"
}

test_coredns_identity() {
  test_coredns_static_identity &&
    test_coredns_process_identity
}

test_coredns_runtime() {
  dns_a_answer "$COREDNS_ADDRESS" "$COREDNS_PORT" "udp" &&
    dns_a_answer "$COREDNS_ADDRESS" "$COREDNS_PORT" "tcp"
}

test_frontdoor_local_upstreams_trusted_or_nonanswering() {
  if ! test_coredns_identity; then
    ! dns_a_answer "$COREDNS_ADDRESS" "$COREDNS_PORT" "udp" || return 1
    ! dns_a_answer "$COREDNS_ADDRESS" "$COREDNS_PORT" "tcp" || return 1
  fi
  if ! test_dnscrypt_identity; then
    ! dns_a_answer "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" "udp" || return 1
    ! dns_a_answer "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" "tcp" || return 1
  fi
  return 0
}

test_system_endpoint() {
  dns_a_answer "$EXPECTED_RESOLVER" "$SYSTEM_DNS_PORT" "udp" &&
    dns_a_answer "$EXPECTED_RESOLVER" "$SYSTEM_DNS_PORT" "tcp"
}

test_ai_https_endpoint() {
  local endpoint="$1"
  local http_status

  http_status="$(
    /usr/bin/curl \
      --disable \
      --noproxy '*' \
      --silent \
      --show-error \
      --output /dev/null \
      --connect-timeout 3 \
      --max-time 8 \
      --proto '=https' \
      --tlsv1.2 \
      --header 'Authorization:' \
      --header 'x-api-key:' \
      --write-out '%{http_code}' \
      "$endpoint" 2>/dev/null ||
      true
  )"
  case "$http_status" in
    401|403) return 0 ;;
    *) return 1 ;;
  esac
}

test_internet_ai_reachability() {
  test_ai_https_endpoint 'https://api.openai.com/v1/models' ||
    test_ai_https_endpoint 'https://api.anthropic.com/v1/models'
}

dns_query_evidence() {
  local server="$1"
  local port="$2"
  local transport="$3"
  local name="$4"
  local query_timeout
  local -a transport_args

  transport_args=()
  [ "$transport" = "tcp" ] && transport_args=(+tcp)
  query_timeout="$(dns_probe_timeout "$server" "$port")"
  dig "${transport_args[@]}" +time="$query_timeout" +tries=1 +noall +answer +comments \
    @"$server" -p "$port" "$name" A 2>/dev/null
}

dns_answer_is_exact_block() {
  local server="$1"
  local port="$2"
  local transport="$3"
  local name="$4"
  local output

  output="$(dns_query_evidence "$server" "$port" "$transport" "$name")" ||
    return 1
  printf '%s\n' "$output" | grep -Eq 'status: NOERROR,' || return 1
  printf '%s\n' "$output" |
    awk '
      $4 == "A" {
        seen = 1
        if ($5 != "0.0.0.0") unexpected = 1
      }
      END { exit !(seen && !unexpected) }
    '
}

dns_answer_has_only_public_ipv4() {
  local server="$1"
  local port="$2"
  local transport="$3"
  local name="$4"
  local output

  output="$(dns_query_evidence "$server" "$port" "$transport" "$name")" ||
    return 1
  printf '%s\n' "$output" | grep -Eq 'status: NOERROR,' || return 1
  printf '%s\n' "$output" |
    awk '
      function public_ipv4(value, octets, count) {
        count = split(value, octets, ".")
        if (count != 4) return 0
        for (i = 1; i <= 4; i++) {
          if (octets[i] !~ /^[0-9]+$/ || octets[i] < 0 || octets[i] > 255) {
            return 0
          }
        }
        if (octets[1] == 0 || octets[1] == 10 || octets[1] == 127) return 0
        if (octets[1] == 169 && octets[2] == 254) return 0
        if (octets[1] == 172 && octets[2] >= 16 && octets[2] <= 31) return 0
        if (octets[1] == 192 && octets[2] == 168) return 0
        if (octets[1] >= 224) return 0
        return 1
      }
      $4 == "A" {
        seen = 1
        if (!public_ipv4($5)) unexpected = 1
      }
      END { exit !(seen && !unexpected) }
    '
}

test_pihole_filtering() {
  dns_answer_is_exact_block "$EXPECTED_RESOLVER" "$SYSTEM_DNS_PORT" "udp" \
    "$FILTER_PROBE_DOMAIN" &&
    dns_answer_is_exact_block "$EXPECTED_RESOLVER" "$SYSTEM_DNS_PORT" "tcp" \
      "$FILTER_PROBE_DOMAIN" &&
    dns_answer_is_exact_block "$PRIMARY_ADDRESS" "$PRIMARY_PORT" "udp" \
      "$FILTER_PROBE_DOMAIN" &&
    dns_answer_is_exact_block "$PRIMARY_ADDRESS" "$PRIMARY_PORT" "tcp" \
      "$FILTER_PROBE_DOMAIN" &&
    dns_answer_has_only_public_ipv4 "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" "udp" \
      "$FILTER_PROBE_DOMAIN" &&
    dns_answer_has_only_public_ipv4 "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" "tcp" \
      "$FILTER_PROBE_DOMAIN"
}

test_pihole_password_file() {
  local owner mode

  [ -f "$PIHOLE_PASSWORD_FILE" ] && [ ! -L "$PIHOLE_PASSWORD_FILE" ] &&
    [ -s "$PIHOLE_PASSWORD_FILE" ] || return 1
  owner="$(stat -f %Su "$PIHOLE_PASSWORD_FILE" 2>/dev/null || true)"
  mode="$(stat -f %Lp "$PIHOLE_PASSWORD_FILE" 2>/dev/null || true)"
  [ "$owner" = "$(id -un)" ] && [ "$mode" = "600" ]
}

test_pihole_static_contract() {
  local image_ref image_id label restart_policy network_mode privileged read_only
  local cap_add cap_drop security_opt devices pid_mode ipc_mode userns_mode cgroupns_mode
  local extra_hosts dns_override dns_search dns_options links sysctls group_add
  local auto_remove publish_all_ports uts_mode runtime container_user entrypoint command
  local environment mounts port_bindings
  local expected_environment expected_mounts expected_port_bindings

  docker_colima info >/dev/null 2>&1 || return 1
  docker_colima inspect pihole >/dev/null 2>&1 || return 1

  image_ref="$(docker_colima inspect pihole --format '{{.Config.Image}}' 2>/dev/null || true)"
  image_id="$(docker_colima inspect pihole --format '{{.Image}}' 2>/dev/null || true)"
  label="$(docker_colima inspect pihole --format '{{index .Config.Labels "com.nextlevelapex.managed"}}' 2>/dev/null || true)"
  restart_policy="$(docker_colima inspect pihole --format '{{.HostConfig.RestartPolicy.Name}}' 2>/dev/null || true)"
  network_mode="$(docker_colima inspect pihole --format '{{.HostConfig.NetworkMode}}' 2>/dev/null || true)"
  privileged="$(docker_colima inspect pihole --format '{{.HostConfig.Privileged}}' 2>/dev/null || true)"
  read_only="$(docker_colima inspect pihole --format '{{.HostConfig.ReadonlyRootfs}}' 2>/dev/null || true)"
  cap_add="$(docker_colima inspect pihole --format '{{json .HostConfig.CapAdd}}' 2>/dev/null || true)"
  cap_drop="$(docker_colima inspect pihole --format '{{json .HostConfig.CapDrop}}' 2>/dev/null || true)"
  security_opt="$(docker_colima inspect pihole --format '{{json .HostConfig.SecurityOpt}}' 2>/dev/null || true)"
  devices="$(docker_colima inspect pihole --format '{{json .HostConfig.Devices}}' 2>/dev/null || true)"
  pid_mode="$(docker_colima inspect pihole --format '{{.HostConfig.PidMode}}' 2>/dev/null || true)"
  ipc_mode="$(docker_colima inspect pihole --format '{{.HostConfig.IpcMode}}' 2>/dev/null || true)"
  userns_mode="$(docker_colima inspect pihole --format '{{.HostConfig.UsernsMode}}' 2>/dev/null || true)"
  cgroupns_mode="$(docker_colima inspect pihole --format '{{.HostConfig.CgroupnsMode}}' 2>/dev/null || true)"
  extra_hosts="$(docker_colima inspect pihole --format '{{json .HostConfig.ExtraHosts}}' 2>/dev/null || true)"
  dns_override="$(docker_colima inspect pihole --format '{{json .HostConfig.Dns}}' 2>/dev/null || true)"
  dns_search="$(docker_colima inspect pihole --format '{{json .HostConfig.DnsSearch}}' 2>/dev/null || true)"
  dns_options="$(docker_colima inspect pihole --format '{{json .HostConfig.DnsOptions}}' 2>/dev/null || true)"
  links="$(docker_colima inspect pihole --format '{{json .HostConfig.Links}}' 2>/dev/null || true)"
  sysctls="$(docker_colima inspect pihole --format '{{json .HostConfig.Sysctls}}' 2>/dev/null || true)"
  group_add="$(docker_colima inspect pihole --format '{{json .HostConfig.GroupAdd}}' 2>/dev/null || true)"
  auto_remove="$(docker_colima inspect pihole --format '{{.HostConfig.AutoRemove}}' 2>/dev/null || true)"
  publish_all_ports="$(docker_colima inspect pihole --format '{{.HostConfig.PublishAllPorts}}' 2>/dev/null || true)"
  uts_mode="$(docker_colima inspect pihole --format '{{.HostConfig.UTSMode}}' 2>/dev/null || true)"
  runtime="$(docker_colima inspect pihole --format '{{.HostConfig.Runtime}}' 2>/dev/null || true)"
  container_user="$(docker_colima inspect pihole --format '{{.Config.User}}' 2>/dev/null || true)"
  entrypoint="$(docker_colima inspect pihole --format '{{json .Config.Entrypoint}}' 2>/dev/null || true)"
  command="$(docker_colima inspect pihole --format '{{json .Config.Cmd}}' 2>/dev/null || true)"
  environment="$(
    docker_colima inspect pihole \
      --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null |
      awk 'NF' | LC_ALL=C sort
  )"
  mounts="$(docker_colima inspect pihole --format \
    '{{range .Mounts}}{{if eq .Type "volume"}}{{printf "volume|%s|%s|%t\n" .Name .Destination .RW}}{{else}}{{printf "bind|%s|%s|%t\n" .Source .Destination .RW}}{{end}}{{end}}' \
    2>/dev/null | awk 'NF' | LC_ALL=C sort)"
  # shellcheck disable=SC2016
  port_bindings="$(docker_colima inspect pihole --format \
    '{{range $port, $bindings := .HostConfig.PortBindings}}{{range $bindings}}{{printf "%s|%s|%s\n" $port .HostIp .HostPort}}{{end}}{{end}}' \
    2>/dev/null | awk 'NF' | LC_ALL=C sort)"

  expected_environment="DNSMASQ_USER=pihole
FTLCONF_dns_listeningMode=ALL
FTLCONF_dns_upstreams=${EXPECTED_PIHOLE_UPSTREAM}
FTL_CMD=no-daemon
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
TZ=America/New_York
WEBPASSWORD_FILE=pihole_admin_password"
  expected_mounts="bind|${PIHOLE_PASSWORD_FILE}|/run/secrets/pihole_admin_password|false
volume|pihole_data|/etc/pihole|true
volume|pihole_dnsmasq_data|/etc/dnsmasq.d|true"
  expected_port_bindings="53/tcp|127.0.0.1|53053
53/tcp|${COLIMA_BRIDGE_ADDRESS}|53
53/udp|127.0.0.1|53053
53/udp|${COLIMA_BRIDGE_ADDRESS}|53
80/tcp|${COLIMA_BRIDGE_ADDRESS}|8080"

  [ "$image_ref" = "$EXPECTED_PIHOLE_IMAGE" ] &&
    [ "$image_id" = "$EXPECTED_PIHOLE_IMAGE_ID" ] &&
    [ "$label" = "$EXPECTED_PIHOLE_LABEL" ] &&
    [ "$restart_policy" = "unless-stopped" ] &&
    [ "$network_mode" = "bridge" ] &&
    [ "$privileged" = "false" ] &&
    [ "$read_only" = "false" ] &&
    [ "$cap_add" = "null" ] &&
    [ "$cap_drop" = "null" ] &&
    [ "$security_opt" = "null" ] &&
    [ "$devices" = "[]" ] &&
    [ -z "$pid_mode" ] &&
    [ "$ipc_mode" = "private" ] &&
    [ -z "$userns_mode" ] &&
    [ "$cgroupns_mode" = "private" ] &&
    [ "$extra_hosts" = '["host.docker.internal:192.168.5.2"]' ] &&
    [ "$dns_override" = "[]" ] &&
    [ "$dns_search" = "[]" ] &&
    [ "$dns_options" = "[]" ] &&
    [ "$links" = "null" ] &&
    [ "$sysctls" = "null" ] &&
    [ "$group_add" = "null" ] &&
    [ "$auto_remove" = "false" ] &&
    [ "$publish_all_ports" = "false" ] &&
    [ -z "$uts_mode" ] &&
    [ "$runtime" = "runc" ] &&
    [ -z "$container_user" ] &&
    [ "$entrypoint" = '["start.sh"]' ] &&
    [ "$command" = "null" ] &&
    [ "$environment" = "$expected_environment" ] &&
    [ "$mounts" = "$expected_mounts" ] &&
    [ "$port_bindings" = "$expected_port_bindings" ] &&
    test_pihole_password_file
}

test_pihole_identity() {
  local output

  output="$(docker_colima exec pihole dig +time=2 +tries=1 +short @127.0.0.1 -p 53 version.bind CH TXT 2>/dev/null || true)"
  printf '%s' "$output" | grep -Fq 'dnsmasq-pi-hole'
}

test_pihole_contract() {
  local health upstream

  test_pihole_static_contract || return 1
  [ -n "$(docker_colima ps --filter 'name=^/pihole$' --filter status=running -q 2>/dev/null)" ] || return 1
  health="$(docker_colima inspect pihole --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || true)"
  upstream="$(normalize_upstreams "$(docker_colima exec pihole pihole-FTL --config dns.upstreams 2>/dev/null || true)")"

  pihole_upstream="${upstream:-unknown}"
  [ "$health" = "healthy" ] &&
    [ "$upstream" = "$EXPECTED_PIHOLE_UPSTREAM" ] &&
    test_pihole_identity
}

test_system_pihole_correlation() {
  local entries

  resolver_probe_name="nlx-health-$(date +%s)-$$.example.com"
  dscacheutil -q host -a name "$resolver_probe_name" >/dev/null 2>&1 || true
  for _ in {1..5}; do
    entries="$(docker_colima exec pihole grep -aF "$resolver_probe_name" /var/log/pihole/pihole.log 2>/dev/null || true)"
    if printf '%s\n' "$entries" | grep -aFq "query[A] ${resolver_probe_name} from" &&
       printf '%s\n' "$entries" | grep -aFq "forwarded ${resolver_probe_name} to"; then
      return 0
    fi
    sleep 1
  done
  return 1
}

normalize_pf_source() {
  sed 's/[[:space:]]*#.*$//' "$1" 2>/dev/null |
    awk 'NF {$1=$1; print}'
}

test_pf_config_attachments() {
  awk -v anchor_name="$PF_ANCHOR" -v anchor_file="$PF_ANCHOR_FILE" '
    {
      line = $0
      sub(/[[:space:]]*#.*/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      gsub(/[[:space:]]+/, " ", line)
      if (!length(line)) next

      expected_filter = "anchor \"" anchor_name "\""
      expected_load = "load anchor \"" anchor_name "\" from \"" anchor_file "\""
      expected_rdr = "rdr-anchor \"" anchor_name "\""
      if (line == expected_rdr) {
        n_rdr++
        nlx_rdr_line = NR
      }
      if (line == expected_filter) {
        n_filter++
        nlx_filter_line = NR
      }
      if (line == expected_load) n_load++
      if (index(line, anchor_name)) n_nlx_reference_lines++
      if (line == "rdr-anchor \"com.apple/*\"") {
        n_apple_rdr++
        if (!apple_rdr_line) apple_rdr_line = NR
      }
      if (line == "anchor \"com.apple/*\"") {
        n_apple_filter++
        if (!apple_filter_line) apple_filter_line = NR
      }
    }
    END {
      valid = n_rdr <= 1 &&
        n_filter == 1 &&
        n_load == 1 &&
        n_nlx_reference_lines == 2 + n_rdr &&
        n_apple_rdr == 1 &&
        n_apple_filter == 1 &&
        (!n_rdr || nlx_rdr_line < apple_rdr_line) &&
        nlx_filter_line < apple_filter_line
      exit !valid
    }
  ' "$PF_CONFIG"
}

test_pf_source_exact() {
  local actual expected

  [ -r "$PF_ANCHOR_FILE" ] &&
    root_owned_not_writable_by_others "$PF_ANCHOR_FILE" &&
    sha256_is_exact "$PF_ANCHOR_FILE" "$PF_ANCHOR_SHA256" &&
    root_owned_not_writable_by_others "$PF_CONFIG" || return 1
  actual="$(normalize_pf_source "$PF_ANCHOR_FILE")"
  expected="pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.2 port 53 no state
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 15053 no state
pass quick on lo0 inet proto { tcp udp } from any to 127.0.0.1 port 5053 no state
pass out quick on bridge100 inet proto { tcp udp } from any to 192.168.64.2 port 53 no state
block return out quick on ! lo0 inet proto { tcp udp } from any to any port 53
block return out quick on ! lo0 inet6 proto { tcp udp } from any to any port 53"
  [ "$actual" = "$expected" ] && test_pf_config_attachments
}

test_pf_guard() {
  local launch_state loaded_path loaded_program loaded_arguments loaded_interval
  local loaded_stdout loaded_stderr

  PF_GUARD_REASON="missing"
  launch_state="$(launchctl print "system/${PF_GUARD_LABEL}" 2>/dev/null)" || return 1
  PF_GUARD_REASON="configuration-mismatch"
  loaded_path="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*path = //p' | head -n 1)"
  loaded_program="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*program = //p' | head -n 1)"
  loaded_arguments="$(
    printf '%s\n' "$launch_state" |
      awk '
        /^[[:space:]]*arguments = \{$/ { active = 1; next }
        active && /^[[:space:]]*\}$/ { exit }
        active {
          sub(/^[[:space:]]*/, "")
          if (length) print
        }
      '
  )"
  loaded_interval="$(
    printf '%s\n' "$launch_state" |
      sed -n 's/^[[:space:]]*run interval = \([0-9][0-9]*\) seconds$/\1/p' |
      head -n 1
  )"
  loaded_stdout="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*stdout path = //p' | head -n 1)"
  loaded_stderr="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*stderr path = //p' | head -n 1)"
  [ -x "$PF_GUARD_SCRIPT" ] &&
    root_owned_not_writable_by_others "$PF_GUARD_SCRIPT" &&
    sha256_is_exact "$PF_GUARD_SCRIPT" "$PF_GUARD_SCRIPT_SHA256" &&
    root_owned_not_writable_by_others "$PF_GUARD_PLIST" &&
    sha256_is_exact "$PF_GUARD_PLIST" "$PF_GUARD_PLIST_SHA256" &&
    plist_has_label "$PF_GUARD_PLIST" "$PF_GUARD_LABEL" &&
    plist_arg_equals "$PF_GUARD_PLIST" "0" "$PF_GUARD_SCRIPT" &&
    plist_arg_absent "$PF_GUARD_PLIST" "1" &&
    [ "$(plutil -extract StartInterval raw -o - "$PF_GUARD_PLIST" 2>/dev/null || true)" = "300" ] &&
    [ "$(plutil -extract RunAtLoad raw -o - "$PF_GUARD_PLIST" 2>/dev/null || true)" = "true" ] &&
    [ "$(plutil -extract ProcessType raw -o - "$PF_GUARD_PLIST" 2>/dev/null || true)" = "Background" ] &&
    [ "$(plutil -extract StandardOutPath raw -o - "$PF_GUARD_PLIST" 2>/dev/null || true)" = "$PF_GUARD_LOG" ] &&
    [ "$(plutil -extract StandardErrorPath raw -o - "$PF_GUARD_PLIST" 2>/dev/null || true)" = "$PF_GUARD_LOG" ] &&
    [ "$loaded_path" = "$PF_GUARD_PLIST" ] &&
    [ "$loaded_program" = "$PF_GUARD_SCRIPT" ] &&
    [ "$loaded_arguments" = "$PF_GUARD_SCRIPT" ] &&
    [ "$loaded_interval" = "300" ] &&
    [ "$loaded_stdout" = "$PF_GUARD_LOG" ] &&
    [ "$loaded_stderr" = "$PF_GUARD_LOG" ] || return 1
  PF_GUARD_REASON="loaded-but-failing"
  printf '%s\n' "$launch_state" | grep -Eq '^[[:space:]]*last exit code = 0$' || return 1
  PF_GUARD_REASON="ok"
  return 0
}

test_pf_enable_token_reference() {
  local token references

  [ -f "$PF_ENABLE_TOKEN_FILE" ] && [ ! -L "$PF_ENABLE_TOKEN_FILE" ] &&
    root_owned_exact_mode "$PF_ENABLE_TOKEN_FILE" "600" || return 1
  token="$(sudo -n /bin/cat "$PF_ENABLE_TOKEN_FILE" 2>/dev/null)" || return 1
  [[ "$token" =~ ^[0-9]+$ ]] || return 1
  references="$(sudo -n /sbin/pfctl -s References 2>/dev/null)" || return 1
  printf '%s\n' "$references" |
    awk -v wanted="$token" '
      /^[[:space:]]*[0-9]+[[:space:]]/ {
        for (field = 2; field <= NF; field++) {
          if ($field == wanted) found = 1
        }
      }
      END { exit !found }
    '
}

test_pf_enable_owner() {
  local launch_state loaded_path loaded_program loaded_arguments loaded_interval
  local loaded_stdout loaded_stderr

  launch_state="$(system_daemon_state "$PF_ENABLE_LABEL")" || return 1
  loaded_path="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*path = //p' | head -n 1)"
  loaded_program="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*program = //p' | head -n 1)"
  loaded_arguments="$(
    printf '%s\n' "$launch_state" |
      awk '
        /^[[:space:]]*arguments = \{$/ { active = 1; next }
        active && /^[[:space:]]*\}$/ { exit }
        active { sub(/^[[:space:]]*/, ""); if (length) print }
      '
  )"
  loaded_interval="$(
    printf '%s\n' "$launch_state" |
      sed -n 's/^[[:space:]]*run interval = \([0-9][0-9]*\) seconds$/\1/p' |
      head -n 1
  )"
  loaded_stdout="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*stdout path = //p' | head -n 1)"
  loaded_stderr="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*stderr path = //p' | head -n 1)"
  [ -x "$PF_ENABLE_SCRIPT" ] &&
    root_owned_exact_mode "$PF_ENABLE_SCRIPT" "755" &&
    sha256_is_exact "$PF_ENABLE_SCRIPT" "$PF_ENABLE_SCRIPT_SHA256" &&
    root_owned_exact_mode "$PF_ENABLE_PLIST" "644" &&
    sha256_is_exact "$PF_ENABLE_PLIST" "$PF_ENABLE_PLIST_SHA256" &&
    plist_has_label "$PF_ENABLE_PLIST" "$PF_ENABLE_LABEL" &&
    plist_arg_equals "$PF_ENABLE_PLIST" "0" "$PF_ENABLE_SCRIPT" &&
    plist_arg_absent "$PF_ENABLE_PLIST" "1" &&
    [ "$(plutil -extract StartInterval raw -o - "$PF_ENABLE_PLIST" 2>/dev/null || true)" = "300" ] &&
    [ "$(plutil -extract RunAtLoad raw -o - "$PF_ENABLE_PLIST" 2>/dev/null || true)" = "true" ] &&
    [ "$(plutil -extract ProcessType raw -o - "$PF_ENABLE_PLIST" 2>/dev/null || true)" = "Background" ] &&
    [ "$(plutil -extract StandardOutPath raw -o - "$PF_ENABLE_PLIST" 2>/dev/null || true)" = "$PF_ENABLE_LOG" ] &&
    [ "$(plutil -extract StandardErrorPath raw -o - "$PF_ENABLE_PLIST" 2>/dev/null || true)" = "$PF_ENABLE_LOG" ] &&
    [ "$loaded_path" = "$PF_ENABLE_PLIST" ] &&
    [ "$loaded_program" = "$PF_ENABLE_SCRIPT" ] &&
    [ "$loaded_arguments" = "$PF_ENABLE_SCRIPT" ] &&
    [ "$loaded_interval" = "300" ] &&
    [ "$loaded_stdout" = "$PF_ENABLE_LOG" ] &&
    [ "$loaded_stderr" = "$PF_ENABLE_LOG" ] &&
    { printf '%s\n' "$launch_state" | grep -Eq '^[[:space:]]*state = running$' ||
      printf '%s\n' "$launch_state" | grep -Eq '^[[:space:]]*last exit code = 0$'; } &&
    test_pf_enable_token_reference
}

test_pf_live_main_attachment_order() {
  local kind="$1"

  awk -v kind="$kind" -v anchor_name="$PF_ANCHOR" '
    BEGIN {
      prefix = (kind == "rdr" ? "rdr-anchor" : "anchor")
      custom = prefix " \"" anchor_name "\""
      apple = prefix " \"com.apple/*\""
    }
    {
      line = $0
      sub(/^[[:space:]]+/, "", line)
      sub(/[[:space:]]+$/, "", line)
    }
    index(line, anchor_name) {
      custom_reference_count++
    }
    line == custom || line == custom " all" {
      custom_count++
      if (!custom_line) custom_line = NR
    }
    line == apple || line == apple " all" {
      apple_count++
      if (!apple_line) apple_line = NR
    }
    END {
      valid = custom_count == 1 &&
        custom_reference_count == 1 &&
        apple_count >= 1 &&
        custom_line < apple_line
      exit !valid
    }
  '
}

# PF's "memory" counter covers allocation failures, including packet metadata
# and state storage. A rise does not identify the affected flow or prove state
# table exhaustion. Key the baseline to boot time and accept counter resets.
PF_MEMORY_STATE_FILE="$LOG_DIR/pf-memory-drops.state"
pf_memory_drops_delta=0
check_pf_memory_drops() {
  local info current boot stored_boot stored_count
  info="$(sudo -n /sbin/pfctl -s info 2>/dev/null)" || return 0
  current="$(printf '%s\n' "$info" | awk '$1 == "memory" {print $2; exit}')"
  case "$current" in ""|*[!0-9]*) return 0 ;; esac
  boot="$(sysctl -n kern.boottime 2>/dev/null | sed -n 's/^{ sec = \([0-9][0-9]*\),.*/\1/p')"
  stored_boot=""
  stored_count=""
  if [ -r "$PF_MEMORY_STATE_FILE" ]; then
    stored_boot="$(sed -n 's/^boot=//p' "$PF_MEMORY_STATE_FILE" | head -n 1)"
    stored_count="$(sed -n 's/^memory=//p' "$PF_MEMORY_STATE_FILE" | head -n 1)"
  fi
  if [ -n "$stored_count" ] && [ "$stored_boot" = "$boot" ] &&
     [ "$current" -gt "$stored_count" ]; then
    pf_memory_drops_delta=$((current - stored_count))
  fi
  printf 'boot=%s\nmemory=%s\n' "$boot" "$current" > "$PF_MEMORY_STATE_FILE.$$" &&
    mv -f "$PF_MEMORY_STATE_FILE.$$" "$PF_MEMORY_STATE_FILE"
  return 0
}

# The global UDP full-socket-buffer counter cannot name the socket or time of
# individual drops. Capture concurrent activity as diagnostic candidates only;
# traffic volume does not establish which socket dropped packets. Separate rate
# limit; does not alter dns_mode.
UDP_SOCKBUF_STATE_FILE="$LOG_DIR/udp-sockbuf-drops.state"
UDP_SOCKBUF_CAPTURE_DIR="$LOG_DIR/udp-sockbuf-captures"
UDP_SOCKBUF_ALERT_THRESHOLD="${UDP_SOCKBUF_ALERT_THRESHOLD:-100}"
UDP_SOCKBUF_CAPTURE_KEEP=40
udp_sockbuf_drops_delta=0
udp_sockbuf_capture_file=""
capture_udp_sockbuf_activity() {
  local stamp out
  mkdir -p "$UDP_SOCKBUF_CAPTURE_DIR" 2>/dev/null || return 0
  stamp="$(date +%Y%m%d-%H%M%S)"
  out="$UDP_SOCKBUF_CAPTURE_DIR/capture-$stamp.txt"
  {
    printf '# UDP socket-buffer drop capture %s (delta=%s since last check)\n' \
      "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$udp_sockbuf_drops_delta"
    printf '# Concurrent activity only; this capture does not attribute dropped packets to a socket.\n'
    printf '\n## netstat -s -p udp\n'
    /usr/sbin/netstat -s -p udp 2>&1
    printf '\n## nettop per-process UDP byte deltas over 2s (-d); busiest receivers first\n'
    /usr/bin/nettop -m udp -d -L 3 -s 1 -n -x -J bytes_in,bytes_out,rcvsize 2>&1 |
      awk -F, 'BEGIN{s=0} /^time,|^,/ {s++; next} s==3 && $1 !~ /^(udp|tcp)[46]? / && $2 ~ /^[0-9]+$/ {print $2 "," $0}' |
      sort -t, -k1,1nr | cut -d, -f2- | head -n 40
    printf '\n## nettop per-socket UDP snapshot (cumulative)\n'
    /usr/bin/nettop -m udp -L 1 -n -x -J bytes_in,bytes_out,rcvsize 2>&1 | head -n 400
    printf '\n## lsof UDP sockets visible to this user\n'
    /usr/sbin/lsof -nP -iUDP 2>&1 | head -n 400
    printf '\n## top CPU processes\n'
    /bin/ps -Ao pid,pcpu,rss,comm -r 2>&1 | head -n 25
  } > "$out.$$" 2>&1 || true
  # pipefail + head can make the block "fail" (SIGPIPE); keep the capture anyway.
  [ -s "$out.$$" ] && mv -f "$out.$$" "$out" && udp_sockbuf_capture_file="$out"
  rm -f "$out.$$"
  # Bounded retention (find avoids zsh nomatch errors on an empty glob).
  /usr/bin/find "$UDP_SOCKBUF_CAPTURE_DIR" -maxdepth 1 -name 'capture-*.txt' -type f 2>/dev/null |
    sort -r | tail -n +$((UDP_SOCKBUF_CAPTURE_KEEP + 1)) | while IFS= read -r old; do rm -f "$old"; done || true
  return 0
}
check_udp_sockbuf_drops() {
  local current boot stored_boot stored_count stored_alert now
  current="$(/usr/sbin/netstat -s -p udp 2>/dev/null |
    awk '/dropped due to full socket buffers/ {print $1; exit}')"
  case "$current" in ""|*[!0-9]*) return 0 ;; esac
  boot="$(sysctl -n kern.boottime 2>/dev/null | sed -n 's/^{ sec = \([0-9][0-9]*\),.*/\1/p')"
  now="$(date +%s)"
  stored_boot=""; stored_count=""; stored_alert=0
  if [ -r "$UDP_SOCKBUF_STATE_FILE" ]; then
    stored_boot="$(sed -n 's/^boot=//p' "$UDP_SOCKBUF_STATE_FILE" | head -n 1)"
    stored_count="$(sed -n 's/^dropped=//p' "$UDP_SOCKBUF_STATE_FILE" | head -n 1)"
    stored_alert="$(sed -n 's/^last_alert=//p' "$UDP_SOCKBUF_STATE_FILE" | head -n 1)"
  fi
  case "$stored_alert" in ""|*[!0-9]*) stored_alert=0 ;; esac
  if [ -n "$stored_count" ] && [ "$stored_boot" = "$boot" ] &&
     [ "$current" -gt "$stored_count" ]; then
    udp_sockbuf_drops_delta=$((current - stored_count))
  fi
  if [ "$udp_sockbuf_drops_delta" -ge "$UDP_SOCKBUF_ALERT_THRESHOLD" ]; then
    capture_udp_sockbuf_activity
    if [ $((now - stored_alert)) -ge "$ALERT_INTERVAL_SECONDS" ]; then
      if send_notification "UDP packets being dropped" \
        "${udp_sockbuf_drops_delta} UDP datagrams dropped for full socket buffers since the last check. Capture: ${udp_sockbuf_capture_file:-unavailable}"; then
        stored_alert="$now"
        notes+=("notification_sent_udp_sockbuf")
      fi
    fi
  fi
  printf 'boot=%s\ndropped=%s\nlast_alert=%s\n' "$boot" "$current" "$stored_alert" \
    > "$UDP_SOCKBUF_STATE_FILE.$$" && mv -f "$UDP_SOCKBUF_STATE_FILE.$$" "$UDP_SOCKBUF_STATE_FILE"
  return 0
}

test_pf_live_privileged() {
  local info nat_rules filter_rules
  local desired_rules expected_nat_rules expected_filter_rules
  local main_nat_rules main_filter_rules

  info="$(sudo -n /sbin/pfctl -s info 2>/dev/null)" || return 2
  main_nat_rules="$(sudo -n /sbin/pfctl -sn 2>/dev/null)" || return 2
  main_filter_rules="$(sudo -n /sbin/pfctl -sr 2>/dev/null)" || return 2
  nat_rules="$(sudo -n /sbin/pfctl -a "$PF_ANCHOR" -sn 2>/dev/null)" || return 2
  filter_rules="$(sudo -n /sbin/pfctl -a "$PF_ANCHOR" -sr 2>/dev/null)" || return 2
  printf '%s\n' "$info" | grep -Eq '^Status:[[:space:]]+Enabled' || return 1
  if printf '%s\n' "$main_nat_rules" | grep -Fq "$PF_ANCHOR"; then
    printf '%s\n' "$main_nat_rules" |
      test_pf_live_main_attachment_order "rdr" || return 1
  fi
  printf '%s\n' "$main_filter_rules" |
    test_pf_live_main_attachment_order "filter" || return 1
  desired_rules="$(/sbin/pfctl -vnf "$PF_ANCHOR_FILE" 2>/dev/null)" || return 1
  expected_nat_rules="$(
    printf '%s\n' "$desired_rules" |
      awk '/^rdr /'
  )"
  expected_filter_rules="$(
    printf '%s\n' "$desired_rules" |
      awk '/^(pass|block) /'
  )"
  [ "$nat_rules" = "$expected_nat_rules" ] &&
    [ "$filter_rules" = "$expected_filter_rules" ] || return 1
  pf_live_mode="frontdoor-static"
}

probe_dns_transport_blocked() {
  local target="$1"
  local transport="$2"
  local output probe_rc start_epoch end_epoch elapsed
  local -a transport_args

  transport_args=()
  [ "$transport" = "tcp" ] && transport_args=(+tcp)
  start_epoch="$(date +%s)"
  output="$(dig "${transport_args[@]}" +time=1 +tries=1 @"$target" -p 53 "nlx-pf-proof-$$.invalid" A 2>&1)"
  probe_rc=$?
  end_epoch="$(date +%s)"
  elapsed=$(( end_epoch - start_epoch ))

  if printf '%s\n' "$output" | grep -Eq 'status: [A-Z0-9]+,'; then
    return 2
  fi
  [ "$probe_rc" -ne 0 ] && [ "$probe_rc" -ne 127 ] && [ "$elapsed" -le 2 ]
}

test_plaintext_block_behavior() {
  local route_interface ipv6_route_interface udp_rc tcp_rc ipv6_udp_rc ipv6_tcp_rc
  local ipv4_result

  route_interface="$(route -n get "$PLAINTEXT_PROBE_TARGET" 2>/dev/null | awk '/interface:/ {print $2; exit}')"
  if [ -z "$route_interface" ] || [ "$route_interface" = "lo0" ]; then
    ipv4_result="unproven"
  else
    probe_dns_transport_blocked "$PLAINTEXT_PROBE_TARGET" "udp"
    udp_rc=$?
    probe_dns_transport_blocked "$PLAINTEXT_PROBE_TARGET" "tcp"
    tcp_rc=$?
    if [ "$udp_rc" -eq 2 ] || [ "$tcp_rc" -eq 2 ]; then
      ipv4_result="leaked"
    elif [ "$udp_rc" -eq 0 ] && [ "$tcp_rc" -eq 0 ]; then
      ipv4_result="blocked"
    else
      ipv4_result="unproven"
    fi
  fi

  ipv6_route_interface="$(
    route -n get -inet6 "$PLAINTEXT_IPV6_PROBE_TARGET" 2>/dev/null |
      awk '/interface:/ {print $2; exit}'
  )"
  if [ -z "$ipv6_route_interface" ]; then
    plaintext_ipv6_probe_result="not-routed"
  elif [ "$ipv6_route_interface" = "lo0" ]; then
    plaintext_ipv6_probe_result="unproven"
  else
    probe_dns_transport_blocked "$PLAINTEXT_IPV6_PROBE_TARGET" "udp"
    ipv6_udp_rc=$?
    probe_dns_transport_blocked "$PLAINTEXT_IPV6_PROBE_TARGET" "tcp"
    ipv6_tcp_rc=$?
    if [ "$ipv6_udp_rc" -eq 2 ] || [ "$ipv6_tcp_rc" -eq 2 ]; then
      plaintext_ipv6_probe_result="leaked"
    elif [ "$ipv6_udp_rc" -eq 0 ] && [ "$ipv6_tcp_rc" -eq 0 ]; then
      plaintext_ipv6_probe_result="blocked"
    else
      plaintext_ipv6_probe_result="unproven"
    fi
  fi

  if [ "$ipv4_result" = "leaked" ] || [ "$plaintext_ipv6_probe_result" = "leaked" ]; then
    plaintext_probe_result="leaked"
    return 2
  fi
  if [ "$ipv4_result" = "blocked" ] &&
     { [ "$plaintext_ipv6_probe_result" = "blocked" ] ||
       [ "$plaintext_ipv6_probe_result" = "not-routed" ]; }; then
    plaintext_probe_result="blocked"
    return 0
  fi
  plaintext_probe_result="unproven"
  return 1
}

test_colima_bridge_dns_policy() {
  local route_interface udp_rc tcp_rc

  route_interface="$(route -n get "$COLIMA_BRIDGE_ADDRESS" 2>/dev/null | awk '/interface:/ {print $2; exit}')"
  if [ "$route_interface" = "bridge100" ]; then
    # The exact source and live-rule proofs validate the narrow bridge100
    # exception. Backend availability is deliberately not part of PF proof.
    return 0
  fi

  probe_dns_transport_blocked "$COLIMA_BRIDGE_ADDRESS" "udp"
  udp_rc=$?
  probe_dns_transport_blocked "$COLIMA_BRIDGE_ADDRESS" "tcp"
  tcp_rc=$?
  [ "$udp_rc" -eq 0 ] && [ "$tcp_rc" -eq 0 ]
}

send_notification() {
  local title="$1"
  local message="$2"

  /usr/bin/osascript - "$title" "$message" >/dev/null 2>&1 <<'APPLESCRIPT'
on run argv
  display notification (item 2 of argv) with title (item 1 of argv)
end run
APPLESCRIPT
}

notify_user() {
  local state="$1"
  local title="$2"
  local message="$3"
  local now last_state last_alert last_reason_hash reason_hash should_notify

  now="$(date +%s)"
  last_state="unknown"
  last_alert=0
  last_reason_hash=""
  should_notify=false
  if [ -r "$STATE_FILE" ]; then
    while IFS='=' read -r key value; do
      case "$key" in
        last_state) last_state="$value" ;;
        last_alert) last_alert="$value" ;;
        last_reason_hash) last_reason_hash="$value" ;;
      esac
    done < "$STATE_FILE"
  fi
  [[ "$last_alert" =~ ^[0-9]+$ ]] || last_alert=0
  reason_hash="$(printf '%s' "$message" | shasum -a 256 | awk '{print $1}')"

  if [ "$state" = "ok" ]; then
    [ "$last_state" != "ok" ] && should_notify=true
  else
    # Alert on a new incident or escalation, not every degraded-state fluctuation.
    if [ "$last_state" = "ok" ] || [ "$last_state" = "unknown" ] ||
       { [ "$state" = "fail_closed" ] && [ "$last_state" != "fail_closed" ]; }; then
      should_notify=true
    elif [ $(( now - last_alert )) -ge "$ALERT_INTERVAL_SECONDS" ]; then
      should_notify=true
    fi
  fi

  if $should_notify; then
    if send_notification "$title" "$message"; then
      notes+=("notification_sent_${state}")
      last_state="$state"
      last_alert="$now"
      last_reason_hash="$reason_hash"
    else
      notes+=("notification_failed_${state}")
    fi
  elif [ "$state" = "ok" ]; then
    last_reason_hash="$reason_hash"
  fi
  printf 'last_state=%s\nlast_alert=%s\nlast_reason_hash=%s\n' \
    "$last_state" "$last_alert" "$last_reason_hash" > "$STATE_FILE"
  chmod 600 "$STATE_FILE"
}

process_start_epoch() {
  local pid="$1"
  local lstart

  lstart="$(LC_ALL=C ps -p "$pid" -o lstart= 2>/dev/null || true)"
  LC_ALL=C date -j -f '%a %b %e %T %Y' "$lstart" '+%s' 2>/dev/null || true
}

lock_is_held() {
  local lock_file="$1"

  /usr/bin/lockf -s -t 0 -k "$lock_file" /usr/bin/true >/dev/null 2>&1
  [ "$?" -eq 75 ]
}

selfheal_coordinator_is_active() {
  lock_is_held "$SELFHEAL_LOCK_FILE"
}

selfheal_worker_owner_is_valid() {
  local key value owner_pid="" owner_started="" seen_pid=0 seen_started=0
  local line_count=0 actual_start command

  [ -f "$SELFHEAL_WORKER_OWNER_FILE" ] && [ ! -L "$SELFHEAL_WORKER_OWNER_FILE" ] ||
    return 1
  [ "$(stat -f %Su "$SELFHEAL_WORKER_OWNER_FILE" 2>/dev/null || true)" = "$(id -un)" ] &&
    [ "$(stat -f %Lp "$SELFHEAL_WORKER_OWNER_FILE" 2>/dev/null || true)" = "600" ] ||
    return 1
  while IFS='=' read -r key value; do
    line_count=$(( line_count + 1 ))
    case "$key" in
      pid)
        [ "$seen_pid" -eq 0 ] || return 1
        owner_pid="$value"
        seen_pid=1
        ;;
      started_epoch)
        [ "$seen_started" -eq 0 ] || return 1
        owner_started="$value"
        seen_started=1
        ;;
      *) return 1 ;;
    esac
  done < "$SELFHEAL_WORKER_OWNER_FILE"
  [ "$line_count" -eq 2 ] &&
    [[ "$owner_pid" =~ ^[0-9]+$ ]] &&
    [[ "$owner_started" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$owner_pid" 2>/dev/null || return 1
  actual_start="$(process_start_epoch "$owner_pid")"
  [ "$actual_start" = "$owner_started" ] || return 1
  command="$(ps -p "$owner_pid" -o command= 2>/dev/null || true)"
  printf '%s' "$command" | grep -Fq 'dns-stack-selfheal.sh --worker'
}

selfheal_worker_is_active() {
  lock_is_held "$SELFHEAL_WORKER_LOCK_FILE" || return 1
  if ! selfheal_worker_owner_is_valid; then
    notes+=("selfheal_worker_owner_metadata_pending_or_invalid")
  fi
  return 0
}

test_selfheal_launch_agent_contract() {
  local launch_state loaded_path loaded_program loaded_arguments
  local loaded_working_directory loaded_stdout loaded_stderr loaded_path_env
  local expected_arguments

  [ -x "$SELFHEAL_SCRIPT" ] && [ ! -L "$SELFHEAL_SCRIPT" ] &&
    [ "$(stat -f %Su "$SELFHEAL_SCRIPT" 2>/dev/null || true)" = "$(id -un)" ] &&
    [ "$(stat -f %Lp "$SELFHEAL_SCRIPT" 2>/dev/null || true)" = "700" ] &&
    [ -x "$SELFHEAL_SUPERVISOR" ] && [ ! -L "$SELFHEAL_SUPERVISOR" ] &&
    [ "$(stat -f %Su "$SELFHEAL_SUPERVISOR" 2>/dev/null || true)" = "$(id -un)" ] &&
    [ "$(stat -f %Lp "$SELFHEAL_SUPERVISOR" 2>/dev/null || true)" = "700" ] &&
    [ -f "$SELFHEAL_PLIST" ] && [ ! -L "$SELFHEAL_PLIST" ] &&
    [ "$(stat -f %Su "$SELFHEAL_PLIST" 2>/dev/null || true)" = "$(id -un)" ] &&
    [ "$(stat -f %Lp "$SELFHEAL_PLIST" 2>/dev/null || true)" = "644" ] ||
    return 1

  [ "$(plutil -extract Label raw -o - "$SELFHEAL_PLIST" 2>/dev/null || true)" = "$SELFHEAL_LABEL" ] &&
    [ "$(plutil -extract ProgramArguments.0 raw -o - "$SELFHEAL_PLIST" 2>/dev/null || true)" = "$SELFHEAL_SUPERVISOR" ] &&
    [ "$(plutil -extract ProgramArguments.1 raw -o - "$SELFHEAL_PLIST" 2>/dev/null || true)" = "--timeout" ] &&
    [ "$(plutil -extract ProgramArguments.2 raw -o - "$SELFHEAL_PLIST" 2>/dev/null || true)" = "300" ] &&
    [ "$(plutil -extract ProgramArguments.3 raw -o - "$SELFHEAL_PLIST" 2>/dev/null || true)" = "--" ] &&
    [ "$(plutil -extract ProgramArguments.4 raw -o - "$SELFHEAL_PLIST" 2>/dev/null || true)" = "/bin/zsh" ] &&
    [ "$(plutil -extract ProgramArguments.5 raw -o - "$SELFHEAL_PLIST" 2>/dev/null || true)" = "$SELFHEAL_SCRIPT" ] ||
    return 1

  launch_state="$(launchctl print "gui/$(id -u)/${SELFHEAL_LABEL}" 2>/dev/null)" ||
    return 1
  loaded_path="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*path = //p' | head -n 1)"
  loaded_program="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*program = //p' | head -n 1)"
  loaded_arguments="$(
    printf '%s\n' "$launch_state" |
      awk '
        /^[[:space:]]*arguments = \{$/ { active=1; next }
        active && /^[[:space:]]*\}$/ { exit }
        active { sub(/^[[:space:]]*/, ""); if (length) print }
      '
  )"
  loaded_working_directory="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*working directory = //p' | head -n 1)"
  loaded_stdout="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*stdout path = //p' | head -n 1)"
  loaded_stderr="$(printf '%s\n' "$launch_state" | sed -n 's/^[[:space:]]*stderr path = //p' | head -n 1)"
  loaded_path_env="$(
    printf '%s\n' "$launch_state" |
      awk '
        /^[[:space:]]*environment = \{$/ { active=1; next }
        active && /^[[:space:]]*\}$/ { exit }
        active && /^[[:space:]]*PATH => / {
          sub(/^[[:space:]]*PATH => /, ""); print; exit
        }
      '
  )"
  expected_arguments="$(printf '%s\n%s\n%s\n%s\n%s\n%s' \
    "$SELFHEAL_SUPERVISOR" "--timeout" "300" "--" "/bin/zsh" "$SELFHEAL_SCRIPT")"

  [ "$loaded_path" = "$SELFHEAL_PLIST" ] &&
    [ "$loaded_program" = "$SELFHEAL_SUPERVISOR" ] &&
    [ "$loaded_arguments" = "$expected_arguments" ] &&
    [ "$loaded_working_directory" = "$HOME" ] &&
    [ "$loaded_stdout" = "$SELFHEAL_LAUNCHD_LOG" ] &&
    [ "$loaded_stderr" = "$SELFHEAL_LAUNCHD_LOG" ] &&
    [ "$loaded_path_env" = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" ]
}

trigger_selfheal_async() {
  selfheal_request_state="unavailable"
  if ! test_selfheal_launch_agent_contract; then
    notes+=("selfheal_job_missing_or_stale")
    return 1
  fi
  if selfheal_coordinator_is_active; then
    selfheal_request_state="running"
    notes+=("selfheal_already_running")
    return 0
  fi
  if selfheal_worker_is_active; then
    selfheal_request_state="running"
    notes+=("selfheal_worker_already_running")
    return 0
  fi
  compact_file "$SELFHEAL_LAUNCHD_LOG" 131072 1000
  if launchctl kickstart "gui/$(id -u)/${SELFHEAL_LABEL}" >/dev/null 2>&1; then
    selfheal_request_state="requested"
    notes+=("selfheal_job_requested")
    return 0
  fi
  notes+=("selfheal_job_request_failed")
  return 1
}

selfheal_notification_status() {
  case "$selfheal_request_state" in
    running) printf '%s' "Repair is running." ;;
    requested) printf '%s' "Repair was requested." ;;
    *) printf '%s' "Automated repair could not be requested." ;;
  esac
}

log_cutover_grace_once() {
  if ! mkdir "$CUTOVER_GRACE_LOCK" 2>/dev/null; then
    return
  fi
  if [ ! -e "$CUTOVER_GRACE_STATE" ]; then
    log "DNS_MODE=migration-grace ACTION=none NOTIFICATION=none"
    compact_file "$EVENT_LOG" "$MAX_EVENT_BYTES" 2000
    printf '{"timestamp":"%s","event":"health_summary","dns_mode":"migration-grace","action":"none","notification":"none"}\n' \
      "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" >> "$EVENT_LOG"
    printf '%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" > "$CUTOVER_GRACE_STATE"
    chmod 600 "$CUTOVER_GRACE_STATE"
  fi
  rmdir "$CUTOVER_GRACE_LOCK" >/dev/null 2>&1 || true
}

test_cutover_lease() {
  local version="" owner_pid="" owner_started_epoch="" lease_token=""
  local created_epoch="" expires_epoch="" key value
  local seen_version=0 seen_owner_pid=0 seen_owner_started=0
  local seen_token=0 seen_created=0 seen_expires=0 line_count=0
  local now_epoch owner_lstart actual_owner_started owner_command sentinel_mtime delta

  [ -f "$CUTOVER_SENTINEL" ] && [ ! -L "$CUTOVER_SENTINEL" ] || return 1
  [ "$(stat -f %Su "$CUTOVER_SENTINEL" 2>/dev/null || true)" = "$(id -un)" ] &&
    [ "$(stat -f %Lp "$CUTOVER_SENTINEL" 2>/dev/null || true)" = "600" ] || return 1

  while IFS='=' read -r key value; do
    line_count=$(( line_count + 1 ))
    case "$key" in
      version)
        [ "$seen_version" -eq 0 ] || return 1
        version="$value"
        seen_version=1
        ;;
      owner_pid)
        [ "$seen_owner_pid" -eq 0 ] || return 1
        owner_pid="$value"
        seen_owner_pid=1
        ;;
      owner_started_epoch)
        [ "$seen_owner_started" -eq 0 ] || return 1
        owner_started_epoch="$value"
        seen_owner_started=1
        ;;
      lease_token)
        [ "$seen_token" -eq 0 ] || return 1
        lease_token="$value"
        seen_token=1
        ;;
      created_epoch)
        [ "$seen_created" -eq 0 ] || return 1
        created_epoch="$value"
        seen_created=1
        ;;
      expires_epoch)
        [ "$seen_expires" -eq 0 ] || return 1
        expires_epoch="$value"
        seen_expires=1
        ;;
      *)
        return 1
        ;;
    esac
  done < "$CUTOVER_SENTINEL"

  [ "$line_count" -eq 6 ] &&
    [ "$version" = "1" ] &&
    [[ "$owner_pid" =~ ^[0-9]+$ ]] &&
    [[ "$owner_started_epoch" =~ ^[0-9]+$ ]] &&
    [[ "$created_epoch" =~ ^[0-9]+$ ]] &&
    [[ "$expires_epoch" =~ ^[0-9]+$ ]] &&
    [[ "$lease_token" =~ ^[a-f0-9]{32,64}$ ]] || return 1

  now_epoch="$(date +%s)"
  [ "$owner_started_epoch" -le "$created_epoch" ] &&
    [ "$created_epoch" -le $(( now_epoch + 30 )) ] &&
    [ "$expires_epoch" -gt "$created_epoch" ] &&
    [ "$expires_epoch" -ge "$now_epoch" ] &&
    [ $(( expires_epoch - created_epoch )) -le "$CUTOVER_MAX_LEASE_SECONDS" ] &&
    [ $(( now_epoch - owner_started_epoch )) -le "$CUTOVER_MAX_LEASE_SECONDS" ] || return 1

  sentinel_mtime="$(stat -f %m "$CUTOVER_SENTINEL" 2>/dev/null || printf '0')"
  [[ "$sentinel_mtime" =~ ^[0-9]+$ ]] || return 1
  delta=$(( sentinel_mtime - created_epoch ))
  [ "$delta" -lt 0 ] && delta=$(( -delta ))
  [ "$delta" -le 30 ] || return 1

  kill -0 "$owner_pid" 2>/dev/null || return 1
  owner_lstart="$(LC_ALL=C ps -p "$owner_pid" -o lstart= 2>/dev/null || true)"
  actual_owner_started="$(LC_ALL=C date -j -f '%a %b %e %T %Y' "$owner_lstart" '+%s' 2>/dev/null || true)"
  [ "$actual_owner_started" = "$owner_started_epoch" ] || return 1
  owner_command="$(ps -p "$owner_pid" -o command= 2>/dev/null || true)"
  printf '%s' "$owner_command" | grep -Fq "$CUTOVER_OWNER_MARKER" &&
    printf '%s' "$owner_command" | grep -Fq "$lease_token"
}

cutover_lease_invalid=false
if [ -e "$CUTOVER_SENTINEL" ] && test_cutover_lease; then
  log_cutover_grace_once
  exit 0
fi
if [ -e "$CUTOVER_SENTINEL" ]; then
  cutover_lease_invalid=true
  log "dns-healthcheck: invalid or expired cutover lease; health enforcement resumed"
else
  rm -f "$CUTOVER_GRACE_STATE"
fi

if [ "${NLX_DNS_HEALTH_LOCKED:-0}" != "1" ]; then
  NLX_DNS_HEALTH_LOCKED=1 \
    /usr/bin/lockf -s -t 0 -k "$LOCK_FILE" "$0" "$@"
  lock_status=$?
  if [ "$lock_status" -eq 75 ]; then
    log "dns-healthcheck: skipped concurrent run"
    exit 0
  fi
  exit "$lock_status"
fi
unset NLX_DNS_HEALTH_LOCKED
lock_is_held "$LOCK_FILE" || exit 73

log "dns-healthcheck: start"

dns_mode="unknown"
resolver="unknown"
coredns="unknown"
frontdoor="unknown"
primary="unknown"
pihole="unknown"
pihole_upstream="unknown"
pihole_filtering="unknown"
doh_proxy="unknown"
pf_status="unknown"
plaintext_dns="unknown"
plaintext_dns_ipv6="unknown"
system_dns="unknown"
internet_ai="unknown"
selfheal_request_state="not-requested"
resolver_probe_name=""
ACTIVE_NETWORK_SERVICE="unknown"
ACTIVE_ROUTE_INTERFACE="unknown"
ACTIVE_SERVICE_RESOLVERS=""
notes=()
policy_reasons=()
path_reasons=()
if $cutover_lease_invalid; then
  notes+=("cutover_lease_invalid")
  policy_reasons+=("Cutover sentinel is invalid, expired, or no longer owned by the recorded canonical cutover process")
fi

if ! test_frontdoor_static_identity; then
  frontdoor="misconfigured"
  notes+=("root_frontdoor_static_contract_invalid")
  path_reasons+=("The root-owned 127.0.0.2:53 front door or loopback-alias contract is not canonical")
elif test_frontdoor_process_identity && test_frontdoor_runtime; then
  frontdoor="ok"
else
  frontdoor="down"
  path_reasons+=("The root-owned 127.0.0.2:53 front door is unavailable; its system LaunchDaemon must recover it")
fi

resolver_exact=false
if detect_active_network_service; then
  resolver="${ACTIVE_SERVICE_RESOLVERS:-unknown}"
  if [ "$ACTIVE_SERVICE_RESOLVERS" = "$EXPECTED_RESOLVER" ]; then
    resolver_exact=true
  else
    notes+=("resolver_mismatch")
    path_reasons+=("Active service ${ACTIVE_NETWORK_SERVICE} on ${ACTIVE_ROUTE_INTERFACE} must use only ${EXPECTED_RESOLVER}, found ${resolver}")
  fi
else
  ACTIVE_NETWORK_SERVICE="unknown"
  ACTIVE_ROUTE_INTERFACE="unknown"
  resolver="unknown"
  notes+=("active_network_service_unresolved")
  path_reasons+=("The active IPv4 default-route interface could not be mapped to one enabled macOS network service")
fi

if ! test_dnscrypt_static_identity; then
  doh_proxy="misconfigured"
  notes+=("dnscrypt_static_contract_invalid")
  path_reasons+=("dnscrypt-proxy configuration or LaunchAgent contract is not canonical; no unsafe restart attempted")
elif test_dnscrypt_process_identity && test_dnscrypt_runtime; then
  doh_proxy="ok"
else
  kickstart_agent "$DNSCRYPT_LABEL" "$DNSCRYPT_PLIST" "dnscrypt" || true
  sleep 2
  if test_dnscrypt_identity && test_dnscrypt_runtime; then
    doh_proxy="ok"
    notes+=("dnscrypt_recovered")
  elif test_dnscrypt_runtime; then
    doh_proxy="misconfigured"
    path_reasons+=("dnscrypt-proxy answers but its DoH-only configuration is not canonical")
  else
    doh_proxy="down"
    path_reasons+=("encrypted dnscrypt fallback is unavailable after repair")
  fi
fi
if [ "$doh_proxy" = "ok" ]; then
  if test_dnscrypt_https_socket; then
    notes+=("doh_https_observed")
  else
    notes+=("doh_https_socket_unobserved")
  fi
fi

if ! test_coredns_static_identity; then
  coredns="misconfigured"
  notes+=("coredns_static_contract_invalid")
  path_reasons+=("CoreDNS version, configuration, or LaunchAgent contract is not canonical; no unsafe restart attempted")
elif test_coredns_process_identity && test_coredns_runtime; then
  coredns="ok"
else
  kickstart_agent "$COREDNS_LABEL" "$COREDNS_PLIST" "coredns" || true
  sleep 2
  if test_coredns_identity && test_coredns_runtime; then
    coredns="ok"
    notes+=("coredns_recovered")
  elif test_coredns_runtime; then
    coredns="misconfigured"
    path_reasons+=("CoreDNS answers but identity, version, label, or forward policy is not canonical")
  else
    coredns="down"
    path_reasons+=("CoreDNS local failover front is unavailable after repair")
  fi
fi
if $resolver_exact && [ "$frontdoor" = "ok" ] && test_system_endpoint; then
  system_dns="ok"
else
  system_dns="down"
  path_reasons+=("macOS system resolution through the root-owned 127.0.0.2:53 front door is unavailable")
fi
if test_internet_ai_reachability; then
  internet_ai="ok"
else
  internet_ai="unproven"
  notes+=("ai_api_endpoints_unreachable_or_unexpected_status")
  path_reasons+=("Credential-free HTTPS reachability to both OpenAI and Anthropic failed or returned an unexpected status")
fi

primary_udp=false
primary_tcp=false
dns_a_answer "$PRIMARY_ADDRESS" "$PRIMARY_PORT" "udp" && primary_udp=true
dns_a_answer "$PRIMARY_ADDRESS" "$PRIMARY_PORT" "tcp" && primary_tcp=true
if $primary_udp && $primary_tcp; then
  primary="up"
elif ! $primary_udp && ! $primary_tcp; then
  primary="absent"
  notes+=("pihole_primary_absent")
else
  primary="partial"
  path_reasons+=("Pi-hole primary listener is available on only one DNS transport")
fi

pihole_contract_ok=false
correlation_ok=false
filtering_ok=false
colima_persistent=false
if launchctl print "gui/$(id -u)/${COLIMA_LABEL}" >/dev/null 2>&1; then
  colima_persistent=true
else
  notes+=("colima_persistence_missing")
  path_reasons+=("Colima is not registered as a persistent user service")
fi
if [ "$primary" = "up" ]; then
  if test_pihole_contract; then
    pihole_contract_ok=true
    pihole="running"
  else
    pihole="contract-mismatch"
    path_reasons+=("Pi-hole health, identity, bindings, or upstream contract is not canonical")
  fi
  if $pihole_contract_ok && [ "$system_dns" = "ok" ] && test_system_pihole_correlation; then
    correlation_ok=true
  else
    notes+=("system_pihole_correlation_failed")
  fi
  if $pihole_contract_ok && [ "$system_dns" = "ok" ] &&
     [ "$doh_proxy" = "ok" ] && test_pihole_filtering; then
    filtering_ok=true
    pihole_filtering="proven"
  else
    pihole_filtering="unproven"
    notes+=("pihole_filtering_proof_failed")
    path_reasons+=("The deterministic ${FILTER_PROBE_DOMAIN} system/Pi-hole block and direct DNSCrypt public-answer contrast failed")
  fi
else
  pihole="unavailable"
  pihole_filtering="unavailable"
fi

pf_source_ok=false
pf_guard_ok=false
pf_enable_owner_ok=false
pf_behavior_ok=false
pf_live_read="unprivileged"
pf_live_mode="unknown"
plaintext_probe_result="unproven"
plaintext_ipv6_probe_result="not-tested"
test_pf_source_exact && pf_source_ok=true
test_pf_guard && pf_guard_ok=true
test_pf_enable_owner && pf_enable_owner_ok=true
test_plaintext_block_behavior
plaintext_rc=$?
if [ "$plaintext_rc" -eq 0 ] && test_colima_bridge_dns_policy; then
  pf_behavior_ok=true
fi
test_pf_live_privileged
pf_live_rc=$?
if [ "$pf_live_rc" -eq 0 ]; then
  pf_live_read="enabled-exact"
elif [ "$pf_live_rc" -eq 1 ]; then
  pf_live_read="mismatch"
else
  notes+=("pf_live_read_unprivileged")
fi

if $pf_source_ok && $pf_guard_ok && $pf_enable_owner_ok && $pf_behavior_ok &&
   [ "$pf_live_read" = "enabled-exact" ]; then
  pf_status="enabled-exact"
  plaintext_dns="blocked"
else
  pf_status="unproven"
  case "$plaintext_probe_result" in
    leaked)
      plaintext_dns="yes"
      policy_reasons+=("Off-loopback UDP or TCP port 53 returned a DNS response")
      ;;
    blocked)
      plaintext_dns="blocked"
      plaintext_dns_ipv6="$plaintext_ipv6_probe_result"
      ;;
    *)
      plaintext_dns="unproven"
      policy_reasons+=("Off-loopback UDP and TCP port 53 blocking could not be proven")
      ;;
  esac
  $pf_source_ok || policy_reasons+=("PF source or ordered main-config attachments differ from the exact six-line IPv4/IPv6 policy")
  $pf_guard_ok || policy_reasons+=("PF root guard status: ${PF_GUARD_REASON:-unknown}")
  $pf_enable_owner_ok || policy_reasons+=("PF enable-token owner, persisted token, or live kernel reference is absent or unproven")
  [ "$pf_live_read" != "mismatch" ] || policy_reasons+=("Live PF rules differ from the canonical anchor")
  [ "$pf_live_read" != "unprivileged" ] || policy_reasons+=("Live PF rules could not be read through the exact read-only sudo policy")
fi
check_pf_memory_drops
if [ "$pf_memory_drops_delta" -gt 0 ]; then
  notes+=("pf_memory_drops_rising")
  policy_reasons+=("PF reported ${pf_memory_drops_delta} packet drops due to allocation failures since the last check; affected flows are unknown")
fi
check_udp_sockbuf_drops
if [ "$udp_sockbuf_drops_delta" -ge "$UDP_SOCKBUF_ALERT_THRESHOLD" ]; then
  notes+=("udp_socket_buffer_drops_rising_${udp_sockbuf_drops_delta}")
fi

fallback_ok=false
frontdoor_local_upstreams_safe=false
if test_frontdoor_local_upstreams_trusted_or_nonanswering; then
  frontdoor_local_upstreams_safe=true
else
  notes+=("frontdoor_local_upstream_untrusted")
  path_reasons+=("A non-canonical user CoreDNS or dnscrypt-proxy listener answered inside the root front door; independent DoT use is not proven")
fi
if [ "$frontdoor" = "ok" ] && [ "$system_dns" = "ok" ] &&
   $frontdoor_local_upstreams_safe; then
  fallback_ok=true
  if [ "$doh_proxy" != "ok" ]; then
    notes+=("frontdoor_independent_dot_fallback")
  elif [ "$coredns" != "ok" ]; then
    notes+=("frontdoor_direct_dnscrypt_fallback")
  fi
fi

if ! $fallback_ok && [ "$system_dns" != "ok" ] &&
   [ "$pf_status" = "enabled-exact" ] && [ "$plaintext_dns" = "blocked" ]; then
  dns_mode="fail-closed"
  # 2026-11-06: fail-closed previously never requested self-heal, so recoverable
  # faults (e.g. hand-edited service resolvers) persisted indefinitely. The
  # self-heal job is lock-coordinated and gates every mutation on its own proofs.
  trigger_selfheal_async || true
  notify_user "fail_closed" "DNS unavailable (fail-closed)" \
    "Encrypted fallback cannot currently resolve; plaintext DNS remains prohibited. $(join_notes "${path_reasons[@]}")"
elif ! $fallback_ok; then
  dns_mode="privacy-path-degraded"
  trigger_selfheal_async || true
  notify_user "path_degraded" "DNS privacy path needs attention" \
    "Encrypted fallback is not end-to-end and fail-closed enforcement is not proven. $(join_notes "${path_reasons[@]}" "${policy_reasons[@]}")"
elif [ ${#policy_reasons[@]} -gt 0 ]; then
  dns_mode="privacy-policy-degraded"
  notify_user "policy_degraded" "DNS privacy enforcement needs attention" \
    "$(join_notes "${policy_reasons[@]}")"
elif [ "$primary" = "absent" ]; then
  dns_mode="encrypted-fallback"
  trigger_selfheal_async || true
  if [ "$internet_ai" = "ok" ]; then
    notify_user "encrypted_fallback" "DNS encrypted fallback active" \
      "Internet and AI API access are reachable through encrypted DNS; Pi-hole filtering is temporarily unavailable. $(selfheal_notification_status)"
  else
    notify_user "encrypted_fallback" "DNS encrypted fallback active" \
      "Encrypted DNS is resolving, but Internet and AI API reachability is not proven; Pi-hole filtering is temporarily unavailable. $(selfheal_notification_status)"
  fi
elif [ "$primary" = "up" ] && $pihole_contract_ok && $correlation_ok &&
     $filtering_ok && $colima_persistent; then
  if [ "$internet_ai" = "ok" ]; then
    dns_mode="local-private"
    notify_user "ok" "DNS private path restored" \
      "Pi-hole filtering and encrypted upstream DNS are active."
  else
    dns_mode="internet-unproven"
    notify_user "path_degraded" "Internet and AI reachability needs attention" \
      "DNS and Pi-hole filtering are proven, but neither bounded credential-free AI API request returned HTTP 401 or 403."
  fi
else
  dns_mode="path-degraded"
  trigger_selfheal_async || true
  notify_user "path_degraded" "DNS private path needs attention" \
    "Encrypted fallback remains available, but the Pi-hole primary path is not proven. $(selfheal_notification_status) $(join_notes "${path_reasons[@]}")"
fi

if [ ${#notes[@]} -eq 0 ]; then
  notes=("ok")
fi
if [ "$plaintext_dns_ipv6" = "unknown" ]; then
  plaintext_dns_ipv6="$plaintext_ipv6_probe_result"
fi
summary="DNS_MODE=${dns_mode} NETWORK_SERVICE=\"${ACTIVE_NETWORK_SERVICE}\" ROUTE_INTERFACE=${ACTIVE_ROUTE_INTERFACE} RESOLVER=${resolver} FRONTDOOR=${frontdoor} COREDNS=${coredns} PRIMARY=${primary} PIHOLE=${pihole} PIHOLE_UPSTREAM=${pihole_upstream} PIHOLE_FILTERING=${pihole_filtering} DOH_PROXY=${doh_proxy} PF=${pf_status} PF_MODE=${pf_live_mode} PF_GUARD=${pf_guard_ok} PF_ENABLE_OWNER=${pf_enable_owner_ok} PF_LIVE_READ=${pf_live_read} PLAINTEXT_DNS=${plaintext_dns} PLAINTEXT_DNS_IPV6=${plaintext_dns_ipv6} SYSTEM_DNS=${system_dns} INTERNET_AI=${internet_ai} NOTES=\"$(join_notes "${notes[@]}")\""
log "$summary"
emit_summary
log "dns-healthcheck: done"

exit 0
