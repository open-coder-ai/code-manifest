# The checker and the explainer in an agent other than Claude Code

The checker of step 3:

- Codex: start a general-purpose subagent with context forking off.
- Cursor: use the `code-manifest-checker` subagent in the foreground.
- Devin: use `run_subagent` with the `subagent_general` profile in the foreground.
- Factory Droid: use the Task tool with `subagent_type` `worker` and wait for the result.
- Kimi Code: use the Agent tool with the `coder` subagent in the foreground.
- GitHub Copilot: use the `code-manifest-checker` agent and wait for the result.
- OpenCode: use the `code-manifest-checker` subagent and wait for its reply.
- Antigravity: start `code-manifest-checker` with `invoke_subagent` and wait for its reply.

The general-purpose type, when the named one fails to start: Cursor `generalPurpose`, OpenCode `general`,
Antigravity `self`.

The explainer of step 5 must be able to write. Use the same line with `explainer` in place of `checker`; a
general-purpose line stays as it is.
