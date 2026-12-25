<img src="docs/assets/cover.svg" width="100%" alt="Code manifest cover: the question 'What does this change really do?', the labels Added, Changed, Removed and Behaviour unchanged, and an example entry for a changed function: what it did before, what it does now, and the line that shows it.">

# Code manifest

**What this change does, in plain English.** Code manifest is a coding-agent plugin that explains changes to Python functions and changed regions in other text files, with citations to the code.
Use it when you review a pull request and want to understand what will happen after the merge.

<picture><source media="(max-width: 600px)" srcset="docs/assets/report-narrow.svg"><img src="docs/assets/report.svg" width="100%" alt="A Code manifest report, shortened: refunds now subtract store credit instead of adding it, with one function changed, one added and one removed. The opened entry, refund_amount, shows what it did before and does now, an example where a refund of 10.00 now returns -15.00, and the changed line, amounts.py:41."></picture>

## Install

You need Python 3.10 or later and Git.

For Claude Code, use one of these two pairs of lines; no pip step is needed.

In a terminal:

```sh
claude plugin marketplace add open-coder-ai/code-manifest
claude plugin install code-manifest@code-manifest
```

In Claude Code's message box, not in the terminal:

```text
/plugin marketplace add open-coder-ai/code-manifest
/plugin install code-manifest@code-manifest
```

For the other agents, install the standard-library CLI so `code-manifest` is on the agent's `PATH`.

```sh
python -m pip install "git+https://github.com/open-coder-ai/code-manifest"
```

To update, update both the plugin and this pip package (with the pip of the Python that has it): they are two copies. In Claude Code, update the plugin with `claude plugin marketplace update code-manifest`, then `claude plugin update code-manifest@code-manifest`, and restart. In Claude Code the plugin puts its own command on the `PATH` (tried with 2.1.357 on Linux; seen once in the desktop app on Windows), so the pip step is not needed there, and an older pip copy in an earlier folder is the one that runs.

| Agent | Install | Run in the repository under review | Status |
| --- | --- | --- | --- |
| Claude Code | The lines above. | `/code-manifest main..HEAD` | used in Claude Code; used once on macOS (Apple silicon) with 0.5.4 |
| Codex | `codex plugin marketplace add open-coder-ai/code-manifest`, then `codex plugin add code-manifest@code-manifest` | Select the Code manifest skill and ask it to explain `main..HEAD`. | used in Codex |
| Cursor | In Customize, choose **From GitHub Repository**, import `open-coder-ai/code-manifest`, and install Code manifest. | `/code-manifest main..HEAD` | used in Cursor |
| Devin | In Devin, open Plugins, choose Add plugin from repository, enter Repository https://github.com/open-coder-ai/code-manifest and Subdirectory plugins/code-manifest, then click Add; start a new session. | `/code-manifest:code-manifest main..HEAD` | used in Devin |
| Factory Droid | `droid plugin marketplace add open-coder-ai/code-manifest`, then `droid plugin install code-manifest@code-manifest --scope user` | `/code-manifest main..HEAD` | package files checked; not yet run in this agent |
| Kimi Code | `git clone https://github.com/open-coder-ai/code-manifest`, then `/plugins install ./code-manifest/plugins/code-manifest` in Kimi Code from the clone's parent directory. Run `/reload`. | `/skill:code-manifest:code-manifest main..HEAD` | package files checked; not yet run in this agent |
| OpenCode | `code-manifest setup opencode` (add `--project` for this project only). Update: upgrade the package with `python -m pip install --upgrade "git+https://github.com/open-coder-ai/code-manifest"`, then run it again. Remove: `code-manifest setup opencode --remove`. | Ask: Use the code-manifest skill to explain `main..HEAD`. | set up checked, not yet run in this agent |
| Google Antigravity | `code-manifest setup antigravity` (add `--project` for this project only). Update: upgrade the package as for OpenCode, then run it again. Remove: `code-manifest setup antigravity --remove`. | `/code-manifest main..HEAD` | set up checked, not yet run in this agent |
| GitHub Copilot | `copilot plugin marketplace add open-coder-ai/code-manifest`, then `copilot plugin install code-manifest@code-manifest` | `/code-manifest main..HEAD` | used in Copilot CLI 1.0.129 |
| Without git | Git must still be installed. Put the two versions in two folders: from Subversion, `svn export -r REV URL FOLDER`; from Mercurial, `hg archive --config ui.archivemeta=false -r REV FOLDER`. | `/code-manifest --before ./v1 --after ./v2` | the commands are covered by the tests; not yet run in an agent |

