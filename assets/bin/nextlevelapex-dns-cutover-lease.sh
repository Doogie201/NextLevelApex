#!/bin/sh
set -eu

PATH="/opt/homebrew/sbin:/opt/homebrew/bin:/usr/local/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PATH
umask 077

readonly SENTINEL="$HOME/Library/Application Support/NextLevelApex/.dns-cutover-in-progress"
readonly MIN_LEASE_SECONDS=60
readonly MAX_LEASE_SECONDS=7200
readonly COMMAND_TERM_GRACE_SECONDS=2
LOCK_UID="$(id -u)"
readonly LOCK_UID
readonly LOCK_ROOT="$HOME/Library/Logs/NextLevelApex/locks"
readonly HEALTH_LOCK="$LOCK_ROOT/com.nextlevelapex.dns-health.${LOCK_UID}.lockf"
readonly SELFHEAL_COORDINATOR_LOCK="$LOCK_ROOT/com.nextlevelapex.dns-selfheal.${LOCK_UID}.lockf"
readonly SELFHEAL_WORKER_LOCK="$LOCK_ROOT/com.nextlevelapex.dns-selfheal-worker.${LOCK_UID}.lockf"
readonly OWNER_COMMAND_MARKER="nextlevelapex-dns-cutover"

usage()
{
    printf '%s\n' \
        "Usage: nextlevelapex-dns-cutover-lease.sh [--seconds 60..7200] -- command [args...]" \
        "Runs one cutover command under a PID-bound, automatically expiring watchdog lease."
}

is_uint()
{
    case "$1" in
        ""|*[!0-9]*) return 1 ;;
    esac
    [ "${#1}" -le 18 ]
}

process_start_epoch()
{
    process_pid="$1"
    process_lstart="$(LC_ALL=C ps -p "$process_pid" -o lstart= 2>/dev/null || true)"
    LC_ALL=C date -j -f '%a %b %e %T %Y' "$process_lstart" '+%s' 2>/dev/null ||
        true
}

process_identity_matches()
{
    identity_pid="$1"
    identity_started="$2"
    identity_state="$(LC_ALL=C ps -p "$identity_pid" -o state= 2>/dev/null |
        tr -d '[:space:]' || true)"
    case "$identity_state" in
        ""|Z*) return 1 ;;
    esac
    kill -0 "$identity_pid" 2>/dev/null &&
        [ "$(process_start_epoch "$identity_pid")" = "$identity_started" ]
}

process_group_id()
{
    group_pid="$1"
    LC_ALL=C ps -p "$group_pid" -o pgid= 2>/dev/null |
        tr -d '[:space:]' || true
}

process_group_is_active()
{
    active_pgid="$1"
    kill -0 -- "-$active_pgid" 2>/dev/null
}

load_sentinel_schema()
{
    sentinel_version=""
    sentinel_owner_pid=""
    sentinel_owner_started=""
    sentinel_token=""
    sentinel_created=""
    sentinel_expires=""
    sentinel_line_count=0

    [ -f "$SENTINEL" ] && [ ! -L "$SENTINEL" ] || return 1
    [ "$(stat -f %Su "$SENTINEL" 2>/dev/null || true)" = "$(id -un)" ] &&
        [ "$(stat -f %Lp "$SENTINEL" 2>/dev/null || true)" = "600" ] ||
        return 1

    while IFS= read -r sentinel_line; do
        sentinel_line_count=$(( sentinel_line_count + 1 ))
        case "$sentinel_line_count:$sentinel_line" in
            1:version=*)
                sentinel_version="${sentinel_line#version=}"
                ;;
            2:owner_pid=*)
                sentinel_owner_pid="${sentinel_line#owner_pid=}"
                ;;
            3:owner_started_epoch=*)
                sentinel_owner_started="${sentinel_line#owner_started_epoch=}"
                ;;
            4:lease_token=*)
                sentinel_token="${sentinel_line#lease_token=}"
                ;;
            5:created_epoch=*)
                sentinel_created="${sentinel_line#created_epoch=}"
                ;;
            6:expires_epoch=*)
                sentinel_expires="${sentinel_line#expires_epoch=}"
                ;;
            *) return 1 ;;
        esac
    done <"$SENTINEL"

    [ "$sentinel_line_count" -eq 6 ] &&
        [ "$sentinel_version" = "1" ] &&
        is_uint "$sentinel_owner_pid" &&
        is_uint "$sentinel_owner_started" &&
        is_uint "$sentinel_created" &&
        is_uint "$sentinel_expires" || return 1
    case "$sentinel_token" in
        ""|*[!0-9a-f]*) return 1 ;;
    esac
    [ "${#sentinel_token}" -ge 32 ] &&
        [ "${#sentinel_token}" -le 64 ] || return 1

    sentinel_now="$(date +%s)"
    is_uint "$sentinel_now" || return 1
    [ "$sentinel_owner_started" -le "$sentinel_created" ] &&
        [ "$sentinel_created" -le $(( sentinel_now + 30 )) ] &&
        [ "$sentinel_expires" -gt "$sentinel_created" ] &&
        [ $(( sentinel_expires - sentinel_created )) -le "$MAX_LEASE_SECONDS" ] &&
        [ $(( sentinel_created - sentinel_owner_started )) -le "$MAX_LEASE_SECONDS" ] ||
        return 1

    sentinel_mtime="$(stat -f %m "$SENTINEL" 2>/dev/null || true)"
    is_uint "$sentinel_mtime" || return 1
    sentinel_mtime_delta=$(( sentinel_mtime - sentinel_created ))
    [ "$sentinel_mtime_delta" -lt 0 ] &&
        sentinel_mtime_delta=$(( -sentinel_mtime_delta ))
    [ "$sentinel_mtime_delta" -le 30 ]
}

