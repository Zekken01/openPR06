"""Apply the d3weapons game-module changes to an openPR06 checkout.

Usage: python -I patch_game.py <repo>/src
Each edit must match exactly once; the script stops on the first miss.
"""
import pathlib
import re
import subprocess
import sys

root = pathlib.Path(sys.argv[1])

# The game module stamps its build number (the checkout's commit count) into
# every save, and openPR06 refuses saves stamped below build 640. A shallow
# clone builds as build 1 and a ZIP download as build 0, so the mod could
# never save. Refuse those trees here, before anything is built from them.
shallow = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
                         capture_output=True, text=True)
if shallow.returncode != 0:
    raise SystemExit(f"{root} is not in a git checkout. Clone openPR06 with git (full history): "
                     "the game module's build number comes from the commit count, and saves need it.")
if shallow.stdout.strip() == "true":
    raise SystemExit(f"{root} is in a shallow clone. Run 'git fetch --unshallow' first: "
                     "the game module's build number comes from the commit count, and saves need it.")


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

# 13. Doom 3's BFG ball and its beams (game/src/d3w_projectilebfg.cpp, the
#     spawnclass d3wProjectileBFG). A new source file: configure the build
#     after patching so meson finds it.
bfg_src = pathlib.Path(__file__).resolve().parent / "src" / "d3w_projectilebfg.cpp"
bfg_dst = root / "Prey" / "d3w_projectilebfg.cpp"
if not bfg_dst.exists() or bfg_dst.read_bytes() != bfg_src.read_bytes():
    bfg_dst.write_bytes(bfg_src.read_bytes())
    print("copied: Prey/d3w_projectilebfg.cpp")
else:
    print("skip (already applied): Prey/d3w_projectilebfg.cpp")

# 14. Weapon script event launchProjectileDef( def ): launches one projectile
#     of that def from the owner's eye, with no fire controller (no ammo, no
#     muzzle flash). Like Prey's client projectiles, every machine launches its
#     own copy and the server's deals the damage. The BFG's overcharge uses it.
edit("Prey/prey_baseweapons.cpp",
     "const idEventDef EV_Weapon_FireProjectiles( \"fireProjectiles\" );\n",
     "const idEventDef EV_Weapon_FireProjectiles( \"fireProjectiles\" );\n"
     "const idEventDef EV_Weapon_D3WLaunchProjectileDef( \"launchProjectileDef\", \"s\" );\t// d3weapons\n")
edit("Prey/prey_baseweapons.cpp",
     "\tEVENT( EV_Weapon_FireProjectiles,\t\thhWeapon::Event_FireProjectiles )\n",
     "\tEVENT( EV_Weapon_FireProjectiles,\t\thhWeapon::Event_FireProjectiles )\n"
     "\tEVENT( EV_Weapon_D3WLaunchProjectileDef,\thhWeapon::Event_D3WLaunchProjectileDef )\t// d3weapons\n")
edit("Prey/prey_baseweapons.cpp",
     "void hhWeapon::Event_FireProjectiles() {\n"
     "\t//HUMANHEAD: aob - moved logic to this helper function\n"
     "\tLaunchProjectiles( fireController );\n"
     "\t//HUMANHEAD END\n"
     "}\n",
     "void hhWeapon::Event_FireProjectiles() {\n"
     "\t//HUMANHEAD: aob - moved logic to this helper function\n"
     "\tLaunchProjectiles( fireController );\n"
     "\t//HUMANHEAD END\n"
     "}\n"
     "\n"
     "/*\n"
     "================\n"
     "hhWeapon::Event_D3WLaunchProjectileDef\n"
     "\n"
     "d3weapons: one projectile of the named def from the owner's eye\n"
     "================\n"
     "*/\n"
     "void hhWeapon::Event_D3WLaunchProjectileDef( const char *defName ) {\n"
     "\tif ( gameLocal.isClient && !gameLocal.isNewFrame ) {\n"
     "\t\treturn;\n"
     "\t}\n"
     "\tconst idDict *dict = gameLocal.FindEntityDefDict( defName, false );\n"
     "\tif ( !dict || !owner.IsValid() ) {\n"
     "\t\treturn;\n"
     "\t}\n"
     "\tconst idMat3 axis = GetAxis();\n"
     "\tconst idVec3 origin = owner->GetEyePosition();\n"
     "\thhProjectile *projectile = hhProjectile::SpawnClientProjectile( dict );\n"
     "\tprojectile->Create( owner.GetEntity(), origin, axis );\n"
     "\tprojectile->Launch( origin, axis, vec3_zero, 0.0f, 1.0f );\n"
     "}\n")
edit("Prey/prey_baseweapons.h",
     "\t\tvirtual void\t\tEvent_FireProjectiles();\n",
     "\t\tvirtual void\t\tEvent_FireProjectiles();\n"
     "\t\tvoid\t\t\t\tEvent_D3WLaunchProjectileDef( const char *defName );\t// d3weapons\n")

# 15. Multiplayer clients crashed while anyone held a Doom 3 weapon: those have
#     no alt fire controller, and hhWeapon::ReadFromSnapshot called it anyway.
#     WriteToSnapshot sends a zero block for a missing controller; read past it.
edit("Prey/prey_baseweapons.cpp",
     "\tassert(fireController);\n"
     "\tassert(altFireController);\n"
     "\n"
     "\tif (wmInit) { //need to do this once the ent is valid on the client\n"
     "\t\tInitWorldModel( dict );\n"
     "\t\tGetJointHandle( weaponDef->dict.GetString( \"nozzleJoint\", \"\" ), nozzleJointHandle );\n"
     "\t\tfireController->UpdateWeaponJoints();\n"
     "\t\taltFireController->UpdateWeaponJoints();\n"
     "\t}\n"
     "\n"
     "\tfireController->ReadFromSnapshot(msg);\n"
     "\taltFireController->ReadFromSnapshot(msg);\n",
     "\t// d3weapons: a weapon without \"def_altFireInfo\" (every Doom 3 weapon) has\n"
     "\t// no alt fire controller; WriteToSnapshot sent a zero block for it\n"
     "\tif (wmInit) { //need to do this once the ent is valid on the client\n"
     "\t\tInitWorldModel( dict );\n"
     "\t\tGetJointHandle( weaponDef->dict.GetString( \"nozzleJoint\", \"\" ), nozzleJointHandle );\n"
     "\t\tif ( fireController ) {\n"
     "\t\t\tfireController->UpdateWeaponJoints();\n"
     "\t\t}\n"
     "\t\tif ( altFireController ) {\n"
     "\t\t\taltFireController->UpdateWeaponJoints();\n"
     "\t\t}\n"
     "\t}\n"
     "\n"
     "\tif ( fireController ) {\n"
     "\t\tfireController->ReadFromSnapshot(msg);\n"
     "\t} else {\n"
     "\t\tmsg.ReadBits( 32 );\n"
     "\t\tmsg.ReadBits( 32 );\n"
     "\t\tmsg.ReadBits( GetClipBits() );\n"
     "\t}\n"
     "\tif ( altFireController ) {\n"
     "\t\taltFireController->ReadFromSnapshot(msg);\n"
     "\t} else {\n"
     "\t\tmsg.ReadBits( 32 );\n"
     "\t\tmsg.ReadBits( 32 );\n"
     "\t\tmsg.ReadBits( GetClipBits() );\n"
     "\t}\n")

# 16. Third-person body anims. The player model has torso anims only for
#     Prey's weapons ("rifle_fire", "autocannon_aim", ...), picked by a prefix
#     made from the weapon def's name, so a Doom 3 weapon got none. A weapon
#     def's "playerAnimPrefix" now names the set its wielder uses.
edit("Prey/game_player.cpp",
     '#include "prey_local.h"\n'
     "\n"
     "#define DAMAGE_INDICATOR_TIME",
     '#include "prey_local.h"\n'
     "\n"
     "// d3weapons: the player anim prefix for a weapon def: its \"playerAnimPrefix\",\n"
     "// or else the def name less \"weaponobj_\"\n"
     "static void D3W_WeaponAnimPrefix( idStr &prefix ) {\n"
     "\tif ( prefix.Length() ) {\n"
     "\t\tconst idDict *dict = gameLocal.FindEntityDefDict( prefix.c_str(), false );\n"
     "\t\tconst char *animPrefix = dict ? dict->GetString( \"playerAnimPrefix\" ) : \"\";\n"
     "\t\tif ( animPrefix[0] ) {\n"
     "\t\t\tprefix = animPrefix;\n"
     "\t\t\treturn;\n"
     "\t\t}\n"
     "\t}\n"
     "\tprefix.Strip( \"weaponobj_\" );\n"
     "}\n"
     "\n"
     "#define DAMAGE_INDICATOR_TIME")
