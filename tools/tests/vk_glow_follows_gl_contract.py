#!/usr/bin/env python3
"""Static contract: Vulkan's glow overlay follows OpenGL's retail-matched one.

OpenGL's RB_STD_GlowOverlay reduces the glow-only view to 256x256, blurs it
there with taps weighted by the square of the blur alpha and stretches it
over the view. Vulkan blurred the full-size view with taps weighted by the
alpha itself, so fires and other glowStage effects drew as sharp, milky white
copies of themselves (game/lotaa's spirit cave fire) that flickered with each
particle. Verified in windowed runs on 2026-12-08; this pins the source shape.
"""
from __future__ import annotations

import re

from async_drop_client_contract import function_body, read, require


def main() -> None:
    draw = read("src/renderer/draw_common.cpp")
    post = read("src/renderer/Vulkan/vk_PostProcess.cpp")
    shader = read("src/renderer/Vulkan/shaders/post_glow.frag")

    gl_size = re.search(r"static const int GLOW_IMAGE_SIZE = (\d+);", draw)
    vk_size = re.search(r"static const int VK_POST_GLOW_IMAGE_SIZE = (\d+);", post)
    if gl_size is None or vk_size is None or gl_size.group(1) != vk_size.group(1):
        raise AssertionError("VK_POST_GLOW_IMAGE_SIZE must equal draw_common.cpp's GLOW_IMAGE_SIZE")

    # OpenGL: glColor4f( a, a, a, a ) under SRC_ALPHA, ONE adds a*a of each tap
    blur = function_body(draw, "static void RB_GlowBlurPass")
    require(blur, "glColor4f( alpha, alpha, alpha, alpha );", "RB_GlowBlurPass")
    require(blur, "GLS_SRCBLEND_SRC_ALPHA | GLS_DSTBLEND_ONE", "RB_GlowBlurPass")
    require(shader, "sum += alpha * alpha * ( Tap( fragUV + offset ) + Tap( fragUV - offset ) );", "post_glow.frag")

    # the same halving as RB_GlowReduceImage, down to the same size
    reduce = function_body(draw, "static void RB_GlowReduceImage")
    require(reduce, "width = width > targetWidth * 2 ? ( width + 1 ) / 2 : targetWidth;", "RB_GlowReduceImage")
    finish = function_body(post, "bool VK_PostProcess_FinishGlow")
    require(finish, "reducedWidth = reducedWidth > glowWidth * 2 ? ( reducedWidth + 1 ) / 2 : glowWidth;",
            "VK_PostProcess_FinishGlow")
    require(finish, "reducedHeight = reducedHeight > glowHeight * 2 ? ( reducedHeight + 1 ) / 2 : glowHeight;",
            "VK_PostProcess_FinishGlow")
    require(finish, "const int glowWidth = idMath::ClampInt( 1, VK_POST_GLOW_IMAGE_SIZE, width );",
            "VK_PostProcess_FinishGlow")
    require(finish, "const int glowHeight = idMath::ClampInt( 1, VK_POST_GLOW_IMAGE_SIZE, height );",
            "VK_PostProcess_FinishGlow")

    # the blur steps one texel of the reduced image, not of the view
    require(finish, "block.params[ 0 ] = 1.0f / (float)glowWidth;", "VK_PostProcess_FinishGlow")
    require(finish, "block.params[ 1 ] = blurred ? 1.0f / (float)glowHeight : 0.0f;", "VK_PostProcess_FinishGlow")
    for stale in ("1.0f / (float)width;", "1.0f / (float)height : 0.0f;"):
        if stale in finish:
            raise AssertionError(f"VK_PostProcess_FinishGlow still blurs at the view's size ({stale})")

    # OpenGL's glow images are 8-bit: every read of them is clamped
    require(shader, "return clamp( texture( Source, uv ).rgb, vec3( 0.0 ), vec3( 1.0 ) );", "post_glow.frag")

    print("Vulkan glow follows OpenGL contract: OK")


if __name__ == "__main__":
    main()
