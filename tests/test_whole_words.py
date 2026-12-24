"""The page of a whole repository says of calls, the network, uses and packages no more than it read."""

import json
import time

import pytest
from bs4 import BeautifulSoup
from test_whole import answer, commit, told
from test_whole import run as run_fixture

from code_manifest.whole.acts import acts
from code_manifest.whole.calls import calls, startable
from code_manifest.whole.needs import gradle
from code_manifest.whole.network import own_only, without_clients

run = run_fixture

JAVA = """class Job {
  void start() {
    testing = true;
    if (!testing) { log("testing()"); }  // testing() is not run here
    report(job.testing);
    %s
  }
}
"""


@pytest.fixture(autouse=True)
def own_settings(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("settings")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(folder))
    monkeypatch.setenv("APPDATA", str(folder))


def called(text, language, name="testing"):
    return calls(text, language, 1, len(text.split("\n")), name)


def test_a_word_that_is_only_mentioned_is_no_call():
    assert not called(JAVA % "", "java")


@pytest.mark.parametrize(
    "line", ["testing();", "this.<String>testing(1);", "run(Job::testing);", "if (ready) { testing (); }"]
)
def test_a_call_and_a_method_reference_are_calls(line):
    assert called(JAVA % line, "java")


@pytest.mark.parametrize(
    ("language", "text", "is_call"),
    [
        ("javascript", "function f() {\n  setTimeout(testing, 5);\n}", True),
        ("javascript", "function f() {\n  const run = { go: testing };\n}", True),
        ("javascript", "function f() {\n  testing = false;\n  report(testing);\n}", False),
        ("javascript", "function f() {\n  if (testing) { x = 1; }\n}", False),
        ("go", 'func f() {\n  http.HandleFunc("/", testing)\n}', True),
        ("python", "def f():\n    table = {'go': testing}\n", True),
        ("python", "def f(job):\n    report(job.testing)\n    testing = False\n    report(testing)\n", False),
        ("python", 'def f():\n    """testing()"""\n    if not testing:\n        pass  # testing()\n', False),
        ("python", "@testing\ndef f():\n    pass\n", True),
        ("kotlin", "fun f() {\n  testing { it }\n}", True),
        ("kotlin", "fun f() {\n  class testing { }\n}", False),
        ("shell", "f() {\n  testing --all\n}", True),
        ("shell", 'f() {\n  testing=1\n  echo "testing"\n}', False),
    ],
)
def test_calls_in_other_languages(language, text, is_call):
    assert called(text, language) is is_call


SERVER = 'var c = HttpClient.newHttpClient();\nc.send(to("http://127.0.0.1:8080/x"));\n'


def test_own_addresses_only_and_a_client_that_is_only_made():
    assert own_only(SERVER) and own_only('connect("localhost", 80)') and own_only('new Socket("::1", 1)')
    assert not own_only(SERVER + "// see https://docs.example.invalid\n")
    assert not own_only('get("http://" + host)') and not own_only("x = 1")
    assert not own_only('connect("127.0.0.1"); connect("api.example.com")')
    assert without_clients([("net-out", 1), ("net-out", 2)], SERVER) == [("net-out", 2)]
    assert without_clients([("net-out", 1)], SERVER) == [("net-out", 1)]


def test_plain_gradle_lines_are_read_and_computed_ones_are_said_to_be_unread():
    plain = """plugins { id 'java' }
dependencies {
    implementation 'org.example:core:1.2'  // the core
    testImplementation("org.example:check:2.0")
    api("org.example:face") {
        exclude group: 'x'
    }
}
"""
    needed, named, unread = gradle(plain)
    assert needed == ["org.example:core", "org.example:face"] and not unread
    assert [n for n, _ in named] == ["org.example:core", "org.example:check", "org.example:face"]
    for computed in ("implementation libs.core", "api project(':a')"):
        assert gradle(f"dependencies {{\n  {computed}\n}}\n")[2], computed
    assert gradle("dependencies { implementation 'a.b:c:1' }\n") == (["a.b:c"], [("a.b:c", 1)], False)


