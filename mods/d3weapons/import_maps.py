"""Import Doom 3's deathmatch maps (d3dm1 to d3dm5) into the mod.

Prey's engine reads Doom 3's map files as they are (the .map entities, the
.proc render geometry and the .cm collision), so the work is in their names:

- Materials: the .proc and .cm name the materials their surfaces use. Those
  go through the resolver, which imports each material with its images and
  renames the ones Prey already has. The .map's own brushes keep the old
  names: the .cm is only used while its checksum matches the .map's geometry,
  material names included, and the brushes are not drawn from the .map.
- Entities: every key that names an asset (model, texture, s_shader, snd_*,
  gui, skin, fx, mtr_*) is resolved the same way. Classes that both games
  share by name (func_*, light, speaker, trigger_*, info_*, path_*, target_*)
  stay as they are. Doom 3's own classes become generated d3w_* entityDefs:
  weapons become the mod's weapons, ammo the mod's ammo, medkits health,
  armor armor (the mod's game module brings Doom 3's armor back), speakers
  stay speakers and crates stay crates.
- Powerups: berserk, invisibility and the megahealth, which the mod's game
  module brings back. Adrenaline (singleplayer's) is left out.
- Items respawn after Doom 3's times: their "respawn" (the defs' and the
  entities' own) is halved, because Prey's items wait twice theirs.
- Exploding barrels and air tanks become the mod's d3wExplodingBarrel (Prey
  has no idExplodingBarrel; the mod's game module brings it back).
- A brush entity that openPR06 would place in no portal area, and so never
  draw, is moved 1/16 unit into one (d3dm4's lower hangar floor).
- Each map gets a mapDef, so it is listed for Deathmatch and Team DM.

Map scripts are copied as they are: they only use events Prey keeps, and they
find entities by name, which is never changed.
"""
import math
import re

MAPS = [f"d3dm{i}" for i in range(1, 6)]
MAP_DIR = "maps/game/mp"

# entity classes both games define under the same name
SHARED_PREFIXES = ("func_", "light", "speaker", "trigger_", "info_", "path_", "target_", "worldspawn", "env_")

MODEL_FILE_EXTS = (".lwo", ".ase", ".md5mesh", ".ma", ".flt")
KV_RE = re.compile(r'^(\s*)"([^"\n]*)"(\s+)"([^"\n]*)"\s*$')
QUOTED_RE = re.compile(r'"([^"\n]+)"')

# keys an imported item may keep; the rest describe Doom 3's own classes
# ("respawn" is set by prey_respawn)
ITEM_KEYS = ("model", "skin", "inv_name", "snd_acquire", "spin", "size", "nopulse")

# Doom 3 respawns a multiplayer item after its "respawn" seconds, or 20 when
# that is missing or 0. Prey's items wait twice their "respawn" in
# multiplayer, and 5 seconds (so 10) when it is missing; 0 never respawns.
D3_MP_RESPAWN = 20.0


def prey_respawn(seconds):
    """The "respawn" value that makes a Prey item wait Doom 3's time."""
    try:
        s = float(seconds) if seconds else 0.0
    except ValueError:
        s = 0.0
    return "%g" % ((s or D3_MP_RESPAWN) / 2)


def strip_comments(text):
    return re.sub(r"//[^\n]*", "", text)


# keys Prey renamed: an actor's head model (Actor.cpp, "for precaching")
PREY_KEYS = {"def_head": "model_head"}

# Doom 3's projectile classes, and the Prey classes that fly them. Prey left
# idProjectile::Launch empty, so a plain idProjectile (Doom 3's monster shots)
# never moves and never goes away.
PROJECTILE_CLASSES = {"idProjectile": "hhProjectile", "idGuidedProjectile": "hhProjectileTracking"}
# Prey's homing, for the revenant's rockets: at players only, turning about
# as fast as Prey's droid shots
TRACKING_KEYS = (("trackPlayersOnly", "1"), ("trackingUpdateRate", "100"), ("fov", "90"),
                 ("turnfactor", "0.2"), ("trackDelay", "0.2"), ("trackDuration", "5"))
