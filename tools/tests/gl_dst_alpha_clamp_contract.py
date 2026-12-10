#!/usr/bin/env python3
"""openPR06: OpenGL clamps destination alpha to one before a stage reads it.

PREY drew into an 8-bit back buffer, whose alpha saturates at one. openPR06's
OpenGL renderer draws the main view into an RGBA16F scene target whenever a
post effect runs, and a float target does not saturate: the depth fill's one
plus the additive passes drawn over it piled the alpha up to about seven
behind the alarm hologram in Feeding Tower A. Its static
stage (`models/mapobjects/alarm/alarm_holo`, `blend gl_dst_alpha, gl_one`)
is weighted by that alpha, so the faint scan lines drew as white bars.

RB_STD_T_RenderShaderPasses now draws the surface once more before any stage
whose blend reads destination alpha, with colour writes off and an alpha blend
equation of GL_MIN against a source alpha of one: alpha = min( 1, alpha ), as
the 8-bit buffer held it. This script checks that the clamp exists, covers
every blend factor that reads destination alpha, restores the blend equation,
and runs before the stage's own draw for old and new stages alike.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "renderer" / "draw_common.cpp"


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


def require(body: str, token: str, label: str) -> None:
    if token not in body:
        raise AssertionError(f"missing {label}: {token!r}")


def main() -> int:
    text = SOURCE.read_text(encoding="utf-8").replace("\r\n", "\n")

    reads = function_body(text, "static bool RB_StageReadsDestinationAlpha( int stateBits )")
    for factor in (
        "GLS_SRCBLEND_DST_ALPHA",
        "GLS_SRCBLEND_ONE_MINUS_DST_ALPHA",
        "GLS_SRCBLEND_ALPHA_SATURATE",
        "GLS_DSTBLEND_DST_ALPHA",
        "GLS_DSTBLEND_ONE_MINUS_DST_ALPHA",
    ):
        require(reads, factor, "blend factor that reads destination alpha")

    clamp = function_body(text, "static void RB_ClampDestinationAlpha( const srfTriangles_t *tri, int stageStateBits )")
    require(clamp, "GLS_COLORMASK", "colour writes off during the clamp")
    require(clamp, "GLS_DEPTHMASK", "depth writes off during the clamp")
    require(clamp, "globalImages->whiteImage->Bind();", "a source alpha of one")
    require(clamp, "glColor4f( 1.0f, 1.0f, 1.0f, 1.0f );", "a source alpha of one")
    require(clamp, "glBlendEquationSeparate( GL_FUNC_ADD, GL_MIN );", "the GL_MIN alpha equation")
    draw = clamp.find("RB_DrawElementsWithCounters( tri );")
    restore = clamp.find("glBlendEquation( GL_FUNC_ADD );")
    if draw < 0 or restore < draw:
        raise AssertionError("the clamp must draw the surface, then restore GL_FUNC_ADD")

    passes = function_body(text, "void RB_STD_T_RenderShaderPasses( const drawSurf_t *surf )")
    call = re.search(
        r"if \( RB_StageReadsDestinationAlpha\( pStage->drawStateBits \) \) \{\s*"
        r"RB_ClampDestinationAlpha\( tri, pStage->drawStateBits \);\s*\}",
        passes,
    )
    if call is None:
        raise AssertionError("RB_STD_T_RenderShaderPasses does not clamp before a destination alpha stage")
    new_stage = passes.find("newShaderStage_t *newStage = pStage->newStage;")
    if new_stage < 0 or call.start() > new_stage:
        raise AssertionError("the clamp must come before both the new and the old stage paths")
    first_draw = passes.find("RB_DrawElementsWithCounters( tri );")
    if first_draw >= 0 and first_draw < call.start():
        raise AssertionError("a stage draws before the clamp")

    print("gl_dst_alpha_clamp_contract: ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"gl_dst_alpha_clamp_contract: FAIL: {error}")
        sys.exit(1)
