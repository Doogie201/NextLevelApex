#!/usr/bin/perl

use strict;
use warnings;

use Errno qw(EAGAIN ECHILD EEXIST EINTR ESRCH EWOULDBLOCK);
use Fcntl qw(
    FD_CLOEXEC F_GETFD F_GETFL F_SETFD F_SETFL
    O_CREAT O_EXCL O_NOFOLLOW O_NONBLOCK O_RDWR S_ISREG
);
use IO::Select;
use POSIX qw(_exit geteuid setsid WNOHANG);
use Time::HiRes qw(CLOCK_MONOTONIC clock_gettime sleep);

my $EXIT_USAGE = 64;
my $EXIT_INTERNAL = 125;
my $EXIT_TIMEOUT = 124;
my $TERM_GRACE_SECONDS = 2;
my $POLL_SECONDS = 0.20;
my $POST_KILL_LIMIT_SECONDS = 10;
my $GUARDIAN_HARD_LIMIT_SECONDS = 5;
my $PROBE_TIMEOUT_SECONDS = 2;
my $PROBE_TERM_GRACE_SECONDS = 0.20;
my $PROBE_KILL_DRAIN_SECONDS = 0.80;
my $PROBE_POLL_SECONDS = 0.05;
my $PROBE_ORPHAN_ALARM_SECONDS = 4;
my $probe_signal_generation = 0;
my $LSOF = '/usr/sbin/lsof';

sub usage
{
    print STDERR
        "Usage: nextlevelapex-dns-process-supervisor.sh --timeout SECONDS -- COMMAND [ARG ...]\n";
    exit $EXIT_USAGE;
}

@ARGV >= 4 && $ARGV[0] eq '--timeout' or usage();
shift @ARGV;
my $timeout = shift @ARGV;
defined($timeout) && $timeout =~ /\A[1-9][0-9]*\z/ && $timeout <= 300 or usage();
shift(@ARGV) eq '--' or usage();
@ARGV or usage();
my @command = @ARGV;

sub monotonic_now
{
    return clock_gettime(CLOCK_MONOTONIC);
}

sub reset_child_signals
{
    $SIG{HUP} = 'DEFAULT';
    $SIG{INT} = 'DEFAULT';
    $SIG{TERM} = 'DEFAULT';
    $SIG{USR1} = 'DEFAULT';
    $SIG{ALRM} = 'DEFAULT';
    $SIG{PIPE} = 'DEFAULT';
    $SIG{CHLD} = 'DEFAULT';
}

sub set_close_on_exec
{
    my ($handle) = @_;
    my $flags = fcntl($handle, F_GETFD, 0);
    return 0 unless defined $flags;
    return defined fcntl($handle, F_SETFD, $flags | FD_CLOEXEC);
}

sub clear_close_on_exec
{
    my ($handle) = @_;
    my $flags = fcntl($handle, F_GETFD, 0);
    return 0 unless defined $flags;
    return defined fcntl($handle, F_SETFD, $flags & ~FD_CLOEXEC);
}

sub wait_status_to_exit
{
    my ($status) = @_;
    return ($status >> 8) & 255 if ($status & 127) == 0;
    return 128 + ($status & 127);
}

sub sleep_until_next_check
{
    my ($end) = @_;
    my $remaining = $end - monotonic_now();
    return if $remaining <= 0;
    sleep($remaining < $POLL_SECONDS ? $remaining : $POLL_SECONDS);
}

sub reap_probe_child
{
    my ($pid, $status_ref) = @_;
    return 1 if defined ${$status_ref};
    my $waited = waitpid($pid, WNOHANG);
    if ($waited == $pid) {
        ${$status_ref} = $?;
        return 1;
    }
    return 0 if $waited == 0 || ($waited == -1 && $! == EINTR);
    return -1;
}

