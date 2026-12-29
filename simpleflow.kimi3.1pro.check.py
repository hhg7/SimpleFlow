#!/usr/bin/env python3
"""Look for bugs in SimpleFlow, with Kimi K3.1 Pro on MindRouter and by mutation testing.

bugs:    Kimi lists defects. This script looks up each line of code it quotes; it
         does not test the findings.
mutants: Kimi proposes small faults, and the test suite is run on each.
swaps:   perl's PPI makes the faults, with no model: each operator swapped, each
         0 and 1 changed, each "not" dropped, each if and unless exchanged, and
         each short statement deleted, one at a time.

A mutant that no test fails on is a gap in the tests, or changes nothing.

	python3 simpleflow.kimi3.1pro.check.py bugs
	python3 simpleflow.kimi3.1pro.check.py mutants
	python3 simpleflow.kimi3.1pro.check.py swaps --only _move_aside,_protect
	python3 simpleflow.kimi3.1pro.check.py bugs --dry-run     # send nothing

Mutants run on trillian, each test in a bubblewrap sandbox: the file system is
read-only but for a /tmp of its own, and the processes have a PID namespace of
their own, because a mutant of a module that kills, renames and deletes may
kill, rename or delete anything.

Replies are kept in ~/.cache/simpleflow-kimi/replies, so a run that stops can be
started again and only the missing requests are sent. The API key is read from
$MINDROUTER_API_KEY. The script needs the openai package, and PPI for swaps.
Adapted from ~/Scripts/stats/likerr.kimi3.1pro.check.py."""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO = str(Path(__file__).resolve().parent)
PM = "lib/SimpleFlow.pm"
CACHE = Path.home() / ".cache/simpleflow-kimi"

BASE_URL = "https://mindrouter.uidaho.edu/v1"

# MindRouter drops old ids when it upgrades a model; a 404 "model_not_found"
# means this one is stale. GET /v1/models lists the current ids.
MODEL = "moonshotai/kimi-k3.1-pro"
EFFORTS = ("low", "high", "max") # thinking cannot be turned off for this model

# Seconds without a byte before a request is given up. A guess: the reply is
# streamed, thinking included, so only the wait for the first byte is long.
TIMEOUT = 1800

# Characters of code to review in one request; the rest of the module goes along
# as context. A choice: a small part gets a closer reading and takes more requests.
REVIEW_CHARS = 36_000

HOST = "trillian"
HOST_DIR = "/tmp/simpleflow-mutants" # a local disk there; the home directory is ceph
HOST_PERL = "/mnt/ceph/dcondon/perl5/perlbrew/perls/perl-5.44.0/bin/perl"
HOST_SLOTS = 72 # test files under way at once; more than the 40 cores, because the suite mostly sleeps

# Limits on one test of one mutant, against runaway loops and allocations.
TIME_FACTOR = 4 # times what the test took on the module as it is, under the same load
TIME_FLOOR = 20 # seconds
BASELINES = 6 # runs of each test on the module as it is, all at once, to show that load alone fails none
MEMORY_KB = 2_500_000 # address space; 72 tests at the limit fit trillian's 187 GB
PROCESSES = 1000 # a guess: against a mutant that forks for ever
FILE_BLOCKS = 2_000_000 # 512-byte blocks, 1 GB, the largest file a test may write
# It runs every other file again with signals ignored, so it goes last, on survivors only.
LAST_TEST = "t/10.ignored.signals.t"


# ---- running mutants; this part also runs on the remote host, under python 3.9
# and without the openai package

def run_test(perl, base, pm, test, seconds):
	"""Run one test file of base in a sandbox, with pm as the module; return (status, output)."""
	box = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
		"--ro-bind", str(base), "/tmp/base", "--ro-bind", str(pm), "/tmp/mutant.pm",
		"--unshare-pid", "--unshare-net", "--die-with-parent", "--new-session"]
	# a copy, because t/07.coverage.t writes .simpleflow/ in the directory it runs in
	shell = f'cp -r /tmp/base /tmp/w && cp /tmp/mutant.pm /tmp/w/{PM} && cd /tmp/w || exit; ulimit -v {MEMORY_KB}; ulimit -f {FILE_BLOCKS}; ulimit -u {PROCESSES}; ulimit -c 0; exec "$@"'
	with tempfile.TemporaryFile() as out: # not a pipe, which a process left behind would hold open
		proc = subprocess.Popen([*box, "sh", "-c", shell, "sh", perl, "-Ilib", test], stdin=subprocess.DEVNULL,
			stdout=out, stderr=subprocess.STDOUT, env={**os.environ, "TMPDIR": "/tmp"})
		try:
			status = proc.wait(seconds)
		except subprocess.TimeoutExpired:
			proc.kill() # and with it, by --die-with-parent and the PID namespace, everything in the sandbox
			proc.wait()
			status = "timeout"
		out.seek(0)
		text = out.read().decode("utf-8", "replace")
		# as prove does: a mutant that calls _exit(0) in the test's own process ends it with status 0 half-way
		plan = re.search(r"^1\.\.(\d+)", text, re.M)
		if status == 0 and (not plan or int(plan[1]) != len(re.findall(r"^ok \d", text, re.M))):
			status = "ended early"
		return status, text[-200_000:]