# the surfaces a Prey detonation fx def names an fx for
MATTERS = ("none", "metal", "stone", "flesh", "wood", "cardboard", "liquid", "glass", "tile",
           "wallwalk", "altmetal", "forcefield", "pipe", "spirit", "chaff")
# Doom 3 keys a Prey projectile doesn't read, or reads under another name
D3_PROJECTILE_KEYS = ("spawnclass", "light_radius", "explode_light_radius", "smoke_fly", "smoke_detonate",
                      "mtr_detonate", "decal_size")


def def_kvs(body):
    # a string continued on the next line: "first part" \ "second part"
    body = re.sub(r'"[ \t]*\\[ \t]*\r?\n\s*"', "", strip_comments(body))
    return re.findall(r'"([^"\n]+)"\s+"([^"\n]*)"', body)


# -- brush models the engine would leave out ---------------------------------------------
# openPR06 puts an entity in the portal areas its box reaches, walking the
# .proc's area BSP with an exact test: a box that only touches a plane goes to
# the side it lies on. A brush model built inside world solid with one face
# flush on the area's boundary (d3dm4's lower hangar floor, a caulk-backed
# func_static) so lands in no area and is never drawn. Moving such an entity
# 1/16 unit lets its box reach the area; nothing can see or feel the move.
NUDGE = 1.0 / 16
NUDGE_DIRS = ((2, 1), (2, -1), (0, 1), (0, -1), (1, 1), (1, -1))  # (axis, sign), up first
VERT_RE = re.compile(r"\(\s*(-?[\d.e+-]+)\s+(-?[\d.e+-]+)\s+(-?[\d.e+-]+)(?:\s+-?[\d.e+-]+){5}\s*\)")


def proc_nodes(proc):
    """The .proc's area BSP: [((a, b, c, d), front child, back child)]."""
    i = proc.find("nodes {")
    if i < 0:
        return []
    body = re.sub(r"/\*.*?\*/", "", proc[i:proc.find("\n}", i)], flags=re.S)
    return [(tuple(map(float, m.group(1).split())), int(m.group(2)), int(m.group(3)))
            for m in re.finditer(r"\(\s*([^)]+)\)\s*(-?\d+)\s+(-?\d+)", body)]


def proc_model_bounds(proc):
    """{brush model name (lowercase): (mins, maxs)} of the .proc's entity models."""
    out = {}
    for m in re.finditer(r'model\s*\{\s*/\* name = \*/\s*"([^"]+)"', proc):
        name = m.group(1)
        if name.startswith("_area"):
            continue
        end = MapImporter._block_end(proc, proc.rfind("{", 0, m.end()))
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        for v in VERT_RE.finditer(proc, m.end(), end):
            p = [float(x) for x in v.groups()]
            lo = [min(a, b) for a, b in zip(lo, p)]
            hi = [max(a, b) for a, b in zip(hi, p)]
        if lo[0] != float("inf"):
            out[name.lower()] = (lo, hi)
    return out


def box_areas(nodes, center, extents, axis):
    """The areas an oriented box reaches, by the engine's own test."""
    areas = set()
    stack = [0]
    while stack:
        n = stack.pop()
        while n >= 0:
            (a, b, c, d), front, back = nodes[n]
            dist = center[0] * a + center[1] * b + center[2] * c + d
            rad = sum(abs(ax[0] * a + ax[1] * b + ax[2] * c) * e for ax, e in zip(axis, extents))
            if dist - rad >= 0.0:
                n = front
            elif dist + rad <= 0.0:
                n = back
            else:
                if front:
                    stack.append(front)
                n = back
            if n == 0:  # solid
                break
        else:
            areas.add(-1 - n)
    return areas


