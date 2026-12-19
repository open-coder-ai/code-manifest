<img src="docs/assets/cover.svg" width="100%" alt="code-manifest cover: the question 'What does this change really do?', the four labels Added, Changed, Removed and Unchanged, and an example explanation of a changed function with its citation.">
# Code manifest
**What this change does, in plain English.** Code manifest is a Claude Code plugin that explains changes to Python functions in plain English, with citations to the code.
Use it when you review a pull request and want to understand what will happen after the merge.

![Report showing a function before and after a change, the condition that changed and its source lines](docs/assets/report.png)

## Install

You need Python 3.10 or later and Git. The Python commands use the standard library. Claude Code runs the agent that writes the explanations.

### In Claude Code

```text
/plugin marketplace add open-coder-ai/code-manifest
/plugin install code-manifest@code-manifest
```

### In a terminal

Install the command-line tools, then list the functions touched by a committed change. Run the second command in the repository under review.

```sh
python -m pip install "git+https://github.com/open-coder-ai/code-manifest"
code-manifest changed . main..HEAD
```

This prints the commit IDs and function list as JSON. Use the Claude Code skill for a written explanation.

## Try it

1. Open a feature branch in Claude Code. Replace `main` below with your base branch if it differs.
2. Run `/code-manifest main..HEAD`. The skill starts a separate agent to compare the two revisions.
3. Open `.code-manifest/run/report.html` and follow a citation back to the code. The skill gives you a summary and the report path. For the two-function test example, the underlying `save` command prints these lines.

```text
2 functions explained
report.html written
```

## What it explains and what it can miss

The agent aims to write one entry per changed Python function. It describes conditions, return values and side effects. It never judges whether the code is good or safe.

Coverage and citation checks are best-effort. The tool reads Python `.py` files and compares changed lines with function bodies. It warns about a file it cannot parse and does not explain it. A missing entry can produce a warning while the report still saves.

The tool checks structured citations against the revision, function and line range. It also checks quoted conditions. Entries can lack citations, and inline citations go unchecked. Read the source to confirm the explanation.

## What it does not promise

It gives no verdict on whether a change is good, safe or correct. It does not claim to catch every change: the floor reads only Python `.py` files and finds changed functions by line overlap. The fresh context of the explainer is a convention the plugin cannot enforce. Read the diff where it matters.

## Use cases: problems it helps you avoid, and how

**Merging code you don't fully understand.** Start with the before-and-after explanation for each changed function. Follow the cited lines to see which inputs now produce a different result.

**Overlooking planted or "sleeper" behaviour.** A helper's name can hide a removed check or a wider condition. Compare the quoted conditions and review new access to the network, files or environment.

**Missing behaviour your tests don't cover.** The agent reads the change even when no test exercises it.

**Losing a small change among moved functions.** Within each file, behaviour changes appear ahead of a single expandable line for functions marked unchanged.

Code manifest describes what changed; whether a change is safe is your call.

## Links

[Report reference](plugins/code-manifest/docs/report-schema.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache-2.0 license](LICENSE)
