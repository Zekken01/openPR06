// d3weapons: hell portals, where the player earns Doom 3's weapons in
// singleplayer (hellportals.py, bake.py, content/hellportals.json).
//
// The build bakes an arena of Doom 3's hell into a Prey map, past its far side, and adds
// three of Prey's glow portals ("gates"): the "gate" in the Prey map, its buddy
// the "arrival" in the arena, and the arena's "exit", which leads back to the
// gate. d3wHellPortalTrip, a point entity at the gate, runs the trip:
//
// - The gate stays shut until the player comes within "open_range" of it and
//   sees its spot. Then it opens ("fx_tear", "snd_tear") and the "def_demon*"
//   monsters come out with Doom 3's teleport effect, in a row
//   "demon_distance" in front of it, "demon_spacing" apart. It shows the arena
//   but lets nothing through until they are dead ("snd_ready").
// - Once the player is in the arena (past x "arena_x"), the gate and the
//   arrival close behind them.
// - The trip's weapon pickups trigger it, and the exit opens; in the last
//   trip, the Cyberdemon's death does, and waves of lesser demons come in
//   while it lives (Waves). Back in the Prey map, the exit closes, and the
//   trip is over.
//
// A save made before the trip was baked into its map lacks the trip's
// entities, and D3W_HellPortalAfterLoad spawns them from the map; the map's
// one more area (bake.py) is let by in InitFromSaveGame (patch_game.py
// section 32). A save whose arena is from another bake (the trip's "arena"
// key, a hash of it, differs from the map's) gets the map's in its place: the
// old arena's entities go, the player comes back out to the gate if they were
// in it, and the trip goes on from where it was (d3wHellPortalTrip::Resume).
// The restore needs the old arena's guis, which the build keeps
// (hellportals.legacy_assets).
// The arenas of earlier builds were in the Doom 3 maps the weapons come from;
// now they are in Doom 3's hell.
//
// d3wHellPortalSeal is an invisible wall ("mins", "maxs") that keeps the player
// and the monsters in the arena.
//
// An arena's guis may run functions of its Doom 3 map's script, which the
// build puts in a script of the trip's own (the trip's "trip_script", marked by
// its function "trip_script_marker"), with what the map's start-up does to
// their entities as its "trip_setup". Prey compiles its program once, at start,
// and every save holds that program's checksum: a script included there would
// make every earlier save start its map over. So the trip's script is compiled
// here when its host map loads, as a level's own script is, and saves made
// since list it with the level's script. The setup runs when the trip spawns,
// and after a save from before the script loads.
//
// Copied into src/Prey by game/patch_game.py.

#include "../idlib/precompiled.h"
#pragma hdrstop

#include "prey_local.h"

static const int	D3W_CLOSE_BEHIND_MS = 1500;		// how long the gate stays open once the player is through
static const int	D3W_CLOSE_EXIT_MS = 1000;			// how long the exit stays open once the player is back

/*
===============================================================================

	The arenas' gui scripts (hellportals.py)

===============================================================================
*/

// Whether this program has what a trip's gui script would add: none to add,
// or its marker function there.
static bool D3W_HellPortalHasScript( const idDict &trip ) {
	const char *marker = trip.GetString( "trip_script_marker" );
	return marker[0] == '\0' || gameLocal.program.FindFunction( marker ) != NULL;
}

// Compiles the gui script of each trip in this map that this program lacks.
// Also when a gui runs a function the game doesn't have (Entity.cpp).
void D3W_HellPortalScripts( void ) {
	idMapFile *mapFile = gameLocal.GetLevelMap();
	if ( gameLocal.isMultiplayer || mapFile == NULL ) {
		return;
	}
	for ( int i = 1; i < mapFile->GetNumEntities(); i++ ) {
		const idDict &trip = mapFile->GetEntity( i )->epairs;
		if ( idStr::Icmp( trip.GetString( "classname" ), "d3w_hellportal" ) != 0 ) {
			continue;
		}
		const char *path = trip.GetString( "trip_script" );
		if ( path[0] == '\0' || D3W_HellPortalHasScript( trip ) ) {
			continue;
		}
		if ( fileSystem->ReadFile( path, NULL, NULL ) <= 0 ) {
			continue;
		}
		gameLocal.program.CompileFile( path );
		// an entity points a script's $name at itself when it spawns, and these
		// came after the arena's: point them now, as the console's "script" does
		for ( idEntity *ent = gameLocal.spawnedEntities.Next(); ent != NULL; ent = ent->spawnNode.Next() ) {
			gameLocal.program.SetEntity( ent->name, ent );
		}
	}
}

