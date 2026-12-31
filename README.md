<p><img src="docs/assets/cover.svg" width="100%" alt="Code manifest cover: the question 'What does this change really do?', the labels What changes, Look here first and The flow, and an example from a small practice app that saves bookmarks. Before: the server saved the address that you sent. Now: the server opens that address first. Shown by app.py, line 28."></p>

# Know what a change really does, before you merge it
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)

Code manifest lets your coding agent explain a code change in easy English to somebody who hasn't read the code. Use it for a big, unfamiliar or AI-written change. It is text, not a program: a page for your session, and two for the fresh agents that read the code.

- **You get one screen.** What will be different after the merge, at most three places to look at first, and what the agent didn't read.
- **A fresh agent explains it.** It gets the code, not your plan or your conversation. Those say what was meant, not what was done.
- **You see the flow when it changes.** A sequence diagram shows who calls whom now, with the new steps marked.
- **You see what is missing or extra.** Your session compares the change with what you asked for.
- **It looks for security holes, if you ask.** A second fresh agent then looks [only for those](#look-for-security-holes).

## How it works

<p><picture><source media="(max-width: 600px)" srcset="docs/assets/flow-narrow.svg"><img src="docs/assets/flow.svg" width="100%" alt="Flow chart. The agents: 1 your session starts a fresh agent and gives it the code and the range, not your plan; 2 the fresh agent reads the change and the code around it, and is told to run nothing of it; 3 it opens each line that it names again and deletes what the code doesn't show. You: 4 you get one screen with what changes, where to look first, and how it runs now if the flow has changed; 5 a comparison of what you asked for but isn't in it, and what is in it but you didn't ask for; 6 you decide: merge, stop or ask the author, after opening the line it names. It explains the change; it is not a safety check."></picture></p>

The pages: [for your session](plugins/code-manifest/skills/code-manifest/SKILL.md), [for the agent that explains](plugins/code-manifest/skills/code-manifest/references/explain.md) and [for the agent that looks for security holes](plugins/code-manifest/skills/code-manifest/references/attack.md).

## Set it up

You need Git and a coding agent that can start a second agent. Install the plugin:

| Agent | How to install it |
|---|---|
| Claude Code | `/plugin marketplace add open-coder-ai/code-manifest`<br>`/plugin install code-manifest@code-manifest` |
| GitHub Copilot CLI * | `copilot plugin marketplace add open-coder-ai/code-manifest`<br>`copilot plugin install code-manifest@code-manifest` |
| Codex * | `codex plugin marketplace add open-coder-ai/code-manifest`<br>`codex plugin add code-manifest@code-manifest` |
| Factory Droid * | `droid plugin marketplace add open-coder-ai/code-manifest`<br>`droid plugin install code-manifest@code-manifest` |
| Cursor * | In Customize, choose **From GitHub Repository** and import `open-coder-ai/code-manifest` |
| any other agent * | download this repository and copy the folder `plugins/code-manifest/skills/code-manifest` into your project's `.agents/skills` |

Commands that start with `/` go into the agent's chat, the others into a terminal. Then start a new session.

\* Not run with version 1.0.0 or later yet.

## Use it

Ask in your project: *"What does this branch really do?"* or, in Claude Code, `/code-manifest`. To name the change yourself, add it: `/code-manifest main...my-branch`. That means: what `my-branch` adds to `main`.

This is part of an answer about a practice change:

> **After the merge.** Saving a bookmark no longer needs a title. The server now reads the page and stores its title and description.
>
> **Look at this first.**
>
> 1. **The server now visits every saved URL.** Before: the server only checked the address and saved it. Now: `app.py:28` calls `page_info.fetch(url)` on every save, even when a title is given. There is no host check, so an address on the server's own network is visited too.
> 2. **A missing title no longer causes an error.** Before: `app.py:27-28` returned 400 "A bookmark needs a title". Now: `app.py:29` uses the page title, or else the domain name.
>
> **The flow.** Before: Client → App → Store

```mermaid
sequenceDiagram
    participant Client
    participant App
    participant Site
    participant Store
    Client->>App: POST /bookmarks
    App->>Site: NEW: fetches the page for its title and description
    Site-->>App: NEW: returns the page, or nothing on error
    App->>Store: CHANGED: saves url, title and description
```

> **Not read.** Opened 4 of 4 changed files. Could not follow: the bookmarks table, since it is not in the repo.
>
> This explains the change. It is not a safety check.

The answer is shortened here. GitHub and many editors draw the diagram. In a plain terminal you see its text.

## Look for security holes

Ask: *"Also look for security holes."* Another fresh agent reads the change with one question: does it open a way to attack the program or its users? It names at most three places, the worst first: who could do what, what is missing, and the line. Your session also offers this by itself when the change touches a check of sign-in, permission or payment, or takes new input from users.

How far can you trust it? We tried it once on each of 56 short practice changes:

- **Holes that we had planted:** it named all 26, also the 10 that only show when you follow the code through several files. The normal answer named 25 of them.
- **Holes that we had not noticed ourselves:** we had built 30 changes without a hole, and a stricter check later found that four of them have one all the same. The security look had named one of these four clearly, and only came near the other three. Real holes are harder to find than planted ones.
- **Changes without a hole:** it warned about 15 of 26. Most of these warnings were small true remarks, old problems or guesses; few were plainly wrong.

So open each line before you act on it, and don't read "I found none" as "this code is safe".

## How good is it?

We measured it in December 2026 with a small model, once per change, on 60 short practice changes. Judges who didn't know where an answer came from rated each one.

| | The normal answer | Our Python program before it (0.5.6) |
|---|---|---|
| Planted problems named at the top, of 20 | 19 | 19 |
| Changes that open a way to attack, named at the top, of 16 | 13 (all 16 somewhere in the answer) | 3 (12) |
| Changes that we had built without a problem, with a wrong or alarming statement at the top, of 24 | 1 | 0 |
| Median time per change | 67 seconds | 171 seconds |

The first three rows were measured just before one last sentence, about where the diagram says "NEW:", was changed. Two earlier wordings had 2 wrong or alarming statements, not 1. A stricter check later found a weakness in 4 of these 24 changes.

**The diagrams give an overview; they prove nothing.** All 58 of the last round draw. Of 23 that two readers compared with the code, 2 to 4 had a wrong arrow or label, and 6 or 7 left out a step that matters. None appeared in 8 runs on changes that don't alter the flow.

## Good to know

- **It can be wrong.** Open the line that it names before you act on it.
- **It is not a safety check.** No answer means "this code is safe". Keep your reviews, tests and scanners.
- **Real changes are bigger than ours.** Other models may do better or worse.
- **Is it a stranger's code?** It can hold text made to trick AI agents. The page tells the agent to obey none of it and to run nothing, but that is a request, not a lock. Open such code in a throwaway place, such as a container or a cloud session, not beside your own files and keys.
- **The older version was a Python program** that wrote an HTML page. It gets no more fixes, security fixes included. It is [in the history](https://github.com/open-coder-ai/code-manifest/tree/cd22a13). If you installed it with pip: `python -m pip uninstall code-manifest`.

## Related tools

Also from [open-coder-ai](https://github.com/open-coder-ai), for working with coding agents:

- [chock](https://github.com/open-coder-ai/chock) blocks an agent's known wrong moves, such as committing a secret, before they land.
- [agent-localhost](https://github.com/open-coder-ai/agent-localhost) lets your agent run your app's tests on your computer, against simulations.
- [context-report](https://github.com/open-coder-ai/context-report) finds what is broken in an agent plugin and tells you the fix.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## License

Apache License 2.0, see [LICENSE](LICENSE).
