#version 450

// Prey's glow overlay (RB_STD_GlowOverlay, draw_common.cpp). OpenGL copies the
// glow-only view into an 8-bit image, reduces it to 256x256 by repeated 2x2
// box filtering and blurs it there by redrawing it as a stack of offset quads:
// the source at full weight, then each tap pair at +-step texels with
// glColor4f( a, a, a, a ) under a SRC_ALPHA, ONE blend, so a tap adds a*a of
// the source; a starts at r_glowAlpha and is multiplied by r_glowAlphaChange
// per step. One pass per axis; the vertical one here also adds the result to
// the scene at r_glowStrength, as OpenGL's composite does. A quad shifted off
// the image contributes nothing, so taps outside it are black rather than
// clamped to the edge. Every read is clamped to [0,1], as the 8-bit images
// hold it.

layout(set = 0, binding = 0) uniform sampler2D Source;
layout(set = 1, binding = 0) uniform sampler2D Scene;

layout(std140, set = 6, binding = 0) uniform GlowBlock {
    vec4 params;			// xy: one blur step in UV along the axis, or one source texel (reduce),
							// z: steps, w: 0 blur, 1 blur and composite, 2 reduce
    vec4 weights;			// x: start alpha, y: alpha change, z: glow strength
} block;

layout(location = 0) in vec2 fragUV;
layout(location = 0) out vec4 outColor;

vec3 Texel( vec2 uv ) {
	return clamp( texture( Source, uv ).rgb, vec3( 0.0 ), vec3( 1.0 ) );
}

vec3 Tap( vec2 uv ) {
	if ( any( lessThan( uv, vec2( 0.0 ) ) ) || any( greaterThan( uv, vec2( 1.0 ) ) ) ) {
		return vec3( 0.0 );
	}
	return Texel( uv );
}

void main() {
	if ( block.params.w > 1.5 ) {
		// RB_GlowReduceImage: halving puts each pixel on the corner of a 2x2
		// block of the source; its four texels are read apart so each is
		// clamped before the average.
		const vec2 half_texel = 0.5 * block.params.xy;
		const vec3 sum = Texel( fragUV + vec2( -half_texel.x, -half_texel.y ) )
			+ Texel( fragUV + vec2( half_texel.x, -half_texel.y ) )
			+ Texel( fragUV + vec2( -half_texel.x, half_texel.y ) )
			+ Texel( fragUV + vec2( half_texel.x, half_texel.y ) );
		outColor = vec4( 0.25 * sum, 1.0 );
		return;
	}

	vec3 sum = Texel( fragUV );
	float alpha = block.weights.x;
	const int steps = int( block.params.z );
	for ( int step = 1; step < steps && alpha > 0.001; ++step ) {
		const vec2 offset = block.params.xy * float( step );
		sum += alpha * alpha * ( Tap( fragUV + offset ) + Tap( fragUV - offset ) );
		alpha *= block.weights.y;
	}
	sum = clamp( sum, vec3( 0.0 ), vec3( 1.0 ) );

	if ( block.params.w > 0.5 ) {
		const vec4 scene = texture( Scene, fragUV );
		outColor = vec4( scene.rgb + sum * block.weights.z, scene.a );
	} else {
		outColor = vec4( sum, 1.0 );
	}
}
