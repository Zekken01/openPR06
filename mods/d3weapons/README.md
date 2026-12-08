# Doom 3 Weapons for openPR06

Adds all twelve Doom 3 weapons to Prey (openPR06), alongside Prey's own. Assets are copied from your own Doom 3 install when the mod is built; nothing from Doom 3 is stored in this folder.

## Playing

- Launch openPR06 and pick **Doom 3 Weapons** in the Mods menu. Alternatively, start it with `+set fs_game d3weapons`.
  - openPR06 builds up to commit `74f2c270` crash when the Mods menu's LOAD MOD reloads into this mod. This is an engine bug, fixed by [themuffinator/openPR06#82](https://github.com/themuffinator/openPR06/pull/82).
  - Until your build has that fix, start the mod with `+set fs_game d3weapons` instead.
- Get the weapons with `give all`, or one at a time with `give weapon_d3_pistol` (and the other `weapon_d3_*` names).
- Number keys cycle through every weapon on that key:

  | Key | Weapons |
  |---|---|
  | 1 | Prey wrench, then fists, chainsaw, flashlight |
  | 2 | Prey rifle, then pistol |
  | 3 | Prey crawler grenades, then hand grenades |
  | 4 | Prey leech gun, then plasma gun, BFG |
  | 5 | Prey auto cannon, then machine gun, chaingun |
  | 6 | Prey acid sprayer, then shotgun |
  | 7 | Prey launcher, then rocket launcher |
  | 8 | Soul cube |

  `_impulse<64+N>` selects weapon slot N directly; the Doom 3 slots are 16-27.
- The weapon wheel (hold Q) shows Prey's weapons on the inner ring and the Doom 3 weapons on an outer ring. Push the selector further out to reach the outer ring. A number key pressed while the wheel is open steps through that key's weapons.
- The weapon bar at the top of the HUD, shown when you switch weapons, has a second row for the Doom 3 weapons you hold. The row is in the wheel's order, with each weapon's ammo underneath.
- The mouse wheel (next/previous weapon) steps through the weapon bar's order: Prey's row, then the Doom 3 row.
- Reload is R (`_impulse13`), as in Doom 3.
  - A first launch with the mod binds it, and so does Options > Reset Defaults > Controls. A config you already have keeps its own bindings.
  - The Options page has no Reload row. Its binding rows are fixed in the openPR06 engine, which the mod doesn't change. To reload with another key, run `bind <key> _impulse13` in the console.
- Bullets leave Doom 3's impacts: bullet holes, smoke and sparks, wounds, blood splats and impact sounds.
- Hand grenades: tap fire for a quick throw, or hold it to wind up and release to throw. They bounce, then explode after 3 seconds, or at once on hitting a player. The blast leaves a scorch mark and throws shrapnel.
- The machine gun, chaingun, plasma gun and BFG show their ammo on the screen built into the weapon, as in Doom 3. The BFG glows as it charges, and its screen shows the charge.
- BFG: hold fire to charge, release to fire. A full charge takes 2 seconds. Hold it half a second longer and it overcharges: the cells blow up in your hands.
- The BFG ball draws a beam to every player and monster it can see within range, hurting each one three times a second while it flies. When it explodes, the beams flare and hit monsters once more.
- The soul cube charges from kills, five to a charge. It hunts the nearest monster in view, and firing it heals you up to 100 health.
- In third person, players hold the Doom 3 weapons in their hands and use Doom 3's own animations: idle, aim, raise, lower, fire and reload for each weapon. This covers other players in multiplayer, and Tommy in singleplayer (`pm_thirdperson 1`, mirrors).
  - Prey's player skeleton differs from Doom 3's, so the build retargets Doom 3's player animations onto it (`retarget.py`). Singleplayer Tommy has his own mesh, so the build makes a second set for him.
  - Only the upper body is retargeted. The legs keep Prey's own animations: its idle stance when standing, and its walk and run when moving.
- Hosting multiplayer: the mod ships its own game DLL, so the server needs `net_serverAllowServerMod 1`. Every client needs the same mod.

## Doom 3 deathmatch maps

