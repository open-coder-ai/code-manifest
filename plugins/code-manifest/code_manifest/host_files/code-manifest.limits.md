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
file's changed lines are named by their numbers, with a warning that says why. What changed and no entry of the report names
is listed there too, with its lines; a comment or docstring edit alone is not.
The page of a whole repository quotes the first full paragraph of its README, which nothing checks.
