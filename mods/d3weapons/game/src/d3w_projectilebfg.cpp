// d3weapons: Doom 3's BFG ball (idBFGProjectile, which Prey dropped).
//
// On launch the ball picks every actor it can see within "damageRadius" and
// draws a beam ("mtr_beam" on the _BEAM model) to each for its whole flight.
// Every 333 ms a target it can still see takes "def_damageFreq"; one it can't
// see gets a dark beam until it is back in view. When the ball explodes the
// beams widen to "beam_widthExplode", and targets that aren't players take
// "def_damage" (Doom 3 gives that hit to monsters only).
//
// In multiplayer every machine launches its own copy of the ball (Prey's
// client projectiles), so each one draws the beams; only the server deals
// damage.
//
// Copied into src/Prey by game/patch_game.py.

#include "../idlib/precompiled.h"
#pragma hdrstop

#include "prey_local.h"

static const int D3W_BFG_DAMAGE_FREQUENCY = 333;	// ms, Doom 3's
static const int D3W_BFG_BEAM_LINGER = 500;		// ms the wide beams stay after the explosion

const idEventDef EV_D3W_FreeBeams( "<d3wFreeBeams>" );

class d3wProjectileBFG : public hhProjectileAutoCannonGrenade {
public:
	CLASS_PROTOTYPE( d3wProjectileBFG );

							d3wProjectileBFG();
	virtual					~d3wProjectileBFG();

	using hhProjectileAutoCannonGrenade::Launch;
	virtual void			Launch( const idVec3 &start, const idMat3 &axis, const idVec3 &pushVelocity, const float timeSinceFire = 0.0f, const float launchPower = 1.0f, const float dmgPower = 1.0f );
	virtual void			Think();
	virtual void			Explode( const trace_t* collision, const idVec3& velocity, int removeDelay );

private:
	typedef struct {
		idEntityPtr<idEntity>	target;
		renderEntity_t			renderEntity;
		qhandle_t				modelDefHandle;
	} beamTarget_t;

	idList<beamTarget_t>	beamTargets;
	int						nextDamageTime;

	void					FindTargets();
	void					UpdateBeams();
	void					AimBeam( beamTarget_t &bt, const idVec3 &origin, idEntity *ent );
	void					SetBeamColor( beamTarget_t &bt, float c );
	void					FreeBeams();
	void					Event_FreeBeams();
};

CLASS_DECLARATION( hhProjectileAutoCannonGrenade, d3wProjectileBFG )
	EVENT( EV_D3W_FreeBeams,	d3wProjectileBFG::Event_FreeBeams )
END_CLASS

d3wProjectileBFG::d3wProjectileBFG() {
	nextDamageTime = 0;
}

d3wProjectileBFG::~d3wProjectileBFG() {
	FreeBeams();
}

void d3wProjectileBFG::Launch( const idVec3 &start, const idMat3 &axis, const idVec3 &pushVelocity, const float timeSinceFire, const float launchPower, const float dmgPower ) {
	hhProjectileAutoCannonGrenade::Launch( start, axis, pushVelocity, timeSinceFire, launchPower, dmgPower );
	FindTargets();
}

void d3wProjectileBFG::FindTargets() {
	idEntity	*entityList[ MAX_GENTITIES ];
	idVec3		damagePoint;

	FreeBeams();

	const idVec3 origin = GetPhysics()->GetOrigin();
	idBounds bounds( origin );
	bounds.ExpandSelf( spawnArgs.GetFloat( "damageRadius", "512" ) );
	const float width = spawnArgs.GetFloat( "beam_widthFly", "24" );
	const idMaterial *material = declManager->FindMaterial( spawnArgs.GetString( "mtr_beam" ), false );
	idRenderModel *beamModel = renderModelManager->FindModel( "_BEAM" );

	const int num = gameLocal.clip.EntitiesTouchingBounds( bounds, CONTENTS_BODY, entityList, MAX_GENTITIES );
	for ( int i = 0; i < num; i++ ) {
		idEntity *ent = entityList[ i ];
		if ( ent == this || ent == owner.GetEntity() || ent->IsHidden() || ent->fl.isDormant || !ent->fl.takedamage || ent->health <= 0 || !ent->IsType( idActor::Type ) ) {
			continue;
		}
		if ( !ent->CanDamage( origin, damagePoint ) ) {
			continue;
		}

		beamTarget_t &bt = beamTargets.Alloc();
		memset( &bt.renderEntity, 0, sizeof( bt.renderEntity ) );
		bt.renderEntity.hModel = beamModel;
		bt.renderEntity.customShader = material;
		bt.renderEntity.axis = mat3_identity;
		bt.renderEntity.bounds.Clear();
		bt.renderEntity.shaderParms[ SHADERPARM_BEAM_WIDTH ] = width;
		bt.renderEntity.shaderParms[ SHADERPARM_ALPHA ] = 1.0f;
		bt.renderEntity.shaderParms[ SHADERPARM_DIVERSITY ] = gameLocal.random.CRandomFloat() * 0.75f;
		SetBeamColor( bt, 1.0f );
		AimBeam( bt, origin, ent );
		bt.target = ent;
		bt.modelDefHandle = gameRenderWorld->AddEntityDef( &bt.renderEntity );
	}

	if ( beamTargets.Num() ) {
		StartSound( "snd_beam", SND_CHANNEL_BODY2, 0, false, NULL );
	}
	nextDamageTime = gameLocal.time + D3W_BFG_DAMAGE_FREQUENCY;
}

