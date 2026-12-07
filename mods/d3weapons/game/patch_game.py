"""Apply the d3weapons game-module changes to an openPR06 checkout.

Usage: python -I patch_game.py <repo>/src
Each edit must match exactly once; the script stops on the first miss.
"""
import pathlib
import sys

root = pathlib.Path(sys.argv[1])


def edit(rel, old, new, count=1):
    p = root / rel
    text = p.read_text(encoding="utf-8", errors="surrogateescape")
    if new in text:
        # covers insertions too, where new still contains old
        print(f"skip (already applied): {rel}")
        return
    n = text.count(old)
    if n != count:
        raise SystemExit(f"{rel}: expected {count} match(es), found {n}:\n{old}")
    text = text.replace(old, new)
    p.write_text(text, encoding="utf-8", errors="surrogateescape", newline="")
    print(f"patched: {rel}")


# 1. Room for the Doom 3 weapons (slots 16-27) and their ammo types.
edit("game/Player.h", "const int MAX_WEAPONS = 16;", "const int MAX_WEAPONS = 28;\t// d3weapons: was 16")
edit("game/Weapon.h", "static const int AMMO_NUMTYPES = 16;", "static const int AMMO_NUMTYPES = 32;\t// d3weapons: was 16")

# 2. Number keys may hold several weapons ("weapon<N>_key").
edit("game/Player.h",
     "\tvoid\t\t\t\t\tAddAIKill( void );\n",
     "\tvoid\t\t\t\t\tAddAIKill( void );\n"
     "\tvirtual int\t\t\t\tResolveWeaponKey( int key ) { return key; }\t// d3weapons\n")
edit("game/Player.cpp",
     "\tif ( impulse >= IMPULSE_1 && impulse <= IMPULSE_12 ) {\n\t\tSelectWeapon( impulse, false );",
     "\tif ( impulse >= IMPULSE_1 && impulse <= IMPULSE_12 ) {\n\t\tSelectWeapon( ResolveWeaponKey( impulse ), false );\t// d3weapons")
edit("Prey/game_player.h",
     "\tbool\t\t\t\tSkipWeapon( int weaponNum ) const;\n",
     "\tbool\t\t\t\tSkipWeapon( int weaponNum ) const;\n"
     "\tvirtual int\t\t\tResolveWeaponKey( int key );\t// d3weapons\n")
edit("Prey/game_player.cpp",
     "bool hhPlayer::SkipWeapon( int weaponNum ) const {",
     """/*
===============
hhPlayer::ResolveWeaponKey

d3weapons: a number key can hold several weapons. "weapon<N>_key" names the
key slot N answers to (default: its own number). A key press steps to the
next carried, usable weapon on that key after the one being held.
===============
*/
int hhPlayer::ResolveWeaponKey( int key ) {
	int group[ MAX_WEAPONS ];
	int count = 0;
	for ( int w = 1; w < MAX_WEAPONS; w++ ) {
		if ( spawnArgs.GetInt( va( "weapon%d_key", w ), va( "%d", w ) ) != key ) {
			continue;
		}
		const char *weap = spawnArgs.GetString( va( "def_weapon%d", w ) );
		if ( !weap[0] || !( inventory.weapons & ( 1 << w ) ) ) {
			continue;
		}
		if ( !( weaponFlags & ( 1 << ( w - 1 ) ) ) || SkipWeapon( w ) ) {
			continue;
		}
		if ( !inventory.HasAmmo( weap ) && !inventory.HasAltAmmo( weap ) && !spawnArgs.GetBool( va( "weapon%d_allowempty", w ) ) ) {
			continue;
		}
		group[ count++ ] = w;
	}
	if ( count == 0 ) {
		return key;
	}
	for ( int i = 0; i < count; i++ ) {
		if ( group[ i ] == idealWeapon ) {
			return group[ ( i + 1 ) % count ];
		}
	}
	return group[ 0 ];
}

bool hhPlayer::SkipWeapon( int weaponNum ) const {""")

