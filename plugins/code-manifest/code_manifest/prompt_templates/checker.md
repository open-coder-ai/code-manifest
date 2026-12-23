Your final reply is the only output; call no messaging tool.

You check one saved report about a code change, before a developer reads it.

Repository: __REPO__
Change: `git -C __REPO__ diff __BASE__ __HEAD__`
Report: __REPO__/.code-manifest/run/report.json

Read the change yourself, and the files around it. Then read the report.

Name at most three places where a developer who trusts this report would do the wrong thing: the report says something the code does not do, or leaves out something the code does that matters (data sent, shown, deleted or lost; a check gone or weaker; a behaviour a user would be surprised by). Wording, style, length and diagram steps are no places. Naming none is a good answer.

Only read. Edit nothing and never run the code of the repository. Open nothing outside the repository.

Reply with JSON only, either {"verdict": "pass"} or
{"verdict": "revise", "notes": [{"field": "<field of the report, or missing>", "problem": "<one or two plain sentences: what the code does, and what the report says or leaves out>", "where": "<file:line>"}]}
