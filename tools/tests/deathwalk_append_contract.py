#!/usr/bin/env python3
"""openPR06: a single-player map loads with its deathwalk level appended, so
a dead player deathwalks.

PREY's game code appends a deathwalk level (maps/game/deathwalkN, named by
the mapDef's "deathwalkmap" in def/maps.def) only when serverinfo
"shouldappendlevel" says the engine loaded it: idGameLocal::DeathwalkMapLoaded,
which hhPlayer's death checks before it starts a deathwalk. PREY's engine set
that key and appended the level's .proc to the render world; openPR06's set
neither, and its collision AppendMap was an empty stub, so every death went to
the death menu.

- Session: Session_DeathwalkMapForMap picks the level (the mapDef's, or
  defaultMap's; "none", g_deathwalk 0, multiplayer and missing files give
  none), the render world loads with it (InitFromMapAppending), and both
  serverinfo keys say what the world holds before the game reads them.
- Renderer (render API 42): AppendProcArea makes the level's one area model
  the area after the map's last and, as PREY's renderer did, puts one node in
  front of the map's area tree: the plane z = 100000, the area above it.
- Collision: AppendMap loads the level's .cm under its own name, and the
  current map's "dw_" model names find its models.
- Game: a save from before has one area fewer and still loads.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def body(source: str, signature: str) -> str | None:
    start = source.find(signature)
    if start < 0:
        return None
    open_brace = source.find("{", start)
    depth = 0
    for i in range(open_brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[open_brace:i + 1]
    return None


def require(failures: list[str], condition: bool, message: str) -> None:
    if not condition:
        failures.append(message)


def check_session(failures: list[str]) -> None:
    session = strip_comments(read("src/framework/Session.cpp"))

    pick = body(session, "static idStr Session_DeathwalkMapForMap(")
    require(failures, pick is not None, "Session.cpp has no Session_DeathwalkMapForMap")
    if pick is not None:
        for needle, why in (
            ('"deathwalkmap"', "reads the mapDef's deathwalkmap"),
            ('"defaultMap"', "falls back to defaultMap"),
            ('"none"', "treats \"none\" as no level"),
            ("Session_IsMultiplayerGameType", "appends nothing in multiplayer"),
            ("ReadFile(", "checks the level's files exist"),
            ("g_deathwalk.GetBool()", "lets g_deathwalk 0 turn appending off"),
        ):
            require(failures, needle in pick, f"Session_DeathwalkMapForMap no longer {why}")
    require(failures, re.search(r'idCVar\s+g_deathwalk\(\s*"g_deathwalk",\s*"1",\s*CVAR_SYSTEM \| CVAR_BOOL', session)
            is not None, "PREY's g_deathwalk cvar (system, bool, on) is gone")

    change = body(session, "void idSessionLocal::ExecuteMapChange(")
    require(failures, change is not None, "Session.cpp has no idSessionLocal::ExecuteMapChange")
    if change is None:
        return
    load = change.find("rw->InitFromMapAppending(")
    require(failures, load >= 0, "ExecuteMapChange does not load the world with InitFromMapAppending")
    require(failures, "rw->InitFromMap(" not in change,
            "ExecuteMapChange still loads the world without the appended level")
    keys = [m.start() for m in re.finditer(r'mapSpawnData\.serverInfo\.\w+\(\s*"(?:shouldappendlevel|deathwalkmap)"', change)]
    require(failures, len(keys) >= 4, "ExecuteMapChange does not set and clear shouldappendlevel and deathwalkmap")
    game_init = [m.start() for m in re.finditer(r"game->(?:SetServerInfo|InitFromSaveGame|InitFromNewMap)\(", change)]
    if keys and game_init:
        require(failures, load < min(keys) and max(keys) < min(game_init),
                "ExecuteMapChange sets the deathwalk keys after the game reads serverinfo")

    # a save made during a deathwalk loads, but the return from it is lost:
    # PREY's SaveGame refused it with the dead player's message, and the
    # session's other saves skip it as they skip a dead player
    save = body(session, "bool idSessionLocal::SaveGame(")
    require(failures, save is not None and re.search(
                r'GetInt\(\s*"health"\s*\)\s*<=\s*0\s*\|\|\s*game->PlayerIsDeathwalking\(\)', save) is not None,
            "SaveGame does not refuse a deathwalking player as it does a dead one")
    for name in ("bool idSessionLocal::CanSaveForRendererRestart(", "bool idSessionLocal::SaveForSuspension("):
        guard = body(session, name)
        require(failures, guard is not None and "game->PlayerIsDeathwalking()" in guard,
                f"{name.split('::')[1].rstrip('(')} does not skip a deathwalking player")
    menu = strip_comments(read("src/framework/Session_menu.cpp"))
    page = body(menu, "bool idSessionLocal::RetainedSaveGame(")
    require(failures, page is not None and "game->PlayerIsDeathwalking()" in page,
            "the retained Save Game page does not refuse a deathwalking player")


def check_renderer(failures: list[str]) -> None:
    api = read("src/renderer/RenderModuleAPI.h")
    require(failures, "#define RENDER_API_VERSION\t\t\t42" in api, "render API is not 42")

    world_h = strip_comments(read("src/renderer/RenderWorld.h"))
    keyframe = world_h.find("virtual void\t\t\tWriteDemoKeyframe(")
    append = world_h.find("InitFromMapAppending(")
    appended = world_h.find("AppendedMapName(")
    require(failures, keyframe >= 0 and keyframe < append < appended,
            "idRenderWorld's InitFromMapAppending and AppendedMapName are not its last entries")

    load = strip_comments(read("src/renderer/RenderWorld_load.cpp"))
    init = body(load, "bool idRenderWorldLocal::InitFromMap( const char *name )")
    require(failures, init is not None and "InitFromMapAppending( name, NULL )" in init,
            "InitFromMap does not load through InitFromMapAppending")

    appending = body(load, "bool idRenderWorldLocal::InitFromMapAppending(")
    require(failures, appending is not None, "RenderWorld_load.cpp has no InitFromMapAppending")
    if appending is not None:
        call = appending.find("AppendProcArea(")
        finalize = appending.rfind("R_RenderWorld_FinalizeLoadedWorld( *this )")
        require(failures, 0 <= call < finalize, "the level is not appended before the world is finalized")
        require(failures, re.search(r"cacheSettingsKey\s*\+=", appending) is not None,
                "a world with an appended level shares the map's own cache entry")
        require(failures, "appendedLevelMatches" in appending,
                "a retained world is kept whatever level it was appended")

    parse = body(load, "idRenderModel *idRenderWorldLocal::ParseModel(")
    require(failures, parse is not None and re.search(r'token\s*=\s*va\(\s*"_area%i",\s*appendAreaNum', parse),
            "ParseModel does not renumber an appended level's area model")

    area = body(load, "bool idRenderWorldLocal::AppendProcArea(")
    require(failures, area is not None, "RenderWorld_load.cpp has no AppendProcArea")
    if area is not None:
        # PREY's R_ParseNodes put one node in front of the tree when the
        # session appended a level: plane (0 0 1 -100000), front the last
        # area, back node 1 (the old root), every other node numbered on by one
        for needle, why in (
            ("APPEND_SPLIT_Z = 100000.0f", "splits the world at PREY's z = 100000"),
            ("idPlane( idVec3( 0.0f, 0.0f, 1.0f ), APPEND_SPLIT_Z )", "puts the split node in front of the tree"),
            ("newNodes[0].children[0] = -1 - appendArea", "sends the points above the split to the appended area"),
            ("newNodes[0].children[1] = 1", "sends the points below the split to the map's own tree"),
            ("newNodes[ i + 1 ]", "renumbers the map's own nodes by one"),
            ("ClearWorld()", "gives a map without areas PREY's single area below the split"),
            ("SetupAreaRefs()", "sets the area lists up again after the areas move"),
            ("appendBounds[0][2] <= APPEND_SPLIT_Z", "refuses an area reaching below the split"),
            ("mapBounds[1][2] >= APPEND_SPLIT_Z", "refuses a map reaching above the split"),
            ("R_RenderWorldCacheValidateNodeGraph(", "validates the new area tree"),
            ("SkipBracedSection(", "skips the level's own portals and nodes"),
        ):
            require(failures, needle in area, f"AppendProcArea no longer {why}")
        # an area's light grid holds idStrs that point into themselves: a
        # whole-area memcpy into the bigger array left them pointing into the
        # freed one, and SetupAreaRefs' Clear freed that (heap corruption)
        require(failures, "memcpy( static_cast<void *>( newAreas )" not in area
                and ".portals = portalAreas[i].portals" in area,
                "AppendProcArea copies whole areas; their light grids' strings point into the old array")


def check_collision(failures: list[str]) -> None:
    header = strip_comments(read("src/cm/CollisionModel_local.h"))
    require(failures, re.search(r"virtual void\s+AppendMap\(", header) is not None,
            "idCollisionModelManagerLocal does not override AppendMap")

    cm = strip_comments(read("src/cm/CollisionModel_load.cpp"))
    append = body(cm, "void idCollisionModelManagerLocal::AppendMap(")
    require(failures, append is not None, "CollisionModel_load.cpp has no AppendMap")
    if append is not None:
        require(failures, "LoadCollisionModelFile(" in append, "AppendMap does not load the level's .cm")
        require(failures, "AddToMapModelReferenceCounts(" in append, "AppendMap does not reference the level")

    names = body(cm, "const char *idCollisionModelManagerLocal::GetFullModelName(")
    require(failures, names is not None and '"dw_"' in names and "appendedMapName" in names,
            "GetFullModelName does not find the current map's dw_ models in the appended level")

    free = body(cm, "void idCollisionModelManagerLocal::FreeMap(")
    require(failures, free is not None and "ReleaseAppendedMap()" in free,
            "FreeMap does not release the appended level")


def check_game(failures: list[str]) -> None:
    game = strip_comments(read("src/game/Game_local.cpp"))
    restore = body(game, "bool idGameLocal::InitFromSaveGame(")
    require(failures, restore is not None, "Game_local.cpp has no InitFromSaveGame")
    if restore is not None:
        require(failures, "num == numAreas - 1" in restore and "AppendedMapName()" in restore,
                "a save from before the deathwalk level was appended no longer loads")
        require(failures, "new idLocationEntity *[ numAreas ]" in restore,
                "locationEntities is not sized for the appended area")

    player = strip_comments(read("src/Prey/game_player.cpp"))
    require(failures, "gameLocal.DeathwalkMapLoaded()" in player,
            "hhPlayer no longer asks DeathwalkMapLoaded before a deathwalk")


def main() -> int:
    failures: list[str] = []
    check_session(failures)
    check_renderer(failures)
    check_collision(failures)
    check_game(failures)
    if failures:
        for failure in failures:
            print(f"FAILED: {failure}")
        return 1
    print("deathwalk_append_contract: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
