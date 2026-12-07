// d3weapons: Doom 3's powerups, which Prey took out: berserk, invisibility and
// the megahealth. The rules follow idPlayer's in Doom 3's GPL source:
//
// - Berserk: 1.7x speed and 1.7x damage dealt, Doom 3's melee (fists,
//   chainsaw) 30x damage and twice the reach, shots 2x damage against
//   actors, no damage from monsters. Picking it up raises the fists.
// - Invisibility: the player and everything bound to them, and the view
//   weapon, draw with Doom 3's invisibility shimmer ("mtr_d3w_invisibility").
// - Megahealth: health straight to the item's figure (200), over the maximum.
//
// The inventory keeps which powerups are on and when each runs out; saves
// hold them. A server sends the set to clients in the player's snapshot.

#include "../idlib/precompiled.h"
#pragma hdrstop

#include "prey_local.h"

// the duration of a powerup that a client learns of from a snapshot, or that
// is given without one
static const int D3W_POWERUP_DEFAULT_MSEC = 30000;

/*
================
idPlayer::PowerUpActive
================
*/
bool idPlayer::PowerUpActive( int powerup ) const {
	return powerup >= 0 && powerup < D3W_MAX_POWERUPS && ( inventory.powerups & ( 1 << powerup ) ) != 0;
}

/*
================
idPlayer::PowerUpModifier
================
*/
float idPlayer::PowerUpModifier( int type ) const {
	float mod = 1.0f;
	if ( PowerUpActive( D3W_BERSERK ) ) {
		switch ( type ) {
			case D3W_SPEED:
				mod *= 1.7f;
				break;
			case D3W_PROJECTILE_DAMAGE:
				mod *= 2.0f;
				break;
			case D3W_MELEE_DAMAGE:
				mod *= 30.0f;
				break;
			case D3W_MELEE_DISTANCE:
				mod *= 2.0f;
				break;
		}
	}
	return mod;
}

/*
================
idPlayer::GivePowerUp

msec 0 gives the default duration.
================
*/
bool idPlayer::GivePowerUp( int powerup, int msec ) {
	if ( powerup < 0 || powerup >= D3W_MAX_POWERUPS || powerup == D3W_MEGAHEALTH ) {
		gameLocal.Warning( "Player given power up %i, which is out of range", powerup );
		return false;
	}
	if ( msec <= 0 ) {
		msec = D3W_POWERUP_DEFAULT_MSEC;
	}
	inventory.powerups |= ( 1 << powerup );
	inventory.powerupEndTime[ powerup ] = gameLocal.time + msec;

	switch ( powerup ) {
		case D3W_BERSERK: {
			StartSound( "snd_berserk_third", SND_CHANNEL_MISC4, 0, false, NULL );
			if ( !gameLocal.isClient ) {
				// raise the fists, as Doom 3 does
				for ( int i = 0; i < MAX_WEAPONS; i++ ) {
					if ( !idStr::Icmp( spawnArgs.GetString( va( "def_weapon%d", i ) ), "weaponobj_d3_fists" ) ) {
						inventory.weapons |= ( 1 << i );
						SelectWeapon( i, true );
						break;
					}
				}
			}
			break;
		}
		case D3W_INVISIBILITY: {
			// remove any decals from the model
			if ( modelDefHandle != -1 ) {
				gameRenderWorld->RemoveDecals( modelDefHandle );
			}
			StartSound( "snd_invisibility", SND_CHANNEL_ANY, 0, false, NULL );
			break;
		}
	}
	UpdatePowerUpShaders();
	return true;
}

/*
================
idPlayer::GiveMegaHealth
================
*/
bool idPlayer::GiveMegaHealth( int amount ) {
	if ( health <= 0 ) {
		return false;
	}
	StartSound( "snd_megahealth", SND_CHANNEL_ANY, 0, false, NULL );
	if ( health < amount ) {
		health = amount;
	}
	return true;
}

/*
================
idPlayer::ClearPowerup
================
*/
void idPlayer::ClearPowerup( int i ) {
	if ( i < 0 || i >= D3W_MAX_POWERUPS ) {
		return;
	}
	inventory.powerups &= ~( 1 << i );
	inventory.powerupEndTime[ i ] = 0;
	if ( i == D3W_BERSERK ) {
		StopSound( SND_CHANNEL_MISC4, false );
	}
	UpdatePowerUpShaders();
}

