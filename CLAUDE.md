# SimpleFlow — instructions for Claude

SimpleFlow is a pure-Perl workflow manager: one `task()` call per pipeline
step, which validates the inputs, runs the command, decodes its exit status,
captures its output, checks the declared outputs, and returns a record of what
happened. It ships to CPAN, so it has to work on perls and platforms that are
not this one.

## Never hand-edit the generated files

Three things in this repo are generated from `README.md` by `perl md2pod.pl`:

- the POD block in `lib/SimpleFlow.pm` after the `1;` line — `md2pod.pl`
  truncates the file at `1;` and re-appends the POD, so anything written into
  that block by hand is destroyed on the next run
- the `SimpleFlow-0.*/` directories and `SimpleFlow-0.*.tar.gz` tarballs, which
  are `dzil build` output

`Changes` is **not** one of them any more — see the next section.

Documentation changes go into `README.md`, and then `perl md2pod.pl` is run.
Never `Edit`, `Write`, `sed -i` or patch the generated copies directly, and
never fix a POD problem in `lib/SimpleFlow.pm` — fix the Markdown it came from.

`cover_db/` is `Devel::Cover` output; regenerate it with `sh cover.sh` rather
than editing it. `backup.pm` is a stale copy of the 0.13 module kept out of the
distribution by `MANIFEST.SKIP`; it is not the module, is not loaded by
anything, and must not be edited or read as authoritative.

## Editing `Changes`

Claude may edit `Changes`, and a release note belongs there. The prohibition
that stood here — the notes were the `# Changes` section of `README.md` and
Claude was to leave their wording to the maintainer — was lifted by the
maintainer on 2026-09-07. What replaces it is a shape requirement, because
`Changes` is now the only copy of the notes and is parsed by CPAN and PAUSE:

- Add a release by prepending a section to `Changes` itself, never to
  `README.md`, and never re-word a release that has already shipped.
- A version line is `<version> <date>`, as in `0.17 2026-09-07`, optionally
  followed by a note in parentheses as the shipped releases do
  (`0.16 2026-08-28 (Claude Opus 5 helped)`). A release with no date, or a
  version that does not parse, fails `changes_file_ok()` in `md2pod.pl` rather
  than at upload time. Verify a hand-edit by loading the file through
  `CPAN::Changes` before trusting it, or by running `perl md2pod.pl`.
- Entries group under ` [Bracketed headings]` — one leading space, then the
  heading — and bullets are ` - text` with continuation lines indented five
  spaces. The 0.16 and 0.13 sections are the model to follow.
- Check what has actually shipped before opening a new section. Unlike some
  sibling projects, `$VERSION` in `lib/SimpleFlow.pm` has been the *released*
  version here: on 2026-09-07 it read `0.16` and `SimpleFlow-0.16.tar.gz` had
  been uploaded and tested by CPAN testers. Work done on top of a shipped
  version needs a new section and a `$VERSION` bump to match it, and the two
  must agree — `dist.ini` takes the version from the module, so a `Changes`
  section for a version the module does not claim would ship under the wrong
  number.

Everything in `README.md` is ordinary documentation and is editable in the
normal way. It no longer carries the notes: the `# Changes` heading there is a
two-line pointer to the `Changes` file, and the prose that used to sit under it
lives in `Changes`.

### It is edited directly, and it is the only copy

Up to 0.16 the notes were a build artefact. `md2pod.pl` rewrote `Changes` on
every run from the `# Changes` section of `README.md`, so the same prose lived
in two markups and README.md was the source. That half of the generator is
gone; `md2pod.pl` only *checks* the file now, with `changes_file_ok()`, which
parses it the way CPAN and PAUSE do. Two consequences worth keeping in mind:

- There is no longer a second copy to fall back on, and nothing regenerates it.
  A bad edit is a lost release note, so verify the parse.

## Everything runs under `use warnings FATAL => 'all'`

The module says it, the tests say it, and the documentation tells callers to
say it. That is the single largest source of past defects here, because it
promotes every "uninitialized value" from a nuisance to a crash — in the
*caller's* program, not in SimpleFlow's. 0.13, 0.14 and 0.16 each shipped a fix
of exactly this shape.

