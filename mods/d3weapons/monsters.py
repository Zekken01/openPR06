"""Doom 3's monsters in Prey.

Prey's game code keeps Doom 3's idAI class, and every script event Doom 3's
monster scripts call is still there with the same arguments; Prey's own "ai"
script object holds all of Doom 3's. So Doom 3's monsters can run on their own
scripts: their entityDefs, models, ragdolls, sounds and scripts are imported
from the Doom 3 install at build time.

A monster walks on its map's AAS for its size ("use_aas"): aas48 for most,
aas96 for the pinky and hell knight. Prey's campaign maps have aas48, some of
them aas96 in parts; Doom 3's deathmatch maps have no AAS at all. Where an
aas96 monster's spawn spot has no aas96, it walks on aas48 instead
("d3w_aas_fallback", read by the game module: patch_game.py section 30).
"""
import re

# every Doom 3 monster that walks or flies on aas48 or aas96 (Prey's maps have
# no other sizes): not the bosses, the mancubus (aas_mancubus), the sentry
# (a character) or the turret. monster_zombie_chainsaw and monster_zombie_zfem
# are left out too: Doom 3 doesn't ship their meshes.
MONSTERS = [
    "monster_zombie_maint", "monster_zombie_maint2", "monster_zombie_maint_bald", "monster_zombie_maint_fast",
    "monster_zombie_maint_flashlight", "monster_zombie_maint_no_jaw", "monster_zombie_maint_nojaw",
    "monster_zombie_maint_skinny", "monster_zombie_maint_wrench", "monster_zombie_boney",
    "monster_zombie_fat", "monster_zombie_fat2", "monster_zombie_fat_wrench", "monster_zombie_jumpsuit",
    "monster_zombie_labcoat_limb", "monster_zombie_labcoat_neckstump", "monster_zombie_labcoat_pipe",
    "monster_zombie_labcoat_skinny", "monster_zombie_suit_bloodymouth", "monster_zombie_suit_neckstump",
    "monster_zombie_suit_skinny", "monster_zombie_tshirt_bald", "monster_zombie_tshirt_blown",
    "monster_zombie_morgue", "monster_zombie_sawyer", "monster_zombie_bernie",
    "monster_zombie_commando", "monster_zombie_commando_cgun",
    "monster_zsec_pistol", "monster_zsec_pistol_slowfire", "monster_zsec_machinegun", "monster_zsec_shotgun",
    "monster_zsec_shield",
    "monster_demon_imp", "monster_demon_imp_crawler", "monster_demon_maggot", "monster_demon_trite",
    "monster_demon_tick", "monster_demon_cherub", "monster_demon_wraith", "monster_demon_revenant",
    "monster_demon_archvile", "monster_demon_pinky", "monster_demon_hellknight",
    "monster_flying_lostsoul", "monster_flying_cacodemon",
]
# their scripts, in the order Doom 3's doom_main.script includes them
SCRIPTS = [
    "script/ai_monster_base.script",
    "script/ai_monster_zombie_base.script",
    "script/ai_monster_demon_archvile.script",
    "script/ai_monster_demon_cherub.script",
    "script/ai_monster_demon_hellknight.script",
    "script/ai_monster_demon_imp.script",
    "script/ai_monster_demon_maggot.script",
    "script/ai_monster_demon_pinky.script",
    "script/ai_monster_demon_revenant.script",
    "script/ai_monster_demon_trite.script",
    "script/ai_monster_demon_wraith.script",
    "script/ai_monster_flying_lostsoul.script",
    "script/ai_monster_flying_cacodemon.script",
    "script/ai_monster_zombie.script",
    "script/ai_monster_zombie_morgue.script",
    "script/ai_monster_zombie_sawyer.script",
    "script/ai_monster_zombie_bernie.script",
    "script/ai_monster_zombie_commando_cgun.script",
    "script/ai_monster_zombie_commando_tentacle.script",
    "script/ai_monster_zombie_security_pistol.script",
]
# the bosses a hell portal's arena has (hellportals.py), with their scripts.
# Those aren't included from prey_main.script, whose program every save checks:
# the trip's own script holds them (import_bosses), and the game module
# compiles it when the trip's host map loads.
BOSSES = {
    "monster_boss_cyberdemon": "script/ai_monster_boss_cyberdemon.script",
}
SCRIPT_DIR = "script/d3w"
# names Prey took for script events (prey_events.script): monster_base's
# "resurrect" flag and the gun zombies' "fire" flag get other names
RENAMES = [(r'(?<![\w"])' + name + r'(?![\w"])(?!\s*\()', "d3w_" + name) for name in ("resurrect", "fire")]
INCLUDE_ANCHOR = '#include "script/d3w_weapons.script"'


