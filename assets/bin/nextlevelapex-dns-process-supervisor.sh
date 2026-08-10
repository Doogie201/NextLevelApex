#!/usr/bin/perl

use strict;
use warnings;

use Errno qw(EINTR ESRCH);
use Fcntl qw(FD_CLOEXEC F_SETFD);
use IO::Select;
use POSIX qw(_exit setsid);
use Time::HiRes qw(CLOCK_MONOTONIC clock_gettime sleep);

my $EXIT_USAGE = 64;
my $EXIT_INTERNAL = 125;
my $EXIT_TIMEOUT = 124;
my $TERM_GRACE_SECONDS = 2;
my $POLL_SECONDS = 0.20;
my $POST_KILL_LIMIT_SECONDS = 10;

sub usage
{
    print STDERR
        "Usage: nextlevelapex-dns-process-supervisor.sh --timeout SECONDS -- COMMAND [ARG ...]\n";
    exit $EXIT_USAGE;
}

@ARGV >= 4 && $ARGV[0] eq '--timeout' or usage();
shift @ARGV;
my $timeout = shift @ARGV;
defined($timeout) && $timeout =~ /\A[1-9][0-9]*\z/ && $timeout < 300 or usage();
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
    $SIG{PIPE} = 'DEFAULT';
    $SIG{CHLD} = 'DEFAULT';
}

sub capture_system_output
{
    my (@argv) = @_;
    my $reader;
    my $capture_pid = open($reader, '-|');
    return undef unless defined $capture_pid;

    if ($capture_pid == 0) {
        reset_child_signals();
        $ENV{LC_ALL} = 'C';
        open(STDERR, '>', '/dev/null') or _exit(127);
        exec {$argv[0]} @argv or _exit(127);
    }

    local $/;
    my $output = <$reader>;
    my $closed = close($reader);
    return undef unless $closed;
    return defined($output) ? $output : '';
}

sub process_identity
{
    my ($pid) = @_;
    my $output = capture_system_output(
        '/bin/ps', '-p', "$pid", '-o', 'pid=,pgid=,stat=,lstart='
    );
    return unless defined $output;
    return unless $output =~ /\A\s*([0-9]+)\s+([0-9]+)\s+(\S+)\s+(.+?)\s*\z/s;
    return ($1 + 0, $2 + 0, $3, $4);
}

sub process_group_members
{
    my ($wanted_pgid) = @_;
    my $output = capture_system_output('/bin/ps', '-axo', 'pid=,pgid=,stat=');
    return undef unless defined $output;

    my @members;
    for my $line (split /\n/, $output) {
        next unless $line =~ /\A\s*([0-9]+)\s+([0-9]+)\s+(\S+)\s*\z/;
        next unless ($2 + 0) == $wanted_pgid;
        push @members, [$1 + 0, $3];
    }
    return \@members;
}

sub exact_leader_matches
{
    my ($leader, $leader_started) = @_;
    my ($actual_pid, $actual_pgid, undef, $actual_started) = process_identity($leader);
    return 0 unless defined $actual_pid;
    return $actual_pid == $leader
        && $actual_pgid == $leader
        && $actual_started eq $leader_started;
}

sub group_is_settled
{
    my ($leader) = @_;
    my $members = process_group_members($leader);
    return undef unless defined $members;
    return 0 unless @{$members} == 1;
    return $members->[0][0] == $leader && $members->[0][1] =~ /\AZ/;
}

sub group_is_absent
{
    my ($leader) = @_;
    my $members = process_group_members($leader);
    return undef unless defined $members;
    return @{$members} == 0;
}

sub wait_status_to_exit
{
    my ($status) = @_;
    return ($status >> 8) & 255 if ($status & 127) == 0;
    return 128 + ($status & 127);
}

sub reap_leader
{
    my ($leader) = @_;
    my $waited;
    do {
        $waited = waitpid($leader, 0);
    } while ($waited == -1 && $! == EINTR);
    return undef unless $waited == $leader;
    return wait_status_to_exit($?);
}

