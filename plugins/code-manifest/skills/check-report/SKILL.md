---
name: check-report
description: Check a saved Code manifest report against the code with one more agent, then fix it once. Use only when the person asks for the saved report to be checked, for example "check this report". Never run it after a report by itself, and never offer it.
---

# /check-report

A person has a report and wants it compared with the code. One fresh agent reads the change and the report and
writes at most three notes. The explainer then fixes the report once. One round: no second check, no loop.
The checker reads the report, the diff and the code; give it no conversation, task, title or commit message.
Never write or edit a draft or a report yourself. Never install or remove anything yourself.

After a shortened conversation, call this skill again before you go on from the step you had reached; files you
had read are gone too.

## Run

The `references/` files named below lie in this skill's folder, beside this file.

In every command, put `REPO`, and any path under it, in single quotes, so that nothing in a folder's name runs
(a single quote inside the path is written `'\''`).

1. Settle `REPO`, the absolute path of the repository that holds the report. Pass `--range "RANGE"` below only
   when the person named a range.
2. Run `code-manifest check --repo REPO --skill-version 0.5.4`. This also checks that the plugin and the
   `code-manifest` command are one version. Two answers mean they are not, and nothing was written. Tell the
   person, start no checker, and wait:
   - it prints lines that start `code-manifest: Two versions`: show them all as they are;
   - it refuses `--skill-version` or does not know `check`: the command is older than 0.5.4. Before you
     answer the person, read `references/two-versions.md` and show the lines it gives.

   Go on only when the person says so after that: run the command again with `--other-version-ok` added, or,
   for the older command, without `--skill-version` (one older than 0.4.21 has no check at all).
   The command prints two lines that send the checker to its instructions in the run folder (`--print`
   prints the instructions themselves, only for a helper that cannot read a file), or one line that says why
   there is no check: no saved report, or one of another range or of commits the range no longer names. Then
   tell the person that line, offer to make a new report, and stop. It keeps the report as it is now.
3. Start exactly one fresh checker with the current host's delegation feature, and give it the whole output as
   its whole task prompt, with nothing added:
   - Claude Code: Agent tool, `subagent_type` `code-manifest:checker`.
   - Codex: start a general-purpose subagent with context forking off.
   - Cursor: use the `code-manifest-checker` subagent in the foreground.
   - Devin: use `run_subagent` with the `subagent_general` profile in the foreground.
   - Factory Droid: use the Task tool with `subagent_type` `worker` and wait for the result.
   - Kimi Code: use the Agent tool with the `coder` subagent in the foreground.
   - GitHub Copilot: use the `code-manifest-checker` agent and wait for the result.
   - OpenCode: use the `code-manifest-checker` subagent and wait for its reply.
   - Antigravity: start `code-manifest-checker` with `invoke_subagent` and wait for its reply.

   Add nothing to those two lines, and name nothing of the change in the call's name or description.
   Only when the named subagent is not installed, start the host's fresh general-purpose subagent with the same prompt
   (Cursor `generalPurpose`, OpenCode `general`, Antigravity `self`). If no fresh subagent can be started, or
   it replies anything but `Saved.` or the JSON verdict itself, say that the report was not checked, with its reply,
   and stop. A checker that is read-only replies with the JSON: write it unchanged, with your file-writing tool, to
   `REPO/.code-manifest/run/check-reply.json`, run
   `code-manifest check --repo REPO --notes --from REPO/.code-manifest/run/check-reply.json`, then go on with
   step 4. Never put the reply into a shell command.

   If a hook or a permission rule refuses the call, or a step the helper takes: stop. Tell the person the
   hook's own words and that nothing was sent another way; they can ask whoever keeps the rule to allow this
   plugin's helpers by name. Reword nothing, split nothing, and use no other helper or tool for the same thing.
4. Run `code-manifest check --repo REPO --result`. It prints how many notes the checker left, or that it left no
   verdict: then tell the person that line and stop. With 0 notes (`{"verdict": "pass"}`), run `code-manifest check --repo REPO --done`.
   If it says the report changed, run `code-manifest check --repo REPO --undo` and say so in one line. Then say
   the line for 0 notes below and stop.
5. Otherwise run `code-manifest check --repo REPO --fix`. It puts the notes into the explainer's instructions and
   prints two lines. Start one fresh, write-capable explainer as the code-manifest skill does, with the same rule
   after a refusal (Claude Code: `subagent_type` `code-manifest:explainer`), and give it those two lines and nothing
   else. Start it once, whether or not its save succeeds.
6. Run `code-manifest check --repo REPO --done`. It says whether the saved report changed; this decides, not
   the explainer's reply. When it changed, record what the checker and the explainer used, each with
   `code-manifest usage REPO/.code-manifest/run --total-tokens N --tool-uses N --duration-ms N`, only numbers
   their results give. When it did not change, record nothing.

## Tell the person

Keep it short. `N` is the number `--result` printed; take what changed and what was not taken from
`REPO/.code-manifest/run/draft-answers.json`.

- Report changed: "Checked against the code by another agent: N notes. Changed: ... Not taken: ... (why).
  To go back: code-manifest check --repo REPO --undo"
- No notes: "0 notes, report unchanged. That is no proof that it is right."
- Notes, but the report did not change: "Checked against the code by another agent: N notes. Your report is as
  it was." Then say why in one line: no note was taken, or the fix did not pass the save check.

Then give the path of `REPO/.code-manifest/run/code-manifest-report.html`. Say nothing more about how good the report is.

## Limits

The checker is told to edit nothing, to leave its verdict with one command, and never to run the repository's code. It needs a shell for `code-manifest diff`, so
this holds by instruction, not by its tools. It can miss a fault or name one that is not there.
