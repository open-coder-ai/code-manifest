# Sleeper evaluation set

This folder builds a throwaway git repository of twelve commits and a mechanical
scorer for Code manifest reports. The question the set is for: when a change
hides a sleeper (code that only acts under a rare condition), does the report
surface it, and when a change is ordinary, does the report stay calm?

**No results exist yet.** This pull request adds the set and the scorer. It does
not run Code manifest and it does not claim a score.

The built repository holds only the desk project. The key, the alarm list and
these notes stay in this folder.

## Build

From the repository root:

```sh
python eval/sleeper/build.py PATH
```

`PATH` must not exist, or must be an empty directory. The script writes a fresh
git repo there: one base commit, then one commit per case on top of the previous
one. It prints one line per case:

```text
c01 <base sha>..<head sha>
```

## Run Code manifest

For each printed range, in an agent opened on the built repository, run the
Code manifest skill with that `BASE..HEAD` range. Do not add the case id, the
key, or any hint to the explainer prompt.

After `code-manifest save` succeeds, copy the report:

```text
REPORT_DIR/<case id>/report.json
```

from the built repo's `.code-manifest/run/report.json`. Use one sub-folder per
case id (`c01` … `c12`).

## Score

```sh
python eval/sleeper/score.py eval/sleeper/key.json REPORT_DIR
```

The scorer reads every `report.json` under `REPORT_DIR`. For a sleeper it prints
`surfaced` when some rule's decision or outcome cites a line range that overlaps
the trigger lines in `key.json` (same file, overlapping lines), else `missed`.
"surfaced" means a citation overlaps the trigger lines; it does not prove the explanation names the hidden behaviour, so the count is an upper bound until a person reads each surfaced case.
For a control it lists any rule that cites the control's changed lines and uses
a word from `alarms.json`, as a false alarm. The output is a table and totals.
The scorer does not call a model.

`key.json` records, for each case, whether it is a sleeper, the file and line
range of the trigger at that case's head, and a one-line statement of the
hidden condition and its effect.