// Sets a trip's arena up as its Doom 3 map's start-up does, if its script has a setup.
static void D3W_HellPortalSetup( const idDict &trip ) {
	const char *setup = trip.GetString( "trip_setup" );
	const function_t *func = setup[0] ? gameLocal.program.FindFunction( setup ) : NULL;
	if ( func != NULL ) {
		idThread *thread = new idThread( func );
		thread->DelayedStart( 0 );
	}
}

// the local player, if there in body: alive, not spirit- or deathwalking
static idPlayer *D3W_BodilyPlayer( void ) {
	idPlayer *player = gameLocal.GetLocalPlayer();
	if ( player == NULL || player->health <= 0 ) {
		return NULL;
	}
	if ( player->IsType( hhPlayer::Type ) && static_cast<hhPlayer *>( player )->IsSpiritOrDeathwalking() ) {
		return NULL;
	}
	return player;
}

/*
===============================================================================

	d3wHellPortalTrip

===============================================================================
*/

class d3wHellPortalTrip : public idEntity {
public:
	CLASS_PROTOTYPE( d3wHellPortalTrip );

	enum {
		DORMANT,		// the gate shut, waiting for the player
		FIGHTING,		// the gate open, its demons alive
		OPEN,			// the gate open, waiting for the player to go through
		INSIDE,			// the player through: the gate closes behind them
		FETCH,			// waiting for the pickups
		LEAVING,		// the exit open, waiting for the player to go back
		DONE
	};

							d3wHellPortalTrip();

	void					Spawn( void );
	void					Save( idSaveGame *savefile ) const;
	void					Restore( idRestoreGame *savefile );
	virtual void			Think( void );

	int						Replaced( void );
	void					Resume( int oldState );

private:
	const char *			Trip( void ) const { return spawnArgs.GetString( "trip" ); }
	hhPortal *				Gate( const char *key ) const;
	void					SetGate( const char *key, bool open );
	void					Passable( bool passable );
	void					SetState( int newState );
	void					TearOpen( idPlayer *player, hhPortal *gate );
	void					SpawnDemons( idPlayer *player, hhPortal *gate );
	bool					DemonsDead( void ) const;
	void					Waves( idPlayer *player );
	void					Event_Activate( idEntity *activator );

	int						state;
	int						stateTime;		// game time of the last state change
	bool					pickedUp;		// a pickup has triggered the trip
	idList< idEntityPtr<idActor> > demons;
};

CLASS_DECLARATION( idEntity, d3wHellPortalTrip )
	EVENT( EV_Activate,				d3wHellPortalTrip::Event_Activate )
END_CLASS

d3wHellPortalTrip::d3wHellPortalTrip() {
	state = DORMANT;
	stateTime = 0;
	pickedUp = false;
}

void d3wHellPortalTrip::Spawn( void ) {
	if ( gameLocal.isMultiplayer ) {
		PostEventMS( &EV_Remove, 0 );
		return;
	}
	GetPhysics()->SetContents( 0 );
	BecomeActive( TH_THINK );

	// a new arena: its gui script, and its start-up
	D3W_HellPortalScripts();
	D3W_HellPortalSetup( spawnArgs );
}

void d3wHellPortalTrip::Save( idSaveGame *savefile ) const {
	savefile->WriteInt( state );
	savefile->WriteInt( stateTime );
	savefile->WriteBool( pickedUp );
	savefile->WriteInt( demons.Num() );
	for ( int i = 0; i < demons.Num(); i++ ) {
		demons[i].Save( savefile );
	}
}

void d3wHellPortalTrip::Restore( idRestoreGame *savefile ) {
	int num;
	savefile->ReadInt( state );
	savefile->ReadInt( stateTime );
	savefile->ReadBool( pickedUp );
	savefile->ReadInt( num );
	demons.SetNum( num );
	for ( int i = 0; i < num; i++ ) {
		demons[i].Restore( savefile );
	}
}

hhPortal *d3wHellPortalTrip::Gate( const char *key ) const {
	idEntity *ent = gameLocal.FindEntity( spawnArgs.GetString( key ) );
	if ( ent == NULL || !ent->IsType( hhPortal::Type ) ) {
		return NULL;
	}
	return static_cast<hhPortal *>( ent );
}