edit("Prey/game_player.cpp",
     'animPrefix.Strip( "weaponobj_" );',
     "D3W_WeaponAnimPrefix( animPrefix );",
     count=7)

# 17. Third-person weapon placement. Prey's world models are built to sit on
#     the hand joint as is; Doom 3's each fit their own attach joint on the
#     marine. A weapon def's "world_offset" (x y z) and "world_angles"
#     (pitch yaw roll) now place its world model relative to "joint_attach".
edit("Prey/prey_baseweapons.cpp",
     "\t\tent->BindToJoint( owner.GetEntity(), attach, true );\n"
     "\t\tent->GetPhysics()->SetOrigin( vec3_origin );\n"
     "\t\tent->GetPhysics()->SetAxis( mat3_identity );\n",
     "\t\tent->BindToJoint( owner.GetEntity(), attach, true );\n"
     "\t\t// d3weapons: \"world_offset\" and \"world_angles\" place the model on the joint\n"
     "\t\tent->GetPhysics()->SetOrigin( dict->GetVector( \"world_offset\" ) );\n"
     "\t\tent->GetPhysics()->SetAxis( dict->GetAngles( \"world_angles\" ).ToMat3() );\n")

# 18. Loading a save from the main menu crashed. Going back to the menu frees
#     the gameplay GUIs, guis/mpmain.gui among them, but the chat history list
#     still points at it; InitFromSaveGame's mpGame.Reset() then cleared the
#     list, which writes into that freed GUI. Clear() below frees the list
#     anyway, so don't touch it first. (Base openPR06 has the same bug.)
edit("game/MultiplayerGame.cpp",
     "void idMultiplayerGame::Reset() {\n"
     "\tif ( chatHistoryList ) {\n"
     "\t\tchatHistoryList->Clear();\n"
     "\t}\n"
     "\tClear();\n",
     "void idMultiplayerGame::Reset() {\n"
     "\t// d3weapons: the list's GUI may already be freed; Clear() frees the list\n"
     "\tClear();\n")

# 19. Saving failed and dropped to the main menu while a Doom 3 weapon was out.
#     The HUD's ammo bars divide the current weapon's ammo by its max, but the
#     Doom 3 weapons have no alt fire, so the alt max is 0 and the alt-ammo
#     percent is NaN. The bar's rect then holds NaN, and the save refuses the
#     HUD's layout. Guard the division and clamp, as the weapon bar does.
edit("Prey/game_player.cpp",
     "\t\t\tammoPct = ammo / weaponInfo[currentWeapon].ammoMax;\n"
     "\t\t\taltPct = altAmmo / altWeaponInfo[currentWeapon].ammoMax;\n",
     "\t\t\t// d3weapons: a weapon without alt fire has an alt max of 0\n"
     "\t\t\tammoPct = weaponInfo[currentWeapon].ammoMax > 0 ? idMath::ClampFloat( 0.0f, 1.0f, ammo / weaponInfo[currentWeapon].ammoMax ) : 0.0f;\n"
     "\t\t\taltPct = altWeaponInfo[currentWeapon].ammoMax > 0 ? idMath::ClampFloat( 0.0f, 1.0f, altAmmo / altWeaponInfo[currentWeapon].ammoMax ) : 0.0f;\n")

# 20. The soul cube's script heals its owner with getHealth/setHealth. Prey
#     only gives those events to monsters, so the player answers them too.
#     It reuses idAI's event objects: a second definition here would register
#     the names in another order, and saves store event numbers.
edit("game/ai/AI.h",
     "extern const idEventDef AI_BeginAttack;\n",
     "extern const idEventDef AI_BeginAttack;\n"
     "extern const idEventDef AI_GetHealth;\t// d3weapons: the player answers these too\n"
     "extern const idEventDef AI_SetHealth;\n")
edit("Prey/game_player.cpp",
     "\tEVENT( EV_RechargeHealth,\t\t\t\thhPlayer::Event_RechargeHealth )\n",
     "\tEVENT( EV_RechargeHealth,\t\t\t\thhPlayer::Event_RechargeHealth )\n"
     "\tEVENT( AI_GetHealth,\t\t\t\t\thhPlayer::Event_D3WGetHealth )\t// d3weapons\n"
     "\tEVENT( AI_SetHealth,\t\t\t\t\thhPlayer::Event_D3WSetHealth )\t// d3weapons\n")
edit("Prey/game_player.h",
     "\tvoid\t\t\t\tEvent_RechargeHealth( void ); // cjr\n",
     "\tvoid\t\t\t\tEvent_RechargeHealth( void ); // cjr\n"
     "\tvoid\t\t\t\tEvent_D3WGetHealth( void );\t// d3weapons\n"
     "\tvoid\t\t\t\tEvent_D3WSetHealth( float newHealth );\t// d3weapons\n")
edit("Prey/game_player.cpp",
     "void hhPlayer::Event_RechargeHealth( void ) {\n",
     "// d3weapons: the soul cube's script heals its owner through these\n"
     "void hhPlayer::Event_D3WGetHealth( void ) {\n"
     "\tidThread::ReturnFloat( health );\n"
     "}\n"
     "\n"
     "void hhPlayer::Event_D3WSetHealth( float newHealth ) {\n"
     "\tif ( health <= 0 ) {\n"
     "\t\treturn;\t// never revives\n"
     "\t}\n"
     "\thealth = idMath::ClampInt( 1, Max( health, GetMaxHealth() ), static_cast<int>( newHealth ) );\n"
     "}\n"
     "\n"
     "void hhPlayer::Event_RechargeHealth( void ) {\n")

# 21. A save records a hash of the game source that has save code in it, and
#     loads only into a game module with the same hash. Any change to those
#     files, even one that leaves the saved data alone, would make every
#     earlier save start its map over. The mod also reads the saves of its
#     earlier game modules listed here (build 3430), each with the number of
#     files its stamp covers.
#     When a change leaves the saved data alone, add the stamp of the build
#     before it (from a save it wrote, or the 64-digit one in its DLL that
#     this list doesn't hold); when a change alters saved data, empty the list.
#     Emptied when section 25 put armor, and section 26 the powerups, into
#     the saved inventory.
D3W_COMPATIBLE_SAVE_STAMPS = (
    ("9c0eac5bfb2fb76862c38274d3dad8fb0f5bbbf99cd4a1f41f6b2b68555dbc45", 396),	# before section 27
    ("3a71bb259f73ab6c080b6983dd56f85ae56710ddcfb988cceb8c2c5038c4bade", 396),	# before section 28
    ("59f30d7b4100869e71d9875904cfa54c2ae67a26049244c8d76d2875579564a1", 397),	# before section 29
    ("d8fbf50a0f60ca860f5969e5ccd62ecd06f0f3e582370667fca5015540d60970", 397),	# section 29's first part
    ("cbc11db6ecc490c0754d8d054047630a6ffd83b60ce65b0a9308face6629722f", 397),	# before section 30
    ("c3005288a164a00cc9881614d9484edcc314853903a9ff834be27e660b93de6d", 397),	# before section 31
    ("0c282e335dd73a63f36cda2b279661a579310be5999adbb79dfcb7cd11e7d870", 397),	# before section 32
    ("6d377bdd2c75eb871d44f8a07360f8e1901cc9609697bbdb15a693c8b8f6d244", 398),	# before section 33
    ("27bb5a689b24f25f705b0b7e49d7070e08a285bb0992d3eaa7cce70a4deaadbe", 398),	# before the arenas moved to hell
)
D3W_STAMP_LIST = ("\tstatic const char *d3wCompatibleStamps[] = {\n"
                  + "".join(f"\t\t\"{s}\",\n" for s, _ in D3W_COMPATIBLE_SAVE_STAMPS) +
                  "\t\tnullptr\n"
                  "\t};\n"
                  "\tstatic const int d3wCompatibleFileCounts[] = { "
                  + ", ".join(str(n) for _, n in D3W_COMPATIBLE_SAVE_STAMPS) + " };\n")
# A tree this script patched before, with another list: put this list in its
# place. Trees from before the file counts compared every stamp with 396.
_savegame = root / "game/gamesys/SaveGame.cpp"
_text = _savegame.read_text(encoding="utf-8", errors="surrogateescape")
_listed = re.sub(r"\tstatic const char \*d3wCompatibleStamps\[\] = \{\n.*?\t\tnullptr\n\t\};\n"
                 r"(?:\tstatic const int d3wCompatibleFileCounts\[\] = \{[^\n]*\};\n)?",
                 lambda m: D3W_STAMP_LIST, _text, count=1, flags=re.S)
