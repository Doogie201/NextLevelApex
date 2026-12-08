#!/bin/zsh
set -u
set -o pipefail

PATH="/opt/homebrew/sbin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
umask 077

# Match the health check's verified launchd DNS client.
dig() { /usr/bin/dig "$@"; }

LOG_DIR="$HOME/Library/Logs/NextLevelApex"
HUMAN_LOG="$LOG_DIR/dns-selfheal-last.log"
EVENT_LOG="$LOG_DIR/dns-selfheal-events.jsonl"
STATE_FILE="$LOG_DIR/dns-selfheal.state"
LOCK_UID="$(id -u)"
LOCK_ROOT="$LOG_DIR/locks"
LOCK_FILE="$LOCK_ROOT/com.nextlevelapex.dns-selfheal.${LOCK_UID}.lockf"
LOCK_OWNER_FILE="$LOCK_ROOT/com.nextlevelapex.dns-selfheal.${LOCK_UID}.owner"
WORKER_LOCK_FILE="$LOCK_ROOT/com.nextlevelapex.dns-selfheal-worker.${LOCK_UID}.lockf"
WORKER_LOCK_OWNER_FILE="$LOCK_ROOT/com.nextlevelapex.dns-selfheal-worker.${LOCK_UID}.owner"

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
DNSCRYPT_AGENT_LOG="$HOME/Library/Logs/com.local.doh.log"
DNSCRYPT_RUNTIME_LOG="$HOME/Library/Logs/NextLevelApex/dnscrypt-proxy.log"
EXPECTED_PIHOLE_UPSTREAM="host.docker.internal#5053"
EXPECTED_PIHOLE_IMAGE="pihole/pihole@sha256:ee348529cea9601df86ad94d62a39cad26117e1eac9e82d8876aa0ec7fe1ba27"
EXPECTED_PIHOLE_IMAGE_ID="sha256:ee348529cea9601df86ad94d62a39cad26117e1eac9e82d8876aa0ec7fe1ba27"
EXPECTED_PIHOLE_LABEL="dns-stack"
FILTER_PROBE_DOMAIN="doubleclick.net"
PIHOLE_PASSWORD_FILE="$HOME/.config/nextlevelapex/pihole_admin_password"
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

COLIMA_LABEL="sh.brew.colima"
INSTANCE_DIR="$HOME/.colima/_lima/colima"
VZ_PID_FILE="$INSTANCE_DIR/vz.pid"
VZ_BACKUP_FILE="$INSTANCE_DIR/vz.pid.stale-selfheal"
LIMA_HOME_DIR="$HOME/.colima/_lima"
SAFE_START_COOLDOWN_SECONDS=300
SAFE_START_ATTEMPT_LIMIT=3
SAFE_START_ATTEMPT_WINDOW_SECONDS=3600
VM_RESTART_ATTEMPT_LIMIT=2
VM_RESTART_ATTEMPT_WINDOW_SECONDS=3600
PIHOLE_RESTART_COOLDOWN_SECONDS=900
PIHOLE_RESTART_ATTEMPT_LIMIT=2
PIHOLE_RESTART_ATTEMPT_WINDOW_SECONDS=3600
PIHOLE_PATH_RESTART_ATTEMPT_LIMIT=2
PIHOLE_PATH_RESTART_ATTEMPT_WINDOW_SECONDS=3600
BROKEN_REPAIR_COOLDOWN_SECONDS=3600
BROKEN_REPAIR_ATTEMPT_LIMIT=1
BROKEN_REPAIR_ATTEMPT_WINDOW_SECONDS=21600
MAX_HUMAN_BYTES=131072
MAX_EVENT_BYTES=524288
EXTERNAL_COMMAND_TIMEOUT_SECONDS=20
SPLIT_TUNNEL_PROBE_TIMEOUT_SECONDS=5
WORKER_MAX_SECONDS=240
WORKER_DEADLINE_EPOCH=0
WORKER_DEADLINE_PID=""
mutation_refusal_detail=""
MUTATION_ATTEMPT_COMMITTED=false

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

emit_event() {
  local event="$1"
  local result="$2"
  local detail="$3"

  compact_file "$EVENT_LOG" "$MAX_EVENT_BYTES" 1000
  printf '{"timestamp":"%s","event":"%s","result":"%s","detail":"%s"}\n' \
    "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
    "$(json_escape "$event")" \
    "$(json_escape "$result")" \
    "$(json_escape "$detail")" >> "$EVENT_LOG"
}

log_human() {
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S %z')" "$1" >> "$HUMAN_LOG"
  compact_file "$HUMAN_LOG" "$MAX_HUMAN_BYTES" 2000
}

capture_command() {
  local label="$1"
  shift

  log_human "----- ${label} -----"
  log_human "COMMAND=$*"
  "$@" >> "$HUMAN_LOG" 2>&1
  log_human "EXIT_CODE=$?"
}

last_attempt=0
last_result="none"
last_mode="none"
failure_count=0
repair_mode="none"
USER_PRIVACY_FRONT_READY=false
stopped_attempts=0
stopped_window_started=0
stopped_mutation_last_attempt=0
running_no_docker_attempts=0
running_no_docker_window_started=0
running_no_docker_mutation_last_attempt=0
orphaned_vz_attempts=0
orphaned_vz_window_started=0
orphaned_vz_mutation_last_attempt=0
missing_persistence_attempts=0
missing_persistence_window_started=0
missing_persistence_mutation_last_attempt=0
pihole_stopped_attempts=0
pihole_stopped_window_started=0
pihole_stopped_mutation_last_attempt=0
pihole_unhealthy_attempts=0
pihole_unhealthy_window_started=0
pihole_unhealthy_mutation_last_attempt=0
pihole_path_attempts=0
pihole_path_window_started=0
pihole_path_mutation_last_attempt=0

load_state() {
  local key value

  [ -r "$STATE_FILE" ] || return
  while IFS='=' read -r key value; do
    case "$key" in
      last_attempt) last_attempt="$value" ;;
      last_result) last_result="$value" ;;
      last_mode) last_mode="$value" ;;
      failure_count) failure_count="$value" ;;
      stopped_attempts) stopped_attempts="$value" ;;
      stopped_window_started) stopped_window_started="$value" ;;
      stopped_mutation_last_attempt) stopped_mutation_last_attempt="$value" ;;
      running_no_docker_attempts) running_no_docker_attempts="$value" ;;
      running_no_docker_window_started) running_no_docker_window_started="$value" ;;
      running_no_docker_mutation_last_attempt)
        running_no_docker_mutation_last_attempt="$value"
        ;;
      orphaned_vz_attempts) orphaned_vz_attempts="$value" ;;
      orphaned_vz_window_started) orphaned_vz_window_started="$value" ;;
      orphaned_vz_mutation_last_attempt) orphaned_vz_mutation_last_attempt="$value" ;;
      missing_persistence_attempts) missing_persistence_attempts="$value" ;;
      missing_persistence_window_started) missing_persistence_window_started="$value" ;;
      missing_persistence_mutation_last_attempt)
        missing_persistence_mutation_last_attempt="$value"
        ;;
      pihole_stopped_attempts) pihole_stopped_attempts="$value" ;;
      pihole_stopped_window_started) pihole_stopped_window_started="$value" ;;
      pihole_stopped_mutation_last_attempt)
        pihole_stopped_mutation_last_attempt="$value"
        ;;
      pihole_unhealthy_attempts) pihole_unhealthy_attempts="$value" ;;
      pihole_unhealthy_window_started) pihole_unhealthy_window_started="$value" ;;
      pihole_unhealthy_mutation_last_attempt)
        pihole_unhealthy_mutation_last_attempt="$value"
        ;;
      pihole_path_attempts) pihole_path_attempts="$value" ;;
      pihole_path_window_started) pihole_path_window_started="$value" ;;
      pihole_path_mutation_last_attempt) pihole_path_mutation_last_attempt="$value" ;;
    esac
  done < "$STATE_FILE"
  [[ "$last_attempt" =~ ^[0-9]+$ ]] || last_attempt=0
  [[ "$failure_count" =~ ^[0-9]+$ ]] || failure_count=0
  [[ "$stopped_attempts" =~ ^[0-9]+$ ]] || stopped_attempts=0
  [[ "$stopped_window_started" =~ ^[0-9]+$ ]] || stopped_window_started=0
  [[ "$stopped_mutation_last_attempt" =~ ^[0-9]+$ ]] ||
    stopped_mutation_last_attempt=0
  [[ "$running_no_docker_attempts" =~ ^[0-9]+$ ]] || running_no_docker_attempts=0
  [[ "$running_no_docker_window_started" =~ ^[0-9]+$ ]] ||
    running_no_docker_window_started=0
  [[ "$running_no_docker_mutation_last_attempt" =~ ^[0-9]+$ ]] ||
    running_no_docker_mutation_last_attempt=0
  [[ "$orphaned_vz_attempts" =~ ^[0-9]+$ ]] || orphaned_vz_attempts=0
  [[ "$orphaned_vz_window_started" =~ ^[0-9]+$ ]] || orphaned_vz_window_started=0
  [[ "$orphaned_vz_mutation_last_attempt" =~ ^[0-9]+$ ]] ||
    orphaned_vz_mutation_last_attempt=0
  [[ "$missing_persistence_attempts" =~ ^[0-9]+$ ]] ||
    missing_persistence_attempts=0
  [[ "$missing_persistence_window_started" =~ ^[0-9]+$ ]] ||
    missing_persistence_window_started=0
  [[ "$missing_persistence_mutation_last_attempt" =~ ^[0-9]+$ ]] ||
    missing_persistence_mutation_last_attempt=0
  [[ "$pihole_stopped_attempts" =~ ^[0-9]+$ ]] || pihole_stopped_attempts=0
  [[ "$pihole_stopped_window_started" =~ ^[0-9]+$ ]] ||
    pihole_stopped_window_started=0
  [[ "$pihole_stopped_mutation_last_attempt" =~ ^[0-9]+$ ]] ||
    pihole_stopped_mutation_last_attempt=0
  [[ "$pihole_unhealthy_attempts" =~ ^[0-9]+$ ]] || pihole_unhealthy_attempts=0
  [[ "$pihole_unhealthy_window_started" =~ ^[0-9]+$ ]] ||
    pihole_unhealthy_window_started=0
  [[ "$pihole_unhealthy_mutation_last_attempt" =~ ^[0-9]+$ ]] ||
    pihole_unhealthy_mutation_last_attempt=0
  [[ "$pihole_path_attempts" =~ ^[0-9]+$ ]] || pihole_path_attempts=0
  [[ "$pihole_path_window_started" =~ ^[0-9]+$ ]] || pihole_path_window_started=0
  [[ "$pihole_path_mutation_last_attempt" =~ ^[0-9]+$ ]] ||
    pihole_path_mutation_last_attempt=0
}

