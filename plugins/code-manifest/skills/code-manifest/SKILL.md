---
name: code-manifest
description: Explain in easy English what a code change really does, for a person who hasn't read the code. Use when somebody asks what a branch, pull request or commit does, or before merging a big, unfamiliar or AI-written change.
---

# Explain a code change

This skill explains a change; it doesn't approve it.

1. **Find the range.** A branch or pull request: `<main branch>...<branch>`; one commit: `<commit>^..<commit>`; nothing named: `<main branch>...HEAD`. Run `git diff --stat <range>`. If it fails or is empty, say so and stop. If there are uncommitted changes, say that they are not included. If the range doesn't end at `HEAD`, make a temporary `git worktree` at its end and use that as the folder.
2. **Start one fresh agent** without this conversation, and wait for its answer. This is its whole prompt, with full paths: "Read `<this skill's folder>/references/explain.md` and follow it. Repository: `<folder>`. Range: `<range>`." Put nothing about the change into the call's name: that says what was meant, not what was done. If you can't start one, say so and stop; don't write the explanation yourself.
3. **Copy its whole answer into your reply,** word for word, diagram included.
4. **If this conversation says what the person asked for, compare.** Look into the diff for this, not only into the answer. Add two short lists: "Asked, but not in the change" and "In the change, but not asked". Write "nothing" in an empty one.
5. **Security look, only if asked,** for example with "also look for security holes". Start another fresh agent as in step 2, with `references/attack.md` in place of `explain.md`. Copy its whole answer last, unmerged, under the heading "Security look", and add: "This can warn about harmless changes and miss real dangers. Open each line before you act." Not asked? End with "Shall I also look for security holes?", but only if a named place changes a check of sign-in, permission or payment, or takes new input from users.