sub stop_probe_child
{
    my ($pid, $status_ref) = @_;
    for my $phase (
        ['TERM', $PROBE_TERM_GRACE_SECONDS],
        ['KILL', $PROBE_KILL_DRAIN_SECONDS]
    ) {
        my $reaped = reap_probe_child($pid, $status_ref);
        return $reaped == 1 if $reaped;
        # An unreaped direct child cannot have its PID reused. Do not call ps
        # here: this is also the recovery path for a hung ps invocation.
        kill($phase->[0], $pid);
        my $end = monotonic_now() + $phase->[1];
        while (1) {
            $reaped = reap_probe_child($pid, $status_ref);
            return $reaped == 1 if $reaped;
            last if monotonic_now() >= $end;
            my $remaining = $end - monotonic_now();
            sleep($remaining < $PROBE_POLL_SECONDS ? $remaining : $PROBE_POLL_SECONDS)
                if $remaining > 0;
        }
    }
    print STDERR
        "nextlevelapex-dns-process-supervisor: probe child $pid did not reap after KILL\n";
    return 0;
}

sub capture_system_output
{
    my (@argv) = @_;
    my $signal_generation = $probe_signal_generation;
    my $deadline = monotonic_now() + $PROBE_TIMEOUT_SECONDS;
    # A plain pipe avoids Perl's piped-open close(), which waits without a
    # deadline even after the child has closed stdout.
    pipe(my $reader, my $writer) or return;
    my $flags = fcntl($reader, F_GETFL, 0);
    if (!defined($flags) || !defined(fcntl($reader, F_SETFL, $flags | O_NONBLOCK))) {
        close($reader);
        close($writer);
        return;
    }
    my $capture_pid = fork();
    if (!defined $capture_pid) {
        close($reader);
        close($writer);
        return;
    }

    if ($capture_pid == 0) {
        close($reader);
        reset_child_signals();
        # The kernel alarm survives exec and bounds a trusted ps/lsof child if
        # this supervising process itself receives SIGKILL mid-probe.
        alarm($PROBE_ORPHAN_ALARM_SECONDS);
        $ENV{LC_ALL} = 'C';
        open(STDOUT, '>&', $writer) or _exit(127);
        close($writer);
        open(STDERR, '>', '/dev/null') or _exit(127);
        exec {$argv[0]} @argv or _exit(127);
    }

    close($writer);
    my $selector = IO::Select->new($reader);
    my $output = '';
    my ($status, $eof);
    while (1) {
        my $reaped = reap_probe_child($capture_pid, \$status);
        last if $reaped < 0;
        if (defined($status) && $eof) {
            close($reader);
            return ($output, $status);
        }
        last if monotonic_now() >= $deadline
            || $probe_signal_generation != $signal_generation;
        my $remaining = $deadline - monotonic_now();
        my $wait = $remaining < $PROBE_POLL_SECONDS ? $remaining : $PROBE_POLL_SECONDS;
        next if $wait <= 0;
        if ($eof) {
            sleep($wait);
            next;
        }
        next unless $selector->can_read($wait);
        my $chunk = '';
        my $count = sysread($reader, $chunk, 65536);
        if (defined($count)) {
            if ($count == 0) {
                $eof = 1;
            }
            else {
                $output .= $chunk;
                last if length($output) > 1048576;
            }
        }
        elsif ($! != EAGAIN && $! != EWOULDBLOCK && $! != EINTR) {
            last;
        }
    }
    close($reader);
    stop_probe_child($capture_pid, \$status);
    print STDERR
        "nextlevelapex-dns-process-supervisor: system probe failed, interrupted, or exceeded ${PROBE_TIMEOUT_SECONDS}s: $argv[0]\n";
    return;
}

sub process_identity
{
    my ($pid) = @_;
    my ($output, $status) = capture_system_output(
        '/bin/ps', '-p', "$pid", '-o', 'pid=,pgid=,stat=,lstart='
    );
    return unless defined $output && $status == 0;
    return unless $output =~ /\A\s*([0-9]+)\s+([0-9]+)\s+(\S+)\s+(.+?)\s*\z/s;
    return ($1 + 0, $2 + 0, $3, $4);
}