# 3. Maps that disable some Prey weapons leave the Doom 3 slots usable.
edit("Prey/game_player.cpp",
     "\tif ( weaponFlags == 0 ) {\n\t\t// Allow all weapons by default\n\t\tweaponFlags = -1;\n\t}\n}",
     "\tif ( weaponFlags == 0 ) {\n\t\t// Allow all weapons by default\n\t\tweaponFlags = -1;\n\t} else {\n"
     "\t\tweaponFlags |= ~0x7FFF;\t// d3weapons: slots 16 and up are never map-disabled\n\t}\n}")

# 4. HUD ammo info for every slot, not just the first 15.
edit("Prey/game_player.h", "\tweaponInfo_t\t\t\t\tweaponInfo[15];\n\tweaponInfo_t\t\t\t\taltWeaponInfo[15];",
     "\tweaponInfo_t\t\t\t\tweaponInfo[MAX_WEAPONS];\t// d3weapons: was 15\n\tweaponInfo_t\t\t\t\taltWeaponInfo[MAX_WEAPONS];")
edit("Prey/game_player.cpp", "sizeof(weaponInfo_t)*15", "sizeof(weaponInfo_t)*MAX_WEAPONS", count=6)
edit("Prey/game_player.cpp", "\tfor (int ix=0; ix<15; ix++) {", "\tfor (int ix=0; ix<MAX_WEAPONS; ix++) {")
edit("Prey/game_player.cpp", "\t\tif (currentWeapon >= 0 && currentWeapon < 15) {", "\t\tif (currentWeapon >= 0 && currentWeapon < MAX_WEAPONS) {")

# 5. Soul cube: kills charge it, as in Doom 3.
edit("game/Player.cpp",
     "void idPlayer::AddAIKill( void ) {\n// HUMANHEAD pdm: not used\n}",
     """void idPlayer::AddAIKill( void ) {
	// d3weapons: each kill adds a soul to a carried soul cube
	const int cubeSlot = spawnArgs.GetInt( "soulcube_weapon", "0" );
	if ( cubeSlot <= 0 || cubeSlot >= MAX_WEAPONS || !( inventory.weapons & ( 1 << cubeSlot ) ) ) {
		return;
	}
	const int ammoIndex = inventory.AmmoIndexForAmmoClass( "ammo_souls" );
	if ( ammoIndex <= 0 ) {
		return;
	}
	const int maxSouls = inventory.MaxAmmoForAmmoClass( this, "ammo_souls" );
	if ( inventory.ammo[ ammoIndex ] >= maxSouls ) {
		return;
	}
	inventory.ammo[ ammoIndex ]++;
	if ( inventory.ammo[ ammoIndex ] == maxSouls ) {
		StartSound( "snd_soulcube_ready", SND_CHANNEL_ANY, 0, false, NULL );
	}
}""")

# 6. Impulse 64 + N selects weapon N directly (the weapon wheel's choice, and
#    bindable as _impulse<64+N>). The client-to-server impulse event carries
#    8 bits instead of 6 so those impulses reach a server.
edit("game/Player.h", "const int MAX_WEAPONS = 28;\t// d3weapons: was 16",
     "const int MAX_WEAPONS = 28;\t// d3weapons: was 16\n"
     "const int IMPULSE_WEAPON_DIRECT = 64;\t// d3weapons: impulse 64 + N selects weapon N")
edit("game/Player.cpp",
     "\t\tSelectWeapon( ResolveWeaponKey( impulse ), false );\t// d3weapons\n\t\treturn;\n\t}\n",
     "\t\tSelectWeapon( ResolveWeaponKey( impulse ), false );\t// d3weapons\n\t\treturn;\n\t}\n"
     "\t// d3weapons: 64 + N selects weapon N itself\n"
     "\tif ( impulse > IMPULSE_WEAPON_DIRECT && impulse < IMPULSE_WEAPON_DIRECT + MAX_WEAPONS ) {\n"
     "\t\tSelectWeapon( impulse - IMPULSE_WEAPON_DIRECT, false );\n\t\treturn;\n\t}\n")