def run_mutants(work, perl, slots_at_once):
	"""Test every mutant of work/mutants.json; write work/results.json. work/src is the package."""
	work = Path(work).resolve()
	mutants = json.loads((work / "mutants.json").read_text(encoding="utf-8"))
	base = work / "src"
	original = (base / PM).read_text(encoding="utf-8").split("\n")
	tests = sorted(f"t/{p.name}" for p in (base / "t").glob("*.t"))
	slots = threading.Semaphore(slots_at_once)

	def baseline(test):
		with slots:
			began = time.time()
			status, out = run_test(perl, base, base / PM, test, 900) # 900 s is a guess at "hung"
			return test, status, time.time() - began, out

	took, broken = {}, {}
	with ThreadPoolExecutor(slots_at_once) as pool:
		for test, status, seconds, out in pool.map(baseline, tests * BASELINES):
			took[test] = max(seconds, took.get(test, 0))
			if status != 0:
				broken[test] = out[-1500:]
	for test in broken:
		took.pop(test)
		print(f"{test} fails on the module as it is, and is left out:\n{broken[test]}", flush=True)
	print(f"unmutated, {BASELINES} times each: " + ", ".join(f"{t} {s:.1f} s" for t, s in took.items()), flush=True)
	if not took:
		sys.exit("No test passes on the module as it is")
	quick = sorted((t for t in took if took[t] < 1.5), key=took.get) # one by one; most mutants die here
	slow = sorted((t for t in took if took[t] >= 1.5 and t != LAST_TEST), key=took.get) # all at once
	done = Counter()
	lock = threading.Lock()

	def one(mutant):
		result = {"id": mutant["id"], "status": "survived", "test": "", "why": ""}
		pm = work / f"m{mutant['id']}.pm"
		try:
			lines = list(original)
			lines[mutant["line"] - 1:mutant["line"] - 1 + mutant["count"]] = mutant["replacement"].split("\n")
			pm.write_text("\n".join(lines), encoding="utf-8")
			compiled = subprocess.run([perl, "-c", str(pm)], capture_output=True, text=True, errors="replace", timeout=60)
			if compiled.returncode:
				result.update(status="did not compile", why=compiled.stderr[:300])
				return result
			failed = threading.Event()

			def attempt(test):
				if failed.is_set():
					return
				with slots:
					if failed.is_set():
						return
					status, out = run_test(perl, base, pm, test, max(TIME_FLOOR, TIME_FACTOR * took[test]))
				with lock:
					if status != 0 and not failed.is_set():
						failed.set()
						why = [l for l in out.split("\n") if re.search(r"Failed test|not ok", l)][:2] or out.split("\n")[-4:]
						result.update(status="timed out" if status == "timeout" else "killed", test=test, why="\n".join(why)[:400])

			for test in quick:
				attempt(test)
			with ThreadPoolExecutor(max(1, len(slow))) as pool:
				list(pool.map(attempt, slow))
			if LAST_TEST in took:
				attempt(LAST_TEST)
			return result
		except Exception as err: # one broken mutant must not lose the others
			result.update(status="not run", why=f"{type(err).__name__}: {err}")
			return result
		finally:
			pm.unlink(missing_ok=True)
			with lock:
				done[result["status"]] += 1
				total = sum(done.values())
				if total % 50 == 0 or total == len(mutants):
					print(f"{total} of {len(mutants)}: {dict(done)}", flush=True)

	# more mutants than slots, because one that is down to its slow tests mostly waits
	with ThreadPoolExecutor(2 * slots_at_once) as pool:
		results = list(pool.map(one, mutants))
	(work / "results.json").write_text(json.dumps({"results": results, "tests": len(took), "broken": sorted(broken)}, indent=1), encoding="utf-8")


