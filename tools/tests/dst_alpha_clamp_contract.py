#!/usr/bin/env python3
"""openPR06: both renderers clamp destination alpha to one before a stage reads it.

PREY drew into an 8-bit back buffer, whose alpha saturates at one. openPR06
draws the main view into a float scene target: OpenGL whenever a post effect
runs, Vulkan with the HDR scene target on (`r_hdrSceneTarget 1`). A float
target does not saturate: the depth fill's one plus the additive passes drawn
over it piled the alpha up to about seven behind the alarm hologram in Feeding
Tower A. Its static stage (`models/mapobjects/alarm/alarm_holo`,
`blend gl_dst_alpha, gl_one`) is weighted by that alpha, so the faint scan
lines drew as white bars.

Before any stage whose blend reads destination alpha, each renderer now draws
the surface once more with colour writes off and an alpha of
min( 1, destination ), as the 8-bit buffer held it: OpenGL with a GL_MIN alpha
blend equation (RB_ClampDestinationAlpha), Vulkan with a pipeline whose alpha
blend op is VK_BLEND_OP_MIN (VK_Exec_ClampDestinationAlpha, GLS_ALPHA_MIN).
This script checks that each clamp exists, covers every blend factor that
reads destination alpha, and runs before the stage's own draw on every stage
path.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "renderer" / "draw_common.cpp"
VULKAN = ROOT / "src" / "renderer" / "Vulkan" / "vk_GuiExecutor.cpp"
HEADER = ROOT / "src" / "renderer" / "tr_local.h"
READS = (
    "GLS_SRCBLEND_DST_ALPHA",
    "GLS_SRCBLEND_ONE_MINUS_DST_ALPHA",
    "GLS_SRCBLEND_ALPHA_SATURATE",
    "GLS_DSTBLEND_DST_ALPHA",
    "GLS_DSTBLEND_ONE_MINUS_DST_ALPHA",
)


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
    for factor in READS:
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

    check_vulkan()
    print("dst_alpha_clamp_contract: ok")
    return 0


def check_vulkan() -> None:
    header = HEADER.read_text(encoding="utf-8").replace("\r\n", "\n")
    if re.search(r"const int GLS_ALPHA_MIN\s*=\s*0x00080000;", header) is None:
        raise AssertionError("tr_local.h does not define GLS_ALPHA_MIN")
    taken = [int(v, 16) for v in re.findall(r"const int GLS_\w+\s*=\s*(0x[0-9a-fA-F]+);", header)]
    if taken.count(0x00080000) != 1:
        raise AssertionError("GLS_ALPHA_MIN shares its bit with another GLS state bit")

    text = VULKAN.read_text(encoding="utf-8").replace("\r\n", "\n")
    create = function_body(text, "static VkPipeline VK_Exec_CreatePipeline(")
    if re.search(r"if \( blendBits & GLS_ALPHA_MIN \) \{[^}]*alphaBlendOp = VK_BLEND_OP_MIN;", create) is None:
        raise AssertionError("VK_Exec_CreatePipeline does not turn GLS_ALPHA_MIN into VK_BLEND_OP_MIN")
    getter = function_body(text, "static VkPipeline VK_GuiExecutor_GetPipeline( int stateBits, bool separateColor = false )")
    key = getter[:getter.index(";")]
    require(key, "GLS_ALPHA_MIN", "GLS_ALPHA_MIN in the stage pipeline cache key")

    reads = function_body(text, "static bool VK_Exec_StageReadsDestinationAlpha( int stateBits )")
    for factor in READS:
        require(reads, factor, "Vulkan blend factor that reads destination alpha")

    clamp = function_body(text, "static void VK_Exec_ClampDestinationAlpha(")
    require(clamp, "GLS_ALPHA_MIN | GLS_SRCBLEND_ONE | GLS_DSTBLEND_ONE | GLS_COLORMASK",
            "an alpha-only MIN pipeline for the Vulkan clamp")
    require(clamp, "globalImages->whiteImage", "a source alpha of one")
    require(clamp, "push.stageColor[ 3 ] = 1.0f", "a source alpha of one")
    require(clamp, "vkCmdDrawIndexed(", "the Vulkan clamp draw")

    stages = function_body(text, "static void VK_Exec_DrawAmbientStages(")
    calls = [m.start() for m in re.finditer(
        r"if \( VK_Exec_StageReadsDestinationAlpha\( pStage->drawStateBits \) \) \{\s*"
        r"VK_Exec_ClampDestinationAlpha\( cmd, tri, mvp,", stages)]
    if len(calls) != 2:
        raise AssertionError(f"VK_Exec_DrawAmbientStages clamps on {len(calls)} stage paths, not 2")
    program = stages.find("VK_Exec_DrawProgramStage( viewDef, drawSurf, tri, mvp,")
    if program < 0 or not calls[0] < program:
        raise AssertionError("the program stage path must clamp before VK_Exec_DrawProgramStage")
    bind = stages.find("vkCmdBindPipeline( cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline );")
    if bind < 0 or not calls[1] < bind:
        raise AssertionError("the classic stage path must clamp before it binds the stage pipeline")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"dst_alpha_clamp_contract: FAIL: {error}")
        sys.exit(1)