- **Never let a filetest or `length` see an undef.** `-f undef` and
  `length undef` are fatal warnings here. Validate a name before it is
  filetested, which is why `_normalise_files` rejects undef and `''` before any
  `-f` runs; `-f ''` is merely false, so an unvalidated bad name used to
  surface as the misleading "missing or unreadable".
- **`-s $file` on a missing file is undef,** so `(-s $file) == 0` is a fatal
  comparison, not a size check. Default it (`($size{$_} // 0) == 0`) or test
  existence first.
- **The result hash has the same keys on every return path.** `exit`, `signal`,
  `stdout`, `stderr`, `timed.out`, `duration`, `attempts`, `cpu.user`,
  `cpu.system`, `start.time`, `failed.outputs`, `will.do`, `done`,
  `out.of.date` and the resolved options are seeded before the first `return`,
  so that a caller reading `$t->{'exit'}` after a skip or a dry run does not
  die. A new field that a command produces must be seeded with its empty value
  alongside them; a field that exists on only one path is a bug.

## Perl idiom in this module

The module is written to a narrow house style; match it rather than the wider
Perl you would write elsewhere.

- **Indent with tabs.** Comments are `#`; a block comment is a run of `#` lines
  directly above the code, and a single fact about one line trails it. The
  `/* … */` formatting in the global `CLAUDE.md` is C-specific and does not
  apply — the rest of that comment doctrine does.
- **The accepted keys are the public API.** They live in one place,
  `@defined_args` inside `task`, each with a trailing comment naming its type
  and meaning (`'stale', # bool; also re-run when an input is newer than an
  output`). Adding a key means adding it there with its comment, documenting it
  in `README.md`, and giving it a resolved default; an unlisted key is a fatal
  argument error, which is deliberate.
- **Resolve each option exactly once, then read the resolved copy.**
  `$r{'die'} = $args->{'die'} // 1;` and every later test reads `$r{'die'}`.
  The 0.14 bug was a block testing the raw `$args->{'die'}` — undef when the
  caller omitted it — so the documented default of 1 was silently ignored on
  that path. Never test `$args->{...}` for an option that has a default.
- **Booleans are 0 or 1 on the result,** never undef and never the caller's
  original string, so that printing the record and comparing fields both work.
- **Enumerated values are commented at the declaration,** per the global
  doctrine. `will.do` is one of `yes`, `no`, `no: dry run`, `done`, `FAILED`;
  `done` is one of `before`, `not yet`, `now`. Changing that vocabulary is an
  incompatible change to the API.
- **Error paths dump the arguments with `p` and then `die` with a message that
  names the offending value** — the key, the index, the exit code, the file.
  "the above args are not recognized" is only useful because `p` printed them.
- **Prefer core to a new dependency.** `_autoflush` uses `select` rather than
  pulling in `IO::Handle`; 0.15 removed `Term::ANSIColor` in favour of a
  nine-line `colored` that maps the handful of colour names actually used. A new
  prereq must be justified, added to `dist.ini`, and confirmed installed on
  `perl-5.10.1` (see the support matrix below).

## Portability: POSIX and Windows

There is no local Windows perl, so this is discipline applied while writing,
not something a test run here will catch.

- **The command runs through `system`, and the wait status is decoded
  differently per platform.** The death signal is the low 7 bits of the *raw*
  status and the exit code is the high byte; the signal must be read before the
  shift. Reading it afterwards is the 0.13 bug — `$r{signal}` was always 0 and
  could never see a kill by 9 or 15. Windows has no POSIX signals, so `signal`
  is 0 there; a `system` return of -1 means the command never launched, and is
  reported as `exit => -1`.
- **Anything needing `fork`, process groups or signals is POSIX-only and must
  refuse on `MSWin32` with a message saying why,** as `timeout` does. Do not
  quietly degrade such a feature to a no-op.
