#!/usr/bin/env python3
"""Static contract: Vulkan's glow overlay follows OpenGL's retail-matched one.

OpenGL's RB_STD_GlowOverlay reduces the glow-only view to 256x256, blurs it
there with taps weighted by the square of the blur alpha and stretches it
over the view. Vulkan blurred the full-size view with taps weighted by the
alpha itself, so fires and other glowStage effects drew as sharp, milky white
copies of themselves (game/lotaa's spirit cave fire) that flickered with each
particle. Verified in windowed runs on 2026-12-08; this pins the source shape.

OpenGL's glow view also draws the view's skybox subview's glow stages first,
as retail's full re-render does (RB_STD_DrawGlowView). Vulkan drew only the
view's own surfaces, so a sky seen through skybox portals (game/lotab) lacked
its glow. Verified in windowed runs on 2026-12-10.

Retail renders every view's glow into one image before it draws any view,
subviews first, and a view's depth fill keeps the colour behind its subview
surfaces (R_RenderView, RB_ExecuteBackEndCommands and RB_T_FillDepthBuffer in
the 1.4 Mac build). So the glow of a direct portal or mirror view shows
through the surface that shows it. Both back ends drew only the sky's: the
lights and the hologram seen through the Thin Thing's portal in game/salvage
had no bloom. The frontend now records each view's direct subviews, and both
glow views walk the sky, then those, deepest first.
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

    # the subviews' glow stages, each under its own fill, then the view's own
    executor = read("src/renderer/Vulkan/vk_GuiExecutor.cpp")
    subview = read("src/renderer/tr_subview.cpp")
    require(subview, "tr.viewDef->numDirectSubviews = 0;", "R_GenerateSubViews")
    require(subview, "tr.viewDef->directSubviews[ tr.viewDef->numDirectSubviews++ ] = parms;",
            "R_GenerateSurfaceSubview")

    gl_view = function_body(draw, "static void RB_STD_DrawGlowView")
    require(gl_view, "if ( RB_GlowSubviewsHaveGlowStages( sourceView, 0 ) ) {", "RB_STD_DrawGlowView")
    require(gl_view, "RB_GlowDrawSubviews( sourceView, glowView, glowView->scissor, 0 );", "RB_STD_DrawGlowView")
    require(gl_view, "RB_STD_FillDepthBuffer( drawSurfs, numDrawSurfs );", "RB_STD_DrawGlowView")
    if gl_view.index("RB_GlowDrawSubviews(") > gl_view.index("RB_STD_FillDepthBuffer( drawSurfs, numDrawSurfs );"):
        raise AssertionError("RB_STD_DrawGlowView must draw the subviews' glow before the view's own fill")

    sky_test = "sky == NULL || sky->superView != viewDef || sky->drawSurfs == NULL || sky->numDrawSurfs <= 0"
    direct_test = "sub == NULL || sub->superView != viewDef || sub->drawSurfs == NULL || sub->numDrawSurfs <= 0"
    for prefix, src in (("RB_Glow", draw), ("VK_Exec_Glow", executor)):
        require(function_body(src, "static const viewDef_t *%sSkyboxSubview" % prefix), sky_test,
                prefix + "SkyboxSubview")
        direct = function_body(src, "static const viewDef_t *%sDirectSubview" % prefix)
        require(direct, direct_test, prefix + "DirectSubview")
        require(direct, "!sub->viewport.Equals( viewDef->viewport )", prefix + "DirectSubview")
        child = function_body(src, "static const viewDef_t *%sChildView" % prefix)
        require(child, "return child == 0 ? %sSkyboxSubview( viewDef ) : %sDirectSubview( viewDef, child - 1 );"
                % (prefix, prefix), prefix + "ChildView")

    gl_walk = function_body(draw, "static void RB_GlowDrawSubviews")
    for token in (
        "subScissor.Intersect( scissor );",
        "RB_GlowDrawSubviews( sub, glowView, subScissor, depth + 1 );",
        "subGlowView.isGlowView = true;",
        "subGlowView.viewport = glowView->viewport;",
        "RB_STD_FillDepthBuffer( (drawSurf_t **)sub->drawSurfs, sub->numDrawSurfs );",
        "RB_STD_DrawShaderPasses( (drawSurf_t **)sub->drawSurfs, sub->numDrawSurfs );",
    ):
        require(gl_walk, token, "RB_GlowDrawSubviews")
    if gl_walk.index("RB_GlowDrawSubviews( sub,") > gl_walk.index("RB_STD_FillDepthBuffer("):
        raise AssertionError("RB_GlowDrawSubviews must draw a subview's own subviews first")

    vk_walk = function_body(executor, "static void VK_Exec_DrawGlowSubviews")
    for token in (
        "subScissor.Intersect( scissor );",
        "VK_Exec_DrawGlowSubviews( sub, outerView, subScissor, sceneViewport, depth + 1 );",
        "subGlowView.viewport = outerView->viewport;",
        "if ( VK_Exec_DrawWorldDepth( &subGlowView, VK_Exec_GlowFillAll, true ) ) {",
        "VK_Exec_DrawGlowStages( &subGlowView, sub, sceneViewport );",
    ):
        require(vk_walk, token, "VK_Exec_DrawGlowSubviews")
    if vk_walk.index("VK_Exec_DrawGlowSubviews( sub,") > vk_walk.index("VK_Exec_DrawWorldDepth("):
        raise AssertionError("VK_Exec_DrawGlowSubviews must draw a subview's own subviews first")

    overlay = function_body(executor, "static bool VK_Exec_DrawGlowOverlay")
    for token in (
        "const bool subviewGlow = VK_Exec_GlowSubviewsHaveGlowStages( viewDef, 0 );",
        "VK_Exec_DrawGlowSubviews( viewDef, viewDef, viewDef->scissor, sceneViewport, 0 );",
        "(void)VK_Exec_DrawWorldDepth( viewDef, VK_Exec_GlowFillAll, true );",
        "VK_Exec_DrawGlowStages( viewDef, viewDef, sceneViewport );",
    ):
        require(overlay, token, "VK_Exec_DrawGlowOverlay")
    if overlay.index("VK_Exec_DrawGlowSubviews(") > overlay.index("VK_Exec_DrawGlowStages( viewDef, viewDef"):
        raise AssertionError("VK_Exec_DrawGlowOverlay must draw the subviews' glow before the view's own")
    # the refill paints black but keeps the subview surfaces' colour (RB_STD_FillDepthBuffer)
    depth = function_body(executor, "bool VK_Exec_DrawWorldDepth(")
    require(depth, "VK_Exec_FillDepthSurface( cmd, slot, viewDef, drawSurf, fbHeight, fill, !writeColor );",
            "VK_Exec_DrawWorldDepth")
    fill = function_body(executor, "static bool VK_Exec_FillDepthSurface")
    require(fill, "isSubview ? ( GLS_SRCBLEND_DST_COLOR | GLS_DSTBLEND_ZERO )", "VK_Exec_FillDepthSurface")

    print("Vulkan glow follows OpenGL contract: OK")


if __name__ == "__main__":
    main()
