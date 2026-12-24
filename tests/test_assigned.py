"""JavaScript functions that are assigned, held by an object or given to a call are found."""

import pytest

from code_manifest.defs import definitions

FOUND = {
    "app.use = function use(fn) {\n  return fn;\n};\n": ("app.use", 3),
    "res.contentType =\nres.type = function contentType(type) {\n  return type;\n};\n": ("res.type", 4),
    "a.b.send = async (x) => {\n  return x;\n};\n": ("a.b.send", 3),
    "exports.run = function () {\n  return 1;\n};\n": ("run", 3),
    "Foo.prototype.go = function () {\n  return 1;\n};\n": ("Foo.go", 3),
    "const o = {\n  send: function (x) {\n    return x;\n  },\n};\n": ("send", 4),
    "const o = {\n  send: async x => {\n    return x;\n  },\n};\n": ("send", 4),
    "const o = {\n  resolve({ a }, b = 1) {\n    return a;\n  },\n};\n": ("resolve", 4),
    "defineGetter(req, 'ip', function ip(){\n  return 1;\n});\n": ("ip", 3),
    "router.get('/', function home(req, res) {\n  res.end();\n});\n": ("home", 3),
}


@pytest.mark.parametrize("source", FOUND)
def test_a_function_given_a_name_is_found_to_its_end(source):
    functions = [(d.name, d.end) for d in definitions(source, "a.js") if d.kind == "function"]
    assert functions == [FOUND[source]]


@pytest.mark.parametrize(
    "source",
    [
        "if (a) {\n  b();\n}\n",
        "for (const x of y) {\n  b(x);\n}\n",
        "describe('x', function () {\n  b();\n});\n",
        "items.map(x => {\n  return x;\n});\n",
        "const o = {\n  'quoted': function () {\n    return 1;\n  },\n};\n",
        "with (a) {\n  b();\n}\n",
    ],
)
def test_a_statement_or_a_nameless_function_is_not_named(source):
    assert [d.name for d in definitions(source, "a.js")] == []


def test_a_template_inside_a_template_does_not_unpair_the_braces():
    source = "function f(a) {\n  return `x ${a ? `{ ${a.b}` : '}'} {`;\n}\nfunction g() {\n}\n"
    assert [(d.name, d.end) for d in definitions(source, "a.js")] == [("f", 3), ("g", 5)]
