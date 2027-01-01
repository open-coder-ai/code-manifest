<p><img src="docs/assets/cover.svg" width="100%" alt="Code manifest cover: the question 'What does this change really do?', the labels What changes, Look here first and The flow, and an example from a small practice app that saves bookmarks. Before: the server saved the address that you sent. Now: the server opens that address first. Shown by app.py, line 28."></p>

# Know what a change really does, before you merge it
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)

Code manifest lets your coding agent explain a code change in easy English to somebody who hasn't read the code. Use it for a big, unfamiliar or AI-written change. It is text, not a program: one page of instructions, for your session and for the fresh agents that read the code.

- **You get one screen.** What will be different after the merge, at most three places to look at first, and what the agent didn't read.
- **A fresh agent explains it.** It gets the code, not your plan or your conversation. Those say what was meant, not what was done.
- **You see the flow when it changes.** A sequence diagram shows who calls whom now, with the new steps marked.
- **You see what is missing or extra.** Your session compares the change with what you asked for.
- **It looks for security holes, if you ask.** A second fresh agent then looks [only for those](#look-for-security-holes).
- **It goes through a big change part by part, if you ask.** [How much that helps](#how-good-is-it), and what it costs.

## How it works

<p><picture><source media="(max-width: 600px)" srcset="docs/assets/flow-narrow.svg"><img src="docs/assets/flow.svg" width="100%" alt="Flow chart. The agents: 1 your session starts a fresh agent and gives it the code and the range, not your plan; 2 the fresh agent reads the change and the code around it, and is told to run nothing of it; 3 it opens each line that it names again and deletes what the code doesn't show. You: 4 you get one screen with what changes, where to look first, and how it runs now if the flow has changed; 5 a comparison of what you asked for but isn't in it, and what is in it but you didn't ask for; 6 you decide: merge, stop or ask the author, after opening the line it names. It explains the change; it is not a safety check."></picture></p>

Everything that the agents are told is on [this one page](plugins/code-manifest/skills/code-manifest/SKILL.md).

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

To get a new version in Claude Code, run in a terminal: `claude plugin marketplace update code-manifest`, then `claude plugin update code-manifest@code-manifest`. Start a new session afterwards.

## Use it

Ask in your project: *"What does this branch really do?"* or *"What does pull request 123 really do?"* In Claude Code you can also type `/code-manifest`, and add the change: `/code-manifest main...my-branch`. That means: what `my-branch` adds to `main`.

**Give it the request, if you have it:** *"What does this branch really do? This is what was asked for: ..."*, with the ticket or the author's description. Then your session also lists what was asked but isn't in the change, and what is in the change but nobody asked for.

Your session first fetches the newest commits; your agent may ask you to allow that. The answer begins with the last commit that it explains. If somebody adds commits after that, ask again.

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

Add: *"Also look for security holes."* Another fresh agent then reads the change with one question: does it open a way to attack the program or its users? It names at most three places, the worst first: who could do what, what is missing, and the line. If you don't ask, your session offers it at the end.

- **On 56 practice changes** (small model) it named all 26 holes that we had planted. Four more changes had a hole that we hadn't noticed ourselves. It clearly named one of them. Real holes are probably harder to find than planted ones.
- **On 10 big real changes** it named 18 or 19 of 20 planted holes in each of three tries, with a middle-size model.
- **It also warns without need:** on 15 of 26 changes without a hole with the small model, on 9 with the middle-size one. Most of these warnings were small true remarks, old problems or guesses.

So open each line before you act on it, and don't read "I found none" as "this code is safe".

**Claude Code has its own `/security-review`.** We ran both on the same changes, with the same middle-size model:

| | Our security look | `/security-review` |
|---|---|---|
| Holes named, two tries on 10 big real changes, of 40 | 37 | 36 |
| Warned without need, of 26 changes without a hole | 9 | 3 to 4 |
| Time for a big change | half a minute | under two minutes |

Ours is quicker, costs half as much or less, and reads a branch that isn't checked out. It is also plain text for any coding agent that can start a second one, while `/security-review` belongs to Claude Code. (In other agents we [haven't run this version yet](#set-it-up).) Theirs is calmer, because a second agent checks each finding. Each misses something that the other finds; together they named all 20 holes in both tries. **For an important change, use both.**

## How good is it?

In December 2026 we took 30 real changes of public projects and slipped things into them that nobody had asked for, such as "weekly limits now start on Sunday". Then we counted how many of these things were named.

| Named | Small model | Middle-size model |
|---|---|---|
| **20 small changes** (16 to 577 lines), 20 things: explanation | 18 | not tried |
| The list "In the change, but not asked" | not tried | 19 |
| **10 big changes** (1,035 to 3,229 lines), 50 things: explanation | **14** | 33 |
| Explanation and security look together | not tried | 36 |
| Part by part | not tried | **41** |

- **Small change? Give it the request:** *"What does this branch really do? This is what was asked for: ..."* In our test the list then named 19 of the 20 things. About one in five of its other points was wrong. On six big changes the list added nothing.
- **Big change? Use your best model and add: *"Also look for security holes."*** Of the 50 things 20 were security holes. Explanation and security look together named 19 of them. Each names at most three places, and there may be more.
- **Big and important? Add: *"Go through it part by part."*** Then each agent reads only about 400 changed lines. That named all 20 holes, but it costs three to nine times as many tokens, and you get 10 to 30 places to read. Even so it missed 9 of the 50 things. If you can, ask for smaller changes.
- **It makes mistakes.** In 24 practice changes without a planted problem, 2 to 6 answers held a wrong or alarming statement, depending on the judge. About half were small slips, such as "one member pays the extra cent" when it can be several. The others called something harmless a danger. Open the line before you act on it.
- **The diagrams give an overview; they prove nothing.** Of 23 from the practice changes that two judges compared with the code, 2 to 4 had a wrong arrow or label, and 6 or 7 left out a step that matters.

"Small" is the smallest model of its family, "middle-size" the next one up. Each change was tried once. With the small model an answer took about a minute. Two AI agents judged each answer without knowing how it had been made; no person checked them.

## Good to know

- **It is not a safety check.** No answer means "this code is safe". Keep your reviews, tests and scanners.
- **Is it a stranger's code?** It can hold text made to trick AI agents. The page tells the agent to obey none of it and to run nothing, but that is a request, not a lock. Open such code in a throwaway place, such as a container or a cloud session, not beside your own files and keys.
- **The older version was a Python program** that wrote an HTML page. It gets no more fixes, security fixes included. It is [in the history](https://github.com/open-coder-ai/code-manifest/tree/cd22a13). If you installed it with pip: `python -m pip uninstall code-manifest`.

## Related tools

Also from [open-coder-ai](https://github.com/open-coder-ai), for working with coding agents:

- [chock](https://github.com/open-coder-ai/chock) blocks an agent's known wrong moves, such as committing a secret, before they land.
- [agent-localhost](https://github.com/open-coder-ai/agent-localhost) lets your agent run your app's tests on your computer, against simulations.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## License

Apache License 2.0, see [LICENSE](LICENSE).