sub sleep_until_next_check
{
    my ($end) = @_;
    my $remaining = $end - monotonic_now();
    return if $remaining <= 0;
    sleep($remaining < $POLL_SECONDS ? $remaining : $POLL_SECONDS);
}

sub terminate_process_group
{
    my ($leader, $leader_started, $reason_exit, $reason) = @_;

    exact_leader_matches($leader, $leader_started) or do {
        print STDERR
            "nextlevelapex-dns-process-supervisor: refusing $reason cleanup: leader identity changed\n";
        return $EXIT_INTERNAL;
    };

    kill('TERM', -$leader) or do {
        if ($! != ESRCH) {
            print STDERR
                "nextlevelapex-dns-process-supervisor: could not TERM process group $leader: $!\n";
            return $EXIT_INTERNAL;
        }
    };

    my $grace_end = monotonic_now() + $TERM_GRACE_SECONDS;
    my $settled = 0;
    while (monotonic_now() < $grace_end) {
        my $state = group_is_settled($leader);
        if (defined($state) && $state) {
            $settled = 1;
            last;
        }
        sleep_until_next_check($grace_end);
    }

    if (!$settled) {
        exact_leader_matches($leader, $leader_started) or do {
            print STDERR
                "nextlevelapex-dns-process-supervisor: refusing KILL: leader identity changed\n";
            return $EXIT_INTERNAL;
        };
        kill('KILL', -$leader) or do {
            if ($! != ESRCH) {
                print STDERR
                    "nextlevelapex-dns-process-supervisor: could not KILL process group $leader: $!\n";
                return $EXIT_INTERNAL;
            }
        };

        my $kill_end = monotonic_now() + $POST_KILL_LIMIT_SECONDS;
        while (monotonic_now() < $kill_end) {
            my $state = group_is_settled($leader);
            if (defined($state) && $state) {
                $settled = 1;
                last;
            }
            sleep_until_next_check($kill_end);
        }
    }

    if (!$settled) {
        print STDERR
            "nextlevelapex-dns-process-supervisor: process group $leader did not drain after KILL\n";
        return $EXIT_INTERNAL;
    }

    my $payload_exit = reap_leader($leader);
    defined($payload_exit) or do {
        print STDERR
            "nextlevelapex-dns-process-supervisor: could not reap command leader $leader\n";
        return $EXIT_INTERNAL;
    };

    my $absent = group_is_absent($leader);
    if (!defined($absent) || !$absent) {
        print STDERR
            "nextlevelapex-dns-process-supervisor: process group $leader remained after reap\n";
        return $EXIT_INTERNAL;
    }

    print STDERR
        "nextlevelapex-dns-process-supervisor: $reason; process group $leader drained\n";
    return $reason_exit;
}

my $received_signal = 0;
$SIG{HUP} = sub { $received_signal ||= 1; };
$SIG{INT} = sub { $received_signal ||= 2; };
$SIG{TERM} = sub { $received_signal ||= 15; };
$SIG{PIPE} = 'IGNORE';

pipe(my $ready_reader, my $ready_writer) or die "pipe: $!\n";
pipe(my $go_reader, my $go_writer) or die "pipe: $!\n";
fcntl($ready_writer, F_SETFD, FD_CLOEXEC) or die "fcntl: $!\n";
fcntl($go_reader, F_SETFD, FD_CLOEXEC) or die "fcntl: $!\n";

my $started_at = monotonic_now();
my $deadline = $started_at + $timeout;
my $leader = fork();
defined($leader) or die "fork: $!\n";