edit("game/Player.cpp", "\t\tmsg.WriteBits( impulse, 6 );\n\t\tClientSendEvent( EVENT_IMPULSE, &msg );",
     "\t\tmsg.WriteBits( impulse, 8 );\t// d3weapons: was 6\n\t\tClientSendEvent( EVENT_IMPULSE, &msg );")
edit("game/Player.cpp", "\t\t\tPerformImpulse( msg.ReadBits( 6 ) );", "\t\t\tPerformImpulse( msg.ReadBits( 8 ) );\t// d3weapons: was 6")
edit("Prey/game_player.cpp", "\t\t\tint impulse = msg.ReadBits( 6 );", "\t\t\tint impulse = msg.ReadBits( 8 );\t// d3weapons: was 6")
edit("Prey/game_vehicle.cpp", "\t\tmsg.WriteBits( impulse, 6 );", "\t\tmsg.WriteBits( impulse, 8 );\t// d3weapons: was 6")

# 7. The weapon bar (the HUD's weapon switch icons) gains a second row for the
#    slots past Prey's nine. hhPlayer::UpdateHudAmmo publishes one slot's
#    weapon<N>_held/_ammo/... states a frame; a second rover does the same for
#    slots 10 and up. (The block is written with 4-space indents here.)
_bar_old = """\
    if (rover) {
        bool bHeld = false;
        ammoPct = 0.0f;
        altPct = 0.0f;
        ammoType = weaponInfo[rover].ammoType;
        altAmmoType = altWeaponInfo[rover].ammoType;
        ammo = inventory.ammo[ammoType];
        altAmmo = inventory.ammo[altAmmoType];
        ammoLow = false;
        altAmmoLow = false;

        if ( inventory.weapons & ( 1 << rover ) ) {
            // have this weapon
            bHeld = true;
            ammoPct = ammo / weaponInfo[rover].ammoMax;
            altPct = altAmmo / altWeaponInfo[rover].ammoMax;
            ammoLow = ammo > 0 && ammo <= weaponInfo[rover].ammoLow;
            altAmmoLow = altAmmo > 0 && altAmmo <= altWeaponInfo[rover].ammoLow;
        }
"""
_bar_new = """\
    // d3weapons: a second rover publishes the slots past Prey's nine (the Doom 3
    // weapons) for the weapon bar's second row.
    static int extraRover = 9;
    if ( ++extraRover >= MAX_WEAPONS ) {
        extraRover = 10;
    }
    const int hudSlots[2] = { rover, extraRover };
    for ( int hudSlot = 0; hudSlot < 2; hudSlot++ ) {
    const int slot = hudSlots[ hudSlot ];
    if (slot) {
        bool bHeld = false;
        ammoPct = 0.0f;
        altPct = 0.0f;
        ammoType = weaponInfo[slot].ammoType;
        altAmmoType = altWeaponInfo[slot].ammoType;
        ammo = inventory.ammo[ammoType];
        altAmmo = inventory.ammo[altAmmoType];
        ammoLow = false;
        altAmmoLow = false;

        if ( inventory.weapons & ( 1 << slot ) ) {
            // have this weapon
            bHeld = true;
            ammoPct = weaponInfo[slot].ammoMax > 0 ? ammo / weaponInfo[slot].ammoMax : 0.0f;
            altPct = altWeaponInfo[slot].ammoMax > 0 ? altAmmo / altWeaponInfo[slot].ammoMax : 0.0f;
            ammoLow = ammo > 0 && ammo <= weaponInfo[slot].ammoLow;
            altAmmoLow = altAmmo > 0 && altAmmo <= altWeaponInfo[slot].ammoLow;
        }
"""
edit("Prey/game_player.cpp", _bar_old.replace("    ", "\t"), _bar_new.replace("    ", "\t"))
_bar_old = """\
        _hud->SetStateBool (va("weapon%d_held", rover), bHeld);
        _hud->SetStateBool (va("weapon%d_ammolow", rover), ammoLow);
        _hud->SetStateBool (va("weapon%d_altammolow", rover), altAmmoLow);
        _hud->SetStateFloat(va("weapon%d_ammo", rover), ammoPct);
        _hud->SetStateFloat(va("weapon%d_altammo", rover), altPct);
        _hud->SetStateBool (va("weapon%d_ammoempty", rover), ammoType != 0 && ammo == 0 && altAmmo == 0);
    }
"""
edit("Prey/game_player.cpp", _bar_old.replace("    ", "\t"),
     _bar_old.replace("rover", "slot").replace("    ", "\t") + "\t}\t// d3weapons: hudSlots\n")

