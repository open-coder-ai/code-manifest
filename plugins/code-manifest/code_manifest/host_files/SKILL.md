---
name: code-manifest
description: Explain what a change does, in plain English, per changed function and text-file region, with citations; or a whole repository. Launches an independent explainer agent with a fresh context and shows the rendered report. Use for a big or AI-written pull request, or when asked what a diff does.
---

# /code-manifest

The explanation is written in a fresh agent context, never by this session. This session may have written the
code, so nothing from it may shape the explanation. The report says what the code did before and does now; it
gives no verdict and does not claim to catch every change.
Use it to explain a change, not to review, approve, block or grade one: it can miss or misdescribe a change,
and the person reads the diff where it matters.

## Musts

- Give the explainer the entire `launch` output as its whole task prompt. Do not add the conversation, the
  task, a spec, commit messages or any hint.
- The saved file decides, never the agent's reply. Never write or edit a
  draft or a report yourself.
- Never install or remove anything yourself.

After a shortened conversation, call this skill again before you go on from the step you had reached; files you
had read are gone too.

## Run

The `references/` files named below lie in this skill's folder, beside this file.

In every command, put `REPO`, and any path under it, in single quotes, so that nothing in a folder's name runs
(a single quote inside the path is written `'\''`).

1. No range given: ask once, "The change on this branch, or the whole repository?" If there is no change on
   this branch, say so and offer the whole repository. For the whole repository, before you run anything, read
   `references/whole.md` and follow it in place of the steps here. For a change, settle two inputs and
   nothing else:
   - `REPO`: the absolute repository path;
   - `RANGE`: `BASE..HEAD`, the commits the change covers.
   If the `REPO` path the person gave does not exist, or is not a git repository, stop and ask the person
   for the right path. Never choose another checkout yourself, even one that looks like the same repository.
   Without git, ask for two folders: the old version and the new one.
   For two folders (`--before A --after B`, or "compare the folders A and B"), `REPO` is the folder you work
   in, `RANGE` is `folder:before..folder:after`, and the first `launch` takes `--before A --after B` in place of
   `--range "RANGE"`, with any `--before-name` and `--after-name` given. Ask if you cannot tell which is older.
   If `launch` prints no prompt, tell the person why and stop.
2. Build the prompt with the floor: `code-manifest launch --repo REPO --range "RANGE" --skill-version 0.5.6`.
   This is the first command of a run and it checks that the plugin and the `code-manifest` command are one
   version; give the same options to every later `launch`. Two answers mean they are not, and nothing was
   written. Tell the person, start no explainer, and wait:
   - it prints lines that start `code-manifest: Two versions`: show them all as they are;
   - it refuses `--skill-version`: the command is older than 0.5.6. Before you answer the person, read
     `references/two-versions.md` and show the lines it gives.

   Go on only when the person says so after that: run the command again with `--other-version-ok` added, or,
   for the older command, without `--skill-version`.
   The command refuses a repository
   that is not a git repository and a range git cannot resolve. It first moves the files of an earlier run
   from `REPO/.code-manifest/run/` to `REPO/.code-manifest/earlier/<number>/` and deletes no report and no draft. Lines that
   start `code-manifest:` are notes for you, not part of the prompt. If it reports a failed move, tell the
   person and stop. It also refuses to start a range again within 60 minutes while no report is saved. Use
   `launch --again` only when the run you started ended without a report, or the person asks to start over.
3. Start a fresh, write-capable agent using the current host's delegation feature:
   Are you Codex, Cursor, Devin, Factory Droid, Kimi Code, GitHub Copilot, OpenCode, Antigravity or another
   agent that is not Claude Code? Then, before you start one, read `references/hosts.md`: the way to start it
   there is not the Claude Code one.
   - Claude Code: Agent tool, `subagent_type` `code-manifest:explainer`.

   `launch` prints two lines that send the explainer to its instructions in the run folder. Only for a helper
   that cannot read a file, use `launch --print`, which prints the instructions themselves.
   Add nothing to those two lines, and name nothing of the change in the call's name or description.
   Only when the named subagent is not installed, start the host's fresh general-purpose subagent with the same
   `launch` output as its only prompt. A subagent in the background has only started when the call
   returns: wait for its report.

   If a hook or a permission rule refuses the call, or a step the helper takes: stop. Tell the person the
   hook's own words and that nothing was sent another way; they can ask whoever keeps the rule to allow this
   plugin's helpers by name. Reword nothing, split nothing, and use no other helper or tool for the same thing.

   If the host has no fresh subagent with write and shell access, print `launch`'s output as it is and ask the person
   to paste it into a new session in `REPO`. Ask them to return with the result before continuing.
   If there is no new
   `REPO/.code-manifest/run/report.json` after the explainer returns and nothing was refused, it failed, whatever it says: read no
   other report. Run `launch --again` and start one new explainer with that output; if that also saves
   nothing, tell the person what it said.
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

Before you tell the person what a report covers, or why a file or change is not in it, read
`references/limits.md`.
