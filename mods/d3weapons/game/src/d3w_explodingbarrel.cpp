// d3weapons: Doom 3's exploding barrels and air tanks (idExplodingBarrel, which
// Prey dropped), for the deathmatch maps.
//
// A rolling barrel (Prey's hhBarrel) with "health". When that runs out it
// explodes: it hides, deals "def_splash_damage" around it, throws its
// "def_debris*" (idDebris), plays "snd_explode", and shows the "model_detonate"
// particle, a short flash of "mtr_lightexplode" ("light_radius") and the
// "mtr_burnmark" decal under it. After "respawn" seconds it comes back where
// the map put it; while a player stands within "respawn_range" (256) of that
// spot it waits "respawn_again" (10) seconds more. Without "respawn" it is
// removed.
//
// It explodes on the event after the killing blow, so a blast that reaches
// another barrel sets that one off a frame later, and a row of them goes off
// in a chain. The player whose shot set off the first gets the kills.
//
// Multiplayer: the server explodes the barrel and sends the clients an event
// for the effects; the snapshot tells them whether it is hidden.
//
// Doom 3's burning barrels ("burn", "model_burn") and wrecks ("model_damage")
// are left out: the deathmatch maps' barrels use neither.
//
// Copied into src/Prey by game/patch_game.py.

#include "../idlib/precompiled.h"
#pragma hdrstop

#include "prey_local.h"

static const int D3W_BARREL_LIGHT_TIME = 250;		// ms the flash stays
static const int D3W_BARREL_PARTICLE_TIME = 5000;	// ms the explosion particle is kept (its stages run about 3 s)
static const int D3W_BARREL_EVENT_LAPSE = 1000;		// ms: an older explode event (a client joining) shows nothing

const idEventDef EV_D3W_BarrelExplode( "<d3wBarrelExplode>", "e" );
const idEventDef EV_D3W_BarrelRespawn( "<d3wBarrelRespawn>" );
const idEventDef EV_D3W_BarrelFreeLight( "<d3wBarrelFreeLight>" );
const idEventDef EV_D3W_BarrelFreeParticle( "<d3wBarrelFreeParticle>" );

class d3wExplodingBarrel : public hhBarrel {
public:
	CLASS_PROTOTYPE( d3wExplodingBarrel );

							d3wExplodingBarrel();
	virtual					~d3wExplodingBarrel();

	void					Spawn( void );
	void					Save( idSaveGame *savefile ) const;
	void					Restore( idRestoreGame *savefile );

	virtual void			Killed( idEntity *inflictor, idEntity *attacker, int damage, const idVec3 &dir, int location );
	virtual void			WriteToSnapshot( idBitMsgDelta &msg ) const;
	virtual void			ReadFromSnapshot( const idBitMsgDelta &msg );
	virtual bool			ClientReceiveEvent( int event, int time, const idBitMsg &msg );

	enum {
		EVENT_D3W_EXPLODE = hhBarrel::EVENT_MAXEVENTS,
		EVENT_MAXEVENTS
	};

private:
	bool					exploding;				// killed: explodes, or has, and waits to respawn
	idVec3					spawnOrigin;
	idMat3					spawnAxis;

	renderEntity_t			particleRenderEntity;
	qhandle_t				particleModelDefHandle;
	renderLight_t			light;
	qhandle_t				lightDefHandle;

	void					SpawnDebris( void );
	void					ExplosionEffects( void );
	void					FreeLight( void );
	void					FreeParticle( void );

	void					Event_Explode( idEntity *attacker );
	void					Event_Respawn( void );
	void					Event_FreeLight( void );
	void					Event_FreeParticle( void );
};

CLASS_DECLARATION( hhBarrel, d3wExplodingBarrel )
	EVENT( EV_D3W_BarrelExplode,		d3wExplodingBarrel::Event_Explode )
	EVENT( EV_D3W_BarrelRespawn,		d3wExplodingBarrel::Event_Respawn )
	EVENT( EV_D3W_BarrelFreeLight,		d3wExplodingBarrel::Event_FreeLight )
	EVENT( EV_D3W_BarrelFreeParticle,	d3wExplodingBarrel::Event_FreeParticle )
END_CLASS

d3wExplodingBarrel::d3wExplodingBarrel() {
	exploding = false;
	spawnOrigin.Zero();
	spawnAxis.Identity();
	memset( &particleRenderEntity, 0, sizeof( particleRenderEntity ) );
	particleModelDefHandle = -1;
	memset( &light, 0, sizeof( light ) );
	lightDefHandle = -1;
}

d3wExplodingBarrel::~d3wExplodingBarrel() {
	FreeLight();
	FreeParticle();
}

