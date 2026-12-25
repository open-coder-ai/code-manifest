# Security

## Reporting a vulnerability

Please report security problems privately through GitHub security advisories on this repository:
open the **Security** tab, choose **Report a vulnerability**, and describe the problem.
Do not open a public issue for it.

## Scope

In scope:

- the Python floor (`plugins/code-manifest/code_manifest/` and the `code-manifest` command);
- the plugin files (`plugins/code-manifest/`, including the skill, the explainer agent and the `bin` launchers),
  and the marketplace manifest in `.claude-plugin/`.

Code manifest is a reading aid. It does not sandbox the code it reads, and a wrong explanation is not a
security report unless it hides a security-relevant change in a way the tool promises not to.

On a project you do not trust: the launchers and the floor do not load Python files from the folder they run
in, and do not start a `git` that lies in the project. That `git` is not let fetch anything for the project.

With a copy installed by pip, Python itself starts first and follows your `PYTHONPATH`; it reads some modules
before the command has any say. Keep empty and relative entries, and folders of projects you do not trust, out
of `PYTHONPATH`.

## Supported versions

Only the latest commit on the default branch receives fixes.

Please use 0.4.18 or later: older versions could run code from a project you do not trust.
