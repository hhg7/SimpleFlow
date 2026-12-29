#!/usr/bin/env perl
# A mock RNA-seq pipeline, to show what report() draws, run on this working
# copy's lib/ rather than any installed SimpleFlow:
#
#   perl pipeline.pl
#
# The tools it calls are all example/tool under other names, which sleeps a
# little and writes its output from its inputs; see its header. Each run
# starts again in example/work/ and writes example/work/trace.jsonl,
# example/work/report.html and example/work/flow.svg. Author-only: it needs
# symbolic links, and MANIFEST.SKIP keeps it and example/ out of the
# distribution.
use strict;
use warnings FATAL => 'all';
use feature 'say';
use FindBin ();
use lib "$FindBin::Bin/lib";
use File::Path ();
use File::Spec;
use SimpleFlow qw(task parallel report);

my $example = File::Spec->catdir($FindBin::Bin, 'example');
my $work = File::Spec->catdir($example, 'work');
File::Path::remove_tree($work) if -d $work;
my $bin = File::Spec->catdir($work, 'bin');
File::Path::make_path($bin, map { File::Spec->catdir($work, $_) } qw(raw trimmed bam ref));
my $tool = File::Spec->catfile($example, 'tool');
foreach my $name (qw(fetch download index trim fastqc align count summarize plot publish)) {
	my $link = File::Spec->catfile($bin, $name);
	symlink($tool, $link) or die "cannot link $link to $tool: $!";
}
local $ENV{PATH} = "$bin:$ENV{PATH}";
chdir $work or die "cannot chdir to $work: $!";

open my $trace, '>', 'trace.jsonl' or die $!;
local %SimpleFlow::DEFAULTS = (trace_fh => $trace, quiet => 1);
my @samples = qw(s1 s2 s3);

# there already, so this step is skipped
open my $gtf, '>', 'ref/genes.gtf' or die $!;
close $gtf;
task(cmd => 'download ref/genes.gtf', output_file => 'ref/genes.gtf', note => 'the annotation');
task(cmd => 'download ref/genome.fa', output_file => 'ref/genome.fa', note => 'the genome');
task(cmd => 'index ref/genome.idx ref/genome.fa', input_file => 'ref/genome.fa', output_file => 'ref/genome.idx');

parallel(jobs => 3, tasks => [map {
	{ cmd => "fetch raw/$_.fq", output_file => "raw/$_.fq", note => "sample $_" }
} @samples]);
task(cmd => 'fastqc qc ' . join(' ', map { "raw/$_.fq" } @samples),
	input_files => [map { "raw/$_.fq" } @samples], output_dir => 'qc', note => 'quality-check the raw reads');
parallel(jobs => 3, tasks => [map {
	{ cmd => "trim trimmed/$_.fq raw/$_.fq", input_file => "raw/$_.fq", output_file => "trimmed/$_.fq" }
} @samples]);
parallel(jobs => 3, tasks => [map {
	{ cmd => "align bam/$_.bam trimmed/$_.fq ref/genome.idx",
	  input_files => ["trimmed/$_.fq", 'ref/genome.idx'], output_file => "bam/$_.bam" }
} @samples]);
task(cmd => 'count counts.tsv ref/genes.gtf ' . join(' ', map { "bam/$_.bam" } @samples),
	input_files => ['ref/genes.gtf', map { "bam/$_.bam" } @samples], output_file => 'counts.tsv');
task(cmd => 'summarize summary.html counts.tsv', input_file => 'counts.tsv', input_dir => 'qc',
	output_file => 'summary.html', note => 'QC and counts on one page');
# fails on purpose; die => 0 lets the pipeline go on
task(cmd => 'plot plots.pdf counts.tsv', input_file => 'counts.tsv', output_file => 'plots.pdf', die => 0);
task(cmd => 'publish published.txt summary.html', input_file => 'summary.html', output_file => 'published.txt',
	dry_run => 1, note => 'a dry run');
close $trace;

my $count = report(trace => 'trace.jsonl', html => 'report.html', svg => 'flow.svg', title => 'Mock RNA-seq, 3 samples');
say "$count tasks: see $work/report.html and $work/flow.svg";