write_state() {
  local tmp="${STATE_FILE}.tmp.$$"

  if ! {
    printf 'last_attempt=%s\nlast_result=%s\nlast_mode=%s\nfailure_count=%s\n' \
      "$last_attempt" "$last_result" "$last_mode" "$failure_count"
    printf 'stopped_attempts=%s\nstopped_window_started=%s\nstopped_mutation_last_attempt=%s\n' \
      "$stopped_attempts" "$stopped_window_started" "$stopped_mutation_last_attempt"
    printf 'running_no_docker_attempts=%s\nrunning_no_docker_window_started=%s\nrunning_no_docker_mutation_last_attempt=%s\n' \
      "$running_no_docker_attempts" "$running_no_docker_window_started" \
      "$running_no_docker_mutation_last_attempt"
    printf 'orphaned_vz_attempts=%s\norphaned_vz_window_started=%s\norphaned_vz_mutation_last_attempt=%s\n' \
      "$orphaned_vz_attempts" "$orphaned_vz_window_started" \
      "$orphaned_vz_mutation_last_attempt"
    printf 'missing_persistence_attempts=%s\nmissing_persistence_window_started=%s\nmissing_persistence_mutation_last_attempt=%s\n' \
      "$missing_persistence_attempts" "$missing_persistence_window_started" \
      "$missing_persistence_mutation_last_attempt"
    printf 'pihole_stopped_attempts=%s\npihole_stopped_window_started=%s\npihole_stopped_mutation_last_attempt=%s\n' \
      "$pihole_stopped_attempts" "$pihole_stopped_window_started" \
      "$pihole_stopped_mutation_last_attempt"
    printf 'pihole_unhealthy_attempts=%s\npihole_unhealthy_window_started=%s\npihole_unhealthy_mutation_last_attempt=%s\n' \
      "$pihole_unhealthy_attempts" "$pihole_unhealthy_window_started" \
      "$pihole_unhealthy_mutation_last_attempt"
    printf 'pihole_path_attempts=%s\npihole_path_window_started=%s\npihole_path_mutation_last_attempt=%s\n' \
      "$pihole_path_attempts" "$pihole_path_window_started" \
      "$pihole_path_mutation_last_attempt"
  } > "$tmp" || ! chmod 600 "$tmp" || ! mv -f "$tmp" "$STATE_FILE"; then
    rm -f "$tmp"
    return 1
  fi
}

load_mode_budget() {
  local mode="$1"

  case "$mode" in
    stopped)
      mode_attempts="$stopped_attempts"
      mode_window_started="$stopped_window_started"
      mode_mutation_last_attempt="$stopped_mutation_last_attempt"
      mode_attempt_limit="$SAFE_START_ATTEMPT_LIMIT"
      mode_window_seconds="$SAFE_START_ATTEMPT_WINDOW_SECONDS"
      mode_cooldown_seconds="$SAFE_START_COOLDOWN_SECONDS"
      ;;
    running_no_docker)
      mode_attempts="$running_no_docker_attempts"
      mode_window_started="$running_no_docker_window_started"
      mode_mutation_last_attempt="$running_no_docker_mutation_last_attempt"
      mode_attempt_limit="$VM_RESTART_ATTEMPT_LIMIT"
      mode_window_seconds="$VM_RESTART_ATTEMPT_WINDOW_SECONDS"
      mode_cooldown_seconds="$SAFE_START_COOLDOWN_SECONDS"
      ;;
    orphaned_vz)
      mode_attempts="$orphaned_vz_attempts"
      mode_window_started="$orphaned_vz_window_started"
      mode_mutation_last_attempt="$orphaned_vz_mutation_last_attempt"
      mode_attempt_limit="$BROKEN_REPAIR_ATTEMPT_LIMIT"
      mode_window_seconds="$BROKEN_REPAIR_ATTEMPT_WINDOW_SECONDS"
      mode_cooldown_seconds="$BROKEN_REPAIR_COOLDOWN_SECONDS"
      ;;
    missing_persistence)
      mode_attempts="$missing_persistence_attempts"
      mode_window_started="$missing_persistence_window_started"
      mode_mutation_last_attempt="$missing_persistence_mutation_last_attempt"
      mode_attempt_limit="$SAFE_START_ATTEMPT_LIMIT"
      mode_window_seconds="$SAFE_START_ATTEMPT_WINDOW_SECONDS"
      mode_cooldown_seconds="$SAFE_START_COOLDOWN_SECONDS"
      ;;
    pihole_stopped)
      mode_attempts="$pihole_stopped_attempts"
      mode_window_started="$pihole_stopped_window_started"
      mode_mutation_last_attempt="$pihole_stopped_mutation_last_attempt"
      mode_attempt_limit="$PIHOLE_RESTART_ATTEMPT_LIMIT"
      mode_window_seconds="$PIHOLE_RESTART_ATTEMPT_WINDOW_SECONDS"
      mode_cooldown_seconds="$PIHOLE_RESTART_COOLDOWN_SECONDS"
      ;;
    pihole_unhealthy)
      mode_attempts="$pihole_unhealthy_attempts"
      mode_window_started="$pihole_unhealthy_window_started"
      mode_mutation_last_attempt="$pihole_unhealthy_mutation_last_attempt"
      mode_attempt_limit="$PIHOLE_RESTART_ATTEMPT_LIMIT"
      mode_window_seconds="$PIHOLE_RESTART_ATTEMPT_WINDOW_SECONDS"
      mode_cooldown_seconds="$PIHOLE_RESTART_COOLDOWN_SECONDS"
      ;;
    pihole_path_unhealthy)
      mode_attempts="$pihole_path_attempts"
      mode_window_started="$pihole_path_window_started"
      mode_mutation_last_attempt="$pihole_path_mutation_last_attempt"
      mode_attempt_limit="$PIHOLE_PATH_RESTART_ATTEMPT_LIMIT"
      mode_window_seconds="$PIHOLE_PATH_RESTART_ATTEMPT_WINDOW_SECONDS"
      mode_cooldown_seconds="$PIHOLE_RESTART_COOLDOWN_SECONDS"
      ;;
    *)
      return 1
      ;;
  esac
}

save_mode_budget() {
  local mode="$1"

  case "$mode" in
    stopped)
      stopped_attempts="$mode_attempts"
      stopped_window_started="$mode_window_started"
      stopped_mutation_last_attempt="$mode_mutation_last_attempt"
      ;;
    running_no_docker)
      running_no_docker_attempts="$mode_attempts"
      running_no_docker_window_started="$mode_window_started"
      running_no_docker_mutation_last_attempt="$mode_mutation_last_attempt"
      ;;
    orphaned_vz)
      orphaned_vz_attempts="$mode_attempts"
      orphaned_vz_window_started="$mode_window_started"
      orphaned_vz_mutation_last_attempt="$mode_mutation_last_attempt"
      ;;
    missing_persistence)
      missing_persistence_attempts="$mode_attempts"
      missing_persistence_window_started="$mode_window_started"
      missing_persistence_mutation_last_attempt="$mode_mutation_last_attempt"
      ;;
    pihole_stopped)
      pihole_stopped_attempts="$mode_attempts"
      pihole_stopped_window_started="$mode_window_started"
      pihole_stopped_mutation_last_attempt="$mode_mutation_last_attempt"
      ;;
    pihole_unhealthy)
      pihole_unhealthy_attempts="$mode_attempts"
      pihole_unhealthy_window_started="$mode_window_started"
      pihole_unhealthy_mutation_last_attempt="$mode_mutation_last_attempt"
      ;;
    pihole_path_unhealthy)
      pihole_path_attempts="$mode_attempts"
      pihole_path_window_started="$mode_window_started"
      pihole_path_mutation_last_attempt="$mode_mutation_last_attempt"
      ;;
    *)
      return 1
      ;;
  esac
}

refresh_mode_budget() {
  local mode="$1"
  local now_epoch="$2"

  load_mode_budget "$mode" || return 1
  if [ "$mode_window_started" -gt "$now_epoch" ] ||
     { [ "$mode_window_started" -gt 0 ] &&
       [ $(( now_epoch - mode_window_started )) -ge "$mode_window_seconds" ]; }; then
    mode_attempts=0
    mode_window_started=0
    mode_mutation_last_attempt=0
    save_mode_budget "$mode"
  fi
}

result_and_exit() {
  local result="$1"
  local detail="$2"
  local code="$3"

  case "$result" in
    recovered|already_healthy|fallback_safe_repair_failed)
      if ! prove_encrypted_recovery_plane_now; then
        result="failed"
        detail="final encrypted recovery-plane proof failed; no safe recovery claim was emitted"
        code=1
      fi
      ;;
  esac
  case "$result" in
    recovered|failed|unsafe|fallback_safe_repair_failed|in_progress)
      last_attempt="$(date +%s)"
      last_mode="$repair_mode"
      ;;
  esac
  last_result="$result"
  case "$result" in
    recovered|already_healthy|encrypted_fallback_repairing)
      failure_count=0
      ;;
    failed|unsafe|fallback_safe_repair_failed)
      failure_count=$(( failure_count + 1 ))
      ;;
  esac
  write_state
  log_human "RESULT=${result} DETAIL=${detail}"
  emit_event "selfheal_result" "$result" "$detail"
  printf 'SELFHEAL_RESULT=%s\n' "$result"
  exit "$code"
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

initialize_selfheal_deadline() {
  local now_epoch inherited_deadline max_deadline

  now_epoch="$(date +%s)" || return 70
  [[ "$now_epoch" =~ ^[0-9]+$ ]] || return 70
  inherited_deadline="${NLX_DNS_SELFHEAL_DEADLINE_EPOCH:-}"
  max_deadline=$(( now_epoch + WORKER_MAX_SECONDS ))
  if [ -n "$inherited_deadline" ]; then
    [[ "$inherited_deadline" =~ ^[0-9]+$ ]] || return 70
    [ "$inherited_deadline" -gt "$now_epoch" ] || return 124
    [ "$inherited_deadline" -le "$max_deadline" ] || return 70
    WORKER_DEADLINE_EPOCH="$inherited_deadline"
    return 0
  fi
  WORKER_DEADLINE_EPOCH="$max_deadline"
  export NLX_DNS_SELFHEAL_DEADLINE_EPOCH="$WORKER_DEADLINE_EPOCH"
}

worker_deadline_remaining() {
  local now remaining

  if [ "$WORKER_DEADLINE_EPOCH" -le 0 ]; then
    printf '%s' "$EXTERNAL_COMMAND_TIMEOUT_SECONDS"
    return 0
  fi
  now="$(date +%s)"
  remaining=$(( WORKER_DEADLINE_EPOCH - now ))
  [ "$remaining" -gt 0 ] || return 124
  printf '%s' "$remaining"
}

worker_deadline_ok() {
  local remaining

  remaining="$(worker_deadline_remaining)" || return 1
  [ "$remaining" -gt 0 ]
}

