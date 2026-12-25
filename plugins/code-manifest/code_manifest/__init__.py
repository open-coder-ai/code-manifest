import sys


def _own_path() -> None:
    """Run as a command, look for modules only in folders named in full, never in the one it was started in.

    This stands first: it runs before the package imports anything that is looked for on the path.
    """
    program = sys.argv[0] if getattr(sys, "argv", None) else ""
    name = program.replace("\\", "/").rsplit("/", 1)[-1].split(".")[0]
    if program != "-m" and name not in ("code-manifest", "code-manifest-script"):
        return
    import os  # loaded when Python starts, so it is not looked for

    try:
        here = os.path.realpath(os.getcwd())
    except OSError:
        here = None
    sys.path[:] = [p for p in sys.path if p and os.path.isabs(p) and os.path.realpath(p) != here]


_own_path()

__version__ = "0.5.6"