if ($leader == 0) {
    close($ready_reader);
    close($go_writer);
    reset_child_signals();

    my $session = setsid();
    if ($session < 0) {
        print {$ready_writer} "ERROR setsid\n";
        _exit($EXIT_INTERNAL);
    }
    my $child_pid = $$;
    my $child_pgid = getpgrp();
    print {$ready_writer} "READY $child_pid $child_pgid $session\n";
    close($ready_writer);

    my $go = '';
    my $read_count;
    do {
        $read_count = sysread($go_reader, $go, 1);
    } while (!defined($read_count) && $! == EINTR);
    close($go_reader);
    defined($read_count) && $read_count == 1 && $go eq 'G' or _exit($EXIT_INTERNAL);

    exec {$command[0]} @command or _exit(127);
}

close($ready_writer);
close($go_reader);

my $selector = IO::Select->new($ready_reader);
my $ready_line = '';
while ($ready_line !~ /\n/) {
    if ($received_signal || monotonic_now() >= $deadline) {
        close($go_writer);
        kill('KILL', $leader);
        reap_leader($leader);
        exit($received_signal ? 128 + $received_signal : $EXIT_TIMEOUT);
    }

    my $remaining = $deadline - monotonic_now();
    my $wait = $remaining < $POLL_SECONDS ? $remaining : $POLL_SECONDS;
    my @readable = $selector->can_read($wait);
    next unless @readable;
    my $chunk = '';
    my $read_count = sysread($ready_reader, $chunk, 256);
    if (!defined($read_count)) {
        next if $! == EINTR;
        last;
    }
    last if $read_count == 0;
    $ready_line .= $chunk;
}
close($ready_reader);

if ($ready_line !~ /\AREADY ([0-9]+) ([0-9]+) ([0-9]+)\n\z/) {
    close($go_writer);
    reap_leader($leader);
    print STDERR "nextlevelapex-dns-process-supervisor: command session setup failed\n";
    exit($EXIT_INTERNAL);
}
my ($reported_pid, $reported_pgid, $reported_session) = ($1 + 0, $2 + 0, $3 + 0);
my ($actual_pid, $actual_pgid, undef, $leader_started) = process_identity($leader);
if (!defined($actual_pid)
    || $reported_pid != $leader
    || $reported_pgid != $leader
    || $reported_session != $leader
    || $actual_pid != $leader
    || $actual_pgid != $leader
    || !defined($leader_started)
    || $leader_started eq '') {
    close($go_writer);
    kill('KILL', $leader);
    reap_leader($leader);
    print STDERR
        "nextlevelapex-dns-process-supervisor: command leader identity verification failed\n";
    exit($EXIT_INTERNAL);
}

my $written = syswrite($go_writer, 'G');
close($go_writer);
if (!defined($written) || $written != 1) {
    kill('KILL', -$leader);
    reap_leader($leader);
    print STDERR "nextlevelapex-dns-process-supervisor: could not release command leader\n";
    exit($EXIT_INTERNAL);
}

while (1) {
    if ($received_signal) {
        my $signal = $received_signal;
        my $exit_code = terminate_process_group(
            $leader,
            $leader_started,
            128 + $signal,
            "received signal $signal"
        );
        exit($exit_code);
    }

    if (monotonic_now() >= $deadline) {
        my $exit_code = terminate_process_group(
            $leader,
            $leader_started,
            $EXIT_TIMEOUT,
            "deadline of ${timeout}s exceeded"
        );
        exit($exit_code);
    }

    my $settled = group_is_settled($leader);
    if (defined($settled) && $settled) {
        my $payload_exit = reap_leader($leader);
        defined($payload_exit) or do {
            print STDERR
                "nextlevelapex-dns-process-supervisor: could not reap command leader $leader\n";
            exit($EXIT_INTERNAL);
        };
        my $absent = group_is_absent($leader);
        if (!defined($absent) || !$absent) {
            print STDERR
                "nextlevelapex-dns-process-supervisor: descendants remained after normal exit\n";
            exit($EXIT_INTERNAL);
        }
        exit($payload_exit);
    }

    sleep_until_next_check($deadline);
}