if __name__ == "__main__" and sys.argv[1:2] == ["--run-mutants"]: # how the remote host calls this script
	run_mutants(sys.argv[2], sys.argv[3], int(sys.argv[4]))
	sys.exit()


# ---- cutting the module into subs

class Unit:
	"""Consecutive lines of the module: a sub with its comment, file-level code, or the POD."""

	def __init__(self, first, lines, kind):
		self.first, self.lines, self.kind = first, lines, kind # kind: "perl" or "pod"
		self.text = "\n".join(lines)
		self.names = re.findall(r"^sub\s+(\w+)", self.text, re.M) if kind == "perl" else []
		self.title = f"{', '.join(self.names[:3]) or ('POD' if kind == 'pod' else 'file-level code')} ({first}-{first + len(lines) - 1})"

	def listing(self):
		return "\n".join(f"{n}| {line}" for n, line in enumerate(self.lines, start=self.first))


def load_units(src):
	"""Cut the code after each closing brace in column 0; the POD is one unit."""
	lines = (src / PM).read_text(encoding="utf-8").split("\n")
	pod = next(i for i, line in enumerate(lines) if line.startswith("=encoding"))
	cuts = [0] + [i + 1 for i, line in enumerate(lines[:pod]) if re.match(r"\}\s*$", line)] + [pod]
	units = [Unit(a + 1, lines[a:b], "perl") for a, b in zip(cuts, cuts[1:]) if b > a]
	units.append(Unit(pod + 1, lines[pod:], "pod"))
	assert sum(len(u.lines) for u in units) == len(lines) # or part of the module would go unread
	return units


def make_batches(units, chosen, with_pod):
	"""Return [(units to review, context units)]: the rest of the module is the context."""
	batches, size = [[]], 0
	for unit in chosen:
		if unit.kind == "pod":
			continue
		if batches[-1] and size + len(unit.text) > REVIEW_CHARS and unit.names: # file-level code is not worth a request
			batches.append([])
			size = 0
		batches[-1].append(unit)
		size += len(unit.text)
	if with_pod and any(u.kind == "pod" for u in chosen):
		batches.append([u for u in chosen if u.kind == "pod"])
	return [(b, [u for u in units if u not in b and (with_pod or u.kind != "pod")]) for b in batches if b]


# ---- what the model is asked

ABOUT = r"""SimpleFlow is a pure-Perl workflow manager. task() runs one shell command as a pipeline \
step: it validates the arguments, checks the inputs, runs the command, decodes its exit status, \
captures its output, checks the declared outputs, and returns a record. parallel() runs several \
tasks at once, and report() draws an HTML page and an SVG diagram from the trace. lib/SimpleFlow.pm \
holds the code and, after "1;", the POD. You get the whole file: the units marked REVIEW are your \
job, and the units marked CONTEXT are given only so that you can follow the calls. Lines are \
numbered as "123| code"; the numbers are those of the file and not part of it.

Conditions the code must meet: perl 5.10.1 to 5.44; Linux, macOS, the BSDs, Solaris, Cygwin, \
GNU/Hurd and MSWin32; "use warnings FATAL => 'all'" is in force, so that any use of undef in a \
string, a number, a filetest or length() is a crash in the caller's program; the record must have \
the same keys on every path; the caller's signal handlers, alarm, STDIN, STDOUT, STDERR, working \
directory, %ENV, $@, $! and $? belong to the caller."""

BUGS_PROMPT = ABOUT + r"""

Find real defects in the REVIEW units: a crash, a wrong field in the record, a failed step reported \
as done or a finished one as failed, a step skipped or re-run wrongly, lost or overwritten output, \
a process left running, a race, a leaked descriptor, a secret of "env_secret" that is shown, caller \
state that is changed and not put back, an argument that is accepted and silently misread, broken \
HTML, SVG or JSON, code that perl 5.10.1 or one of the platforms cannot run, or a statement of the \
POD or a comment that the code contradicts.

Rules:
- Trace the code before reporting: follow the values from the caller's arguments to the defect, and \
check that no earlier test already rules the input out. Give the concrete call and the wrong \
result. You cannot run anything, so never state a result as observed.
- A comment or POD that explains a behavior records a decision. Do not report it.
- Do not report style, naming, speed, missing features, or what might happen if the code were changed.
- If a finding depends on the behavior of perl, a module or a platform that you are not sure of, set \
certainty to "possible" and name what it depends on.
- line is the number of the first line you quote.
- code_quote must be copied exactly: one to five consecutive lines at the defect, without the numbers.
- reproduce is a short, complete perl script that shows the defect on Linux, or an empty string if none can.
- severity is "high" for a wrong result, lost data or a crash in ordinary use, "medium" for wrong \
behavior on unusual input, and "low" for the rest.
- Report each defect once. If nothing is wrong, return an empty list. Do not invent findings."""