- **Never wrap `system` in a `$SIG{ALRM}`.** An alarm that fires while `system`
  is blocked in `waitpid` unwinds the Perl stack and leaves the child running
  as an orphan. `_run_with_timeout` forks explicitly and puts the child in its
  own process group so the *group* can be killed: a shell command is usually a
  pipeline, and killing only the shell leaves its children behind. In the
  child, `POSIX::_exit`, not `exit` — `exit` runs END blocks and flushes the
  parent's buffers a second time.
- **Hold the interrupts back across every `fork`.** Block HUP, INT, QUIT and
  TERM with `POSIX::sigprocmask` before the `fork`. Unblock them in the parent
  only once the child's pid is recorded wherever the handler looks for it.
  Unblock them in the child only once the code that handles them there is in
  place. Either gap loses a signal that arrives in it. 0.1961 shipped both gaps
  in `parallel()`, and a loaded quadmath smoker hit one. `_run_forked` and
  `parallel()` (with `$WORKER_MASK`) show the pattern. Timing alone will not
  reproduce such a race (60 tries under full load here never lost one), so a
  test has to send the signal from inside the window, as `t/08.fixes.t` and
  `t/14.fixes.t` do.
- **ANSI colour is disabled on the legacy Windows console** by the `BEGIN`
  block, unless Windows Terminal, ConEmu or ANSICON is detected. Anything new
  that colours output goes through `colored`, which honours
  `$ENV{ANSI_COLORS_DISABLED}` at call time.
- **Tests may not assume Unix.** No `which`, `ls`, `ln` or `cp`, no hardcoded
  `/tmp`, no `/` pasted into a path. Run the interpreter that is already
  running — `my $PERL = qq{"$^X"}` (quoted, because its path can contain
  spaces) — take temporary files and directories from `File::Temp`, and build
  paths with `File::Spec`. `t/01.t`'s header explains this; follow it. The
  `$code` handed to `perl_cmd()` must not itself contain a double quote.
- **Log output is autoflushed.** Without it the record of the very task that
  killed the run is still in stdio's buffer when the process dies: measured
  with a `SIGKILL` part-way through a pipeline, a log that reached 862 bytes on
  a clean exit held 139 bytes after the kill. Any new routine that writes to
  `log_fh` autoflushes it first.

## Tests

