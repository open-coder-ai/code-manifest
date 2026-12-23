"""A small JSON Schema checker for report_schema.json, standard library only.

It implements the keywords the schema uses: $ref to a local #/$defs pointer, type, const, enum, pattern, minLength,
minimum, required, properties, additionalProperties (false, or a schema), items, prefixItems, minItems, maxItems and
oneOf. A schema that uses any other keyword raises SchemaUnsupported, so an edit that needs more fails loudly
instead of passing unchecked. tests/test_schema_check.py compares it with jsonschema on the same reports.
"""

from __future__ import annotations

import json
import re

ANNOTATIONS = {"$schema", "$id", "$defs", "$comment", "title", "description"}
KEYWORDS = {
    "$ref",
    "type",
    "const",
    "enum",
    "pattern",
    "minLength",
    "minimum",
    "required",
    "properties",
    "additionalProperties",
    "items",
    "prefixItems",
    "minItems",
    "maxItems",
    "oneOf",
}
TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}


class SchemaUnsupported(ValueError):
    """The schema uses a keyword or form this checker does not implement."""


def schema_errors(value: object, schema: dict) -> list[tuple[str, str]]:
    """Every problem of value against schema as (path, message); the path is slash-joined, empty at the top."""
    _audit(schema)
    out: list[tuple[tuple, str]] = []
    _check(value, schema, schema, (), out)
    return [("/".join(str(p) for p in path), msg) for path, msg in out]


def _audit(node: object) -> None:
    """Refuse any schema node that uses a keyword or type this checker does not implement."""
    if not isinstance(node, dict):
        raise SchemaUnsupported(f"a schema must be an object, not {type(node).__name__}")
    extra = set(node) - KEYWORDS - ANNOTATIONS
    if extra:
        raise SchemaUnsupported("unsupported keyword(s): " + ", ".join(sorted(extra)))
    if "$ref" in node and len(set(node) - ANNOTATIONS) > 1:
        raise SchemaUnsupported("$ref with sibling keywords is not supported")
    if set(node.get("type") if isinstance(node.get("type"), list) else [node.get("type")]) - TYPES - {None}:
        raise SchemaUnsupported("unsupported type " + repr(node.get("type")))
    for group in (node.get("properties", {}), node.get("$defs", {})):
        for sub in group.values():
            _audit(sub)
    for key in ("items", "additionalProperties"):
        if isinstance(node.get(key), dict):
            _audit(node[key])
    for sub in node.get("prefixItems", []) + node.get("oneOf", []):
        _audit(sub)


def _resolve(ref: str, root: dict) -> dict:
    """The schema a local #/... pointer names."""
    if not ref.startswith("#"):
        raise SchemaUnsupported("only local references are supported: " + ref)
    node: object = root
    for part in ref[1:].lstrip("/").split("/") if ref != "#" else []:
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node  # type: ignore[return-value]


def _is_type(value: object, name: str) -> bool:
    if name == "null":
        return value is None
    if name == "boolean":
        return isinstance(value, bool)
    if name == "string":
        return isinstance(value, str)
    if isinstance(value, bool):
        return False
    if name == "integer":
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if name == "number":
        return isinstance(value, (int, float))
    if name == "array":
        return isinstance(value, list)
    return isinstance(value, dict)  # object


def _shown(value: object) -> str:
    """A value as JSON, shortened so one long value does not fill the message."""
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 80 else text[:77] + "..."