void d3wProjectileBFG::AimBeam( beamTarget_t &bt, const idVec3 &origin, idEntity *ent ) {
	const idVec3 end = ent->GetPhysics()->GetAbsBounds().GetCenter();
	bt.renderEntity.origin = origin;
	bt.renderEntity.shaderParms[ SHADERPARM_BEAM_END_X ] = end.x;
	bt.renderEntity.shaderParms[ SHADERPARM_BEAM_END_Y ] = end.y;
	bt.renderEntity.shaderParms[ SHADERPARM_BEAM_END_Z ] = end.z;
}

void d3wProjectileBFG::SetBeamColor( beamTarget_t &bt, float c ) {
	bt.renderEntity.shaderParms[ SHADERPARM_RED ] = c;
	bt.renderEntity.shaderParms[ SHADERPARM_GREEN ] = c;
	bt.renderEntity.shaderParms[ SHADERPARM_BLUE ] = c;
}

void d3wProjectileBFG::Think() {
	hhProjectileAutoCannonGrenade::Think();
	if ( state == LAUNCHED && beamTargets.Num() ) {
		UpdateBeams();
	}
}

void d3wProjectileBFG::UpdateBeams() {
	idVec3 damagePoint;

	const idVec3 origin = GetPhysics()->GetOrigin();
	const bool tick = gameLocal.time >= nextDamageTime;
	const char *damage = spawnArgs.GetString( "def_damageFreq" );

	for ( int i = 0; i < beamTargets.Num(); i++ ) {
		beamTarget_t &bt = beamTargets[ i ];
		idEntity *ent = bt.target.GetEntity();
		if ( !ent || bt.modelDefHandle < 0 ) {
			continue;
		}
		AimBeam( bt, origin, ent );
		if ( tick ) {
			const bool inView = ent->health > 0 && !ent->IsHidden() && ent->CanDamage( origin, damagePoint );
			SetBeamColor( bt, inView ? 1.0f : 0.0f );
			if ( inView && !gameLocal.isClient && damage[0] ) {
				idVec3 dir = ent->GetPhysics()->GetOrigin() - origin;
				dir.Normalize();
				ent->Damage( this, owner.GetEntity(), dir, damage, 1.0f, INVALID_JOINT );
			}
		}
		gameRenderWorld->UpdateEntityDef( bt.modelDefHandle, &bt.renderEntity );
	}
	if ( tick ) {
		nextDamageTime = gameLocal.time + D3W_BFG_DAMAGE_FREQUENCY;
	}
}

void d3wProjectileBFG::Explode( const trace_t* collision, const idVec3& velocity, int removeDelay ) {
	idVec3 damagePoint;

	if ( collision && state == LAUNCHED && beamTargets.Num() ) {
		const idVec3 origin = GetPhysics()->GetOrigin();
		const float width = spawnArgs.GetFloat( "beam_widthExplode", "128" );
		const char *damage = spawnArgs.GetString( "def_damage" );

		for ( int i = 0; i < beamTargets.Num(); i++ ) {
			beamTarget_t &bt = beamTargets[ i ];
			idEntity *ent = bt.target.GetEntity();
			if ( !ent || bt.modelDefHandle < 0 ) {
				continue;
			}
			AimBeam( bt, origin, ent );
			if ( ent->health > 0 && !ent->IsHidden() && ent->CanDamage( origin, damagePoint ) ) {
				SetBeamColor( bt, 1.0f );
				bt.renderEntity.shaderParms[ SHADERPARM_BEAM_WIDTH ] = width;
				if ( !gameLocal.isClient && damage[0] && !ent->IsType( idPlayer::Type ) ) {
					idVec3 dir = ent->GetPhysics()->GetOrigin() - origin;
					dir.Normalize();
					ent->Damage( this, owner.GetEntity(), dir, damage, 1.0f, INVALID_JOINT );
				}
			} else {
				SetBeamColor( bt, 0.0f );
			}
			gameRenderWorld->UpdateEntityDef( bt.modelDefHandle, &bt.renderEntity );
		}
		PostEventMS( &EV_D3W_FreeBeams, D3W_BFG_BEAM_LINGER );
	}

	hhProjectileAutoCannonGrenade::Explode( collision, velocity, removeDelay );
}

void d3wProjectileBFG::FreeBeams() {
	for ( int i = 0; i < beamTargets.Num(); i++ ) {
		if ( beamTargets[ i ].modelDefHandle >= 0 ) {
			gameRenderWorld->FreeEntityDef( beamTargets[ i ].modelDefHandle );
			beamTargets[ i ].modelDefHandle = -1;
		}
	}
	beamTargets.Clear();
}

void d3wProjectileBFG::Event_FreeBeams() {
	FreeBeams();
}