def page_of(run, repo, tmp_path) -> BeautifulSoup:
    found = told(run, "next", repo)
    while found["batch"] is not None:
        told(
            run, "take", repo, answer(found["prompt"], tmp_path / "answer.json", text="Does one small thing.")
        )
        found = told(run, "next", repo)
    assert run("page", repo)[0] == 0
    page = repo / ".code-manifest" / "whole" / "code-manifest-whole.html"
    return BeautifulSoup(page.read_text(encoding="utf-8"), "html.parser")


def said(soup) -> str:
    return " ".join(soup.get_text(" ").split())


def test_the_page_of_a_java_project(tmp_path, run):
    files = {
        "src/App.java": "class App {\n  void go() throws Exception {\n"
        "    var c = HttpClient.newHttpClient();\n"
        '    var r = HttpRequest.newBuilder(URI.create("http://127.0.0.1:9/a"));\n  }\n}\n',
        "build.gradle": "dependencies {\n  implementation libs.core\n}\n",
    }
    text = said(page_of(run, commit(tmp_path / "repo", files), tmp_path))
    assert "It uses the network" in text and "sends" not in text
    assert (
        "1 place; the only addresses found in those files are this computer's own; they can still get others"
        in text
    )
    assert "No file that was read names a package. Not read: build.gradle." in text
    assert "no other part seen" not in text
    plan = run("plan", tmp_path / "repo")[1]
    assert "lines worth a look, by kind: Uses the network: 1" in plan and "doors" not in plan


def test_the_page_of_a_python_project_says_what_it_read(tmp_path, run):
    files = {"m.py": "import requests\n\ndef f():\n    requests.post('https://api.example.invalid/x')\n"}
    text = said(page_of(run, commit(tmp_path / "repo", files), tmp_path))
    assert "It uses the network" in text and "this computer's own" not in text
    assert "no other part seen" in text and "No file names a package." in text


def test_a_functions_own_header_is_not_a_call():
    assert not called("public static void main(String[] a) {\n  run();\n}", "java", "main")
    assert called("public static void main(String[] a) {\n  B.main(a);\n}", "java", "main")
    assert not called("fun testing() = other()", "kotlin")


@pytest.mark.parametrize(
    ("language", "text", "name", "can"),
    [
        ("java", "public static void main(String[] a) {\n}", "main", True),
        ("java", '@GetMapping("/x")\nString page() {\n}', "page", True),
        ("python", "@cli.command()\ndef send():\n    pass\n", "send", True),
        ("python", 'def serve():\n    pass\n\nif __name__ == "__main__":\n    serve()\n', "serve", True),
        ("java", "void launch() {\n}", "launch", False),
        ("python", "def post_request():\n    pass\n", "post_request", False),
    ],
)
def test_what_a_person_can_start(language, text, name, can):
    first = next(n for n, line in enumerate(text.split("\n"), 1) if name + "(" in line)
    assert startable(text, language, first, len(text.split("\n")), name) is can


def test_a_person_starts_a_way_and_only_what_can_be_started(tmp_path, run):
    files = {"m.py": "def main():\n    send()\n\n\ndef send():\n    done()\n\n\ndef done():\n    pass\n"}
    repo = commit(tmp_path / "repo", files)
    found = told(run, "next", repo)
    told(run, "take", repo, answer(found["prompt"], tmp_path / "answer.json", text="Does one small thing."))

    def step(a, b):
        return {"from": a, "to": b, "text": "goes on"}

    way = [step("Person", "main"), step("main", "send"), step("Person", "send"), step("send", "done")]
    other = [step("Person", "done"), step("main", "send"), step("send", "done")]
    front = {
        "purpose": [{"text": "It does a small thing.", "on": ["main"]}],
        "ways": [{"title": "one", "steps": way}, {"title": "two", "steps": other}],
    }
    (tmp_path / "front.json").write_text(json.dumps(front), encoding="utf-8")
    told(run, "take", "--front", repo, tmp_path / "front.json")
    assert run("page", repo)[0] == 0
    page = (repo / ".code-manifest" / "whole" / "code-manifest-whole.html").read_text(encoding="utf-8")
    assert page.count("1 step left out") == 2 and page.count("goes on") >= 4


@pytest.mark.parametrize(
    "line",
    [
        "new File(dir, name).delete();",
        "path.toFile().delete();",
        "file.deleteOnExit();",
        "File old = root; old.delete();",
        "for (File f : root.listFiles()) { f.delete(); }",
    ],
)
def test_a_java_file_that_is_removed_is_seen(line):
    assert ("writes", 1) in acts(line, line, "java")