MUTANTS_PROMPT = ABOUT + r"""

You are doing mutation testing. Propose up to {count} mutants of the REVIEW units: small faults that a \
programmer could have made, each of which gives some caller a wrong result, a missed error, a lost \
file or a process left running. A program will apply each one alone and run the test suite. The aim \
is to find faults that the tests do NOT notice, so choose places that tests tend to miss: rarely used \
options and their combinations, die => 0, retries, dry runs, directories where files are usual, \
a closed or redirected STDIN or STDOUT, signals, error paths, exact limits, clean-up after a failure.

Rules:
- A mutant must be able to change what a caller sees. Do not propose one that is equivalent, or that \
changes only speed, memory use, a comment, a message's wording or dead code.
- Do not propose a fault that any call would expose, or a plain swap of one operator or constant, \
which another program tries already.
- Spread the mutants over the REVIEW units, most to the code with the most logic. Never mutate a \
CONTEXT unit.
- line is the number of the first line of original.
- original is one to five consecutive whole lines, copied exactly, without the numbers.
- replacement is what those lines become: whole lines again, everything unchanged kept. It must \
compile under "use strict".
- effect names a concrete call and says how its result differs. You cannot run anything, so work it \
out from the code.
- test is a short perl test, using Test::More, that passes on the original and fails on the mutant."""

STRING = {"type": "string"}
BUG_FIELDS = {
	"title": STRING,
	"line": {"type": "integer"},
	"code_quote": STRING,
	"kind": {"type": "string", "enum": ["crash", "wrong result", "lost data", "process or signal", "caller state", "portability", "documentation"]},
	"severity": {"type": "string", "enum": ["high", "medium", "low"]},
	"certainty": {"type": "string", "enum": ["definite", "possible"]},
	"trigger": STRING,
	"explanation": STRING,
	"correction": STRING,
	"reproduce": STRING,
}
MUTANT_FIELDS = {
	"line": {"type": "integer"},
	"original": STRING,
	"replacement": STRING,
	"effect": STRING,
	"test": STRING,
}


def response_format(name, fields):
	"""Return the JSON schema of a reply: an object whose one member is a list of these fields."""
	item = {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
	return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": {
		"type": "object", "properties": {name: {"type": "array", "items": item}},
		"required": [name], "additionalProperties": False}}}


def message_for(batch, context):
	"""Return the text of one request."""
	return "\n\n".join(f"=== {heading}: {unit.title} ===\n{unit.listing()}"
		for heading, units in (("REVIEW", batch), ("CONTEXT", context)) for unit in units)


def ask(client, effort, label, name, fields, system, message):
	"""Send one request, or take its reply from an earlier run; return the reply as a dict."""
	request = {
		"model": MODEL,
		"messages": [{"role": "system", "content": system}, {"role": "user", "content": message}],
		"response_format": response_format(name, fields),
		"reasoning_effort": effort,
	}
	kept = CACHE / "replies" / (hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:24] + ".json")
	if kept.exists():
		print(f"{label}: the reply of an earlier run is used", flush=True)
		return json.loads(kept.read_text(encoding="utf-8"))
	began = told = time.time()
	print(f"{label}: sent, {len(message)} characters", flush=True)
	content, thinking, finish, usage = [], [], None, None
	# streamed, so that a long think does not look like a dead connection
	for chunk in client.chat.completions.create(**request, stream=True, stream_options={"include_usage": True}):
		usage = chunk.usage or usage
		if time.time() - told > 60:
			told = time.time()
			print(f"{label}: {told - began:.0f} s, {sum(map(len, thinking))} characters of thinking and {sum(map(len, content))} of reply so far", flush=True)
		for choice in chunk.choices:
			thinking.append(getattr(choice.delta, "reasoning_content", None) or "")
			content.append(choice.delta.content or "")
			finish = choice.finish_reason or finish
	reply = {
		"label": label, "finish": finish, "content": "".join(content), "thinking": "".join(thinking),
		"tokens_in": usage.prompt_tokens if usage else 0, "tokens_out": usage.completion_tokens if usage else 0,
	}
	print(f"{label}: {reply['tokens_in']} tokens in, {reply['tokens_out']} out, {time.time() - began:.0f} s", flush=True)
	if finish == "stop": # anything else was cut short, and is worth sending again
		kept.parent.mkdir(parents=True, exist_ok=True)
		kept.write_text(json.dumps(reply, indent=1), encoding="utf-8")
	return reply


