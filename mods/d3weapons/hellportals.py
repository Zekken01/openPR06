"""Hell portals: Doom 3 arenas baked into Prey's campaign (content/hellportals.json).

Each trip names a Doom 3 singleplayer map, the weapon pickups the player comes
for there, and the Prey map and spot where its portal opens. The Doom 3 map is
joined to that Prey map (bake.py), so the portal is a real Prey portal: it
shows the arena live, and walking through it is a step, not a level load.

The arena is cut down from the Doom 3 map:

- It is the pickups' portal areas (the .proc's) and every area within "hops"
  visportals of them (3 unless the trip says). Each visportal out of it gets a
  seal (an invisible wall), and a door across one is locked. The areas within
  VIEW_HOPS more visportals keep their surfaces, lights and props, so what
  shows past a seal is the map; past those the areas are left empty.
- Monsters, items, triggers and targets stay only in the arena, and only the
  monsters monsters.py imports. A weapon pickup stays only if it is this
  trip's weapon or an earlier trip's. A locked door wholly in the arena is
  unlocked: the story that opened it is gone.
- Map scripts, cinematics, characters, PDAs and level changes are left out,
  and so is every "call" of a script function. So is the Doom 3 map's
  worldspawn: the level is the Prey map. Kept from the map's script are the
  functions the arena's guis run (a crane's panels) and what the map's
  start-up does to their entities (gui_scripts), in a script of the trip's
  own that the game module compiles.
- Every entity's name gets the trip's prefix (d3w_hp_<trip>_), and every key
  naming another kept entity follows.

The build adds, in the Prey map, the trip's d3w_hellportal (the game module's
d3wHellPortalTrip, which runs it) and its portal ("gate"); in the arena, the
arrival portal the player comes through, where the arena's player start
would be (the biggest floor of its farthest areas), and the exit, on the floor
next to the first pickup. The pickups trigger the trip, which opens the exit.
"start" and "exit" in a trip ({"origin": [x, y, z], "angle": a}, in the Doom 3
map's own space) put them elsewhere. "moved" ({pickup: [x, y, z]}) puts a pickup
elsewhere, for one that only a left-out script lets the player reach.
"""
import json
import math
import re

import bake
from import_maps import KV_RE, MapImporter, box_areas, entity_axis, proc_model_bounds, proc_nodes
import monsters

D3_DIR = "maps/game"
PREFIX = "d3w_hp_"
AAS_EXTS = (".aas48", ".aas96")
HOPS = 3
VIEW_HOPS = 2

# classes Prey has under the same name, left out everywhere: they belong to
# Doom 3's story, or change the level
DROP = {
    "info_player_start", "info_player_deathmatch", "info_player_teleport",
    "target_endlevel", "target_sessioncommand", "target_removeweapons", "target_enableweapons",
    "target_giveemail", "target_givesecurity", "target_primaryobjective", "target_tip",
    "target_setinfluence", "target_ai_followalternatepath1",
    "func_cameraview", "func_radiochatter", "func_teleporter", "func_securitycamera",
    "func_phantom_objects",
    # the arena is one area of the Prey map (bake.py), so one location at most
    # (and Prey shows none)
    "info_location", "info_locationseparator",
}
# kept only in the arena: they act on the player or on the monsters
ARENA_ONLY = ("trigger_", "target_", "func_remove", "func_itemremove", "func_explosion", "func_damage")
# the pickups' keys that hold them back (a script, a cinematic, a trigger)
PICKUP_HOLDS = ("triggerfirst", "triggersize", "no_touch", "start_off", "cinematic", "bind")
# the same for the arena's other items and its doors: the scripts and trigger chains that
# would let them go are mostly left out, so they would never open or be taken
ITEM_HOLDS = ("triggerfirst", "no_touch", "start_off")
DOOR_HOLDS = ("no_touch",)
# keys that hold no entity name, so are never renamed
NOT_NAMES = {"classname", "name", "origin", "angle", "rotation", "model", "spawnclass"}
POINT_EXTENT = 0.5         # a point entity's box, for the area test
SEAL_THICKNESS = 8.0       # a seal's depth through its visportal
SEAL_MARGIN = 2.0          # how far a seal reaches past its visportal's edges
PORTAL_HEIGHT = 40.0       # a portal's center above the floor (its model is 72 tall)
EXIT_STANDOFF = 96.0       # how far from the pickup the exit stands: room to walk in past its stand
EXIT_CLEAR = 32.0          # room the exit keeps behind it, and from a seal, to step through
EXIT_STEP = 8.0            # how far a floor may be above or below the exit's and still be its floor
EXIT_DIRECTIONS = 16       # the ways from the pickup the exit is tried in
EXIT_STARTS = 8            # from how many of the floors nearest the pickup
EXIT_STAND = 24.0          # a prop this near the pickup is its stand, not in the way
PLAYER_RADIUS = 16.0
PLAYER_HEIGHT = 74.0
# the props the exit's walk goes around: the AAS is the world's alone
OBSTACLES = ("moveable_", "func_static", "func_door", "func_mover", "func_rotating", "func_pendulum",
             "func_bobbing", "func_elevator", "func_plat")
PROP_EXTENT = 24.0         # a model prop's half width, its model's bounds unknown here
# the scripts the arenas' guis run (gui_scripts). The game module compiles a
# trip's when its host map loads, as a level's own script is compiled: they
# aren't part of the program Prey compiles at start, whose checksum every save holds.
GUI_SCRIPT = "script/d3w_hellportals/{}.script"   # the trip's name
GUI_SCRIPT_MARKER = "d3w_hellportal_scripts_"   # + the trip's name: the game module's sign that it is compiled
SETUP_FUNCTION = "d3w_hellportal_setup_"         # + the trip's name: its arena's start-up
GUI_RUNSCRIPT_RE = re.compile(r'(?i)\brunScript\s+"([^"]*)"')
EVENT_STATEMENT_RE = re.compile(r"\$(\w+)\s*\.\s*(\w+)\s*\((.*)\)\s*;", re.S)
FUNCTION_RE = re.compile(r"[A-Za-z_]\w*(::[A-Za-z_]\w*)*")
# entities a map script names that every level has
SCRIPT_ENTITIES = {"null_entity", "player1", "world"}