// Opens or shuts a gate; triggering the gate does its buddy, the arrival, too.
void d3wHellPortalTrip::SetGate( const char *key, bool open ) {
	hhPortal *gate = Gate( key );
	if ( gate != NULL && gate->IsActive() != open ) {
		gate->ProcessEvent( &EV_Activate, this );
	}
}

// An open portal sends on what touches it; one without contents lets it by.
void d3wHellPortalTrip::Passable( bool passable ) {
	static const char *keys[] = { "gate", "arrival" };
	for ( int i = 0; i < 2; i++ ) {
		hhPortal *gate = Gate( keys[i] );
		if ( gate != NULL && gate->IsActive() ) {
			gate->GetPhysics()->SetContents( passable ? CONTENTS_SOLID : 0 );
		}
	}
}

void d3wHellPortalTrip::SetState( int newState ) {
	static const char *names[] = { "dormant", "fighting", "open", "inside", "fetch", "leaving", "done" };
	gameLocal.DPrintf( "hell portal %s: %s\n", Trip(), names[newState] );
	state = newState;
	stateTime = gameLocal.time;
}

void d3wHellPortalTrip::Think( void ) {
	idEntity::Think();

	idPlayer *player = D3W_BodilyPlayer();
	const bool inArena = player != NULL && player->GetPhysics()->GetOrigin().x > spawnArgs.GetFloat( "arena_x" );
	switch ( state ) {
		case DORMANT: {
			hhPortal *gate = Gate( "gate" );
			if ( player == NULL || gate == NULL ) {
				break;
			}
			const idVec3 spot = gate->GetPhysics()->GetOrigin();
			const float range = spawnArgs.GetFloat( "open_range", "640" );
			if ( ( player->GetPhysics()->GetOrigin() - spot ).LengthSqr() > Square( range ) ) {
				break;
			}
			if ( !player->CheckFOV( spot ) ) {
				break;
			}
			trace_t tr;
			gameLocal.clip.TracePoint( tr, player->GetEyePosition(), spot, MASK_OPAQUE, player );
			if ( tr.fraction < 1.0f ) {
				break;
			}
			TearOpen( player, gate );
			break;
		}
		case FIGHTING:
			if ( DemonsDead() ) {
				Passable( true );
				StartSound( "snd_ready", SND_CHANNEL_ANY, 0, false, NULL );
				SetState( OPEN );
			} else {
				Passable( false );	// the gate's own opening makes it solid again
			}
			break;
		case OPEN:
			if ( inArena ) {
				SetState( INSIDE );
			}
			break;
		case INSIDE:
			if ( player != NULL && !inArena ) {
				SetState( OPEN );	// stepped back out
			} else if ( gameLocal.time - stateTime > D3W_CLOSE_BEHIND_MS ) {
				SetGate( "gate", false );
				SetState( FETCH );
			}
			break;
		case FETCH:
			if ( pickedUp ) {
				SetGate( "exit", true );
				SetState( LEAVING );
			} else {
				Waves( player );
			}
			break;
		case LEAVING:
			if ( player == NULL || inArena ) {
				stateTime = gameLocal.time;
			} else if ( gameLocal.time - stateTime > D3W_CLOSE_EXIT_MS ) {
				SetGate( "exit", false );
				SetState( DONE );
				BecomeInactive( TH_THINK );
			}
			break;
		default:
			break;
	}
}

void d3wHellPortalTrip::TearOpen( idPlayer *player, hhPortal *gate ) {
	SetGate( "gate", true );
	const char *fx = spawnArgs.GetString( "fx_tear" );
	if ( fx[0] ) {
		hhEntityFx::StartFx( fx, NULL, NULL, gate, false );
	}
	StartSound( "snd_tear", SND_CHANNEL_ANY, 0, false, NULL );
	SpawnDemons( player, gate );
	SetState( FIGHTING );
	Passable( false );
}