run_bounded() {
  local requested_seconds="$1"
  shift
  local timeout_seconds remaining command_pid timer_pid command_status marker

  timeout_seconds="$requested_seconds"
  if [ "$WORKER_DEADLINE_EPOCH" -gt 0 ]; then
    remaining="$(worker_deadline_remaining)" || return 124
    [ "$remaining" -lt "$timeout_seconds" ] && timeout_seconds="$remaining"
  fi
  [ "$timeout_seconds" -gt 0 ] || return 124
  marker="$(mktemp "${TMPDIR:-/tmp}/nlx-dns-selfheal-timeout.XXXXXX")" || return 70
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

bounded_sleep() {
  local requested_seconds="$1"
  local remaining

  if [ "$WORKER_DEADLINE_EPOCH" -gt 0 ]; then
    remaining="$(worker_deadline_remaining)" || return 124
    [ "$remaining" -lt "$requested_seconds" ] && requested_seconds="$remaining"
  fi
  [ "$requested_seconds" -gt 0 ] || return 124
  /bin/sleep "$requested_seconds"
}

docker_colima() {
  run_bounded "$EXTERNAL_COMMAND_TIMEOUT_SECONDS" docker --context colima "$@"
}

colima_bounded() {
  run_bounded "$EXTERNAL_COMMAND_TIMEOUT_SECONDS" colima "$@"
}

limactl_bounded() {
  run_bounded "$EXTERNAL_COMMAND_TIMEOUT_SECONDS" env LIMA_HOME="$LIMA_HOME_DIR" limactl "$@"
}

brew_colima_bounded() {
  run_bounded "$EXTERNAL_COMMAND_TIMEOUT_SECONDS" brew services "$@" colima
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

plist_value_equals() {
  local plist="$1"
  local key="$2"
  local expected="$3"
  local actual

  actual="$(plutil -extract "$key" raw -o - "$plist" 2>/dev/null || true)"
  [ "$actual" = "$expected" ]
}

user_file_has_exact_mode() {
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
  local uid

  uid="$(id -u)"
  plist_has_label "$plist" "$label" || return 1
  refuse_mutation_during_cutover || return $?
  if agent_loaded "$label"; then
    launchctl kickstart -k "gui/${uid}/${label}" >> "$HUMAN_LOG" 2>&1
    return $?
  fi
  launchctl bootstrap "gui/${uid}" "$plist" >> "$HUMAN_LOG" 2>&1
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

  user_file_has_exact_mode "$DNSCRYPT_CONFIG" "600" || return 1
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
log_file = \"${DNSCRYPT_RUNTIME_LOG}\"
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
  local version

  homebrew_binary_is_exact \
    "$DNSCRYPT_BIN" "$DNSCRYPT_BIN_REAL" "$DNSCRYPT_BIN_SHA256" || return 1
  version="$("$DNSCRYPT_BIN" -version 2>/dev/null | head -n 1)"
  [ "$version" = "$DNSCRYPT_VERSION" ] &&
    user_file_has_exact_mode "$DNSCRYPT_PLIST" "644" &&
    plist_has_label "$DNSCRYPT_PLIST" "$DNSCRYPT_LABEL" &&
    plist_key_count_equals "$DNSCRYPT_PLIST" "6" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "0" "$DNSCRYPT_BIN" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "1" "-config" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "2" "$DNSCRYPT_CONFIG" &&
    plist_arg_equals "$DNSCRYPT_PLIST" "3" "-logfile-truncate" &&
    plist_arg_absent "$DNSCRYPT_PLIST" "4" &&
    plist_value_equals "$DNSCRYPT_PLIST" "RunAtLoad" "true" &&
    plist_value_equals "$DNSCRYPT_PLIST" "KeepAlive" "true" &&
    plist_value_equals "$DNSCRYPT_PLIST" "StandardOutPath" "$DNSCRYPT_AGENT_LOG" &&
    plist_value_equals "$DNSCRYPT_PLIST" "StandardErrorPath" "$DNSCRYPT_AGENT_LOG" &&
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

test_system_api() {
  dscacheutil -q host -a name example.com 2>/dev/null |
    grep -Eq '(^|[[:space:]])ip_address: ([0-9]{1,3}\.){3}[0-9]{1,3}$'
}

test_ai_https_endpoint() {
  local endpoint="$1"
  local http_status

  http_status="$(
    curl -q --noproxy '*' --silent --show-error --output /dev/null \
      --connect-timeout 4 --max-time 10 --proto '=https' --tlsv1.2 \
      --header 'Authorization:' --header 'x-api-key:' --write-out '%{http_code}' \
      "$endpoint" 2>/dev/null || true
  )"
  case "$http_status" in
    401|403) return 0 ;;
    *) return 1 ;;
  esac
}

test_internet_reachability() {
  test_ai_https_endpoint 'https://api.openai.com/v1/models' ||
    test_ai_https_endpoint 'https://api.anthropic.com/v1/models'
}

test_ai_endpoint_via_dns() {
  local server="$1"
  local port="$2"
  local host="$3"
  local endpoint_path="$4"
  local api_ip http_status query_timeout

  query_timeout="$(dns_probe_timeout "$server" "$port")"
  api_ip="$(
    dig +time="$query_timeout" +tries=1 +short @"$server" -p "$port" \
      "$host" A 2>/dev/null |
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
        public_ipv4($0) { print; exit }
      '
  )"
  [ -n "$api_ip" ] || return 1
  http_status="$(
    curl -q --noproxy '*' --silent --show-error --output /dev/null \
      --connect-timeout 4 --max-time 10 --proto '=https' --tlsv1.2 \
      --header 'Authorization:' --header 'x-api-key:' \
      --resolve "${host}:443:${api_ip}" \
      --write-out '%{http_code}' \
      "https://${host}${endpoint_path}" 2>/dev/null || true
  )"
  case "$http_status" in
    401|403) return 0 ;;
    *) return 1 ;;
  esac
}

test_direct_encrypted_internet_reachability() {
  test_ai_endpoint_via_dns \
    "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" api.openai.com /v1/models ||
    test_ai_endpoint_via_dns \
      "$DNSCRYPT_ADDRESS" "$DNSCRYPT_PORT" api.anthropic.com /v1/models
}

test_direct_frontdoor_internet_reachability() {
  test_ai_endpoint_via_dns \
    "$FRONTDOOR_ADDRESS" "$FRONTDOOR_PORT" api.openai.com /v1/models ||
    test_ai_endpoint_via_dns \
      "$FRONTDOOR_ADDRESS" "$FRONTDOOR_PORT" api.anthropic.com /v1/models
}

dns_status_is_servfail() {
  local server="$1"
  local port="$2"
  local transport output query_timeout
  local -a transport_args

  query_timeout="$(dns_probe_timeout "$server" "$port")"
  for transport in udp tcp; do
    transport_args=()
    [ "$transport" = "tcp" ] && transport_args=(+tcp)
    output="$(
      dig "${transport_args[@]}" +time="$query_timeout" +tries=1 +noall +comments \
        @"$server" -p "$port" dnssec-failed.org A 2>/dev/null
    )" || return 1
    printf '%s\n' "$output" | grep -Eq 'status: SERVFAIL,' || return 1
  done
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

  output="$(dns_query_evidence "$server" "$port" "$transport" "$name")" || return 1
  printf '%s\n' "$output" | grep -Eq 'status: NOERROR,' || return 1
  printf '%s\n' "$output" |
    awk '
      $4 == "A" { seen = 1; if ($5 != "0.0.0.0") unexpected = 1 }
      END { exit !(seen && !unexpected) }
    '
}

dns_answer_has_only_public_ipv4() {
  local server="$1"
  local port="$2"
  local transport="$3"
  local name="$4"
  local output

  output="$(dns_query_evidence "$server" "$port" "$transport" "$name")" || return 1
  printf '%s\n' "$output" | grep -Eq 'status: NOERROR,' || return 1
  printf '%s\n' "$output" |
    awk '
      function public_ipv4(value, octets, count) {
        count = split(value, octets, ".")
        if (count != 4) return 0
        for (i = 1; i <= 4; i++) {
          if (octets[i] !~ /^[0-9]+$/ || octets[i] < 0 || octets[i] > 255) return 0
        }
        if (octets[1] == 0 || octets[1] == 10 || octets[1] == 127) return 0
        if (octets[1] == 169 && octets[2] == 254) return 0
        if (octets[1] == 172 && octets[2] >= 16 && octets[2] <= 31) return 0
        if (octets[1] == 192 && octets[2] == 168) return 0
        if (octets[1] >= 224) return 0
        return 1
      }
      $4 == "A" { seen = 1; if (!public_ipv4($5)) unexpected = 1 }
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

test_resolver_contract() {
  detect_active_network_service &&
    [ "$ACTIVE_SERVICE_RESOLVERS" = "$EXPECTED_RESOLVER" ]
}

safe_active_physical_service() {
  local service="$1"
  local interface="$2"
  local lower_service

  [[ "$interface" =~ ^en[0-9]+$ ]] || return 1
  [ -n "$service" ] || return 1
  case "$service" in
    *$'\n'*|*$'\r'*|*$'\t'*) return 1 ;;
  esac
  lower_service="${service:l}"
  case "$lower_service" in
    *vpn*|*tunnel*|*wireguard*|*tailscale*|*zerotier*|*cloudflare*|*captive*|*portal*)
      return 1
      ;;
  esac
}

dns_state_has_tunnel_resolver() {
  awk '
    function finish_resolver() {
      if (in_resolver && tunnel) found = 1
      tunnel = 0
    }
    /^[[:space:]]*resolver #[0-9]+[[:space:]]*$/ {
      finish_resolver()
      in_resolver = 1
      saw_resolver = 1
      next
    }
    /^[[:space:]]*resolver #[^[:space:]]+/ {
      finish_resolver()
      in_resolver = 0
      malformed = 1
      next
    }
    !in_resolver { next }
    /^[[:space:]]*if_index[[:space:]]*:/ {
      if ($0 ~ /\((utun|tun|tap|ppp|ipsec)[0-9]*\)[[:space:]]*$/) tunnel = 1
      else if ($0 !~ /^[[:space:]]*if_index[[:space:]]*:[[:space:]]*[0-9]+[[:space:]]*\([^()]+\)[[:space:]]*$/) malformed = 1
      next
    }
    /^[[:space:]]*interface[[:space:]]*:/ {
      if ($0 ~ /:[[:space:]]*(utun|tun|tap|ppp|ipsec)[0-9]*[[:space:]]*$/) tunnel = 1
      else if ($0 !~ /^[[:space:]]*interface[[:space:]]*:[[:space:]]*[[:alnum:]_.:-]+[[:space:]]*$/) malformed = 1
      next
    }
    END {
      finish_resolver()
      if (malformed || !saw_resolver) exit 2
      exit(found ? 0 : 1)
    }
  '
}

test_no_tunnel_dns_resolver() {
  local dns_state parser_rc

  dns_state="$(
    run_bounded "$SPLIT_TUNNEL_PROBE_TIMEOUT_SECONDS" /usr/sbin/scutil --dns 2>/dev/null
  )" || return 2
  printf '%s\n' "$dns_state" | dns_state_has_tunnel_resolver
  parser_rc=$?
  [ "$parser_rc" -eq 1 ]
}

resolver_snapshot_is_safe() {
  local snapshot="$1"
  local resolver
  local -a resolvers

  [ -z "$snapshot" ] && return 0
  resolvers=("${(@s:,:)snapshot}")
  [ ${#resolvers[@]} -gt 0 ] || return 1
  for resolver in "${resolvers[@]}"; do
    [[ "$resolver" =~ ^[0-9A-Fa-f:.]+$ ]] || return 1
  done
}

resolver_command_preauthorized() {
  local service="$1"
  local snapshot="$2"
  local -a resolver_args

  resolver_snapshot_is_safe "$snapshot" || return 1
  if [ -z "$snapshot" ]; then
    resolver_args=("Empty")
  else
    resolver_args=("${(@s:,:)snapshot}")
  fi
  sudo -n -l /usr/sbin/networksetup -setdnsservers \
    "$service" "${resolver_args[@]}" >/dev/null 2>&1
}

restore_resolver_snapshot() {
  local service="$1"
  local snapshot="$2"
  local resolver_output
  local -a resolver_args

  if [ -z "$snapshot" ]; then
    resolver_args=("Empty")
  else
    resolver_args=("${(@s:,:)snapshot}")
  fi
  resolver_output="$(
    sudo -n /usr/sbin/networksetup -setdnsservers \
      "$service" "${resolver_args[@]}" 2>&1
  )" || {
    log_human "CRITICAL=resolver rollback command failed service=${service} output=${resolver_output}"
    return 1
  }
  dscacheutil -flushcache >/dev/null 2>&1 || true
  detect_active_network_service || return 1
  [ "$ACTIVE_NETWORK_SERVICE" = "$service" ] &&
    [ "$ACTIVE_SERVICE_RESOLVERS" = "$snapshot" ]
}