sentinel_owner_process_matches()
{
    process_identity_matches "$sentinel_owner_pid" "$sentinel_owner_started" ||
        return 1
    sentinel_owner_command="$(ps -p "$sentinel_owner_pid" -o command= 2>/dev/null || true)"
    printf '%s' "$sentinel_owner_command" | grep -Fq "$OWNER_COMMAND_MARKER" &&
        printf '%s' "$sentinel_owner_command" | grep -Fq "$sentinel_token"
}

sentinel_is_exact_active_lease()
{
    expected_owner_pid="$1"
    expected_token="$2"

    load_sentinel_schema || return 1
    [ "$sentinel_owner_pid" = "$expected_owner_pid" ] &&
        [ "$sentinel_token" = "$expected_token" ] &&
        [ "$sentinel_expires" -ge "$sentinel_now" ] &&
        [ $(( sentinel_now - sentinel_owner_started )) -le "$MAX_LEASE_SECONDS" ] &&
        sentinel_owner_process_matches
}

sentinel_is_owned_by_holder()
{
    expected_owner_pid="$1"
    expected_token="$2"

    load_sentinel_schema || return 1
    [ "$sentinel_owner_pid" = "$expected_owner_pid" ] &&
        [ "$sentinel_token" = "$expected_token" ] &&
        sentinel_owner_process_matches
}