sub exact_process_matches
{
    my ($pid, $started) = @_;
    my ($actual_pid, undef, undef, $actual_started) = process_identity($pid);
    return 0 unless defined $actual_pid;
    return $actual_pid == $pid && $actual_started eq $started;
}

sub pinned_process_is_absent
{
    my ($pid, $started) = @_;
    my ($actual_pid, undef, undef, $actual_started) = process_identity($pid);
    if (defined $actual_pid) {
        return $actual_pid != $pid || $actual_started ne $started;
    }
    local $!;
    my $exists = kill(0, $pid);
    return 0 if $exists;
    return $! == ESRCH;
}

sub exact_payload_leader_matches
{
    my ($leader, $leader_started) = @_;
    my ($actual_pid, $actual_pgid, undef, $actual_started) = process_identity($leader);
    return 0 unless defined $actual_pid;
    return $actual_pid == $leader
        && $actual_pgid == $leader
        && $actual_started eq $leader_started;
}

sub create_scope_file
{
    my $scope_dir = $ENV{TMPDIR};
    $scope_dir = '/tmp' unless defined($scope_dir) && $scope_dir =~ m{\A/} && -d $scope_dir;
    $scope_dir =~ s{/+\z}{};

    for my $attempt (1 .. 32) {
        my $nonce = sprintf('%08x%08x%08x', $$, time(), int(rand(0xffffffff)));
        my $path = "$scope_dir/nextlevelapex-dns-supervisor.$nonce.$attempt.scope";
        my $old_umask = umask(0077);
        my $opened = sysopen(
            my $handle,
            $path,
            O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW,
            0600
        );
        my $open_error = $!;
        umask($old_umask);
        if (!$opened) {
            next if $open_error == EEXIST;
            next;
        }

        chmod(0600, $path) == 1 or do {
            close($handle);
            unlink($path);
            die "chmod scope: $!\n";
        };
        my @opened_stat = stat($handle);
        my @path_stat = lstat($path);
        if (!@opened_stat
            || !@path_stat
            || !S_ISREG($opened_stat[2])
            || !S_ISREG($path_stat[2])
            || $opened_stat[0] != $path_stat[0]
            || $opened_stat[1] != $path_stat[1]
            || $opened_stat[4] != geteuid()
            || ($opened_stat[2] & 07777) != 0600) {
            close($handle);
            unlink($path);
            die "scope identity validation failed\n";
        }
        clear_close_on_exec($handle) or do {
            close($handle);
            unlink($path);
            die "fcntl scope inheritance: $!\n";
        };
        $^F = fileno($handle) if fileno($handle) > $^F;
        return ($handle, $path, $opened_stat[0], $opened_stat[1]);
    }
    die "could not create private process scope\n";
}

sub scope_file_matches
{
    my ($path, $wanted_dev, $wanted_ino) = @_;
    my @scope_stat = lstat($path);
    return 0 unless @scope_stat;
    return S_ISREG($scope_stat[2])
        && $scope_stat[0] == $wanted_dev
        && $scope_stat[1] == $wanted_ino
        && $scope_stat[4] == geteuid()
        && ($scope_stat[2] & 07777) == 0600;
}

sub scope_members
{
    my ($path, $wanted_dev, $wanted_ino) = @_;
    return unless scope_file_matches($path, $wanted_dev, $wanted_ino);

    my ($output, $status) = capture_system_output($LSOF, '-nP', '-t', '--', $path);
    return unless defined $output;
    return unless ($status & 127) == 0;
    my $exit_code = ($status >> 8) & 255;
    return unless $exit_code == 0 || ($exit_code == 1 && $output !~ /\S/);

    my %seen;
    my @members;
    for my $line (split /\n/, $output) {
        next unless $line =~ /\A\s*([0-9]+)\s*\z/;
        my $pid = $1 + 0;
        next if $pid <= 1 || $seen{$pid}++;
        my ($actual_pid, $pgid, $state, $started) = process_identity($pid);
        next unless defined $actual_pid && $actual_pid == $pid;
        push @members, {
            pid => $pid,
            pgid => $pgid,
            state => $state,
            started => $started,
        };
    }
    return unless scope_file_matches($path, $wanted_dev, $wanted_ino);
    return \@members;
}

