"""The page of a whole repository says of calls, the network, uses and packages no more than it read."""

import pytest
from bs4 import BeautifulSoup
from test_whole import answer, commit, told
from test_whole import run as run_fixture

from code_manifest.whole.calls import calls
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
    for computed in ('implementation "org.example:core:$v"', "implementation libs.core", "api project(':a')"):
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
    assert "1 place; the only addresses written in those files are this computer's own" in text
    assert "No file that was read names a package. Not read: build.gradle." in text
    assert "no other part seen" not in text
    plan = run("plan", tmp_path / "repo")[1]
    assert "lines worth a look, by kind: Uses the network: 1" in plan and "doors" not in plan


def test_the_page_of_a_python_project_says_what_it_read(tmp_path, run):
    files = {"m.py": "import requests\n\ndef f():\n    requests.post('https://api.example.invalid/x')\n"}
    text = said(page_of(run, commit(tmp_path / "repo", files), tmp_path))
    assert "It uses the network" in text and "this computer's own" not in text
    assert "no other part seen" in text and "No file names a package." in text