The mod brings Doom 3's five deathmatch maps into Prey multiplayer: Tomiko Reactor (`game/mp/d3dm1`), Delta Lab (`d3dm2`), Frag Chamber (`d3dm3`), The Edge 2 (`d3dm4`) and Lights Out (`d3dm5`). They are listed for Deathmatch and Team DM when you create a server, or start one with `si_map game/mp/d3dm1`.

- The maps keep Doom 3's textures, lights, models, sounds, screens and map scripts.
- Weapon, ammo, medkit and armor pickups give the mod's Doom 3 weapons and ammo, health and armor.
- Items respawn after Doom 3's times: 20 seconds, invisibility 1 minute, berserk and megahealth 3 minutes (d3dm1's berserk 1 minute).
- Armor works as in Doom 3.
  - It takes 60% of the damage you take in multiplayer (`g_armorProtectionMP`), and 30% in singleplayer (`g_armorProtection`), until it runs out.
  - It goes up to 200 in multiplayer and 125 in singleplayer.
  - It starts at 0 on every multiplayer spawn. In singleplayer it carries through saves and level changes. Saves from builds before armor was saved don't load: their map starts over.
  - `give armor` and `give all` fill it, in singleplayer too.
  - The HUD shows it as a green bar with a count, beside the health figure, in singleplayer and multiplayer.
  - Prey had taken armor out. The mod's game module puts it back.
- Powerups work as in Doom 3. Prey had taken them out; the mod's game module puts them back.
  - Berserk (d3dm1, in the reactor pit, and d3dm4), for 30 seconds:
    - You move 1.7 times as fast and deal 1.7 times the damage.
    - The Doom 3 fists and chainsaw do 30 times their damage with twice the reach, and shots that hit a player or monster do twice theirs on top.
    - Monsters can't hurt you.
    - Picking it up raises the fists, and the view streaks and reddens, fading over the last 10 seconds.
  - Invisibility (d3dm3, d3dm5), for 30 seconds: you, the gun in your hands and your view weapon draw as Doom 3's shimmer. Other players see no name over you, and their crosshair doesn't turn red on you.
  - Megahealth (d3dm2, d3dm3): health straight to 200, over the usual 100.
  - `give berserk`, `give invis` and `give megahealth` give them. `give all` leaves them out, as in Doom 3.
  - Dying ends them. Singleplayer saves keep them, so saves from builds before the powerups don't load: their map starts over.
  - Players with berserk don't glow: Doom 3's glow is part of its marine model, which Prey's players don't have.
- A taken multiplayer item stays as Prey's electric ghost of itself until it comes back. On the Doom 3 items the ghost leaves out their glows, flames and halos.
- Fuel barrels and air tanks explode when shot, as in Doom 3. The blast does up to 300 damage within 140 units, and sets off the barrels near it. It comes with Doom 3's fireball, flash, sound and scorch mark, and barrels throw their lid and pieces. The player who set one off takes half damage.
  - A barrel comes back 2 minutes later, once no player is within 256 units of where it stood.
  - Prey had dropped Doom 3's exploding barrel. The mod's game module puts it back.
- The HUD shows Doom 3's location names.

## Doom 3's marine in multiplayer

The multiplayer character list gains Doom 3's marine, plain and in Doom 3's four team colors: red, green, blue and yellow (`ui_modelNum` 19 to 23).

- The build fits the marine's mesh onto Prey's multiplayer skeleton (`marine.py`), so he uses Prey's player animations and holds both games' weapons.
- His spirit form and death fade use Prey's own effects, drawn with his textures.
- His portraits are made from Doom 3's marine face in Prey's portrait frame, tinted for each team color.

## Doom 3's monsters

The mod brings Doom 3's monsters into Prey's singleplayer maps, running on Doom 3's own monster scripts (`monsters.py`). Spawn them from the console with `spawn <name>`. They keep Doom 3's entityDef names, such as `monster_demon_imp`, `monster_zombie_maint`, `monster_demon_pinky` and `monster_flying_lostsoul`.

- The roster is every Doom 3 monster that walks or flies on its 48- or 96-unit navigation (AAS):
  - zombies (maintenance, fat, labcoat, suit, t-shirt, female, boney, morgue, chainsaw, Bernie), commandos, Z-Secs
  - imps, maggots, trites, ticks, cherubs, wraiths, revenants, archviles, lost souls, cacodemons
  - pinkies and hell knights, which use 96-unit navigation
