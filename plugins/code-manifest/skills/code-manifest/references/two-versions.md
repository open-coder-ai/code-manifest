# The command is older than the plugin

The command is older than 0.4.24. Find where it lies (`command -v code-manifest`; in PowerShell
`(Get-Command code-manifest).Source`) and show these lines, with that path in place of PATH:

```text
Two versions of Code manifest are on this computer.
The plugin is 0.4.24, but the command that would run is older than 0.4.24: PATH
An older command may lack security fixes.
To fix it, run one of these, then start again:
  update it:  python -m pip install --upgrade "git+https://github.com/open-coder-ai/code-manifest"
  or, only in Claude Code, remove it (the plugin brings its own):  python -m pip uninstall code-manifest
Or say: go on with the older command.
```