void d3wHellPortalTrip::SpawnDemons( idPlayer *player, hhPortal *gate ) {
	int count = 0;
	for ( const idKeyValue *kv = spawnArgs.MatchPrefix( "def_demon" ); kv; kv = spawnArgs.MatchPrefix( "def_demon", kv ) ) {
		count++;
	}
	const idVec3 origin = gate->GetPhysics()->GetOrigin();
	const idMat3 axis = gate->GetPhysics()->GetAxis();
	const float distance = spawnArgs.GetFloat( "demon_distance", "96" );
	const float spacing = spawnArgs.GetFloat( "demon_spacing", "80" );
	int i = 0;
	for ( const idKeyValue *kv = spawnArgs.MatchPrefix( "def_demon" ); kv; kv = spawnArgs.MatchPrefix( "def_demon", kv ), i++ ) {
		// in a row in front of the gate, on the floor
		idVec3 spot = origin + axis[0] * distance + axis[1] * ( ( i - ( count - 1 ) * 0.5f ) * spacing );
		trace_t tr;
		gameLocal.clip.TracePoint( tr, spot + idVec3( 0, 0, 32 ), spot - idVec3( 0, 0, 256 ), MASK_MONSTERSOLID, this );
		spot = tr.endpos;
		const idVec3 toPlayer = player->GetPhysics()->GetOrigin() - spot;

		idDict args;
		args.Set( "classname", kv->GetValue() );
		args.SetVector( "origin", spot );
		args.SetFloat( "angle", toPlayer.ToYaw() );
		args.Set( "teleport", "1" );
		args.Set( "name", va( "%s_demon%d", name.c_str(), i + 1 ) );
		idEntity *ent = NULL;
		if ( !gameLocal.SpawnEntityDef( args, &ent ) || ent == NULL ) {
			gameLocal.Warning( "hell portal %s: couldn't spawn %s", Trip(), kv->GetValue().c_str() );
			continue;
		}
		if ( !ent->IsType( idActor::Type ) ) {
			continue;
		}
		idEntityPtr<idActor> &demon = demons.Alloc();
		demon = static_cast<idActor *>( ent );
		// one after another, as the gate spits them out
		ent->PostEventMS( &EV_Activate, 300 + i * 500, player );
	}
	gameLocal.DPrintf( "hell portal %s: %d demons\n", Trip(), demons.Num() );
}

bool d3wHellPortalTrip::DemonsDead( void ) const {
	for ( int i = 0; i < demons.Num(); i++ ) {
		const idActor *demon = demons[i].GetEntity();
		if ( demon != NULL && demon->health > 0 ) {
			return false;
		}
	}
	return true;
}

// While the "wave_boss" lives, waves of lesser demons come in: when the last
// wave is dead, after D3W_WAVE_PAUSE_MS, the "def_wave*" monsters teleport in at
// the "wave_spot*" spots, in turn. The kills charge the soul cube, which alone
// hurts the Cyberdemon (patch_game.py section 34). A wave's monsters are named
// <runner>_wave<n>_<i>; the wave number and the pause's end are kept in the
// spawnArgs, which saves hold.
static const int	D3W_WAVE_PAUSE_MS = 4000;

void d3wHellPortalTrip::Waves( idPlayer *player ) {
	const char *bossName = spawnArgs.GetString( "wave_boss" );
	if ( bossName[0] == '\0' || player == NULL ) {
		return;
	}
	const idEntity *boss = gameLocal.FindEntity( bossName );
	if ( boss == NULL || boss->health <= 0 ) {
		return;
	}
	int count = 0;
	for ( const idKeyValue *kv = spawnArgs.MatchPrefix( "def_wave" ); kv; kv = spawnArgs.MatchPrefix( "def_wave", kv ) ) {
		count++;
	}
	const int wave = spawnArgs.GetInt( "d3w_wave" );
	for ( int i = 1; i <= count; i++ ) {
		const idEntity *ent = gameLocal.FindEntity( va( "%s_wave%d_%d", name.c_str(), wave, i ) );
		if ( ent != NULL && ent->health > 0 ) {
			return;	// the wave fights on
		}
	}
	const int pauseEnd = spawnArgs.GetInt( "d3w_wave_pause" );
	if ( pauseEnd == 0 ) {
		spawnArgs.SetInt( "d3w_wave_pause", gameLocal.time + D3W_WAVE_PAUSE_MS );
		return;
	}
	if ( gameLocal.time < pauseEnd ) {
		return;
	}
	spawnArgs.SetInt( "d3w_wave_pause", 0 );
	spawnArgs.SetInt( "d3w_wave", wave + 1 );

	idList<idEntity *> spots;
	for ( const idKeyValue *kv = spawnArgs.MatchPrefix( "wave_spot" ); kv; kv = spawnArgs.MatchPrefix( "wave_spot", kv ) ) {
		idEntity *spot = gameLocal.FindEntity( kv->GetValue() );
		if ( spot != NULL ) {
			spots.Append( spot );
		}
	}
	if ( spots.Num() == 0 ) {
		return;
	}
	int i = 0;
	for ( const idKeyValue *kv = spawnArgs.MatchPrefix( "def_wave" ); kv; kv = spawnArgs.MatchPrefix( "def_wave", kv ), i++ ) {
		const idVec3 spot = spots[i % spots.Num()]->GetPhysics()->GetOrigin();
		idDict args;
		args.Set( "classname", kv->GetValue() );
		args.SetVector( "origin", spot );
		args.SetFloat( "angle", ( player->GetPhysics()->GetOrigin() - spot ).ToYaw() );
		args.Set( "teleport", "1" );
		args.Set( "name", va( "%s_wave%d_%d", name.c_str(), wave + 1, i + 1 ) );
		idEntity *ent = NULL;
		if ( !gameLocal.SpawnEntityDef( args, &ent ) || ent == NULL ) {
			gameLocal.Warning( "hell portal %s: couldn't spawn %s", Trip(), kv->GetValue().c_str() );
			continue;
		}
		ent->PostEventMS( &EV_Activate, 300 + i * 400, player );
	}
	gameLocal.DPrintf( "hell portal %s: wave %d\n", Trip(), wave + 1 );
}