def ask_all(client, args, name, fields, system, batches):
	"""Send every batch; return (items with their batch number, notes on what failed, tokens in, tokens out)."""
	items, notes, tokens = [], [], [0, 0]

	def one(numbered):
		number, (batch, context) = numbered
		label = f"{name} {number} of {len(batches)}"
		try:
			return label, ask(client, args.effort, label, name, fields, system, message_for(batch, context))
		except Exception as err: # the other batches are still worth having
			print(f"{label}: failed: {type(err).__name__}: {err}", flush=True)
			return label, err

	with ThreadPoolExecutor(args.jobs) as pool:
		replies = list(pool.map(one, enumerate(batches, start=1)))
	for number, (label, reply) in enumerate(replies):
		span = f"{batches[number][0][0].title} to {batches[number][0][-1].title}"
		if isinstance(reply, Exception):
			notes.append(f"Request {label} failed ({type(reply).__name__}), so nothing from {span} was checked. Run the script again to send it.")
			continue
		tokens[0] += reply["tokens_in"]
		tokens[1] += reply["tokens_out"]
		try:
			for item in json.loads(reply["content"])[name]:
				items.append({**{f: item[f] for f in fields}, "batch": number})
		except (ValueError, KeyError, TypeError):
			notes.append(f"Reply {label} is not in the requested form (finish reason {reply['finish']}), so nothing from {span} was checked:\n{reply['content'][:2000]}")
	return items, notes, tokens


# ---- checking what the model said

def squash(text):
	"""Drop white space, in which a quotation may differ from its source."""
	return re.sub(r"\s+", "", text)


def unnumbered(text):
	"""Drop line numbers copied from the listing, and blank lines at either end."""
	return re.sub(r"(?m)^\s*\d+\| ?", "", text).strip("\n")


def find_lines(quote, near, units, whole):
	"""Return the line where quoted code starts, or None: the match closest to line near.

	With whole, the quotation must be whole lines; otherwise it may start and end inside one."""
	wanted = [squash(line) for line in unnumbered(quote).split("\n")]
	if not any(wanted):
		return None
	hits = []
	for unit in units:
		have = [squash(line) for line in unit.lines]
		for i in range(len(have) - len(wanted) + 1):
			window = have[i:i + len(wanted)]
			if window == wanted or not whole and "".join(wanted) in "".join(window) and wanted[0] in window[0]:
				hits.append(unit.first + i)
	return min(hits, key=lambda n: abs(n - near), default=None)


def place_mutant(mutant, batch):
	"""Fill in where a mutant goes; return why it is unusable, or None."""
	mutant["original"], mutant["replacement"] = unnumbered(mutant["original"]), unnumbered(mutant["replacement"])
	line = find_lines(mutant["original"], mutant["line"], batch, whole=True)
	if line is None:
		return "the original lines are not in the code that was sent for review"
	if squash(mutant["original"]) == squash(mutant["replacement"]):
		return "the replacement is the same code"
	mutant.update(line=line, count=mutant["original"].count("\n") + 1)
	return None


# ---- mutants made without a model