- Prey's campaign maps have 48-unit navigation. These also have 96-unit navigation, though only in parts of each map: `game/biolabsb`, `girlfriendx`, `harvestera`, `harvesterb`, `keeperfortress`, `salvage`, `salvageboss`, `spindlea` and `spindleb`.
  - A pinky or hell knight that spawns where its map has no 96-unit navigation walks on the 48-unit navigation instead. That navigation can lead it into a gap narrower than itself, where it gets stuck.
  - Doom 3's deathmatch maps have none, so monsters there stand where they spawned.
- The bosses and the mancubus are left out: Prey's maps have no navigation for their size. The Cyberdemon is the exception, for the last hell portal, whose arena brings its own navigation. There, only the soul cube hurts it.
- Prey's game code keeps Doom 3's monster code, and its scripts keep every script event Doom 3's monsters use. Two of Doom 3's script variables, `resurrect` and `fire`, are Prey script events, so the build renames them.
- Gunmen and fireball throwers attack from range: Z-Secs, commandos, imps, revenants, hell knights and cacodemons. Prey had broken this for monsters outside its own class, in three places. The mod's game module fixes them:
  - Doom 3's monsters never saw their enemy, so they never chose a ranged attack.
  - Prey's animations hand `launch_missile` to an event only Prey's own monsters answer, so the shot never left the hand.
  - Prey's projectiles weren't given their owner, so a shot could hit the monster that fired it.
- Their shots fly as Prey projectiles. The build maps Doom 3's projectile keys onto Prey's: trails, impact particles and scorch marks become fx, and the revenant's rockets home in on players.
- A Z-Sec or commando drops its gun when it dies. Picking it up gives you the mod's Doom 3 weapon of that name.
- Saves made while a Doom 3 monster fights load. openPR06's save checks had refused them, because Doom 3's monster scripts wait in events that keep their arguments on the script stack. The mod's game module accepts such a stack.

## Hell portals

In Prey's singleplayer campaign, hell portals lead into Doom 3's hell, where demons guard each weapon. Kill the demons that come out, step through, fight your way to the weapon, and come back through the exit.

- The Doom 3 fists are yours from the start of the campaign. The other weapons come from nine portals, in Doom 3's order:

  | Prey map | Hell | Weapons | Guards |
  |---|---|---|---|
  | `game/feedingtowerc` | `hell1` | pistol, flashlight | imps, a lost soul |
  | `game/feedingtowerd` | `hell1` | machine gun | imps, a maggot, a lost soul |
  | `game/salvage` | `hell1` | shotgun, hand grenades | imps, maggots, a lost soul |
  | `game/biolabsa` | `hell1` | chaingun | a pinky, imps, a wraith |
  | `game/biolabsb` | `hell1` | plasma gun | a cacodemon, a pinky, a wraith, imps |
  | `game/harvestera` | `hell1` | chainsaw | a revenant, a cacodemon, a pinky, a wraith |
  | `game/harvesterb` | `hell1` | rocket launcher | a hell knight, a revenant, a cacodemon, imps |
  | `game/spindlea` | `hell1` | BFG | an archvile, hell knights, a revenant, a cacodemon |
  | `game/keeperfortress` | `hellhole` | soul cube | the Cyberdemon, imps, a lost soul |