_listed = _listed.replace("openQ4SaveGameCompatibilitySourceFileCount == 396 ) {",
                          "openQ4SaveGameCompatibilitySourceFileCount == d3wCompatibleFileCounts[i] ) {")
if _listed != _text:
    _savegame.write_text(_listed, encoding="utf-8", errors="surrogateescape", newline="")
    print("patched: game/gamesys/SaveGame.cpp (compatible save stamps)")
edit("game/gamesys/SaveGame.cpp",
     "\tif ( openQ4SaveGameCompatibilityStamp.Icmp( OPENQ4_SAVEGAME_COMPAT_SOURCE_HASH ) != 0 ) {\n",
     "\t// d3weapons: earlier builds of the mod's game module with the same saved data\n"
     + D3W_STAMP_LIST +
     "\tbool d3wEarlierBuild = false;\n"
     "\tfor ( int i = 0; d3wCompatibleStamps[i] != nullptr; i++ ) {\n"
     "\t\tif ( openQ4SaveGameCompatibilityStamp.Icmp( d3wCompatibleStamps[i] ) == 0 && openQ4SaveGameCompatibilitySourceFileCount == d3wCompatibleFileCounts[i] ) {\n"
     "\t\t\td3wEarlierBuild = true;\n"
     "\t\t}\n"
     "\t}\n"
     "\tif ( !d3wEarlierBuild && openQ4SaveGameCompatibilityStamp.Icmp( OPENQ4_SAVEGAME_COMPAT_SOURCE_HASH ) != 0 ) {\n")
edit("game/gamesys/SaveGame.cpp",
     "\tif ( openQ4SaveGameCompatibilitySourceFileCount != OPENQ4_SAVEGAME_COMPAT_SOURCE_FILE_COUNT ) {\n",
     "\tif ( !d3wEarlierBuild && openQ4SaveGameCompatibilitySourceFileCount != OPENQ4_SAVEGAME_COMPAT_SOURCE_FILE_COUNT ) {\n")

# 22. Saves written before section 19 can hold a NaN player_altammopercent in
#     the HUD's state. While the ammo bars are hidden (a locked or lowered
#     weapon), nothing set it again, so the HUD kept laying out AltAmmoCrop
#     from NaN and the next save, or the session's snapshot before a load,
#     failed. Hidden bars now get 0.
edit("Prey/game_player.cpp",
     "\tif ( bDisallowAmmoBars ) {\n"
     "\t\t_hud->SetStateBool( \"player_ammobar\", false);\n"
     "\t\t_hud->SetStateBool( \"player_altammobar\", false );\n"
     "\t}\n",
     "\tif ( bDisallowAmmoBars ) {\n"
     "\t\t_hud->SetStateBool( \"player_ammobar\", false);\n"
     "\t\t_hud->SetStateBool( \"player_altammobar\", false );\n"
     "\t\t// d3weapons: an older save may have left NaN here\n"
     "\t\t_hud->SetStateFloat( \"player_ammopercent\", 0.0f );\n"
     "\t\t_hud->SetStateFloat( \"player_altammopercent\", 0.0f );\n"
     "\t}\n")

# 23. Armor, for the armor pickups on Doom 3's deathmatch maps. Prey keeps
#     Doom 3's armor in the inventory (the "armor" give key, maxarmor, and the
#     player's armor 0 on every spawn) but took out the part that soaks up
#     damage. This puts it back as Doom 3 has it: armor takes
#     g_armorProtection of the damage (g_armorProtectionMP in multiplayer)
#     while it lasts, unless the damage def says noArmor. Clients get their
#     armor in the player snapshot, and the HUD gets player_armor and
#     player_armorpercent. Prey's own inventory class has no armor fields, so
#     they are added here (section 25 saves them).
edit("Prey/game_inventory.h",
     "\tint\t\t\t\t\tzoomFov;\n",
     "\tint\t\t\t\t\tzoomFov;\n"
     "\n"
     "\t// d3weapons: Doom 3's armor\n"
     "\tint\t\t\t\t\tarmor = 0;\n"
     "\tint\t\t\t\t\tmaxarmor = 100;\n")
edit("Prey/game_inventory.cpp",
     "\tzoomFov = 0;\n",
     "\tzoomFov = 0;\n"
     "\tarmor = 0;\t\t// d3weapons\n"
     "\tmaxarmor = 100;\n")
edit("Prey/game_inventory.cpp",
     "\tstoredHealth\t= dict.GetInt( \"storedHealth\", \"0\" );\n",
     "\tstoredHealth\t= dict.GetInt( \"storedHealth\", \"0\" );\n"
     "\tarmor\t\t\t= dict.GetInt( \"armor\", \"0\" );\t\t// d3weapons\n"
     "\tmaxarmor\t\t= dict.GetInt( \"maxarmor\", \"100\" );\n")
edit("Prey/game_inventory.cpp",
     "\t} else if ( !idStr::Icmpn( statname, \"ammo_\", 5 ) ) {\n\t\ti = ",
     "\t} else if ( !idStr::Icmp( statname, \"armor\" ) ) {\t// d3weapons: Doom 3's armor\n"
     "\t\tif ( armor >= maxarmor ) {\n"
     "\t\t\treturn false;\n"
     "\t\t}\n"
     "\t\tarmor = Min( armor + atoi( value ), maxarmor );\n"
     "\t} else if ( !idStr::Icmpn( statname, \"ammo_\", 5 ) ) {\n\t\ti = ")
edit("game/gamesys/SysCvar.cpp",
     "/* HUMANHEAD pdm: not used\nidCVar g_damageScale(",
     "// d3weapons: Doom 3's armor\n"
     "idCVar g_armorProtection(\t\t\t\"g_armorProtection\",\t\t\"0.3\",\t\t\tCVAR_GAME | CVAR_FLOAT | CVAR_ARCHIVE, \"armor takes this percentage of damage\" );\n"
     "idCVar g_armorProtectionMP(\t\t\t\"g_armorProtectionMP\",\t\t\"0.6\",\t\t\tCVAR_GAME | CVAR_FLOAT | CVAR_ARCHIVE, \"armor takes this percentage of damage in mp\" );\n"
     "/* HUMANHEAD pdm: not used\nidCVar g_damageScale(")
edit("game/gamesys/SysCvar.h",
     "//extern idCVar\tg_armorProtection;\t\t\t// HUMANHEAD pdm: not used\n"
     "//extern idCVar\tg_armorProtectionMP;\t\t// HUMANHEAD pdm: not used\n",
     "extern idCVar\tg_armorProtection;\t\t\t// d3weapons: used again, for Doom 3's armor\n"
     "extern idCVar\tg_armorProtectionMP;\n")
edit("game/Player.cpp",
     "#if HUMANHEAD // HUMANHEAD CJR:  No armor in Prey\n"
     "\tarmorSave = 0;\n"
     "#else /*\n",
     "#if HUMANHEAD // HUMANHEAD CJR:  No armor in Prey\n"
     "\t// d3weapons: Doom 3's armor, for its deathmatch maps' armor pickups\n"
     "\tarmorSave = 0;\n"
     "\tif ( !damageDef->GetBool( \"noArmor\" ) && inventory.armor > 0 && damage > 0 ) {\n"
     "\t\tfloat armor_protection = gameLocal.isMultiplayer ? g_armorProtectionMP.GetFloat() : g_armorProtection.GetFloat();\n"
     "\t\tarmorSave = static_cast<int>( ceil( damage * armor_protection ) );\n"
     "\t\tif ( armorSave >= inventory.armor ) {\n"
     "\t\t\tarmorSave = inventory.armor;\n"
     "\t\t}\n"
     "\t\tif ( armorSave >= damage ) {\n"
     "\t\t\tarmorSave = damage - 1;\n"
     "\t\t\tdamage = 1;\n"
     "\t\t} else {\n"
     "\t\t\tdamage -= armorSave;\n"
     "\t\t}\n"
     "\t}\n"
     "#else /*\n")
edit("game/Player.cpp",
     "/* HUMANHEAD aob: we have no armour\n",
     "\t// d3weapons: the armor that soaked up part of the damage is used up\n"
     "\tif ( armorSave > 0 ) {\n"
     "\t\tinventory.armor -= armorSave;\n"
     "\t}\n"
     "\n"
     "/* HUMANHEAD aob: we have no armour\n")
edit("Prey/game_player.cpp",
     "\tmsg.WriteShort(inventory.maxHealth); //rww - since maxhealth can go above 100 in mp now\n",
     "\tmsg.WriteShort(inventory.maxHealth); //rww - since maxhealth can go above 100 in mp now\n"
     "\tmsg.WriteShort( inventory.armor );\t// d3weapons\n")