repair_resolver_drift_for_active_physical_service() {
  local expected_service="$1"
  local expected_interface="$2"
  local resolver_output resolver_snapshot resolver_repaired=false

  safe_active_physical_service "$expected_service" "$expected_interface" || {
    log_human "ERROR=active resolver drift belongs to a non-physical, VPN, tunnel, or captive-portal-like service; no resolver mutation attempted"
    return 1
  }
  if ! test_no_tunnel_dns_resolver; then
    log_human "ERROR=tunnel DNS resolver detected or DNS resolver state could not be safely inspected; no resolver mutation attempted"
    return 1
  fi
  resolver_snapshot="${ACTIVE_SERVICE_RESOLVERS:-}"
  if ! resolver_snapshot_is_safe "$resolver_snapshot"; then
    log_human "ERROR=active resolver snapshot is not safely replayable; no resolver mutation attempted"
    return 1
  fi
  if ! resolver_command_preauthorized "$expected_service" "$resolver_snapshot"; then
    log_human "ERROR=exact rollback for the observed resolver snapshot is not preauthorized; no resolver mutation attempted"
    return 1
  fi
  if ! resolver_command_preauthorized "$expected_service" "$EXPECTED_RESOLVER"; then
    log_human "ERROR=exact 127.0.0.2 resolver repair command is not preauthorized; no resolver mutation attempted"
    return 1
  fi
  if ! prove_root_frontdoor_recovery_plane_direct; then
    log_human "ERROR=root-owned 127.0.0.2 recovery plane was not proven independently of the current system resolver"
    return 1
  fi

  detect_active_network_service || return 1
  [ "$ACTIVE_NETWORK_SERVICE" = "$expected_service" ] &&
    [ "$ACTIVE_ROUTE_INTERFACE" = "$expected_interface" ] &&
    safe_active_physical_service "$ACTIVE_NETWORK_SERVICE" "$ACTIVE_ROUTE_INTERFACE" ||
    return 1
  [ "$ACTIVE_SERVICE_RESOLVERS" = "$resolver_snapshot" ] || return 1
  if ! test_no_tunnel_dns_resolver ||
     ! prove_root_frontdoor_recovery_plane_direct; then
    log_human "ERROR=resolver repair preconditions changed immediately before mutation"
    return 1
  fi

  log_human "ACTION=restore sole loopback resolver on the already-resolved active physical service service=${expected_service} interface=${expected_interface}"
  detect_active_network_service &&
    [ "$ACTIVE_NETWORK_SERVICE" = "$expected_service" ] &&
    [ "$ACTIVE_ROUTE_INTERFACE" = "$expected_interface" ] &&
    safe_active_physical_service "$ACTIVE_NETWORK_SERVICE" "$ACTIVE_ROUTE_INTERFACE" ||
    return 1
  refuse_mutation_during_cutover || return $?
  if ! test_no_tunnel_dns_resolver; then
    log_human "ERROR=tunnel DNS resolver appeared or DNS resolver state became uninspectable immediately before resolver mutation; no resolver mutation attempted"
    return 1
  fi
  resolver_output="$(
    sudo -n /usr/sbin/networksetup -setdnsservers \
      "$expected_service" "$EXPECTED_RESOLVER" 2>&1
  )" || {
    log_human "ERROR=preauthorized exact resolver command failed output=${resolver_output}"
    return 1
  }
  dscacheutil -flushcache >/dev/null 2>&1 || true

  for _ in {1..4}; do
    if detect_active_network_service &&
       [ "$ACTIVE_NETWORK_SERVICE" = "$expected_service" ] &&
       [ "$ACTIVE_ROUTE_INTERFACE" = "$expected_interface" ] &&
       [ "$ACTIVE_SERVICE_RESOLVERS" = "$EXPECTED_RESOLVER" ] &&
       test_system_endpoint && test_system_api && test_internet_reachability; then
      resolver_repaired=true
      break
    fi
    bounded_sleep 1 || break
  done
  if $resolver_repaired; then
    log_human "RESOLVER_REPAIR=committed service=${expected_service} resolver=${EXPECTED_RESOLVER}"
    return 0
  fi

  log_human "RESOLVER_REPAIR=validation_failed ACTION=rollback service=${expected_service} snapshot=${resolver_snapshot:-automatic}"
  if restore_resolver_snapshot "$expected_service" "$resolver_snapshot"; then
    log_human "RESOLVER_ROLLBACK=verified service=${expected_service} snapshot=${resolver_snapshot:-automatic}"
  else
    log_human "CRITICAL=resolver rollback could not be verified service=${expected_service} snapshot=${resolver_snapshot:-automatic}"
  fi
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

  launch_state="$(launchctl print "system/${PF_GUARD_LABEL}" 2>/dev/null || true)"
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
    [ "$loaded_stderr" = "$PF_GUARD_LOG" ] &&
    { printf '%s\n' "$launch_state" | grep -Eq '^[[:space:]]*state = running$' ||
      printf '%s\n' "$launch_state" | grep -Eq '^[[:space:]]*last exit code = 0$'; }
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

test_pf_live_privileged() {
  local info nat_rules filter_rules
  local desired_rules expected_nat_rules expected_filter_rules
  local main_nat_rules main_filter_rules

  info="$(sudo -n /sbin/pfctl -s info 2>/dev/null)" || return 1
  main_nat_rules="$(sudo -n /sbin/pfctl -sn 2>/dev/null)" || return 1
  main_filter_rules="$(sudo -n /sbin/pfctl -sr 2>/dev/null)" || return 1
  nat_rules="$(sudo -n /sbin/pfctl -a "$PF_ANCHOR" -sn 2>/dev/null)" || return 1
  filter_rules="$(sudo -n /sbin/pfctl -a "$PF_ANCHOR" -sr 2>/dev/null)" || return 1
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
  output="$(dig "${transport_args[@]}" +time=1 +tries=1 @"$target" -p 53 "nlx-pf-selfheal-$$.invalid" A 2>&1)"
  probe_rc=$?
  end_epoch="$(date +%s)"
  elapsed=$(( end_epoch - start_epoch ))
  if printf '%s\n' "$output" | grep -Eq 'status: [A-Z0-9]+,'; then
    return 1
  fi
  [ "$probe_rc" -ne 0 ] && [ "$probe_rc" -ne 127 ] && [ "$elapsed" -le 2 ]
}

test_plaintext_block_behavior() {
  local route_interface ipv6_route_interface
  local ipv4_ok=false
  local ipv6_ok=false

  route_interface="$(route -n get "$PLAINTEXT_PROBE_TARGET" 2>/dev/null | awk '/interface:/ {print $2; exit}')"
  if [ -n "$route_interface" ] && [ "$route_interface" != "lo0" ] &&
     probe_dns_transport_blocked "$PLAINTEXT_PROBE_TARGET" "udp" &&
     probe_dns_transport_blocked "$PLAINTEXT_PROBE_TARGET" "tcp"; then
    ipv4_ok=true
  fi

  ipv6_route_interface="$(
    route -n get -inet6 "$PLAINTEXT_IPV6_PROBE_TARGET" 2>/dev/null |
      awk '/interface:/ {print $2; exit}'
  )"
  if [ -z "$ipv6_route_interface" ]; then
    ipv6_ok=true
  elif [ "$ipv6_route_interface" != "lo0" ] &&
       probe_dns_transport_blocked "$PLAINTEXT_IPV6_PROBE_TARGET" "udp" &&
       probe_dns_transport_blocked "$PLAINTEXT_IPV6_PROBE_TARGET" "tcp"; then
    ipv6_ok=true
  fi

  $ipv4_ok && $ipv6_ok
}

test_colima_bridge_dns_policy() {
  local route_interface

  route_interface="$(route -n get "$COLIMA_BRIDGE_ADDRESS" 2>/dev/null | awk '/interface:/ {print $2; exit}')"
  if [ "$route_interface" = "bridge100" ]; then
    return 0
  fi
  probe_dns_transport_blocked "$COLIMA_BRIDGE_ADDRESS" "udp" &&
    probe_dns_transport_blocked "$COLIMA_BRIDGE_ADDRESS" "tcp"
}

prove_root_frontdoor_recovery_plane_direct() {
  test_frontdoor_identity &&
    test_frontdoor_local_upstreams_trusted_or_nonanswering &&
    test_frontdoor_runtime &&
    dns_status_is_servfail "$FRONTDOOR_ADDRESS" "$FRONTDOOR_PORT" &&
    test_direct_frontdoor_internet_reachability || return 1

  pf_live_mode="unknown"
  test_pf_source_exact &&
    test_pf_guard &&
    test_pf_enable_owner &&
    test_pf_live_privileged &&
    test_plaintext_block_behavior &&
    test_colima_bridge_dns_policy
}

prove_encrypted_recovery_plane_now() {
  prove_root_frontdoor_recovery_plane_direct &&
    test_resolver_contract || return 1
  test_system_endpoint &&
    test_system_api &&
    test_internet_reachability
}

repair_privacy_services() {
  local dnscrypt_ready=false dnscrypt_internet_ready=false
  local coredns_ready=false system_ready=false
  local drifted_service drifted_interface

  USER_PRIVACY_FRONT_READY=false
  log_human "REPAIR_ORDER=root_frontdoor_then_dnscrypt_then_coredns_then_resolver_then_colima"

  if ! test_frontdoor_identity ||
     ! test_frontdoor_local_upstreams_trusted_or_nonanswering ||
     ! test_frontdoor_runtime; then
    log_human "ERROR=root-owned 127.0.0.2 front door is unavailable, non-canonical, or receiving answers from an untrusted local upstream; its system LaunchDaemon and local upstream state must recover before resolver or Colima mutation"
    return 1
  fi

  if ! test_dnscrypt_static_identity; then
    log_human "WARNING=dnscrypt DoH-only configuration or LaunchAgent contract is not canonical; refusing unsafe restart and retaining independent root DoT fallback"
  elif test_dnscrypt_process_identity && test_dnscrypt_runtime; then
    dnscrypt_ready=true
  else
    log_human "ACTION=repair dnscrypt-proxy before any Colima action"
    kickstart_agent "$DNSCRYPT_LABEL" "$DNSCRYPT_PLIST" || true
    bounded_sleep 2 || true
    if test_dnscrypt_identity && test_dnscrypt_runtime; then
      dnscrypt_ready=true
    else
      log_human "WARNING=dnscrypt-proxy did not recover; independent root DoT fallback remains the availability path"
    fi
  fi
  if $dnscrypt_ready && test_direct_encrypted_internet_reachability; then
    dnscrypt_internet_ready=true
  elif $dnscrypt_ready; then
    log_human "WARNING=dnscrypt-proxy answers locally but direct encrypted AI reachability is unproven; independent root DoT remains the availability path"
  fi

  if test_coredns_static_identity; then
    if test_coredns_process_identity && test_coredns_runtime; then
      coredns_ready=true
    else
      log_human "ACTION=repair canonical CoreDNS front before any Colima action"
      kickstart_agent "$COREDNS_LABEL" "$COREDNS_PLIST" || true
      bounded_sleep 2 || true
      if test_coredns_identity && test_coredns_runtime; then
        coredns_ready=true
      else
        log_human "WARNING=CoreDNS did not recover; retaining the root encrypted fallback"
      fi
    fi
  else
    log_human "WARNING=CoreDNS static contract is not canonical; no unsafe restart attempted; retaining the root encrypted fallback"
  fi

  if ! test_resolver_contract; then
    drifted_service="${ACTIVE_NETWORK_SERVICE:-}"
    drifted_interface="${ACTIVE_ROUTE_INTERFACE:-}"
    if [ -z "$drifted_service" ] || [ -z "$drifted_interface" ]; then
      log_human "ERROR=active default-route service mapping failed; no resolver mutation attempted"
      return 1
    fi
    log_human "RESOLVER_DRIFT=service=${drifted_service} interface=${drifted_interface} resolvers=${ACTIVE_SERVICE_RESOLVERS:-none}"
    repair_resolver_drift_for_active_physical_service \
      "$drifted_service" "$drifted_interface" || return 1
  fi
  for _ in {1..6}; do
    if test_system_endpoint && test_system_api && test_internet_reachability; then
      system_ready=true
      break
    fi
    bounded_sleep 2 || break
  done
  if ! $system_ready; then
    log_human "ERROR=system DNS through root-owned 127.0.0.2:53 is unavailable after frontdoor recovery selection"
    return 1
  fi
  pf_live_mode="unknown"
  if ! test_pf_source_exact || ! test_pf_guard || ! test_pf_enable_owner ||
     ! test_pf_live_privileged ||
     ! test_plaintext_block_behavior || ! test_colima_bridge_dns_policy; then
    log_human "ERROR=PF exact source, ordered attachments, root guard, enable-token owner/reference, whole live ruleset, or UDP/TCP off-loopback blocking is not proven"
    return 1
  fi
  if $dnscrypt_internet_ready && $coredns_ready; then
    USER_PRIVACY_FRONT_READY=true
  elif $dnscrypt_internet_ready; then
    log_human "FALLBACK_MODE=frontdoor-direct-dnscrypt ROOT_FRONTDOOR=proven INTERNET=preserved"
  else
    log_human "FALLBACK_MODE=frontdoor-independent-dot ROOT_FRONTDOOR=proven INTERNET=preserved USER_PRIVACY_FRONT=degraded"
  fi
  return 0
}

