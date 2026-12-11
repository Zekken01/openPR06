#!/usr/bin/env python3
"""openPR06: PREY's corona deform follows retail PREY.exe.

`deform corona` (23 retail materials: the textures/sfx/corona set, fire and
console glows, beam and weapon flares) is PREY's own deform. openPR06 had
turned each authored quad into a view-facing square sized from the quad
itself, pulled toward the eye by its own radius. Land of the Ancients B's sky
zone holds a 447-unit sun corona (func_static_10787, corona_d), so the
billboard grew large enough to cover the view from the skybox camera, and the
far cliffs and sky turned a washed-out orange-white whenever the view turned
toward it.

Retail R_CoronaDeform (1.4 Mac build, with symbols) does three things this
script checks in the source:

- it traces from the eye to the centre of the whole surface, radius 1,
  static world only, and leaves the surface undeformed when the trace is
  blocked;
- it places each quad's square 10 units from the eye, toward the quad's
  centre, with a half-size of twice the deform register, and paints its
  vertices white;
- the render world's Trace skips translucent surfaces, so the trace passes
  through glass, cloud layers and the corona's own quad.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def body(source: str, signature: str) -> str | None:
    start = source.find(signature)
    if start < 0:
        return None
    open_brace = source.find("{", start)
    depth = 0
    for i in range(open_brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[open_brace:i + 1]
    return None


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def main() -> int:
    failures: list[str] = []

    deform = strip_comments(read("src/renderer/tr_deform.cpp"))
    corona = body(deform, "static void R_CoronaDeform(")
    if corona is None:
        print("FAIL: R_CoronaDeform not found in src/renderer/tr_deform.cpp")
        return 1
    flat = squash(corona)

    trace = re.search(r"->Trace\(trace,tr\.viewDef->renderView\.vieworg,globalCenter,1\.0f,true,false\)", flat)
    if trace is None:
        failures.append("R_CoronaDeform does not trace from the eye to the surface centre (radius 1, static world only)")
    elif "if(trace.fraction<1.0f){return;}" not in flat[trace.end():]:
        failures.append("R_CoronaDeform does not leave an occluded corona undeformed")
    if "memset(&trace,0,sizeof(trace));" not in flat:
        failures.append("R_CoronaDeform reads a trace it never cleared")
    if "localCenter*=1.0f/tri->numVerts;" not in flat:
        failures.append("R_CoronaDeform does not trace to the centre of the whole surface")
    if "center=localViewer+toCenter*10.0f;" not in flat:
        failures.append("R_CoronaDeform does not place the square 10 units from the eye")
    if "constfloatsize=2.0f*surf->shaderRegisters[surf->material->GetDeformRegister(0)];" not in flat:
        failures.append("R_CoronaDeform's half-size is not twice the deform register")
    if "SetColor(0xffffffff)" not in flat:
        failures.append("R_CoronaDeform does not paint the square white")
    for old in ("Min(radius,eyeDistance)", "radius=(positions[0]-center).Length()"):
        if old in flat:
            failures.append(f"R_CoronaDeform still sizes the square from the authored quad ({old})")

    world = strip_comments(read("src/renderer/RenderWorld.cpp"))
    trace_body = body(world, "bool idRenderWorldLocal::Trace(")
    if trace_body is None:
        failures.append("idRenderWorldLocal::Trace not found in src/renderer/RenderWorld.cpp")
    elif "if(surf->shader!=NULL&&surf->shader->Coverage()==MC_TRANSLUCENT){continue;}" not in squash(trace_body):
        failures.append("idRenderWorldLocal::Trace does not skip translucent surfaces")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("ok: corona deform traces, places and sizes its squares as retail PREY.exe does")
    return 0


if __name__ == "__main__":
    sys.exit(main())