prepare_sentinel_for_acquisition()
{
    if [ ! -e "$SENTINEL" ] && [ ! -L "$SENTINEL" ]; then
        return 0
    fi
    if ! load_sentinel_schema; then
        printf '%s\n' \
            "cutover lease refused: existing sentinel is unsafe or ambiguous and requires operator verification" >&2
        return 73
    fi
    if process_identity_matches "$sentinel_owner_pid" "$sentinel_owner_started"; then
        printf '%s\n' \
            "cutover lease refused: existing sentinel still names a live process identity" >&2
        return 73
    fi

    stale_owner_pid="$sentinel_owner_pid"
    stale_owner_started="$sentinel_owner_started"
    stale_created="$sentinel_created"
    stale_expires="$sentinel_expires"
    stale_token="$sentinel_token"
    stale_sha256="$(shasum -a 256 "$SENTINEL" | awk '{print $1}')"
    case "$stale_sha256" in
        ""|*[!0-9a-f]*) return 73 ;;
    esac
    stale_now="$(date +%s)"
    if [ "$stale_expires" -lt "$stale_now" ]; then
        stale_reason="expired_owner_dead"
    else
        stale_reason="owner_dead"
    fi

    quarantine_dir="$(dirname -- "$SENTINEL")/dns-cutover-quarantine"
    [ ! -L "$quarantine_dir" ] || return 73
    mkdir -p "$quarantine_dir" || return 73
    chmod 700 "$quarantine_dir" || return 73
    [ -d "$quarantine_dir" ] &&
        [ "$(stat -f %Su "$quarantine_dir" 2>/dev/null || true)" = "$(id -un)" ] &&
        [ "$(stat -f %Lp "$quarantine_dir" 2>/dev/null || true)" = "700" ] ||
        return 73

    quarantine_id="$(uuidgen | tr -d '-' | tr '[:upper:]' '[:lower:]')"
    case "$quarantine_id" in
        ""|*[!0-9a-f]*) return 73 ;;
    esac
    quarantine_target="$quarantine_dir/sentinel.${stale_now}.${quarantine_id}"
    quarantine_evidence="${quarantine_target}.evidence"
    quarantine_evidence_stage="${quarantine_evidence}.tmp.$$"
    [ ! -e "$quarantine_target" ] && [ ! -L "$quarantine_target" ] &&
        [ ! -e "$quarantine_evidence" ] && [ ! -L "$quarantine_evidence" ] &&
        [ ! -e "$quarantine_evidence_stage" ] && [ ! -L "$quarantine_evidence_stage" ] ||
        return 73

    set -C
    if ! printf '%s\n' \
        "version=1" \
        "quarantined_epoch=$stale_now" \
        "reason=$stale_reason" \
        "source_sha256=$stale_sha256" \
        "owner_pid=$stale_owner_pid" \
        "owner_started_epoch=$stale_owner_started" \
        "created_epoch=$stale_created" \
        "expires_epoch=$stale_expires" >"$quarantine_evidence_stage"; then
        set +C
        return 73
    fi
    set +C
    chmod 600 "$quarantine_evidence_stage" || return 73

    load_sentinel_schema &&
        [ "$sentinel_owner_pid" = "$stale_owner_pid" ] &&
        [ "$sentinel_owner_started" = "$stale_owner_started" ] &&
        [ "$sentinel_token" = "$stale_token" ] &&
        ! process_identity_matches "$sentinel_owner_pid" "$sentinel_owner_started" &&
        [ "$(shasum -a 256 "$SENTINEL" | awk '{print $1}')" = "$stale_sha256" ] || {
        rm -f -- "$quarantine_evidence_stage"
        printf '%s\n' "cutover lease refused: stale sentinel changed during quarantine proof" >&2
        return 75
    }

    if ! mv "$SENTINEL" "$quarantine_target"; then
        rm -f -- "$quarantine_evidence_stage"
        return 75
    fi
    if [ ! -f "$quarantine_target" ] || [ -L "$quarantine_target" ] ||
        [ "$(shasum -a 256 "$quarantine_target" | awk '{print $1}')" != "$stale_sha256" ]; then
        printf '%s\n' "cutover lease refused: quarantined sentinel evidence could not be verified" >&2
        return 73
    fi
    mv "$quarantine_evidence_stage" "$quarantine_evidence" || return 73
    printf '%s\n' \
        "cutover stale sentinel quarantined: $quarantine_target evidence=$quarantine_evidence" >&2
}

load_command_owner()
{
    expected_command_token="$1"
    command_owner_pid=""
    command_owner_started=""
    command_owner_pgid=""
    command_owner_token=""
    command_line_count=0

    [ -f "$command_owner_file" ] && [ ! -L "$command_owner_file" ] || return 1
    [ "$(stat -f %Su "$command_owner_file" 2>/dev/null || true)" = "$(id -un)" ] &&
        [ "$(stat -f %Lp "$command_owner_file" 2>/dev/null || true)" = "600" ] ||
        return 1
    while IFS= read -r command_line; do
        command_line_count=$(( command_line_count + 1 ))
        case "$command_line_count:$command_line" in
            1:pid=*) command_owner_pid="${command_line#pid=}" ;;
            2:started_epoch=*) command_owner_started="${command_line#started_epoch=}" ;;
            3:pgid=*) command_owner_pgid="${command_line#pgid=}" ;;
            4:lease_token=*) command_owner_token="${command_line#lease_token=}" ;;
            *) return 1 ;;
        esac
    done <"$command_owner_file"
    [ "$command_line_count" -eq 4 ] &&
        is_uint "$command_owner_pid" &&
        is_uint "$command_owner_started" &&
        is_uint "$command_owner_pgid" &&
        [ "$command_owner_pid" = "$command_owner_pgid" ] &&
        [ "$command_owner_token" = "$expected_command_token" ]
}

