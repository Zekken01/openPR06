// d3w.fx - Doom 3 particle effects wrapped as Prey fx for the d3weapons mod.
// Particle placeholders are filled in by build_mod.py.

fx fx/d3w_muzzlesmoke_pistol
{
	{
		name		"smoke"
		model		"@prt:muzzlesmoke@.prt"
		duration	1.0
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_muzzlesmoke_shotgun
{
	{
		name		"smoke"
		model		"@prt:shotgunmuzzlesmoke@.prt"
		duration	1.5
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_muzzlesmoke_machinegun
{
	{
		name		"smoke"
		model		"@prt:mgmuzzlesmoke@.prt"
		duration	1.0
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_muzzlesmoke_chaingun
{
	{
		name		"smoke"
		model		"@prt:cgmuzzlesmoke@.prt"
		duration	1.0
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_muzzlesmoke_plasma
{
	{
		name		"smoke"
		model		"@prt:plasmamuzzlesmoke@.prt"
		duration	1.0
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_rocket_trail
{
	{
		name		"trail"
		useAxis		normal
		model		"@prt:rockettrail@.prt"
		duration	10
		restart		0
		trackOrigin	1
	}
}

fx fx/d3w_rocket_explosion
{
	{
		name		"explosion"
		model		"@prt:rocketExplosion@.prt"
		duration	2
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_grenade_trail
{
	{
		name		"trail"
		model		"@prt:grenadetrail@.prt"
		duration	3
		restart		0
		trackOrigin	1
	}
}

fx fx/d3w_grenade_explosion
{
	{
		name		"explosion"
		useAxis		normal		// Doom 3 aligns the blast to the surface ("detonation_axis")
		model		"@prt:grenadeExplosion@.prt"
		duration	2
		restart		0
		trackOrigin	0
	}
	{
		name		"scorch"
		decal		"@mtr:textures/decals/ballburn01@"
		size		300
	}
}

fx fx/d3w_plasma_trail
{
	{
		name		"trail"
		useAxis		normal
		model		"@prt:plasmatrail@.prt"
		duration	10
		restart		0
		trackOrigin	1
	}
}

fx fx/d3w_plasma_impact
{
	{
		name		"impact"
		model		"@prt:plasmaimpact@.prt"
		duration	1
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_bfg_explosion
{
	{
		name		"explosion"
		model		"@prt:bfgExplosion@.prt"
		duration	3
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_bfg_overcharge
{
	{
		name		"explosion"
		model		"@prt:bigexplosion@.prt"
		duration	3
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_soulcube_trail
{
	{
		name		"trail"
		model		"@prt:soulcubetrail@.prt"
		duration	10
		restart		0
		trackOrigin	1
	}
}

fx fx/d3w_soulcube_hit
{
	{
		name		"hit"
		model		"@prt:soulcubedamage3@.prt"
		duration	2
		restart		0
		trackOrigin	0
	}
}

// bullet impacts: Doom 3 shows model_smokespark for 1.5 s (remove_time 1500)
fx fx/d3w_bullet_impact
{
	{
		name		"impact"
		model		"@prt:bulletsmokeandspark@.prt"
		duration	1.5
		restart		0
		trackOrigin	0
	}
}

fx fx/d3w_shotgun_impact
{
	{
		name		"impact"
		model		"@prt:sgsmokeandspark@.prt"
		duration	1.5
		restart		0
		trackOrigin	0
	}
}

// smoke_wound_flesh: the blood squirt where a bullet enters a character
fx fx/d3w_bullet_wound_flesh
{
	{
		name		"wound"
		model		"@prt:burstysquirt@.prt"
		duration	1
		restart		0
		trackOrigin	1
	}
}