void d3wExplodingBarrel::Spawn( void ) {
	spawnOrigin = GetPhysics()->GetOrigin();
	spawnAxis = GetPhysics()->GetAxis();
	exploding = false;

	// load what the explosion shows now, not when it goes off
	const char *prt = spawnArgs.GetString( "model_detonate" );
	if ( prt[0] ) {
		renderModelManager->FindModel( prt );
	}
	const char *mtr = spawnArgs.GetString( "mtr_lightexplode" );
	if ( mtr[0] ) {
		declManager->FindMaterial( mtr );
	}
	mtr = spawnArgs.GetString( "mtr_burnmark" );
	if ( mtr[0] ) {
		declManager->FindMaterial( mtr );
	}
}

void d3wExplodingBarrel::Save( idSaveGame *savefile ) const {
	savefile->WriteBool( exploding );
	savefile->WriteVec3( spawnOrigin );
	savefile->WriteMat3( spawnAxis );
}

void d3wExplodingBarrel::Restore( idRestoreGame *savefile ) {
	savefile->ReadBool( exploding );
	savefile->ReadVec3( spawnOrigin );
	savefile->ReadMat3( spawnAxis );
	// the flash and the particle aren't saved: a save shows them gone
	particleModelDefHandle = -1;
	lightDefHandle = -1;
}

void d3wExplodingBarrel::Killed( idEntity *inflictor, idEntity *attacker, int damage, const idVec3 &dir, int location ) {
	if ( exploding ) {
		return;
	}
	exploding = true;
	fl.takedamage = false;
	// Killed can run inside the physics code, which mustn't spawn the debris
	PostEventMS( &EV_D3W_BarrelExplode, 0, attacker );
}

void d3wExplodingBarrel::Event_Explode( idEntity *attacker ) {
	if ( IsHidden() ) {
		return;
	}

	// hidden first: the blast neither hits this barrel nor stops at it
	Hide();
	physicsObj.PutToRest();

	const char *splash = spawnArgs.GetString( "def_splash_damage" );
	if ( splash[0] ) {
		gameLocal.RadiusDamage( GetPhysics()->GetOrigin(), this, attacker, this, this, splash );
	}
	SpawnDebris();

	if ( gameLocal.isMultiplayer && gameLocal.isServer ) {
		ServerSendEvent( EVENT_D3W_EXPLODE, NULL, false, -1 );
	}
	ExplosionEffects();

	if ( spawnArgs.GetBool( "triggerTargets" ) ) {
		ActivateTargets( attacker );
	}

	const float respawn = spawnArgs.GetFloat( "respawn" );
	if ( respawn > 0.0f ) {
		PostEventSec( &EV_D3W_BarrelRespawn, respawn );
	} else {
		PostEventMS( &EV_Remove, D3W_BARREL_PARTICLE_TIME );
	}
}

void d3wExplodingBarrel::SpawnDebris( void ) {
	const idVec3 origin = GetPhysics()->GetOrigin();
	for ( const idKeyValue *kv = spawnArgs.MatchPrefix( "def_debris" ); kv; kv = spawnArgs.MatchPrefix( "def_debris", kv ) ) {
		const idDict *dict = gameLocal.FindEntityDefDict( kv->GetValue(), false );
		if ( !dict || idStr::Icmp( dict->GetString( "spawnclass" ), "idDebris" ) != 0 ) {
			continue;
		}
		idEntity *ent = NULL;
		gameLocal.SpawnEntityDef( *dict, &ent );
		if ( !ent ) {
			continue;
		}
		if ( !ent->IsType( idDebris::Type ) ) {
			ent->PostEventMS( &EV_Remove, 0 );
			continue;
		}
		// outward in a random direction; the debris def's "velocity" adds its lift
		idVec3 dir = physicsObj.GetAxis()[ 1 ];
		dir.x += gameLocal.random.CRandomFloat() * 4.0f;
		dir.y += gameLocal.random.CRandomFloat() * 4.0f;
		dir.Normalize();
		idDebris *debris = static_cast<idDebris *>( ent );
		debris->Create( this, origin, dir.ToMat3() );
		debris->Launch();
	}
}

