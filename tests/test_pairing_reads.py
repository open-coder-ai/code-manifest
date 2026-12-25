"""A large change asks where code stands thousands of times: a file's lines are walked once."""

from code_manifest.pairing import code_lines, places


class Counted(list):
    """A line of tokens that says how often it was walked."""

    walked = 0

    def __iter__(self):
        Counted.walked += 1
        return super().__iter__()


def test_the_lines_of_a_file_are_walked_once_however_often_they_are_searched():
    lines = code_lines("total = add(price, tax)\nsend(total)\ntotal = add(price, tax)\n")
    for n, line in enumerate(lines):
        lines[n] = Counted(line)
    Counted.walked = 0
    for _ in range(50):
        assert places(lines, ["total", "=", "add"]) == [1, 3]
        assert places(lines, ["send", "(", "total"]) == [2]
        assert places(lines, ["tax", ")", "send"]) == [1], "code broken over two lines is still found"
        assert places(lines, ["gone"]) == []
    assert Counted.walked <= len(lines)