def entity_axis(keys):
    if "rotation" in keys:
        v = [float(x) for x in keys["rotation"].split()]
        if len(v) == 9:
            return (v[0:3], v[3:6], v[6:9])
    if "angle" in keys:
        yaw = math.radians(float(keys["angle"]))
        c, s = math.cos(yaw), math.sin(yaw)
        return ((c, s, 0.0), (-s, c, 0.0), (0.0, 0.0, 1.0))
    return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


class MapImporter:
    def __init__(self, r, dkey):
        self.r = r
        self.dkey = dkey
        self.d3defs = r.d3decls.get("entitydef", {})
        self.defs = {}           # generated entityDef name -> [(key, value)]
        self.class_map = {}      # Doom 3 class -> new class, or None to leave the entity out
        self.def_map = {}        # Doom 3 entityDef named by a def_* key -> imported name
        self.items = set()       # the generated entityDefs that are items
        self.unknown = set()
        self.dropped = {}
        self.nudged = {}         # map -> names of entities moved into an area
        self.cur_map = ""
        self.nodes = []          # the current map's area BSP
        self.model_bounds = {}   # the current map's brush models
        self.keep_names = False  # entitydef(): keep the names Prey doesn't have

    def nudged_origin(self, keys):
        """The origin that puts a brush model the engine would leave out into an area, or None."""
        b = self.model_bounds.get(keys.get("model", "").lower())
        if b is None or not self.nodes:
            return None
        parts = keys.get("origin", "0 0 0").split()
        try:
            origin = [float(x) for x in parts]
        except ValueError:
            return None
        if len(origin) != 3:
            return None
        lo, hi = b
        axis = entity_axis(keys)
        local = [(lo[k] + hi[k]) / 2 for k in range(3)]
        extents = [(hi[k] - lo[k]) / 2 or 0.001 for k in range(3)]  # the engine pads a flat side by 0.001

        def areas(o):
            center = [o[j] + sum(local[k] * axis[k][j] for k in range(3)) for j in range(3)]
            return box_areas(self.nodes, center, extents, axis)

        if areas(origin):
            return None
        for k, sign in NUDGE_DIRS:
            o = list(origin)
            o[k] += sign * NUDGE
            if areas(o):
                parts = list(parts)
                parts[k] = ("%.4f" % o[k]).rstrip("0").rstrip(".")
                return " ".join(parts)
        return None

    # -- Doom 3 entityDefs --------------------------------------------------------
    def flatten(self, name, depth=0):
        """A Doom 3 entityDef's keys with its inherit chain merged (child wins)."""
        decl = self.d3defs.get(self.dkey(name))
        if decl is None or depth > 16:
            return None
        own = [(k, v) for k, v in def_kvs(decl.body) if not k.startswith("editor_")]
        parent = next((v for k, v in own if k.lower() == "inherit"), None)
        merged = {}
        if parent:
            base = self.flatten(parent, depth + 1)
            if base:
                merged.update(base)
        for k, v in own:
            if k.lower() != "inherit":
                merged[k] = v
        return merged

    def root_spawnclass(self, keys):
        return keys.get("spawnclass", "")

    # -- values -------------------------------------------------------------------
    def value(self, key, val):
        """A key's value with the asset it names imported (and renamed if need be)."""
        r = self.r
        k = key.lower()
        if not val:
            return val
        if val.lower().startswith("#str_"):
            # Doom 3's string ids aren't in Prey's tables: use the text
            return r.d3_string(val)
        if k in ("model", "broken") or k.startswith("model_"):
            low = val.lower()
            if low.endswith(".prt"):
                return r.particle(val) + ".prt"
            if low.endswith(MODEL_FILE_EXTS):
                return r.file(val)
            if self.dkey(val) in r.d3decls.get("model", {}):
                return r.model(val)
            return val  # a brush model inside the map: the entity's own name
        if k == "texture" or k.startswith("mtr_"):
            return r.material(val)
        if k == "skin" or k.startswith("skin_"):
            return r.skin(val)
        if k == "s_shader" or k.startswith("snd_"):
            return r.sound(val)
        if re.fullmatch(r"gui\d*", k):
            return r.gui(val)
        if k == "fx" or k.startswith("fx_"):
            return r.fx(val)
        if k.startswith("smokeparticlesystem"):
            # an AI's particles: "name" or "name-joint", .prt optional
            name, dash, joint = val.partition("-")
            ext = ".prt" if name.lower().endswith(".prt") else ""
            return r.particle(name) + ext + dash + joint
        m = re.fullmatch(r"(.+?\.prt)(-.*)?", val, re.I) if k.startswith("smoke") else None
        if m:
            # "name.prt" or "name.prt-joint"
            return r.particle(m.group(1)) + ".prt" + (m.group(2) or "")
        if k == "def_head":
            # an actor's head is a model decl, not an entityDef
            return r.model(val)
        if k == "inv_weapon":
            # a weapon a monster drops (moveable_item_pistol): the mod's
            # Doom 3 weapon of that name (content/def/d3w_weapons.def). Prey
            # stops the game on a weapon the player can't hold.
            return ",".join("weaponobj_d3_" + w[len("weapon_"):] if w.startswith("weapon_") else w
                            for w in (w.strip() for w in val.split(",")))
        if k.startswith("def_") and val.lower().endswith(".prt"):
            return r.particle(val) + ".prt"
        if k.startswith("def_"):
            return self.entitydef(val)
        if k == "ragdoll":
            return r.af(val)
        return val

    def entitydef(self, name):
        """Import a Doom 3 entityDef that a def_* key names, as d3w_<name>."""
        key = self.dkey(name)
        if key in self.def_map:
            return self.def_map[key]
        keys = self.flatten(name)
        if keys is None:
            self.r.missing.append(f"entityDef {name}")
            self.def_map[key] = name
            return name
        # keep_names (monsters.py): Doom 3's scripts name some defs by string,
        # so a def Prey doesn't have keeps its name
        keep = self.keep_names and not self.r.prey_has("entitydef", name)
        new = name if keep else "d3w_" + name
        self.def_map[key] = new
        kvs = [(PREY_KEYS.get(k.lower(), k), self.value(k, v)) for k, v in keys.items()]
        if keys.get("spawnclass") in PROJECTILE_CLASSES:
            kvs = self.projectile(new, keys, kvs)
        self.defs[new] = kvs
        return new

    def projectile(self, name, keys, kvs):
        """A Doom 3 projectile's keys for the Prey projectile class that flies it.

        Its trail (smoke_fly) and its detonation (smoke_detonate, mtr_detonate)
        become fx decls, which is how Prey's projectiles show them."""
        r = self.r
        spawnclass = keys["spawnclass"]
        raw = {k.lower(): v for k, v in keys.items()}
        d3 = {k.lower(): v for k, v in kvs}
        out = [("inherit", "projectile_default"), ("spawnclass", PROJECTILE_CLASSES[spawnclass])]
        out += [(k, v) for k, v in kvs if k.lower() not in D3_PROJECTILE_KEYS + ("velocity",)]
        # Doom 3 flies a projectile straight at its "velocity"'s length (the
        # monster aims for the drop); Prey adds the vector in the projectile's
        # own axes, so the imp's "475 0 -150" would dive into the floor
        if "velocity" in d3:
            speed = math.sqrt(sum(float(x) ** 2 for x in d3["velocity"].split()))
            out.append(("velocity", f"{speed:g} 0 0"))
        for d3key, preykey in (("light_radius", "light_size"), ("explode_light_radius", "explode_light_size")):
            radius = d3.get(d3key, "0")
            if radius and float(radius) > 0:
                out.append((preykey, f"{radius} {radius} {radius}"))
        if spawnclass == "idGuidedProjectile":
            out += TRACKING_KEYS
        # smoke_* name a particle, with any extension ("smokeandspark.smoke")
        trail = raw.get("smoke_fly", "").split(".")[0]
        if trail:
            fx = f"fx/d3w_{name}_fly"
            r.out_decls["fx"][fx] = ("{\n\t{\n\t\tname\t\t\"trail\"\n"
                                     f"\t\tmodel\t\t\"{r.particle(trail)}.prt\"\n"
                                     "\t\tduration\t10\n\t\trestart\t\t0\n\t\ttrackOrigin\t1\n\t}\n}")
            out.append(("fx_fly", fx))
        actions = []
        # Doom 3 shows a fireball's blast by turning its model into
        # model_detonate, a particle
        blast = raw.get("model_detonate", "")
        bursts = [raw.get("smoke_detonate", "").split(".")[0]]
        if blast.lower().endswith(".prt"):
            bursts.append(blast[:-4])
        for i, burst in enumerate(b for b in bursts if b):
            actions.append(f"\t{{\n\t\tname\t\t\"detonate{i}\"\n"
                           f"\t\tmodel\t\t\"{r.particle(burst)}.prt\"\n"
                           "\t\tduration\t2\n\t\trestart\t\t0\n\t\ttrackOrigin\t0\n\t}\n")
        if d3.get("mtr_detonate"):
            # value() has already imported the decal material
            actions.append("\t{\n\t\tname\t\t\"decal\"\n"
                           f"\t\tdecal\t\t\"{d3['mtr_detonate']}\"\n"
                           f"\t\tsize\t\t{d3.get('decal_size') or 10}\n\t}}\n")
        if actions:
            fx = f"fx/d3w_{name}_detonate"
            r.out_decls["fx"][fx] = "{\n" + "".join(actions) + "}"
            self.defs[f"d3w_{name}_detonateFx"] = [(f"fx_{m}", fx) for m in MATTERS]
            out.append(("def_detonateFx", f"d3w_{name}_detonateFx"))
        return out

    # -- entity classes -------------------------------------------------------------
    def convert_class(self, cls):
        """The class a map entity of Doom 3 class cls becomes, or None to leave it out."""
        key = cls.lower()
        if key in self.class_map:
            return self.class_map[key]
        new = self._convert_class(cls)
        self.class_map[key] = new
        return new

    def _convert_class(self, cls):
        low = cls.lower()
        if low.startswith(SHARED_PREFIXES) and self.r.prey_has("entitydef", cls):
            return cls
        keys = self.flatten(cls)
        if keys is None:
            if self.r.prey_has("entitydef", cls):
                return cls
            self.unknown.add(cls)
            return cls
        spawnclass = self.root_spawnclass(keys)
        new = "d3w_" + cls
        item = {k: self.value(k, v) for k, v in keys.items() if k in ITEM_KEYS}
        item["respawn"] = prey_respawn(keys.get("respawn"))
        inv = {k: v for k, v in keys.items() if k.startswith("inv_ammo_")}
        if spawnclass in ("idItem", "idMoveableItem", "idItemPowerup") or low.startswith(("item_", "ammo_", "weapon_", "powerup_")):
            self.items.add(new)
            if spawnclass == "idItemPowerup" or low.startswith("powerup_"):
                # the mod's game module brings back Doom 3's powerups: "type"
                # 0 berserk and 1 invisibility for "time" seconds, 2 megahealth
                # (health to "inv_health"); 3, adrenaline, is singleplayer's
                kind = {"0": "berserk", "1": "invisibility", "2": "megahealth"}.get(keys.get("type", ""))
                if kind is None:
                    return None
                out = [("inherit", "item_default")] + list(item.items())
                if kind == "megahealth":
                    out.append(("inv_megahealth", keys.get("inv_health", "200")))
                else:
                    out.append((f"inv_{kind}", keys.get("time", "30")))
                # Doom 3's berserk and invisibility spell their pickup sound
                # "snd_aquire", so only the player's own powerup sound plays
                if "snd_respawn" in keys:
                    out.append(("snd_respawn", self.value("snd_respawn", keys["snd_respawn"])))
                self.defs[new] = out
                return new
            if "inv_weapon" in keys:
                weapon = keys["inv_weapon"].split(",")[0].strip()
                base = weapon[len("weapon_"):] if weapon.startswith("weapon_") else weapon
                ours = "weapon_d3_" + base
                out = [("inherit", ours)] + [(k, v) for k, v in inv.items()]
                out.append(("respawn", item["respawn"]))
                self.defs[new] = out
                return new
            if "inv_armor" in keys:
                # the mod's game module brings back Doom 3's armor
                out = [("inherit", "item_default")] + list(item.items()) + [("inv_armor", keys["inv_armor"])]
                self.defs[new] = out
                return new
            if "inv_health" in keys:
                out = [("inherit", "item_default")] + list(item.items()) + [("inv_health", keys["inv_health"])]
                self.defs[new] = out
                return new
            out = [("inherit", "d3w_ammo_item_base")] + list(item.items()) + list(inv.items())
            self.defs[new] = out
            return new
        if spawnclass == "idSound":
            out = [("inherit", "speaker")]
            out += [(k, self.value(k, v)) for k, v in keys.items() if k.startswith(("s_", "snd_"))]
            self.defs[new] = out
            return new
        if spawnclass == "idExplodingBarrel":
            # the mod's game module brings Doom 3's exploding barrel back
            # (d3w_explodingbarrel.cpp); its blast is the mod's splash def
            # (content/def/d3w_barrels.def). Debris Doom 3 doesn't define
            # (the air tank's) is left out, as Doom 3 throws none.
            keep = ("model", "skin", "density", "friction", "bouncyness", "mass", "snd_bounce",
                    "clipmodel", "nodrop", "health", "noimpact", "notPushable", "allowStep",
                    "snd_explode", "model_detonate", "mtr_lightexplode", "light_radius", "mtr_burnmark",
                    "respawn", "triggerTargets")
            out = [("spawnclass", "d3wExplodingBarrel")]
            out += [(k, self.value(k, v)) for k, v in keys.items() if k in keep]
            out += [(k, self.value(k, v)) for k, v in keys.items()
                    if k.startswith("def_debris") and self.flatten(v) is not None]
            out.append(("def_splash_damage", "d3w_splash_explodingbarrel"))
            self.defs[new] = out
            return new
        if spawnclass in ("idMoveable", "idBarrel"):
            keep = ("model", "skin", "density", "friction", "bouncyness", "mass", "snd_bounce",
                    "networkSync", "clipmodel", "nodrop", "health", "noimpact", "allowStep")
            out = [("spawnclass", "idMoveable")]
            out += [(k, self.value(k, v)) for k, v in keys.items() if k in keep]
            self.defs[new] = out
            return new
        self.unknown.add(cls)
        return cls

    # -- files ------------------------------------------------------------------------
    def rewrite_materials(self, text):
        """Rename the materials a .proc or .cm names."""
        r = self.r
        mats = r.d3decls.get("material", {})

        def sub(m):
            s = m.group(1)
            if "/" not in s:
                return m.group(0)
            low = self.dkey(s)
            if low in mats or low in r.d3_images:
                new = r.material(s)
                if new != s:
                    return f'"{new}"'
            return m.group(0)

        return QUOTED_RE.sub(sub, text)

    def rewrite_map(self, text, name, proc=""):
        """Convert the entities of a .map; its brushes and patches are left alone.

        proc is the map's .proc, to find the brush models the engine would leave out.
        """
        self.cur_map = name
        self.nodes = proc_nodes(proc)
        self.model_bounds = proc_model_bounds(proc)
        out = []
        pos = 0
        n = len(text)
        dropped = 0
        self.names = set(m.lower() for m in re.findall(r'"name"\s+"([^"\n]*)"', text))
        while True:
            start = self._next_entity(text, pos)
            if start < 0:
                out.append(text[pos:])
                break
            end = self._block_end(text, start)
            body = text[start:end]
            self._brush_materials(body)
            new_body = self._entity(body)
            # keep the "// entity N" comment with its entity
            out.append(text[pos:start])
            if new_body is None:
                # a stand-in with the same name and place, for scripts that look it up
                dropped += 1
                keep = re.findall(r'(?m)^\s*"(name|origin)"\s+"([^"\n]*)"\s*$', body)
                kvs = dict(keep)
                kvs.setdefault("name", "d3w_dropped_%d" % dropped)
                out.append("{\n\"classname\" \"target_null\"\n"
                           + "".join(f'"{k}" "{v}"\n' for k, v in kvs.items()) + "}")
            else:
                out.append(new_body)
            pos = end
            if pos >= n:
                break
        if dropped:
            self.dropped[name] = dropped
        return "".join(out)

    def _brush_materials(self, body):
        """Import the materials an entity's brushes and patches name, keeping their names.

        Most are in the .proc too, but a brush the compiler left out of it is
        still loaded from the .map.
        """
        r = self.r
        mats = r.d3decls.get("material", {})
        for m in re.finditer(r'\)\s*"([^"\n]+/[^"\n]+)"', body):
            low = self.dkey(m.group(1))
            if low in mats or low in r.d3_images:
                r.material(m.group(1))

    @staticmethod
    def _next_entity(text, pos):
        i = pos
        n = len(text)
        while i < n:
            c = text[i]
            if c == "/" and text.startswith("//", i):
                j = text.find("\n", i)
                i = n if j < 0 else j + 1
                continue
            if c == "{":
                return i
            i += 1
        return -1

    @staticmethod
    def _block_end(text, start):
        depth = 0
        i = start
        n = len(text)
        in_str = False
        while i < n:
            c = text[i]
            if in_str:
                if c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "/" and text.startswith("//", i):
                j = text.find("\n", i)
                i = n if j < 0 else j
                continue
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        return n

    def _entity(self, body):
        """One entity's text with its keys converted; None leaves the entity out."""
        lines = body.split("\n")
        depth = 0
        kv_lines = []
        for idx, line in enumerate(lines):
            if depth == 1:
                m = KV_RE.match(line)
                if m:
                    kv_lines.append((idx, m))
            # brace depth, ignoring braces inside quotes and comments
            stripped = re.sub(r'"[^"\n]*"', "", line.split("//", 1)[0])
            depth += stripped.count("{") - stripped.count("}")
        keys = {m.group(2).lower(): m.group(4) for _, m in kv_lines}
        cls = keys.get("classname", "")
        new_cls = self.convert_class(cls) if cls else cls
        if new_cls is None:
            return None
        loc_name = None
        if cls.lower() == "info_location" and keys.get("location"):
            # Prey's HUD shows a location entity's name, where Doom 3 used its
            # "location" key: name it after the place (names must stay unique)
            base = self.value("location", keys["location"])
            loc_name, i = base, 2
            while loc_name.lower() in self.names:
                loc_name, i = f"{base} {i}", i + 1
            self.names.add(loc_name.lower())
        origin = self.nudged_origin(keys) if "origin" in keys else None
        if origin:
            self.nudged.setdefault(self.cur_map, []).append(keys.get("name", "?"))
        for idx, m in kv_lines:
            k, v = m.group(2), m.group(4)
            if k.lower() == "name" and loc_name:
                nv = loc_name
            elif k.lower() == "classname":
                nv = new_cls
            elif k.lower() == "origin" and origin:
                nv = origin
            elif k.lower() == "respawn" and new_cls in self.items:
                nv = prey_respawn(v)	# d3dm1's berserk has its own
            elif k.lower() in ("name", "target", "bind", "call", "origin", "angle", "rotation"):
                nv = v
            else:
                nv = self.value(k, v)
            if nv != v:
                lines[idx] = f'{m.group(1)}"{k}"{m.group(3)}"{nv}"'
        if cls.lower() == "trigger_hurt" and "on" in keys and "enabled" not in keys:
            # Doom 3 starts a trigger_hurt off with "on" "0" (d3dm1's reactor
            # pit, which its script switches on); Prey's reads "enabled"
            idx, m = next((i, m) for i, m in kv_lines if m.group(2).lower() == "classname")
            lines.insert(idx + 1, f'{m.group(1)}"enabled"{m.group(3)}"{keys["on"]}"')
        return "\n".join(lines)

    # -- output -----------------------------------------------------------------------
    def emit_defs(self):
        hdr = "// generated by build_mod.py (import_maps.py) from your Doom 3 install. Do not edit.\n\n"
        parts = [hdr]
        for name in sorted(self.defs):
            parts.append(f"entityDef {name} {{\n")
            for k, v in self.defs[name]:
                parts.append(f'\t"{k}"\t"{v}"\n')
            parts.append("}\n\n")
        return "".join(parts)