test_pihole_password_file() {
  local owner mode

  [ -f "$PIHOLE_PASSWORD_FILE" ] && [ ! -L "$PIHOLE_PASSWORD_FILE" ] &&
    [ -s "$PIHOLE_PASSWORD_FILE" ] || return 1
  owner="$(stat -f %Su "$PIHOLE_PASSWORD_FILE" 2>/dev/null || true)"
  mode="$(stat -f %Lp "$PIHOLE_PASSWORD_FILE" 2>/dev/null || true)"
  [ "$owner" = "$(id -un)" ] && [ "$mode" = "600" ]
}

pihole_container_id_by_name() {
  local container_id

  container_id="$(docker_colima inspect pihole --format '{{.Id}}' 2>/dev/null || true)"
  [[ "$container_id" =~ ^[a-f0-9]{64}$ ]] || return 1
  printf '%s' "$container_id"
}

test_pihole_static_contract() {
  local container_id="${1:-}"
  local image_ref image_id label restart_policy network_mode privileged read_only
  local cap_add cap_drop security_opt devices pid_mode ipc_mode userns_mode cgroupns_mode
  local extra_hosts dns_override dns_search dns_options links sysctls group_add
  local auto_remove publish_all_ports uts_mode runtime container_user entrypoint command
  local environment mounts port_bindings
  local expected_environment expected_mounts expected_port_bindings

  docker_colima info >/dev/null 2>&1 || return 1
  if [ -z "$container_id" ]; then
    container_id="$(pihole_container_id_by_name)" || return 1
  fi
  [[ "$container_id" =~ ^[a-f0-9]{64}$ ]] || return 1
  [ "$(docker_colima inspect "$container_id" --format '{{.Id}}' 2>/dev/null || true)" = "$container_id" ] ||
    return 1

  image_ref="$(docker_colima inspect "$container_id" --format '{{.Config.Image}}' 2>/dev/null || true)"
  image_id="$(docker_colima inspect "$container_id" --format '{{.Image}}' 2>/dev/null || true)"
  label="$(docker_colima inspect "$container_id" --format '{{index .Config.Labels "com.nextlevelapex.managed"}}' 2>/dev/null || true)"
  restart_policy="$(docker_colima inspect "$container_id" --format '{{.HostConfig.RestartPolicy.Name}}' 2>/dev/null || true)"
  network_mode="$(docker_colima inspect "$container_id" --format '{{.HostConfig.NetworkMode}}' 2>/dev/null || true)"
  privileged="$(docker_colima inspect "$container_id" --format '{{.HostConfig.Privileged}}' 2>/dev/null || true)"
  read_only="$(docker_colima inspect "$container_id" --format '{{.HostConfig.ReadonlyRootfs}}' 2>/dev/null || true)"
  cap_add="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.CapAdd}}' 2>/dev/null || true)"
  cap_drop="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.CapDrop}}' 2>/dev/null || true)"
  security_opt="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.SecurityOpt}}' 2>/dev/null || true)"
  devices="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.Devices}}' 2>/dev/null || true)"
  pid_mode="$(docker_colima inspect "$container_id" --format '{{.HostConfig.PidMode}}' 2>/dev/null || true)"
  ipc_mode="$(docker_colima inspect "$container_id" --format '{{.HostConfig.IpcMode}}' 2>/dev/null || true)"
  userns_mode="$(docker_colima inspect "$container_id" --format '{{.HostConfig.UsernsMode}}' 2>/dev/null || true)"
  cgroupns_mode="$(docker_colima inspect "$container_id" --format '{{.HostConfig.CgroupnsMode}}' 2>/dev/null || true)"
  extra_hosts="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.ExtraHosts}}' 2>/dev/null || true)"
  dns_override="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.Dns}}' 2>/dev/null || true)"
  dns_search="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.DnsSearch}}' 2>/dev/null || true)"
  dns_options="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.DnsOptions}}' 2>/dev/null || true)"
  links="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.Links}}' 2>/dev/null || true)"
  sysctls="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.Sysctls}}' 2>/dev/null || true)"
  group_add="$(docker_colima inspect "$container_id" --format '{{json .HostConfig.GroupAdd}}' 2>/dev/null || true)"
  auto_remove="$(docker_colima inspect "$container_id" --format '{{.HostConfig.AutoRemove}}' 2>/dev/null || true)"
  publish_all_ports="$(docker_colima inspect "$container_id" --format '{{.HostConfig.PublishAllPorts}}' 2>/dev/null || true)"
  uts_mode="$(docker_colima inspect "$container_id" --format '{{.HostConfig.UTSMode}}' 2>/dev/null || true)"
  runtime="$(docker_colima inspect "$container_id" --format '{{.HostConfig.Runtime}}' 2>/dev/null || true)"
  container_user="$(docker_colima inspect "$container_id" --format '{{.Config.User}}' 2>/dev/null || true)"
  entrypoint="$(docker_colima inspect "$container_id" --format '{{json .Config.Entrypoint}}' 2>/dev/null || true)"
  command="$(docker_colima inspect "$container_id" --format '{{json .Config.Cmd}}' 2>/dev/null || true)"
  environment="$(
    docker_colima inspect "$container_id" \
      --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null |
      awk 'NF' | LC_ALL=C sort
  )"
  mounts="$(docker_colima inspect "$container_id" --format \
    '{{range .Mounts}}{{if eq .Type "volume"}}{{printf "volume|%s|%s|%t\n" .Name .Destination .RW}}{{else}}{{printf "bind|%s|%s|%t\n" .Source .Destination .RW}}{{end}}{{end}}' \
    2>/dev/null | awk 'NF' | LC_ALL=C sort)"
  # shellcheck disable=SC2016
  port_bindings="$(docker_colima inspect "$container_id" --format \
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
  local container_id="${1:-}"
  local output

  if [ -z "$container_id" ]; then
    container_id="$(pihole_container_id_by_name)" || return 1
  fi
  output="$(docker_colima exec "$container_id" dig +time=2 +tries=1 +short @127.0.0.1 -p 53 version.bind CH TXT 2>/dev/null || true)"
  printf '%s' "$output" | grep -Fq 'dnsmasq-pi-hole'
}

test_pihole_internal_dns() {
  local container_id="$1"
  local transport output probe_rc
  local -a transport_args

  # Probe the listener inside the container without its encrypted upstream or
  # the VM bridge. Only dig's explicit no-response exit proves local DNS failure;
  # Docker/exec errors, deadlines, and unexpected identities remain unproven.
  for transport in udp tcp; do
    transport_args=()
    [ "$transport" = "tcp" ] && transport_args=(+tcp)
    output="$(docker_colima exec "$container_id" dig "${transport_args[@]}" \
      +time=2 +tries=1 +short @127.0.0.1 -p 53 version.bind CH TXT 2>/dev/null)"
    probe_rc=$?
    [ "$probe_rc" -eq 9 ] && return 1
    [ "$probe_rc" -eq 0 ] || return 2
    printf '%s' "$output" | grep -Fq 'dnsmasq-pi-hole' || return 2
  done
  return 0
}

test_pihole_contract() {
  local container_id="${1:-}"
  local health upstream

  colima_bounded status >/dev/null 2>&1 || return 1
  if [ -z "$container_id" ]; then
    container_id="$(pihole_container_id_by_name)" || return 1
  fi
  test_pihole_static_contract "$container_id" || return 1
  [ "$(docker_colima inspect "$container_id" --format '{{.State.Running}}' 2>/dev/null || true)" = "true" ] ||
    return 1
  health="$(docker_colima inspect "$container_id" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || true)"
  upstream="$(normalize_upstreams "$(docker_colima exec "$container_id" pihole-FTL --config dns.upstreams 2>/dev/null || true)")"

  [ "$health" = "healthy" ] &&
    [ "$upstream" = "$EXPECTED_PIHOLE_UPSTREAM" ] &&
    dns_a_answer "$PRIMARY_ADDRESS" "$PRIMARY_PORT" "udp" &&
    dns_a_answer "$PRIMARY_ADDRESS" "$PRIMARY_PORT" "tcp" &&
    test_pihole_identity "$container_id"
}

test_system_pihole_correlation() {
  local container_id="${1:-}"
  local entries probe_name

  if [ -z "$container_id" ]; then
    container_id="$(pihole_container_id_by_name)" || return 1
  fi
  probe_name="nlx-selfheal-$(date +%s)-$$.example.com"
  dscacheutil -q host -a name "$probe_name" >/dev/null 2>&1 || true
  for _ in {1..5}; do
    entries="$(docker_colima exec "$container_id" grep -aF "$probe_name" /var/log/pihole/pihole.log 2>/dev/null || true)"
    if printf '%s\n' "$entries" | grep -aFq "query[A] ${probe_name} from" &&
       printf '%s\n' "$entries" | grep -aFq "forwarded ${probe_name} to"; then
      return 0
    fi
    bounded_sleep 1 || return 1
  done
  return 1
}

test_local_private_path() {
  local container_id

  container_id="$(pihole_container_id_by_name)" || return 1
  test_dnscrypt_identity &&
    test_dnscrypt_runtime &&
    test_direct_encrypted_internet_reachability &&
    test_coredns_identity &&
    test_coredns_runtime &&
    prove_encrypted_recovery_plane_now &&
    launchctl print "gui/$(id -u)/${COLIMA_LABEL}" >/dev/null 2>&1 &&
    test_pihole_contract "$container_id" &&
    test_system_pihole_correlation "$container_id" &&
    test_pihole_filtering &&
    [ "$(pihole_container_id_by_name)" = "$container_id" ]
}

refuse_mutation_during_cutover() {
  if [ -e "$CUTOVER_SENTINEL" ] && test_cutover_lease; then
    log_human "MUTATION_REFUSED=live canonical DNS cutover lease appeared"
    return 75
  fi
  return 0
}

mode_budget_available() {
  local mode="$1"
  local now_epoch="$2"

  refresh_mode_budget "$mode" "$now_epoch" || return 1
  if [ "$mode_attempts" -ge "$mode_attempt_limit" ]; then
    mutation_refusal_detail="${mode} attempt limit ${mode_attempt_limit} reached within ${mode_window_seconds}s"
    return 1
  fi
  if [ "$mode_mutation_last_attempt" -gt "$now_epoch" ] ||
     { [ "$mode_mutation_last_attempt" -gt 0 ] &&
       [ $(( now_epoch - mode_mutation_last_attempt )) -lt "$mode_cooldown_seconds" ]; }; then
    mutation_refusal_detail="${mode} is within ${mode_cooldown_seconds}s cooldown"
    return 1
  fi
}