edit("Prey/game_player.cpp",
     "\tinventory.maxHealth = msg.ReadShort(); //rww - since maxhealth can go above 100 in mp now\n",
     "\tinventory.maxHealth = msg.ReadShort(); //rww - since maxhealth can go above 100 in mp now\n"
     "\tinventory.armor = msg.ReadShort();\t// d3weapons\n")
edit("Prey/game_player.cpp",
     "\t_hud->SetStateInt( \"player_maxhealth\", inventory.maxHealth ); //rww\n",
     "\t_hud->SetStateInt( \"player_maxhealth\", inventory.maxHealth ); //rww\n"
     "\t// d3weapons: Doom 3's armor\n"
     "\t_hud->SetStateInt( \"player_armor\", inventory.armor );\n"
     "\t_hud->SetStateFloat( \"player_armorpercent\", inventory.maxarmor > 0 ? idMath::ClampFloat( 0.0f, 1.0f, static_cast<float>( inventory.armor ) / inventory.maxarmor ) : 0.0f );\n")

# 24. "give armor" and "give all" fill the armor, as in Doom 3. Prey had
#     compiled that part of the give command out along with armor itself.
edit("game/gamesys/SysCmds.cpp",
     "#ifndef HUMANHEAD\t// HUMANHEAD pdm: not used\n"
     "/*\n"
     "\tif ( give_all || idStr::Icmp( name, \"armor\" ) == 0 ) {\n",
     "\t// d3weapons: Doom 3's armor\n"
     "\tif ( give_all || idStr::Icmp( name, \"armor\" ) == 0 ) {\n"
     "\t\tplayer->inventory.armor = player->inventory.maxarmor;\n"
     "\t\tif ( !give_all ) {\n"
     "\t\t\tdeclManager->SetInsideLevelLoad( wasInside );\n"
     "\t\t\treturn;\n"
     "\t\t}\n"
     "\t}\n"
     "\n"
     "#ifndef HUMANHEAD\t// HUMANHEAD pdm: not used\n"
     "/*\n"
     "\tif ( give_all || idStr::Icmp( name, \"armor\" ) == 0 ) {\n")

# 25. Armor in singleplayer: on the HUD, through saves and to the next level.
#     The armor bar is a gui of its own (guis/d3w_armor.gui), drawn over the
#     HUD in singleplayer and multiplayer; a save holds the HUD's windows, and
#     this keeps them Prey's. The saved inventory holds armor and its limit,
#     so saves of earlier builds don't load (section 21's list is empty).
#     Level changes carry armor in the persistent player info, as Doom 3 does.
edit("Prey/game_player.cpp",
     "\telse {\n"
     "\t\t_hud->Redraw( gameLocal.realClientTime );\n"
     "\t}\n",
     "\telse {\n"
     "\t\t_hud->Redraw( gameLocal.realClientTime );\n"
     "\n"
     "\t\t// d3weapons: Doom 3's armor, in a gui of its own so that saves don't hold it\n"
     "\t\tidUserInterface *d3wArmorGui = uiManager->FindGui( \"guis/d3w_armor.gui\", true, false, true );\n"
     "\t\tif ( d3wArmorGui ) {\n"
     "\t\t\td3wArmorGui->SetStateInt( \"player_armor\", inventory.armor );\n"
     "\t\t\td3wArmorGui->SetStateFloat( \"player_armorpercent\", inventory.maxarmor > 0 ? idMath::ClampFloat( 0.0f, 1.0f, static_cast<float>( inventory.armor ) / inventory.maxarmor ) : 0.0f );\n"
     "\t\t\td3wArmorGui->SetStateBool( \"showhealth\", _hud->GetStateBool( \"showhealth\" ) );\n"
     "\t\t\td3wArmorGui->StateChanged( gameLocal.realClientTime );\n"
     "\t\t\td3wArmorGui->Redraw( gameLocal.realClientTime );\n"
     "\t\t}\n"
     "\t}\n")
edit("Prey/game_inventory.cpp",
     "\tsavefile->WriteInt( zoomFov );\n",
     "\tsavefile->WriteInt( zoomFov );\n"
     "\tsavefile->WriteInt( armor );\t\t// d3weapons\n"
     "\tsavefile->WriteInt( maxarmor );\n")
edit("Prey/game_inventory.cpp",
     "\tsavefile->ReadInt( zoomFov );\n",
     "\tsavefile->ReadInt( zoomFov );\n"
     "\tsavefile->ReadInt( armor );\t\t// d3weapons\n"
     "\tsavefile->ReadInt( maxarmor );\n")
edit("Prey/game_inventory.cpp",
     "\tdict.SetInt( \"maxhealth\", maxHealth);\n",
     "\tdict.SetInt( \"maxhealth\", maxHealth);\n"
     "\tdict.SetInt( \"armor\", armor );\t// d3weapons: carried to the next level\n")

# 26. Doom 3's powerups: berserk, invisibility and the megahealth, for the
#     deathmatch maps' powerup items ("inv_berserk" and "inv_invisibility" in
#     seconds, "inv_megahealth" in health) and "give berserk", "give invis",
#     "give megahealth". The rules are in game/src/d3w_powerups.cpp (a new
#     source file: configure the build after patching). The inventory keeps
#     them, so saves of earlier builds don't load.
edit("Prey/game_inventory.h",
     "\n\nclass hhInventory : public idInventory {\n",
     "\n\n// d3weapons: Doom 3's powerups (its Player.h), and what berserk changes\n"
     "enum {\n"
     "\tD3W_BERSERK = 0,\n"
     "\tD3W_INVISIBILITY,\n"
     "\tD3W_MEGAHEALTH,\t\t// never on: it only sets health\n"
     "\tD3W_MAX_POWERUPS\n"
     "};\n"
     "enum {\n"
     "\tD3W_SPEED = 0,\n"
     "\tD3W_PROJECTILE_DAMAGE,\n"
     "\tD3W_MELEE_DAMAGE,\n"
     "\tD3W_MELEE_DISTANCE\n"
     "};\n"
     "\n"
     "class hhInventory : public idInventory {\n")
edit("Prey/game_inventory.h",
     "\tint\t\t\t\t\tmaxarmor = 100;\n",
     "\tint\t\t\t\t\tmaxarmor = 100;\n"
     "\t// d3weapons: Doom 3's powerups: those on, and when each runs out\n"
     "\tint\t\t\t\t\tpowerups = 0;\n"
     "\tint\t\t\t\t\tpowerupEndTime[ D3W_MAX_POWERUPS ] = {};\n")
edit("Prey/game_inventory.cpp",
     "\tarmor = 0;\t\t// d3weapons\n\tmaxarmor = 100;\n",
     "\tarmor = 0;\t\t// d3weapons\n\tmaxarmor = 100;\n"
     "\tpowerups = 0;\n"
     "\tmemset( powerupEndTime, 0, sizeof( powerupEndTime ) );\n")
edit("Prey/game_inventory.cpp",
     "\tsavefile->WriteInt( maxarmor );\n",
     "\tsavefile->WriteInt( maxarmor );\n"
     "\tsavefile->WriteInt( powerups );\n"
     "\tfor ( int i = 0; i < D3W_MAX_POWERUPS; i++ ) {\n"
     "\t\tsavefile->WriteInt( powerupEndTime[ i ] );\n"
     "\t}\n")
edit("Prey/game_inventory.cpp",
     "\tsavefile->ReadInt( maxarmor );\n",
     "\tsavefile->ReadInt( maxarmor );\n"
     "\tsavefile->ReadInt( powerups );\n"
     "\tfor ( int i = 0; i < D3W_MAX_POWERUPS; i++ ) {\n"
     "\t\tsavefile->ReadInt( powerupEndTime[ i ] );\n"
     "\t}\n")
edit("Prey/game_inventory.cpp",
     "\t} else if ( !idStr::Icmp( statname, \"armor\" ) ) {\t// d3weapons: Doom 3's armor\n",
     "\t} else if ( !idStr::Icmp( statname, \"berserk\" ) ) {\t// d3weapons: Doom 3's powerups, for \"value\" seconds\n"
     "\t\treturn owner->GivePowerUp( D3W_BERSERK, SEC2MS( atof( value ) ) );\n"
     "\t} else if ( !idStr::Icmp( statname, \"invisibility\" ) ) {\n"
     "\t\treturn owner->GivePowerUp( D3W_INVISIBILITY, SEC2MS( atof( value ) ) );\n"
     "\t} else if ( !idStr::Icmp( statname, \"megahealth\" ) ) {\t// d3weapons: health straight to \"value\"\n"
     "\t\treturn owner->GiveMegaHealth( atoi( value ) );\n"
     "\t} else if ( !idStr::Icmp( statname, \"armor\" ) ) {\t// d3weapons: Doom 3's armor\n")
