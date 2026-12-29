#!/usr/bin/env perl

#
# Finds where t/06.pipeline.t hangs on GNU/Hurd, and whether SimpleFlow is
# needed for the hang at all.
#
# CPAN Testers report c5b5ae1e-ecdc-11f1-bfb0-a156498bbb5c (SimpleFlow 0.1962,
# perl 5.24.4, x86_64-gnu-thread-multi, GNU Mach 1.8, one CPU) timed out in
# t/06.pipeline.t, as 0.196 and 0.1961 had on the same machine; perl 5.44.0
# there passed. The tester found the second subtest stuck with parallel()'s
# three workers forked, all four processes idle, and no command started by
# any worker. This script runs, each under a time limit:
#
#   1. a ladder of probes, from a bare fork and exec up to parallel() itself.
#      Probes 1-6 use no SimpleFlow: each adds one thing parallel() and
#      task() do (nested forks, three workers at once, held signals and
#      handlers, a process group and a close-on-exec pipe, /dev/tty and a
#      dup2 capture). The first to hang names the ingredient.
#   2. t/06.pipeline.t as it is.
#   3. t/06.pipeline.t under Devel::SFTrace (beside this script), which logs
#      every statement of SimpleFlow.pm and the test, per process.
#
# Whatever outlives its limit is examined before it is killed: the process
# tree from /proc, ps, each process's last traced statements, and a gdb
# backtrace of every thread of every process in the tree, if gdb is
# installed. Everything is printed to STDOUT; nothing else is written outside
# a temporary directory, which is removed at the end.
#
# Run from the top of an unpacked SimpleFlow distribution, under each perl
# to compare:
#
#   perl hurd-debug/run.pl 2>&1 | tee hurd-debug-5.24.out
#
# Options: --limit S (seconds for each t/06 run, default 60), --probe-limit S
# (default 20), --only probes|t06|trace, and --selftest-hang, which adds a
# probe that hangs on purpose, to check the examination on a machine where
# nothing else does.
#
# The limits: t/06.pipeline.t takes 1.4 s here (perl 5.44.0, Linux), and its
# longest wait gives up by itself after 10 s; on the Hurd smoker perl 5.44.0
# ran the whole suite of 13 files in 63 s. A probe takes 0.1 s here. Each
# limit is at least four times what a healthy run needs there.
#
# Not part of the distribution (MANIFEST.SKIP); written for perl 5.10 and
# later, core modules only.
#

use strict;
use warnings;
require 5.010;
use feature 'say';
use Config;
use Cwd ();
use Fcntl ();
use File::Spec;
use File::Temp 'tempdir';
use FindBin ();
use Getopt::Long 'GetOptions';
use POSIX ();
use Time::HiRes ();

my %opt = (limit => 60, 'probe-limit' => 20);
GetOptions(\%opt, 'limit=i', 'probe-limit=i', 'only=s', 'selftest-hang')
	or die "usage: $0 [--limit S] [--probe-limit S] [--only probes|t06|trace] [--selftest-hang]\n";
$| = 1;

my $root = Cwd::getcwd();
die "run this from the top of an unpacked SimpleFlow distribution: no lib/SimpleFlow.pm or t/06.pipeline.t in $root\n"
	if not ((-f 'lib/SimpleFlow.pm') && (-f 't/06.pipeline.t'));
my $lib = File::Spec->catdir($root, 'lib');
my $kit = $FindBin::Bin; # holds Devel/SFTrace.pm
my $tmp = tempdir('sf-hurd-XXXXXX', TMPDIR => 1, CLEANUP => 1);
my $gdb = find_program('gdb');
my $ps  = find_program('ps');

