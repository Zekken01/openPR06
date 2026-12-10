#version 110

uniform sampler2D uAlphaMap;
uniform float uAlphaTestEnabled;
uniform float uAlphaRef;
uniform float uAlphaTestMode;
uniform float uAlphaScale;
uniform float uAlphaHashEnabled;
uniform float uAlphaHashStable;
uniform vec2 uAlphaMapSize;	// the alpha map's size when it has mips, else zero
uniform vec2 uShadowCasterDepthOffset;

varying vec2 vAlphaTexCoord;
varying vec3 vAlphaHashCoord;
varying float vShadowDepth;

float AlphaHashThreshold( vec2 fragmentCoord ) {
	vec2 texel = floor( fragmentCoord );
	return fract( 52.9829189 * fract( texel.x * 0.06711056 + texel.y * 0.00583715 ) );
}

float StableAlphaHashThreshold( vec3 hashCoord ) {
	vec3 texel = floor( hashCoord * 0.5 );
	return fract( 52.9829189 * fract( texel.x * 0.06711056 + texel.y * 0.00583715 + texel.z * 0.01327111 ) );
}

// How far the hashed threshold reaches: the alpha map's mip level, from 0
// at native or magnified size to 1 once a sample spans two texels across.
// Hashed coverage estimates what share of a minified footprint passes the
// material's alpha test. Where one sample is one texel there is nothing to
// estimate and the material's own test is exact, so the hash fades out: an
// authored gradient (the Roadhouse dissolve ramp behind alphaTest 0) is not a
// coverage fraction, and hashing it there cut holes in a solid caster. GLSL
// 1.10 has no textureQueryLod, so the level comes from the texture
// coordinate's derivatives and uAlphaMapSize, zero for a map without mips.
float AlphaHashReach( vec2 texCoord ) {
	vec2 dx = dFdx( texCoord ) * uAlphaMapSize;
	vec2 dy = dFdy( texCoord ) * uAlphaMapSize;
	float footprint = max( dot( dx, dx ), dot( dy, dy ) );
	if ( footprint <= 1.0 ) {
		return 0.0;
	}
	return clamp( 0.5 * log2( footprint ), 0.0, 1.0 );
}

float AlphaCoverage( float alpha ) {
	float alphaRef = clamp( uAlphaRef, 0.0, 0.9999 );
	float scaledAlpha = clamp( alpha, 0.0, 1.0 );
	return clamp( ( scaledAlpha - alphaRef ) / max( 1.0 - alphaRef, 1.0e-4 ), 0.0, 1.0 );
}

bool AlphaTestPass( float alpha ) {
	if ( uAlphaTestMode < -0.5 ) {
		return alpha < uAlphaRef;
	}
	if ( abs( uAlphaTestMode ) <= 0.5 ) {
		return abs( alpha - uAlphaRef ) <= ( 0.5 / 255.0 );
	}
	return alpha > uAlphaRef;
}

void main() {
	if ( uAlphaTestEnabled > 0.5 ) {
		float alpha = texture2D( uAlphaMap, vAlphaTexCoord ).a * uAlphaScale;
		float hashReach = AlphaHashReach( vAlphaTexCoord );
		if ( uAlphaHashEnabled > 0.5 && uAlphaTestMode > 0.5 ) {
			float coverage = AlphaCoverage( alpha );
			float threshold = ( uAlphaHashStable > 0.5 ) ? StableAlphaHashThreshold( vAlphaHashCoord ) : AlphaHashThreshold( gl_FragCoord.xy );
			if ( coverage <= 0.0 || coverage <= threshold * hashReach ) {
				discard;
			}
		} else if ( !AlphaTestPass( alpha ) ) {
			discard;
		}
	}

	// Casters past the falloff plane clamp to the far depth instead of
	// vanishing (better behaved under PCF near the falloff boundary); only
	// apex-side geometry (depth <= 0), which cannot occlude anything inside
	// the light volume, is discarded. The discard runs after the alpha fetch
	// so the texture fetch's implicit derivatives stay defined.
	if ( vShadowDepth <= 0.0 ) {
		discard;
	}

	// Shader-written fragment depth bypasses glPolygonOffset, so the classic
	// slope-scale caster offset must be applied here: x scales with the depth
	// slope, y is pre-scaled by the CPU to one resolvable depth-buffer step.
	float depthSlope = max( abs( dFdx( vShadowDepth ) ), abs( dFdy( vShadowDepth ) ) );
	gl_FragDepth = clamp( vShadowDepth + uShadowCasterDepthOffset.x * depthSlope + uShadowCasterDepthOffset.y, 0.0, 1.0 );
	gl_FragColor = vec4( 0.0 );
}