edit("game/Player.h",
     "\tvoid\t\t\t\t\tGiveItem( const char *name );\n",
     "\tvoid\t\t\t\t\tGiveItem( const char *name );\n"
     "\t// d3weapons: Doom 3's powerups (d3w_powerups.cpp)\n"
     "\tbool\t\t\t\t\tGivePowerUp( int powerup, int msec );\n"
     "\tbool\t\t\t\t\tGiveMegaHealth( int amount );\n"
     "\tvoid\t\t\t\t\tClearPowerup( int i );\n"
     "\tvoid\t\t\t\t\tClearPowerUps( void );\n"
     "\tbool\t\t\t\t\tPowerUpActive( int powerup ) const;\n"
     "\tfloat\t\t\t\t\tPowerUpModifier( int type ) const;\n"
     "\tvoid\t\t\t\t\tWritePowerUpsToSnapshot( idBitMsgDelta &msg ) const;\n"
     "\tvoid\t\t\t\t\tReadPowerUpsFromSnapshot( const idBitMsgDelta &msg );\n"
     "\tvoid\t\t\t\t\tUpdatePowerUpShaders( void );\n"
     "\tvoid\t\t\t\t\tUpdatePowerUps( void );\n")
powerups_src = pathlib.Path(__file__).resolve().parent / "src" / "d3w_powerups.cpp"
powerups_dst = root / "Prey" / "d3w_powerups.cpp"
if not powerups_dst.exists() or powerups_dst.read_bytes() != powerups_src.read_bytes():
    powerups_dst.write_bytes(powerups_src.read_bytes())
    print("copied: Prey/d3w_powerups.cpp")
else:
    print("skip (already applied): Prey/d3w_powerups.cpp")
edit("Prey/game_player.cpp",
     "void hhPlayer::Think( void ) {\n\trenderEntity_t *headRenderEnt;\n\n\tUpdatePossession();\n",
     "void hhPlayer::Think( void ) {\n\trenderEntity_t *headRenderEnt;\n\n\tUpdatePossession();\n"
     "\n\tUpdatePowerUps();\t// d3weapons: Doom 3's powerups\n")
edit("Prey/game_player.cpp",
     "void hhPlayer::ClientPredictionThink( void ) {\n",
     "void hhPlayer::ClientPredictionThink( void ) {\n"
     "\tif ( gameLocal.isNewFrame ) {\n"
     "\t\tUpdatePowerUps();\t// d3weapons: Doom 3's powerups\n"
     "\t}\n")
edit("Prey/game_player.cpp",
     "void hhPlayer::Killed( idEntity *inflictor, idEntity *attacker, int damage, const idVec3 &dir, int location ) {\n"
     "\t//you only die once\n\tif( AI_DEAD ) {\n\t\treturn;\n\t}\n",
     "void hhPlayer::Killed( idEntity *inflictor, idEntity *attacker, int damage, const idVec3 &dir, int location ) {\n"
     "\t//you only die once\n\tif( AI_DEAD ) {\n\t\treturn;\n\t}\n"
     "\tClearPowerUps();\t// d3weapons\n")
edit("Prey/game_player.cpp",
     "void hhPlayer::Damage( idEntity *inflictor, idEntity *attacker, const idVec3 &dir,\n"
     "\t\t\t\t\t   const char *damageDefName, const float damageScale, const int location ) {\n",
     "void hhPlayer::Damage( idEntity *inflictor, idEntity *attacker, const idVec3 &dir,\n"
     "\t\t\t\t\t   const char *damageDefName, const float damageScale, const int location ) {\n"
     "\t// d3weapons: berserk shrugs off monsters, as in Doom 3\n"
     "\tif ( attacker && attacker->IsType( idAI::Type ) && PowerUpActive( D3W_BERSERK ) ) {\n"
     "\t\treturn;\n"
     "\t}\n")
edit("Prey/game_player.cpp",
     "\tmsg.WriteShort( inventory.armor );\t// d3weapons\n",
     "\tmsg.WriteShort( inventory.armor );\t// d3weapons\n"
     "\tWritePowerUpsToSnapshot( msg );\t// d3weapons\n")
edit("Prey/game_player.cpp",
     "\tinventory.armor = msg.ReadShort();\t// d3weapons\n",
     "\tinventory.armor = msg.ReadShort();\t// d3weapons\n"
     "\tReadPowerUpsFromSnapshot( msg );\t// d3weapons\n")
edit("game/Player.cpp",
     "\tphysicsObj.SetSpeed( speed, pm_crouchspeed.GetFloat() );\n",
     "\tspeed *= PowerUpModifier( D3W_SPEED );\t// d3weapons: Doom 3's berserk\n"
     "\tphysicsObj.SetSpeed( speed, pm_crouchspeed.GetFloat() );\n")
edit("game/Player.cpp",
     "void idPlayer::DamageFeedback( idEntity *victim, idEntity *inflictor, int &damage ) {\n\tassert( !gameLocal.isClient );\n",
     "void idPlayer::DamageFeedback( idEntity *victim, idEntity *inflictor, int &damage ) {\n\tassert( !gameLocal.isClient );\n"
     "\t// d3weapons: Doom 3's berserk (its DamageFeedback scales by the SPEED modifier)\n"
     "\tdamage = static_cast<int>( damage * PowerUpModifier( D3W_SPEED ) );\n")
edit("Prey/prey_projectile.cpp",
     "\t\t\t\tentHit->Damage( this, killer, dir, damage, damageScale, CLIPMODEL_ID_TO_JOINT_HANDLE(collision->c.id) );\n",
     "\t\t\t\t// d3weapons: Doom 3's berserk: 30x melee, 2x shots that hit an actor\n"
     "\t\t\t\tif ( killer && killer->IsType( idPlayer::Type ) ) {\n"
     "\t\t\t\t\tconst bool d3wMelee = spawnArgs.GetBool( \"d3w_melee\" );\n"
     "\t\t\t\t\tif ( d3wMelee || entHit->IsType( idActor::Type ) ) {\n"
     "\t\t\t\t\t\tdamageScale *= static_cast<idPlayer *>( killer )->PowerUpModifier( d3wMelee ? D3W_MELEE_DAMAGE : D3W_PROJECTILE_DAMAGE );\n"
     "\t\t\t\t\t}\n"
     "\t\t\t\t}\n"
     "\t\t\t\tentHit->Damage( this, killer, dir, damage, damageScale, CLIPMODEL_ID_TO_JOINT_HANDLE(collision->c.id) );\n")
edit("Prey/prey_projectile.cpp",
     "\tfuse\t\t\t\t= spawnArgs.GetFloat( \"fuse\" );\n",
     "\tfuse\t\t\t\t= spawnArgs.GetFloat( \"fuse\" );\n"
     "\t// d3weapons: Doom 3's berserk doubles melee reach\n"
     "\tif ( spawnArgs.GetBool( \"d3w_melee\" ) && owner.GetEntity() && owner.GetEntity()->IsType( idPlayer::Type ) ) {\n"
     "\t\tfuse *= static_cast<idPlayer *>( owner.GetEntity() )->PowerUpModifier( D3W_MELEE_DISTANCE );\n"
     "\t}\n")
edit("Prey/game_playerview.h",
     "\tvoid\t\t\t\tSpiritVision( idUserInterface *hud, const renderView_t *view );\n",
     "\tvoid\t\t\t\tSpiritVision( idUserInterface *hud, const renderView_t *view );\n"
     "\tvoid\t\t\t\tD3wBerserkVision( idUserInterface *hud, const renderView_t *view );\t// d3weapons\n")
edit("Prey/game_playerview.cpp",
     "\t\t} else if ( ((hhPlayer *)player)->IsSpiritWalking() ) {\n\t\t\tSpiritVision( hud, view );\n\t\t} else {\n",
     "\t\t} else if ( ((hhPlayer *)player)->IsSpiritWalking() ) {\n\t\t\tSpiritVision( hud, view );\n"
     "\t\t} else if ( player->PowerUpActive( D3W_BERSERK ) ) {\n\t\t\tD3wBerserkVision( hud, view );\t// d3weapons\n"
     "\t\t} else {\n")