def vec(v):
    return " ".join("%g" % round(float(x), 3) for x in v)


def num(s):
    try:
        return [float(x) for x in s.split()]
    except ValueError:
        return None


# -- the .proc's visportals and the AAS's floors ----------------------------------------
def proc_portals(proc):
    """[(area a, area b, [points])] of the .proc's inter-area portals."""
    i = proc.find("interAreaPortals")
    if i < 0:
        return []
    body = proc[i:proc.find("}", i)]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    out = []
    for m in re.finditer(r"(\d+)\s+(\d+)\s+(\d+)\s+((?:\(\s*[-\d.e+]+\s+[-\d.e+]+\s+[-\d.e+]+\s*\)\s*)+)", body):
        n, a, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        pts = [tuple(map(float, p)) for p in re.findall(r"\(\s*([-\d.e+]+)\s+([-\d.e+]+)\s+([-\d.e+]+)\s*\)", m.group(4))]
        if len(pts) == n:
            out.append((a, b, pts))
    return out


def aas_floors(text):
    """[(mins, maxs)] of an AAS file's floor areas."""
    aas = bake.Aas(text)
    S = aas.sections
    verts = [[float(x) for x in v] for v in S["vertices"]]
    floors = []
    for flags, _, first, n, _, _ in (nums for nums, _ in S["areas"]):
        if not flags & 1:	# AREA_FLOOR
            continue
        pts = []
        for i in range(first, first + n):
            fc = S["faces"][abs(int(S["faceIndex"][i][0]))]
            fe, ne = int(fc[4]), int(fc[5])
            for j in range(fe, fe + ne):
                e = S["edges"][abs(int(S["edgeIndex"][j][0]))]
                pts += [verts[int(v)] for v in e[:2]]
        if pts:
            floors.append(([min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)]))
    return floors


class Arena:
    """The portal areas a trip keeps, and what that makes of the map."""

    def __init__(self, proc, aas, pickup_origins, hops):
        self.nodes = proc_nodes(proc)
        self.portals = proc_portals(proc)
        links = {}
        for a, b, _ in self.portals:
            links.setdefault(a, set()).add(b)
            links.setdefault(b, set()).add(a)
        start = set()
        for o in pickup_origins:
            start |= self.point_areas(o)
        if not start:
            raise SystemExit("hell portal: a pickup is in no portal area")
        self.depth = {a: 0 for a in start}
        layer = set(start)
        for d in range(1, hops + VIEW_HOPS + 1):
            layer = {n for a in layer for n in links.get(a, ()) if n not in self.depth}
            for n in layer:
                self.depth[n] = d
        self.view = set(self.depth)
        self.areas = {a for a, d in self.depth.items() if d <= hops}
        self.floors = [(lo, hi, self.point_areas([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + 16]))
                       for lo, hi in aas_floors(aas)]

    def point_areas(self, p):
        return box_areas(self.nodes, p, (POINT_EXTENT,) * 3, ((1, 0, 0), (0, 1, 0), (0, 0, 1)))

    def box_areas(self, lo, hi):
        center = [(a + b) / 2 for a, b in zip(lo, hi)]
        extents = [max((b - a) / 2, 0.001) for a, b in zip(lo, hi)]
        return box_areas(self.nodes, center, extents, ((1, 0, 0), (0, 1, 0), (0, 0, 1)))

    def seals(self):
        """Boxes over the visportals out of the arena."""
        out = []
        for a, b, pts in self.portals:
            if (a in self.areas) == (b in self.areas):
                continue
            lo = [min(p[k] for p in pts) - SEAL_MARGIN for k in range(3)]
            hi = [max(p[k] for p in pts) + SEAL_MARGIN for k in range(3)]
            for k in range(3):
                if hi[k] - lo[k] < SEAL_THICKNESS:
                    mid = (lo[k] + hi[k]) / 2
                    lo[k], hi[k] = mid - SEAL_THICKNESS / 2, mid + SEAL_THICKNESS / 2
            out.append((lo, hi))
        return out

    def start(self, toward):
        """The arrival: the biggest floor in the farthest areas, facing toward."""
        for d in range(max(x for a, x in self.depth.items() if a in self.areas), -1, -1):
            layer = {a for a, x in self.depth.items() if x == d}
            fits = [((hi[0] - lo[0]) * (hi[1] - lo[1]), lo, hi) for lo, hi, areas in self.floors
                    if areas & layer and areas <= self.areas]
            if fits:
                _, lo, hi = max(fits)
                spot = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + PORTAL_HEIGHT]
                yaw = math.degrees(math.atan2(toward[1] - spot[1], toward[0] - spot[0]))
                return {"origin": spot, "angle": round(yaw)}
        raise SystemExit("hell portal: no floor in the arena to arrive on")

    def exit(self, pickup, obstacles=()):
        """The exit portal: on the floor about the pickup, facing it, a walk away.

        The AAS cuts a floor into many small areas, so the walk is over every arena
        floor at the level of the one nearest the pickup. obstacles: [(mins, maxs)]
        of props the AAS doesn't know of (furniture, crates, doors); the pickup's
        own stand is not one.
        """
        floors = [(lo, hi) for lo, hi, areas in self.floors if areas and areas <= self.areas]
        if not floors:
            raise SystemExit("hell portal: no floor in the arena for the exit")

        def nearest_point(f):
            lo, hi = f
            return [min(max(pickup[k], lo[k]), hi[k]) for k in range(2)] + [lo[2]]

        first = min(floors, key=lambda f: math.dist(nearest_point(f), pickup))
        level = first[0][2]
        level_floors = [(lo, hi) for lo, hi in floors
                        if abs(lo[2] - level) <= EXIT_STEP and abs(hi[2] - level) <= EXIT_STEP]

        props = [(lo, hi) for lo, hi in obstacles
                 if lo[2] < level + PLAYER_HEIGHT and hi[2] > level + EXIT_STEP
                 and math.dist([min(max(pickup[k], lo[k]), hi[k]) for k in range(2)], pickup[:2]) > EXIT_STAND]

        def on_floor(x, y):
            if any(lo[0] - PLAYER_RADIUS <= x <= hi[0] + PLAYER_RADIUS and lo[1] - PLAYER_RADIUS <= y <= hi[1] + PLAYER_RADIUS
                   for lo, hi in props):
                return False
            return any(lo[0] - 1 <= x <= hi[0] + 1 and lo[1] - 1 <= y <= hi[1] + 1 for lo, hi in level_floors)

        seals = self.seals()

        def clear(spot):
            """Far enough from every seal (an invisible wall) to walk through."""
            for slo, shi in seals:
                gap = [max(slo[k] - spot[k], 0.0, spot[k] - shi[k]) for k in range(3)]
                if math.hypot(gap[0], gap[1]) < EXIT_CLEAR and gap[2] < PORTAL_HEIGHT * 2:
                    return False
            return True

        def run(origin, d, most):
            """How far the floor reaches from origin along d, up to most."""
            t = 0.0
            while t + 8 <= most and on_floor(origin[0] + d[0] * (t + 8), origin[1] + d[1] * (t + 8)):
                t += 8
            return t

        # walks start from the nearest points of the floors nearest the pickup
        starts = sorted((nearest_point(f)[:2] for f in level_floors),
                        key=lambda s: math.dist(s, pickup[:2]))[:EXIT_STARTS]
        for standoff in (EXIT_STANDOFF, EXIT_STANDOFF * 2 / 3, EXIT_STANDOFF / 2):
            best = None
            for origin in starts:
                if not on_floor(*origin):
                    continue
                for i in range(EXIT_DIRECTIONS):
                    a = 2 * math.pi * i / EXIT_DIRECTIONS
                    d = (math.cos(a), math.sin(a))
                    # floor from there to the portal, and on past it to step through
                    beyond = run(origin, d, standoff + EXIT_CLEAR * 4)
                    if beyond < standoff + EXIT_CLEAR:
                        continue
                    spot = [origin[0] + d[0] * standoff, origin[1] + d[1] * standoff, level + PORTAL_HEIGHT]
                    score = beyond - math.dist(origin, pickup[:2])
                    if clear(spot) and (best is None or score > best[0]):
                        best = (score, spot, d)
            if best:
                _, spot, d = best
                # the portal's face looks along its angle: back along the walk, where the player comes from
                return {"origin": spot, "angle": round(math.degrees(math.atan2(-d[1], -d[0])))}
        raise SystemExit("hell portal: no room near the pickup for the exit")