command_owner_is_live_group_leader()
{
    expected_command_token="$1"
    load_command_owner "$expected_command_token" &&
        process_identity_matches "$command_owner_pid" "$command_owner_started" &&
        [ "$(process_group_id "$command_owner_pid")" = "$command_owner_pgid" ]
}

command_group_is_active_from_record()
{
    expected_command_token="$1"
    load_command_owner "$expected_command_token" || return 1
    process_group_is_active "$command_owner_pgid"
}

load_command_status()
{
    expected_status_token="$1"
    recorded_status_token=""
    recorded_command_status=""
    status_line_count=0

    [ -f "$command_status_file" ] && [ ! -L "$command_status_file" ] || return 1
    [ "$(stat -f %Su "$command_status_file" 2>/dev/null || true)" = "$(id -un)" ] &&
        [ "$(stat -f %Lp "$command_status_file" 2>/dev/null || true)" = "600" ] ||
        return 1
    while IFS= read -r status_line; do
        status_line_count=$(( status_line_count + 1 ))
        case "$status_line_count:$status_line" in
            1:lease_token=*) recorded_status_token="${status_line#lease_token=}" ;;
            2:exit_status=*) recorded_command_status="${status_line#exit_status=}" ;;
            *) return 1 ;;
        esac
    done <"$command_status_file"
    [ "$status_line_count" -eq 2 ] &&
        [ "$recorded_status_token" = "$expected_status_token" ] &&
        is_uint "$recorded_command_status" &&
        [ "$recorded_command_status" -le 255 ]
}

terminate_group_by_id()
{
    terminate_pgid="$1"
    terminate_self_pgid="$(process_group_id "$$")"
    is_uint "$terminate_pgid" &&
        [ "$terminate_pgid" -gt 1 ] &&
        [ "$terminate_pgid" != "$terminate_self_pgid" ] || return 1
    process_group_is_active "$terminate_pgid" || return 0
    kill -TERM -- "-$terminate_pgid" 2>/dev/null || true
    terminate_remaining="$COMMAND_TERM_GRACE_SECONDS"
    while [ "$terminate_remaining" -gt 0 ]; do
        process_group_is_active "$terminate_pgid" || return 0
        sleep 1
        terminate_remaining=$(( terminate_remaining - 1 ))
    done
    if process_group_is_active "$terminate_pgid"; then
        kill -KILL -- "-$terminate_pgid" 2>/dev/null || true
    fi
}

terminate_recorded_command()
{
    expected_command_token="$1"
    load_command_owner "$expected_command_token" || return 0
    terminate_group_by_id "$command_owner_pgid" || true
}

fd_matches_lock_path()
{
    lock_fd="$1"
    lock_path="$2"
    # macOS devfs reports its own st_dev for /dev/fd/N while preserving the
    # underlying file inode. The exact path is independently proven locked.
    [ "$(stat -f %i "/dev/fd/$lock_fd" 2>/dev/null || true)" = \
        "$(stat -f %i "$lock_path" 2>/dev/null || true)" ]
}

path_lock_is_held()
{
    lock_path="$1"
    exec 6<"$lock_path" || return 1
    set +e
    /usr/bin/lockf -s -t 0 6
    probe_status=$?
    set -e
    exec 6<&-
    [ "$probe_status" -eq 75 ]
}

inherited_cutover_locks_are_exact()
{
    fd_matches_lock_path 7 "$HEALTH_LOCK" &&
        fd_matches_lock_path 8 "$SELFHEAL_COORDINATOR_LOCK" &&
        fd_matches_lock_path 9 "$SELFHEAL_WORKER_LOCK" &&
        path_lock_is_held "$HEALTH_LOCK" &&
        path_lock_is_held "$SELFHEAL_COORDINATOR_LOCK" &&
        path_lock_is_held "$SELFHEAL_WORKER_LOCK"
}

holder_cleanup()
{
    terminate_recorded_command "$lease_token"
    if sentinel_is_owned_by_holder "$$" "$lease_token"; then
        rm -f -- "$SENTINEL"
    fi
    rm -f -- "${SENTINEL}.tmp.$$"
}

