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

## Large reports

`code-manifest save` renders the page itself: `report.html` beside `report.json`. Above 150 rules (one per changed function or region)
`report.html` is an index (the behaviour changes, then a table of files) and each file, or each `area` the explainer set, has
its own static page, `report-<file>.html`. `code-manifest show` renders the same pages again from `report.json`. The
run folder is for the report only: a render deletes any other `report-*.html` in it.
