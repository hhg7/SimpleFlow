package Devel::SFTrace;

#
# A line tracer for finding where a process stops, loaded as
# "perl -d:SFTrace". Every statement executed in SimpleFlow.pm, in
# t/06.pipeline.t or in t/lib/CaptureStd.pm is appended, with the time, to a
# file of its own process: $ENV{SF_TRACE_DIR}/trace.<pid>. The last line of
# each file is the last statement that process began, so a process that hangs
# says where it hangs.
#
# Each line is written with syswrite, unbuffered, because a hung process never
# flushes a buffer, and the file is reopened in the first statement a new
# process runs, since a forked child would otherwise go on writing into its
# parent's file. Nothing here is Devel::Trace, which is not core and prints
# to STDERR -- which the code under test redirects.
#
# Written for the GNU/Hurd hang of SimpleFlow 0.1962 in t/06.pipeline.t
# (CPAN Testers report c5b5ae1e-ecdc-11f1-bfb0-a156498bbb5c); not part of
# the distribution.
#

use strict;
use warnings;
use Fcntl ();
use Time::HiRes ();

my $dir   = $ENV{SF_TRACE_DIR};
my $match = qr{(?:SimpleFlow\.pm|06\.pipeline\.t|CaptureStd\.pm)\z};
my $fh;
my $owner = 0; # the pid $fh was opened by; 0 = not opened yet

package DB;

sub DB {
	return if not defined $dir;
	my (undef, $file, $line) = caller;
	return if $file !~ $match;
	if ($owner != $$) {
		my $path = "$dir/trace.$$";
		sysopen($fh, $path, Fcntl::O_WRONLY() | Fcntl::O_CREAT() | Fcntl::O_APPEND()) or return;
		$owner = $$;
		syswrite $fh, sprintf("pid %d, parent %d\n", $$, getppid());
	}
	(my $short = $file) =~ s{.*[/\\]}{};
	syswrite $fh, sprintf("%.3f %s:%d\n", Time::HiRes::time(), $short, $line);
	return;
}

# perl calls DB::DB before each statement only while $DB::single, $DB::trace
# or $DB::signal is true; with -d:Module and no perl5db.pl nothing sets them.
# Set only here, once DB::DB is defined: set earlier, perl dies "No DB::DB
# routine defined". -d also sets $^P's 0x01 bit, which routes every sub call
# through DB::sub; that is cleared, so that the code under test runs its own
# calls unchanged.
$DB::trace = 1;
$^P &= ~0x01;

1;
