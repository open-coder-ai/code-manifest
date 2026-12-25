"""A very long line, as a minified file has, costs time that grows with its length and no faster."""

import time

import pytest

from code_manifest import doors
from code_manifest.guards import guards

# id: (file, what the line starts with, what is repeated)
FORMS = {
    "signature calls": ("a.js", "crypto.timingSafeEqual(a,b);", "f(a);"),
    "comparisons": ("a.js", "jwt.verify(t,k);", "x&&y>z;"),
    "a shell line": ("a.sh", "gpg --verify a;", "echo a;"),
    "a Dockerfile": ("Dockerfile", "RUN ", "chmod 777 a && "),
    "lines joined into one": ("a.sh", "gpg --verify a; \\\n", "echo a;"),
    "a fetch and many runs": ("a.go", 'http.Get(u); os.Create("x");', 'exec.Command("x");\n'),
    "calls that send": ("a.js", "", "await fetch(u);"),
    "text run as a program": ("a.js", "", "eval(a);"),
    "installs": ("a.sh", "", "npm install a; "),
}


def cost(file: str, text: str) -> float:
    best = []
    for _ in range(3):
        start = time.process_time()
        doors.hits(text, file)
        guards(text, doors.kind_of(file, text), file)
        best.append(time.process_time() - start)
    return min(best)


@pytest.mark.parametrize("name", FORMS)
def test_four_times_the_line_is_about_four_times_the_work(name):
    file, head, again = FORMS[name]
    short, long = (head + again * (size // len(again)) for size in (50_000, 200_000))
    # Four times the length: a linear reader takes about four times as long, a quadratic one about sixteen.
    assert cost(file, long) < 9 * max(cost(file, short), 0.01)


def test_a_check_far_along_a_long_line_is_still_found_once():
    text = "x = 1; " * 1000 + "crypto.timingSafeEqual(a,b);" + " y = 2;" * 1000
    assert guards(text, "code", "a.js") == [("signature", 1)]
