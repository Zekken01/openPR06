"""Hell portals: arenas in Doom 3's hell baked into Prey's campaign (content/hellportals.json).

Each trip names a Doom 3 hell map (hell1, or hellhole for the last), the weapon
pickups the build places in it, the demons that guard them, and the Prey map
and spot where its portal opens. The Doom 3 map is joined to that Prey map
(bake.py), so the portal is a real Prey portal: it shows the arena live, and
walking through it is a step, not a level load.

The weapons are the build's own pickups ("weapons": classname and origin, in
the Doom 3 map's space), each with a light over it, not the map's: no map
script stands between the player and them. Their guards ("guards":
classnames) are placed about them on the arena's floor, facing the way the
player comes; the hell map's own demons in the arena stay too.

The arena is cut down from the Doom 3 map:

- It is the pickups' portal areas (the .proc's) and every area within "hops"
  visportals of them (3 unless the trip says). Each visportal out of it gets a
  seal (an invisible wall), and a door across one is locked. The areas within
  VIEW_HOPS more visportals keep their surfaces, lights and props, so what
  shows past a seal is the map; past those the areas are left empty.
- Monsters, items, triggers and targets stay only in the arena, and only the
  monsters monsters.py imports. The map's own weapon pickups are left out, and
  so is every entity the trip's "drop" names. A locked door wholly in the
  arena is unlocked: the story that opened it is gone.
- Map scripts, cinematics, characters, PDAs and level changes are left out,
  and so is every "call" of a script function. So is the Doom 3 map's
  worldspawn: the level is the Prey map. Kept from the map's script are the
  functions the arena's guis run and what the map's start-up does to their
  entities (gui_scripts), in a script of the trip's own that the game module
  compiles.
- Every entity's name gets the trip's prefix (d3w_hp_<trip>_), and every key
  naming another kept entity follows.

The build adds, in the Prey map, the trip's d3w_hellportal (the game module's
d3wHellPortalTrip, which runs it) and its portal ("gate"); in the arena, the
arrival portal the player comes through, where the arena's player start
would be (the biggest floor of its farthest areas that has a walk to the
pickups), and the exit, on the floor next to the first pickup. The pickups
trigger the trip, which opens the exit. "start" and "exit" in a trip
({"origin": [x, y, z], "angle": a}, in the Doom 3 map's own space) put them
elsewhere. The build fails if the walk from the arrival to the pickups and on
to the exit isn't on the arena's AAS.

A boss trip (the last) changes that:

- "bosses" names monsters.py's bosses (import_bosses) the arena keeps. Their
  ported scripts go in the trip's script, inline, and their own AAS
  (BOSS_AAS_EXTS) is baked into the Prey map alongside the others.
- "opener" names the hell map entity whose death (its "target") opens the
  exit; the pickups then don't.
- "keys" changes hell map entities' keys ({name: {key: value, or null to
  remove it}}): the Cyberdemon loses the cinematic keys that hide it and gains
  "finalBoss", so only the soul cube hurts it.
- "waves" ({"boss", "monsters", "spots"}) brings lesser demons in, a wave at a
  time, at spots the build places about the pickups, while the boss lives, so
  the cube can recharge.

The trip's "arena" key is a hash of what was baked: the game module replaces
an arena a save holds from another bake (d3w_hellportal.cpp).
"""
import hashlib
import json
import math
import re
import zipfile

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
# aren't part of the program Prey compiles at start, whose checksum every save
# holds. A save lists the scripts compiled into it, and its load compiles them
# again: the arenas of earlier builds, in other Doom 3 maps, had theirs under
# the trip's bare name, which build_mod.py keeps shipping as they were. Each
# trip's d3w_hellportal names its own (the keys "trip_script", "trip_script_marker",
# "trip_setup"; not "gui...": the game loads every key starting with "gui" as a GUI).
GUI_SCRIPT = "script/d3w_hellportals/hell_{}.script"   # the trip's name
GUI_SCRIPT_MARKER = "d3w_hellportal_hellscripts_"   # + the trip's name: the game module's sign that it is compiled
SETUP_FUNCTION = "d3w_hellportal_hellsetup_"         # + the trip's name: its arena's start-up
# the placed pickups and guards
WEAPON_FLOOR = 8.0         # how far above the floor a placed pickup starts (it drops to the floor)
WEAPON_LIGHT = (64.0, 160.0, "1 0.35 0.12")   # a pickup's light: height above it, radius, color
GUARD_NEAR, GUARD_FAR = 128.0, 512.0          # a guard's distance from the first pickup
GUARD_SPACING = 112.0      # between guards
GUARD_CLEAR = 160.0        # between a guard and the arrival or the exit
GUARD_FLY = 64.0           # a flying guard's height above the floor
BIG_FLOOR = 96.0           # the floor a guard that walks on aas96 needs about it
MAX_ENTITIES = 3800        # the host map's entities and the arena's: Prey's limit is 4096, and the game spawns more
# the AAS sizes of the bosses an arena may have (monsters.BOSSES): Prey's maps have
# none of them, so the Doom 3 map's alone goes in (bake.offset_aas)
BOSS_AAS_EXTS = (".aas_cyberdemon",)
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


