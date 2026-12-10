#!/usr/bin/env python3
"""openPR06: hashed shadow-map coverage reaches only minified alpha texels.

With r_shadowMapHashedAlpha on (the default), a perforated caster compares the
coverage (alpha - ref) / (1 - ref) with a hash threshold instead of running the
material's alpha test. That estimates what share of a sample's footprint passes
the test once the shadow map minifies the alpha map, so a fence keeps its
density in the distance. At native or magnified size one sample is one texel
and there is nothing to estimate, but the hash still applied: the Roadhouse
bar lamp's shade (models/mapobjects/roadhouse/hanglight/bar_hanglight) carries
an `alphaTest 0` stage over the dissolve ramp textures/sfx/roadhouse_ramp_fx_256,
whose alpha is an authored gradient, not a coverage fraction. Every texel
passes the material's test and the shade draws solid, yet its shadow came out
as a cone of square holes, one per two-unit stable hash cell.

Each caster now scales the threshold by the alpha map's mip level, clamped to
[0, 1]: at level 0 a fragment is kept exactly when the material's test passes
(coverage above zero), and from level 1 on the hash applies in full. Vulkan
reads the level with textureQueryLod; the GLSL 1.10 programs derive it from the
texture coordinate's derivatives and uAlphaMapSize, which the renderer sets to
the stage image's size when it has mips and to zero otherwise.

This script checks those pieces in the four caster shaders and the OpenGL
setup. vk_shader_header_pin.py checks the committed SPIR-V matches the sources.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VULKAN = [ROOT / "src/renderer/Vulkan/shaders" / name
          for name in ("shadow_caster.frag", "shadow_point_caster.frag")]
OPENGL = [ROOT / "content/basepr/pak0/glprogs" / name
          for name in ("shadow_proj_caster.fs", "shadow_point_caster.fs")]
ARB2 = ROOT / "src/renderer/draw_arb2.cpp"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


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


def require(body: str, pattern: str, label: str) -> None:
    if re.search(pattern, body) is None:
        raise AssertionError(f"missing {label}")


def check_discard(name: str, main: str, fetch: str) -> None:
    reach = main.find("AlphaHashReach(")
    if reach < 0:
        raise AssertionError(f"{name}: main never asks how far the hash reaches")
    # An early discard for the whole draw (a uniform test) may come first; the
    # cutout's own discards follow the fetch and must follow the level too.
    fetch_at = main.find(fetch)
    cutout_discard = main.find("discard;", max(fetch_at, 0))
    if not 0 <= fetch_at < reach < cutout_discard:
        raise AssertionError(f"{name}: the mip level must be read after the alpha fetch and before the cutout discards")
    require(main, r"coverage <= 0\.0 \|\| coverage <= threshold \* hashReach",
            f"{name}: the hash threshold scaled by the mip level")
    if re.search(r"coverage <= threshold\s*\)", main):
        raise AssertionError(f"{name}: an unscaled hash threshold is still compared")


def main() -> int:
    for path in VULKAN:
        text = read(path)
        reach = function_body(text, "float AlphaHashReach(vec2 texCoord)")
        require(reach, r"clamp\(textureQueryLod\(alphaMap, texCoord\)\.x, 0\.0, 1\.0\)",
                f"{path.name}: the mip level from textureQueryLod, clamped to [0, 1]")
        check_discard(path.name, function_body(text, "void main()"),
                      "texture(alphaMap, vAlphaTexCoord)")

    for path in OPENGL:
        text = read(path)
        require(text, r"uniform vec2 uAlphaMapSize;", f"{path.name}: the uAlphaMapSize uniform")
        reach = function_body(text, "float AlphaHashReach( vec2 texCoord )")
        require(reach, r"dFdx\( texCoord \) \* uAlphaMapSize", f"{path.name}: the x footprint in texels")
        require(reach, r"dFdy\( texCoord \) \* uAlphaMapSize", f"{path.name}: the y footprint in texels")
        require(reach, r"if \( footprint <= 1\.0 \) \{\s*return 0\.0;",
                f"{path.name}: no hash at native or magnified size")
        require(reach, r"clamp\( 0\.5 \* log2\( footprint \), 0\.0, 1\.0 \)",
                f"{path.name}: the mip level from the squared footprint")
        check_discard(path.name, function_body(text, "void main()"),
                      "texture2D( uAlphaMap, vAlphaTexCoord )")

    arb2 = read(ARB2)
    for program in ("g_shadowMapCasterProgram", "g_pointShadowCasterProgram"):
        require(arb2, re.escape(f'{program}.alphaMapSize = glGetUniformLocationARB( programObject, "uAlphaMapSize" );'),
                f"the uAlphaMapSize lookup for {program}")
    size = function_body(arb2, "static void RB_ShadowMapSetAlphaMapSize( const GLint location, const textureStage_t *texture )")
    require(size, r"texture->cinematic == NULL && texture->dynamic == DI_STATIC",
            "no size for a video frame or a render target")
    require(size, r"GetFilter\(\) == TF_DEFAULT && image->GetOpts\(\)\.numLevels != 1",
            "a size only for a mipmapped image")
    require(size, r"glUniform2fARB\( location, width, height \);", "the size written every stage")

    projected = function_body(arb2, "static void RB_ShadowMapDrawPerforatedCasterProgram(")
    point = function_body(arb2, "static bool RB_PointShadowMapPrepareAlphaTestStage(")
    for label, body, program in (("projected", projected, "g_shadowMapCasterProgram"),
                                 ("point", point, "g_pointShadowCasterProgram")):
        call = body.find(f"RB_ShadowMapSetAlphaMapSize( {program}.alphaMapSize, &pStage->texture );")
        bind = body.find("RB_BindVariableStageImage( &pStage->texture, regs );")
        if call < 0 or not call < bind:
            raise AssertionError(f"the {label} caster must set uAlphaMapSize for each stage before it binds the image")

    print("shadow_hashed_alpha_reach_contract: ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"shadow_hashed_alpha_reach_contract: FAIL: {error}")
        sys.exit(1)