def entity_blocks(text):
    """[(start, end)] of a .map's entities."""
    out = []
    pos = 0
    while True:
        start = MapImporter._next_entity(text, pos)
        if start < 0:
            return out
        end = MapImporter._block_end(text, start)
        out.append((start, end))
        pos = end
        if pos >= len(text):
            return out


def entity_keys(body):
    """[(key, value)] of an entity's own keys, without its brushes and patches."""
    out = []
    depth = 0
    for line in body.split("\n"):
        if depth == 1:
            m = KV_RE.match(line)
            if m:
                out.append((m.group(2), m.group(4)))
        stripped = re.sub(r'"[^"\n]*"', "", line.split("//", 1)[0])
        depth += stripped.count("{") - stripped.count("}")
    return out


def has_brushes(body):
    depth = 0
    for line in body.split("\n"):
        stripped = re.sub(r'"[^"\n]*"', "", line.split("//", 1)[0])
        depth += stripped.count("{") - stripped.count("}")
        if depth >= 2:
            return True
    return False


def map_entity(kvs):
    return "{\n" + "".join(f'"{k}" "{v}"\n' for k, v in kvs) + "}\n"


# -- the map scripts' gui functions ------------------------------------------------------
SCRIPT_TYPES = r"(?:void|float|entity|vector|string|boolean|object)"
SCRIPT_WORDS = {"if", "else", "while", "for", "do", "return", "thread", "int", "sizeof", "waitFor",
                "void", "float", "entity", "vector", "string", "boolean", "object"}
SCRIPT_BUILTINS = {"break", "continue", "sys"}     # names every script has without declaring them
DEFAULT_DEFS = "script/doom_defs.script"           # every compile includes it first (Script_Compiler.cpp)
DEFINE_RE = re.compile(r"(?m)^[ \t]*#define[ \t]+(\w+)[ \t]+(\S[^\n]*?)[ \t]*$")
NAME_RE = re.compile(r"\b[A-Za-z_]\w*\b")
LITERAL_RE = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'")


def strip_script_comments(text):
    """A script's text without its comments (strings kept)."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"' and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            out.append(" ")
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def block_end(text, opening):
    """The index past the brace that closes the one at text[opening]."""
    depth = 0
    for j in range(opening, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return j + 1
    raise ValueError("unbalanced braces")


def script_namespace(text, space):
    """({function: its definition}, [top-level declaration statements]) of a script's namespace."""
    m = re.search(r"\bnamespace\s+" + re.escape(space) + r"\s*\{", text, re.I)
    if not m:
        return {}, []
    body = text[m.end():block_end(text, m.end() - 1) - 1]
    body = re.sub(r"(?m)^[ \t]*#[^\n]*", "", body)  # #defines (script_defines)
    funcs, decls = {}, []
    pos = 0
    head_re = re.compile(r"\s*" + SCRIPT_TYPES + r"\s+(\w+)\s*\(([^)]*)\)\s*([{;])")
    while pos < len(body):
        h = head_re.match(body, pos)
        if h:
            if h.group(3) == "{":
                end = block_end(body, h.end() - 1)
                funcs[h.group(1)] = body[h.start():end].strip()
                pos = end
            else:
                pos = h.end()  # a prototype
            continue
        semi = body.find(";", pos)
        brace = body.find("{", pos)
        if semi < 0:
            break
        if 0 <= brace < semi:  # something else with a body (a nested namespace, an object): skip it
            pos = block_end(body, brace)
            continue
        stmt = body[pos:semi + 1].strip()
        if stmt:
            decls.append(stmt)
        pos = semi + 1
    return funcs, decls


def script_defines(text):
    """{name: value} of a script's #defines without parameters."""
    return dict(DEFINE_RE.findall(text))


def declared_names(decl):
    """The names a declaration statement ("float a, b = 1;") declares."""
    m = re.match(SCRIPT_TYPES + r"\s+(.*);$", decl.strip(), re.S)
    return [n.group(1) for part in (m.group(1).split(",") if m else []) for n in [re.match(r"\s*(\w+)", part)] if n]