# 8. The weapon wheel gains an outer ring for the Doom 3 weapons: a modified
#    copy of Prey/game_weaponwheel.cpp (game/src/), written over the original.
wheel_src = pathlib.Path(__file__).resolve().parent / "src" / "game_weaponwheel.cpp"
wheel_dst = root / "Prey" / "game_weaponwheel.cpp"
if wheel_dst.read_bytes() != wheel_src.read_bytes():
    wheel_dst.write_bytes(wheel_src.read_bytes())
    print("replaced: Prey/game_weaponwheel.cpp")
else:
    print("skip (already applied): Prey/game_weaponwheel.cpp")

# 9. Projectiles with "bounce_on_world" (Doom 3's hand grenade) bounce off
#    anything but a character. hhProjectile reads detonate_on_world but never
#    uses it: every world hit removed the projectile, so a thrown grenade
#    vanished where it first landed, without exploding. Returning false here
#    leaves the rigid body's own impulse (the "bounce" key) to bounce it. A
#    character hit detonates it when "detonate_on_actor" is set (on the server;
#    clients get the explosion from it), otherwise the fuse does.
edit("Prey/prey_projectile.cpp",
     "\tidEntity* ent = gameLocal.entities[ collision->c.entityNum ];\n"
     "\tconst idEventDef* eventDef = matterEventsCollision.GetPartner( ent, collision->c.material );\n",
     "\tidEntity* ent = gameLocal.entities[ collision->c.entityNum ];\n"
     "\tif ( spawnArgs.GetBool( \"bounce_on_world\" ) ) {\t// d3weapons\n"
     "\t\tif ( ent && ent->IsType( idActor::Type ) && spawnArgs.GetBool( \"detonate_on_actor\" ) ) {\n"
     "\t\t\tif ( gameLocal.isClient ) {\n"
     "\t\t\t\treturn false;\n"
     "\t\t\t}\n"
     "\t\t\tExplode( collision, velocity, ProcessCollision( collision, velocity ) );\n"
     "\t\t\treturn true;\n"
     "\t\t}\n"
     "\t\tif ( velocity * collision->c.normal < -50.0f ) {\n"
     "\t\t\tStartSound( \"snd_bounce\", SND_CHANNEL_BODY, 0, false, NULL );\n"
     "\t\t}\n"
     "\t\treturn false;\n"
     "\t}\n"
     "\tconst idEventDef* eventDef = matterEventsCollision.GetPartner( ent, collision->c.material );\n")