mutation_preflight() {
  local mode="$1"
  local now_epoch

  if ! worker_deadline_ok; then
    mutation_refusal_detail="absolute self-heal deadline expired before ${mode} preflight"
    return 1
  fi
  if ! test_dnscrypt_identity || ! test_dnscrypt_runtime ||
     ! test_direct_encrypted_internet_reachability ||
     ! test_coredns_identity || ! test_coredns_runtime ||
     ! prove_encrypted_recovery_plane_now; then
    mutation_refusal_detail="user privacy front or independent root recovery proof failed before ${mode} preflight"
    return 1
  fi
  refuse_mutation_during_cutover || {
    mutation_refusal_detail="live canonical cutover lease excludes ${mode} mutation"
    return 1
  }
  load_state
  now_epoch="$(date +%s)"
  mode_budget_available "$mode" "$now_epoch" || return 1
}

commit_mutation_attempt() {
  local mode="$1"
  local now_epoch

  if $MUTATION_ATTEMPT_COMMITTED; then
    mutation_refusal_detail="${mode} mutation attempt was already committed in this worker"
    return 70
  fi
  if ! worker_deadline_ok; then
    mutation_refusal_detail="absolute self-heal deadline expired immediately before ${mode} mutation"
    return 1
  fi
  load_state
  now_epoch="$(date +%s)"
  mode_budget_available "$mode" "$now_epoch" || return 1
  if ! test_dnscrypt_identity || ! test_dnscrypt_runtime ||
     ! test_direct_encrypted_internet_reachability ||
     ! test_coredns_identity || ! test_coredns_runtime ||
     ! prove_encrypted_recovery_plane_now; then
    mutation_refusal_detail="user privacy front or independent root recovery proof changed immediately before ${mode} mutation"
    return 1
  fi
  if ! worker_deadline_ok; then
    mutation_refusal_detail="absolute self-heal deadline expired during final ${mode} recovery proof"
    return 1
  fi
  refuse_mutation_during_cutover || {
    mutation_refusal_detail="live canonical cutover lease excludes ${mode} mutation"
    return 1
  }
  if [ "$mode_window_started" -eq 0 ]; then
    mode_window_started="$now_epoch"
  fi
  mode_attempts=$(( mode_attempts + 1 ))
  mode_mutation_last_attempt="$now_epoch"
  save_mode_budget "$mode" || return 1
  last_attempt="$now_epoch"
  last_result="in_progress"
  last_mode="$mode"
  write_state || {
    mutation_refusal_detail="failed to persist ${mode} mutation authorization"
    return 1
  }
  MUTATION_ATTEMPT_COMMITTED=true
}

run_repair_mutation() {
  local mode="$1"
  local action="$2"
  shift 2

  log_human "ACTION_PENDING=${action}"
  if ! $MUTATION_ATTEMPT_COMMITTED; then
    commit_mutation_attempt "$mode" || return $?
  else
    if ! worker_deadline_ok; then
      mutation_refusal_detail="absolute self-heal deadline expired before follow-up ${mode} mutation"
      return 124
    fi
    if ! test_dnscrypt_identity || ! test_dnscrypt_runtime ||
       ! test_direct_encrypted_internet_reachability ||
       ! test_coredns_identity || ! test_coredns_runtime ||
       ! prove_encrypted_recovery_plane_now; then
      mutation_refusal_detail="user privacy front or independent root recovery proof changed immediately before follow-up ${mode} mutation"
      return 1
    fi
    if ! worker_deadline_ok; then
      mutation_refusal_detail="absolute self-heal deadline expired during follow-up ${mode} recovery proof"
      return 124
    fi
    refuse_mutation_during_cutover || {
      mutation_refusal_detail="live canonical cutover lease excludes follow-up ${mode} mutation"
      return 75
    }
  fi
  log_human "ACTION=${action}"
  "$@" >> "$HUMAN_LOG" 2>&1
}

start_existing_profile() {
  local mode="$1"
  local uid

  uid="$(id -u)"
  if launchctl print "gui/${uid}/${COLIMA_LABEL}" >/dev/null 2>&1; then
    run_repair_mutation "$mode" "kickstart registered Colima LaunchAgent" \
      launchctl kickstart -k "gui/${uid}/${COLIMA_LABEL}"
    return
  fi
  if command -v brew >/dev/null 2>&1; then
    run_repair_mutation "$mode" "install and start persistent Colima Homebrew service" \
      brew_colima_bounded start
    return
  fi
  cd "$HOME" || return 1
  run_repair_mutation "$mode" "start existing Colima profile without changing DNS" \
    colima_bounded start
}

restart_running_profile() {
  local mode="$1"
  local stopped=false stop_rc

  if command -v brew >/dev/null 2>&1; then
    run_repair_mutation "$mode" \
      "unload Colima service before graceful VM restart after encrypted recovery-plane preflight" \
      brew_colima_bounded stop
    stop_rc=$?
    $MUTATION_ATTEMPT_COMMITTED || return "$stop_rc"
  fi
  for _ in {1..10}; do
    if colima_bounded list --json 2>/dev/null | grep -Fq '"status":"Stopped"'; then
      stopped=true
      break
    fi
    bounded_sleep 2 || return 124
  done
  if ! $stopped; then
    run_repair_mutation "$mode" \
      "gracefully stop running profile whose Docker endpoint is unavailable" \
      colima_bounded stop || return $?
  fi
  colima_bounded list --json 2>/dev/null | grep -Fq '"status":"Stopped"' || return 1
  start_existing_profile "$mode"
}

repair_orphaned_vz() {
  local mode="$1"
  local stale_pid stale_command process_name stop_rc

  log_human "EXACT_FAILURE_SIGNATURE=confirmed"
  if [ ! -f "$VZ_PID_FILE" ] || [ -L "$VZ_PID_FILE" ]; then
    log_human "ERROR=vz.pid is absent, non-regular, or a symlink; refusing mutation"
    return 77
  fi
  if [ "$(stat -f %Su "$VZ_PID_FILE" 2>/dev/null || true)" != "$(id -un)" ]; then
    log_human "ERROR=vz.pid is not owned by the current user; refusing mutation"
    return 77
  fi
  stale_pid="$(tr -d '[:space:]' < "$VZ_PID_FILE")"
  if ! [[ "$stale_pid" =~ ^[0-9]+$ ]]; then
    log_human "ERROR=vz.pid does not contain a numeric PID; refusing mutation"
    return 77
  fi
  for process_name in limactl lima-hostagent lima-driver-vz; do
    if pgrep -x "$process_name" >/dev/null 2>&1; then
      log_human "ERROR=active ${process_name} detected; refusing PID mutation"
      return 77
    fi
  done
  stale_command="$(ps -p "$stale_pid" -o command= 2>/dev/null || true)"
  if printf '%s' "$stale_command" | grep -Eiq '(^|/)(limactl|lima-hostagent|lima-driver-vz)( |$)'; then
    log_human "ERROR=vz.pid points to a Lima process; refusing mutation"
    return 77
  fi

  run_repair_mutation "$mode" "stop Colima daemon for proven orphaned-vz repair" \
    colima_bounded daemon stop default
  stop_rc=$?
  $MUTATION_ATTEMPT_COMMITTED || return "$stop_rc"
  colima_bounded daemon status default >/dev/null 2>&1 && return 1
  for process_name in limactl lima-hostagent lima-driver-vz; do
    pgrep -x "$process_name" >/dev/null 2>&1 && return 77
  done
  [ -f "$VZ_PID_FILE" ] &&
    [ "$(tr -d '[:space:]' < "$VZ_PID_FILE")" = "$stale_pid" ] || return 77
  stale_command="$(ps -p "$stale_pid" -o command= 2>/dev/null || true)"
  printf '%s' "$stale_command" | grep -Eiq '(^|/)(limactl|lima-hostagent|lima-driver-vz)( |$)' && return 77

  if [ -f "$VZ_BACKUP_FILE" ]; then
    log_human "REPLACING_BOUNDED_BACKUP=$VZ_BACKUP_FILE old_sha256=$(shasum -a 256 "$VZ_BACKUP_FILE" | awk '{print $1}')"
  fi
  run_repair_mutation "$mode" "move proven-stale vz.pid to bounded reversible backup" \
    mv -f "$VZ_PID_FILE" "$VZ_BACKUP_FILE" || return $?
  log_human "BACKUP=$VZ_BACKUP_FILE sha256=$(shasum -a 256 "$VZ_BACKUP_FILE" | awk '{print $1}')"
  start_existing_profile "$mode"
}

prepare_pihole_mutation_target() {
  local mode="$1"
  local running health internal_dns_rc

  pihole_mutation_id="$(pihole_container_id_by_name)" || return 1
  test_pihole_static_contract "$pihole_mutation_id" || return 1
  running="$(
    docker_colima inspect "$pihole_mutation_id" \
      --format '{{.State.Running}}' 2>/dev/null || true
  )"
  health="$(
    docker_colima inspect "$pihole_mutation_id" \
      --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
      2>/dev/null || true
  )"
  case "$mode" in
    pihole_stopped)
      [ "$running" != "true" ] || return 1
      ;;
    pihole_unhealthy)
      [ "$running" = "true" ] && [ "$health" = "unhealthy" ] || return 1
      test_pihole_internal_dns "$pihole_mutation_id"
      internal_dns_rc=$?
      [ "$internal_dns_rc" -eq 1 ] || return 1
      ;;
    pihole_path_unhealthy)
      [ "$running" = "true" ] && [ "$health" = "healthy" ] || return 1
      test_pihole_internal_dns "$pihole_mutation_id"
      internal_dns_rc=$?
      [ "$internal_dns_rc" -eq 1 ] || return 1
      ;;
    *)
      return 1
      ;;
  esac
  [ "$(pihole_container_id_by_name)" = "$pihole_mutation_id" ]
}

classify_repair_mode() {
  local colima_status_ready=false
  local docker_status_ready=false
  local colima_list lima_list pihole_health pihole_id pihole_running internal_dns_rc

  colima_bounded status >/dev/null 2>&1 && colima_status_ready=true
  docker_colima info >/dev/null 2>&1 && docker_status_ready=true
  if $colima_status_ready && ! $docker_status_ready; then
    printf '%s' "running_no_docker"
    return 0
  fi
  if $colima_status_ready && $docker_status_ready; then
    pihole_id="$(pihole_container_id_by_name || true)"
    if [ -z "$pihole_id" ]; then
      printf '%s' "not_applicable"
      return 1
    fi
    if ! test_pihole_static_contract "$pihole_id"; then
      printf '%s' "spec_drift"
      return 0
    fi
    if ! launchctl print "gui/$(id -u)/${COLIMA_LABEL}" >/dev/null 2>&1; then
      printf '%s' "missing_persistence"
      return 0
    fi
    pihole_running="$(docker_colima inspect "$pihole_id" --format '{{.State.Running}}' 2>/dev/null || true)"
    if [ "$pihole_running" != "true" ]; then
      printf '%s' "pihole_stopped"
      return 0
    fi
    pihole_health="$(docker_colima inspect "$pihole_id" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || true)"
    test_pihole_internal_dns "$pihole_id"
    internal_dns_rc=$?
    if [ "$internal_dns_rc" -eq 1 ]; then
      if [ "$pihole_health" = "unhealthy" ]; then
        printf '%s' "pihole_unhealthy"
      elif [ "$pihole_health" = "healthy" ]; then
        # Retain the existing bounded budget for a healthy container whose
        # own DNS listener failed. External path checks cannot select it.
        printf '%s' "pihole_path_unhealthy"
      else
        printf '%s' "pihole_internal_unproven"
      fi
      return 0
    elif [ "$internal_dns_rc" -ne 0 ]; then
      printf '%s' "pihole_internal_unproven"
      return 0
    fi
    if [ "$pihole_health" != "healthy" ]; then
      printf '%s' "pihole_healthcheck_unproven"
      return 0
    fi
    if [ "$pihole_health" = "healthy" ]; then
      if ! test_pihole_contract "$pihole_id"; then
        printf '%s' "pihole_bridge_unproven"
        return 0
      fi
      if ! test_system_pihole_correlation "$pihole_id"; then
        printf '%s' "system_correlation_unproven"
        return 0
      fi
      if ! test_pihole_filtering; then
        printf '%s' "filtering_unproven"
        return 0
      fi
    fi
    printf '%s' "not_applicable"
    return 1
  fi

  colima_list="$(colima_bounded list --json 2>&1 || true)"
  if printf '%s' "$colima_list" | grep -Fq '"status":"Stopped"'; then
    printf '%s' "stopped"
    return 0
  fi
  if printf '%s' "$colima_list" | grep -Fq '"status":"Broken"'; then
    lima_list="$(limactl_bounded list 2>&1 || true)"
    if printf '%s' "$lima_list" | grep -Fq 'vz driver is running but host agent is not'; then
      printf '%s' "orphaned_vz"
      return 0
    fi
  fi
  printf '%s' "not_applicable"
  return 1
}