- A portal tears open, red, when you come near its spot and see it. Demons of hell come out with Doom 3's teleport effect. Nothing passes through until they are dead.
- The portal shows hell live, as Prey's portals do, and you walk through it. It closes behind you.
- The first eight portals each open onto a different region of Doom 3's `hell1`, with its rock, fire, lights, demons and items. The weapons lie in the open, each under a red light, where the build placed them, with their guards around them. The guards get tougher with each portal. Doors out of the region are locked, and invisible walls close its other ways out. Doom 3's scripts, cinematics and level changes are left out, and so is `hell1`'s own chainsaw.
- The last portal opens onto `hellhole`, where the Cyberdemon guards the soul cube. You come out on the rock floor of its cavern, where Doom 3 brings you in, facing the cube. Only the soul cube hurts it, and four hits kill it. While it lives, waves of lesser demons teleport in, so the cube can charge on their deaths. Its death opens the way back.
- Taking the weapon (in `hellhole`, killing the Cyberdemon) opens the way back: a red portal near it, into the Prey map where you went in. You keep everything you picked up.
- Each portal opens once.
- Saves work on both sides of a portal. A save of one of these maps from before the portals loads too, and its portal is there.
- A save from an earlier version of the mod, whose portals led into the Doom 3 places where each weapon is first found, loads with the new arena in place of the old. If you were inside the old arena, you are back at the portal in the Prey map, and it is open. The mod keeps those versions' portal scripts (`script/d3w_hellportals/<portal>.script`), which such saves name, so they still load.
- The build bakes each hell region into its Prey map's compiled files, past the Prey map's far side (`bake.py`, `hellportals.py`, `content/hellportals.json`):
  - the Doom 3 entities go into the .map, with the placed weapons, their lights and their guards;
  - its surfaces go into the .proc, as one more area;
  - its collision goes into the .cm, and its navigation into the .aas48 and .aas96;
  - for `hellhole`, the Cyberdemon's own navigation goes into a .aas_cyberdemon, a size Prey's maps lack. The mod adds it to Prey's navigation sizes.
  - The build fails if a weapon or the exit can't be walked to from the arrival on the region's navigation.
- The portals are Prey's own glow portals, in the red of its level-end portals. The game module runs each trip (`game/src/d3w_hellportal.cpp`).

## Building

1. Run `python -I build_mod.py`. It reads Doom 3 from `--doom3` (default: the Steam install) and openPR06 from `--openpr06`. It writes `build/d3weapons/` and installs to `<openPR06>/d3weapons`. Pass `--no-install` to only build.
   - The deathmatch maps come from `import_maps.py`. They take the asset pk4 from about 50 MB to about 270 MB, so make sure the drive has room. Pass `--no-maps` to leave them out.
   - The monsters add about 150 MB of assets (uncompressed) on top.
   - Prey's engine reads Doom 3's .map, .proc and .cm files as they are. The import renames the materials and other assets the maps use, where Prey already has one of that name. Doom 3's entity classes become generated `d3w_*` entityDefs.
2. The game DLL (`game/game_x64.dll`) is prebuilt. It is not in the git branch. To rebuild it:
   1. Clone openPR06 with its full history, check out commit `74f2c270`, and run `python -I game/patch_game.py <checkout>/src`.
      - Don't use a shallow clone (`--depth`) or a ZIP download. The game module's build number is the checkout's commit count, and openPR06 refuses saves stamped below build 640. The script stops on such a checkout.
      - The script is idempotent, and it copies in `game/src/game_weaponwheel.cpp`, `game/src/d3w_projectilebfg.cpp`, `game/src/d3w_powerups.cpp`, `game/src/d3w_explodingbarrel.cpp` and `game/src/d3w_hellportal.cpp`.
      - Meson lists source files when it configures. After the patch adds a file, run `meson_setup.ps1 setup --reconfigure builddir-game` on an existing build folder.
      - The `d3weapons` branch of [Zekken01/openPR06](https://github.com/Zekken01/openPR06/tree/d3weapons) already has these changes in `src/`, with this folder under `mods/d3weapons/`. There, skip to the build.
   2. Build the game module only: `tools/build/meson_setup.ps1 setup builddir-game --buildtype=release --wrap-mode=forcefallback -Dbuild_engine=false -Dbuild_games=true`, then `meson_setup.ps1 compile -C builddir-game`.
   3. Copy `builddir-game/basepr/game_x64.dll` to `game/`.
3. The wheel document (`content/guis/hud/weapon_wheel.rui`) and the weapon-name string tables are generated. Run `python -I game/build_weapon_wheel.py <openPR06 checkout>` after changing `wheel_outer`, icons or titles in `content/weapons.json`. The outer ring holds at most 12 weapons.

Saves made with the mod are not compatible with unmodded openPR06, because the weapon and ammo arrays are larger. The mod keeps its saves in its own folder.

openPR06 loads a save only into a game module built from the same save-related source, and otherwise starts the map over. The mod's game module also reads the saves of its earlier builds whose saved data is the same: `D3W_COMPATIBLE_SAVE_STAMPS` in `game/patch_game.py` lists them. After a change that leaves the saved data alone, add the stamp of the previous build to that list.