void d3wExplodingBarrel::ExplosionEffects( void ) {
	const idVec3 center = GetPhysics()->GetAbsBounds().GetCenter();

	StartSound( "snd_explode", SND_CHANNEL_ANY, 0, false, NULL );

	const char *prt = spawnArgs.GetString( "model_detonate" );
	if ( prt[0] ) {
		FreeParticle();
		memset( &particleRenderEntity, 0, sizeof( particleRenderEntity ) );
		particleRenderEntity.hModel = renderModelManager->FindModel( prt );
		if ( particleRenderEntity.hModel ) {
			particleRenderEntity.origin = center;
			particleRenderEntity.axis = mat3_identity;
			particleRenderEntity.bounds = particleRenderEntity.hModel->Bounds( &particleRenderEntity );
			particleRenderEntity.shaderParms[ SHADERPARM_RED ] = 1.0f;
			particleRenderEntity.shaderParms[ SHADERPARM_GREEN ] = 1.0f;
			particleRenderEntity.shaderParms[ SHADERPARM_BLUE ] = 1.0f;
			particleRenderEntity.shaderParms[ SHADERPARM_ALPHA ] = 1.0f;
			particleRenderEntity.shaderParms[ SHADERPARM_TIMEOFFSET ] = -MS2SEC( gameLocal.time );
			particleRenderEntity.shaderParms[ SHADERPARM_DIVERSITY ] = gameLocal.random.RandomFloat();
			particleModelDefHandle = gameRenderWorld->AddEntityDef( &particleRenderEntity );
			PostEventMS( &EV_D3W_BarrelFreeParticle, D3W_BARREL_PARTICLE_TIME );
		}
	}

	const char *mtr = spawnArgs.GetString( "mtr_lightexplode" );
	if ( mtr[0] ) {
		FreeLight();
		memset( &light, 0, sizeof( light ) );
		const float radius = spawnArgs.GetFloat( "light_radius", "300" );
		light.shader = declManager->FindMaterial( mtr );
		light.origin = center;
		light.axis = mat3_identity;
		light.lightRadius.Set( radius, radius, radius );
		light.pointLight = true;
		light.shaderParms[ SHADERPARM_RED ] = 1.0f;
		light.shaderParms[ SHADERPARM_GREEN ] = 1.0f;
		light.shaderParms[ SHADERPARM_BLUE ] = 1.0f;
		light.shaderParms[ SHADERPARM_ALPHA ] = 1.0f;
		light.shaderParms[ SHADERPARM_TIMEOFFSET ] = -MS2SEC( gameLocal.time );
		lightDefHandle = gameRenderWorld->AddLightDef( &light );
		PostEventMS( &EV_D3W_BarrelFreeLight, D3W_BARREL_LIGHT_TIME );
	}

	mtr = spawnArgs.GetString( "mtr_burnmark" );
	if ( mtr[0] ) {
		gameLocal.ProjectDecal( GetPhysics()->GetOrigin(), GetPhysics()->GetGravityNormal(), 128.0f, true, 96.0f, mtr );
	}
}

void d3wExplodingBarrel::FreeLight( void ) {
	CancelEvents( &EV_D3W_BarrelFreeLight );
	if ( lightDefHandle >= 0 ) {
		gameRenderWorld->FreeLightDef( lightDefHandle );
		lightDefHandle = -1;
	}
}

void d3wExplodingBarrel::FreeParticle( void ) {
	CancelEvents( &EV_D3W_BarrelFreeParticle );
	if ( particleModelDefHandle >= 0 ) {
		gameRenderWorld->FreeEntityDef( particleModelDefHandle );
		particleModelDefHandle = -1;
	}
}

void d3wExplodingBarrel::Event_FreeLight( void ) {
	FreeLight();
}

void d3wExplodingBarrel::Event_FreeParticle( void ) {
	FreeParticle();
}

void d3wExplodingBarrel::Event_Respawn( void ) {
	const float range = spawnArgs.GetFloat( "respawn_range", "256" );
	for ( int i = 0; i < gameLocal.numClients; i++ ) {
		idEntity *ent = gameLocal.entities[ i ];
		if ( !ent || !ent->IsType( idPlayer::Type ) || static_cast<idPlayer *>( ent )->spectating ) {
			continue;
		}
		if ( ( ent->GetPhysics()->GetOrigin() - spawnOrigin ).LengthSqr() < range * range ) {
			PostEventSec( &EV_D3W_BarrelRespawn, spawnArgs.GetFloat( "respawn_again", "10" ) );
			return;
		}
	}

	FreeLight();
	FreeParticle();
	health = spawnArgs.GetInt( "health" );
	fl.takedamage = health > 0;
	exploding = false;
	physicsObj.SetOrigin( spawnOrigin );
	physicsObj.SetAxis( spawnAxis );
	physicsObj.SetLinearVelocity( vec3_origin );
	physicsObj.SetAngularVelocity( vec3_origin );
	Show();
	physicsObj.Activate();	// settle on the floor
	UpdateVisuals();
}

void d3wExplodingBarrel::WriteToSnapshot( idBitMsgDelta &msg ) const {
	hhBarrel::WriteToSnapshot( msg );
	msg.WriteBits( IsHidden(), 1 );
}

void d3wExplodingBarrel::ReadFromSnapshot( const idBitMsgDelta &msg ) {
	hhBarrel::ReadFromSnapshot( msg );
	const bool hidden = msg.ReadBits( 1 ) != 0;
	if ( hidden != IsHidden() ) {
		if ( hidden ) {
			Hide();
		} else {
			FreeLight();
			FreeParticle();
			Show();
		}
	}
}

bool d3wExplodingBarrel::ClientReceiveEvent( int event, int time, const idBitMsg &msg ) {
	if ( event == EVENT_D3W_EXPLODE ) {
		if ( gameLocal.time - time < D3W_BARREL_EVENT_LAPSE ) {
			ExplosionEffects();
		}
		return true;
	}
	return hhBarrel::ClientReceiveEvent( event, time, msg );
}