// a pickup of the trip's weapon, or the death of its "opener" (the Cyberdemon)
void d3wHellPortalTrip::Event_Activate( idEntity *activator ) {
	if ( !pickedUp ) {
		gameLocal.DPrintf( "hell portal %s: picked up\n", Trip() );
	}
	pickedUp = true;
}

// This trip's arena is from another bake and goes (D3W_HellPortalAfterLoad).
// A player in it comes back out, in front of the gate; returns the state the
// trip was in.
int d3wHellPortalTrip::Replaced( void ) {
	idPlayer *player = gameLocal.GetLocalPlayer();
	if ( player != NULL && player->GetPhysics()->GetOrigin().x > spawnArgs.GetFloat( "arena_x" ) ) {
		const idVec3 origin = GetPhysics()->GetOrigin();
		const float yaw = spawnArgs.GetFloat( "angle" );
		idVec3 spot = origin + idAngles( 0.0f, yaw, 0.0f ).ToForward() * spawnArgs.GetFloat( "demon_distance", "96" );
		trace_t tr;
		gameLocal.clip.TracePoint( tr, spot, spot - idVec3( 0, 0, 256 ), MASK_PLAYERSOLID, NULL );
		spot = tr.endpos + idVec3( 0, 0, 1 );
		player->Teleport( spot, idAngles( 0.0f, yaw, 0.0f ), NULL );
		gameLocal.Printf( "hell portal %s: back out of the old arena\n", Trip() );
	}
	return state;
}

// The trip whose arena this one replaced was in oldState: go on from there,
// before this one first thinks. The gate opens again for a player who was
// through it or had it open; a trip whose pickups were taken is over. One whose
// demons were still out (they went with the old arena) starts over: the gate
// tears open again when the player sees it.
void d3wHellPortalTrip::Resume( int oldState ) {
	switch ( oldState ) {
		case OPEN:
		case INSIDE:
		case FETCH:
			SetGate( "gate", true );
			Passable( true );
			SetState( OPEN );
			break;
		case LEAVING:
		case DONE:
			SetState( DONE );
			BecomeInactive( TH_THINK );
			break;
		default:
			break;
	}
}

/*
===============================================================================

	d3wHellPortalSeal

===============================================================================
*/

class d3wHellPortalSeal : public idEntity {
public:
	CLASS_PROTOTYPE( d3wHellPortalSeal );

	void					Spawn( void );
};

CLASS_DECLARATION( idEntity, d3wHellPortalSeal )
END_CLASS

void d3wHellPortalSeal::Spawn( void ) {
	GetPhysics()->SetContents( CONTENTS_PLAYERCLIP | CONTENTS_MONSTERCLIP );
}

/*
===============================================================================

	Game hook (patch_game.py section 32)

===============================================================================
*/

// Whether this map has a hell portal's arena baked into it: then a save from
// before the bake has one area fewer (bake.py), which InitFromSaveGame lets by.
bool D3W_HellPortalBaked( void ) {
	idMapFile *mapFile = gameLocal.GetLevelMap();
	if ( gameLocal.isMultiplayer || mapFile == NULL ) {
		return false;
	}
	for ( int i = 1; i < mapFile->GetNumEntities(); i++ ) {
		if ( idStr::Icmp( mapFile->GetEntity( i )->epairs.GetString( "classname" ), "d3w_hellportal" ) == 0 ) {
			return true;
		}
	}
	return false;
}