sub signal_pinned_members
{
    my ($signal, $members) = @_;
    my $ok = 1;
    for my $member (@{$members}) {
        next unless exact_process_matches($member->{pid}, $member->{started});
        local $!;
        my $signalled = kill($signal, $member->{pid});
        if (!$signalled && $! != ESRCH) {
            print STDERR
                "nextlevelapex-dns-process-supervisor: could not $signal scoped pid $member->{pid}: $!\n";
            $ok = 0;
        }
    }
    return $ok;
}

sub remember_members
{
    my ($observed, $members) = @_;
    for my $member (@{$members}) {
        $observed->{$member->{pid}} = {
            pid => $member->{pid},
            pgid => $member->{pgid},
            state => $member->{state},
            started => $member->{started},
        };
    }
}

sub observed_identities_are_absent
{
    my ($observed) = @_;
    for my $member (values %{$observed}) {
        return 0 unless pinned_process_is_absent(
            $member->{pid}, $member->{started}
        );
    }
    return 1;
}

sub matching_observed_members
{
    my ($observed) = @_;
    my @matching = grep {
        exact_process_matches($_->{pid}, $_->{started})
    } values %{$observed};
    return \@matching;
}

sub signal_payload_group
{
    my ($signal, $leader, $leader_started) = @_;
    return 1 unless exact_payload_leader_matches($leader, $leader_started);
    local $!;
    my $signalled = kill($signal, -$leader);
    if (!$signalled && $! != ESRCH) {
        print STDERR
            "nextlevelapex-dns-process-supervisor: could not $signal payload group $leader: $!\n";
        return 0;
    }
    return 1;
}

sub poll_payload
{
    my ($leader, $status_ref) = @_;
    return 1 if defined ${$status_ref};

    my $waited;
    do {
        $waited = waitpid($leader, WNOHANG);
    } while ($waited == -1 && $! == EINTR);
    if ($waited == $leader) {
        ${$status_ref} = wait_status_to_exit($?);
        return 1;
    }
    return 1 if $waited == 0;
    return 0;
}

sub scope_and_payload_drained
{
    my ($path, $scope_dev, $scope_ino, $leader, $status_ref, $observed) = @_;
    poll_payload($leader, $status_ref) or return;
    my $members = scope_members($path, $scope_dev, $scope_ino);
    return unless defined $members;
    remember_members($observed, $members);
    return (
        defined(${$status_ref})
            && @{$members} == 0
            && observed_identities_are_absent($observed),
        $members
    );
}

sub drain_payload
{
    my (
        $path,
        $scope_dev,
        $scope_ino,
        $leader,
        $leader_started,
        $status_ref,
        $observed,
        $reason
    ) = @_;

    my $term_end = monotonic_now() + $TERM_GRACE_SECONDS;
    while (1) {
        my ($drained, $members) = scope_and_payload_drained(
            $path, $scope_dev, $scope_ino, $leader, $status_ref, $observed
        );
        if (!defined $drained) {
            print STDERR
                "nextlevelapex-dns-process-supervisor: could not enumerate scoped processes during $reason cleanup\n";
            return 0;
        }
        return 1 if $drained;
        signal_payload_group('TERM', $leader, $leader_started) or return 0;
        signal_pinned_members('TERM', matching_observed_members($observed))
            or return 0;
        last if monotonic_now() >= $term_end;
        sleep_until_next_check($term_end);
    }

    my $kill_end = monotonic_now() + $POST_KILL_LIMIT_SECONDS;
    while (1) {
        my ($drained, $members) = scope_and_payload_drained(
            $path, $scope_dev, $scope_ino, $leader, $status_ref, $observed
        );
        if (!defined $drained) {
            print STDERR
                "nextlevelapex-dns-process-supervisor: could not enumerate scoped processes after KILL\n";
            return 0;
        }
        return 1 if $drained;
        signal_payload_group('KILL', $leader, $leader_started) or return 0;
        signal_pinned_members('KILL', matching_observed_members($observed))
            or return 0;
        last if monotonic_now() >= $kill_end;
        sleep_until_next_check($kill_end);
    }

    print STDERR
        "nextlevelapex-dns-process-supervisor: scoped processes did not drain after KILL\n";
    return 0;
}

