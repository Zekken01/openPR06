#!/usr/bin/env python3
"""Draw a mirror or portal view's material stages unclipped, as retail does.

Retail PREY clips a mirror or portal view only in its depth fill: the
alpha-notch texgen is bound in RB_STD_FillDepthBuffer, and
RB_STD_DrawShaderPasses binds nothing to that unit (the 1.4 Mac build).
openPR06 clips with an oblique near plane instead, which cuts every pass. A
particle lying on the plane was cut into hard-edged pieces: the energy cores in
the slot the Thin Thing's portal runs through in game/salvage showed as torn
shards. The material stages of such a view draw with depth clamp on both
backends, so what lies on the camera side gets the nearest depth instead of
being clipped. The depth fill stays clipped, and an opaque stage tests EQUAL
against it, so only stages retail left unclipped show there.
"""

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DRAW_COMMON = ROOT / "src" / "renderer" / "draw_common.cpp"
DRAW_ARB2 = ROOT / "src" / "renderer" / "draw_arb2.cpp"
TR_LOCAL = ROOT / "src" / "renderer" / "tr_local.h"
VK_EXEC = ROOT / "src" / "renderer" / "Vulkan" / "vk_GuiExecutor.cpp"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def function_body(source: str, signature: str) -> str:
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for pos in range(brace, len(source)):
        if source[pos] == "{":
            depth += 1
        elif source[pos] == "}":
            depth -= 1
            if depth == 0:
                return source[brace:pos + 1]
    raise AssertionError("unterminated function " + signature)


def main() -> None:
    common = DRAW_COMMON.read_text(encoding="utf-8")
    arb2 = DRAW_ARB2.read_text(encoding="utf-8")
    local = TR_LOCAL.read_text(encoding="utf-8")
    vk = VK_EXEC.read_text(encoding="utf-8")

    # OpenGL: the shader passes of an oblique view run with depth clamp, and
    # the depth fill does not.
    require("bool RB_DepthClampAvailable( void );" in local,
            "tr_local.h must declare RB_DepthClampAvailable")
    require(re.search(r"bool RB_DepthClampAvailable\( void \) \{\s*return RB_ShadowMapDepthClampAvailable\(\);", arb2),
            "RB_DepthClampAvailable must report the probed GL depth clamp")
    passes = function_body(common, "int RB_STD_DrawShaderPasses( drawSurf_t **drawSurfs, int numDrawSurfs")
    gate = passes.find("backEnd.viewDef->obliqueNearPlane")
    enable = passes.find("glEnable( GL_DEPTH_CLAMP_NV );")
    loop = passes.find("RB_STD_T_RenderShaderPasses( drawSurfs[i] );")
    disable = passes.find("glDisable( GL_DEPTH_CLAMP_NV );")
    require(gate >= 0 and "RB_DepthClampAvailable()" in passes,
            "RB_STD_DrawShaderPasses must clamp only an oblique view, when the driver can")
    require(0 <= gate < enable < loop < disable,
            "RB_STD_DrawShaderPasses must enable depth clamp before its stage walk and disable it after")
    require("return" not in passes[enable:disable],
            "RB_STD_DrawShaderPasses must not return with depth clamp left on")
    for name in ("void RB_STD_FillDepthBuffer(", "static void RB_STD_FillDepthBuffer("):
        if name in common:
            fill = function_body(common, name)
            require("GL_DEPTH_CLAMP" not in fill, "the depth fill must stay clipped by the oblique plane")

    # Vulkan: the pipeline target carries the clamp, every cache compares it,
    # and the stage walk sets it for an oblique view only.
    target = vk[vk.index("typedef struct vkPipelineTarget_s"):vk.index("} vkPipelineTarget_t;")]
    require("bool\t\t\t\tdepthClamp;" in target, "vkPipelineTarget_t must carry depthClamp")
    match = function_body(vk, "static bool VK_Exec_PipelineTargetsMatch(")
    require("a.depthClamp == b.depthClamp" in match,
            "pipelines built with depth clamp must not be reused without it")
    current = function_body(vk, "static vkPipelineTarget_t VK_Exec_CurrentPipelineTarget(")
    require("target.depthClamp = vkExec.stageDepthClamp;" in current,
            "the current pipeline target must follow the stage walk's clamp")
    create = function_body(vk, "static VkPipeline VK_Exec_CreatePipeline(")
    require("raster.depthClampEnable = ( enableDepthClamp || target.depthClamp ) ? VK_TRUE : VK_FALSE;" in create,
            "VK_Exec_CreatePipeline must clamp a target that asks for it")
    stages = function_body(vk, "static void VK_Exec_DrawAmbientStages( const viewDef_t *viewDef")
    require("viewDef->obliqueNearPlane && vkCtx.depthClampSupported" in stages,
            "VK_Exec_DrawAmbientStages must clamp only an oblique view, when the device can")
    require(stages.index("vkExec.stageDepthClamp = viewDef") < stages.index("VK_Exec_DrawAmbientStagesClamped(")
            < stages.index("vkExec.stageDepthClamp = previousClamp;"),
            "VK_Exec_DrawAmbientStages must restore the clamp after the stage walk")

    print("oblique view stage depth clamp contract: PASS")


if __name__ == "__main__":
    main()