section('Environment');
say "perl $^V at $^X";
say "osname $^O, osvers $Config{osvers}, archname $Config{archname}";
say 'uname: ', capture_cmd(['uname', '-a'], 10) if find_program('uname');
say join ' ', map { "$_=" . ($Config{$_} // 'undef') }
	qw(useithreads usemultiplicity d_fork d_pseudofork d_waitpid d_wait4 d_sigaction d_sigprocmask d_setpgrp d_setpgid d_flock d_fcntl_can_lock d_nanosleep d_usleep d_ualarm);
foreach my $module (qw(POSIX Time::HiRes Storable File::Temp Data::Printer Devel::Confess)) {
	(my $file = "$module.pm") =~ s{::}{/}g;
	my $version = eval { require $file; $module->VERSION } // "not loaded: $@";
	say "$module $version";
}
say 'SimpleFlow ', (slurp('lib/SimpleFlow.pm') =~ /\$VERSION\s*=\s*'([^']+)'/ ? $1 : 'version not found');
say '/proc: ', ((-r '/proc/self/stat') ? 'readable' : 'not available, so the process tree comes from ps alone');
say 'gdb: ', $gdb // 'not found, so no backtraces';
say 'ps: ',  $ps  // 'not found';

# --- the probes ---------------------------------------------------------------
# One script, steered by key=value arguments, so that each probe differs from
# the one before it in exactly the switch named. Every process says what it is
# about to do on its own copy of STDERR, unbuffered, so that the output of a
# hung probe ends at the step each process reached.
my $PROBE = <<'END_PROBE';
use strict; use warnings; use POSIX (); use Time::HiRes (); use Fcntl ();
my %f = (workers => 1, nest => 1, masks => 0, pipe => 0, capture => 0, map { split /=/, $_, 2 } @ARGV);
open my $LOG, '>&', \*STDERR or die "cannot dup STDERR: $!"; # fd 2 itself is redirected by capture=1
sub step { syswrite $LOG, sprintf("%.3f [%d] %s\n", Time::HiRes::time(), $$, join(' ', @_)) }
my @interrupts = qw(HUP INT QUIT TERM);
sub sigset { no strict 'refs'; POSIX::SigSet->new(map { &{"POSIX::SIG$_"}() } @_) }
sub command {
	my ($who, $restore) = @_;
	my ($held, $before);
	if ($f{masks}) {
		$before = POSIX::SigSet->new;
		POSIX::sigprocmask(POSIX::SIG_BLOCK(), sigset(@interrupts, 'TSTP'), $before) or die "sigprocmask: $!";
		$restore //= $before;
	}
	my ($r, $w);
	if ($f{pipe}) {
		pipe($r, $w) or die "pipe: $!";
		fcntl($w, Fcntl::F_SETFD(), Fcntl::FD_CLOEXEC()) or die "fcntl: $!";
	}
	step("$who: forking the command");
	my $g = fork;
	die "$who: fork: $!" if not defined $g;
	if ($g == 0) {
		close $r if $f{pipe};
		setpgrp(0, 0) if $f{pipe};
		POSIX::sigprocmask(POSIX::SIG_SETMASK(), $restore) if $f{masks};
		no warnings 'exec';
		exec { $^X } $^X, '-e', 'print qq{the command ran\n}' or 1;
		syswrite $w, ($! + 0) if $f{pipe};
		POSIX::_exit(127);
	}
	step("$who: forked the command as $g");
	if ($f{pipe}) {
		close $w;
		my $got = sysread $r, my $errno, 16;
		step("$who: the exec check returned " . ($got // "undef: $!"));
		close $r;
	}
	my $status;
	{
		local @SIG{@interrupts} = (sub { step("$who: got $_[0]"); kill $_[0], -$g }) x @interrupts if $f{masks};
		POSIX::sigprocmask(POSIX::SIG_SETMASK(), $restore) if $f{masks};
		step("$who: waiting for $g");
		waitpid $g, ($f{pipe} ? POSIX::WUNTRACED() : 0);
		$status = $?;
	}
	step("$who: the command ended, status $status");
	return $status;
}
sub worker {
	my ($i, $restore) = @_;
	$SIG{$_} = 'DEFAULT' foreach @interrupts;
	step("worker $i: started");
	my (@tmp, %saved);
	if ($f{capture}) {
		if (open my $tty, '+<', '/dev/tty') { step("worker $i: opened /dev/tty") } else { step("worker $i: no /dev/tty: $!") }
		require File::Temp;
		@tmp = (File::Temp->new, File::Temp->new);
		foreach my $fd (1, 2) {
			$saved{$fd} = POSIX::dup($fd);
			defined POSIX::dup2(fileno $tmp[$fd - 1], $fd) or die "dup2: $!";
		}
		step("worker $i: fds 1 and 2 redirected");
	}
	my $status = command("worker $i", $f{masks} ? $restore : undef);
	if ($f{capture}) {
		POSIX::dup2($saved{$_}, $_), POSIX::close($saved{$_}) foreach 1, 2;
		require Storable;
		Storable::nstore({ status => $status }, $tmp[0]->filename);
		step("worker $i: record stored");
	}
	step("worker $i: exiting");
}
my %running;
{
	local @SIG{@interrupts} = (sub { kill $_[0], keys %running }) x @interrupts if $f{masks};
	if (not $f{nest}) {
		command('parent');
	} else {
		foreach my $i (1 .. $f{workers}) {
			my $before = POSIX::SigSet->new;
			if ($f{masks}) { POSIX::sigprocmask(POSIX::SIG_BLOCK(), sigset(@interrupts), $before) or die "sigprocmask: $!" }
			step("parent: forking worker $i");
			my $pid = fork;
			die "fork: $!" if not defined $pid;
			if ($pid == 0) {
				eval { worker($i, $before); 1 } or step("worker $i: died: $@");
				POSIX::_exit(0);
			}
			$running{$pid} = $i;
			POSIX::sigprocmask(POSIX::SIG_SETMASK(), $before) if $f{masks};
			step("parent: forked worker $i as $pid");
		}
		while (%running) {
			foreach my $pid (keys %running) {
				my $waited = waitpid($pid, POSIX::WNOHANG());
				next if not (($waited == $pid) || ($waited == -1));
				step("parent: worker $running{$pid} ($pid) ended, status $?");
				delete $running{$pid};
			}
			Time::HiRes::sleep(0.02) if %running;
		}
	}
}
print "ok\n";
END_PROBE

my $IN_CHILD = <<'END_IN_CHILD';
use strict; use warnings; use POSIX (); use SimpleFlow 'task';
my $p = fork;
die "fork: $!" if not defined $p;
if ($p == 0) {
	my $t = eval { task(cmd => [$^X, '-e', 'print 1'], quiet => 1) };
	syswrite STDERR, "[$$] task() returned " . ((defined $t) ? "exit $t->{exit}" : "nothing: $@") . "\n";
	POSIX::_exit(0);
}
waitpid $p, 0;
print "ok\n";
END_IN_CHILD
my $PARALLEL = q{use strict; use warnings; use SimpleFlow 'parallel'; my ($jobs, $n) = @ARGV; }
	. q{my @r = parallel(jobs => $jobs, tasks => [map { { cmd => [$^X, '-e', 'print 1'], quiet => 1 } } 1 .. $n]); }
	. q{print scalar(@r), " records\nok\n"};

my @probes = (
	['1 fork and exec, nothing nested',                          [$^X, '-e', $PROBE, 'nest=0']],
	['2 a forked perl forks and execs (one worker)',             [$^X, '-e', $PROBE, 'workers=1']],
	['3 three such workers at once',                             [$^X, '-e', $PROBE, 'workers=3']],
	['4 3, holding signals across each fork, with handlers',     [$^X, '-e', $PROBE, 'workers=3', 'masks=1']],
	['5 4, plus setpgrp and a close-on-exec pipe',               [$^X, '-e', $PROBE, 'workers=3', 'masks=1', 'pipe=1']],
	['6 5, plus /dev/tty, a dup2 capture and Storable',          [$^X, '-e', $PROBE, 'workers=3', 'masks=1', 'pipe=1', 'capture=1']],
	['7 SimpleFlow task() in a forked child',                    [$^X, "-I$lib", '-e', $IN_CHILD]],
	['8 SimpleFlow parallel(), jobs 2, one task',                [$^X, "-I$lib", '-e', $PARALLEL, 2, 1]],
	['9 SimpleFlow parallel(), jobs 3, three tasks (as t/06)',   [$^X, "-I$lib", '-e', $PARALLEL, 3, 3]],
);
# a worker waiting on a command that sleeps: the shape the tester saw, plus the
# command
my $HANG = q{my $w = fork; if (not $w) { my $g = fork; if (not $g) { exec $^X, '-e', 'sleep 1000' } waitpid $g, 0; exit } waitpid $w, 0};
unshift @probes, ['0 self-test: hangs on purpose', [$^X, '-e', $HANG]] if $opt{'selftest-hang'};

my @summary;
if (want('probes')) {
	foreach my $probe (@probes) {
		my ($name, $cmd) = @$probe;
		my $limit = ($name =~ /\A0 /) ? 3 : $opt{'probe-limit'};
		push @summary, [$name, supervise("probe $name", $cmd, $limit, {})];
	}
}
my $t06 = File::Spec->catfile('t', '06.pipeline.t');
if (want('t06')) {
	push @summary, ['t/06.pipeline.t', supervise('t/06.pipeline.t', [$^X, "-I$lib", $t06], $opt{limit}, {})];
}
if (want('trace')) {
	my $trace_dir = File::Spec->catdir($tmp, 'trace');
	mkdir $trace_dir or die "cannot make $trace_dir: $!";
	push @summary, ['t/06.pipeline.t under Devel::SFTrace',
		supervise('t/06.pipeline.t under Devel::SFTrace', [$^X, "-I$kit", '-d:SFTrace', "-I$lib", $t06], $opt{limit},
			{ SF_TRACE_DIR => $trace_dir }, $trace_dir)];
}

section('Summary');
printf "%-60s %s\n", @$_ foreach @summary;
exit 0;

# --- helpers ------------------------------------------------------------------

sub want { return ((not defined $opt{only}) || ($opt{only} eq shift)) ? 1 : 0 }

sub section { say ''; say '=' x 78; say shift; say '=' x 78 }

sub slurp {
	my $file = shift;
	open my $fh, '<', $file or return '';
	local $/;
	return scalar <$fh>;
}

sub find_program {
	my $name = shift;
	foreach my $dir (File::Spec->path) {
		my $path = File::Spec->catfile($dir, $name);
		return $path if -x $path;
	}
	return undef;
}

# Start @$cmd as the leader of a new process group, with STDOUT and STDERR in
# $out, so that the whole group can be killed, and nothing it inherits leaves a
# signal blocked or ignored. Returns its pid.
sub start {
	my ($cmd, $out, $env) = @_;
	my $pid = fork;
	die "fork() failed: $!" if not defined $pid;
	if ($pid == 0) {
		setpgrp(0, 0);
		$SIG{$_} = 'DEFAULT' foreach qw(HUP INT QUIT TERM ALRM CHLD);
		POSIX::sigprocmask(POSIX::SIG_SETMASK(), POSIX::SigSet->new);
		open STDIN, '<', File::Spec->devnull;
		open STDOUT, '>', $out or POSIX::_exit(126);
		open STDERR, '>&', \*STDOUT or POSIX::_exit(126);
		$ENV{$_} = $env->{$_} foreach keys %$env;
		no warnings 'exec';
		exec { $cmd->[0] } @$cmd or POSIX::_exit(127);
	}
	return $pid;
}

# Wait up to $limit seconds for $pid. Returns its wait status, or undef if it
# is still running, and the seconds waited.
sub wait_for {
	my ($pid, $limit) = @_;
	my $t0 = Time::HiRes::time();
	while (1) {
		my $waited = waitpid($pid, POSIX::WNOHANG());
		return ($?, Time::HiRes::time() - $t0) if $waited == $pid;
		return (-1, Time::HiRes::time() - $t0) if $waited == -1;
		return (undef, Time::HiRes::time() - $t0) if Time::HiRes::time() - $t0 > $limit;
		Time::HiRes::sleep(0.05);
	}
}

sub describe_status {
	my $status = shift;
	return 'could not be waited for' if $status == -1;
	return 'killed by signal ' . ($status & 127) if $status & 127;
	return 'exit ' . ($status >> 8);
}

# Run a helper (uname, ps, gdb) and return what it printed. It gets its own
# limit, since on a machine where processes hang a helper may hang as well.
sub capture_cmd {
	my ($cmd, $limit) = @_;
	my $out = File::Spec->catfile($tmp, 'helper.out');
	my $pid = start($cmd, $out, {});
	my ($status) = wait_for($pid, $limit);
	my $note = '';
	if (not defined $status) {
		kill 'KILL', -$pid, $pid;
		wait_for($pid, 10);
		$note = "\n[@$cmd did not finish in $limit s and was killed]";
	}
	my $text = slurp($out);
	unlink $out;
	chomp $text;
	return $text . $note;
}

# pid => [ppid, pgrp, state, name] for every process /proc shows; empty
# without /proc.
sub process_table {
	my %table;
	opendir my $dh, '/proc' or return %table;
	foreach my $pid (grep { /\A[0-9]+\z/ } readdir $dh) {
		my $stat = slurp("/proc/$pid/stat");
		next if $stat !~ /\A([0-9]+) \((.*)\) (\S) (-?[0-9]+) (-?[0-9]+)/s;
		$table{$1} = [$4, $5, $3, $2];
	}
	return %table;
}

# $root and every process descended from it, parents first.
sub tree_of {
	my ($root_pid, %table) = @_;
	my @tree = ($root_pid);
	for (my $i = 0; $i < @tree; $i++) {
		my $parent = $tree[$i];
		push @tree, sort { $a <=> $b } grep { $table{$_}[0] == $parent } keys %table;
	}
	return @tree;
}

sub supervise {
	my ($name, $cmd, $limit, $env, $trace_dir) = @_;
	section("$name (limit $limit s)");
	my $out = File::Spec->catfile($tmp, 'run.out');
	my $pid = start($cmd, $out, $env);
	my ($status, $took) = wait_for($pid, $limit);
	if (defined $status) {
		my $text = slurp($out);
		my $verdict = (($status == 0) ? 'passed' : 'FAILED: ' . describe_status($status)) . sprintf(' in %.2f s', $took);
		say $verdict;
		say '--- output ---';
		print $text;
		say '--- end of output ---';
		if (defined $trace_dir) {
			opendir my $dh, $trace_dir or die;
			say 'trace files written: ', scalar(grep { /\Atrace\./ } readdir $dh);
		}
		unlink $out;
		return $verdict;
	}
	say "HUNG: still running after $limit s; examining it before killing it";
	say '--- output so far ---';
	print slurp($out);
	say '--- end of output so far ---';
	my %table = process_table();
	my @tree = tree_of($pid, %table);
	say '';
	say '--- process tree, from /proc ---';
	if (scalar keys %table) {
		printf "%7s %7s %7s %5s  %s\n", 'PID', 'PPID', 'PGRP', 'STATE', 'NAME';
		printf "%7d %7d %7d %5s  %s\n", $_, @{ $table{$_} } foreach grep { $table{$_} } @tree;
	} else {
		say '(no /proc: only the process started here is known)';
	}
	if (defined $ps) {
		my $all = capture_cmd([$ps, '-e', '-f'], 30);
		my %in_tree = map { ($_ => 1) } @tree;
		my @lines = split /\n/, $all;
		my @mine = grep { my @w = split ' ', $_; grep { $in_tree{$_} } @w } @lines;
		say '';
		say '--- ps -e -f, the lines naming a process in the tree ---';
		say $lines[0] // '' if @lines;
		say $_ foreach ((scalar(keys %table) && @mine) ? @mine : @lines[1 .. $#lines]);
	}
	if (defined $trace_dir) {
		say '';
		say '--- the last 40 traced statements of each process ---';
		opendir my $dh, $trace_dir or die;
		foreach my $file (sort grep { /\Atrace\./ } readdir $dh) {
			my @lines = split /\n/, slurp(File::Spec->catfile($trace_dir, $file));
			my ($traced_pid) = $file =~ /([0-9]+)\z/;
			my $state = $table{$traced_pid} ? "still running, state $table{$traced_pid}[2]" : 'gone';
			say "$file ($state): ", shift(@lines);
			say "  $_" foreach @lines[(($#lines > 39) ? $#lines - 39 : 0) .. $#lines];
		}
	}
	if (defined $gdb) {
		foreach my $each (@tree) {
			say '';
			say "--- gdb backtrace of every thread of $each ---";
			say capture_cmd([$gdb, '-batch', '-nx', '-p', $each, '-ex', 'info threads', '-ex', 'thread apply all bt'], 90);
		}
	}
	kill 'KILL', -$pid;
	kill 'KILL', @tree;
	my ($killed) = wait_for($pid, 10);
	say '';
	say(defined $killed ? 'killed' : 'did not die within 10 s of SIGKILL');
	unlink $out;
	return "HUNG after $limit s";
}