sub drain_scope_without_child
{
    my ($path, $scope_dev, $scope_ino, $reason) = @_;
    my %observed;
    my $term_end = monotonic_now() + $TERM_GRACE_SECONDS;
    while (1) {
        my $members = scope_members($path, $scope_dev, $scope_ino);
        return 0 unless defined $members;
        remember_members(\%observed, $members);
        return 1 if !@{$members} && observed_identities_are_absent(\%observed);
        signal_pinned_members('TERM', matching_observed_members(\%observed))
            or return 0;
        last if monotonic_now() >= $term_end;
        sleep_until_next_check($term_end);
    }
    my $kill_end = monotonic_now() + $POST_KILL_LIMIT_SECONDS;
    while (1) {
        my $members = scope_members($path, $scope_dev, $scope_ino);
        return 0 unless defined $members;
        remember_members(\%observed, $members);
        return 1 if !@{$members} && observed_identities_are_absent(\%observed);
        signal_pinned_members('KILL', matching_observed_members(\%observed))
            or return 0;
        last if monotonic_now() >= $kill_end;
        sleep_until_next_check($kill_end);
    }
    print STDERR
        "nextlevelapex-dns-process-supervisor: scoped processes did not drain after KILL during $reason\n";
    return 0;
}

sub remove_scope_file
{
    my ($path, $scope_dev, $scope_ino) = @_;
    scope_file_matches($path, $scope_dev, $scope_ino) or return 0;
    unlink($path) or return 0;
    return !lstat($path);
}

sub parent_pipe_is_dead
{
    my ($selector, $reader) = @_;
    my @readable = $selector->can_read(0);
    return 0 unless @readable;
    my $byte = '';
    my $read_count;
    do {
        $read_count = sysread($reader, $byte, 1);
    } while (!defined($read_count) && $! == EINTR);
    return 1 if defined($read_count) && $read_count == 0;
    return 0;
}