# Prints one JSON object a line. A statement is deleted only up to 6 lines long, a
# choice: a longer one holds smaller ones that are deleted by themselves.
SWAPS = r"""
use strict; use warnings; use PPI; use JSON::PP;
my $doc = PPI::Document->new($ARGV[0]) or die PPI::Document->errstr;
$doc->index_locations;
open my $in, '<', $ARGV[0] or die $!;
chomp(my @lines = <$in>);
my $json = JSON::PP->new->canonical;
my %swap = ('==' => '!=', '!=' => '==', '<' => '<=', '<=' => '<', '>' => '>=', '>=' => '>', 'eq' => 'ne', 'ne' => 'eq',
	'&&' => '||', '||' => '&&', '//' => '&&', '+' => '-', '-' => '+', '*' => '+', '/' => '*', '+=' => '-=', '-=' => '+=',
	'and' => 'or', 'or' => 'and', '&' => '|', '|' => '&', '>>' => '<<', '//=' => '=', '++' => '--', '--' => '++', '<=>' => 'cmp', '.=' => '=', '=~' => '!~', '!~' => '=~');
sub put {
	my ($line, $count, $new, $what) = @_;
	print $json->encode({ line => $line, count => $count, original => join("\n", @lines[$line - 1 .. $line + $count - 2]), replacement => $new, what => $what }), "\n";
}
sub token {
	my ($t, $new, $what) = @_;
	my ($line, $col) = @{ $t->location };
	my $text = $lines[$line - 1];
	return if substr($text, $col - 1, length $t->content) ne $t->content;
	substr($text, $col - 1, length $t->content) = $new;
	put($line, 1, $text, $what);
}
foreach my $t (@{ $doc->find('PPI::Token') || [] }) {
	last if $t->isa('PPI::Token::Pod');
	next if $t->statement && $t->statement->isa('PPI::Statement::Include');
	my $c = $t->content;
	if ($t->isa('PPI::Token::Operator')) {
		token($t, $swap{$c}, "$c -> $swap{$c}") if exists $swap{$c};
		token($t, '', "$c dropped") if ($c eq 'not') || ($c eq '!');
	} elsif ($t->isa('PPI::Token::Number') && ($c =~ /\A[0-9.]+\z/)) {
		token($t, $c eq '0' ? 1 : $c eq '1' ? 0 : $c + 1, "$c changed");
	} elsif ($t->isa('PPI::Token::Word') && ($c =~ /\A(?:if|unless|last|next)\z/)) {
		my %word = (if => 'unless', unless => 'if', last => 'next', next => 'last');
		token($t, $word{$c}, "$c -> $word{$c}");
	} elsif ($t->isa('PPI::Token::Quote') && ($c eq q{''})) {
		token($t, q{'x'}, "'' -> 'x'");
	}
}
foreach my $s (@{ $doc->find('PPI::Statement') || [] }) {
	my $class = ref $s;
	next if not (($class eq 'PPI::Statement') || ($class eq 'PPI::Statement::Break')
		|| (($class eq 'PPI::Statement::Variable') && ($s->type eq 'local')));
	my ($first, $last) = ($s->first_token, $s->last_token);
	next if $last->content ne ';';
	my ($a, $b) = ($first->location->[0], $last->location->[0]);
	next if $b - $a > 5;
	next if substr($lines[$a - 1], 0, $first->location->[1] - 1) =~ /\S/;
	my $rest = substr($lines[$b - 1], $last->location->[1]); # a comment, usually
	next if $rest =~ /\A\s*[^\s#]/;
	put($a, $b - $a + 1, ';' . ("\n" x ($b - $a)), 'deleted');
}
"""


def make_swaps(src, chosen):
	"""Return the swaps that fall in the chosen units."""
	out = subprocess.run(["perl", "-", str(src / PM)], input=SWAPS, capture_output=True, text=True, check=True).stdout
	wanted = {n for u in chosen if u.kind == "perl" for n in range(u.first, u.first + len(u.lines))}
	return [m for m in map(json.loads, out.splitlines()) if m["line"] in wanted]


def test_mutants(args, mutants, src):
	"""Run the mutants on args.host; return what run_mutants() saved."""
	work = src.parent
	(work / "mutants.json").write_text(json.dumps(mutants), encoding="utf-8")
	script = Path(__file__).resolve()
	there = f"{HOST_DIR}/{datetime.now():%Y%m%d.%H%M%S}.{os.getpid()}" # two runs at once must not share a tree
	ssh = ["ssh", "-o", "BatchMode=yes", args.host]
	subprocess.run([*ssh, f"mkdir -p {there}"], check=True)
	subprocess.run(["rsync", "-a", str(src), str(script), str(work / "mutants.json"), f"{args.host}:{there}/"], check=True)
	run = ["python3", f"{there}/{script.name}", "--run-mutants", there, args.perl, str(args.slots)]
	subprocess.run([*ssh, shlex.join(run)], check=True)
	subprocess.run(["rsync", "-a", f"{args.host}:{there}/results.json", f"{work}/"], check=True)
	subprocess.run([*ssh, f"rm -rf {there}"], check=True)
	return json.loads((work / "results.json").read_text(encoding="utf-8"))


