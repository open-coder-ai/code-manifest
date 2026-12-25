# Limits

The fresh context is a convention. That the prompt equals the `launch` output is a convention too; the plugin
cannot enforce it. The explainer's read tools can technically reach specs and task files; only
its instructions forbid that. For `.py` files, the floor uses Python function boundaries. Other text files use Git
changed regions and line numbers; their citation check accepts lines overlapping a changed region or within 30
lines of one, which is weaker than function containment. The floor skips binary files. Only non-Python text
files are subject to the 1 MiB limit at either commit and patterns for lock, minified, vendored and generated
files. Skipped files appear in warnings and under **Not explained** in `code-manifest-report.html`.
A Python insertion can be labelled as added. The floor warns if a Python file does not parse.
A change of file mode that leaves the lines alone (a file becomes runnable, a link becomes a file) is listed
under **Not explained**; a Windows checkout with `core.fileMode=false` records no mode change, so it shows
nothing new. Other languages with braces are read under the same limits as a whole repository; past them, a
file's changed lines are named by their numbers, with a warning that says why.
What changed and no entry of the report names
is listed there too, with its lines; a comment or docstring edit alone is not.
A helper is called with two lines that name it and the file holding its instructions, and replies with one fixed
line: nothing of the change stands in either. Only where a check's helper is read-only does its answer hold the
notes, with their words. The instructions, a check's notes and the report stand in
`.code-manifest/run/`, and a helper reads them and the code. A workplace that wants its filter to see that has
to have it look at what helpers read and write; if it then refuses, this plugin stops and says so. Run from
outside the repository, the call holds the repository's full path, so its folder's name. The writers of a whole
repository are started by the command itself, without tools: it sends the code of the functions to your client's
model.
The page of a whole repository quotes the first full paragraph of its README, which nothing checks.

## What the box "what this change opens or closes" knows

The program reads a list of common forms. It misses many: in a test with 30 openly written dangerous changes it had
not been tuned on, it saw 15 (2026-12-25). An empty box does not mean a change is safe.

- Every file it can read: hidden characters; changes to an agent's instructions, hooks and settings files.
- Python, by its syntax tree: common web, mail and socket calls; `eval`, `exec`, unsafe loading and shell commands
  built from text; certificate and token signature checks turned off; key files and key-like environment names; modes
  every user may write; install hooks; a comparison of digests or a login or permission decorator taken out.
- JavaScript and TypeScript: `fetch`, `axios`, `got`, sockets; `eval`, `new Function`, built commands; certificate
  checks turned off; key-like environment names; npm's key file; `package.json` packages and install scripts.
- Go, Java, Kotlin, C#, Ruby, PHP and Rust, line by line: the best-known calls that skip a certificate, host or
  token check, run text, read a key or use the network; some comparisons and permission checks taken out. Much less
  is known here than for Python or JavaScript.
- Shell, Dockerfiles and workflows: `curl` and `wget`, a download piped into a shell, wider rights, `sudo` without a
  password, keys, packages, `eval`; a signature or checksum check or an image's user taken out; a workflow's write
  rights, secrets, actions and outside text in a run step.
- Packages from `requirements*.txt`, `pyproject.toml`, `setup.py`, `setup.cfg`, `package.json`, `go.mod`,
  `Cargo.toml`, `Gemfile` and .NET project files.
- Not read: other kinds of file, what is built from pieces or hidden on purpose, and what a library does inside.