`t/01.t` is the feature smoke test, `t/02.fixes.t` the regression suite for the
0.16 defects and the options added with them, `t/03.fixes.t` the regression
suite for the 0.18 defects, `t/04.fixes.t` the regression suite for the 0.19
defects, `t/05.features.t` the tests for the options added in 0.19,
`t/06.pipeline.t` those for `parallel()` and `report()`,
`t/07.coverage.t` and `t/more.coverage.t` reach the branches the others do
not, `t/08.fixes.t` is the regression suite for the defects fixed in 0.191
(its header says 0.20, the number that release was planned under), and
`t/09.fixes.t` the regression suite for the 0.192 defects, those of the
independent review of 0.191, `t/11.flow.t` the tests for `report()`'s flow
diagram, added in 0.196, `t/12.fixes.t` the regression suite for the
`report()` defects of an outside review of 0.196 before it shipped,
`t/13.fixes.t` the regression suite for the 0.196 defects that CPAN testers
reported, fixed in 0.1961, `t/14.fixes.t` the regression suite for the
0.1961 defects that CPAN testers reported, fixed in 0.1962, `t/15.fixes.t` the
regression suite for the 0.1962 defects that a review by Kimi K3.1 Pro and the
probes after it found, fixed in 0.1963, `t/16.mutants.t` the tests of behavior
that mutation testing showed nothing else covers, each of which fails on the
fault it is for, and
`t/10.ignored.signals.t` checks that a signal
the caller ignores stays ignored, holds the regression test for the 0.194
`parallel()` defect, then re-runs every other file with HUP, INT,
QUIT, TERM and TSTP inherited ignored (see "The suite must pass on a bare
smoker" below). All seventeen pass under `prove -Ilib t/`; the re-run makes the
suite take about twice as long.

The tests capture output with `capture {}` from `t/lib/CaptureStd.pm`, not
`Capture::Tiny`, which is no longer a prerequisite of any kind. It reopens the
`STDOUT`/`STDERR` globs rather than using the module's `POSIX::dup2` approach,
on purpose: keep the two mechanisms different, so a bug in the module's
capture cannot be masked by the same bug in the harness.

The `run_task` and `run_parallel` helpers in `t/05.features.t`,
`t/06.pipeline.t` and `t/07.coverage.t` pass their arguments through
`refuse_double_quotes` from `t/lib/NoDoubleQuote.pm` first. It dies on a
double quote in any element of a list `cmd` or `wrapper`, which MSWin32's
`system(LIST)` would garble, so that mistake fails here and not only on a
Windows smoker; 0.19 shipped three such subtests. A new helper that hands
commands to `task()` should do the same. The check cannot see the other
MSWin32 trap that 0.19 fell into: `exec` in a child perl ends that process at
once there and leaves the new program running on its own, so a test wrapper
runs its command with `system` and exits with its status instead.

`t/lib/Platform.pm` asks the platform, without the module, for what a test
needs and the platform may not give: `modes_ignored($mode)` whether this user
gets past a file mode, and `children_cpu_unreported()` whether `times()`
counts a finished child. `t/02.fixes.t` and `t/05.features.t` skip on its
answers. Until 0.196 they guessed by uid 0 and `$^O`, and failed on a Cygwin
administrator and on GNU/Hurd.

### A regression test must be shown to fail before the fix

The only evidence that a regression test tests anything is that it failed
against the release that had the bug. So, for every defect fixed here:

- Write the test first and **confirm it fails against the previous release**
  (unpack the `SimpleFlow-0.*/` tarball for that version, or `git stash` the
  fix) before the fix goes in. `t/02.fixes.t` blocks 1-11 were each confirmed
  against 0.15, and its header says so.
- **Use only arguments the old release accepted,** so the block can still be
  re-run against an old checkout. Tests for genuinely new options go in a
  clearly separated group — blocks 12-16 of `t/02.fixes.t` — because they
  cannot run against the older module at all.
- **Name the old behaviour in the test's comment and in its description**, so
  that a re-break is recognisable from the failure message alone.

### Never assert only that something is empty

An assertion that a list is empty, or that no warning was emitted, passes
whenever the probe producing it never ran. Assert a positive sentinel first —
that the probe did run and produced what it should — and only then assert the
absence. Two tests in `t/02.fixes.t` would once have passed for the wrong
reason; the comments at those sites say so.

### The suite must pass on a bare smoker

No network, no external tools, nothing installed beyond the prereqs in
`dist.ini`. That means no `qx{}` or `system` calls to anything but `$^X`, and
no `plan skip_all` or `SKIP` conditioned on some other program being present —
a test that skips on a CPAN smoker is a test that never runs there.

A child process that has to load the module itself gets the path the test file
loaded it from (`$INC{'SimpleFlow.pm'}`), never a bare `-MSimpleFlow`, so it
tests this working copy rather than whatever is installed system-wide.

A test that needs a signal to end a process sets that signal to `'DEFAULT'` in
the process concerned — in the forked child before its `exec`, or in the
command's own code — and never relies on inheriting the default. The harness
may have inherited the signal ignored: a background job of a non-interactive
shell starts with INT and QUIT ignored, `nohup` ignores HUP, and an ignored
disposition survives `fork` and `exec`. `task()` and `parallel()` leave an
inherited ignore alone by design, as `system()` does. 0.193 could not be
installed by a `cpanm` run in the background because four tests broke this
rule; `t/10.ignored.signals.t` re-runs the rest of the suite that way so that a
new one fails here first.

### Never assume the wall clock keeps pace with `sleep`

A test must not depend on file times or `time` moving forward while it waits.
`sleep` counts elapsed time, but file times and `time` read the system clock,
which can lag, or be stepped back, on a smoker in a VM. Mtimes are also whole
seconds on some perls and filesystems. 0.194 failed on a perl 5.10.1 smoker
in a VM because `t/01.t` compared `-M` before and after a `sleep 1`. The file
had been rewritten, but both readings fell in the same second.

- To show that a step ran or rewrote its output, check the record (`done eq
  'now'`) and the file's *contents*, not its mtime.
- When a test needs one file to be newer than another, as `stale` does, set the
  times with `utime` well apart (100 s, as `t/05.features.t` and block 12 of
  `t/02.fixes.t` do). Do not write the files with a `sleep` between them.
- An elapsed-time bound, such as "the interrupt ended it promptly", should be
  measured with `Time::HiRes::time()` against a generous limit. Its comment
  should give the time actually measured, as `t/10.ignored.signals.t` does.

The same applies to anything a CPAN smoker's environment can change but this
machine never does: a test that passes here, under every installed perl, can
still be wrong. When a smoker report fails, find out what was different about
that smoker before deciding to test on another perl. The failures behind
0.193 (signals inherited ignored) and 0.194 (the clock) had nothing to do with
the perl version, and adding a perl would not have caught either one.

### Keep the facts in this file true

The installed perls, which prereqs each one has, and the test counts quoted
here change without anyone editing this file. Before relying on one of them
in a recommendation, check it on the machine. Up to 2026-10-07, this file said
`perl-5.42.3` lacked the prereqs, long after they had been installed, and so
Claude recommended installing them again. If a fact here is wrong, correct it
in the same session and give the date it was checked.

### Coverage

`sh cover.sh` deletes the old database, re-runs the suite under
`Devel::Cover`, and writes `cover_db/coverage.html`. The committed `cover_db/`
is stale — it predates `t/02.fixes.t` — so regenerate before quoting a number
rather than reading the checked-in report.

Aim to exercise every path, not one representative call: each call form (hash
ref and flat key/value list, plus the odd-length error), each option and its
default, both `die => 1` and `die => 0`, every `die` and `warn` message, every
argument-validation branch, and each documented field of the returned record.
Choose any timeout or sleep in a test from a measurement and say so in a
comment; never lengthen one to make an intermittent failure go away.

## Every change must hold across the support matrix

`dist.ini` declares `perl = 5.010` and `lib/SimpleFlow.pm` says
`require 5.010`. A change is not finished when it works on the default perl.

### Back-compatible to perl 5.10

- 5.10 syntax only: no signatures, no postfix dereference, no `s///r` (5.14),
  no `package NAME BLOCK` (5.14), no `keys`/`each`/`values` on a reference, no
  `__SUB__` or `fc` (5.16), no lexical subs. `//`, `state` and `say` are 5.10,
  but `say` needs `use feature 'say'`, which the module and every test already
  have.
- Test files follow the existing header — `use strict; use warnings FATAL =>
  'all'; require 5.010; use feature 'say';` — not `use 5.044`.
- `md2pod.pl` is exempt: it is an author-only script, kept out of the
  distribution by `MANIFEST.SKIP`, and may use modern perl (it says
  `use 5.044`).
- Raising the minimum is a maintainer decision, not a way to make an error go
  away. If a change truly needs a newer perl, say so in the reply and stop.

### The perls installed here

Under `/home/con/perl5/perlbrew/perls/`: `perl-5.44.0` (the default),
`perl-5.42.3`, `perl-5.32.1`, `perl-5.18.4`, `perl-5.12.5`, `perl-5.10.1`,
`5.16.3-thr-ld` (ithreads, long double), `5.44.0-debug`, `5.44.0-i686`,
`5.44.0-i686-64int` and `5.44.0-quadmath`. The module is pure Perl, so NV
width does not change what it computes, and the *version* spread matters most.

NV width does change what it *prints*. Perl prints a float in as many digits as
the NV needs, up to 34 for a `__float128`, so `duration`, `start.time` and the
CPU times change width from run to run, and by much more on a quadmath perl.
Never compare the length or size of output that holds such a number, and never
give such a comparison a fixed slack. Mask the numbers and compare the text, as
`quiet => 1` in `t/02.fixes.t` now does. Its 8-byte slack had never been
measured. On 5.44.0-quadmath here the gap ranged from −8 to +10 bytes in 300
runs, and a quadmath smoker failed 0.1961 at −9.

Every prereq in `dist.ini`, runtime and test, is installed on all eleven
(checked 2026-12-29), so each of them can run the suite. A twelfth,
`5.12.5-debug`, lacks `Data::Printer`, `Devel::Confess` and `Devel::Size`, and
`test.all.perls.pl` skips it. Check the
oldest supported perl for anything touching `lib/SimpleFlow.pm`:

    /home/con/perl5/perlbrew/perls/perl-5.10.1/bin/perl -Ilib \
        -MTest::Harness -e 'runtests(glob "t/*.t")'

As of 2026-12-29, with 0.1963, that passes all 316 tests, as does
`perl test.all.perls.pl` on all eleven perls.

## Compatibility of the interface itself

The keys accepted by `task` and the keys of the record it returns are the
public API, documented in `README.md` and depended on by pipelines already
written.

- **New behaviour that would change what an existing pipeline does defaults to
  off.** `stale` re-runs a step whose input is newer than its output — the rule
  `make` and `snakemake` use — and is off by default precisely because turning
  it on unconditionally would silently start re-running steps in pipelines
  written against 0.15.
- **Removing, renaming or changing the type of a returned field is an
  incompatible change** and must be reported as such in the reply, so the
  maintainer can note it in the release notes. 0.16 made `input_files` always
  an array ref, matching `output_files`; that was flagged as incompatible.
- **`$VERSION` stays a quoted string.** As a bare number it is stringified
  through `%g`, so a future `0.20` becomes `"0.2"` and compares as older than
  `"0.15"` on CPAN. `dist.ini` takes the version from the module
  (`[VersionFromModule]`), so the module is the one place it is set.

## Releasing

`sh dzil.sh` regenerates the documentation, commits the generated files, and
runs `dzil clean` and `dzil build`; it deliberately stops before
`dzil release`, which the maintainer runs by hand. Do not run `dzil release`,
and do not commit or push unless asked.

`dzil clean` prunes every `SimpleFlow-*` directory and tarball in the root,
including the older ones that are tracked in git (0.14, 0.15). If a build was
run for any reason other than a release, restore them:
`git checkout -- SimpleFlow-0.15 SimpleFlow-0.15.tar.gz`.

## Kwalitee stays at 33/33

Measured with `Module::CPANTS::Analyse` 1.03 on the built tarball, which is
what CPANTS itself runs:

    perl -MModule::CPANTS::Analyse -e '
        my $a = Module::CPANTS::Analyse->new({dist => shift});
        $a->run;
        my $k = $a->d->{kwalitee};
        printf "%s\n", $k->{kwalitee};
        print "FAILED: $_\n" for grep { $_ ne "kwalitee" && !$k->{$_} } sort keys %$k;
    ' SimpleFlow-0.16.tar.gz

0.16 scored 30/33 before 2026-09-02, failing `has_abstract_in_pod`,
`has_meta_json` and `meta_yml_has_provides`. Three things now keep it at 33:

- `md2pod.pl` writes the `=head1 NAME` / `=head1 VERSION` header itself, taking
  the package, the `# ABSTRACT:` line and `$VERSION` from `lib/SimpleFlow.pm`.
  CPANTS scans `=head` sections for a `<Package> - <abstract>` line
  (`Module::CPANTS::Kwalitee::Pod` 1.03, `_parse_abstract`), and nothing in
  `README.md` supplies one. `md2pod.pl` re-checks both generated files for that
  line, so the metric cannot be lost silently.
- `[MetaJSON]` in `dist.ini` (`has_meta_json`).
- `[MetaProvides::Package]` in `dist.ini` (`meta_yml_has_provides`).

Anything added to the repo root that should not ship — `CLAUDE.md` is the
current example — needs a `MANIFEST.SKIP` entry, or `[@Basic]`'s GatherDir
sweeps it into the distribution.

`README.md` does not ship either; the maintainer excluded it on 2026-11-30. It
is the source the POD is generated from, and the tarball carries that POD in
`lib/SimpleFlow.pm` and the plain `README` that `[@Basic]` writes, which is
what satisfies CPANTS's `has_readme`.