sub guardian_main
{
    my (
        $scope_handle,
        $scope_path,
        $scope_dev,
        $scope_ino,
        $parent_reader,
        $deadline
    ) = @_;

    my $received_signal = 0;
    my $forced_timeout = 0;
    $SIG{HUP} = sub { $received_signal ||= 1; ++$probe_signal_generation; };
    $SIG{INT} = sub { $received_signal ||= 2; ++$probe_signal_generation; };
    $SIG{TERM} = sub { $received_signal ||= 15; ++$probe_signal_generation; };
    $SIG{USR1} = sub { $forced_timeout = 1; ++$probe_signal_generation; };
    $SIG{PIPE} = 'IGNORE';
    $SIG{CHLD} = 'DEFAULT';

    my $session = setsid();
    if ($session < 0) {
        close($scope_handle);
        return $EXIT_INTERNAL;
    }

    pipe(my $ready_reader, my $ready_writer) or do {
        close($scope_handle);
        return $EXIT_INTERNAL;
    };
    pipe(my $go_reader, my $go_writer) or do {
        close($ready_reader);
        close($ready_writer);
        close($scope_handle);
        return $EXIT_INTERNAL;
    };
    set_close_on_exec($ready_writer) or return $EXIT_INTERNAL;
    set_close_on_exec($go_reader) or return $EXIT_INTERNAL;

    my $leader = fork();
    if (!defined $leader) {
        close($scope_handle);
        return $EXIT_INTERNAL;
    }
    if ($leader == 0) {
        close($ready_reader);
        close($go_writer);
        close($parent_reader);
        reset_child_signals();

        my $payload_session = setsid();
        if ($payload_session < 0) {
            syswrite($ready_writer, "ERROR setsid\n");
            _exit($EXIT_INTERNAL);
        }
        my $child_pid = $$;
        my $child_pgid = getpgrp();
        syswrite(
            $ready_writer,
            "READY $child_pid $child_pgid $payload_session\n"
        );
        close($ready_writer);

        my $go = '';
        my $read_count;
        do {
            $read_count = sysread($go_reader, $go, 1);
        } while (!defined($read_count) && $! == EINTR);
        close($go_reader);
        defined($read_count) && $read_count == 1 && $go eq 'G'
            or _exit($EXIT_INTERNAL);

        exec {$command[0]} @command or _exit(127);
    }

    close($ready_writer);
    close($go_reader);
    my $parent_selector = IO::Select->new($parent_reader);
    my $ready_selector = IO::Select->new($ready_reader, $parent_reader);
    my $ready_line = '';
    my $parent_dead = 0;
    while ($ready_line !~ /\n/) {
        if ($received_signal || $forced_timeout || monotonic_now() >= $deadline) {
            last;
        }
        my $remaining = $deadline - monotonic_now();
        my $wait = $remaining < $POLL_SECONDS ? $remaining : $POLL_SECONDS;
        my @readable = $ready_selector->can_read($wait);
        for my $handle (@readable) {
            if (fileno($handle) == fileno($parent_reader)) {
                my $byte = '';
                my $count = sysread($parent_reader, $byte, 1);
                if (defined($count) && $count == 0) {
                    $parent_dead = 1;
                    last;
                }
                next;
            }
            my $chunk = '';
            my $count = sysread($ready_reader, $chunk, 256);
            if (defined($count) && $count > 0) {
                $ready_line .= $chunk;
            }
            elsif (defined($count) && $count == 0) {
                last;
            }
        }
        last if $parent_dead;
    }
    close($ready_reader);

    my ($leader_started, $payload_status);
    my %observed;
    if ($ready_line =~ /\AREADY ([0-9]+) ([0-9]+) ([0-9]+)\n\z/) {
        my ($reported_pid, $reported_pgid, $reported_session) = ($1 + 0, $2 + 0, $3 + 0);
        my ($actual_pid, $actual_pgid, $actual_state, $actual_started) =
            process_identity($leader);
        if (defined($actual_pid)
            && $reported_pid == $leader
            && $reported_pgid == $leader
            && $reported_session == $leader
            && $actual_pid == $leader
            && $actual_pgid == $leader
            && defined($actual_started)
            && $actual_started ne '') {
            $leader_started = $actual_started;
            $observed{$leader} = {
                pid => $leader,
                pgid => $actual_pgid,
                state => $actual_state,
                started => $actual_started,
            };
        }
    }

    if (!defined $leader_started
        || $received_signal
        || $forced_timeout
        || $parent_dead
        || monotonic_now() >= $deadline) {
        close($go_writer);
        close($scope_handle);
        my ($actual_pid, $actual_pgid, $actual_state, $actual_started) =
            process_identity($leader);
        if (!defined $leader_started && defined $actual_pid) {
            $leader_started = $actual_started;
            $observed{$leader} = {
                pid => $leader,
                pgid => $actual_pgid,
                state => $actual_state,
                started => $actual_started,
            };
        }
        my $reason = $parent_dead ? 'parent liveness lost' : 'payload setup interrupted';
        my $drained = defined($leader_started) && drain_payload(
            $scope_path,
            $scope_dev,
            $scope_ino,
            $leader,
            $leader_started,
            \$payload_status,
            \%observed,
            $reason
        );
        if ($drained && remove_scope_file($scope_path, $scope_dev, $scope_ino)) {
            return 128 + $received_signal if $received_signal;
            return $EXIT_TIMEOUT if $forced_timeout || monotonic_now() >= $deadline;
            return $EXIT_INTERNAL;
        }
        return $EXIT_INTERNAL;
    }

    my $written = syswrite($go_writer, 'G');
    close($go_writer);
    close($scope_handle);
    if (!defined($written) || $written != 1) {
        my $drained = drain_payload(
            $scope_path,
            $scope_dev,
            $scope_ino,
            $leader,
            $leader_started,
            \$payload_status,
            \%observed,
            'payload release failure'
        );
        remove_scope_file($scope_path, $scope_dev, $scope_ino) if $drained;
        return $EXIT_INTERNAL;
    }

    while (1) {
        $parent_dead ||= parent_pipe_is_dead($parent_selector, $parent_reader);
        if ($parent_dead || $received_signal || $forced_timeout || monotonic_now() >= $deadline) {
            my ($reason, $reason_exit);
            if ($parent_dead) {
                ($reason, $reason_exit) = ('parent liveness lost', $EXIT_INTERNAL);
            }
            elsif ($received_signal) {
                ($reason, $reason_exit) = ("received signal $received_signal", 128 + $received_signal);
            }
            else {
                ($reason, $reason_exit) = ("deadline of ${timeout}s exceeded", $EXIT_TIMEOUT);
            }
            my $drained = drain_payload(
                $scope_path,
                $scope_dev,
                $scope_ino,
                $leader,
                $leader_started,
                \$payload_status,
                \%observed,
                $reason
            );
            if (!$drained || !remove_scope_file($scope_path, $scope_dev, $scope_ino)) {
                return $EXIT_INTERNAL;
            }
            print STDERR
                "nextlevelapex-dns-process-supervisor: $reason; inherited-FD scope drained\n";
            return $reason_exit;
        }

        poll_payload($leader, \$payload_status) or do {
            print STDERR
                "nextlevelapex-dns-process-supervisor: could not reap payload leader $leader\n";
            return $EXIT_INTERNAL;
        };
        my $members = scope_members($scope_path, $scope_dev, $scope_ino);
        if (!defined $members) {
            # A signal may interrupt an in-flight probe. Let the normal signal,
            # timeout, or parent-loss branch own the cleanup and exit status.
            $parent_dead ||= parent_pipe_is_dead($parent_selector, $parent_reader);
            next if $parent_dead || $received_signal || $forced_timeout
                || monotonic_now() >= $deadline;
            print STDERR
                "nextlevelapex-dns-process-supervisor: could not enumerate inherited-FD scope\n";
            my $drained = drain_payload(
                $scope_path,
                $scope_dev,
                $scope_ino,
                $leader,
                $leader_started,
                \$payload_status,
                \%observed,
                'system probe failure'
            );
            remove_scope_file($scope_path, $scope_dev, $scope_ino) if $drained;
            return $EXIT_INTERNAL;
        }
        remember_members(\%observed, $members);
        if (defined($payload_status)
            && @{$members} == 0
            && observed_identities_are_absent(\%observed)) {
            remove_scope_file($scope_path, $scope_dev, $scope_ino) or do {
                print STDERR
                    "nextlevelapex-dns-process-supervisor: could not remove verified scope file\n";
                return $EXIT_INTERNAL;
            };
            return $payload_status;
        }
        sleep_until_next_check($deadline);
    }
}