@pytest.mark.parametrize(
    "line", ["list.delete();", "repository.delete(order);", "Order file = get(); file.delete();"]
)
def test_a_delete_of_something_that_is_no_file_is_not(line):
    assert acts(line, line, "java") == set()


# Texts that a repository could hold to stall a run, each with the time it may take.
@pytest.mark.parametrize(
    "work",
    [
        lambda: gradle("/* " * 100_000),
        lambda: gradle("dependencies {\n  implementation 'a:b'" + " " * 100_000 + "x\n}"),
        lambda: gradle('dependencies {\n  implementation "' + '\\"' * 100_000 + "\n}"),
        lambda: called("x\n" + "if(testing)\n" * 50_000, "javascript"),
        lambda: called("void a() {\n" + "int testing(" * 50_000 + "\n}", "java"),
        lambda: called("void a() {\n" + ">" * 200_000 + " testing\n}", "java"),
        lambda: startable("@" + "a" * 200_000 + "!\nvoid f() {}", "java", 2, 2, "f"),
        lambda: own_only("://" * 100_000 + "'a." * 100_000),
        lambda: acts("new File(a " * 20_000, "new File(a " * 20_000, "java"),
    ],
    ids=[
        "comments",
        "spaces",
        "quotes",
        "brackets",
        "declarations",
        "marks",
        "annotation",
        "addresses",
        "files",
    ],
)
def test_a_text_made_to_stall_is_read_in_time(work):
    began = time.monotonic()
    work()
    assert time.monotonic() - began < 5


@pytest.mark.parametrize(
    ("language", "text", "name"),
    [
        ("java", "void stop(){ x = 1; }", "stop"),
        ("csharp", "static void main(String[] a){ run(); }", "main"),
        ("java", "void a() {\n  new R() { public void stop() { } };\n}", "stop"),
    ],
)
def test_a_declared_method_is_no_call(language, text, name):
    assert not called(text, language, name)


@pytest.mark.parametrize("line", ["stop();", "return stop();", "new Thread(x) { }; stop();", "if (stop()) {"])
def test_a_call_beside_a_declaration_is_still_a_call(line):
    assert called(f"void a() {{\n  {line}\n}}", "java", "stop")


def test_a_go_method_handed_on_is_a_call():
    assert called('func f(s *S) {\n  http.HandleFunc("/", s.stop)\n}', "go", "stop")


@pytest.mark.parametrize(
    "line",
    [
        "implementation \"org.example.thing:thing-core:${findProperty('v') ?: '4.2.1'}\"",
        'implementation("org.example.thing:thing-core:$version")',
        "implementation 'org.example.thing:thing-core:' + version",
    ],
)
def test_a_computed_version_alone_leaves_the_package_named(line):
    assert gradle(f"dependencies {{\n  {line}\n}}\n") == (
        ["org.example.thing:thing-core"],
        [("org.example.thing:thing-core", 2)],
        False,
    )


@pytest.mark.parametrize(
    "line", ['implementation "org.example:$name:1.0"', 'implementation "$group:core:1.0"']
)
def test_a_computed_group_or_name_stays_unread(line):
    assert gradle(f"dependencies {{\n  {line}\n}}\n") == ([], [], True)


def test_a_manifest_read_in_part_gives_at_least_and_is_named_with_its_folder(tmp_path, run):
    files = {
        "A.java": "class A {\n  void a() {\n  }\n}\n",
        "app/build.gradle": "dependencies {\n  implementation libs.core\n  implementation 'org.example:log:2'\n}\n",
        "lib/build.gradle": "dependencies {\n  implementation 'org.example:other:1'\n}\n",
    }
    text = said(page_of(run, commit(tmp_path / "repo", files), tmp_path))
    assert "It needs at least 2 packages" in text
    assert "Not read for the packages needed: app/build.gradle." in text


def test_a_manifest_read_whole_gives_the_number(tmp_path, run):
    files = {
        "A.java": "class A {\n  void a() {\n  }\n}\n",
        "build.gradle": "dependencies {\n  api 'a.b:c:1'\n}\n",
    }
    text = said(page_of(run, commit(tmp_path / "repo", files), tmp_path))
    assert "It needs 1 package" in text and "at least" not in text
