#!/usr/bin/env python3
"""openPR06: smoke particles stay drawn on frames between game tics.

idSmokeParticles (func_smoke and every smoke trail) builds its particles in a
render-entity callback, once per view time. PREY emptied the model at the top
of that callback and only then checked whether the view time had changed; when
it had not, it returned with the model still empty. PREY drew one frame per
game tic, so a player view always came with a new time and the empty return
never reached the screen.

openPR06 draws frames between tics (com_maxfps above 60). Each of those comes
back with the last tic's time, so the old order hid the smoke on all of them,
and the Feeding Tower mulcher's mist flickered. A logged run at the mulcher
had one build and seven empty returns per tic.

The callback now empties the model only when it rebuilds the particles, or for
a call from outside a view, which should see an empty model, and which makes
the next view rebuild. A subview (viewID 0) still rebuilds for its own eye and
makes the next player view rebuild for the player's.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "src/game/SmokeParticles.cpp"
SIGNATURE = "bool idSmokeParticles::UpdateRenderEntity("


def read(path: Path) -> str:
    return path.read_text(encoding="latin-1").replace("\r\n", "\n")


def function_body(text: str, signature: str) -> str:
    start = text.find(signature)
    if start < 0:
        raise AssertionError(f"missing function {signature!r}")
    brace = text.find("{", start)
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[brace:index + 1]
    raise AssertionError(f"unterminated function {signature!r}")


def code_only(body: str) -> str:
    """Drop // comments so commented-out code does not count."""
    return "\n".join(line.split("//", 1)[0] for line in body.splitlines())


def position(body: str, pattern: str, label: str) -> int:
    match = re.search(pattern, body)
    if not match:
        raise AssertionError(f"UpdateRenderEntity: missing {label}")
    return match.start()


def main() -> int:
    body = code_only(function_body(read(SMOKE), SIGNATURE))

    no_view = position(body, r"if\s*\(\s*!renderView\s*\)\s*\{", "the call-without-a-view branch")
    current = position(body, r"renderView->time\s*==\s*currentParticleTime", "the view-time test")
    record = position(body, r"currentParticleTime\s*=\s*trackViewTime\s*\?\s*renderView->time\s*:\s*-1\s*;",
                      "the view time recorded for the next call")
    empties = [m.start() for m in re.finditer(r"hModel->InitEmpty\(", body)]
    first_build = position(body, r"particleGen_t\s+g\s*;", "the particle build")

    if len(empties) != 2:
        raise AssertionError(f"UpdateRenderEntity: expected two InitEmpty calls, found {len(empties)}")

    # The call from outside a view empties the model and makes the next view rebuild.
    no_view_block = body[no_view:body.index("}", no_view)]
    if "InitEmpty(" not in no_view_block or not re.search(r"currentParticleTime\s*=\s*-1\s*;", no_view_block) \
            or "return false;" not in no_view_block:
        raise AssertionError("UpdateRenderEntity: a call without a view must empty the model, "
                             "reset currentParticleTime and return false")

    # Nothing empties the model before the view-time test: a view with the
    # time of the last build keeps that build.
    rebuild_empty = empties[1]
    if not (empties[0] > no_view and empties[0] < current):
        raise AssertionError("UpdateRenderEntity: the first InitEmpty must sit in the call-without-a-view branch")
    if not (current < record < rebuild_empty < first_build):
        raise AssertionError("UpdateRenderEntity: the model must be emptied only after the view-time test "
                             "passes, right before the particles are built")
    current_block = body[current:record]
    if "return false;" not in current_block or "InitEmpty(" in current_block:
        raise AssertionError("UpdateRenderEntity: a view with the current time must return false "
                             "and leave the model as it is")
    if not re.search(r"trackViewTime\s*=\s*g_forceSingleSmokeView\.GetBool\(\)\s*\|\|\s*renderView->viewID\s*!=\s*0",
                      body):
        raise AssertionError("UpdateRenderEntity: subviews (viewID 0) must still rebuild for their own eye")

    print("smoke_particles_between_tics_contract: ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"smoke_particles_between_tics_contract: FAIL: {error}")
        sys.exit(1)
