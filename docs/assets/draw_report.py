"""Draw the README's report pictures, report.svg (838 px wide, GitHub's column) and report-narrow.svg (358 px, a
phone), from the demo report tests/fixtures/explain.report.json: its summary, its list of functions, and the opened
entry `refund_amount`. The report is rendered first and every word is read from that page, so tests/test_readme_picture.py
fails when the report or its page changes.

    python docs/assets/draw_report.py     (needs the dev extras: beautifulsoup4)

Real text, one unit a pixel, on whole pixels; the SVG loads nothing from outside.
"""

import html
import json
import sys
from pathlib import Path

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "explain.report.json"
ENTRY = "refund-amount"
SANS = "Arial,'Helvetica Neue',Helvetica,sans-serif"
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
INK, WHITE, LINE, PAGE, CODE, BLUE = "#0D1626", "#FFFFFF", "#DCE3EF", "#F3F6FC", "#EEF2FA", "#2B4A80"
GOLD, NOW_INK, NOW_FILL, WAS_INK = "#FFDF99", "#1E654B", "#E6F5EE", "#475777"
# the report's tags: fill and ink
TAGS = {
    "g-changed": ("#FFF1D4", "#714300"),
    "g-new": (NOW_FILL, NOW_INK),
    "g-missing": ("#FBEAEA", "#923A34"),
}
READ, LABEL, STEP = 15, 13, 22  # reading text, labels and counts, one line of reading text to the next

# Advance widths of Helvetica and Arial in thousandths of the size, for choosing where a line breaks.
_WIDTHS = {
    c: w
    for w, chars in (
        (191, "'"),
        (222, "ijl"),
        (278, " !,./:;I[\\]ft"),
        (333, "()-`r{}"),
        (355, '"'),
        (389, "*"),
        (500, "Jckszvxy"),
        (556, "#$0123456789?L_abdeghnopqu"),
        (584, "+<=>~"),
        (611, "FTZ"),
        (667, "&ABEKPSVXY"),
        (722, "CDHNRUw"),
        (778, "GOQ"),
        (833, "Mm"),
        (889, "%"),
        (944, "W"),
        (1015, "@"),
    )
    for c in chars
}


def width(text: str, size: int, bold: bool = False, mono: bool = False) -> float:
    if mono:
        return 0.61 * size * len(text)
    return sum(_WIDTHS.get(c, 600) for c in text) * size / 1000 * (1.08 if bold else 1)


def wrap(text: str, room: int, size: int, bold: bool = False, lead: float = 0) -> list[str]:
    """The text broken into lines no wider than `room`; the first line starts `lead` px in."""
    lines, used = [""], lead
    for word in text.split():
        more = (" " if lines[-1] else "") + word
        if lines[-1] and used + width(more, size, bold) > 0.95 * room:
            lines.append("")
            more, used = word, 0
        lines[-1] += more
        used += width(more, size, bold)
    return lines


def esc(text: str) -> str:
    return html.escape(text, quote=False)


def text(x, y, said, size=READ, fill=INK, bold=False, mono=False, extra="") -> str:
    weight = ' font-weight="700"' if bold else ""
    return (
        f'<text x="{x}" y="{y}" font-family="{MONO if mono else SANS}" font-size="{size}" fill="{fill}"'
        f"{weight}{extra}>{said if said.startswith('<tspan') else esc(said)}</text>"
    )


def block(x, y, said, room, size=READ, step=STEP, fill=INK, bold=False, extra="") -> tuple[str, int]:
    """Wrapped text whose first baseline is `y`; returns it and the next free baseline."""
    out = []
    for line in wrap(said, room, size, bold):
        out.append(text(x, y, line, size, fill, bold, extra=extra))
        y += step
    return "".join(out), y


def labelled(x, y, label, said, room) -> tuple[str, int]:
    """Words after a bold label on the same line, wrapped."""
    lines = wrap(said, room, READ, lead=width(label + " ", READ, bold=True))
    first = f'<tspan font-weight="700">{esc(label)}</tspan> {esc(lines[0])}'
    out = [text(x, y, first)]
    out += [text(x, y + STEP * n, line) for n, line in enumerate(lines[1:], 1)]
    return "".join(out), y + STEP * len(lines)


def rect(x, y, w, h, rx, fill, extra="") -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"{extra}/>'