# 10. Next/previous weapon (the mouse wheel) step through "weapon_order", the
#     weapon bar's order (Prey's weapons, then the Doom 3 row as the wheel lists
#     them), instead of slot number order. Slots the list leaves out follow in
#     number order.
edit("Prey/game_player.cpp",
     "/*\n===============\nhhPlayer::NextWeapon\n===============\n*/\n",
     "/*\n===============\nD3W_WeaponOrderStep\n\n"
     "d3weapons: the slot after (dir 1) or before (dir -1) w in \"weapon_order\".\n"
     "w may be -1 (before the first) or MAX_WEAPONS (after the last); stepping past\n"
     "either end gives -1 or MAX_WEAPONS.\n"
     "===============\n*/\n"
     "static int D3W_WeaponOrderStep( const idDict& args, int w, int dir ) {\n"
     "\tint order[MAX_WEAPONS];\n"
     "\tbool listed[MAX_WEAPONS];\n"
     "\tint count = 0;\n"
     "\tmemset( listed, 0, sizeof( listed ) );\n"
     "\tconst char* s = args.GetString( \"weapon_order\" );\n"
     "\twhile ( count < MAX_WEAPONS ) {\n"
     "\t\tchar* end;\n"
     "\t\tlong n = strtol( s, &end, 10 );\n"
     "\t\tif ( end == s ) {\n"
     "\t\t\tbreak;\n"
     "\t\t}\n"
     "\t\ts = end;\n"
     "\t\tif ( n >= 0 && n < MAX_WEAPONS && !listed[n] ) {\n"
     "\t\t\tlisted[n] = true;\n"
     "\t\t\torder[count++] = (int)n;\n"
     "\t\t}\n"
     "\t}\n"
     "\tfor ( int i = 0; i < MAX_WEAPONS; i++ ) {\n"
     "\t\tif ( !listed[i] ) {\n"
     "\t\t\torder[count++] = i;\n"
     "\t\t}\n"
     "\t}\n"
     "\tint p = -1;\n"
     "\tif ( w >= MAX_WEAPONS ) {\n"
     "\t\tp = MAX_WEAPONS;\n"
     "\t} else if ( w >= 0 ) {\n"
     "\t\tfor ( p = 0; order[p] != w; p++ ) {\n"
     "\t\t}\n"
     "\t}\n"
     "\tp += dir;\n"
     "\tif ( p < 0 ) {\n"
     "\t\treturn -1;\n"
     "\t}\n"
     "\tif ( p >= MAX_WEAPONS ) {\n"
     "\t\treturn MAX_WEAPONS;\n"
     "\t}\n"
     "\treturn order[p];\n"
     "}\n\n"
     "/*\n===============\nhhPlayer::NextWeapon\n===============\n*/\n")
edit("Prey/game_player.cpp",
     "\tw = idealWeapon;\n\tstart = w;\n\twhile( 1 ) {\n\t\tw++;\n\t\tif ( w >= MAX_WEAPONS ) {\n"
     "\t\t\t// No weapon selected and nothing to select\n"
     "\t\t\tif ( start == -1 ) {\n\t\t\t\tidealWeapon = 0;\n\t\t\t\tcurrentWeapon = 0;\n\t\t\t\treturn;\n\t\t\t}\n"
     "\t\t\tw = 0;\n\t\t}\n",
     "\tw = idealWeapon;\n\tstart = w;\n\twhile( 1 ) {\n"
     "\t\tw = D3W_WeaponOrderStep( spawnArgs, w, 1 );\t// d3weapons: was w++\n"
     "\t\tif ( w >= MAX_WEAPONS ) {\n"
     "\t\t\t// No weapon selected and nothing to select\n"
     "\t\t\tif ( start == -1 ) {\n\t\t\t\tidealWeapon = 0;\n\t\t\t\tcurrentWeapon = 0;\n\t\t\t\treturn;\n\t\t\t}\n"
     "\t\t\tw = D3W_WeaponOrderStep( spawnArgs, -1, 1 );\t// d3weapons: was 0\n\t\t}\n")