edit("Prey/game_playerview.cpp",
     "//------------------------------------------------------\n// SpiritVision\n",
     "//------------------------------------------------------\n"
     "// D3wBerserkVision\n"
     "//\td3weapons: Doom 3's berserk view (idPlayerView::BerserkVision). The view\n"
     "//\tgoes through _scratch, which the berserk overlay in SingleView smears.\n"
     "//------------------------------------------------------\n"
     "void hhPlayerView::D3wBerserkVision( idUserInterface *hud, const renderView_t *view ) {\n"
     "\tint captureWidth = SCREEN_WIDTH;\n"
     "\tint captureHeight = SCREEN_HEIGHT;\n"
     "\tbool forceCaptureDimensions = false;\n"
     "\tHH_GetMotionBlurCaptureSize( view, captureWidth, captureHeight, forceCaptureDimensions );\n"
     "\n"
     "\tRENDER_DEMO_VIEWRENDER(view, this);\n"
     "\trenderSystem->CropRenderSize( captureWidth, captureHeight, false, forceCaptureDimensions );\n"
     "\tSingleView( hud, view );\n"
     "\trenderSystem->CaptureRenderToImage( \"_scratch\" );\n"
     "\trenderSystem->UnCrop();\n"
     "\tRENDER_DEMO_VIEWRENDER_END();\n"
     "\n"
     "\trenderSystem->SetColor4( 1.0f, 1.0f, 1.0f, 1.0f );\n"
     "\trenderSystem->DrawStretchPic( 0, 0, SCREEN_WIDTH, SCREEN_HEIGHT, 0, 1, 1, 0, scratchMaterial );\n"
     "}\n"
     "\n"
     "//------------------------------------------------------\n// SpiritVision\n")
edit("Prey/game_playerview.cpp",
     "\t\trenderSystem->DrawStretchPic(0, 0, 640, 480, 0, 1, 1, 0, hurtMaterial);\n\t}\n}\n",
     "\t\trenderSystem->DrawStretchPic(0, 0, 640, 480, 0, 1, 1, 0, hurtMaterial);\n\t}\n"
     "\n"
     "\t// d3weapons: Doom 3's berserk overlay, fading over its last 10 seconds\n"
     "\tif ( player->PowerUpActive( D3W_BERSERK ) ) {\n"
     "\t\tconst int berserkTime = player->inventory.powerupEndTime[ D3W_BERSERK ] - gameLocal.time;\n"
     "\t\tconst char *berserkName = player->spawnArgs.GetString( \"mtr_d3w_berserk\" );\n"
     "\t\tconst idMaterial *berserkMaterial = berserkName[0] ? declManager->FindMaterial( berserkName, false ) : NULL;\n"
     "\t\tif ( berserkTime > 0 && berserkMaterial ) {\n"
     "\t\t\t// red, over part of the view (textures/decals/d3w_berserkview)\n"
     "\t\t\trenderSystem->SetColor4( 1.0f, 0.4f, 0.4f, 0.55f * ( berserkTime < 10000 ? berserkTime / 10000.0f : 1.0f ) );\n"
     "\t\t\trenderSystem->DrawStretchPic( 0.0f, 0.0f, 640.0f, 480.0f, 0.0f, 0.0f, 1.0f, 1.0f, berserkMaterial );\n"
     "\t\t}\n"
     "\t}\n"
     "}\n")
edit("game/gamesys/SysCmds.cpp",
     "\t// d3weapons: Doom 3's armor\n"
     "\tif ( give_all || idStr::Icmp( name, \"armor\" ) == 0 ) {\n",
     "\t// d3weapons: Doom 3's powerups (\"give all\" leaves them out, as in Doom 3)\n"
     "\tif ( idStr::Icmp( name, \"berserk\" ) == 0 || idStr::Icmp( name, \"invis\" ) == 0 || idStr::Icmp( name, \"invisibility\" ) == 0 ) {\n"
     "\t\tplayer->GivePowerUp( idStr::Icmp( name, \"berserk\" ) == 0 ? D3W_BERSERK : D3W_INVISIBILITY, SEC2MS( 30.0f ) );\n"
     "\t\tdeclManager->SetInsideLevelLoad( wasInside );\n"
     "\t\treturn;\n"
     "\t}\n"
     "\tif ( idStr::Icmp( name, \"megahealth\" ) == 0 ) {\n"
     "\t\tplayer->GiveMegaHealth( 200 );\n"
     "\t\tdeclManager->SetInsideLevelLoad( wasInside );\n"
     "\t\treturn;\n"
     "\t}\n"
     "\n"
     "\t// d3weapons: Doom 3's armor\n"
     "\tif ( give_all || idStr::Icmp( name, \"armor\" ) == 0 ) {\n")

# 27. Multiplayer clients.
#     - A client learned which weapons it holds from a 16-bit field
#       (idPlayer::WritePlayerStateToSnapshot), which dropped the Doom 3
#       weapons in slots 16-27. The client's weapon bar left them out, the
#       client never raised berserk's fists, and the server warned about the
#       overflow on every snapshot. The field now has MAX_WEAPONS bits.
#     - A client raises a weapon only once its world model entity has arrived
#       (hhPlayer::UpdateWeapon), and the server sends that entity only while
#       the client can see it. A weapon with no world model (Doom 3's fists)
#       left the entity hidden at the map's origin, unbound, so it seldom
#       arrived, and a client never raised the fists. It is bound to the
#       owner now, which keeps it in the owner's view.
#     - Aiming at a player shows their name and turns the crosshair red. An
#       invisible enemy's name stays hidden, as Doom 3 names no enemies in
#       deathmatch, and an invisible player leaves the crosshair as it is.
#       Teammates in Team DM still see each other's names.
edit("game/Player.cpp",
     "\tmsg.WriteShort( inventory.weapons );\n",
     "\tmsg.WriteBits( inventory.weapons, MAX_WEAPONS );\t// d3weapons: was WriteShort, too narrow for the Doom 3 slots\n")
edit("game/Player.cpp",
     "\tinventory.weapons = msg.ReadShort();\n",
     "\tinventory.weapons = msg.ReadBits( MAX_WEAPONS );\t// d3weapons: was ReadShort\n")
edit("Prey/game_player.cpp",
     "\tif ( MPAim != -1 && gameLocal.entities[ MPAim ]\n"
     "\t\t\t&& gameLocal.entities[ MPAim ]->IsType( idPlayer::Type ) ) {\n",
     "\tif ( MPAim != -1 && gameLocal.entities[ MPAim ]\n"
     "\t\t\t&& gameLocal.entities[ MPAim ]->IsType( idPlayer::Type )\n"
     "\t\t\t// d3weapons: an invisible player's name shows to teammates only\n"
     "\t\t\t&& ( !static_cast< idPlayer * >( gameLocal.entities[ MPAim ] )->PowerUpActive( D3W_INVISIBILITY )\n"
     "\t\t\t\t|| ( gameLocal.gameType == GAME_TDM && static_cast< idPlayer * >( gameLocal.entities[ MPAim ] )->team == team ) ) ) {\n")
edit("Prey/prey_baseweapons.cpp",
     "\t\ttargeting = ( ent && ent->fl.takedamage && !(ent->IsType( hhDoor::Type ) || ent->IsType( hhModelDoor::Type ) || ent->IsType( hhConsole::Type ) ) );\n",
     "\t\ttargeting = ( ent && ent->fl.takedamage && !(ent->IsType( hhDoor::Type ) || ent->IsType( hhModelDoor::Type ) || ent->IsType( hhConsole::Type ) ) );\n"
     "\t\t// d3weapons: an invisible player leaves the crosshair as it is\n"
     "\t\tif ( targeting && ent->IsType( idPlayer::Type ) && static_cast<idPlayer *>( ent )->PowerUpActive( D3W_INVISIBILITY ) ) {\n"
     "\t\t\ttargeting = false;\n"
     "\t\t}\n")
edit("Prey/prey_baseweapons.cpp",
     "\t\t\tworldModelRenderEntity->suppressShadowInLightID = LIGHTID_VIEW_MUZZLE_FLASH + owner->entityNumber;\n"
     "\t\t}\n"
     "\t} else {\n"
     "\t\tent->SetModel( \"\" );\n"
     "\t\tent->Hide();\n"
     "\t}\n",
     "\t\t\tworldModelRenderEntity->suppressShadowInLightID = LIGHTID_VIEW_MUZZLE_FLASH + owner->entityNumber;\n"
     "\t\t}\n"
     "\t} else {\n"
     "\t\tent->SetModel( \"\" );\n"
     "\t\tent->Hide();\n"
     "\t\t// d3weapons: kept with the owner, so the server sends it to clients,\n"
     "\t\t// which wait for it before they raise the weapon (Doom 3's fists)\n"
     "\t\tif ( owner.GetEntity() ) {\n"
     "\t\t\tent->Bind( owner.GetEntity(), true );\n"
     "\t\t\tent->GetPhysics()->SetOrigin( vec3_origin );\n"
     "\t\t\tent->GetPhysics()->SetAxis( mat3_identity );\n"
     "\t\t}\n"
     "\t}\n")