def import_maps(r, d3, dkey, mi=None):
    """Returns ({asset path: bytes}, {code path: bytes}, report lines).

    mi: a MapImporter that already holds other entityDefs (monsters.py)."""
    mi = mi or MapImporter(r, dkey)
    files = {}
    map_defs = ["// generated by build_mod.py (import_maps.py). Do not edit.\n"]
    d3_mapdefs = r.d3decls.get("mapdef", {})
    d3_maps_def = d3.read("def/maps.def").decode("latin-1") if d3.has("def/maps.def") else ""
    for m in MAPS:
        base = f"{MAP_DIR}/{m}"
        if not d3.has(base + ".map"):
            r.missing.append(f"map {base}")
            continue
        proc = d3.read(base + ".proc").decode("latin-1") if d3.has(base + ".proc") else ""
        files[base + ".map"] = mi.rewrite_map(d3.read(base + ".map").decode("latin-1"), m, proc).encode("latin-1")
        for ext in (".proc", ".cm"):
            files[base + ext] = mi.rewrite_materials(d3.read(base + ext).decode("latin-1")).encode("latin-1")
        if d3.has(base + ".script"):
            files[base + ".script"] = d3.read(base + ".script")
        title = m
        md = re.search(r"mapDef\s+game/mp/" + m + r"\s*\{([^}]*)\}", d3_maps_def)
        if md:
            sid = re.search(r'"name"\s+"([^"]+)"', md.group(1))
            if sid:
                title = r.d3_string(sid.group(1)) if sid.group(1).startswith("#") else sid.group(1)
        map_defs.append(
            f"mapDef game/mp/{m} {{\n"
            f'\t"devname"\t\t"{m}"\n'
            f'\t"name"\t\t"{title}"\n'
            f'\t"deathwalkmap"\t\t"none"\n'
            f'\t"Deathmatch"\t\t"1"\n'
            f'\t"Team DM"\t\t"1"\n'
            f'\t"snd_loadmusic"\t\t"mapload_multiplayer1"\n'
            "}\n")
    code = {
        "def/d3w_maps.def": ("\n".join(map_defs) + "\n" + mi.emit_defs()).encode("latin-1"),
    }
    report = []
    if mi.unknown:
        report.append("map entity classes left as they are: " + ", ".join(sorted(mi.unknown)))
    for m, n in sorted(mi.dropped.items()):
        report.append(f"{m}: {n} entities left out (adrenaline)")
    for m, names in sorted(mi.nudged.items()):
        report.append(f"{m}: moved 1/16 unit into a portal area: " + ", ".join(names))
    return files, code, report