my $parent_received_signal = 0;
$SIG{HUP} = sub { $parent_received_signal ||= 1; ++$probe_signal_generation; };
$SIG{INT} = sub { $parent_received_signal ||= 2; ++$probe_signal_generation; };
$SIG{TERM} = sub { $parent_received_signal ||= 15; ++$probe_signal_generation; };
$SIG{PIPE} = 'IGNORE';

my ($scope_handle, $scope_path, $scope_dev, $scope_ino) = create_scope_file();
pipe(my $parent_reader, my $parent_writer) or die "parent liveness pipe: $!\n";
set_close_on_exec($parent_reader) or die "parent liveness fcntl: $!\n";
set_close_on_exec($parent_writer) or die "parent liveness fcntl: $!\n";

my $started_at = monotonic_now();
my $deadline = $started_at + $timeout;
my $guardian = fork();
if (!defined $guardian) {
    close($scope_handle);
    unlink($scope_path);
    die "guardian fork: $!\n";
}
if ($guardian == 0) {
    close($parent_writer);
    my $exit_code = guardian_main(
        $scope_handle,
        $scope_path,
        $scope_dev,
        $scope_ino,
        $parent_reader,
        $deadline
    );
    close($parent_reader);
    _exit($exit_code);
}

close($parent_reader);
close($scope_handle);
my (undef, undef, undef, $guardian_started) = process_identity($guardian);
if (!defined($guardian_started) || $guardian_started eq '') {
    kill('KILL', $guardian);
    waitpid($guardian, 0);
    close($parent_writer);
    drain_scope_without_child(
        $scope_path, $scope_dev, $scope_ino, 'guardian identity failure'
    );
    remove_scope_file($scope_path, $scope_dev, $scope_ino)
        if scope_file_matches($scope_path, $scope_dev, $scope_ino);
    print STDERR
        "nextlevelapex-dns-process-supervisor: guardian identity verification failed\n";
    exit($parent_received_signal
        ? 128 + $parent_received_signal
        : (monotonic_now() >= $deadline ? $EXIT_TIMEOUT : $EXIT_INTERNAL));
}