/*
================
idPlayer::ClearPowerUps
================
*/
void idPlayer::ClearPowerUps( void ) {
	for ( int i = 0; i < D3W_MAX_POWERUPS; i++ ) {
		if ( PowerUpActive( i ) ) {
			ClearPowerup( i );
		}
	}
	inventory.powerups = 0;
	memset( inventory.powerupEndTime, 0, sizeof( inventory.powerupEndTime ) );
}

/*
================
idPlayer::WritePowerUpsToSnapshot / ReadPowerUpsFromSnapshot

The server's set, and the seconds each powerup has left (for the berserk
view's fade). A client takes them up as they change.
================
*/
void idPlayer::WritePowerUpsToSnapshot( idBitMsgDelta &msg ) const {
	msg.WriteBits( inventory.powerups, D3W_MAX_POWERUPS );
	for ( int i = 0; i < D3W_MAX_POWERUPS; i++ ) {
		if ( inventory.powerups & ( 1 << i ) ) {
			const int seconds = ( inventory.powerupEndTime[ i ] - gameLocal.time + 999 ) / 1000;
			msg.WriteBits( idMath::ClampInt( 0, 255, seconds ), 8 );
		}
	}
}

void idPlayer::ReadPowerUpsFromSnapshot( const idBitMsgDelta &msg ) {
	const int powerups = msg.ReadBits( D3W_MAX_POWERUPS );
	for ( int i = 0; i < D3W_MAX_POWERUPS; i++ ) {
		if ( powerups & ( 1 << i ) ) {
			const int msec = SEC2MS( msg.ReadBits( 8 ) );
			if ( !PowerUpActive( i ) ) {
				GivePowerUp( i, msec );
			} else if ( msec > 0 && idMath::Abs( inventory.powerupEndTime[ i ] - ( gameLocal.time + msec ) ) > 1500 ) {
				inventory.powerupEndTime[ i ] = gameLocal.time + msec;
			}
		} else if ( PowerUpActive( i ) ) {
			ClearPowerup( i );
		}
	}
}

/*
================
D3W_SetPowerUpShader

Draw an entity with the shader, or, given none, take back the one given.
================
*/
static void D3W_SetPowerUpShader( idEntity *ent, const idMaterial *shader, const idMaterial *given ) {
	if ( !ent ) {
		return;
	}
	renderEntity_t *render = ent->GetRenderEntity();
	if ( !render ) {
		return;
	}
	if ( shader ) {
		if ( render->customShader != shader ) {
			render->customShader = shader;
			ent->UpdateVisuals();
		}
	} else if ( given && render->customShader == given ) {
		render->customShader = NULL;
		ent->UpdateVisuals();
	}
}

/*
================
idPlayer::UpdatePowerUpShaders
================
*/
void idPlayer::UpdatePowerUpShaders( void ) {
	const char *name = spawnArgs.GetString( "mtr_d3w_invisibility" );
	const idMaterial *invisible = name[0] ? declManager->FindMaterial( name, false ) : NULL;
	if ( !invisible ) {
		return;
	}
	const idMaterial *shader = ( PowerUpActive( D3W_INVISIBILITY ) && health > 0 ) ? invisible : NULL;

	D3W_SetPowerUpShader( this, shader, invisible );
	// everything bound to the player: the head, the weapon in their hands
	for ( idEntity *ent = GetTeamMaster() ? GetTeamMaster() : this; ent != NULL; ent = ent->GetTeamChain() ) {
		if ( ent != this && ent->IsBoundTo( this ) ) {
			D3W_SetPowerUpShader( ent, shader, invisible );
		}
	}
	D3W_SetPowerUpShader( weapon.GetEntity(), shader, invisible );
}

/*
================
idPlayer::UpdatePowerUps

Every frame, on the server and on clients.
================
*/
void idPlayer::UpdatePowerUps( void ) {
	if ( !gameLocal.isClient ) {
		for ( int i = 0; i < D3W_MAX_POWERUPS; i++ ) {
			if ( PowerUpActive( i ) && inventory.powerupEndTime[ i ] <= gameLocal.time ) {
				ClearPowerup( i );
			}
		}
	}
	UpdatePowerUpShaders();
}
