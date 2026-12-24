"""The writers: one fresh helper for each batch, without tools, with nothing but the batch's prompt.

The helper is the client's own command, started in an empty folder with the prompt on its standard input.
Having no tools, it can write a wrong sentence because of what it read, and can do nothing else.
The program starts it, not the client's agents: an agent limited to one folder read a file outside it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from ..gitexe import _absolute, _project
from ..links import within
from .batch import prompt, take
from .settings import CLIENT, WholeError, message


class HelperFailed(RuntimeError):
    """A helper gave no answer; this is not the function's failure."""


@dataclass
class Spent:
    """What the helpers used, as the client reported it; calls without a price are counted apart."""

    calls: int = 0
    usd: float = 0.0
    unpriced: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    models: set = field(default_factory=set)

    def add(self, reply: dict) -> None:
        """Count one reply of the client."""
        self.calls += 1
        cost = reply.get("total_cost_usd")
        if isinstance(cost, int | float):
            self.usd += cost
        else:
            self.unpriced += 1
        use = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            self.tokens_in += use.get(key) or 0
        self.tokens_out += use.get("output_tokens") or 0
        self.models |= set(reply.get("modelUsage") or ())

    def said(self) -> dict:
        """The counts as data."""
        return {
            "calls": self.calls,
            "usd": round(self.usd, 4),
            "calls_without_price": self.unpriced,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "models": sorted(self.models),
        }


def models(small: str | None, middle: str | None) -> tuple[str, str]:
    """The two model names, refused when one is missing or is not a plain name."""
    plain = re.compile(CLIENT["model_name"])
    if not (small and middle and plain.fullmatch(small) and plain.fullmatch(middle)):
        raise WholeError(message("no_models"))
    return small, middle


def find_client(repo: str) -> str | None:
    """The client's command from an absolute PATH entry outside the project; None when there is none."""
    root = _project(os.path.abspath(repo))
    names = CLIENT["windows_names"] if os.name == "nt" else [CLIENT["program"]]
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        entry = entry.strip('"') if os.name == "nt" else entry
        if not _absolute(entry):
            continue
        for name in names:
            found = os.path.join(entry, name)
            if not os.path.isfile(found) or not os.access(found, os.X_OK):
                continue
            if not any(within(found_at, root) for found_at in _both(found)):
                return found
    return None


def _both(path: str) -> tuple:
    return Path(os.path.abspath(path)), Path(os.path.realpath(path))


def ask(client: str, model: str, text: str, empty: str) -> dict:
    """One helper's reply; the answer is under "result"."""
    args = [client, *(model if a == "__MODEL__" else a for a in CLIENT["args"])]
    try:
        done = subprocess.run(
            args,
            input=text.encode("utf-8"),
            capture_output=True,
            cwd=empty,
            timeout=CLIENT["timeout_seconds"],
            check=False,
        )
        reply = json.loads(done.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError) as exc:
        raise HelperFailed(type(exc).__name__) from exc
    if not isinstance(reply, dict):
        raise HelperFailed("no JSON object")
    if done.returncode or reply.get("is_error") or not isinstance(reply.get("result"), str):
        raise HelperFailed(str(reply.get("result") or reply.get("subtype") or done.returncode)[:200])
    return reply


def records(asked: list) -> list[dict]:
    """What `take` needs to know of the functions asked, numbered as the prompt numbers them."""
    return [
        {"id": i, "key": x.key, "line": x.function.line, "end": x.function.end, "holes": x.function.holes}
        for i, x in enumerate(asked, 1)
    ]


def write(read, client: str, model: str, at_once: int, max_usd: float | None, progress) -> tuple[Spent, list]:
    """Ask for every waiting function, at most twice each; (what was used, why helpers failed).

    Each answer is kept as it comes, so a stop leaves what is written and the next start goes on. Nothing new
    is started once max_usd is spent or several helpers in a row gave no answer.
    """
    spent = Spent()
    failures: list[str] = []
    waiting = [read.waiting(b) for b in read.batches]
    waiting = [b for b in waiting if b]
    in_row = 0
    with tempfile.TemporaryDirectory() as empty:
        for round_ in (1, 2):
            again = []
            with ThreadPoolExecutor(max_workers=at_once) as pool:
                pending = {}
                queue = list(waiting)
                while queue or pending:
                    while queue and len(pending) < at_once and not _stop(spent, max_usd, in_row):
                        batch = queue.pop(0)
                        text = prompt(read.repo, batch, read.scan)
                        pending[pool.submit(ask, client, model, text, empty)] = batch
                    if not pending:
                        break
                    done = next(iter(wait(pending, return_when=FIRST_COMPLETED).done))
                    batch = pending.pop(done)
                    try:
                        reply = done.result()
                    except HelperFailed as exc:
                        failures.append(str(exc))
                        in_row += 1
                        continue
                    in_row = 0
                    spent.add(reply)
                    result = take(read.store, {"functions": records(batch)}, reply["result"])
                    missed = {row["id"] for row in result["again"]}
                    if missed:
                        again.append([x for i, x in enumerate(batch, 1) if i in missed])
                    progress(round_, len(batch), result)
            waiting = again
            if not waiting or _stop(spent, max_usd, in_row):
                break
    return spent, failures


def _stop(spent: Spent, max_usd: float | None, in_row: int) -> bool:
    return in_row >= CLIENT["give_up_after"] or (max_usd is not None and spent.usd >= max_usd)


def no_client() -> WholeError:
    """What to say where the client's command is not found."""
    return WholeError(message("no_client", program=CLIENT["program"]))