# ---- reports

def block(label, text):
	"""Return one labeled entry of a report, its further lines lined up under the first."""
	return f"   {label + ':':<13}" + (str(text).strip("\n") or "(none)").replace("\n", "\n" + " " * 16)


def save(path, out, data):
	"""Write a report, and beside it the same data as JSON."""
	path.write_text("\n".join(out) + "\n", encoding="utf-8")
	path.with_suffix(".json").write_text(json.dumps(data, indent=1), encoding="utf-8")
	print(f"Saved {path}")


def report_bugs(path, header, findings, notes, batches):
	for f in findings:
		line = find_lines(f["code_quote"], f["line"], batches[f["batch"]][0], whole=False)
		f["check"] = f"confirmed, line {line}" if line else "NOT CONFIRMED: this code is not in what was sent for review"
	order = ["high", "medium", "low"]
	# most severe first, and quotations that are not in the file last
	findings.sort(key=lambda f: (f["check"].startswith("NOT"), order.index(f["severity"]), f["certainty"] != "definite"))
	out = [f"Defects in SimpleFlow, as judged by {MODEL}", *header,
		"This script, not the model, looked up each quotation. The findings themselves are unverified, and",
		"no reproduction was run.", f"{len(findings)} findings", *(f"NOTE: {n}" for n in notes)]
	for number, f in enumerate(findings, start=1):
		out += [f"\n{number}. {f['title']}", block("Kind", f"{f['kind']}, {f['severity']}, {f['certainty']}"),
			block("Looked up", f["check"]), block("Code", f["code_quote"]), block("Trigger", f["trigger"]),
			block("Why", f["explanation"]), block("Correction", f["correction"]), block("Reproduce", f["reproduce"])]
	save(path, out, findings)


def report_mutants(path, header, mutants, unusable, notes, ran, units):
	groups = {}
	for m in mutants:
		groups.setdefault(m["status"], []).append(m)
	count = ", ".join(f"{len(g)} {status}" for status, g in sorted(groups.items())) or "none"
	out = [*header, f"{len(mutants)} mutants: {count}; {len(unusable)} more were unusable",
		f"Each was run against {ran['tests']} test files until one failed."]
	if ran["broken"]:
		notes = notes + [f"These tests fail on the module as it is in this setup and were left out: {', '.join(ran['broken'])}"]
	out += [f"NOTE: {n}" for n in notes]
	out.append("\nSURVIVED: no test failed. Each is a gap in the tests, or a change that no caller can see.")
	for number, m in enumerate(sorted(groups.pop("survived", []), key=lambda m: m["line"]), start=1):
		sub = next(u.title for u in units if u.first <= m["line"] < u.first + len(u.lines))
		out += [f"\n{number}. line {m['line']}, in {sub}" + (f": {m['what']}" if "what" in m else ""),
			block("Original", m["original"]), block("Mutant", m["replacement"].strip("\n"))]
		if "effect" in m: # the model's claims, not run
			out += [block("Effect", m["effect"]), block("Test", m["test"])]
	for status, group in sorted(groups.items()):
		out.append(f"\n{status.upper()}")
		out += [f"   line {m['line']}: {m['test'] if 'what' in m else m['killer']}: {m.get('what') or m['replacement'].strip().splitlines()[0].strip()}" for m in sorted(group, key=lambda m: m["line"])]
	out += ["\nUNUSABLE", *(f"   line {m['line']}: {m['problem']}" for m in unusable)] if unusable else []
	save(path, out, {"mutants": mutants, "unusable": unusable})