// whether an entity name is a trip's runner or one of its own (tripName_*)
static bool D3W_TripEntityName( const char *entName, const char *tripName ) {
	const int length = idStr::Length( tripName );
	return idStr::Icmpn( entName, tripName, length ) == 0 && ( entName[length] == '\0' || entName[length] == '_' );
}

// Spawns a trip and its arena from the map; returns how many entities.
static int D3W_SpawnTrip( idMapFile *mapFile, const char *tripName ) {
	int spawned = 0;
	for ( int j = 1; j < mapFile->GetNumEntities(); j++ ) {
		const idDict &epairs = mapFile->GetEntity( j )->epairs;
		if ( !D3W_TripEntityName( epairs.GetString( "name" ), tripName ) ) {
			continue;
		}
		idDict args = epairs;
		gameLocal.CacheDictionaryMedia( &args );
		if ( gameLocal.SpawnEntityDef( args ) ) {
			spawned++;
		}
	}
	return spawned;
}

// Removes a trip and its arena, the demons it let through among them.
static int D3W_RemoveTrip( const char *tripName ) {
	idList< idEntityPtr<idEntity> > doomed;
	for ( idEntity *ent = gameLocal.spawnedEntities.Next(); ent != NULL; ent = ent->spawnNode.Next() ) {
		if ( D3W_TripEntityName( ent->name, tripName ) ) {
			doomed.Alloc() = ent;
		}
	}
	// one may take another with it (what is bound to it)
	int removed = 0;
	for ( int i = 0; i < doomed.Num(); i++ ) {
		idEntity *ent = doomed[i].GetEntity();
		if ( ent != NULL ) {
			delete ent;
			removed++;
		}
	}
	return removed;
}

// After a save loads: a save made before a trip was baked into its map has
// none of the trip's entities, so they are spawned from the map. A save that
// has the trip keeps it as it was: what it lacks was used up (a pickup, a
// demon burnt away). A save whose arena is from another bake gets the map's
// in its place. A save whose program lacks the trip's gui script gets it, and
// its arena the setup it never had.
void D3W_HellPortalAfterLoad( void ) {
	idMapFile *mapFile = gameLocal.GetLevelMap();
	if ( gameLocal.isMultiplayer || mapFile == NULL ) {
		return;
	}
	// the trips whose gui script this save's program lacks: it was written by
	// an earlier build, or before the script was compiled
	idList<const idDict *> unscripted;
	for ( int i = 1; i < mapFile->GetNumEntities(); i++ ) {
		const idDict &trip = mapFile->GetEntity( i )->epairs;
		if ( idStr::Icmp( trip.GetString( "classname" ), "d3w_hellportal" ) == 0 && !D3W_HellPortalHasScript( trip ) ) {
			unscripted.Append( &trip );
		}
	}
	D3W_HellPortalScripts();

	int spawned = 0;
	for ( int i = 1; i < mapFile->GetNumEntities(); i++ ) {
		const idDict &trip = mapFile->GetEntity( i )->epairs;
		if ( idStr::Icmp( trip.GetString( "classname" ), "d3w_hellportal" ) != 0 ) {
			continue;
		}
		const char *tripName = trip.GetString( "name" );
		idEntity *ent = gameLocal.FindEntity( tripName );
		if ( ent != NULL && ent->IsType( d3wHellPortalTrip::Type ) && idStr::Cmp( ent->spawnArgs.GetString( "arena" ), trip.GetString( "arena" ) ) != 0 ) {
			// an arena from another bake: the map's in its place
			const int oldState = static_cast<d3wHellPortalTrip *>( ent )->Replaced();
			const int removed = D3W_RemoveTrip( tripName );
			const int added = D3W_SpawnTrip( mapFile, tripName );
			idEntity *fresh = gameLocal.FindEntity( tripName );
			if ( fresh != NULL && fresh->IsType( d3wHellPortalTrip::Type ) ) {
				static_cast<d3wHellPortalTrip *>( fresh )->Resume( oldState );
			}
			gameLocal.Printf( "hell portal %s: arena from another build replaced (%d entities out, %d in)\n",
				trip.GetString( "trip" ), removed, added );
			continue;
		}
		if ( ent != NULL ) {
			// its arena is as the save has it, but never set up
			if ( unscripted.FindIndex( &trip ) >= 0 ) {
				D3W_HellPortalSetup( trip );
			}
			continue;
		}
		spawned += D3W_SpawnTrip( mapFile, tripName );
	}
	if ( spawned ) {
		gameLocal.Printf( "hell portals: spawned %d entities this save lacked\n", spawned );
	}
}
