// d3weapons: hell portals, where the player earns Doom 3's weapons in
// singleplayer (hellportals.py, bake.py, content/hellportals.json).
//
// The build bakes a Doom 3 arena into a Prey map, past its far side, and adds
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
// - The trip's weapon pickups trigger it, and the exit opens. Back in the Prey
//   map, it closes, and the trip is over.
//
// A save made before the trip was baked into its map lacks the trip's
// entities, and D3W_HellPortalAfterLoad spawns them from the map; the map's
// one more area (bake.py) is let by in InitFromSaveGame (patch_game.py
// section 32).
//
// d3wHellPortalSeal is an invisible wall ("mins", "maxs") that keeps the player
// and the monsters in the arena.
//
// An arena's guis run functions of its Doom 3 map's script (mc_underground's
// crane), which the build puts in a script of the trip's own,
// script/d3w_hellportals/<trip>.script, with what the map's start-up does to
// their entities as d3w_hellportal_setup_<trip>. Prey compiles its program
// once, at start, and every save holds that program's checksum: a script
// included there would make every earlier save start its map over. So the
// trip's script is compiled here when its host map loads, as a level's own
// script is, and saves made since list it with the level's script. The setup
// runs when the trip spawns, and after a save from before the script loads.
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

// Whether this program has a trip's gui script: the build marks each with a function.
static bool D3W_HellPortalHasScript( const char *trip ) {
	return gameLocal.program.FindFunction( idStr( "d3w_hellportal_scripts_" ) + trip ) != NULL;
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
		const char *name = trip.GetString( "trip" );
		if ( name[0] == '\0' || D3W_HellPortalHasScript( name ) ) {
			continue;
		}
		const idStr path = idStr( "script/d3w_hellportals/" ) + name + ".script";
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
static void D3W_HellPortalSetup( const char *trip ) {
	const function_t *func = gameLocal.program.FindFunction( idStr( "d3w_hellportal_setup_" ) + trip );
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

private:
	const char *			Trip( void ) const { return spawnArgs.GetString( "trip" ); }
	hhPortal *				Gate( const char *key ) const;
	void					SetGate( const char *key, bool open );
	void					Passable( bool passable );
	void					SetState( int newState );
	void					TearOpen( idPlayer *player, hhPortal *gate );
	void					SpawnDemons( idPlayer *player, hhPortal *gate );
	bool					DemonsDead( void ) const;
	void					Event_Activate( idEntity *activator );

	int						state;
	int						stateTime;		// game time of the last state change
	bool					pickedUp;		// a pickup has triggered the trip
	idList< idEntityPtr<idActor> > demons;
};

CLASS_DECLARATION( idEntity, d3wHellPortalTrip )
	EVENT( EV_Activate,		d3wHellPortalTrip::Event_Activate )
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
	D3W_HellPortalSetup( spawnArgs.GetString( "trip" ) );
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

// a pickup of the trip's weapon
void d3wHellPortalTrip::Event_Activate( idEntity *activator ) {
	if ( !pickedUp ) {
		gameLocal.DPrintf( "hell portal %s: picked up\n", Trip() );
	}
	pickedUp = true;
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

// After a save loads: a save made before a trip was baked into its map has
// none of the trip's entities, so they are spawned from the map. A save that
// has the trip keeps it as it was: what it lacks was used up (a pickup, a
// demon burnt away). A save whose program lacks the trip's gui script gets
// it, and its arena the setup it never had.
void D3W_HellPortalAfterLoad( void ) {
	idMapFile *mapFile = gameLocal.GetLevelMap();
	if ( gameLocal.isMultiplayer || mapFile == NULL ) {
		return;
	}
	// the trips whose gui script this save's program lacks: it was written by
	// an earlier build, or before the script was compiled
	idStrList unscripted;
	for ( int i = 1; i < mapFile->GetNumEntities(); i++ ) {
		const idDict &trip = mapFile->GetEntity( i )->epairs;
		if ( idStr::Icmp( trip.GetString( "classname" ), "d3w_hellportal" ) == 0 && !D3W_HellPortalHasScript( trip.GetString( "trip" ) ) ) {
			unscripted.Append( trip.GetString( "trip" ) );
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
		if ( gameLocal.FindEntity( tripName ) != NULL ) {
			// its arena is as the save has it, but never set up
			if ( unscripted.FindIndex( trip.GetString( "trip" ) ) >= 0 ) {
				D3W_HellPortalSetup( trip.GetString( "trip" ) );
			}
			continue;
		}
		// the trip and every entity named after it (tripName_*)
		const int length = idStr::Length( tripName );
		for ( int j = 1; j < mapFile->GetNumEntities(); j++ ) {
			const idDict &epairs = mapFile->GetEntity( j )->epairs;
			const char *entName = epairs.GetString( "name" );
			if ( idStr::Icmpn( entName, tripName, length ) != 0 || ( entName[length] != '\0' && entName[length] != '_' ) ) {
				continue;
			}
			idDict args = epairs;
			gameLocal.CacheDictionaryMedia( &args );
			if ( gameLocal.SpawnEntityDef( args ) ) {
				spawned++;
			}
		}
	}
	if ( spawned ) {
		gameLocal.Printf( "hell portals: spawned %d entities this save lacked\n", spawned );
	}
}