def tag(x, y, said, kind) -> tuple[str, int]:
    """A status tag whose top is `y`; returns it and its width."""
    fill, ink = TAGS[kind]
    w = 2 * round(width(said, LABEL, bold=True) / 2) + 20
    middle = text(x + w // 2, y + 16, said, LABEL, ink, True, extra=' text-anchor="middle"')
    return rect(x, y, w, 22, 11, fill) + middle, w


def words(node) -> str:
    """A node's printed text, without what only a screen reader gets."""
    copy = BeautifulSoup(str(node), "html.parser")
    for hidden in copy.select(".sr"):
        hidden.decompose()
    return " ".join(copy.get_text().split())


def read(report: dict) -> dict:
    """What the picture says, read from the report's own page."""
    sys.path.insert(0, str(ROOT / "plugins" / "code-manifest"))
    from code_manifest.render import render_pages

    # The fixture names itself with its own header word; drop it, so the header reads as in a saved report.
    own = {key: value for key, value in report.get("page", {}).items() if key != "word"}
    report = {**report, "page": own}
    page = BeautifulSoup(render_pages(report)["code-manifest-report.html"], "html.parser")
    contents = []
    for item in page.select("ul.toc > li"):
        kinds = item.get("class") or []
        if "all" in kinds:
            continue
        if "fh" in kinds:
            name = words(item.h2)
            contents.append({"file": name, "count": words(item.select_one(".ameta"))})
        else:
            chip = item.select_one(".tg")
            contents.append(
                {
                    "num": words(item.select_one(".num")),
                    "title": words(item.select_one(".nt")),
                    "tag": (words(chip), chip["class"][-1]) if chip else None,
                    "open": item.a["href"] == f"#{ENTRY}",
                }
            )
    entry = page.select_one(f"section#{ENTRY}")
    chip = entry.select_one(".vh .tg")
    example = entry.select_one("p.ex")
    change = entry.select_one("ul.rows > li.r")
    cites = change.select_one(".cites")
    return {
        "mark": words(page.select_one(".mark")),
        "brand": words(page.select_one(".brand")),
        "kind": words(page.select_one(".kind")),
        "kicker": words(page.select_one(".kicker")),
        "summary": words(page.select_one("h1")),
        # lower case as the page's own style prints this line
        "counts": " · ".join(words(c) for c in page.select(".counts .count")).lower(),
        "contents": contents,
        "tag": (words(chip), chip["class"][-1]),
        "title": words(entry.select_one("h2.dt")),
        "code": words(entry.select_one("p.where code")),
        "where": words(entry.select_one("p.where"))[len(words(entry.select_one("p.where code"))) :].strip(),
        "panes": [
            (words(pane.h3), words(pane.p)) for pane in (entry.select_one(".was"), entry.select_one(".is"))
        ],
        "example": (words(example.b), words(example)[len(words(example.b)) :].strip()),
        "heading": words(entry.select_one("h3.lh")),
        "change": (words(change.select_one(".rk")), change.select_one(".rk").parent["class"][-1]),
        "sides": [
            (words(side.b), words(side)[len(words(side.b)) :].strip())
            for side in (change.select_one(".side-was"), change.select_one(".side-now"))
        ],
        "cites": [
            (words(when), words(cite))
            for when, cite in zip(cites.select(".cw"), cites.select(".cite"), strict=True)
        ],
    }


def sky(said: dict, wide: int) -> tuple[str, int]:
    """The night sky with the summary and the counts; returns it and its height."""
    narrow = wide < 600
    half, size = wide // 2, 17 if narrow else 20
    mid = ' text-anchor="middle"'
    out = [
        rect(12, 12, 32, 32, 8, "#0D1626", ' stroke="#8A7440"'),
        text(28, 33, said["mark"], 16, "#E6C374", True, extra=mid),
        text(52, 34, said["brand"], 18, WHITE, True),
        text(60 + round(width(said["brand"], 18, bold=True)), 34, said["kind"], LABEL, "#D0DCF2"),
        text(half, 70, said["kicker"], LABEL, GOLD, mono=True, extra=mid),
    ]
    summary, under = block(
        half, 100, said["summary"], wide - (32 if narrow else 110), size, size + 7, WHITE, True, mid
    )
    out += [summary, text(half, under + 2, said["counts"], READ, "#E3EBFF", extra=mid)]
    tall = under + 72
    rim = tall - 34
    head = (
        '<defs><radialGradient id="night" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" '
        f'gradientTransform="translate({half} {tall}) scale({wide * 4 // 5} {tall * 3 // 5})">'
        '<stop offset="0" stop-color="#2C4A84"/><stop offset=".66" stop-color="#101C40"/>'
        '<stop offset="1" stop-color="#020417"/></radialGradient>'
        '<radialGradient id="sun" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" '
        f'gradientTransform="translate({half} {rim}) scale({wide * 7 // 20} 40)">'
        '<stop offset=".04" stop-color="#FFF9DB"/><stop offset=".16" stop-color="#FFCD83"/>'
        '<stop offset=".4" stop-color="#B77150" stop-opacity=".4"/>'
        '<stop offset=".78" stop-color="#B77150" stop-opacity="0"/></radialGradient>'
        f'<clipPath id="sky"><rect width="{wide}" height="{tall}"/></clipPath></defs>'
    )
    ground = (
        rect(0, 0, wide, tall, 0, "url(#night)")
        + rect(0, 0, wide, tall, 0, "url(#sun)")
        + f'<ellipse cx="{half}" cy="{rim + 90}" rx="{wide * 17 // 20}" ry="90" fill="#070F29" '
        'stroke="#7AB4FF" stroke-width="2" clip-path="url(#sky)"/>'
    )
    return head + ground + "".join(out), tall


def contents(said: dict, x: int, y: int, w: int) -> tuple[str, int]:
    """The report's list of functions, with the opened one marked; returns the card and its height."""
    out, at = [], y + 8
    for item in said["contents"]:
        if "file" in item:
            out.append(text(x + 16, at + 26, item["file"], READ, INK, True, True))
            after = x + 24 + round(width(item["file"], READ, mono=True))
            out.append(text(after, at + 26, item["count"], LABEL))
            at += 36
            continue
        ink = WHITE if item["open"] else INK
        if item["open"]:
            out.append(rect(x + 8, at, w - 16, 34, 10, BLUE))
        out.append(text(x + 32, at + 22, item["num"], LABEL, ink, mono=True, extra=' text-anchor="end"'))
        out.append(text(x + 40, at + 22, item["title"], READ, ink))
        if item["tag"]:
            chip_w = tag(0, 0, *item["tag"])[1]
            out.append(tag(x + w - 14 - chip_w, at + 6, *item["tag"])[0])
        at += 34
    tall = at + 8 - y
    return rect(x, y, w, tall, 16, WHITE, f' stroke="{LINE}"') + "".join(out), tall


def opened(said: dict, x: int, y: int, w: int) -> tuple[str, int]:
    """The opened entry; returns the card and its height."""
    narrow = w < 450
    pad = 16 if narrow else 22
    left, inner = x + pad, w - 2 * pad
    out = [tag(left, y + 18, *said["tag"])[0], text(left, y + 70, said["title"], 24, INK, True)]
    after = left + round(width(said["code"], READ, mono=True)) + 6
    out += [text(left, y + 96, said["code"], READ, mono=True), text(after, y + 96, said["where"])]

    # Before and Now: side by side in the wide picture, one under the other on a phone
    top = y + 112
    was_w = inner if narrow else 196
    now_w = inner if narrow else inner - was_w - 12
    boxes, at = [], top
    for (label, body), px, pw, fill, ink in (
        (said["panes"][0], left, was_w, CODE, WAS_INK),
        (said["panes"][1], left if narrow else left + was_w + 12, now_w, NOW_FILL, NOW_INK),
    ):
        here = at if narrow else top
        lines, under = block(px + 14, here + 48, body, pw - 28)
        head = text(px + 14, here + 24, label.upper(), LABEL, ink, True, extra=' letter-spacing="1"')
        boxes.append((px, here, pw, under - STEP + 14 - here, fill, head + lines))
        at = here + boxes[-1][3] + 10
    both = max(b[3] for b in boxes)
    for px, here, pw, tall, fill, inside in boxes:
        out.append(rect(px, here, pw, tall if narrow else both, 14, fill) + inside)
    at = at if narrow else top + both + 10

    label, body = said["example"]
    example, under = labelled(left + 16, at + 20, label, body, inner - 16)
    out += [rect(left, at + 4, 3, under - at - 10, 1, BLUE), example]
    at = under + 24

    out.append(text(left, at, said["heading"], 17, INK, True))
    out.append(tag(left, at + 14, *said["change"][:1], "g-changed")[0])
    at += 56 if narrow else 30
    column = 0 if narrow else 100
    for label, body in said["sides"]:
        side, at = labelled(left + column, at, label, body, inner - column)
        out.append(side)
    at -= 8
    px = left + column
    for when, cite in said["cites"]:
        out.append(text(px, at + 17, when, LABEL))
        px += round(width(when, LABEL)) + 6
        box = round(width(cite, LABEL, mono=True)) + 14
        out.append(rect(px, at, box, 24, 6, CODE) + text(px + 7, at + 17, cite, LABEL, BLUE, mono=True))
        px += box + 18
    tall = at + 24 + 18 - y
    edge = rect(x, y + 14, 4, tall - 28, 2, BLUE)
    return rect(x, y, w, tall, 16, WHITE, f' stroke="{LINE}"') + edge + "".join(out), tall


def draw(said: dict, wide: int) -> str:
    head, under = sky(said, wide)
    top = under - 30
    if wide < 600:
        side, tall = contents(said, 8, top, wide - 16)
        main, more = opened(said, 8, top + tall + 10, wide - 16)
        height = top + tall + 10 + more + 10
    else:
        side, tall = contents(said, 12, top, 240)
        main, more = opened(said, 264, top, wide - 276)
        height = top + max(tall, more) + 14
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{wide}" height="{height}" viewBox="0 0 {wide} {height}">'
    return svg + rect(0, 0, wide, height, 0, PAGE) + head + side + main + "</svg>\n"


def pictures(report: dict) -> dict[str, str]:
    said = read(report)
    return {"report.svg": draw(said, 838), "report-narrow.svg": draw(said, 358)}


def main() -> None:
    for name, svg in pictures(json.loads(FIXTURE.read_text(encoding="utf-8"))).items():
        (HERE / name).write_text(svg, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