# 28. Doom 3's exploding barrels and air tanks on the deathmatch maps
#     (game/src/d3w_explodingbarrel.cpp, the spawnclass d3wExplodingBarrel).
#     Prey dropped idExplodingBarrel, so the maps' barrels were plain
#     moveables. A new source file: configure the build after patching. It
#     has save code, so the save hash changes: section 21 lists the build
#     before it.
barrel_src = pathlib.Path(__file__).resolve().parent / "src" / "d3w_explodingbarrel.cpp"
barrel_dst = root / "Prey" / "d3w_explodingbarrel.cpp"
if not barrel_dst.exists() or barrel_dst.read_bytes() != barrel_src.read_bytes():
    barrel_dst.write_bytes(barrel_src.read_bytes())
    print("copied: Prey/d3w_explodingbarrel.cpp")
else:
    print("skip (already applied): Prey/d3w_explodingbarrel.cpp")

# 29. Doom 3's monsters (monsters.py) spawn as plain idAI, which Prey's own
#     monsters don't use: they run hhMonsterAI::Think. Prey took the enemy
#     update out of idAI::Think, so a plain idAI never saw its enemy
#     (AI_ENEMY_VISIBLE), and Doom 3's gunmen and fireball throwers never
#     fired. Put it back. AI.cpp has save code: section 21 lists the build
#     before it.
edit("game/ai/AI.cpp",
     "                                // HUMANHEAD JRM\n\t\t\t\t//UpdateEnemyPosition();\n",
     "\t\t\t\t// d3weapons: a plain idAI (Doom 3's monsters) sees its enemy again\n\t\t\t\tUpdateEnemyPosition();\n",
     count=4)
#     Prey's anims send "launch_missile" to <attackMissileEx>, which only
#     hhMonsterAI answers, so a plain idAI never fired: send it Doom 3's
#     attackMissile with the joint (the line's first word) instead.
edit("Prey/game_anim.cpp",
     "\t\tcase FC_LAUNCHMISSILE: { // JRM: changed to AttackMissileEx (so we can pass in projectile)\n"
     "\t\t\tent->ProcessEvent( &MA_AttackMissileEx, command.string->c_str(),0 );\n",
     "\t\tcase FC_LAUNCHMISSILE: { // JRM: changed to AttackMissileEx (so we can pass in projectile)\n"
     "\t\t\t// d3weapons: a plain idAI (Doom 3's monsters) has no attackMissileEx:\n"
     "\t\t\t// launch from the joint, as Doom 3 does\n"
     "\t\t\tif ( !ent->RespondsTo( MA_AttackMissileEx ) ) {\n"
     "\t\t\t\tidStr joint;\n"
     "\t\t\t\tfor ( const char *c = command.string->c_str(); *c; c++ ) {\n"
     "\t\t\t\t\tif ( *c != ' ' && *c != '\\t' ) {\n"
     "\t\t\t\t\t\tjoint.Append( *c );\n"
     "\t\t\t\t\t} else if ( joint.Length() ) {\n"
     "\t\t\t\t\t\tbreak;\n"
     "\t\t\t\t\t}\n"
     "\t\t\t\t}\n"
     "\t\t\t\tent->ProcessEvent( &AI_AttackMissile, joint.c_str() );\n"
     "\t\t\t\treturn( true );\n"
     "\t\t\t}\n"
     "\t\t\tent->ProcessEvent( &MA_AttackMissileEx, command.string->c_str(),0 );\n")
#     Prey emptied idProjectile::Create, and it isn't virtual: idAI's own
#     projectiles (Doom 3's monsters', hhProjectile defs) never got an owner,
#     so they hit the monster that fired them. Create them as hhProjectiles.
edit("game/ai/AI.cpp",
     "\tprojectile.GetEntity()->Create( this, pos, dir );\n\n\treturn projectile.GetEntity();\n",
     "\tif ( projectile.GetEntity()->IsType( hhProjectile::Type ) ) {\t// d3weapons: Prey's own Create\n"
     "\t\tstatic_cast<hhProjectile *>( projectile.GetEntity() )->Create( this, pos, dir );\n"
     "\t} else {\n"
     "\t\tprojectile.GetEntity()->Create( this, pos, dir );\n"
     "\t}\n\n\treturn projectile.GetEntity();\n")

# 30. Doom 3's pinky and hell knight are too big for aas48 and walk on aas96,
#     which Prey's maps have in some places only, or not at all. Where their
#     own AAS has no area at their spawn spot, they walk on the AAS that
#     "d3w_aas_fallback" names (monsters.py sets aas48) instead. The choice is
#     kept in their spawnArgs ("d3w_aas_smaller"), so a save restores it. AI.cpp
#     has save code: section 21 lists the build before it.
edit("game/ai/AI.cpp",
     "\tspawnArgs.GetString( \"use_aas\", NULL, use_aas );\n"
     "\taas = gameLocal.GetAAS( use_aas );\n"
     "\tif ( aas ) {\n"
     "\t\tconst idAASSettings *settings = aas->GetSettings();\n"
     "\t\tif ( settings ) {\n"
     "\t\t\tif ( !ValidForBounds( settings, physicsObj.GetBounds() ) ) {\n",
     "\tspawnArgs.GetString( \"use_aas\", NULL, use_aas );\n"
     "\taas = gameLocal.GetAAS( use_aas );\n"
     "\t// d3weapons: a Doom 3 monster too big for aas48 walks on its fallback AAS\n"
     "\t// where the map's AAS for its size has no area at its spawn spot\n"
     "\tbool d3wSmaller = spawnArgs.GetBool( \"d3w_aas_smaller\" );\n"
     "\tif ( !d3wSmaller && spawnArgs.FindKey( \"d3w_aas_fallback\" ) ) {\n"
     "\t\tif ( !aas || !aas->GetSettings() || !PointReachableAreaNum( physicsObj.GetOrigin() ) ) {\n"
     "\t\t\tidStr fallbackName = spawnArgs.GetString( \"d3w_aas_fallback\" );\n"
     "\t\t\tidAAS *fallback = gameLocal.GetAAS( fallbackName.c_str() );\n"
     "\t\t\tif ( fallback && fallback->GetSettings() ) {\n"
     "\t\t\t\taas = fallback;\n"
     "\t\t\t\tspawnArgs.Set( \"use_aas\", fallbackName.c_str() );\n"
     "\t\t\t\tspawnArgs.SetBool( \"d3w_aas_smaller\", true );\n"
     "\t\t\t\td3wSmaller = true;\n"
     "\t\t\t}\n"
     "\t\t}\n"
     "\t}\n"
     "\tif ( aas ) {\n"
     "\t\tconst idAASSettings *settings = aas->GetSettings();\n"
     "\t\tif ( settings ) {\n"
     "\t\t\t// d3weapons: the fallback AAS is smaller than the monster\n"
     "\t\t\tif ( !d3wSmaller && !ValidForBounds( settings, physicsObj.GetBounds() ) ) {\n")

# 31. A script thread that waits in a multi-frame event (waitAction, waitMove:
#     Doom 3's monster scripts use them all the time) still holds that call's
#     arguments on its local stack, and pushing them doesn't raise the stack's
#     high-water mark. openPR06's save checks refused such a thread ("invalid
#     max local stack byte count"), so a save made while a Doom 3 monster
#     fought didn't load. The mark is only statistics: raise it on load.
#     Script_Interpreter.cpp has save code: section 21 lists the build before.
edit("game/script/Script_Interpreter.cpp",
     "\tsavefile->ReadInt( maxLocalstackUsed );\n"
     "\tif ( maxLocalstackUsed < localstackUsed || maxLocalstackUsed > LOCALSTACK_SIZE ) {\n",
     "\tsavefile->ReadInt( maxLocalstackUsed );\n"
     "\t// d3weapons: a thread waiting in a multi-frame event holds its pushed\n"
     "\t// arguments above the high-water mark, which counts only function locals\n"
     "\tif ( maxLocalstackUsed >= 0 && maxLocalstackUsed < localstackUsed ) {\n"
     "\t\tmaxLocalstackUsed = localstackUsed;\n"
     "\t}\n"
     "\tif ( maxLocalstackUsed < localstackUsed || maxLocalstackUsed > LOCALSTACK_SIZE ) {\n")

# 32. Hell portals (game/src/d3w_hellportal.cpp, hellportals.py, bake.py):
#     the build bakes Doom 3 arenas into Prey's singleplayer maps, behind
#     Prey's own portals, where the player earns the Doom 3 weapons. A save
#     made before a trip was baked into its map has one area fewer (the
#     arena is one area, the last) and lacks the trip's entities: it loads,
#     and the trip is spawned from the map. A new source file: configure the
#     build after patching. It has save code: section 21 lists the build
#     before it.
portal_src = pathlib.Path(__file__).resolve().parent / "src" / "d3w_hellportal.cpp"
portal_dst = root / "Prey" / "d3w_hellportal.cpp"
if not portal_dst.exists() or portal_dst.read_bytes() != portal_src.read_bytes():
    portal_dst.write_bytes(portal_src.read_bytes())
    print("copied: Prey/d3w_hellportal.cpp")
