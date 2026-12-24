"""At most twelve parts: by folder, a big folder by who imports whom, small ones joined. Same on every run."""

from __future__ import annotations

import heapq
import posixpath
from collections import Counter, defaultdict

from .scan import File
from .settings import RULES

_P = RULES["parts"]


def import_uses(files: list[File]) -> Counter:
    """How often each Python file imports each other one, as (from, to)."""
    modules: dict[str, set[str]] = defaultdict(set)
    for f in files:
        if f.name.endswith(".py"):
            bits = f.name[:-3].split("/")
            if bits[-1] == "__init__":
                bits = bits[:-1]
            for i in range(max(len(bits) - 12, 0), len(bits)):
                modules[".".join(bits[i:])].add(f.name)
    uses: Counter = Counter()
    for f in files:
        for module in f.imports:
            hit = modules.get(module)
            if hit and len(hit) == 1:
                other = next(iter(hit))
                if other != f.name:
                    uses[f.name, other] += 1
    return uses


def import_links(files: list[File]) -> Counter:
    """How often each pair of Python files imports one another."""
    links: Counter = Counter()
    for pair, n in import_uses(files).items():
        links[tuple(sorted(pair))] += n
    return links


def _by_imports(group: list[str], size: dict, links: dict, cap: float) -> list[list[str]]:
    """Join files that import one another while that says more than chance and the part stays under cap."""
    names = sorted(group)
    number = {name: i for i, name in enumerate(names)}
    weight: list[Counter] = [Counter() for _ in names]
    for a in names:
        for b, w in links.get(a, {}).items():
            if b in number:
                weight[number[a]][number[b]] = w
    degree = [sum(w.values()) for w in weight]
    m = sum(degree) / 2 or 1
    held = [size[name] for name in names]
    members = [[name] for name in names]
    version = [0] * len(names)
    heap: list = []

    def offer(i: int, j: int) -> None:
        i, j = sorted((i, j))
        if held[i] + held[j] > cap:
            return
        gain = weight[i][j] / m - degree[i] * degree[j] / (2 * m * m)
        if gain > 0:
            heapq.heappush(heap, (-gain, i, j, version[i], version[j]))

    for i, row in enumerate(weight):
        for j in row:
            if i < j:
                offer(i, j)
    while heap:
        _, i, j, vi, vj = heapq.heappop(heap)
        if version[i] != vi or version[j] != vj:
            continue
        members[i] += members[j]
        members[j] = []
        held[i] += held[j]
        degree[i] += degree[j]
        version[i] += 1
        version[j] += 1
        for k, w in weight[j].items():
            del weight[k][j]
            if k != i:
                weight[i][k] += w
                weight[k][i] += w
        weight[j] = Counter()
        for k in weight[i]:
            offer(i, k)
    return [sorted(part) for part in members if part]


def _split(files: list[str], size: dict, links: dict, cap: float) -> list[list[str]]:
    """Folders first; a folder holding too much is split by imports."""
    out: list[list[str]] = []
    pending = [(files, 0)]
    while pending:
        group, depth = pending.pop()
        if sum(size[f] for f in group) <= cap:
            out.append(group)
            continue
        heads: dict[str, list[str]] = defaultdict(list)
        for f in group:
            bits = f.split("/")
            heads[bits[depth] if len(bits) > depth + 1 else ""].append(f)
        if len(heads) > 1:
            pending += [(heads[key], depth + 1) for key in sorted(heads, reverse=True)]
        elif next(iter(heads)):
            pending.append((group, depth + 1))
        else:
            out += _by_imports(group, size, links, cap)
    return out


def parts(files: list[File]) -> list[list[str]]:
    """The names of the files of each part."""
    if not files:
        return []
    count = {f.name: len(f.functions) for f in files}
    size = {name: n + 1 for name, n in count.items()}
    links: dict[str, dict] = defaultdict(dict)
    for (a, b), w in import_links(files).items():
        links[a][b] = w
        links[b][a] = w
    most = _P["at_most"]
    cap = max(sum(size.values()) / most * 2, _P["cap_floor"])
    groups = _split(sorted(size), size, links, cap)
    floor = max(_P["smallest"], sum(count.values()) // _P["functions_per_smallest"])
    return _join(groups, count, size, links, floor)


def _join(groups: list, count: dict, size: dict, links: dict, floor: int) -> list[list[str]]:
    """Join the smallest part to the one it is most tied to, until few enough remain and none is tiny."""
    alive = dict(enumerate(groups))
    functions = {i: sum(count[f] for f in g) for i, g in alive.items()}
    weight = {i: sum(size[f] for f in g) for i, g in alive.items()}
    where = {f: i for i, g in alive.items() for f in g}
    order = [(functions[i], alive[i], i) for i in alive]
    heapq.heapify(order)
    while order:
        n, group, i = order[0]
        if alive.get(i) is not group:
            heapq.heappop(order)
            continue
        if not (len(alive) > _P["at_most"] or (len(alive) > _P["never_under"] and n < floor)):
            break
        heapq.heappop(order)
        del alive[i]
        tie: Counter = Counter()
        for f in group:
            for other, w in links.get(f, {}).items():
                if where[other] != i:
                    tie[where[other]] += w
        folder = posixpath.dirname(group[0])
        j = max(
            alive,
            key=lambda k: (tie[k], posixpath.dirname(alive[k][0]) == folder, -weight[k], -k),
        )
        alive[j] = sorted(alive[j] + group)
        functions[j] += functions.pop(i)
        weight[j] += weight.pop(i)
        for f in group:
            where[f] = j
        heapq.heappush(order, (functions[j], alive[j], j))
    return [alive[i] for i in sorted(alive)]


def label(files: list[str]) -> str:
    """A plain name for a part until a writer gives it one: its folder, else its first file."""
    folder = posixpath.commonpath([posixpath.dirname(f) for f in files])
    first = posixpath.basename(files[0])
    return f"{folder}/ ({first}, ...)" if folder and len(files) > 1 else files[0]