# Prey's own scripts define some of the same constants, to the same values:
# Doom 3's copies would only warn of redefinitions
DEFINE_RE = re.compile(r"(?m)^[ \t]*#define[ \t]+(\w+)[ \t]+([^\r\n]*?)[ \t]*(?://[^\r\n]*)?\r?$")


def script_defines(r):
    """{name: value words} of the #defines in Prey's scripts."""
    out = {}
    for name in sorted(r.prey_files):
        if name.startswith("script/") and name.endswith(".script"):
            for n, v in DEFINE_RE.findall(r.prey.read(name).decode("latin-1")):
                out.setdefault(n, v.split())
    return out


def port_script(r, mi, d3, path, prey_defines):
    """A Doom 3 monster script for Prey, with the entityDefs it names by string imported."""
    text = d3.read(path).decode("latin-1")
    # the entityDefs a script spawns or attacks with by name
    # ("archvile_flamewall"); the ones Prey has are its map classes
    for name in sorted(set(re.findall(r'"(\w+)"', text))):
        if not r.prey_has("entitydef", name) and mi.flatten(name) is not None:
            mi.entitydef(name)
    for pat, new in RENAMES:
        text = re.sub(pat, new, text)
    return DEFINE_RE.sub(lambda m: "// (Prey defines it too) " + m.group(0).lstrip()
                         if prey_defines.get(m.group(1)) == m.group(2).split() else m.group(0), text)


def import_bosses(r, mi, d3):
    """Adds the bosses' entityDefs to mi; returns {boss: its script, ported}.

    A boss script goes into the script of the trip whose arena has the boss,
    whole, not included: a save lists every file its program compiled, and its
    load compiles each again. Compiled on its own, it doesn't see the #defines
    of the program's other scripts (Prey's, and the monsters' ported from Doom
    3, which win, as they come later), so it gets copies of the ones it uses.
    """
    r.entitydef_hook = mi.entitydef
    mi.keep_names = True
    prey_defines = script_defines(r)
    defines = dict(prey_defines)
    for path in SCRIPTS:
        defines.update((n, v.split()) for n, v in DEFINE_RE.findall(d3.read(path).decode("latin-1")))
    out = {}
    for name, path in BOSSES.items():
        if mi.flatten(name) is None:
            raise SystemExit(f"Doom 3 entityDef {name} not found")
        mi.entitydef(name)
        text = port_script(r, mi, d3, path, prey_defines)
        own = {n for n, _ in DEFINE_RE.findall(text)}
        used, todo = set(), set(re.findall(r"\b[A-Za-z_]\w*\b", text))
        while todo:  # and the ones their values use
            n = todo.pop()
            if n in defines and n not in own and n not in used:
                used.add(n)
                todo.update(re.findall(r"\b[A-Za-z_]\w*\b", " ".join(defines[n])))
        # some are the compiler's own (true, the anim channels): left as they are
        head = "".join(f"#ifndef {n}\n#define {n} {' '.join(defines[n])}\n#endif\n" for n in sorted(used))
        out[name] = head + text
    mi.keep_names = False
    r.entitydef_hook = None
    return out


def import_monsters(r, mi, d3, prey_main):
    """Adds the monsters' entityDefs to mi (an import_maps.MapImporter).
    Returns ({code path: bytes}, prey_main.script with the scripts included)."""
    # the scripts name some defs by string ("melee_impLeapAttack"), and the
    # anims' frame commands name others: both keep Doom 3's names
    r.entitydef_hook = mi.entitydef
    mi.keep_names = True
    for name in MONSTERS:
        keys = mi.flatten(name)
        if keys is None:
            raise SystemExit(f"Doom 3 entityDef {name} not found")
        new = mi.entitydef(name)
        if keys.get("use_aas") == "aas96":
            mi.defs[new].append(("d3w_aas_fallback", "aas48"))
    prey_defines = script_defines(r)
    code = {}
    includes = []
    for path in SCRIPTS:
        dst = SCRIPT_DIR + "/" + path.rsplit("/", 1)[-1]
        code[dst] = port_script(r, mi, d3, path, prey_defines).encode("latin-1")
        includes.append(f'#include "{dst}"')
    mi.keep_names = False
    r.entitydef_hook = None
    at = prey_main.find(INCLUDE_ANCHOR)
    if at < 0:
        raise SystemExit("prey_main.script: the d3weapons include is missing")
    eol = prey_main.find("\n", at)
    eol = len(prey_main) if eol < 0 else eol + 1
    block = "// d3weapons: Doom 3's monsters (monsters.py)\n" + "\n".join(includes) + "\n"
    return code, prey_main[:eol] + block + prey_main[eol:]