run_holder()
{
    lease_token="$1"
    lease_seconds="$2"
    ready_file="$3"
    lease_parent_pid="$4"
    lease_parent_started="$5"
    command_owner_file="$6"
    session_dir="$7"
    sentinel_parent="$(dirname -- "$SENTINEL")"

    case "$lease_token" in
        ""|*[!0-9a-f]*) exit 64 ;;
    esac
    [ "${#lease_token}" -ge 32 ] && [ "${#lease_token}" -le 64 ] || exit 64
    is_uint "$lease_seconds" &&
        [ "$lease_seconds" -ge "$MIN_LEASE_SECONDS" ] &&
        [ "$lease_seconds" -le "$MAX_LEASE_SECONDS" ] || exit 64
    is_uint "$lease_parent_pid" && is_uint "$lease_parent_started" || exit 64
    [ -d "$session_dir" ] && [ ! -L "$session_dir" ] &&
        [ "$(stat -f %Su "$session_dir" 2>/dev/null || true)" = "$(id -un)" ] &&
        [ "$(stat -f %Lp "$session_dir" 2>/dev/null || true)" = "700" ] || exit 73
    case "$ready_file:$command_owner_file" in
        "$session_dir"/*:"$session_dir"/*) ;;
        *) exit 64 ;;
    esac
    inherited_cutover_locks_are_exact || exit 73
    process_identity_matches "$lease_parent_pid" "$lease_parent_started" || exit 75
    [ -d "$sentinel_parent" ] && [ ! -L "$sentinel_parent" ] || exit 73

    trap holder_cleanup EXIT
    trap 'exit 75' HUP INT TERM
    if [ -e "$SENTINEL" ] || [ -L "$SENTINEL" ]; then
        printf '%s\n' "cutover lease refused: sentinel appeared after stale-state preflight" >&2
        exit 75
    fi

    owner_started_epoch="$(process_start_epoch "$$")"
    is_uint "$owner_started_epoch" || exit 70
    created_epoch="$(date +%s)"
    is_uint "$created_epoch" || exit 70
    expires_epoch=$(( created_epoch + lease_seconds ))
    stage="${SENTINEL}.tmp.$$"
    [ ! -e "$stage" ] && [ ! -L "$stage" ] || exit 73

    set -C
    if ! printf '%s\n' \
        "version=1" \
        "owner_pid=$$" \
        "owner_started_epoch=$owner_started_epoch" \
        "lease_token=$lease_token" \
        "created_epoch=$created_epoch" \
        "expires_epoch=$expires_epoch" >"$stage"; then
        set +C
        exit 73
    fi
    set +C
    chmod 600 "$stage"
    if ! ln "$stage" "$SENTINEL" 2>/dev/null; then
        printf '%s\n' "cutover lease acquisition lost an atomic race" >&2
        exit 75
    fi
    rm -f -- "$stage"
    sentinel_is_exact_active_lease "$$" "$lease_token" || exit 75
    printf 'holder_pid=%s\nlease_token=%s\n' "$$" "$lease_token" >"$ready_file"
    chmod 600 "$ready_file"

    while [ "$(date +%s)" -lt "$expires_epoch" ]; do
        if ! process_identity_matches "$lease_parent_pid" "$lease_parent_started" ||
            ! inherited_cutover_locks_are_exact ||
            ! sentinel_is_exact_active_lease "$$" "$lease_token"; then
            exit 75
        fi
        sleep 1
    done
    exit 75
}

run_command_runner()
{
    runner_token="$1"
    runner_ready_file="$2"
    runner_go_file="$3"
    command_owner_file="$4"
    runner_status_file="$5"
    runner_parent_pid="$6"
    runner_parent_started="$7"
    shift 7

    # The wrapped command must never inherit the lock FDs or internal authority flags.
    exec 6<&- 7>&- 8>&- 9>&-
    unset NLX_DNS_CUTOVER_LOCK_PHASE NLX_DNS_CUTOVER_ALL_LOCKS_HELD
    is_uint "$runner_parent_pid" && is_uint "$runner_parent_started" || exit 64
    process_identity_matches "$runner_parent_pid" "$runner_parent_started" || exit 75
    [ "$#" -gt 0 ] || exit 64

    runner_pid="$$"
    runner_started="$(process_start_epoch "$runner_pid")"
    runner_pgid="$(process_group_id "$runner_pid")"
    is_uint "$runner_started" && is_uint "$runner_pgid" &&
        [ "$runner_pid" = "$runner_pgid" ] || exit 73
    owner_stage="${command_owner_file}.tmp.$$"
    [ ! -e "$command_owner_file" ] && [ ! -L "$command_owner_file" ] &&
        [ ! -e "$owner_stage" ] && [ ! -L "$owner_stage" ] || exit 73
    set -C
    if ! printf '%s\n' \
        "pid=$runner_pid" \
        "started_epoch=$runner_started" \
        "pgid=$runner_pgid" \
        "lease_token=$runner_token" >"$owner_stage"; then
        set +C
        exit 73
    fi
    set +C
    chmod 600 "$owner_stage"
    ln "$owner_stage" "$command_owner_file" || exit 75
    rm -f -- "$owner_stage"
    printf 'pid=%s\nlease_token=%s\n' "$runner_pid" "$runner_token" >"$runner_ready_file"
    chmod 600 "$runner_ready_file"

    while [ ! -f "$runner_go_file" ] || [ -L "$runner_go_file" ]; do
        process_identity_matches "$runner_parent_pid" "$runner_parent_started" || exit 75
        sleep 1
    done
    [ "$(stat -f %Su "$runner_go_file" 2>/dev/null || true)" = "$(id -un)" ] &&
        [ "$(stat -f %Lp "$runner_go_file" 2>/dev/null || true)" = "600" ] &&
        grep -Fqx "lease_token=$runner_token" "$runner_go_file" &&
        process_identity_matches "$runner_parent_pid" "$runner_parent_started" || exit 75
    unset NLX_DNS_CUTOVER_LOCK_PHASE NLX_DNS_CUTOVER_ALL_LOCKS_HELD
    set +e
    "$@"
    runner_command_status=$?
    set -e
    status_stage="${runner_status_file}.tmp.$$"
    [ ! -e "$runner_status_file" ] && [ ! -L "$runner_status_file" ] &&
        [ ! -e "$status_stage" ] && [ ! -L "$status_stage" ] || exit 73
    set -C
    if ! printf '%s\n' \
        "lease_token=$runner_token" \
        "exit_status=$runner_command_status" >"$status_stage"; then
        set +C
        exit 73
    fi
    set +C
    chmod 600 "$status_stage"
    ln "$status_stage" "$runner_status_file" || exit 75
    rm -f -- "$status_stage"
    exit "$runner_command_status"
}

if [ "${1:-}" = "--hold" ]; then
    [ "$#" -eq 8 ] || exit 64
    run_holder "$2" "$3" "$4" "$5" "$6" "$7" "$8"
    exit 0
fi

if [ "${1:-}" = "--command-runner" ]; then
    [ "$#" -ge 9 ] || exit 64
    runner_mode_token="$2"
    runner_mode_ready="$3"
    runner_mode_go="$4"
    runner_mode_owner="$5"
    runner_mode_status="$6"
    runner_mode_parent="$7"
    runner_mode_parent_started="$8"
    shift 8
    run_command_runner "$runner_mode_token" "$runner_mode_ready" "$runner_mode_go" \
        "$runner_mode_owner" "$runner_mode_status" "$runner_mode_parent" \
        "$runner_mode_parent_started" "$@"
    exit 0
fi

unset NLX_DNS_CUTOVER_LOCK_PHASE NLX_DNS_CUTOVER_ALL_LOCKS_HELD
lease_seconds=1800
while [ "$#" -gt 0 ]; do
    case "$1" in
        --seconds)
            [ "$#" -ge 2 ] || {
                usage >&2
                exit 64
            }
            lease_seconds="$2"
            shift 2
            ;;
        --)
            shift
            break
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            usage >&2
            exit 64
            ;;
    esac
done

is_uint "$lease_seconds" &&
    [ "$lease_seconds" -ge "$MIN_LEASE_SECONDS" ] &&
    [ "$lease_seconds" -le "$MAX_LEASE_SECONDS" ] || {
    usage >&2
    exit 64
}
[ "$#" -gt 0 ] || {
    usage >&2
    exit 64
}

[ ! -L "$LOCK_ROOT" ] || exit 73
mkdir -p "$LOCK_ROOT" || exit 73
[ -d "$LOCK_ROOT" ] || exit 73
chmod 700 "$LOCK_ROOT" || exit 73
[ "$(stat -f %Su "$LOCK_ROOT" 2>/dev/null || true)" = "$(id -un)" ] &&
    [ "$(stat -f %Lp "$LOCK_ROOT" 2>/dev/null || true)" = "700" ] || exit 73
for lock_path in "$HEALTH_LOCK" "$SELFHEAL_COORDINATOR_LOCK" "$SELFHEAL_WORKER_LOCK"; do
    [ ! -L "$lock_path" ] || exit 73
    [ ! -e "$lock_path" ] || [ -f "$lock_path" ] || exit 73
done

exec 7>"$HEALTH_LOCK"
exec 8>"$SELFHEAL_COORDINATOR_LOCK"
exec 9>"$SELFHEAL_WORKER_LOCK"
chmod 600 "$HEALTH_LOCK" "$SELFHEAL_COORDINATOR_LOCK" "$SELFHEAL_WORKER_LOCK"
set +e
/usr/bin/lockf -s -t 0 7
health_lock_status=$?
if [ "$health_lock_status" -eq 0 ]; then
    /usr/bin/lockf -s -t 0 8
    coordinator_lock_status=$?
else
    coordinator_lock_status=0
fi
if [ "$health_lock_status" -eq 0 ] && [ "$coordinator_lock_status" -eq 0 ]; then
    /usr/bin/lockf -s -t 0 9
    worker_lock_status=$?
else
    worker_lock_status=0
fi
set -e
if [ "$health_lock_status" -ne 0 ] ||
    [ "$coordinator_lock_status" -ne 0 ] ||
    [ "$worker_lock_status" -ne 0 ]; then
    printf '%s\n' \
        "cutover refused: health, self-heal coordinator, or repair worker is active" >&2
    if [ "$health_lock_status" -eq 75 ] ||
        [ "$coordinator_lock_status" -eq 75 ] ||
        [ "$worker_lock_status" -eq 75 ]; then
        exit 75
    fi
    exit 73
fi
inherited_cutover_locks_are_exact || exit 73
prepare_sentinel_for_acquisition

session_dir="$(mktemp -d "${TMPDIR:-/tmp}/nlx-dns-cutover.XXXXXX")"
readonly session_dir
ready_file="$session_dir/ready"
command_ready_file="$session_dir/command-ready"
command_go_file="$session_dir/command-go"
command_owner_file="$session_dir/command-owner"
command_status_file="$session_dir/command-status"
lease_token="$(uuidgen | tr -d '-' | tr '[:upper:]' '[:lower:]')"
holder_pid=""
command_pid=""
command_started_epoch=""
command_pgid=""

parent_holder_lease_active()
{
    [ -n "$holder_pid" ] &&
        sentinel_is_exact_active_lease "$holder_pid" "$lease_token"
}

parent_command_group_active()
{
    [ -n "$command_pgid" ] && process_group_is_active "$command_pgid"
}

terminate_parent_command()
{
    if [ -n "$command_pgid" ]; then
        terminate_group_by_id "$command_pgid" || true
    elif [ -n "$command_pid" ] &&
        [ "$(process_group_id "$command_pid")" = "$command_pid" ]; then
        terminate_group_by_id "$command_pid" || true
    elif [ -n "$command_pid" ]; then
        kill "$command_pid" 2>/dev/null || true
    fi
    if [ -n "$command_pid" ]; then
        wait "$command_pid" 2>/dev/null || true
    fi
    command_pid=""
    command_started_epoch=""
    command_pgid=""
}

parent_cleanup()
{
    terminate_parent_command
    if [ -n "$holder_pid" ] && kill -0 "$holder_pid" 2>/dev/null; then
        kill "$holder_pid" 2>/dev/null || true
        wait "$holder_pid" 2>/dev/null || true
    fi
    rm -f -- "$ready_file" "$command_ready_file" "$command_go_file" \
        "$command_owner_file" "$command_status_file"
    rmdir -- "$session_dir" >/dev/null 2>&1 || true
}
trap parent_cleanup EXIT
trap 'exit 130' HUP INT TERM

parent_started_epoch="$(process_start_epoch "$$")"
is_uint "$parent_started_epoch" || exit 70
"$0" --hold "$lease_token" "$lease_seconds" "$ready_file" "$$" \
    "$parent_started_epoch" "$command_owner_file" "$session_dir" &
holder_pid=$!
for _ in 1 2 3 4 5; do
    [ -f "$ready_file" ] && break
    kill -0 "$holder_pid" 2>/dev/null || {
        printf '%s\n' "cutover lease holder exited before acquisition" >&2
        exit 75
    }
    sleep 1
done
[ -f "$ready_file" ] && [ ! -L "$ready_file" ] || {
    printf '%s\n' "cutover lease acquisition timed out" >&2
    exit 75
}
parent_holder_lease_active || {
    printf '%s\n' "cutover lease was lost immediately after acquisition" >&2
    exit 75
}

NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID="$holder_pid"
NEXTLEVELAPEX_DNS_CUTOVER_TOKEN="$lease_token"
export NEXTLEVELAPEX_DNS_CUTOVER_OWNER_PID NEXTLEVELAPEX_DNS_CUTOVER_TOKEN

set -m
"$0" --command-runner "$lease_token" "$command_ready_file" "$command_go_file" \
    "$command_owner_file" "$command_status_file" "$$" "$parent_started_epoch" "$@" &
command_pid=$!
set +m
command_started_epoch="$(process_start_epoch "$command_pid")"
command_pgid="$(process_group_id "$command_pid")"
is_uint "$command_started_epoch" &&
    [ "$command_pgid" = "$command_pid" ] || {
    printf '%s\n' "cutover command process group identity could not be established" >&2
    exit 75
}

for _ in 1 2 3 4 5; do
    [ -f "$command_ready_file" ] && break
    process_identity_matches "$command_pid" "$command_started_epoch" || {
        printf '%s\n' "cutover command runner exited before supervision" >&2
        exit 75
    }
    parent_holder_lease_active || {
        printf '%s\n' "cutover lease was lost while supervising command startup" >&2
        exit 75
    }
    sleep 1
done
[ -f "$command_ready_file" ] && [ ! -L "$command_ready_file" ] || {
    printf '%s\n' "cutover command runner did not become ready" >&2
    exit 75
}
command_owner_is_live_group_leader "$lease_token" &&
    [ "$command_owner_pid" = "$command_pid" ] &&
    [ "$command_owner_started" = "$command_started_epoch" ] &&
    [ "$command_owner_pgid" = "$command_pgid" ] || {
    printf '%s\n' "cutover command owner record is not exact" >&2
    exit 75
}
parent_holder_lease_active || {
    printf '%s\n' "cutover lease was lost before command start" >&2
    exit 75
}

go_stage="${command_go_file}.tmp.$$"
set -C
if ! printf '%s\n' "lease_token=$lease_token" >"$go_stage"; then
    set +C
    exit 73
fi
set +C
chmod 600 "$go_stage"
ln "$go_stage" "$command_go_file" || exit 75
rm -f -- "$go_stage"

while [ ! -e "$command_status_file" ]; do
    if ! parent_holder_lease_active; then
        printf '%s\n' "cutover lease expired or was lost; terminating command group" >&2
        terminate_parent_command
        exit 75
    fi
    if ! parent_command_group_active; then
        printf '%s\n' "cutover command group exited without an authenticated status" >&2
        terminate_parent_command
        exit 75
    fi
    sleep 1
done

load_command_status "$lease_token" || {
    printf '%s\n' "cutover command status record is not exact" >&2
    terminate_parent_command
    exit 75
}

set +e
wait "$command_pid"
command_wait_status=$?
set -e
command_pid=""
command_started_epoch=""
if [ "$command_wait_status" -ne "$recorded_command_status" ]; then
    printf '%s\n' "cutover command status disagrees with its supervised runner" >&2
    terminate_parent_command
    exit 75
fi
while parent_command_group_active; do
    if ! parent_holder_lease_active; then
        printf '%s\n' "cutover lease expired with command descendants still active" >&2
        terminate_parent_command
        exit 75
    fi
    sleep 1
done
command_status="$recorded_command_status"
command_pgid=""
parent_holder_lease_active || {
    printf '%s\n' "cutover command did not complete under a valid lease" >&2
    exit 75
}
exit "$command_status"
