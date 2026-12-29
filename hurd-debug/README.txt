Debugging kit for the t/06.pipeline.t hang on GNU/Hurd (SimpleFlow 0.1962)

It needs only core Perl modules. gdb is optional, but if it is installed the
kit also prints a backtrace of every thread of each hung process, which is
the part most likely to show where they are stuck.

1. Unpack SimpleFlow-0.1962.tar.gz. The copy cpanm left in ~/.cpanm/work will
   do. Then copy this hurd-debug/ directory into the top of it, next to lib/
   and t/. You don't need to run "make".

2. From that top directory, run it under each perl:

     /path/to/perl-5.24/bin/perl hurd-debug/run.pl 2>&1 | tee hurd-debug-5.24.out
     /path/to/perl-5.44/bin/perl hurd-debug/run.pl 2>&1 | tee hurd-debug-5.44.out

   On Linux the whole run takes about 7 s. On the Hurd, expect up to a few
   minutes for each run that hangs: each one is given 20 s (a probe) or 60 s
   (t/06), then examined and killed. Every process it starts is killed
   before it moves on, so nothing should be left behind; "ps" afterwards
   would show it if anything was.

3. Send back both .out files.

What it runs:

  - Probes 1-6 use no SimpleFlow. Each one repeats what parallel() and task()
    do, adding one step at a time: a fork and exec; a forked perl that forks
    and execs; three of those at once; signals held across each fork, with
    handlers installed; setpgrp and a close-on-exec pipe; and /dev/tty, a
    dup2 capture and Storable. Each process prints every step it starts, so
    the output of a probe that hangs shows where each process stopped.
  - Probes 7-9 run SimpleFlow's task() in a forked child, then parallel()
    with one worker, then parallel() with three workers, as t/06 does.
  - t/06.pipeline.t is run as it is, then again under Devel::SFTrace (in this
    directory), which logs every statement each process executes in
    SimpleFlow.pm and the test.

For each run that hangs it prints the process tree, the matching "ps -e -f"
lines, each process's last 40 traced statements (traced run only) and, if
gdb is installed, "thread apply all bt" for every process.

Options: --limit S (default 60) and --probe-limit S (default 20) change the
time limits. --only probes|t06|trace runs one part only.