def free_names(body):
    """The names a function's body uses and doesn't declare: globals, defines, functions."""
    text = LITERAL_RE.sub(" ", body)
    text = re.sub(r"\$\w+|\.\s*\w+|\w+(?:::\w+)+", " ", text)
    declared = set(re.findall(r"\b" + SCRIPT_TYPES + r"\s+(\w+)", text))
    for m in re.finditer(r"\b" + SCRIPT_TYPES + r"\s+([^;(){}]*);", text):
        declared |= set(re.findall(r"(?:^|,)\s*(\w+)", m.group(1)))
    out = set()
    for n in set(NAME_RE.findall(text)) - declared - SCRIPT_WORDS - SCRIPT_BUILTINS:
        base = re.fullmatch(r"(\w+)_[xyz]", n)
        if not (base and base.group(1) in declared):  # not a vector's component
            out.add(n)
    return out


def body_statements(definition):
    """The simple statements of a function's body, in order; compound ones (if, while) are left out."""
    body = definition[definition.index("{") + 1:definition.rindex("}")]
    out, pos = [], 0
    while pos < len(body):
        semi = body.find(";", pos)
        brace = body.find("{", pos)
        if semi < 0:
            break
        if 0 <= brace < semi:
            pos = block_end(body, brace)
            continue
        stmt = body[pos:semi + 1].strip()
        if stmt:
            out.append(stmt)
        pos = semi + 1
    return out