class AasWalk:
    """An AAS file's floors, the area a point is in, and where its reachabilities lead."""

    def __init__(self, text):
        S = bake.Aas(text).sections
        self.planes = [[float(x) for x in " ".join(p).replace("(", " ").replace(")", " ").split()][-4:]
                       for p in S["planes"]]
        self.nodes = [[int(x) for x in n] for n in S["nodes"]]
        verts = [[float(x) for x in v] for v in S["vertices"]]
        self.flags = []
        self.links = []     # per area: [area it reaches]
        self.floors = []    # [(mins, maxs, area)]
        for area, (nums, reach) in enumerate(S["areas"]):
            flags, _, first, n, _, _ = nums
            self.flags.append(flags)
            self.links.append([int(f[1]) for f in (r.split() for r in reach) if len(f) >= 2 and f[0].isdigit()])
            if not flags & 1 or area == 0:	# AREA_FLOOR
                continue
            pts = []
            for i in range(first, first + n):
                fc = S["faces"][abs(int(S["faceIndex"][i][0]))]
                fe, ne = int(fc[4]), int(fc[5])
                for j in range(fe, fe + ne):
                    e = S["edges"][abs(int(S["edgeIndex"][j][0]))]
                    pts += [verts[int(v)] for v in e[:2]]
            if pts:
                self.floors.append(([min(p[k] for p in pts) for k in range(3)],
                                    [max(p[k] for p in pts) for k in range(3)], area))
        self.back = [[] for _ in self.links]
        for a, tos in enumerate(self.links):
            for b in tos:
                if 0 <= b < len(self.back):
                    self.back[b].append(a)

    def area_at(self, p):
        """The area a point is in (0: none), as idAASFile::PointAreaNum walks the tree."""
        n = 1
        while n > 0:
            plane, front, back = self.nodes[n]
            nx, ny, nz, d = self.planes[plane]
            n = front if nx * p[0] + ny * p[1] + nz * p[2] - d >= 0 else back
        return -n if n < 0 else 0

    def floor_at(self, p):
        """The floor area under a point near the floor, or 0."""
        for dz in range(-8, 96, 4):
            a = self.area_at((p[0], p[1], p[2] + dz))
            if a and self.flags[a] & 1:
                return a
        return 0

    def spread(self, src, links):
        seen, todo = {src}, [src]
        while todo:
            for b in links[todo.pop()]:
                if b not in seen:
                    seen.add(b)
                    todo.append(b)
        return seen

    def reached(self, src):
        """The areas a walk from src reaches."""
        return self.spread(src, self.links)

    def reaching(self, dst):
        """The areas with a walk to dst."""
        return self.spread(dst, self.back)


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
        self.walk = aas if isinstance(aas, AasWalk) else AasWalk(aas)
        self.floors = [(lo, hi, self.point_areas([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + 16]), area)
                       for lo, hi, area in self.walk.floors]
        self.pickup_area = self.walk.floor_at(pickup_origins[0])
        if not self.pickup_area:
            raise SystemExit("hell portal: the first pickup is on no floor of the AAS")
        self.to_pickup = self.walk.reaching(self.pickup_area)
        self.from_pickup = self.walk.reached(self.pickup_area)

    def point_areas(self, p):
        return box_areas(self.nodes, p, (POINT_EXTENT,) * 3, ((1, 0, 0), (0, 1, 0), (0, 0, 1)))

    def check_walk(self, start, pickups, exit_):
        """Why the walk from the arrival to every pickup and on to the exit fails, or None."""
        first = self.walk.floor_at([start[0], start[1], start[2] - PORTAL_HEIGHT])
        if not first:
            return "the arrival is on no floor of the AAS"
        reached = self.walk.reached(first)
        for p in pickups:
            a = self.walk.floor_at(p)
            if not a:
                return f"the pickup at {vec(p)} is on no floor of the AAS"
            if a not in reached:
                return f"no walk from the arrival to the pickup at {vec(p)}"
        last = self.walk.floor_at([exit_[0], exit_[1], exit_[2] - PORTAL_HEIGHT])
        if not last or last not in self.from_pickup:
            return "no walk from the first pickup to the exit"
        return None

    def guard_spots(self, kinds, start, exit_, pickup):
        """[(origin, angle)] for guards about the first pickup: kinds is [(big, flying)].

        On floors of the arena with a walk to and from the pickup, GUARD_NEAR to
        GUARD_FAR from it (farther if that is too few), apart from each other and
        from the arrival and the exit; a guard that walks on aas96 gets a floor
        BIG_FLOOR wide. Each faces the arrival.
        """
        both = self.to_pickup & self.from_pickup
        floors = [(lo, hi) for lo, hi, areas, area in self.floors
                  if area in both and areas and areas <= self.areas]
        chosen = []
        for big, flying in kinds:
            spot = None
            for far, spacing in ((GUARD_FAR, GUARD_SPACING), (GUARD_FAR * 2, GUARD_SPACING),
                                 (GUARD_FAR * 2, GUARD_SPACING / 2)):
                best = None
                for lo, hi in floors:
                    if big and (hi[0] - lo[0] < BIG_FLOOR or hi[1] - lo[1] < BIG_FLOOR):
                        continue
                    p = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + 1]
                    d = math.dist(p[:2], pickup[:2])
                    if not GUARD_NEAR <= d <= far:
                        continue
                    if any(math.dist(p[:2], o[:2]) < spacing for o, _ in chosen):
                        continue
                    if math.dist(p[:2], start[:2]) < GUARD_CLEAR or math.dist(p[:2], exit_[:2]) < GUARD_CLEAR:
                        continue
                    score = abs(d - (GUARD_NEAR + GUARD_FAR) / 2)
                    if best is None or score < best[0]:
                        best = (score, p)
                if best:
                    spot = best[1]
                    break
            if spot is None:
                raise SystemExit("hell portal: no floor about the pickup for another guard")
            if flying:
                spot[2] += GUARD_FLY
            yaw = math.degrees(math.atan2(start[1] - spot[1], start[0] - spot[0]))
            chosen.append((spot, round(yaw)))
        return chosen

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
        """The arrival: the biggest floor in the farthest areas with a walk to the pickup, facing toward."""
        for d in range(max(x for a, x in self.depth.items() if a in self.areas), -1, -1):
            layer = {a for a, x in self.depth.items() if x == d}
            fits = [((hi[0] - lo[0]) * (hi[1] - lo[1]), lo, hi) for lo, hi, areas, area in self.floors
                    if areas & layer and areas <= self.areas and area in self.to_pickup]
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
        floors = [(lo, hi) for lo, hi, areas, area in self.floors
                  if areas and areas <= self.areas and area in self.from_pickup]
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
    def __init__(self, r, d3, mi, trips, bosses=None):
        self.r = r
        self.d3 = d3
        self.mi = mi
        self.trips = trips
        self.monsters = {m.lower() for m in monsters.MONSTERS}
        self.bosses = {k.lower(): v for k, v in (bosses or {}).items()}  # {boss: its script, ported}
        self.report = []
        self.functions = {}  # {(trip, script function an arena gui runs): an entity running it}
        self.arenas = {}  # {trip: {"prefix", "space": its map script's namespace, "kept": entity names}}
        self.walks = {}   # {Doom 3 map: its aas48's AasWalk}
        self.scripts = ({}, [], [], {})   # gui_scripts' result

    # -- entity rules ------------------------------------------------------------------
    def is_item(self, cls, keys):
        spawnclass = keys.get("spawnclass", "")
        return (spawnclass in ("idItem", "idMoveableItem", "idItemPowerup")
                or cls.startswith(("item_", "ammo_", "weapon_", "powerup_", "moveable_item_")))

    def item_ok(self, cls, allowed):
        """An item the mod can give: a weapon of the allowed classes, ammo, health, armor.

        The trips allow none: the hell map's own weapons are left out, so they
        can't turn up before their trip; each trip places its own (TripImporter.placed).
        """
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
        if name.lower() in ctx["drop"]:
            return self.left_out(ctx, "named in the trip's drop")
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
            if not ctx["opener"]:
                add.append(("target_d3w_trip", ctx["trip_name"]))
            ctx["found"].add(name.lower())
        if ctx["opener"] and name.lower() == ctx["opener"]:
            add.append(("target_d3w_trip", ctx["trip_name"]))
            ctx["found"].add(name.lower())
        for k, v in ctx["keys"].get(name.lower(), {}).items():
            drop_keys.add(k.lower())
            if v is not None:
                add.append((k, v))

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
                if low not in ctx["monsters"]:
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
        drop_keys.update(k.lower() for k, _ in add)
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

    def port_function(self, arena, func, prey, parsed, defines):
        """([functions], [declarations]) func needs from its Doom 3 map script, or (None, why)."""
        prey_funcs, prey_events = prey[:2]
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

    def arena_setup(self, arena, parsed, ported, prey, defines):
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
        made in its host map. Several trips may share a Doom 3 map, each with
        its own arena: the functions are each trip's copy, in the map script's
        namespace, which only one host map at a time holds.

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
                arena = self.arenas.get(trip)
                parsed, defines = None, d3_defines
                if space and self.d3.has(src) and arena and arena["space"] == space.lower():
                    script = strip_script_comments(self.read_text(self.d3, src))
                    parsed = script_namespace(script, space)
                    defines = {**d3_defines, **script_defines(script)}
                for func in wanted:
                    result, info = (self.port_function(arena, func, prey, parsed, defines)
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
                setup, setup_decls = self.arena_setup(arena, parsed, defs, prey, defines)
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

    def placed(self, trip, names, origins, guards, spots, start, wave_spots):
        """The trip's own entities in the Doom 3 map: its pickups, a light over each, its guards,
        the spots its waves come in at."""
        ents = []
        for i, (w, name, o) in enumerate(zip(trip["weapons"], names, origins)):
            yaw = math.degrees(math.atan2(start[1] - o[1], start[0] - o[0]))
            ents.append([("classname", w["classname"]), ("name", name),
                         ("origin", vec((o[0], o[1], o[2] + WEAPON_FLOOR))), ("angle", "%g" % round(yaw)),
                         ("dropToFloor", "1")])
            height, radius, color = WEAPON_LIGHT
            ents.append([("classname", "light"), ("name", f"d3w_weaponlight_{i + 1}"),
                         ("origin", vec((o[0], o[1], o[2] + height))),
                         ("light_radius", vec((radius, radius, radius))), ("_color", color), ("noshadows", "1")])
        for i, (cls, (spot, yaw)) in enumerate(zip(guards, spots)):
            ents.append([("classname", cls), ("name", f"d3w_guard_{i + 1}"), ("origin", vec(spot)),
                         ("angle", "%g" % yaw)])
        for i, (spot, yaw) in enumerate(wave_spots):
            ents.append([("classname", "target_null"), ("name", f"d3w_wavespot_{i + 1}"), ("origin", vec(spot)),
                         ("angle", "%g" % yaw)])
        return "".join(map_entity(e) for e in ents)

    def added(self, trip, ctx, off, digest):
        """The trip's own entities: in the Prey map its runner and portal, in the arena the rest.

        Returns (the runner, the rest): the runner goes first in the map, so the
        trip's script is compiled before the arena's monsters spawn (a boss's
        script object is in it).
        """
        name, prefix, prey = ctx["trip_name"], ctx["prefix"], trip["prey"]
        start, ex = ctx["start"], ctx["exit"]
        gate, arrival, exit_ = prefix + "portal", prefix + "arrival", prefix + "exit"
        moved = lambda o: vec((o[0] + off, o[1], o[2]))
        texts, _, _, setups = self.scripts
        script = []
        if trip["name"] in texts:
            script = [("trip_script", GUI_SCRIPT.format(trip["name"])),
                      ("trip_script_marker", GUI_SCRIPT_MARKER + trip["name"])]
            if trip["name"] in setups:
                script.append(("trip_setup", SETUP_FUNCTION + trip["name"]))
        ents = [
            [("classname", "d3w_hellportal"), ("name", name), ("origin", vec(prey["origin"])),
             ("angle", "%g" % prey.get("angle", 0)), ("trip", trip["name"]), ("gate", gate),
             ("arrival", arrival), ("exit", exit_), ("arena_x", "%g" % ctx["split"]),
             ("d3_map", trip["d3_map"]), ("arena", digest)]
            + script
            + [(f"def_demon{i + 1}", d) for i, d in enumerate(prey.get("demons", []))]
            + self.wave_keys(trip, ctx),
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
        return map_entity(ents[0]), "".join(map_entity(e) for e in ents[1:])

    @staticmethod
    def wave_keys(trip, ctx):
        """The runner's keys for its waves: while "wave_boss" lives, "def_wave*" come in at "wave_spot*"."""
        waves = trip.get("waves")
        if not waves:
            return []
        prefix = ctx["prefix"]
        return ([("wave_boss", prefix + waves["boss"])]
                + [(f"def_wave{i + 1}", m) for i, m in enumerate(waves["monsters"])]
                + [(f"wave_spot{i + 1}", f"{prefix}d3w_wavespot_{i + 1}") for i in range(waves.get("spots", 4))])

    # -- maps ------------------------------------------------------------------------
    def read_text(self, pak, path):
        return pak.read(path).decode("latin-1").replace("\r\n", "\n")

    def guard_kinds(self, trip):
        """[(walks on aas96, flies)] of a trip's guards."""
        kinds = []
        for g in trip.get("guards", []):
            if g.lower() not in self.monsters | {b.lower() for b in trip.get("bosses", [])}:
                raise SystemExit(f"hell portal: guard {g} is a monster the mod doesn't import")
            keys = self.mi.flatten(g) or {}
            kinds.append((keys.get("use_aas", "aas48").lower() == "aas96", g.lower().startswith("monster_flying_")))
        return kinds

    def import_trips(self):
        """Returns {asset path: bytes}: the Prey maps the trips are baked into."""
        files = {}
        hosts = {}
        prey_pak = self.r.prey
        for trip in self.trips:
            name = trip["name"]
            prey = trip.get("prey")
            if not prey:
                raise SystemExit(f"hell portal {name}: no Prey map to open in")
            host = f"maps/{prey['map']}"
            if host in hosts:
                raise SystemExit(f"hell portal {name}: {prey['map']} already has a trip")
            if not trip.get("weapons"):
                raise SystemExit(f"hell portal {name}: no weapons to place")
            src = f"{D3_DIR}/{trip['d3_map']}"
            if not self.d3.has(src + ".map"):
                raise SystemExit(f"hell portal {name}: Doom 3 map {src} not found")
            text = self.read_text(self.d3, src + ".map")
            proc = self.read_text(self.d3, src + ".proc")
            origins = [[float(x) for x in w["origin"]] for w in trip["weapons"]]
            pickups = [f"d3w_weapon_{i + 1}" for i in range(len(origins))]
            try:
                if trip["d3_map"] not in self.walks:
                    self.walks[trip["d3_map"]] = AasWalk(self.read_text(self.d3, src + ".aas48"))
                arena = Arena(proc, self.walks[trip["d3_map"]], origins, trip.get("hops", HOPS))
                prefix = f"{PREFIX}{name}_"
                prey_proc = self.read_text(prey_pak, host + ".proc")
                prey_cm = self.read_text(prey_pak, host + ".cm")
                d3_cm = self.mi.rewrite_materials(self.read_text(self.d3, src + ".cm"))
                d3_proc = self.mi.rewrite_materials(proc)
                off, split = bake.placement(prey_cm, prey_proc, d3_cm, d3_proc)
                start = trip.get("start") or arena.start(origins[0])
                ex = trip.get("exit") or arena.exit(origins[0], self.obstacles(text, proc))
                why = arena.check_walk(start["origin"], origins, ex["origin"])
                if why:
                    raise SystemExit("hell portal: " + why)
                guards = trip.get("guards", [])
                kinds = self.guard_kinds(trip)
                waves = trip.get("waves")
                kinds += [(False, False)] * (waves.get("spots", 4) if waves else 0)
                spots = arena.guard_spots(kinds, start["origin"], ex["origin"], origins[0])
                spots, wave_spots = spots[:len(guards)], spots[len(guards):]
                missing_bosses = [b for b in trip.get("bosses", []) if b.lower() not in self.bosses]
                if missing_bosses:
                    raise SystemExit("hell portal: bosses monsters.py doesn't import: " + ", ".join(missing_bosses))
            except SystemExit as e:
                raise SystemExit(f"hell portal {name}: " + str(e).split(": ", 1)[-1]) from None
            text = text.rstrip("\n") + "\n" + self.placed(trip, pickups, origins, guards, spots, start["origin"],
                                                          wave_spots)
            opener = trip.get("opener", "").lower()
            ctx = {"arena": arena, "models": proc_model_bounds(proc), "pickups": set(pickups), "found": set(),
                   "monsters": self.monsters | {b.lower() for b in trip.get("bosses", [])},
                   "opener": opener,
                   "keys": {k.lower(): v for k, v in trip.get("keys", {}).items()},
                   "weapons": set(), "drop": {d.lower() for d in trip.get("drop", [])},
                   "dropped": {}, "locked": [], "seals": arena.seals(), "start": start, "exit": ex,
                   "trip": name, "trip_name": PREFIX + name, "prefix": prefix, "split": split,
                   "functions": self.functions}
            cut = self.mi.rewrite_map(self.cut(text, ctx), trip["d3_map"], proc)
            self.arenas[name] = {
                "prefix": prefix, "space": "map_" + trip["d3_map"].lower(),
                "kept": {v.lower() for s, e in entity_blocks(cut) for k, v in entity_keys(cut[s:e])
                         if k.lower() == "name"}}
            missing = set(pickups) - ctx["found"]
            if opener and opener not in ctx["found"]:
                missing.add(opener)
            if missing:
                raise SystemExit(f"hell portal {name}: pickups left out: {', '.join(sorted(missing))}")
            baked, inline = self.bake_entities(cut, ctx, off)
            prey_map = self.read_text(prey_pak, host + ".map").rstrip("\n")
            count = len(entity_blocks(prey_map)) + baked.count("{\n") + 4 + len(ctx["seals"])
            if count > MAX_ENTITIES:
                raise SystemExit(f"hell portal {name}: {count} entities in {prey['map']}, more than {MAX_ENTITIES}")
            digest = hashlib.sha1((trip["d3_map"] + "\n" + baked).encode("latin-1")).hexdigest()[:12]
            hosts[host] = (prey_map, baked, trip, ctx, off, digest)
            files[host + ".proc"] = bake.merge_proc(prey_proc, d3_proc, off, split, arena.view, inline).encode("latin-1")
            files[host + ".cm"] = bake.merge_cm(prey_cm, d3_cm, off, split, inline).encode("latin-1")
            for ext in AAS_EXTS:
                if self.d3.has(src + ext) and prey_pak.has(host + ext):
                    files[host + ext] = bake.merge_aas(self.read_text(prey_pak, host + ext),
                                                       self.read_text(self.d3, src + ext), off, split).encode("latin-1")
                else:
                    self.report.append(f"hell portal {name}: no {ext} to join; monsters of that size can't walk there")
            for ext in BOSS_AAS_EXTS:
                if trip.get("bosses") and self.d3.has(src + ext):
                    if prey_pak.has(host + ext):
                        raise SystemExit(f"hell portal {name}: {prey['map']} has its own {ext}")
                    files[host + ext] = bake.offset_aas(self.read_text(prey_pak, host + AAS_EXTS[0]),
                                                        self.read_text(self.d3, src + ext), off, split).encode("latin-1")
            dropped = ", ".join(f"{n} {why}" for why, n in sorted(ctx["dropped"].items()))
            self.report.append(
                f"hell portal {name} ({src} into {prey['map']}): moved +{off:g} x, split at x {split:g}; "
                f"{len(arena.areas)} areas, {len(arena.view)} drawn, {len(ctx['seals'])} seals, {count} entities, "
                f"arrival {vec(ctx['start']['origin'])} angle {ctx['start'].get('angle', 0)}, "
                f"exit {vec(ctx['exit']['origin'])}; guards "
                + (", ".join(f"{g} at {vec(s)}" for g, (s, _) in zip(guards, spots)) or "none")
                + f"; left out {dropped or 'nothing'}")
            if ctx["locked"]:
                self.report.append(f"hell portal {name}: locked doors " + ", ".join(ctx["locked"]))
        # the gui scripts, and the bosses', which the trips' runners name
        self.scripts = self.gui_scripts(self.functions)
        texts = self.scripts[0]
        for trip in self.trips:
            if not trip.get("bosses"):
                continue
            name = trip["name"]
            text = texts.get(name) or (
                f"// d3weapons: the scripts of hell portal {name}'s arena (hellportals.py). The game\n"
                "// module compiles this file when the trip's host map loads.\n"
                f"void {GUI_SCRIPT_MARKER}{name}() {{}}\n")
            texts[name] = text + "".join(f"\n// {b}'s script (monsters.py)\n{self.bosses[b.lower()]}\n"
                                         for b in trip["bosses"])
        for host, (prey_map, baked, trip, ctx, off, digest) in hosts.items():
            runner, rest = self.added(trip, ctx, off, digest)
            files[host + ".map"] = (prey_map + f"\n// d3weapons: hell portal {trip['name']} (hellportals.py)\n"
                                    + runner + baked + rest).encode("latin-1")
        return files

    def gui_script_files(self):
        """{code path: bytes}: the arenas' gui scripts, which the game module compiles (GUI_SCRIPT)."""
        texts, ported, stubbed, setups = self.scripts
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


LEGACY_GUI_SCRIPT_RE = re.compile(r"script/d3w_hellportals/(?!hell_)\w+\.script")


def legacy_gui_scripts(paks, code_files):
    """{code path: bytes}: the gui scripts of earlier builds' arenas, from the first of paks there is.

    Those arenas were in the Doom 3 maps the weapons come from, and a save made
    in their host maps lists their script, which its load compiles again: the
    save's program checksum holds only if the file is still there as it was.
    """
    for pak in paks:
        if not pak.exists():
            continue
        with zipfile.ZipFile(pak) as z:
            return {n: z.read(n) for n in z.namelist()
                    if LEGACY_GUI_SCRIPT_RE.fullmatch(n) and n not in code_files}
    return {}


LEGACY_GUI_EXTS = (".gui", ".guifragment", ".pd")


def legacy_assets(paks, *built):
    """{asset path: bytes}: the guis of earlier builds' arenas, from paks (the first that has each).

    A save made in an earlier arena holds the state of its entities' guis, and
    its load reads that state into the gui as parsed now: a gui that is gone
    parses empty, and the load fails. So the gui files the build no longer
    makes ship on (their images needn't: the arena goes as soon as the save is
    loaded, D3W_HellPortalAfterLoad). built: the build's own {path: bytes}.
    """
    have = {n.lower() for files in built for n in files}
    out = {}
    for pak in paks:
        if not pak.exists():
            continue
        with zipfile.ZipFile(pak) as z:
            for n in z.namelist():
                low = n.lower()
                if low.startswith("guis/") and low.endswith(LEGACY_GUI_EXTS) and low not in have:
                    out[n] = z.read(n)
                    have.add(low)
    return out


def import_hellportals(r, d3, mi, path, bosses=None):
    """Returns ({asset path: bytes}, {code path: bytes}, report lines).

    bosses: {boss: its script} (monsters.import_bosses), for the trips whose
    arena has one ("bosses").
    """
    trips = json.loads(path.read_text())["trips"]
    ti = TripImporter(r, d3, mi, trips, bosses)
    files = ti.import_trips()
    return files, ti.gui_script_files(), ti.report