my $signal_relayed = 0;
my $timeout_relayed = 0;
my $guardian_status;
while (1) {
    my $waited;
    do {
        $waited = waitpid($guardian, WNOHANG);
    } while ($waited == -1 && $! == EINTR);
    if ($waited == $guardian) {
        $guardian_status = wait_status_to_exit($?);
        last;
    }
    if ($waited == -1) {
        $guardian_status = $EXIT_INTERNAL;
        last;
    }

    if ($parent_received_signal && !$signal_relayed) {
        if (exact_process_matches($guardian, $guardian_started)) {
            kill($parent_received_signal, $guardian);
        }
        $signal_relayed = 1;
    }
    if (monotonic_now() >= $deadline && !$timeout_relayed) {
        if (exact_process_matches($guardian, $guardian_started)) {
            kill('USR1', $guardian);
        }
        $timeout_relayed = 1;
    }

    my $hard_limit = $deadline
        + $TERM_GRACE_SECONDS
        + $POST_KILL_LIMIT_SECONDS
        + $GUARDIAN_HARD_LIMIT_SECONDS;
    if (monotonic_now() >= $hard_limit) {
        if (exact_process_matches($guardian, $guardian_started)) {
            kill('KILL', $guardian);
        }
        waitpid($guardian, 0);
        $guardian_status = $parent_received_signal
            ? 128 + $parent_received_signal
            : ($timeout_relayed ? $EXIT_TIMEOUT : $EXIT_INTERNAL);
        last;
    }
    sleep(monotonic_now() + $POLL_SECONDS < $hard_limit
        ? $POLL_SECONDS
        : $hard_limit - monotonic_now());
}
close($parent_writer);

if (scope_file_matches($scope_path, $scope_dev, $scope_ino)) {
    my $drained = drain_scope_without_child(
        $scope_path, $scope_dev, $scope_ino, 'guardian exit recovery'
    );
    if (!$drained || !remove_scope_file($scope_path, $scope_dev, $scope_ino)) {
        print STDERR
            "nextlevelapex-dns-process-supervisor: guardian exited without a verified empty scope\n";
        exit($EXIT_INTERNAL);
    }
}

exit($parent_received_signal
    ? 128 + $parent_received_signal
    : ($timeout_relayed ? $EXIT_TIMEOUT : $guardian_status));
