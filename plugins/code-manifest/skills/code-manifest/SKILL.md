---
name: code-manifest
description: Explain what a change does, in plain English, per changed function and text-file region, with citations. Launches an independent explainer agent with a fresh context and shows the rendered report. Use for a big or AI-written pull request, or when asked what a diff does.
---

# /code-manifest

The explanation is written in a fresh agent context, never by this session. This session may have written the
code, so nothing from it may shape the explanation. The report says what the code did before and does now; it
gives no verdict and does not claim to catch every change.

## Run

1. Settle two inputs and nothing else:
   - `REPO`: the absolute repository path;
   - `RANGE`: `BASE..HEAD`, the commits the change covers.
   If the `REPO` path the person gave does not exist, or is not a git repository, stop and ask the person
   for the right path. Never choose another checkout yourself, even one that looks like the same repository.
   Without git, ask for two folders: the old version and the new one.
   For two folders (`--before A --after B`, or "compare the folders A and B"), `REPO` is the folder you work
   in, `RANGE` is `folder:before..folder:after`, and the first `launch` takes `--before A --after B` in place of
   `--range RANGE`, with any `--before-name` and `--after-name` given. Ask if you cannot tell which is older.
   If `launch` prints no prompt, tell the person why and stop.
2. Build the prompt with the floor: `code-manifest launch --repo REPO --range RANGE --skill-version 0.4.22`.
   This is the first command of a run and it checks that the plugin and the `code-manifest` command are one
   version; give the same options to every later `launch`. Two answers mean they are not, and nothing was
   written. Tell the person, start no explainer, and wait:
   - it prints lines that start `code-manifest: Two versions`: show them all as they are;
   - it refuses `--skill-version`: the command is older than 0.4.22. Find where it lies
     (`command -v code-manifest`; in PowerShell `(Get-Command code-manifest).Source`) and show these lines, with
     that path in place of PATH:
     ```text
     Two versions of Code manifest are on this computer.
     The plugin is 0.4.22, but the command that would run is older than 0.4.22: PATH
     An older command may lack security fixes.
     To fix it, run one of these, then start again:
       update it:  python -m pip install --upgrade "git+https://github.com/open-coder-ai/code-manifest"
       or, only in Claude Code, remove it (the plugin brings its own):  python -m pip uninstall code-manifest
     Or say: go on with the older command.
     ```

   Go on only when the person says so after that: run the command again with `--other-version-ok` added, or,
   for the older command, without `--skill-version`. Never install or remove anything yourself.
   The command refuses a repository
   that is not a git repository and a range git cannot resolve. It first moves the files of an earlier run
   from `REPO/.code-manifest/run/` to `REPO/.code-manifest/earlier/<number>/` and deletes nothing. Lines that
   start `code-manifest:` are notes for you, not part of the prompt. If it reports a failed move, tell the
   person and stop. It also refuses to start a range again within 60 minutes while no report is saved. Use
   `launch --again` only when the run you started ended without a report, or the person asks to start over.
3. Start a fresh, write-capable agent using the current host's delegation feature:
   - Claude Code: Agent tool, `subagent_type` `code-manifest:explainer`.
   - Codex: start a general-purpose subagent with context forking off.
   - Cursor: use the `code-manifest-explainer` subagent in the foreground.
   - Devin: use `run_subagent` with the `subagent_general` profile in the foreground.
   - Factory Droid: use the Task tool with `subagent_type` `worker` and wait for the result.
   - Kimi Code: use the Agent tool with the `coder` subagent in the foreground.
   - GitHub Copilot: use the `code-manifest-explainer` agent and wait for the result (used in Copilot CLI 1.0.129).
   - OpenCode: use the `code-manifest-explainer` subagent and wait for its report.
   - Antigravity: start `code-manifest-explainer` with `invoke_subagent` and wait for its report.

   If the named subagent fails to start, start the host's fresh general-purpose subagent with the same
   `launch` output as its only prompt. For Cursor, that general-purpose type is `generalPurpose`; for
   OpenCode, `general`; for Antigravity, `self`. A subagent in the background has only started when the call
   returns: wait for its report. Only if the host has no fresh subagent with write and shell access, fall
   back to printing the prompt for the person to paste.

   Give it the entire `launch` output as its whole task prompt. Do not add the conversation, the task, a spec,
   commit messages or any hint. That the prompt equals the `launch` output is a convention; the plugin cannot
   enforce it. If the host lacks a fresh subagent with write and shell access, print the entire prompt and ask
   the person to paste it into a new session in `REPO`. Ask them to return with the result before continuing.
   The saved file decides, never the agent's reply. If there is no new
   `REPO/.code-manifest/run/report.json` after the explainer returns, it failed, whatever it says: read no
   other report. Run `launch --again` and start one new explainer with that output; if that also saves
   nothing, tell the person what it said. Never write or edit a
   draft or a report yourself.
4. Once `code-manifest save` has written the new report, read `summary` from
   `REPO/.code-manifest/run/report.json`. `save` also writes `REPO/.code-manifest/run/code-manifest-report.html`; no separate render step is needed.
   A report of more than 150 rules (one per changed function or region) is split: `code-manifest-report.html` is an
   index and each file, or each `area`, has its own `code-manifest-report-*.html`.
   Each time an explainer result reports token use, tool calls or time, record them as their own command:
   `code-manifest usage REPO/.code-manifest/run --total-tokens N --tool-uses N --duration-ms N`. Record only
   numbers the result gives; with none, skip the step and the page says "unmeasured". `show` re-renders the pages
   from `report.json` and still works.
5. Show the person the one-line summary and the path of `code-manifest-report.html`. The session itself never edits the report.
   For two folders, then run `code-manifest finish --repo REPO`, also after a failed run.

## Limits

The fresh context is a convention. The explainer's read tools can technically reach specs and task files; only
its instructions forbid that. For `.py` files, the floor uses Python function boundaries. Other text files use Git
changed regions and line numbers; their citation check accepts lines overlapping a changed region or within 30
lines of one, which is weaker than function containment. The floor skips binary files. Only non-Python text
files are subject to the 1 MiB limit at either commit and patterns for lock, minified, vendored and generated
files. Skipped files appear in warnings and under **Not explained** in `code-manifest-report.html`.
A Python insertion can be labelled as added. The floor warns if a Python file does not parse.

## What it is not

It is a reading aid. It does not approve, block or grade anything, and it can miss or misdescribe a change. The
person reads the diff where it matters.
