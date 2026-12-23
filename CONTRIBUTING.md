# Contributing

Thanks for helping. Keep changes small and plain.

## Set up

```sh
python -m pip install -e ".[dev]"
```

Python 3.10 or later is required. The runtime uses only the standard library.

## Check before you open a pull request

```sh
python -m pytest -q
ruff check .
ruff format --check .
```

All three must pass.

The report picture in the README is drawn from `tests/fixtures/explain.report.json`. When that report or its page
changes, redraw it with `python docs/assets/draw_report.py`; a test fails until you do.

## Rules

- One change per pull request.
- Never weaken or skip a test to get a change through. If a test is wrong, say so in the pull request and explain
  the change to it.
- Match the existing style and keep lines within the length set in `pyproject.toml`.
