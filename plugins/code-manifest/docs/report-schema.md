# report.json

`plugins/code-manifest/code_manifest/report_schema.json` is the JSON Schema (draft 2020-12) for the file the explainer writes and
`code_manifest.render` turns into one page. `kind` is `explain` and `schema_version` is `"1"`.

```python
import json
from code_manifest.render import render, render_pages

report = json.load(open("report.json"))
html = render(report)  # above 150 rules, only the index
pages = render_pages(report)  # every page, by file name
```

`code-manifest show REPO/.code-manifest/run` writes every page again from `report.json`.

The schema file ships inside the package (`importlib.resources.files("code_manifest") / "report_schema.json"`).
`code-manifest save` validates a draft against it before it writes `report.json`; the renderer itself checks only
what it must to stay safe.

## What it carries

| Part | Field | Notes |
|---|---|---|
| Summary | `summary` | One line that says what the whole change does. `note` is an optional line under it. |
| | `counts[]` | The counts (changed, added, removed) under the headline. `save` fills them from the rules. |
| Functions | `rules[]` | One object per changed Python function or region in another text file. Only `id`, `title`, `status`, `entry_point` and `explanation` are required: a rule may omit `before`, and `decisions[]` and `outcomes[]` may be missing or empty, so a rule can pass with no citation. `id` is set by `save`: a hash of the file and function of the first citation (outcomes before decisions), or of `entry_point` when there is none; a repeat gets `-2`, `-3`. |
| | `entry_point`, `title`, `area` | The function or region and its file; the file is the page group when `area` is absent. |
| | `behaviour` | Set by the explainer on a `changed` function: `changed` or `unchanged` (only types, names, formatting or comments differ). The page folds `unchanged` entries into one line per file, behaviour changes first. A rule without it is shown in full. |
| | `status` | `changed` (its lines changed), `new` (an added function) or `missing` (a removed one). `status_label` overrides the printed word, for example `Added` or `Removed`. |
| | `explanation`, `example` | `{label, text}`: what the function does now, and a worked example with concrete values. |
| | `decisions[]` | The conditions on the path now, quoted from the code, in order: `mode`, `condition`, `effect`, `citation`. |
| | `outcomes[]` | What the function now returns, changes, sends or writes: `operation`, `target`, `citation`. |
| | `before` | What it did before: `explanation`, `decisions[]`, `outcomes[]`, with citations at the base commit. |
| Citation | `file`, `function`, `start_line`, `end_line`, `commit` | `commit` is required. What the code does now cites the head commit; `before` cites the base commit. `save` checks the `decisions[]` and `outcomes[]` citations, not inline `cite` items in text: the commit must be the one named and the lines must exist. A `decisions[]` condition must also appear, loosely matched, in its lines; outcomes are not text-checked. For Python, `function` gives the qualified name (`Class.method`) for an exact match. For a region it can hold the region name or null. Citations must be within 30 lines of a change on their side, and only overlap counts for coverage. The page draws `name:start-end`; the folders, and the function when it is the entry's own, are in the text but not drawn, so a screen reader, a copy and a print of the DOM text keep them. The link comes from `repo.url_template` (`{commit}`, `{file}`, `{lines}`), which `save` makes itself from the `origin` remote when the draft asks for links. No address in a draft reaches the page: `url` is dropped, a `link` item is shown as its words, and `page.header_link` stays only as a pull request of `origin`. A record set by `save`, `unnamed`, lists what changed that no entry names; the page shows it under **Not explained**. |
| Flow | `flow` | Optional. `trigger`, `before[]`, `after[]`; a step is `from`, `to`, `text`, optional `when` and a `citation` (`before` at the base commit, `after` at the head). The **How it runs** view lists the two sides' steps next to each other, with the two pictures in a fold under them (not shown on a narrow screen), and works out **Changes**, **Changed**, **Gone** and **New** by lining the lists up on `from` and `to` (see below for **Now runs** and **No longer runs**). |
| | `flow_notes` | Set by `save`: per side, the conditions the steps' words leave out, `marks`, each step's mark when the cited code gives other marks than the words, and `unchanged`, the numbers of the **New** or **Gone** steps whose lines the diff does not touch. |
| | `flow_omitted` | Set by `save` when the flow failed its checks: the page says the diagram was left out. |
| | `doors` | Set by `save` from the diff, never by the model: what the change opens or closes, each with `door`, `move` (`new` or `gone`) and a citation. A draft's own is dropped. |
| Page | `sections[]` | In order: `functions` (the rules, grouped by file), `table` (rows of rich text, for example what the change can now reach), `text`. |
| | `run.counted`, `run.renamed`, `run.uncommitted`, `run.none_explained` | Set by `save`: from which commit the change is counted when the base named has moved on; the renamed files with whether their content changed; how many files held uncommitted changes; and why there is no entry. The page says each. |
| | `run.skipped` | Optional list of objects with `file`, `reason` and, when the file's content was read, `kind` (`mode`: only its mode or link state is said here; `unlisted`: its functions are not listed). The floor records these when saving. They appear under **Not explained** on the main report page; the box of what a change opens or closes counts as not looked at only the files of rows without a `kind`. |
| | `run.usage` | The explainer's `total_tokens`, `tool_uses`, `duration_ms`, `cost_usd`, written by `code-manifest usage`, each call added to the last, with `turns`; the sum is kept in the run folder (`usage.json`), so a later `save` keeps it; absent means unmeasured. |
| | `run.version` | Set by `save`: the version of Code manifest that saved the report; a draft's value is dropped. The foot of every page names it. |
| | `run.folders` | Set by `save` for two compared folders: the shown names (`before`, `after`), the files `read` and what was `left_out`. `run.base` and `run.head` are then ids of the comparison's own store, not revisions of yours; `run.id` shows the names, and no citation has a link. |
| | `run.copied` | Set by `save`: `same` of `of` distinct long texts that an earlier report of this change also holds. A footer line says so, outside every fold, so it shows with **Start here** and every other view. |
| | `rail[]`, `footer[]`, `page`, `run` | Folded panels of blocks (`p`, `facts`) on **Start here**, footer lines, page title and header, the range. |

