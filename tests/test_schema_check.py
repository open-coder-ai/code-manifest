"""The stdlib schema checker agrees with jsonschema on accept and reject, and refuses what it does not implement."""

import copy
import json
from pathlib import Path

import jsonschema
import pytest

from code_manifest.schema_check import SchemaUnsupported, schema_errors

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "code-manifest"
SCHEMA = json.loads((PLUGIN / "code_manifest" / "report_schema.json").read_text(encoding="utf-8"))
FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "explain.report.json").read_text(encoding="utf-8"))


def edited(*edits):
    """A copy of the fixture report with each edit applied in turn."""
    report = copy.deepcopy(FIXTURE)
    for edit in edits:
        edit(report)
    return report


def set_at(path, value):
    """An edit that sets the value at a path of keys and indexes, creating missing objects on the way."""

    def apply(report):
        node = report
        for key in path[:-1]:
            node = node.setdefault(key, {}) if isinstance(node, dict) else node[key]
        node[path[-1]] = value

    return apply


def delete_at(path):
    """An edit that removes the value at a path of keys and indexes."""

    def apply(report):
        node = report
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]

    return apply


EDITS = {
    "fixture as is": (),
    "verdict added": (set_at(["verdict"], {"level": "pass"}),),
    "rule status outside the enum": (set_at(["rules", 0, "status"], "approved"),),
    "behaviour outside the enum": (set_at(["rules", 0, "behaviour"], "same"),),
    "run id missing": (delete_at(["run", "id"]),),
    "usage with an unknown key": (set_at(["run", "usage", "model"], "x"),),
    "usage negative": (set_at(["run", "usage", "tool_uses"], -1),),
    "usage fractional count": (set_at(["run", "usage", "tool_uses"], 1.5),),
    "usage cost as a number": (set_at(["run", "usage", "cost_usd"], 0.25),),
    "rule id with a space": (set_at(["rules", 0, "id"], "bad id!"),),
    "rule without explanation": (delete_at(["rules", 0, "explanation"]),),
    "rule without before": (delete_at(["rules", 0, "before"]),),
    "rule with no decisions key": (delete_at(["rules", 0, "decisions"]),),
    "citation without commit": (delete_at(["rules", 0, "decisions", 0, "citation", "commit"]),),
    "citation with start_line 0": (set_at(["rules", 0, "decisions", 0, "citation", "start_line"], 0),),
    "before with an extra key": (set_at(["rules", 0, "before", "extra"], 1),),
    "count value a boolean": (set_at(["counts"], [{"label": "x", "value": True}]),),
    "count value a string": (set_at(["counts"], [{"label": "x", "value": "many"}]),),
    "project a number": (set_at(["project"], 3),),
    "schema_version an integer": (set_at(["schema_version"], 1),),
    "repo with an extra key": (set_at(["repo"], {"url_template": "x", "extra": 1}),),
    "rules not a list": (set_at(["rules"], "x"),),
    "rich text with a link": (set_at(["footer"], ["a", {"link": {"href": "h", "text": "t"}}]),),
    "rich text link without text": (set_at(["footer"], [{"link": {"href": "h"}}]),),
    "rich text with a code item": (set_at(["note"], [{"code": "x"}]),),
    "rich text with an unknown item": (set_at(["note"], [{"unknown": "x"}]),),
    "rich text with a number": (set_at(["note"], [1]),),
    "header link without text": (set_at(["page", "header_link"], {"href": "a"}),),
    "rail block with p and facts": (
        set_at(["rail"], [{"heading": "h", "blocks": [{"p": "x", "facts": []}]}]),
    ),
    "rail facts pair": (set_at(["rail"], [{"heading": "h", "blocks": [{"facts": [["a", "b"]]}]}]),),
    "rail fact with one item": (set_at(["rail"], [{"heading": "h", "blocks": [{"facts": [["a"]]}]}]),),
    "section with an unknown type": (set_at(["sections"], [{"type": "findings", "heading": "x"}]),),
    "table row with a bad cell": (
        set_at(
            ["sections"], [{"type": "table", "heading": "h", "columns": ["a"], "rows": [[{"nope": "x"}]]}]
        ),
    ),
    "table row with a good cell": (
        set_at(
            ["sections"], [{"type": "table", "heading": "h", "columns": ["a"], "rows": [[{"strong": "x"}]]}]
        ),
    ),
}


@pytest.mark.parametrize("name", sorted(EDITS))
def test_accepts_and_rejects_like_jsonschema(name):
    """Whether a report is accepted is the same for this checker and for jsonschema."""
    report = edited(*EDITS[name])
    ours = schema_errors(report, SCHEMA)
    theirs = list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(report))
    assert bool(ours) == bool(theirs), (name, ours, [e.message for e in theirs])


def test_messages_name_the_path_and_the_missing_or_extra_key():
    """An error gives where it is and what is wrong with it."""
    missing = schema_errors(edited(delete_at(["rules", 0, "explanation"])), SCHEMA)
    assert ("rules/0", "'explanation' is a required property") in missing
    extra = schema_errors(edited(set_at(["verdict"], {})), SCHEMA)
    assert ("", "'verdict' was unexpected") in extra
    value = schema_errors(edited(set_at(["rules", 0, "status"], "approved")), SCHEMA)
    assert any(p == "rules/0/status" and '"approved" is not one of' in m for p, m in value)


def test_a_keyword_it_does_not_implement_is_refused():
    """A schema that needs more than the implemented subset fails loudly, never passes."""
    with pytest.raises(SchemaUnsupported, match="not"):
        schema_errors({}, {"not": {"type": "string"}})
    with pytest.raises(SchemaUnsupported, match="local references"):
        schema_errors({}, {"$ref": "https://example.invalid/x.json"})


def test_a_property_named_like_a_keyword_is_data_not_a_keyword():
    """A property called items or type is an ordinary name, not a keyword."""
    schema = {"type": "object", "properties": {"items": {"type": "string"}, "type": {"type": "integer"}}}
    assert schema_errors({"items": "a", "type": 1}, schema) == []
    assert schema_errors({"items": 1}, schema) != []


def test_one_of_refuses_a_value_that_matches_two_forms():
    """oneOf needs exactly one form: a value that fits two is reported."""
    schema = {"oneOf": [{"type": "string"}, {"type": "string", "minLength": 1}]}
    problems = schema_errors("x", schema)
    assert problems and "more than one" in problems[0][1]
