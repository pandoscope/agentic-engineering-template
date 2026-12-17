"""The gate's modules, loaded the way the gate itself loads them.

`check_gate.py` is a package-less script: it and its `gate_*` siblings
sit in one directory and import each other by bare name, which is what
`python3 scripts/ci/check_gate.py <verb>` gives them for free. Putting
that directory on `sys.path` here reproduces it, so a test patches the
same module object the gate imported rather than a private copy.

The template copy is the one under test; the root and store copies are
pinned byte-identical to it by `test_gate_copies.py`.
"""

from __future__ import annotations

import functools
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATE_DIR = ROOT / "template" / "scripts" / "ci"

if str(GATE_DIR) not in sys.path:
    sys.path.insert(0, str(GATE_DIR))

import gate_aggregate  # noqa: E402
import gate_api  # noqa: E402
import gate_approval  # noqa: E402
import gate_leaks  # noqa: E402
import gate_merge  # noqa: E402
import gate_payload  # noqa: E402
import gate_rerun  # noqa: E402
import gate_reviews  # noqa: E402
import gate_ticket  # noqa: E402

KEYWORDS = json.loads(
    (
        ROOT
        / "template"
        / "{% if agentic_forge == 'github' %}.github{% endif %}"
        / "reference-keywords.json"
    ).read_text()
)

# The four copies the gate ships in: the template's, this repository's
# own and the two stores'. A test that takes a copy runs against each.
GATE_COPIES = {
    "template": GATE_DIR,
    "root": ROOT / "scripts" / "ci",
    "decision-memory": ROOT / "decision-memory" / "scripts" / "ci",
    "evidence-memory": ROOT / "evidence-memory" / "scripts" / "ci",
}


@functools.cache
def gate_copy(name):
    """The gate modules of the copy `name`, as {module name: module}.

    Each copy's modules import their siblings by bare name, so the copy
    is imported with its own directory first on `sys.path` and its bare
    names cleared from `sys.modules`. The template's modules are put
    back afterwards, so this file's imports keep naming the template's;
    the template's copy is those very modules. Raises KeyError for a
    name outside `GATE_COPIES`.
    """
    directory = GATE_COPIES[name]
    bare = sorted(path.stem for path in directory.glob("*.py"))
    if directory == GATE_DIR:
        return {module: sys.modules[module] for module in bare if module in sys.modules}
    saved = {module: sys.modules.pop(module, None) for module in bare}
    sys.path.insert(0, str(directory))
    try:
        importlib.import_module("gate_merge")
        importlib.import_module("gate_rerun")
        loaded = {
            module: sys.modules[module] for module in bare if module in sys.modules
        }
    finally:
        sys.path.remove(str(directory))
        for module in bare:
            sys.modules.pop(module, None)
            if saved[module] is not None:
                sys.modules[module] = saved[module]
    return loaded


__all__ = [
    "GATE_COPIES",
    "GATE_DIR",
    "KEYWORDS",
    "ROOT",
    "gate_aggregate",
    "gate_api",
    "gate_approval",
    "gate_copy",
    "gate_leaks",
    "gate_merge",
    "gate_payload",
    "gate_rerun",
    "gate_reviews",
    "gate_ticket",
]