edit("Prey/game_player.cpp",
     "\tint w = idealWeapon, start = w;\n\tif (w == -1) {\n\t\tw = MAX_WEAPONS - 1;\n\t}\n"
     "\twhile( 1 ) {\n\t\tw--;\n\t\tif ( w < 0 ) {\n"
     "\t\t\t// No weapon selected and nothing to select\n"
     "\t\t\tif ( start == -1 ) {\n\t\t\t\tidealWeapon = 0;\n\t\t\t\tcurrentWeapon = 0;\n\t\t\t\treturn;\n\t\t\t}\n\n"
     "\t\t\tw = MAX_WEAPONS - 1;\n\t\t}\n",
     "\tint w = idealWeapon, start = w;\n\tif (w == -1) {\n\t\tw = MAX_WEAPONS;\t// d3weapons: was MAX_WEAPONS - 1\n\t}\n"
     "\twhile( 1 ) {\n"
     "\t\tw = D3W_WeaponOrderStep( spawnArgs, w, -1 );\t// d3weapons: was w--\n"
     "\t\tif ( w < 0 ) {\n"
     "\t\t\t// No weapon selected and nothing to select\n"
     "\t\t\tif ( start == -1 ) {\n\t\t\t\tidealWeapon = 0;\n\t\t\t\tcurrentWeapon = 0;\n\t\t\t\treturn;\n\t\t\t}\n\n"
     "\t\t\tw = D3W_WeaponOrderStep( spawnArgs, MAX_WEAPONS, -1 );\t// d3weapons: was MAX_WEAPONS - 1\n\t\t}\n")

# 11. A weapon without "def_altFireInfo" (every Doom 3 weapon) has no alt ammo.
#     HasAltAmmo raised "Unknown fireinfo in decl ''" for one, which the weapon
#     cycling reached whenever a Doom 3 weapon was out of ammo.
edit("Prey/game_inventory.cpp",
     "int hhInventory::HasAltAmmo( const char *weapon_classname ) {\n"
     "\tint ammoRequired;\n",
     "int hhInventory::HasAltAmmo( const char *weapon_classname ) {\n"
     "\tconst idDeclEntityDef *weaponDecl = gameLocal.FindEntityDef( weapon_classname, false );\t// d3weapons\n"
     "\tif ( weaponDecl && !weaponDecl->dict.GetString( \"def_altFireInfo\" )[0] ) {\n"
     "\t\treturn 0;\n"
     "\t}\n"
     "\tint ammoRequired;\n")

# 12. Weapon guis (the ammo screens on Doom 3's machine gun, chaingun, plasma
#     gun and BFG view models) also get the state names Doom 3's guis read.
edit("Prey/prey_baseweapons.cpp",
     "\trenderEntity.gui[ 0 ]->SetStateInt( \"clipaltammoAmount\", AltAmmoInClip() );\n",
     "\trenderEntity.gui[ 0 ]->SetStateInt( \"clipaltammoAmount\", AltAmmoInClip() );\n"
     "\t// d3weapons: Doom 3's names; its inventory count includes the clip\n"
     "\tconst int inclip = AmmoInClip();\n"
     "\tconst int clipsize = ClipSize();\n"
     "\trenderEntity.gui[ 0 ]->SetStateString( \"player_totalammo\", va( \"%i\", ammoamount - inclip ) );\n"
     "\trenderEntity.gui[ 0 ]->SetStateString( \"player_ammo\", clipsize ? va( \"%i\", inclip ) : \"--\" );\n"
     "\trenderEntity.gui[ 0 ]->SetStateString( \"player_clips\", clipsize ? va( \"%i\", ammoamount / clipsize ) : \"--\" );\n"
     "\trenderEntity.gui[ 0 ]->SetStateString( \"player_allammo\", va( \"%i/%i\", inclip, ammoamount - inclip ) );\n"
     "\trenderEntity.gui[ 0 ]->SetStateBool( \"player_ammo_empty\", ( ammoamount == 0 ) );\n"
     "\trenderEntity.gui[ 0 ]->SetStateBool( \"player_clip_empty\", ( inclip == 0 ) );\n"
     "\trenderEntity.gui[ 0 ]->SetStateBool( \"player_clip_low\", ( inclip <= LowAmmo() ) );\n")

print("done")