else:
    print("skip (already applied): Prey/d3w_hellportal.cpp")
edit("game/Game_local.cpp",
     "bool idGameLocal::InitFromSaveGame( const char *mapName, idRenderWorld *renderWorld, idSoundWorld *soundWorld, idFile *saveGameFile ) {\n",
     "// d3weapons: hell portals (d3w_hellportal.cpp)\n"
     "bool D3W_HellPortalBaked( void );\n"
     "void D3W_HellPortalAfterLoad( void );\n"
     "\n"
     "bool idGameLocal::InitFromSaveGame( const char *mapName, idRenderWorld *renderWorld, idSoundWorld *soundWorld, idFile *saveGameFile ) {\n")
edit("game/Game_local.cpp",
     "\tsavegame.ReadInt( num );\n"
     "\tif ( num ) {\n"
     "\t\tif ( num != gameRenderWorld->NumAreas() ) {\n"
     "\t\t\tsavegame.Error( \"idGameLocal::InitFromSaveGame: number of areas in map differs from save game.\" );\n"
     "\t\t}\n"
     "\n"
     "\t\tlocationEntities = new idLocationEntity *[ num ];\n",
     "\tsavegame.ReadInt( num );\n"
     "\tif ( num ) {\n"
     "\t\t// d3weapons: a save from before a hell portal's arena was baked into\n"
     "\t\t// this map has one area fewer, the arena's, which comes last\n"
     "\t\tconst bool d3wBakedSince = num == gameRenderWorld->NumAreas() - 1 && D3W_HellPortalBaked();\n"
     "\t\tif ( num != gameRenderWorld->NumAreas() && !d3wBakedSince ) {\n"
     "\t\t\tsavegame.Error( \"idGameLocal::InitFromSaveGame: number of areas in map differs from save game.\" );\n"
     "\t\t}\n"
     "\n"
     "\t\tlocationEntities = new idLocationEntity *[ gameRenderWorld->NumAreas() ];\n"
     "\t\tmemset( locationEntities, 0, gameRenderWorld->NumAreas() * sizeof( *locationEntities ) );\n")
edit("game/Game_local.cpp",
     "\tgamestate = GAMESTATE_ACTIVE;\n\n\tplayTimeStart = gameLocal.time; // HUMANHEAD mdl:  Start new session\n",
     "\t// d3weapons: hell portal entities the save lacks\n"
     "\tD3W_HellPortalAfterLoad();\n"
     "\n"
     "\tgamestate = GAMESTATE_ACTIVE;\n\n\tplayTimeStart = gameLocal.time; // HUMANHEAD mdl:  Start new session\n")

# 33. A hell portal arena's guis run Doom 3 map script functions, from a
#     script of the trip's own that d3w_hellportal.cpp compiles when the host
#     map loads (hellportals.py gui_scripts). A gui that runs a function the
#     game doesn't have stopped the game ("Can't find function"); it compiles
#     the map's trip scripts if they aren't yet, and failing that warns and
#     does nothing. Section 21 lists the build before it.
edit("game/Entity.cpp",
     "bool idEntity::HandleGuiCommands( idEntity *entityGui, const char *cmds ) {\n",
     "void D3W_HellPortalScripts( void );\t// d3weapons: d3w_hellportal.cpp\n"
     "\n"
     "bool idEntity::HandleGuiCommands( idEntity *entityGui, const char *cmds ) {\n")
edit("game/Entity.cpp",
     "\t\t\t\t\tconst function_t *func = gameLocal.program.FindFunction( token2 );\n"
     "\t\t\t\t\tif ( !func ) {\n"
     "\t\t\t\t\t\tgameLocal.Error( \"Can't find function '%s' for gui in entity '%s'\", token2.c_str(), entityGui->name.c_str() );\n"
     "\t\t\t\t\t} else {\n",
     "\t\t\t\t\tconst function_t *func = gameLocal.program.FindFunction( token2 );\n"
     "\t\t\t\t\tif ( !func ) {\n"
     "\t\t\t\t\t\t// d3weapons: a hell portal arena's gui, before its trip's script was compiled\n"
     "\t\t\t\t\t\tD3W_HellPortalScripts();\n"
     "\t\t\t\t\t\tfunc = gameLocal.program.FindFunction( token2 );\n"
     "\t\t\t\t\t}\n"
     "\t\t\t\t\tif ( !func ) {\n"
     "\t\t\t\t\t\t// d3weapons: was an error, which stopped the game\n"
     "\t\t\t\t\t\tgameLocal.Warning( \"Can't find function '%s' for gui in entity '%s'\", token2.c_str(), entityGui->name.c_str() );\n"
     "\t\t\t\t\t} else {\n")

# 34. Doom 3's Cyberdemon, in the last hell portal's arena (hellportals.py),
#     takes damage from the soul cube alone, as in Doom 3: an actor with
#     "finalBoss" ignores every inflictor but one whose spawnArgs have
#     "d3w_final_boss_damage" (the cube's projectile). Prey kept the flag and
#     commented out the check, which tested Doom 3's soul cube missile class.
edit("game/Actor.cpp",
     "/*\tHUMANHEAD pdm: not used\n"
     "\tif ( finalBoss && !inflictor->IsType( idSoulCubeMissile::Type ) ) {\n"
     "\t\treturn;\n"
     "\t}\n"
     "*/\n",
     "\t// d3weapons: Doom 3's final boss takes damage from the soul cube alone\n"
     "\tif ( finalBoss && !inflictor->spawnArgs.GetBool( \"d3w_final_boss_damage\" ) ) {\n"
     "\t\treturn;\n"
     "\t}\n")

# 35. The soul cube's projectile (hhProjectileTracking) picks its target from
#     Prey's own monsters (hhMonsterAI::allSimpleMonsters) only, so it never
#     went for Doom 3's, which are plain idAI: not the imps, not the Cyberdemon
#     that only it can hurt. A projectile with "d3w_track_ai" looks at every
#     monster and takes the live one nearest its aim, in front of it.
edit("Prey/prey_projectiletracking.cpp",
     "\tint num = hhMonsterAI::allSimpleMonsters.Num();\n",
     "\t// d3weapons: every monster, Doom 3's (idAI) too, the one nearest the aim\n"
     "\tif ( spawnArgs.GetBool( \"d3w_track_ai\" ) ) {\n"
     "\t\tidEntity *best = NULL;\n"
     "\t\tfloat bestDot = idMath::ClampFloat( 0.0f, 1.0f, cachedFovCos );\n"
     "\t\tfor ( idEntity *ent = gameLocal.spawnedEntities.Next(); ent != NULL; ent = ent->spawnNode.Next() ) {\n"
     "\t\t\tif ( !ent->IsType( idAI::Type ) || !EnemyIsValid( ent ) ) {\n"
     "\t\t\t\tcontinue;\n"
     "\t\t\t}\n"
     "\t\t\tidVec3 dir = DetermineEnemyPosition( ent ) - GetOrigin();\n"
     "\t\t\tdir.Normalize();\n"
     "\t\t\tconst float dot = dir * GetAxis()[0];\n"
     "\t\t\tif ( dot > bestDot ) {\n"
     "\t\t\t\tbestDot = dot;\n"
     "\t\t\t\tbest = ent;\n"
     "\t\t\t}\n"
     "\t\t}\n"
     "\t\treturn best;\n"
     "\t}\n"
     "\tint num = hhMonsterAI::allSimpleMonsters.Num();\n")

# 36. A model with a "deform sprite" surface has infinite render bounds: the
#     soul cube pickup's haze, in the last hell portal's arena. openPR06's
#     restore refuses a render entity whose bounds aren't finite and under
#     MAX_BOUND_SIZE, so a save made while the pickup lay there wouldn't load.
#     Such bounds are saved as the biggest box the restore takes; the saved
#     data's layout is unchanged.
edit("game/gamesys/SaveGame.cpp",
     "\tWriteBounds( renderEntity.bounds );\n",
     "\t// d3weapons: infinite bounds (a \"deform sprite\" model) as the biggest box ReadRenderEntity takes\n"
     "\tif ( SaveGame_IsValidRenderBounds( renderEntity.bounds ) ) {\n"
     "\t\tWriteBounds( renderEntity.bounds );\n"
     "\t} else {\n"
     "\t\tconst float limit = MAX_BOUND_SIZE * 0.5f - 1.0f;\n"
     "\t\tWriteBounds( idBounds( idVec3( -limit, -limit, -limit ), idVec3( limit, limit, limit ) ) );\n"
     "\t}\n")

print("done")
