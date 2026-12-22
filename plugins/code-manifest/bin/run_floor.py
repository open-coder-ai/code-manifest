"""The file the launchers start the floor by.

`python -m code_manifest` would put the current folder, which is the project being explained, first on
sys.path. A file started by its full path puts its own folder there instead.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from code_manifest.cli import main

raise SystemExit(main())