class TripImporter:
    def __init__(self, r, d3, mi, trips):
        self.r = r
        self.d3 = d3
        self.mi = mi
        self.trips = trips
        self.monsters = {m.lower() for m in monsters.MONSTERS}
        self.report = []
        self.functions = {}  # {(trip, script function an arena gui runs): an entity running it}
        self.arenas = {}  # {map script namespace: {"prefix", "kept": entity names}}

    # -- entity rules ------------------------------------------------------------------
    def is_item(self, cls, keys):
        spawnclass = keys.get("spawnclass", "")
        return (spawnclass in ("idItem", "idMoveableItem", "idItemPowerup")
                or cls.startswith(("item_", "ammo_", "weapon_", "powerup_", "moveable_item_")))

    def item_ok(self, cls, allowed):
        """An item the mod can give: a weapon of this trip or an earlier one, ammo, health, armor."""
        keys = self.mi.flatten(cls)
        if keys is None:
            return False
        if keys.get("spawnclass", "") not in ("idItem", "idMoveableItem", "idItemPowerup", ""):
            return False  # PDAs, video discs, objectives
        if "inv_weapon" in keys:
            return cls in allowed
        if keys.get("spawnclass") == "idItemPowerup" or cls.startswith("powerup_"):
            return keys.get("type") in ("0", "1", "2")
        return any(k.startswith("inv_ammo_") for k in keys) or "inv_health" in keys or "inv_armor" in keys

    def world_bounds(self, keys, models):
        """An entity's box in the world: its brush model's, or a small one about its origin."""
        origin = num(keys.get("origin", "0 0 0")) or [0.0, 0.0, 0.0]
        b = models.get(keys.get("model", keys.get("name", "")).lower())
        if b is None:
            return [o - POINT_EXTENT for o in origin], [o + POINT_EXTENT for o in origin]
        axis = entity_axis(keys)
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        for corner in range(8):
            local = [b[(corner >> k) & 1][k] for k in range(3)]
            p = [origin[j] + sum(local[k] * axis[k][j] for k in range(3)) for j in range(3)]
            lo = [min(a, c) for a, c in zip(lo, p)]
            hi = [max(a, c) for a, c in zip(hi, p)]
        return lo, hi

    def entity(self, body, ctx):
        """One entity of the Doom 3 map, cut down to the arena; None leaves it out."""
        lines = body.split("\n")
        depth = 0
        kv_lines = []
        brush = False
        for idx, line in enumerate(lines):
            if depth == 1:
                m = KV_RE.match(line)
                if m:
                    kv_lines.append((idx, m))
            stripped = re.sub(r'"[^"\n]*"', "", line.split("//", 1)[0])
            depth += stripped.count("{") - stripped.count("}")
            if depth >= 2:
                brush = True
        keys = {m.group(2).lower(): m.group(4) for _, m in kv_lines}
        cls = keys.get("classname", "")
        low = cls.lower()
        name = keys.get("name", "")
        if low == "worldspawn":
            return None  # the level is the Prey map; the world's surfaces are the .proc's
        arena = ctx["arena"]
        lo, hi = self.world_bounds(keys, ctx["models"])
        reached = arena.box_areas(lo, hi)
        inside = bool(reached) and reached <= arena.areas
        touching = bool(reached & arena.areas)
        seen = bool(reached & arena.view)
        drop_keys = {"call"}
        add = []
        pickup = name.lower() in ctx["pickups"]
        if pickup:
            drop_keys.update(PICKUP_HOLDS)
            add.append(("target_d3w_trip", ctx["trip_name"]))
            ctx["found"].add(name.lower())
            moved = ctx["moved"].get(name.lower())
            if moved:
                drop_keys.add("rotation")  # it lies as a pickup does on the floor
                add.append(("origin", vec(moved)))

        new_cls = cls
        if brush:
            # a func_clipmodel spawns nothing: it holds the clip model of a moveable elsewhere
            if not seen and low != "func_clipmodel":
                return self.left_out(ctx, "out of sight")
            if low.startswith("trigger_") and not touching:
                drop_keys.update(k for k in keys if k.startswith("target"))
            if not self.r.prey_has("entitydef", cls) and not low.startswith("moveable_"):
                new_cls = "func_static"  # a trigger becomes an invisible brush that does nothing
        else:
            if low in DROP:
                return self.left_out(ctx, "story or level change")
            if low.startswith("monster_"):
                if low not in self.monsters:
                    return self.left_out(ctx, "monster the mod doesn't import")
                if not inside:
                    return self.left_out(ctx, "monster outside the arena")
            elif self.is_item(low, self.mi.flatten(cls) or {}):
                if not inside and not pickup:
                    return self.left_out(ctx, "item outside the arena")
                if not pickup and not self.item_ok(low, ctx["weapons"]):
                    return self.left_out(ctx, "item the mod can't give")
                drop_keys.update(ITEM_HOLDS)
            elif low.startswith(ARENA_ONLY):
                if not inside:
                    return self.left_out(ctx, "trigger or target outside the arena")
                if not self.r.prey_has("entitydef", cls):
                    return self.left_out(ctx, "class Prey doesn't have")
            elif not seen:
                return self.left_out(ctx, "out of sight")
            elif not self.r.prey_has("entitydef", cls):
                keys_d3 = self.mi.flatten(cls)
                if keys_d3 is None or keys_d3.get("spawnclass") not in (
                        "idSound", "idMoveable", "idBarrel", "idExplodingBarrel"):
                    return self.left_out(ctx, "class Prey doesn't have")
        if low == "func_door":
            if touching and not inside:
                add.append(("locked", "1"))
                ctx["locked"].append(name)
            elif inside:
                drop_keys.update(DOOR_HOLDS)  # it opens to the touch
                if keys.get("locked", "0") not in ("", "0"):
                    add.append(("locked", "0"))

        self.gui_functions(keys, ctx)
        drop_keys.update(k for k, _ in add)
        out = []
        cls_idx = None
        removed = set()
        for idx, m in kv_lines:
            k = m.group(2).lower()
            if k in drop_keys:
                removed.add(idx)
            elif k == "classname":
                cls_idx = idx
                if new_cls != cls:
                    lines[idx] = f'{m.group(1)}"{m.group(2)}"{m.group(3)}"{new_cls}"'
        for idx, line in enumerate(lines):
            if idx in removed:
                continue
            out.append(line)
            if idx == cls_idx:
                indent = KV_RE.match(line).group(1)
                out += [f'{indent}"{k}" "{v}"' for k, v in add]
        return "\n".join(out)

    def gui_functions(self, keys, ctx):
        """Note the script functions a kept entity's guis can run.

        A gui's runScript names a function itself or reads it from a gui_parm
        key ("gui::gui_parm8"); the game stops on one the script doesn't hold
        (idEntity::HandleGuiCommands), and the map's own script is left out.
        The arena's remote crane panel in mc_underground runs
        map_mc_underground::crane_main_left.
        """
        for k, path in keys.items():
            if not re.fullmatch(r"gui\d*", k):
                continue
            src = path.replace("\\", "/").lower()
            if not self.d3.has(src):
                continue
            for m in GUI_RUNSCRIPT_RE.finditer(self.d3.read(src).decode("latin-1")):
                target = m.group(1).strip()
                parm = re.fullmatch(r"(?i)gui::(gui_\w+)", target)
                if parm:
                    target = keys.get(parm.group(1).lower(), "").strip()
                if target.lower().startswith("#str_"):
                    # Doom 3's string tables took in some function names (mc_underground's
                    # crane), and the map import writes the text in their place
                    target = self.r.d3_string(target).strip()
                if FUNCTION_RE.fullmatch(target):
                    ctx["functions"].setdefault((ctx["trip"], target), keys.get("name", ""))

    def prey_script_symbols(self):
        """(functions, events, global names, {default define: value}) of Prey's scripts."""
        texts = {p.lower(): strip_script_comments(self.read_text(self.r.prey, p)) for p in self.r.prey.names()
                 if p.lower().startswith("script/") and p.lower().endswith(".script")}
        text = "\n".join(texts.values())
        top, depth = [], 0
        for piece in re.split(r"([{}])", re.sub(r"(?m)^[ \t]*#[^\n]*", "", text)):
            if piece == "{":
                depth += 1
            elif piece == "}":
                depth -= 1
            elif depth == 0:
                top.append(piece)
        names = {n for stmt in re.findall(r"[^;]*;", "".join(top)) for n in declared_names(stmt)}
        return (set(re.findall(r"\b" + SCRIPT_TYPES + r"\s+(\w+)\s*\(", text)),
                set(re.findall(r"\bscriptEvent\s+\w+\s+(\w+)\s*\(", text)),
                names, script_defines(texts.get(DEFAULT_DEFS, "")))

    def name_defines(self, names, known, prey, defines, wanted):
        """None if a script can use these names, its defines added to wanted; or the first it can't.

        known: the map script's globals and functions; defines: Doom 3's, the
        map script's over doom_defs.script. A Doom 3 define Prey's
        doom_defs.script lacks, or has with another value, goes in wanted.
        """
        prey_funcs, _, prey_names, prey_defines = prey
        todo = list(names)
        while todo:
            n = todo.pop()
            base = re.fullmatch(r"(\w+)_[xyz]", n)
            if n in wanted or n in known or (base and base.group(1) in known | prey_names):
                continue
            if n in defines and prey_defines.get(n) != defines[n]:
                wanted[n] = defines[n]
                todo += NAME_RE.findall(LITERAL_RE.sub(" ", defines[n]))
                continue
            if n not in prey_defines and n not in prey_names and n not in prey_funcs:
                return n
        return None

    @staticmethod
    def define_lines(wanted, prey):
        """The #defines a ported script needs, over Prey's own where they differ."""
        return [(f"#undef {n}\n" if n in prey[3] else "") + f"#define {n} {v}" for n, v in sorted(wanted.items())]

    def port_function(self, space, func, prey, parsed, defines):
        """([functions], [declarations]) func needs from its Doom 3 map script, or (None, why)."""
        prey_funcs, prey_events = prey[:2]
        arena = self.arenas.get(space.lower())
        if arena is None:
            return None, "no arena of that map"
        funcs, decls = parsed
        need, todo = [], [func]
        while todo:
            f = todo.pop()
            if f in need:
                continue
            if f not in funcs:
                return None, f"{f} is not in the map script"
            need.append(f)
            body = funcs[f]
            for c in re.findall(r"(?<![.\w$])(\w+)\s*\(", body):
                if c in funcs:
                    todo.append(c)
                elif c not in SCRIPT_WORDS and c not in prey_funcs:
                    return None, f"{f} calls {c}, which Prey's scripts don't have"
            for ev in re.findall(r"\.\s*(\w+)\s*\(", body):
                if ev not in prey_events:
                    return None, f"{f} uses the event {ev}, which Prey doesn't have"
            for e in re.findall(r"\$(\w+)", body):
                if e.lower() not in arena["kept"] and e.lower() not in SCRIPT_ENTITIES:
                    return None, f"{f} uses {e}, which the arena leaves out"
        known = set(funcs) | {n for d in decls for n in declared_names(d)}
        wanted = {}
        for f in need:
            unknown = self.name_defines(free_names(funcs[f]), known, prey, defines, wanted)
            if unknown:
                return None, f"{f} uses {unknown}, which Prey's scripts don't have"
        used = "\n".join(funcs[f] for f in need)
        out_decls = [d for d in decls
                     if any(re.search(r"\b" + re.escape(n) + r"\b", used) for n in declared_names(d))]
        return [f for f in funcs if f in need], self.define_lines(wanted, prey) + out_decls

    def rename_into_arena(self, text, arena):
        """A map script's text with the arena's entity names: $name, and "name" strings."""
        kept, prefix = arena["kept"], arena["prefix"]
        text = re.sub(r"\$(\w+)", lambda m: "$" + (prefix + m.group(1) if m.group(1).lower() in kept else m.group(1)),
                      text)
        return re.sub(r'"([^"\n]*)"', lambda m: '"' + (prefix + m.group(1) if m.group(1).lower() in kept
                                                         else m.group(1)) + '"', text)

    def arena_setup(self, space, parsed, ported, prey, defines):
        """([statements], [declarations]) of a map's start-up that set up what ported functions use.

        A Doom 3 map's main() and the functions it calls in turn (not as
        threads) set its entities up before the player sees them: mc_underground
        swings its crane away and binds the carrier to it, which its crane
        functions count on. Kept are the simple statements there that call an
        event on an entity the ported functions use, or that pass one to an
        event of another entity (binding it), which then counts too; only those
        whose entities the arena keeps, and whose other names are the map
        script's globals.
        """
        funcs, decls = parsed
        prey_events = prey[1]
        arena = self.arenas[space.lower()]
        order, todo = [], ["main"]
        while todo:
            f = todo.pop(0)
            if f in order or f not in funcs:
                continue
            order.append(f)
            calls = [m.group(1) for s in body_statements(funcs[f])
                     for m in [re.fullmatch(r"(\w+)\s*\(\s*\)\s*;", s)] if m and m.group(1) in funcs]
            todo = calls + todo
        globals_ = {}
        for d in decls:
            m = re.match(SCRIPT_TYPES + r"\s+(.*);$", d, re.S)
            for part in (m.group(1).split(",") if m else []):
                n = re.match(r"\s*(\w+)", part)
                if n:
                    globals_[n.group(1)] = d
        used = {e.lower() for f in ported for e in re.findall(r"\$(\w+)", funcs[f])}
        stmts = [s for f in order for s in body_statements(funcs[f])]
        keep = [False] * len(stmts)
        wanted = {}
        grew = True
        while grew:
            grew = False
            for i, s in enumerate(stmts):
                m = EVENT_STATEMENT_RE.fullmatch(s)
                if keep[i] or not m or m.group(2) not in prey_events:
                    continue
                names = {e.lower() for e in re.findall(r"\$(\w+)", s)}
                if not names <= arena["kept"] | SCRIPT_ENTITIES:
                    continue
                bare = re.sub(r"\$\w+", " ", LITERAL_RE.sub(" ", m.group(3)))
                more = dict(wanted)
                if self.name_defines(set(NAME_RE.findall(bare)), set(globals_) | set(funcs), prey, defines, more):
                    continue
                target = m.group(1).lower()
                if target not in used and not names & used:
                    continue
                keep[i] = grew = True
                used |= names
                wanted = more
        kept = [s for i, s in enumerate(stmts) if keep[i]]
        text = "\n".join(kept)
        needed = [d for d in decls if d in {globals_[w] for w in globals_ if re.search(r"\b" + w + r"\b", text)}]
        return kept, self.define_lines(wanted, prey) + needed

    def gui_scripts(self, functions):
        """The scripts the arenas' guis run: each function a gui runs and Prey's scripts don't have.

        A function of an arena's Doom 3 map script (map_<map>::) comes from that
        script with every function and global it uses, its entities renamed
        into the arena; a door's or a lift's panel works as in Doom 3 (the remote
        crane in mc_underground). What the map's start-up does to the entities
        those functions use (arena_setup) is the arena's setup function,
        d3w_hellportal_setup_<trip>, which the game module runs when the arena
        spawns. A function that needs what the arena leaves out, or that isn't
        in its map's script, is left out: the game module warns when a gui
        runs a function it doesn't have.

        One script per trip, which the game module compiles when the trip's
        host map loads: a change to one trip's script restarts only the saves
        made in its host map.

        Returns ({trip: text}, [ported], [(left out, why)], {trip: [setup statements]}).
        """
        prey = self.prey_script_symbols()
        prey_funcs = prey[0]
        d3_defines = script_defines(strip_script_comments(self.read_text(self.d3, DEFAULT_DEFS)))
        trips = {}
        for trip, name in sorted(functions):
            *path, func = name.split("::")
            if not path and func in prey_funcs:
                continue  # Prey's own function of that name runs
            trips.setdefault(trip, {}).setdefault("::".join(path), []).append(func)
        texts, ported, stubbed, setups = {}, [], [], {}
        for trip, spaces in sorted(trips.items()):
            blocks, wrappers = [], []
            for space, wanted in sorted(spaces.items()):
                defs, decls, done = [], [], set()
                src = f"script/{space}.script"
                arena = self.arenas.get(space.lower())
                parsed, defines = None, d3_defines
                if space and self.d3.has(src) and arena and arena["trip"] == trip:
                    script = strip_script_comments(self.read_text(self.d3, src))
                    parsed = script_namespace(script, space)
                    defines = {**d3_defines, **script_defines(script)}
                for func in wanted:
                    result, info = (self.port_function(space, func, prey, parsed, defines)
                                   if parsed else (None, "not this arena's map script"))
                    if result is None:
                        stubbed.append((trip, f"{space}::{func}" if space else func, info))
                        continue
                    ported.append((trip, f"{space}::{func}"))
                    for f in result:
                        if f not in done:
                            done.add(f)
                            defs.append(f)
                    decls += [d for d in info if d not in decls]
                if not defs:
                    continue
                funcs = parsed[0]
                setup, setup_decls = self.arena_setup(space, parsed, defs, prey, defines)
                decls += [d for d in setup_decls if d not in decls]
                prototypes = [funcs[f][:funcs[f].index("{")].strip() + ";" for f in defs]
                body = decls + prototypes + [funcs[f] for f in funcs if f in done]
                if setup:
                    setups[trip] = setup
                    body.append("void d3w_setup() {\n" + "".join(f"\t{s}\n" for s in setup) + "}")
                    wrappers.append(f"void {SETUP_FUNCTION}{trip}() {{\n\t{space}::d3w_setup();\n}}")
                text = self.rename_into_arena("\n".join(body), arena)
                for part in reversed(space.split("::")):
                    text = f"namespace {part} {{\n{text}\n}}"
                blocks.append(text)
            if not blocks:
                continue
            texts[trip] = (
                f"// d3weapons: the Doom 3 map script functions the guis of hell portal {trip}'s arena\n"
                "// run (hellportals.py), from its map's script with the arena's entity names, and\n"
                "// what the map's start-up does to the entities they use. The arena leaves the\n"
                "// rest of its map's script out. The game module compiles this file when the\n"
                f"// trip's host map loads, and runs {SETUP_FUNCTION}{trip} when the trip spawns.\n"
                f"void {GUI_SCRIPT_MARKER}{trip}() {{}}\n\n"
                + "\n\n".join(blocks + wrappers) + "\n")
        return texts, ported, stubbed, setups

    def obstacles(self, text, proc):
        """[(mins, maxs)] of the Doom 3 map's props, for the exit to keep out of."""
        models = proc_model_bounds(proc)
        out = []
        for start, end in entity_blocks(text):
            keys = {k.lower(): v for k, v in entity_keys(text[start:end])}
            if not keys.get("classname", "").lower().startswith(OBSTACLES):
                continue
            if keys.get("model", keys.get("name", "")).lower() in models:
                out.append(self.world_bounds(keys, models))
            else:
                o = num(keys.get("origin", "")) or None
                if o and len(o) == 3:
                    out.append(([o[0] - PROP_EXTENT, o[1] - PROP_EXTENT, o[2] - PROP_EXTENT],
                                [o[0] + PROP_EXTENT, o[1] + PROP_EXTENT, o[2] + PROP_EXTENT * 2]))
        return out

    @staticmethod
    def left_out(ctx, why):
        ctx["dropped"][why] = ctx["dropped"].get(why, 0) + 1
        return None

    def cut(self, text, ctx):
        out = []
        for start, end in entity_blocks(text):
            new = self.entity(text[start:end], ctx)
            if new is not None:
                out.append(new)
        return "\n".join(out)

    # -- the baked entities --------------------------------------------------------------
    def bake_entities(self, text, ctx, off):
        """The cut map's entities as Prey map entities: renamed, moved, without brushes.

        Returns (entity text, {Doom 3 brush model name (lowercase): its new name}).
        """
        prefix = ctx["prefix"]
        ents = []
        for start, end in entity_blocks(text):
            body = text[start:end]
            ents.append((entity_keys(body), has_brushes(body)))
        names = {v.lower() for kvs, _ in ents for k, v in kvs if k.lower() == "name"}
        inline = {}
        out = []
        for kvs, brush in ents:
            keys = {k.lower(): v for k, v in kvs}
            new = []
            if brush:
                model = keys.get("model", keys.get("name", ""))
                inline[model.lower()] = prefix + model
                if "model" not in keys:
                    new.append(("model", prefix + model))
                if "origin" not in keys:
                    new.append(("origin", vec((off, 0, 0))))
            for k, v in kvs:
                kl = k.lower()
                if kl == "name":
                    v = prefix + v
                elif kl == "model" and brush:
                    v = prefix + v
                elif kl == "origin":
                    p = num(v) or [0.0, 0.0, 0.0]
                    v = vec((p[0] + off, p[1], p[2]))
                elif kl not in NOT_NAMES and v.lower() in names:
                    v = prefix + v
                new.append((k, v))
            out.append(map_entity(new))
        return "".join(out), inline

    def added(self, trip, ctx, off):
        """The trip's own entities: in the Prey map its runner and portal, in the arena the rest."""
        name, prefix, prey = ctx["trip_name"], ctx["prefix"], trip["prey"]
        start, ex = ctx["start"], ctx["exit"]
        gate, arrival, exit_ = prefix + "portal", prefix + "arrival", prefix + "exit"
        moved = lambda o: vec((o[0] + off, o[1], o[2]))
        ents = [
            [("classname", "d3w_hellportal"), ("name", name), ("origin", vec(prey["origin"])),
             ("angle", "%g" % prey.get("angle", 0)), ("trip", trip["name"]), ("gate", gate),
             ("arrival", arrival), ("exit", exit_), ("arena_x", "%g" % ctx["split"])]
            + [(f"def_demon{i + 1}", d) for i, d in enumerate(prey.get("demons", []))],
            [("classname", "d3w_hellportal_gate"), ("name", gate), ("origin", vec(prey["origin"])),
             ("angle", "%g" % prey.get("angle", 0)), ("cameraTarget", arrival), ("buddy", arrival)],
            [("classname", "d3w_hellportal_gate"), ("name", arrival), ("origin", moved(start["origin"])),
             ("angle", "%g" % start.get("angle", 0)), ("cameraTarget", gate)],
            [("classname", "d3w_hellportal_gate"), ("name", exit_), ("origin", moved(ex["origin"])),
             ("angle", "%g" % ex.get("angle", 0)), ("cameraTarget", gate)],
        ]
        for i, (lo, hi) in enumerate(ctx["seals"]):
            center = [(a + b) / 2 for a, b in zip(lo, hi)]
            ents.append([("classname", "d3w_hellportal_seal"), ("name", f"{prefix}seal_{i + 1}"),
                         ("origin", moved(center)),
                         ("mins", vec(a - c for a, c in zip(lo, center))),
                         ("maxs", vec(b - c for b, c in zip(hi, center)))])
        return "".join(map_entity(e) for e in ents)

    # -- maps ------------------------------------------------------------------------
    def read_text(self, pak, path):
        return pak.read(path).decode("latin-1").replace("\r\n", "\n")

    def import_trips(self):
        """Returns {asset path: bytes}: the Prey maps the trips are baked into."""
        files = {}
        allowed = set()
        hosts = set()
        prey_pak = self.r.prey
        for trip in self.trips:
            name = trip["name"]
            prey = trip.get("prey")
            if not prey:
                raise SystemExit(f"hell portal {name}: no Prey map to open in")
            host = f"maps/{prey['map']}"
            if host in hosts:
                raise SystemExit(f"hell portal {name}: {prey['map']} already has a trip")
            hosts.add(host)
            src = f"{D3_DIR}/{trip['d3_map']}"
            if not self.d3.has(src + ".map"):
                raise SystemExit(f"hell portal {name}: Doom 3 map {src} not found")
            text = self.read_text(self.d3, src + ".map")
            proc = self.read_text(self.d3, src + ".proc")
            pickups = [p.lower() for p in trip["pickups"]]
            # the pickups' places and classes: this trip's weapons, and every earlier trip's
            origins = []
            for p in pickups:
                m = re.search(r'"name"\s+"' + re.escape(p) + r'"', text, re.I)
                if not m:
                    raise SystemExit(f"hell portal {name}: pickup {p} not in {src}")
                block = text[text.rfind("{", 0, m.start()):text.find("}", m.end())]
                cls = re.search(r'"classname"\s+"([^"]+)"', block)
                if cls and cls.group(1).lower().startswith("weapon_"):
                    allowed.add(cls.group(1).lower())
                moved = trip.get("moved", {}).get(p)
                origins.append([float(x) for x in moved] if moved else
                               num(re.search(r'"origin"\s+"([^"]+)"', block).group(1)))
            try:
                arena = Arena(proc, self.read_text(self.d3, src + ".aas48"), origins, trip.get("hops", HOPS))
                prefix = f"{PREFIX}{name}_"
                prey_proc = self.read_text(prey_pak, host + ".proc")
                prey_cm = self.read_text(prey_pak, host + ".cm")
                d3_cm = self.mi.rewrite_materials(self.read_text(self.d3, src + ".cm"))
                d3_proc = self.mi.rewrite_materials(proc)
                off, split = bake.placement(prey_cm, prey_proc, d3_cm, d3_proc)
                ctx = {"arena": arena, "models": proc_model_bounds(proc), "pickups": set(pickups), "found": set(),
                       "moved": {k.lower(): v for k, v in trip.get("moved", {}).items()},
                       "weapons": set(allowed), "dropped": {}, "locked": [], "seals": arena.seals(),
                       "start": trip.get("start") or arena.start(origins[0]),
                       "exit": trip.get("exit") or arena.exit(origins[0], self.obstacles(text, proc)),
                       "trip": name, "trip_name": PREFIX + name, "prefix": prefix, "split": split,
                       "functions": self.functions}
            except SystemExit as e:
                raise SystemExit(f"hell portal {name}: " + str(e).split(": ", 1)[-1]) from None
            cut = self.mi.rewrite_map(self.cut(text, ctx), trip["d3_map"], proc)
            self.arenas["map_" + trip["d3_map"].lower()] = {
                "prefix": prefix, "trip": name,
                "kept": {v.lower() for s, e in entity_blocks(cut) for k, v in entity_keys(cut[s:e])
                         if k.lower() == "name"}}
            missing = set(pickups) - ctx["found"]
            if missing:
                raise SystemExit(f"hell portal {name}: pickups left out: {', '.join(sorted(missing))}")
            baked, inline = self.bake_entities(cut, ctx, off)
            prey_map = self.read_text(prey_pak, host + ".map").rstrip("\n")
            files[host + ".map"] = (prey_map + f"\n// d3weapons: hell portal {name} (hellportals.py)\n"
                                    + baked + self.added(trip, ctx, off)).encode("latin-1")
            files[host + ".proc"] = bake.merge_proc(prey_proc, d3_proc, off, split, arena.view, inline).encode("latin-1")
            files[host + ".cm"] = bake.merge_cm(prey_cm, d3_cm, off, split, inline).encode("latin-1")
            for ext in AAS_EXTS:
                if self.d3.has(src + ext) and prey_pak.has(host + ext):
                    files[host + ext] = bake.merge_aas(self.read_text(prey_pak, host + ext),
                                                       self.read_text(self.d3, src + ext), off, split).encode("latin-1")
                else:
                    self.report.append(f"hell portal {name}: no {ext} to join; monsters of that size can't walk there")
            dropped = ", ".join(f"{n} {why}" for why, n in sorted(ctx["dropped"].items()))
            self.report.append(
                f"hell portal {name} ({src} into {prey['map']}): moved +{off:g} x, split at x {split:g}; "
                f"{len(arena.areas)} areas, {len(arena.view)} drawn, {len(ctx['seals'])} seals, "
                f"arrival {vec(ctx['start']['origin'])} angle {ctx['start'].get('angle', 0)}, "
                f"exit {vec(ctx['exit']['origin'])}; left out {dropped or 'nothing'}")
            if ctx["locked"]:
                self.report.append(f"hell portal {name}: locked doors " + ", ".join(ctx["locked"]))
        return files

    def gui_script_files(self):
        """{code path: bytes}: the arenas' gui scripts, which the game module compiles (GUI_SCRIPT)."""
        texts, ported, stubbed, setups = self.gui_scripts(self.functions)
        if ported:
            self.report.append("hell portals: gui script functions from the map scripts: " + ", ".join(
                f"{f} ({self.functions[trip, f]})" for trip, f in ported))
        for trip, f, why in stubbed:
            self.report.append(f"hell portal {trip}: gui script function {f} ({self.functions[trip, f]}) "
                               f"left out, the gui does nothing: {why}")
        for trip, setup in sorted(setups.items()):
            self.report.append(f"hell portal {trip}: set up as the map's start-up does: " + ", ".join(
                "{}.{}".format(*EVENT_STATEMENT_RE.fullmatch(s).group(1, 2)) for s in setup))
        return {GUI_SCRIPT.format(trip): text.encode("latin-1") for trip, text in texts.items()}

def import_hellportals(r, d3, mi, path):
    """Returns ({asset path: bytes}, {code path: bytes}, report lines)."""
    trips = json.loads(path.read_text())["trips"]
    ti = TripImporter(r, d3, mi, trips)
    files = ti.import_trips()
    return files, ti.gui_script_files(), ti.report