Copilot cannot limit the shell to `code-manifest`: its explainer agent can run any command you allow. The same
holds in OpenCode and Antigravity.

`setup` prints every file it writes, never overwrites a file it did not write, and leaves alone a file you changed.

In OpenCode, ask in a plain sentence. OpenCode 2 gets no `/code-manifest` command from `setup`. OpenCode 1 also
offers the skill as `/code-manifest`, and runs any ``!`command` `` typed after it, so do not use it there.

For Antigravity, use only `code-manifest setup antigravity`. Do not install this repository or its
`plugins/code-manifest` folder with `agy plugin install` or `agy plugin import`: that folder's agents name another
host's tools, and Antigravity's docs warn that an unknown tool name may hang a subagent.

In Cursor's local agent mode the plugin's own explainer agent cannot start, so the skill uses a fresh general-purpose agent with the same prompt.

If an older version installs, run `codex plugin marketplace upgrade code-manifest`, then add the plugin again.

Claude Code, Devin, Codex, Cursor and GitHub Copilot have been run end to end; the other rows are checked by the test suite's packaging tests, not in the agent itself.

### In a terminal

List the functions and regions touched by a committed change from the repository under review.

```sh
code-manifest changed . main..HEAD
```

This prints the commit IDs, Python functions, changed regions in other text files, and skipped files as JSON. Use the agent skill for a written explanation.

> **Is it a stranger's code?** Take care before you use this plugin on it. Code you don't know can hold text and files made to trick tools and AI agents, not only people. Code manifest reads the code and is built not to run it; the agent that writes the explanation works with the rights your coding agent gives it, and no tool catches everything. Its report explains what the code does; it doesn't say that the code is safe.
>
> - Know where the code comes from and what it is, before you start.
> - Open it in a throwaway place, such as a container or a cloud session, not beside your own files and keys.
> - Keep this plugin up to date.

## Try it

1. Open a feature branch in your agent. Replace `main` below with your base branch if it differs.
2. Run the Code manifest skill as shown in the table. The skill hands the comparison to a fresh agent context.
3. Open `.code-manifest/run/code-manifest-report.html` and follow a citation back to the code. The skill gives you a summary and the report path. For a change to one Python function and one Go region, `save` prints the following lines.

```text
2 entries explained
What it opens or closes: the program's list found nothing. It knows only common forms and misses many: read the change.
code-manifest-report.html written
```

For two Python functions alone, the first line reads `2 functions explained`.

A range `main..HEAD` covers what your branch brings: it is counted from the commit where the branch left `main`, and
when `main` has moved on since, the page says which commit that is. Changes you have not committed are not on the
page; it says how many files held some when it was made. A renamed file is listed once, and lines that stand
unchanged in it are not counted as added or removed.

What a report costs, as measured on 2026-12-22 on eight small test changes with a smaller model: writing one took a
mean of 60,594 tokens and 157 seconds. The token count includes what the agent loads before its task.

Before it hands over to the explainer, `code-manifest launch` moves an earlier run's report and drafts from
`.code-manifest/run/` to `.code-manifest/earlier/<number>/`. It deletes no report and no draft; comparing two folders, it replaces the copy it kept of the earlier two. `launch --continue` moves nothing.
It refuses to start the same range again within 60 minutes while no report is saved; `launch --again` starts over.

`save` compares the new report with each earlier one of the same two commits. It counts texts of five words or more
that are word for word the same. At 10% or more, and at least three, it warns and the page says so in its foot. It
does not catch a full rewording. It also warns when a command's target uses no word of the cited lines, or when a
report with a new effect has no diagram. These warnings never stop the save.

## Check a report

When a change matters to you, say "check this report", or use `/code-manifest:check-report`. One more agent compares the saved report with the code and writes at most three notes, the report is fixed once, and you are told how to go back; this never starts by itself.

In one test with a smaller model on 2026-12-22, on 28 small changes, it took about 107,000 tokens and 230 seconds more. All 7 marked faults were named; 26 of the 52 notes were trifling or wrong, and of 25 fixed reports 20 got better, 4 stayed the same and 1 got worse.

How to ask: `/code-manifest:check-report` in Claude Code and Devin, `/skill:code-manifest:check-report` in Kimi Code, `/check-report` in Cursor, Factory Droid and GitHub Copilot; in Codex, select the skill; in OpenCode and Google Antigravity, the skill is `code-manifest-check-report` (run `setup` again after an update). The check has not yet been run inside any of these agents, so these forms are untried. It does not check a comparison of two folders. The agent that checks needs a shell for `code-manifest diff`: it writes nothing by instruction, not by its tools.

