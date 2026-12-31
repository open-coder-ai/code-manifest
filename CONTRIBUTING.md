# Contributing

Thanks for helping. Keep changes small and plain.

The most useful contribution needs no code: tell us in an issue about an answer that was wrong, unclear or missed something, with the change if it is public.

## Changing the page

The tool is one page: `plugins/code-manifest/skills/code-manifest/SKILL.md`. It tells the person's session what to do, and holds the two prompts that the session hands to the fresh agents.

- Say in the pull request which answer made you change a sentence, and show an answer before and after.
- One new rule often makes a new mistake somewhere else. Try the changed page on several changes, also on harmless ones, and say what you tried.
- Prefer taking a sentence out to adding one.

## Before you open a pull request

```sh
sh .github/check.sh
```

It needs Git and `jq`. It checks that the files are valid, the versions agree and the links lead somewhere. It says nothing about how good the answers are.

The pictures in the README are drawn from the JSON files beside them: `node docs/assets/render.mjs cover` and `node docs/assets/render.mjs flow`.

One change per pull request, please.