There is no verdict, no approval state and no baseline in the file.

## The page

The headline is `summary`, with `counts` under it. Below it a panel on the left lists the views in reading order, and
the right side shows one of them, the one the address names (CSS `:target`; the page has no script and loads nothing):

- **Start here**, shown when nothing is chosen: **Look at this first**, the files that are not explained, the note, the
  text sections (open), the table sections and `rail[]` panels (folded).
- **How it runs**, only with a `flow`.
- One view per entry, source files first and test files last: status, title, function and file; **Before** and **Now**
  side by side; the example; then what the listed lines show as different.

Each view ends with **Back** and **Next**. The last link, **Show everything on one page**, shows all views, which also
serves find-in-page; print shows all of them, without the panel. A browser without `:has()` shows every view in order.
Below 860 px the panel is a closed fold that names the current view. The link of the open view is marked with CSS that
holds numbers only, never text from the report; its ", current" for a screen reader is CSS content, so it depends on the
reader and browser passing that on. Following a link moves focus to the view, which its heading names. Entries with
`behaviour: unchanged` are folded in the panel under one line per file; the open one is also listed under that line.

**Look at this first** has one entry per entry that is not `behaviour: unchanged`, named by its `title` with the code
name under it, so there is no panel only when all are unchanged. Three show, a document's only when no code changed; the rest are under "more", which
lists seven and then says how many more there are. A removed piece of code that is not a function says its own
"Before" sentence. Test files'
entries stand only when no other file has a change. The order is data (`code_manifest/data/front.json`): code before
documents, then by the entry's first kind of line: a removed check or function (**Gone**, "This line is no longer
in the file:"); a condition written again ("This check changed:"); a new, changed or gone operation listed in
`data/reach_operations.json`; a condition no `before.decisions[]` of the report holds; another listed difference; and
last, an entry with none, which says the first sentence of its `explanation`. Within a kind, the entry that shares more words with
`summary` comes first. An entry shows each line of the first four kinds; with none, one other line. The words are the floor's and the explainer's; the order is no verdict.
Where the front says a first sentence of an `explanation`, it says all of it when the note of a check had it rewritten: the page is drawn from `check-notes.json` and `report.before-check.json` in the run folder, and no field of the report holds it.