verify_recovery() {
  local ready=false

  for _ in {1..24}; do
    if colima_bounded status >/dev/null 2>&1 && docker_colima info >/dev/null 2>&1; then
      if test_local_private_path; then
        ready=true
        break
      fi
    fi
    bounded_sleep 5 || break
  done

  capture_command "colima_status_after" colima_bounded status --json
  capture_command "docker_after" docker_colima info --format 'server={{.ServerVersion}} containers={{.Containers}} running={{.ContainersRunning}}'
  capture_command "pihole_after" docker_colima inspect pihole --format 'running={{.State.Running}} health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}'
  capture_command "pihole_udp_bindings_after" docker_colima port pihole 53/udp
  capture_command "pihole_tcp_bindings_after" docker_colima port pihole 53/tcp
  capture_command "pihole_upstream_after" docker_colima exec pihole pihole-FTL --config dns.upstreams
  capture_command "coredns_udp_after" dig +time=2 +tries=1 @"$COREDNS_ADDRESS" -p "$COREDNS_PORT" example.com A
  capture_command "coredns_tcp_after" dig +tcp +time=2 +tries=1 @"$COREDNS_ADDRESS" -p "$COREDNS_PORT" example.com A
  capture_command "dnscrypt_udp_after" dig +time=2 +tries=1 @"$DNSCRYPT_ADDRESS" -p "$DNSCRYPT_PORT" example.com A
  capture_command "dnscrypt_tcp_after" dig +tcp +time=2 +tries=1 @"$DNSCRYPT_ADDRESS" -p "$DNSCRYPT_PORT" example.com A

  $ready
}

# shellcheck disable=SC2317
worker_release_owner() {
  if [ -n "$WORKER_DEADLINE_PID" ]; then
    kill "$WORKER_DEADLINE_PID" 2>/dev/null || true
    wait "$WORKER_DEADLINE_PID" 2>/dev/null || true
    WORKER_DEADLINE_PID=""
  fi
  rm -f "$WORKER_LOCK_OWNER_FILE"
}

worker_deadline_exceeded() {
  trap - TERM
  load_state
  last_attempt="$(date +%s)"
  last_mode="$repair_mode"
  last_result="failed"
  failure_count=$(( failure_count + 1 ))
  write_state
  log_human "WORKER_RESULT=failed DETAIL=total self-heal deadline ${WORKER_MAX_SECONDS}s exceeded"
  emit_event "selfheal_worker_result" "failed" \
    "total self-heal deadline ${WORKER_MAX_SECONDS}s exceeded"
  printf 'SELFHEAL_RESULT=failed\n'
  exit 124
}

arm_worker_deadline() {
  local worker_pid="$$"
  local remaining

  remaining="$(worker_deadline_remaining)" || return 124
  (
    trap - EXIT HUP INT TERM
    /bin/sleep "$remaining"
    kill -TERM "$worker_pid" 2>/dev/null || true
  ) &
  WORKER_DEADLINE_PID=$!
}

worker_result_and_exit() {
  local result="$1"
  local detail="$2"
  local code="$3"

  load_state
  last_attempt="$(date +%s)"
  last_mode="$repair_mode"
  case "$result" in
    recovered)
      if ! worker_deadline_ok || ! test_local_private_path; then
        result="failed"
        detail="final local-private proof including UDP/TCP filtering failed; no recovery claim was emitted"
        code=1
      fi
      ;;
    fallback_safe_repair_failed)
      if ! prove_encrypted_recovery_plane_now; then
        result="failed"
        detail="final encrypted recovery-plane proof failed; no safe recovery claim was emitted"
        code=1
      fi
      ;;
  esac
  last_result="$result"
  if [ "$result" = "recovered" ]; then
    failure_count=0
  else
    failure_count=$(( failure_count + 1 ))
  fi
  write_state
  log_human "WORKER_RESULT=${result} DETAIL=${detail}"
  emit_event "selfheal_worker_result" "$result" "$detail"
  printf 'SELFHEAL_RESULT=%s\n' "$result"
  exit "$code"
}

process_start_epoch() {
  local pid="$1"
  local lstart

  lstart="$(LC_ALL=C ps -p "$pid" -o lstart= 2>/dev/null || true)"
  LC_ALL=C date -j -f '%a %b %e %T %Y' "$lstart" '+%s' 2>/dev/null || true
}

write_owner_metadata() {
  local owner_file="$1"
  local started_epoch="$2"
  local stage="${owner_file}.tmp.$$"

  [ ! -e "$stage" ] && [ ! -L "$stage" ] || return 1
  if ! printf 'pid=%s\nstarted_epoch=%s\n' "$$" "$started_epoch" > "$stage" ||
     ! chmod 600 "$stage" ||
     ! mv -f "$stage" "$owner_file"; then
    rm -f "$stage"
    return 1
  fi
}

read_worker_owner() {
  local key value seen_pid=0 seen_started=0 line_count=0

  worker_owner_pid=""
  worker_owner_started=""
  [ -f "$WORKER_LOCK_OWNER_FILE" ] && [ ! -L "$WORKER_LOCK_OWNER_FILE" ] ||
    return 1
  [ "$(stat -f %Su "$WORKER_LOCK_OWNER_FILE" 2>/dev/null || true)" = "$(id -un)" ] &&
    [ "$(stat -f %Lp "$WORKER_LOCK_OWNER_FILE" 2>/dev/null || true)" = "600" ] ||
    return 1
  while IFS='=' read -r key value; do
    line_count=$(( line_count + 1 ))
    case "$key" in
      pid)
        [ "$seen_pid" -eq 0 ] || return 1
        worker_owner_pid="$value"
        seen_pid=1
        ;;
      started_epoch)
        [ "$seen_started" -eq 0 ] || return 1
        worker_owner_started="$value"
        seen_started=1
        ;;
      *) return 1 ;;
    esac
  done < "$WORKER_LOCK_OWNER_FILE"
  [ "$line_count" -eq 2 ] &&
    [[ "$worker_owner_pid" =~ ^[0-9]+$ ]] &&
    [[ "$worker_owner_started" =~ ^[0-9]+$ ]]
}

worker_owner_is_active() {
  local actual_start command

  read_worker_owner || return 1
  kill -0 "$worker_owner_pid" 2>/dev/null || return 1
  actual_start="$(process_start_epoch "$worker_owner_pid")"
  [ "$actual_start" = "$worker_owner_started" ] || return 1
  command="$(ps -p "$worker_owner_pid" -o command= 2>/dev/null || true)"
  printf '%s' "$command" | grep -Fq 'dns-stack-selfheal.sh --worker'
}

run_worker() {
  local requested_mode="$1"
  local current_mode latest_mode action_rc worker_started
  local pihole_mutation_id=""

  repair_mode="$requested_mode"
  worker_started="$(process_start_epoch "$$")"
  [[ "$worker_started" =~ ^[0-9]+$ ]] || exit 70
  write_owner_metadata "$WORKER_LOCK_OWNER_FILE" "$worker_started" || exit 73
  trap worker_release_owner EXIT
  trap worker_deadline_exceeded TERM
  arm_worker_deadline || worker_deadline_exceeded

  log_human "WORKER_START mode=${repair_mode} pid=$$ deadline_epoch=${WORKER_DEADLINE_EPOCH}"
  if ! refuse_mutation_during_cutover; then
    worker_result_and_exit "cutover_deferred" \
      "live canonical cutover lease appeared before worker preflight; no mutation was attempted" 0
  fi
  if ! repair_privacy_services; then
    worker_result_and_exit "failed" "encrypted fallback ceased to be safe; Colima repair was not attempted" 1
  fi
  if test_local_private_path; then
    worker_result_and_exit "recovered" "private Pi-hole path recovered before worker mutation was needed" 0
  fi
  if ! $USER_PRIVACY_FRONT_READY; then
    worker_result_and_exit "fallback_safe_repair_failed" \
      "user CoreDNS or dnscrypt-proxy did not recover; independent root DoT remains proven and no Colima/Pi-hole mutation was attempted" 0
  fi

  current_mode="$(classify_repair_mode || true)"
  if [ "$current_mode" != "$requested_mode" ]; then
    if test_local_private_path; then
      worker_result_and_exit "recovered" "private Pi-hole path recovered while state changed" 0
    fi
    worker_result_and_exit "fallback_safe_repair_failed" \
      "Colima state changed from ${requested_mode} to ${current_mode}; encrypted fallback remains active" 0
  fi

  case "$repair_mode" in
    stopped)
      if ! mutation_preflight "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; stopped-profile start was not attempted and encrypted fallback remains active" 0
      fi
      latest_mode="$(classify_repair_mode || true)"
      if [ "$latest_mode" != "$repair_mode" ]; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Colima state changed from ${repair_mode} to ${latest_mode} during target preparation; stopped-profile start was not attempted and no attempt was consumed" 0
      fi
      start_existing_profile "$repair_mode"
      action_rc=$?
      if ! $MUTATION_ATTEMPT_COMMITTED; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; stopped-profile start was not attempted and encrypted fallback remains active" 0
      fi
      ;;
    running_no_docker)
      if ! mutation_preflight "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; Colima restart was not attempted and encrypted fallback remains active" 0
      fi
      latest_mode="$(classify_repair_mode || true)"
      if [ "$latest_mode" != "$repair_mode" ]; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Colima state changed from ${repair_mode} to ${latest_mode} during target preparation; restart was not attempted and no attempt was consumed" 0
      fi
      restart_running_profile "$repair_mode"
      action_rc=$?
      if ! $MUTATION_ATTEMPT_COMMITTED; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; Colima restart was not attempted and encrypted fallback remains active" 0
      fi
      ;;
    orphaned_vz)
      if ! mutation_preflight "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; orphaned-vz repair was not attempted and encrypted fallback remains active" 0
      fi
      latest_mode="$(classify_repair_mode || true)"
      if [ "$latest_mode" != "$repair_mode" ]; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Colima state changed from ${repair_mode} to ${latest_mode} during target preparation; orphaned-vz repair was not attempted and no attempt was consumed" 0
      fi
      repair_orphaned_vz "$repair_mode"
      action_rc=$?
      if ! $MUTATION_ATTEMPT_COMMITTED; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; orphaned-vz repair was not attempted and encrypted fallback remains active" 0
      fi
      ;;
    missing_persistence)
      if ! mutation_preflight "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; persistence repair was not attempted and encrypted fallback remains active" 0
      fi
      latest_mode="$(classify_repair_mode || true)"
      if [ "$latest_mode" != "$repair_mode" ]; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Colima state changed from ${repair_mode} to ${latest_mode} during target preparation; persistence repair was not attempted and no attempt was consumed" 0
      fi
      run_repair_mutation "$repair_mode" \
        "register persistent Colima Homebrew service" brew_colima_bounded start
      action_rc=$?
      if ! $MUTATION_ATTEMPT_COMMITTED; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; persistence repair was not attempted and encrypted fallback remains active" 0
      fi
      ;;
    pihole_stopped)
      if ! mutation_preflight "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; Pi-hole start was not attempted and encrypted fallback remains active" 0
      fi
      if ! prepare_pihole_mutation_target "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Pi-hole identity, stopped state, or immutable specification changed before start; no container mutation was attempted and encrypted fallback remains active" 0
      fi
      run_repair_mutation "$repair_mode" "start existing stopped Pi-hole container" \
        docker_colima start "$pihole_mutation_id"
      action_rc=$?
      if ! $MUTATION_ATTEMPT_COMMITTED; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; Pi-hole start was not attempted and encrypted fallback remains active" 0
      fi
      ;;
    pihole_unhealthy)
      if ! mutation_preflight "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; unhealthy Pi-hole restart was not attempted and encrypted fallback remains active" 0
      fi
      if ! prepare_pihole_mutation_target "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Pi-hole identity, unhealthy state, or immutable specification changed before restart; no container mutation was attempted and encrypted fallback remains active" 0
      fi
      run_repair_mutation "$repair_mode" "restart existing unhealthy Pi-hole container" \
        docker_colima restart "$pihole_mutation_id"
      action_rc=$?
      if ! $MUTATION_ATTEMPT_COMMITTED; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; unhealthy Pi-hole restart was not attempted and encrypted fallback remains active" 0
      fi
      ;;
    pihole_path_unhealthy)
      latest_mode="$(classify_repair_mode || true)"
      if [ "$latest_mode" != "pihole_path_unhealthy" ]; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Pi-hole path or filtering failure changed before authorization; no container mutation was attempted and encrypted fallback remains active" 0
      fi
      if ! mutation_preflight "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; Pi-hole path restart was not attempted and encrypted fallback remains active" 0
      fi
      if ! prepare_pihole_mutation_target "$repair_mode"; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "Pi-hole path or filtering failure, immutable specification, or exact container identity changed immediately before bounded restart; no container mutation was attempted and encrypted fallback remains active" 0
      fi
      run_repair_mutation "$repair_mode" \
        "bounded restart of exact running Pi-hole container after proven in-container DNS failure" \
        docker_colima restart "$pihole_mutation_id"
      action_rc=$?
      if ! $MUTATION_ATTEMPT_COMMITTED; then
        worker_result_and_exit "fallback_safe_repair_failed" \
          "${mutation_refusal_detail}; Pi-hole path restart was not attempted and encrypted fallback remains active" 0
      fi
      ;;
    *)
      worker_result_and_exit "fallback_safe_repair_failed" \
        "Colima state is not safely repairable; encrypted fallback remains active" 0
      ;;
  esac
  log_human "ACTION_EXIT_CODE=${action_rc}"
  if [ "$action_rc" -eq 0 ] && verify_recovery; then
    worker_result_and_exit "recovered" \
      "existing Colima profile and Pi-hole primary recovered; encrypted recovery plane passed the immediate final proof" 0
  fi
  if repair_privacy_services; then
    worker_result_and_exit "fallback_safe_repair_failed" \
      "Colima or Pi-hole did not recover end-to-end; encrypted fallback remains active" 0
  fi
  worker_result_and_exit "failed" \
    "Colima repair failed and the encrypted fallback is no longer proven" 1
}

