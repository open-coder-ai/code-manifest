#!/bin/sh
# Are the files in order? Run from the top of the repository: sh .github/check.sh   (needs git and jq)
set -u
bad=0
say() { echo "PROBLEM: $1"; bad=1; }
plugin=plugins/code-manifest
skill=$plugin/skills/code-manifest

# Every JSON file parses.
for f in $(git ls-files '*.json'); do
  jq empty "$f" 2>/dev/null || say "$f is not valid JSON"
done

# Every plugin file has the same name, version and description, and the folders it names exist.
manifests=$(git ls-files "$plugin" | grep 'plugin\.json$')
[ -n "$manifests" ] || say "no plugin file found"
for key in name version description; do
  n=$(for f in $manifests; do jq -r ".$key // \"none\"" "$f"; done | sort -u | wc -l)
  [ "$n" -eq 1 ] || say "the plugin files differ in: $key"
done
for f in $manifests; do
  for p in $(jq -r '.skills, .agents, .hooks, .commands | strings' "$f"); do
    [ -e "$plugin/$p" ] || say "$f names $p, which is not there"
  done
done
for f in $(git ls-files '*marketplace.json'); do
  for p in $(jq -r '.plugins[].source | if type == "object" then .path else . end' "$f"); do
    [ -d "$p" ] || say "$f names $p, which is not there"
  done
done

# The version has an entry in the changelog.
version=$(jq -r .version "$plugin/.claude-plugin/plugin.json")
grep -qx "## $version" CHANGELOG.md || say "CHANGELOG.md has no entry for $version"

# The skill has a name and a description, and the pages for the fresh agents are where the skill says.
[ "$(sed -n 1p "$skill/SKILL.md")" = "---" ] || say "SKILL.md has no front matter"
grep -qx "name: code-manifest" "$skill/SKILL.md" || say "SKILL.md: the name is not code-manifest"
grep -q "^description: ." "$skill/SKILL.md" || say "SKILL.md has no description"
for page in explain attack; do
  grep -q "references/$page.md" "$skill/SKILL.md" || say "SKILL.md does not name references/$page.md"
  [ -s "$skill/references/$page.md" ] || say "references/$page.md is missing or empty"
done

# Every link and picture of our own in the Markdown files leads to a file.
for f in $(git ls-files '*.md'); do
  for p in $( { grep -oE '\]\([^)# ]+' "$f" | cut -c3-; grep -oE '(src|srcset)="[^"]+' "$f" | sed 's/^[a-z]*="//'; } | grep -vE '^(https?|mailto):' | sort -u); do
    [ -e "$(dirname "$f")/$p" ] || say "$f links to $p, which is not there"
  done
done

[ "$bad" -eq 0 ] && echo "All files are in order."
exit "$bad"
