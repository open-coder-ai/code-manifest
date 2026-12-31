# Changelog

## 1.3.0

- New: say "go through it part by part", and each fresh agent reads only about 400 changed lines. Your session offers it
  for changes of more than 1,000 lines. On ten big real changes, with a middle-size model, it named 41 of 50 slipped-in things, all 20 security
  holes among them; the explanation alone named 33 and 16. It costs three to nine times as many tokens.
- The README has the numbers of four more big changes.

## 1.2.0

- The answer now begins with the range and the last commit that it explains. Your session fetches first. If the branch
  on your computer and the one on the server differ, it takes the newer one and tells you.
- Fixed: to explain a branch that isn't checked out, it made a temporary Git worktree, which could start Git
  hooks set up for the project and was never removed. It now reads the other version straight from Git.
- It finds a branch that is only on the server, and a pull request from a fork.
- The fresh agents run on your session's model, not on a smaller one: on big changes a bigger model named twice as much.
- Your session always offers the security look at the end, if you haven't asked for it.
- Measured on 26 real changes. It names most of what was slipped into small ones, and far less in big ones. The README
  has the numbers, and says what helps.
- The README said that 1 of 24 answers held a wrong or alarming statement. A stricter check found 2 to 6.

## 1.1.0

- New: a security look. Ask "also look for security holes", and another fresh agent looks only for ways to attack.
  It named all 26 holes that we had planted, but only one of four that we hadn't noticed ourselves, and it warned
  about 15 of 26 changes without a hole.
- The session offers it when a change touches a check of sign-in, permission or payment, or takes new input from users.
- Fixed: Claude Code refused to read the page for the fresh agent, because the plugin lies outside your project,
  unless you allowed it. Without anybody there to allow it, no explanation came. All instructions are now in `SKILL.md`, and
  nothing is read outside your project. The instructions for the explanation are the same, word for word.

## 1.0.0

Code manifest is no longer a Python program. It is two short pages of instructions for your coding agent: one for
your session, one for the fresh agent that reads the code. The answer appears in the chat, with a sequence diagram
when the change alters the flow.

- Gone: the HTML report, the page of a whole repository, "check this report", the `code-manifest` command with
  `setup`, and the comparison of two folders without Git.
- 0.5.6 and older get no more fixes, security fixes included. If you installed it with pip, remove it:
  `python -m pip uninstall code-manifest`.

## 0.5.6

**What a change opens or closes**

- A call or command split over lines is read as one. A change of quotes or layout alone is neither new nor gone.
- One more place of a safety check turned off, text run as a program, a download that is run, wider rights or a
  key read is shown as new, also when the project has the same elsewhere: "new here; the same stands already in"
  and the file. A move inside the program says nothing.
- For plain use of the network, a written-out address counts when the project does not have it yet.
- A safety line that is taken out is shown as gone: a signature, checksum or permission check, and an image's
  change to a user without root rights.
- More forms are read, in Python, JavaScript, Go, Java, C#, Ruby, PHP, Rust, shell and .NET project files.
- An option or name that only looks like one of these, a printed hint, a comment at a line's end and a page of
  the documentation in a folder named `agents` are not listed.
- A file in a test folder that holds something not listed there is named in one line.
- The terminal line says what the page says when files were not scanned.
- A new version of a package taken from a path or a git address of its own is not a new package, and a .NET package
  is named as written.
- Where the box lists nothing, it says that its list knows only common forms and misses many; the terminal line says
  the same. The README and the limits say what is read, by language, and what a test measured: of 30 openly written
  dangerous changes the program had not been tuned on, it saw 15 (2026-12-25).

**What is listed**

- `changed` lists a function that only gained or lost lines as changed, not added or removed, and saving the
  report of a very large change is several times faster.
- `changed` also lists the changed Python lines that stand outside every function.
- A deleted file that was empty is named, and two unrelated empty files are no rename.

## 0.5.5

- A file whose path has brackets, such as `src/app/(tabs)/index.tsx`, is named whole in the list and the headings.
- An empty side of "How it runs" says only that none of these steps ran before, or runs after the change.
- When the note of a check changed an explanation, the front of the page shows all of it, not its first sentence.
- The README gives the install lines for a terminal and for Claude Code's message box, and says which is which.
- A dangerous line that leaves a test file for the program is now shown as new, with both places; one that goes
  from the program into the tests is shown as gone.

## 0.5.4

**What a change is counted from**

- `main..feature` is counted from where `feature` left `main`, so what `main` got since is not shown as the branch's
  work. The page says from which commit it counts. With no common commit it says so and compares the two.
- The page says when files held changes that were not committed, and why when it explains nothing.

**Renamed files**

- A renamed file is listed once. Lines that stand unchanged in it are not "New" or "Gone", a function changed in it
  is "Changed", and no entry is asked for a file whose content is the same.

**What was not read**