# shellcheck disable=SC2317
release_coordinator_owner() {
  rm -f "$LOCK_OWNER_FILE"
}

lock_is_held() {
  local lock_file="$1"

  /usr/bin/lockf -s -t 0 -k "$lock_file" /usr/bin/true >/dev/null 2>&1
  [ "$?" -eq 75 ]
}

worker_is_active() {
  if lock_is_held "$WORKER_LOCK_FILE"; then
    if ! worker_owner_is_active; then
      emit_event "selfheal_observation" "worker_owner_metadata_pending_or_invalid" \
        "kernel lock is authoritative; PID/start metadata is pending or invalid"
    fi
    return 0
  fi
  rm -f "$WORKER_LOCK_OWNER_FILE"
  return 1
}

log_cutover_grace_once() {
  if ! mkdir "$CUTOVER_GRACE_LOCK" 2>/dev/null; then
    return
  fi
  if [ ! -e "$CUTOVER_GRACE_STATE" ]; then
    log_human "RESULT=migration-grace ACTION=none NOTIFICATION=none"
    emit_event "selfheal_result" "migration-grace" "cutover sentinel present; no notification or repair attempted"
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

initialize_selfheal_deadline
selfheal_deadline_status=$?
if [ "$selfheal_deadline_status" -ne 0 ]; then
  if [ "$selfheal_deadline_status" -eq 124 ]; then
    deadline_detail="inherited absolute self-heal deadline already expired; refusing repair mutation"
  else
    deadline_detail="invalid inherited self-heal deadline; refusing an unbounded repair run"
  fi
  emit_event "selfheal_result" "failed" \
    "$deadline_detail"
  printf 'SELFHEAL_RESULT=failed\n'
  exit "$selfheal_deadline_status"
fi

if [ -e "$CUTOVER_SENTINEL" ] && test_cutover_lease; then
  log_cutover_grace_once
  exit 0
fi
if [ -e "$CUTOVER_SENTINEL" ]; then
  emit_event "selfheal_observation" "cutover_lease_invalid" \
    "cutover sentinel is invalid, expired, or no longer owned by the recorded canonical cutover process; enforcement resumed"
else
  rm -f "$CUTOVER_GRACE_STATE"
fi

if [ "${1:-}" = "--worker" ]; then
  if [ "${NLX_DNS_SELFHEAL_WORKER_LOCKED:-0}" != "1" ]; then
    NLX_DNS_SELFHEAL_WORKER_LOCKED=1 \
      /usr/bin/lockf -s -t 0 -k "$WORKER_LOCK_FILE" \
      "$0" --worker "${2:-not_applicable}"
    worker_lock_status=$?
    if [ "$worker_lock_status" -eq 75 ]; then
      emit_event "selfheal_worker_skipped" "concurrent" \
        "another Colima repair worker owns the kernel lock"
    fi
    exit "$worker_lock_status"
  fi
  unset NLX_DNS_SELFHEAL_WORKER_LOCKED
  lock_is_held "$WORKER_LOCK_FILE" || exit 73
  run_worker "${2:-not_applicable}"
fi

if [ "${NLX_DNS_SELFHEAL_COORDINATOR_LOCKED:-0}" != "1" ]; then
  NLX_DNS_SELFHEAL_COORDINATOR_LOCKED=1 \
    /usr/bin/lockf -s -t 0 -k "$LOCK_FILE" "$0" "$@"
  coordinator_lock_status=$?
  if [ "$coordinator_lock_status" -eq 75 ]; then
    emit_event "selfheal_skipped" "concurrent" \
      "another self-heal coordinator owns the kernel lock"
    printf 'SELFHEAL_RESULT=concurrent\n'
  fi
  exit "$coordinator_lock_status"
fi
unset NLX_DNS_SELFHEAL_COORDINATOR_LOCKED
lock_is_held "$LOCK_FILE" || exit 73
coordinator_started="$(process_start_epoch "$$")"
[[ "$coordinator_started" =~ ^[0-9]+$ ]] || exit 70
write_owner_metadata "$LOCK_OWNER_FILE" "$coordinator_started" || exit 73
trap release_coordinator_owner EXIT
load_state

if worker_is_active; then
  if ! prove_encrypted_recovery_plane_now; then
    emit_event "selfheal_result" "failed" \
      "a repair worker is active, but the encrypted recovery plane is no longer proven; state ownership remains with that worker"
    printf 'SELFHEAL_RESULT=failed\n'
    exit 1
  fi
  emit_event "selfheal_result" "encrypted_fallback_repairing" "Colima repair worker is already active"
  printf 'SELFHEAL_RESULT=encrypted_fallback_repairing\n'
  exit 0
fi

: > "$HUMAN_LOG"
log_human "DNS SELF-HEAL START"
log_human "policy=keep-resolver-127.0.0.2 root-frontdoor encrypted-fallback-first synchronous-colima no-delete no-recreate"
capture_command "system" sw_vers
capture_command "uptime" uptime
capture_command "active_default_route" route -n get default
capture_command "network_service_order" networksetup -listnetworkserviceorder
ACTIVE_NETWORK_SERVICE=""
ACTIVE_ROUTE_INTERFACE=""
ACTIVE_SERVICE_RESOLVERS=""
if detect_active_network_service; then
  capture_command "active_service_dns" networksetup -getdnsservers "$ACTIVE_NETWORK_SERVICE"
else
  log_human "ACTIVE_NETWORK_SERVICE=unresolved"
fi
capture_command "dnscrypt_before_udp" dig +time=2 +tries=1 @"$DNSCRYPT_ADDRESS" -p "$DNSCRYPT_PORT" example.com A
capture_command "dnscrypt_before_tcp" dig +tcp +time=2 +tries=1 @"$DNSCRYPT_ADDRESS" -p "$DNSCRYPT_PORT" example.com A
capture_command "coredns_before_udp" dig +time=2 +tries=1 @"$COREDNS_ADDRESS" -p "$COREDNS_PORT" example.com A
capture_command "coredns_before_tcp" dig +tcp +time=2 +tries=1 @"$COREDNS_ADDRESS" -p "$COREDNS_PORT" example.com A

if ! repair_privacy_services; then
  repair_mode="privacy_front"
  result_and_exit "failed" \
    "root-frontdoor DoT/PF recovery plane could not be proven; DNS configuration was left unchanged" 1
fi

if test_local_private_path; then
  repair_mode="none"
  result_and_exit "already_healthy" \
    "Pi-hole primary, encrypted upstream, local CoreDNS front, system resolver, and PF policy are healthy" 0
fi
if ! $USER_PRIVACY_FRONT_READY; then
  repair_mode="privacy_front"
  result_and_exit "fallback_safe_repair_failed" \
    "user CoreDNS or dnscrypt-proxy did not recover; independent root DoT remains proven and no Colima/Pi-hole mutation was attempted" 0
fi

repair_mode="$(classify_repair_mode || true)"
if [ "$repair_mode" = "spec_drift" ]; then
  result_and_exit "fallback_safe_repair_failed" \
    "Pi-hole immutable specification drift detected; automatic container mutation is prohibited and encrypted fallback remains active" 0
fi
if [ "$repair_mode" = "not_applicable" ]; then
  result_and_exit "fallback_safe_repair_failed" \
    "Colima state is not safely repairable automatically; encrypted fallback remains active" 0
fi
case "$repair_mode" in
  pihole_internal_unproven|pihole_healthcheck_unproven|pihole_bridge_unproven|system_correlation_unproven|filtering_unproven)
    result_and_exit "fallback_safe_repair_failed" \
      "observation=${repair_mode}; Pi-hole local DNS failure was not proven, so no container restart is authorized; encrypted fallback remains active" 0
    ;;
esac

capture_command "colima_status_before" colima_bounded status --json
capture_command "colima_list_before" colima_bounded list --json
capture_command "lima_list_before" limactl_bounded list --json
capture_command "bridge_route_before" route -n get "$COLIMA_BRIDGE_ADDRESS"

if ! refuse_mutation_during_cutover; then
  emit_event "selfheal_result" "cutover_deferred" \
    "live canonical cutover lease appeared before worker start; no mutation was attempted"
  printf 'SELFHEAL_RESULT=cutover_deferred\n'
  exit 0
fi
"$0" --worker "$repair_mode"
exit $?
