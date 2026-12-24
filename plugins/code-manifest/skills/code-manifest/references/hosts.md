# The explainer in an agent other than Claude Code

Start a fresh, write-capable agent:

- Codex: start a general-purpose subagent with context forking off.
- Cursor: use the `code-manifest-explainer` subagent in the foreground.
- Devin: use `run_subagent` with the `subagent_general` profile in the foreground.
- Factory Droid: use the Task tool with `subagent_type` `worker` and wait for the result.
- Kimi Code: use the Agent tool with the `coder` subagent in the foreground.
- GitHub Copilot: use the `code-manifest-explainer` agent and wait for the result (used in Copilot CLI 1.0.129).
- OpenCode: use the `code-manifest-explainer` subagent and wait for its report.
- Antigravity: start `code-manifest-explainer` with `invoke_subagent` and wait for its report.

The general-purpose type, only when the named one is not installed: Cursor `generalPurpose`, OpenCode `general`,
Antigravity `self`.