- `Jenkinsfile`, and scripts without an ending that start with `#!`, are now searched for what they open or close.
- For other kinds of file, such as `.tf`, `.sql` and notebooks, the page names the kind and says that only
  characters that cannot be seen were looked for. It does not say "not seen" about a file it did not search.
- `await fetch(u)` and `fetch(u).then(...)` in JavaScript and TypeScript count as a use of the network.
- A new link is said to be a link.
- `whole` in a folder that is no git repository says how to make it one.

## 0.5.3

**The page of a whole repository**

- It quotes the first full paragraph of the README at its top, as its authors' words, marked as not checked. No
  helper is given them.
- A `build.gradle` line whose version alone is computed is read for its group and name. While a manifest is not
  read, or only in part, the page says "at least", and names the file with its folder.
- For a language whose price is not measured, it tells the one case measured in Java, as one case.

**What a change opens or closes**

- The page says a change "uses the network", and says so when the line holds no address.

**Checking a report**

- Each check's command ends with a word of its own, so the checker's verdict reaches the program whole.
- A read-only checker's reply is passed on through a file in the run folder.
- The skills put the repository's path, and any path under it, in single quotes in every command.

## 0.5.2

**The page holds what the program knows and saw**

- A link on the page is made by the program from the `origin` repository, the commit, the file and the line. A web
  address in a draft is shown as words.
- What changed and no entry names stands under **Not explained**, with its file and line. A long list is written
  in part and says how many more.
- Quoted conditions that differ are never folded as "Behaviour unchanged"; the page shows before and now. A renamed
  variable counts as different.
- A sentence that judges the code is not kept for a whole repository, as for a change.
- Characters that cannot be seen, or that turn the reading direction, are written out.

**The page of a whole repository says what was read**

- A step of a way stands only where one function calls the next, or hands it on to be called.
  A way starts with a person only at something a person can start.
- Java's `File.delete()` and `deleteOnExit()` are shown with the other places that remove files.
- The page says "uses the network", and where the only address found in a file is this computer's own, it says so
  and that the file can still get others.
- "Uses" is said of parts where the imports are read, which is Python; elsewhere the page says that once.
- The plain dependency lines of `build.gradle` and `build.gradle.kts` are read. Where a file was not read, the page
  does not say that no file names a package.
- `whole plan` says in words what it saw in the files.

**Every file is read, or the page says why**

- Any file name git can hold is read, and stays on its line wherever it is shown.
- Large and unusual files are read in step with their size. Past a limit, a file's changed lines are named by
  their numbers, and the page says why.
- A change of file mode alone, such as a file that becomes runnable or a link that becomes a file, is on the page.
- "Files not looked at" counts only the files whose content was not read.

**Helpers are called with less**

- A helper is called with two lines that name it and the file holding its instructions, and replies with one fixed
  line. Only where a check's helper may only read does its answer hold the notes.
- A check's notes are kept in the program's own file and are passed on as quoted data.
- When a hook or a permission rule refuses a step, the skill stops and tells you its words.

**Once, after updating**

- A kept sentence of a whole repository now counts only when it was written on this computer. **Sentences kept by
  an earlier version are all asked for again, once**, and so is the front page. The first run says how many. By the
  price table that is about $0.21 and two minutes for 500 functions (measured on Python with the small writer).

## 0.5.1

**Updating is advised**, above all before you run Code manifest on a project from someone you do not know.

- The files the program writes stay where they belong: it replaces only its own output, inside the folder it
  is meant for, and each file is written whole before it takes the place of the old one.
- A project's own git settings have less say: on the program's git calls they start no program.
- Ranges, revisions and file names are checked more strictly. A branch whose name is refused can be given by
  its commit id.
- A report that git keeps with the project is no longer taken for one saved on your computer.
  `code-manifest show .code-manifest/run --tracked` still draws it.
- Checking a report reads the change through `code-manifest diff`.
- A Python file too large or too deep to read is named as unread, and the rest of the report stands.

## 0.5.0

**A whole repository**

- New: explain a whole repository. Ask the skill without a range, or run `code-manifest whole`.
- The page shows what the program is for, ways through it, what it touches, its parts and every function in one
  sentence with its line and its special cases, and names everything it did not explain.
- `whole write` starts one helper without tools for each batch and one for the front page; `whole page` draws
  the page; `whole front` prints the front page's prompt.
- Sentences can be wrong. Of 60 drawn by lot from two Python projects, 58 were right and 2 were wrong
  (2026-12-24, prompt version 1). Other languages are not measured.

**What a change opens or closes**

- An outside address called and a key being read are shown again. A new place input comes in stays held back.
- **New** is a thing that stands nowhere in the project before the change, **gone** one that stands nowhere
  after it.
- Measured by a second reader on changes the author had not seen; the bar is at most one line in ten wrong or
  of no use. First count, 44 changes: 28 of 59 wrong, missed. Second, 40 changes: 21 of 53 wrong, missed.
  Third, 48 changes in six projects: 1 of 2 lines wrong, too few to give a share; that line was repaired
  afterwards and not counted again.

Earlier versions have no notes here; see the pull requests.