## The whole repository

Run the skill with no range and it asks: the change on this branch, or the whole repository? For the whole repository it first says how much there is and what it will roughly cost, and waits for your yes. You get one page: what the program is for, two or three ways through it, what it touches, its parts, and every function in one sentence with its line. A model writes the sentences and they can be wrong: of 60 drawn by lot from two of our Python projects, checked by hand on 2026-12-24, 58 were right and 2 were wrong. Other languages are not measured. The code of the functions is sent to the model your client uses.

<img src="docs/assets/whole-project.png" width="100%" alt="The page of a whole repository, on a desktop and on a phone. Above, the front page: what the program is for, the contents, a box that lists what the program touches. Below, one part's page: what comes in and goes out, then each function in one sentence with its line.">

The program finds the functions, counts them and lists what it left out: tests and tool folders, files it could not read, languages it does not know. Small helpers without any tool write the sentences; one more writes the front page from those sentences. In two runs on our own Python repositories (602 and 695 functions), on 2026-12-24, each took under two minutes and about $0.25 at list price. Other languages and clients are unmeasured. Helpers are started with the `claude` command; where there is none, the session writes the batches itself, one after the other, and says so.

In a terminal:

```sh
code-manifest whole plan .
code-manifest whole write . --small NAME --middle NAME
code-manifest whole page .
```

`NAME` is what your client calls its smallest and a middle model. Sentences are kept under `.code-manifest/whole/`, so a later run writes only what changed.

## What it explains and what it can miss

The agent aims to write one entry per changed Python function and changed region in other text files. It describes conditions, return values and side effects. It never judges whether the code is good or safe.

For Python `.py` files the tool matches changed lines to functions and warns if a file does not parse. For other text files it names a group of changed lines by a definition line among them or around them, and else by the line numbers. It reads definition lines with patterns, not a parser, so it can miss one.

The tool checks the revision, file, line range and quoted conditions in structured citations. For Python it checks that the lines are inside the named function. Elsewhere it accepts lines up to 30 lines from a change on the cited side. This is weaker than function containment. Only a citation that overlaps changed lines counts toward region coverage. Missing coverage triggers a warning and the report can still save.

The **Not explained** list at the end of `code-manifest-report.html` names each skipped file and gives the reason. The commands also print a warning for each one. The tool skips binary files. For text files other than `.py`, it skips files over 1 MiB at either commit and files matching [configured patterns](plugins/code-manifest/code_manifest/data/skip_files.json) for lock files, minified assets, vendored code and generated files.

### What a change opens or closes

A box on the page, and one line in the terminal, list what the program itself finds in the two versions: use of the
network, a download that is run, keys being read, a safety check turned off or taken out, wider rights, new
packages, what runs at install or start, text run as a program, changes to an agent's instructions, and hidden
characters. It reads a list of common forms, so it misses many. In a test with 30 openly written dangerous changes it
had not been tuned on, it saw 15 (2026-12-25). An empty box does not mean the change is safe: read the change.

**New** is a thing the project did not have. For a check turned off, text run as a program, a download that is run,
wider rights and a key read, one more place is new too, and the box says where the same already stands. **Gone** is
what stands nowhere after the change, or a safety line that was taken out. A move inside the program is neither. [Limits](plugins/code-manifest/skills/code-manifest/references/limits.md) says what is read, by language.

## What it does not promise

It gives no verdict on whether a change is good, safe or correct. It does not claim to catch every change. Entries can lack citations, and inline citations go unchecked. The fresh context of the explainer is a convention the plugin cannot enforce. Read the diff where it matters.

## Use cases: problems it helps you avoid, and how

**Merging code you don't fully understand.** Start with the before-and-after explanation for each changed function. Follow the cited lines to see which inputs now produce a different result.

**Overlooking planted or "sleeper" behaviour.** A helper's name can hide a removed check or a wider condition. Compare the quoted conditions and review new access to the network, files or environment.

**Missing behaviour your tests don't cover.** The agent reads the change even when no test exercises it.

**Losing a small change among moved functions.** Within each file, behaviour changes appear ahead of a single expandable line for functions marked unchanged.

Code manifest describes what changed; whether a change is safe is your call.

## Links

[Report reference](plugins/code-manifest/docs/report-schema.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0 license](LICENSE)