def main():
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("what", choices=["bugs", "mutants", "swaps"])
	parser.add_argument("--only", metavar="NAME,...", help="review or mutate only these subs")
	parser.add_argument("--effort", choices=EFFORTS, default="high", help="how long the model thinks (default: high)")
	parser.add_argument("--count", type=int, default=25, help="most mutants to ask for in one request (default: 25)")
	parser.add_argument("--jobs", type=int, default=5, help="requests under way at once (default: 5)")
	parser.add_argument("--host", default=HOST, help=f"where mutants are tested, over ssh (default: {HOST})")
	parser.add_argument("--perl", default=HOST_PERL, help="the perl that tests the mutants, on that host")
	parser.add_argument("--slots", type=int, default=HOST_SLOTS, help=f"test files run at once (default: {HOST_SLOTS})")
	parser.add_argument("--no-run", action="store_true", help="fetch the proposed mutants, for a later run to test")
	parser.add_argument("--repo", default=REPO, help=f"the package (default: {REPO})")
	parser.add_argument("--out", default=REPO, help="directory for the reports (default: this script's)")
	parser.add_argument("--dry-run", action="store_true", help="write the requests or mutants to files and send nothing")
	args = parser.parse_args()

	with tempfile.TemporaryDirectory(prefix="simpleflow-kimi.") as scratch:
		src = Path(scratch) / "src" # a copy, so that an edit during the run cannot move the lines
		for part in ("lib", "t"):
			shutil.copytree(Path(args.repo) / part, src / part)
		units = chosen = load_units(src)
		if args.only:
			wanted = {n.strip() for n in args.only.split(",")}
			missing = wanted - {n for u in units for n in u.names}
			if missing:
				sys.exit(f"No sub of this name: {', '.join(sorted(missing))}")
			chosen = [u for u in units if wanted & set(u.names)]
		version = re.search(r"\$VERSION = '([^']+)'", (src / PM).read_text(encoding="utf-8")).group(1)
		header = [f"SimpleFlow {version}, {args.repo} as it was at {datetime.now():%Y-%m-%d %H:%M}"]
		stem = Path(args.out) / ("simpleflow.kimi3.1pro" + (f".{args.only.replace(',', '.').replace(' ', '')[:60]}" if args.only else "") + f".{args.what}.txt")
		notes, unusable = [], []
		if args.what == "swaps":
			mutants = make_swaps(src, chosen)
			print(f"{len(mutants)} mutants", flush=True)
			if args.dry_run:
				for m in mutants:
					print(f"{m['line']}: {m['what']}: {m['replacement'].strip()}")
				return
			header.insert(0, "Mutants of SimpleFlow, made by PPI")
		else:
			batches = make_batches(units, chosen, args.what == "bugs")
			fields = BUG_FIELDS if args.what == "bugs" else MUTANT_FIELDS
			system = BUGS_PROMPT if args.what == "bugs" else MUTANTS_PROMPT.replace("{count}", str(args.count))
			sizes = [len(message_for(*b)) for b in batches]
			# 2.7 characters to a token, as LikeR.xs measured
			print(f"{args.what}: {len(batches)} request(s), {sum(sizes)} characters, about {sum(sizes) / 2.7 / 1000:.0f} thousand tokens", flush=True)
			if args.dry_run:
				where = CACHE / "dry-run"
				where.mkdir(parents=True, exist_ok=True)
				for number, batch in enumerate(batches, start=1):
					path = where / f"{args.what}.{number}.txt"
					path.write_text(system + "\n\n" + message_for(*batch), encoding="utf-8")
					print(f"   {path}: {batch[0][0].title} to {batch[0][-1].title}")
				return
			from openai import OpenAI # here, because the remote host has no such package
			key = os.environ.get("MINDROUTER_API_KEY")
			if not key:
				sys.exit("No API key: set MINDROUTER_API_KEY.")
			client = OpenAI(base_url=BASE_URL, api_key=key, timeout=TIMEOUT, max_retries=2)
			items, notes, tokens = ask_all(client, args, args.what, fields, system, batches)
			header.append(f"{len(batches)} request(s) at {args.effort} effort: {tokens[0]} tokens in, {tokens[1]} out")
			if args.what == "bugs":
				report_bugs(stem, header, items, notes, batches)
				sys.exit("Some requests failed; the report names them." if notes else 0)
			header.insert(0, f"Mutants of SimpleFlow, proposed by {MODEL}; each effect and test is the model's claim, and was not run")
			mutants = []
			for mutant in items:
				mutant["problem"] = place_mutant(mutant, batches[mutant["batch"]][0])
				(unusable if mutant["problem"] else mutants).append(mutant)
		for number, mutant in enumerate(mutants):
			mutant["id"] = number
		if mutants and not args.no_run:
			ran = test_mutants(args, mutants, src)
			for mutant, result in zip(mutants, ran["results"]):
				mutant.update(status=result["status"], why=result["why"])
				mutant["killer" if "effect" in mutant else "test"] = result["test"]
			report_mutants(stem, header, mutants, unusable, notes, ran, units)
		if notes:
			sys.exit("Some requests failed; the report names them.")


if __name__ == "__main__":
	main()
