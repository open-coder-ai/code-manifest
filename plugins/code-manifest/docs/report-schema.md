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

`python -m code_manifest.render report.json report.html` writes every page.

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
| Citation | `file`, `function`, `start_line`, `end_line`, `commit` | `commit` is required. What the code does now cites the head commit; `before` cites the base commit. `save` checks the `decisions[]` and `outcomes[]` citations, not inline `cite` items in text: the commit must be the one named and the lines must exist. A `decisions[]` condition must also appear, loosely matched, in its lines; outcomes are not text-checked. For Python, `function` gives the qualified name (`Class.method`) for an exact match. For a region it can hold the region name or null. Citations must be within 30 lines of a change on their side, and only overlap counts for coverage. Shown as `file:start-end · function`; the link comes from `repo.url_template` (`{commit}`, `{file}`, `{lines}`) or an explicit `url`. Only http(s) links are rendered as links. |
| Flow | `flow` | Optional. `trigger`, `before[]`, `after[]`; a step is `from`, `to`, `text`, optional `when` and a `citation` (`before` at the base commit, `after` at the head). The page folds two pictures below **Look at this first**, or a numbered list on a narrow screen, and works out **Changes**, **Changed**, **Gone** and **New** by lining the lists up on `from` and `to`. |
| | `flow_notes` | Set by `save`: per side, the conditions the steps' words leave out and the drawn names with none listed. |
| | `flow_omitted` | Set by `save` when the flow failed its checks: the page says the diagram was left out. |
| Page | `sections[]` | In order: `functions` (the rules, grouped by file), `table` (rows of rich text, for example what the change can now reach), `text`. |
| | `run.skipped` | Optional list of objects with `file` and `reason`. The floor records excluded files when saving. They appear under **Not explained** on the main report page. |
| | `run.usage` | The explainer's `total_tokens`, `tool_uses`, `duration_ms`, `cost_usd`, written by `code-manifest usage`; absent means unmeasured. |
| | `rail[]`, `footer[]`, `page`, `run` | Folded panels of blocks (`p`, `facts`), footer lines, page title and header, the range. |

There is no verdict, no approval state and no baseline in the file.

## The page

The headline is `summary`, with `counts` under it. Below it, **Look at this first** has one entry per function, named by
its `title` with the code name under it. It repeats structured facts, each citing file and lines: a current outcome whose
`operation` is listed in `code_manifest/data/reach_operations.json` and that `before.outcomes` does not hold ("New:"), a
`before.decisions[]` condition that `decisions[]` no longer quotes, and, for a removed function, one line with its number
of conditions. Three functions show; the rest, and every function of a test file, are under "more". Entries with
`behaviour: unchanged` are left out. With no such fact there is no panel, which says nothing about the change. Each
function is a closed fold showing its status, title and code name, and the first sentence when the title is only the
function's name. The page has no script and loads nothing.

The judgement-word list is fixed (`code_manifest/data/floor.json`). Keys such as `condition`, `file`, `function` and `commit` are not scanned, so quoted code may contain those words.

## What is checked in a flow

`save` checks that each step cites the right commit, an existing file and existing lines; that a `to` function is
named in those lines (`Caller`, `Files`, `Network`, `Database` and `Process` are exempt); that for Python the lines
sit inside the `from` function; that there are at most 10 steps a side, and 5 lanes over both sides together. A step without `when` is
refused when a `decisions[]` condition cited in the same file overlaps its lines, ends on the line just above them,
or assigns a name they use, unless the condition itself calls the step's `to`. Not checked: the **order** of the
steps, missing steps, what `text` and `when` say, and, outside Python, that the lines sit inside `from`. A name in a
comment or string counts as named. A condition that no rule lists, that sits further above a step (an early return
several lines up, an `else` branch) or in another file is not noticed. The reader agent compares order, conditions
and steps with the entries, not with the code. A flow that still fails after three saves is left out, and the report
is saved without it.

### Conditions not in this picture

A check on `when` cannot require every condition, so the page also says what a picture leaves out. For each side
`save` takes the `decisions[]` (or `before.decisions[]`) of the rules that name a function drawn there. A
condition is in the picture when it calls the `to` of a step drawn on that side, or when each quoted string of 2
or more characters in it, each number of 2 or more digits, and each string its cited lines assign stand word for
word in some step's `when` or `text` on that side. A condition with no such value also needs a step with `when`
that depends on it, by the rule above. The rest are listed under the picture with file and lines, the first three
open. Drawn functions with no decisions listed for that side are named in one line: "No conditions are listed
under the name ...". Outside Python a rule is named after the function above its lines, so a function's
conditions can be listed under another name. The result is `flow_notes`, set by `save`.

The limit: this compares words, not steps. A condition counts as shown when another step on the same side states
its value, even if the step that depends on it says nothing, and a helper that is only named in a step's text is
not looked at. No rule requires `when` step by step beyond the check above.

## Large reports

`code-manifest save` renders the page itself: `report.html` beside `report.json`. Above 150 rules (one per changed function or region)
`report.html` is an index (the behaviour changes, then a table of files) and each file, or each `area` the explainer set, has
its own static page, `report-<file>.html`. `code-manifest show` renders the same pages again from `report.json`. The
run folder is for the report only: a render deletes any other `report-*.html` in it.