In an entry, code works out the differences from the listed lines. A condition is matched by
its quoted text and `mode`, an outcome by `operation` and `target`, one for one, so a repeat is counted. One gone and one
new outcome of the same operation, two of one operation whose targets share half their words, or one quoted condition with another mode, make a **Changed** row with "Was" and
"Now"; so do a gone and a new condition that read as one rewritten (`code_manifest/pairing.py`). `save` also looks in
the other version of the file: a line left unpaired whose words stand there is **Still there** or **Already there before**, not
Gone or New, unless a name on the line is given another value above it in the same function. A test written into a
one-line choice is the same test, one row. Code that one definition holds less often and another more often is **Moved**,
and every such place is named; it is not said to come from anywhere when more places gained it than lost it. A step of a
flow has moved only with the same cited code, gone from where it was. It compares words, not meaning,
and skips only lines that open as a comment. A report of more than 40 entries folds those for tests, fixtures and
version numbers under one line per file. The matched ones are folded as "N listed the same before and now"; when a matched condition's `effect` is worded
differently, the fold says so and shows both sentences. When `before` lists no condition or outcome at all, the current
lines are shown without comparing. A `mode` is printed in plain words (`code_manifest/data/mode_words.json`); a test
file's **Check** row leaves out the words for `closed`. A leading "Before," is dropped from the before text.

In every prose field, a closed pair of backticks on one line shows as code (an odd one stays as it is), and a
citation inside a text is kept a space apart from the words beside it. `report.json` is not changed by either.

The judgement-word list is fixed (`code_manifest/data/floor.json`). Keys such as `condition`, `file`, `function` and `commit` are not scanned, so quoted code may contain those words.

## What is checked in a flow

`save` checks that each step cites the right commit, an existing file and existing lines; that a `to` function is
named in those lines (`Caller`, `Files`, `Network`, `Database` and `Process` are exempt); that for Python the lines
sit inside the `from` function; that there are at most 10 steps a side, and 5 lanes over both sides together; that
no side lists the same step twice (same `from`, `to`, `text`, `when` and lines) unless a step between goes into its
`from` or is taken by a function that calls it, so that it may have run again. A step without `when` is
refused when a `decisions[]` condition cited in the same file overlaps its lines, ends on the line just above them,
or assigns a name they use, unless the condition itself calls the step's `to`, sits in another function, or covers
only a later part of the step. Not checked: the **order** of the
steps (only hinted, see below), missing steps, what `text` and `when` say, and, outside Python, that the lines sit inside `from`. A name in a
comment or string counts as named. A condition that no rule lists, that sits further above a step (an early return
several lines up, an `else` branch) or in another file is not noticed. A flow that still fails after three saves is
left out, and the report is saved without it. A leading "when" in `when` is dropped by `save` and by the page, which write that word themselves.

Two hints are printed and never cost a try: steps of one `from` whose lines go backwards in the same file with no
sign between them that it ran again (a loop can be right that way), and a `when` that holds code (a backticked `if ...`, or a
bare one with code's punctuation).

### What New, Gone, Now runs and No longer runs claim

The marks come from lining the two lists up, so they say what the lists hold. **New** and **Gone** then need one
line of the diff in the step's cited lines, on that side. A comment or indent edit counts: the decision uses the
hunks `save` already reads, and telling those apart needs each language's rules. So **New** says the step is only
in the after list and at least one cited line was added or rewritten; it does not say the call itself was. Every
line counts as changed in a file the diff leaves out, and when the other commit has no such file or function
(a name, outside Python).

With no such line, the page prints **Now runs** or **No longer runs** and says under the list that the lines are
still there. It claims only that: the lines exist on both sides and one list lacks the step. It does not prove the
step did not run before, or does not run now; a list can simply be incomplete. `save` warns about such a step and
asks for another try, up to the same three, without ever dropping the diagram for it. It does not warn when the
step's `from` is in the picture on that side only, since the step that calls it is then the news.

### Conditions not shown in these steps

A check on `when` cannot require every condition, so the page also says what a picture leaves out. For each side
`save` takes the `decisions[]` (or `before.decisions[]`) of the rules that name a function drawn there. A
condition is in the picture when it calls the `to` of a step drawn on that side, or when each quoted string of 2
or more characters in it, each number of 2 or more digits, and each string its cited lines assign stand word for
word in some step's `when` or `text` on that side. A condition with no such value also needs a step with `when`
that depends on it, by the rule above. The rest are listed under the picture with file and lines, the first three
open. The result is `flow_notes`, set by `save`.

The limit: this compares words, not steps. A condition counts as shown when another step on the same side states
its value, even if the step that depends on it says nothing, and a helper that is only named in a step's text is
not looked at. No rule requires `when` step by step beyond the check above.

## Large reports

`code-manifest save` renders the page itself: `code-manifest-report.html` beside `report.json`. Above 150 rules (one per
changed function or region) it is an index (the behaviour changes, then a table of files) and each file, or each `area` the
explainer set, has its own static page, `code-manifest-report-<file>.html`. `code-manifest show` renders the same pages again
from `report.json`. The run folder is for the report only: a render deletes any other `code-manifest-report-*.html` in it.