def _check(value: object, schema: dict, root: dict, path: tuple, out: list) -> None:
    """Add the problems of value under schema to out."""
    if "$ref" in schema:
        return _check(value, _resolve(schema["$ref"], root), root, path, out)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, t) for t in names):
            out.append((path, f"{_shown(value)} is not of type {', '.join(repr(t) for t in names)}"))
            return
    if "const" in schema and json.dumps(value, sort_keys=True) != json.dumps(schema["const"], sort_keys=True):
        out.append((path, f"{_shown(value)} was expected to be {_shown(schema['const'])}"))
    if "enum" in schema and not any(
        json.dumps(value, sort_keys=True) == json.dumps(v, sort_keys=True) for v in schema["enum"]
    ):
        out.append((path, f"{_shown(value)} is not one of {_shown(schema['enum'])}"))
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append((path, f"{_shown(value)} does not match {schema['pattern']!r}"))
        if "minLength" in schema and len(value) < schema["minLength"]:
            out.append((path, f"{_shown(value)} is shorter than {schema['minLength']} character(s)"))
    if _is_type(value, "number") and "minimum" in schema and value < schema["minimum"]:
        out.append((path, f"{_shown(value)} is less than the minimum of {schema['minimum']}"))
    if isinstance(value, dict):
        _check_object(value, schema, root, path, out)
    if isinstance(value, list):
        _check_array(value, schema, root, path, out)
    if "oneOf" in schema:
        _check_one_of(value, schema["oneOf"], root, path, out)


def _check_object(value: dict, schema: dict, root: dict, path: tuple, out: list) -> None:
    props = schema.get("properties", {})
    for name in schema.get("required", []):
        if name not in value:
            out.append((path, f"{name!r} is a required property"))
    for name, sub in props.items():
        if name in value:
            _check(value[name], sub, root, path + (name,), out)
    extra = schema.get("additionalProperties", True)
    for name, item in value.items():
        if name in props:
            continue
        if extra is False:
            out.append((path, f"{name!r} was unexpected"))
        elif isinstance(extra, dict):
            _check(item, extra, root, path + (name,), out)


def _check_array(value: list, schema: dict, root: dict, path: tuple, out: list) -> None:
    if "minItems" in schema and len(value) < schema["minItems"]:
        out.append((path, f"{_shown(value)} has fewer than {schema['minItems']} item(s)"))
    if "maxItems" in schema and len(value) > schema["maxItems"]:
        out.append((path, f"{_shown(value)} has more than {schema['maxItems']} item(s)"))
    fixed = schema.get("prefixItems", [])
    for i, sub in enumerate(fixed[: len(value)]):
        _check(value[i], sub, root, path + (i,), out)
    if "items" in schema:
        for i in range(len(fixed), len(value)):
            _check(value[i], schema["items"], root, path + (i,), out)


def _deref(form: dict, root: dict) -> dict:
    return _resolve(form["$ref"], root) if "$ref" in form else form


def _explain(value: object, forms: list, results: list, path: tuple, out: list) -> bool:
    """Say what is wrong with the one form the value was meant to be; False when that cannot be told."""
    if not all(isinstance(f.get("type"), str) for f in forms):
        return False
    meant = [i for i, f in enumerate(forms) if _is_type(value, f["type"])]
    if not meant:
        names = ", ".join(repr(t) for t in dict.fromkeys(f["type"] for f in forms))
        out.append((path, f"{_shown(value)} is not of type {names}"))
        return True
    if isinstance(value, dict):
        kinds = [forms[i].get("properties", {}).get("type", {}).get("const") for i in meant]
        if all(kinds) and "type" in value and value["type"] not in kinds:
            out.append((path + ("type",), f"{_shown(value['type'])} is not one of {_shown(kinds)}"))
            return True
        named = [i for i, kind in zip(meant, kinds) if kind and kind == value.get("type")]
        meant = named or [i for i in meant if set(forms[i].get("required", [])) <= set(value)] or meant
    if len(meant) != 1:
        return False
    out.extend(results[meant[0]])
    return True


def _check_one_of(value: object, forms: list, root: dict, path: tuple, out: list) -> None:
    results = []
    for form in forms:
        errs: list = []
        _check(value, form, root, path, errs)
        results.append(errs)
    passing = [errs for errs in results if not errs]
    if not passing and _explain(value, [_deref(f, root) for f in forms], results, path, out):
        return
    if len(passing) > 1:
        out.append((path, f"{_shown(value)} matches more than one allowed form"))
    elif not passing:
        closest = min(results, key=len)
        detail = closest[0][1] if closest else "no form matches"
        out.append((path, f"{_shown(value)} matches none of the allowed forms: {detail}"))
