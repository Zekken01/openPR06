"""Retarget Doom 3's player weapon animations onto Prey's multiplayer player.

Doom 3's marine (models/md5/characters/npcs/playermoves/spplayer.md5mesh) and
Prey's multiplayer characters (models/player/multiplayer/*.md5mesh, which all
share one skeleton) have different joints, so Doom 3's anims can't play on
Prey's model as they are. This rebuilds them for Prey's skeleton:

1. Pose Prey's skeleton like the marine's bind pose: turn each mapped bone so
   it points where the marine's does (and, for the spine and hands, so the
   shoulders and knuckles line up too).
2. Each frame, give every mapped Prey joint the marine joint's rotation away
   from that shared pose. Bone lengths stay Prey's.
3. Move Rattach_gun, where the weapon's world model hangs, onto the marine's
   attach joint for that weapon (MGATTACHER and so on), so the gun sits in the
   hand as in Doom 3.

Only the torso channel (b1 and below) is rebuilt; the legs keep Prey's own
walk and run anims. Prey also plays a weapon's idle on the legs while the
player stands still, so the joints outside the torso hold the first frame of
Prey's own idle (th_idle) rather than the bind pose.

Singleplayer Tommy (model_tommy) has his own mesh, without the multiplayer
skeleton's 12 cloth joints, and an anim must have its mesh's joints. So the
anims are built twice: once for each mesh, each with that model's own idle.
Matrices are idTech4's
row-vector form:
world_rot = local_rot * parent_rot, world_pos = parent_pos + local_pos * parent_rot.
"""

import math
import re

D3_MESH = "models/md5/characters/npcs/playermoves/spplayer.md5mesh"
D3_MODEL = "model_sp_marine"
PREY_MESH = "models/player/multiplayer/tommy.md5mesh"
PREY_MODEL = "model_multiplayer_base"
PREY_IDLE = "models/player/multiplayer/anim/th_idle.md5anim"
ANIM_DIR = "models/player/multiplayer/anim/d3w"
# singleplayer Tommy (def/player.def)
PREY_SP_MESH = "models/player/tommy.md5mesh"
PREY_SP_MODEL = "model_tommy"
PREY_SP_IDLE = "models/player/anim/th_idle.md5anim"
SP_ANIM_DIR = "models/player/anim/d3w"

# Prey joint <- Doom 3 joint, with the bone used to line the two up: from the
# joint towards a point (a joint, or the middle of several), and optionally a
# second direction across it (shoulder to shoulder, knuckle to knuckle).
SHOULDERS = (("Lshldr",), ("Rshldr",)), (("Luparm",), ("Ruparm",))
KNUCKLES_L = (("L_indx1",), ("L_rng1",)), (("Lindex1",), ("Lfings1",))
KNUCKLES_R = (("R_indx1",), ("R_rng1",)), (("Rindex1",), ("Rfings1",))
JOINT_MAP = [
    # prey,      doom 3,       prey bone end,          doom 3 bone end,        across
    ("b1",       "Waist",      ("b2",),                ("Chest",),             SHOULDERS),
    ("b2",       "Chest",      ("b3",),                ("Shoulders",),         SHOULDERS),
    ("b3",       "Shoulders",  ("neck",),              ("Loneck",),            SHOULDERS),
    ("neck",     "Head",       None,                   None,                   None),
    ("Lclav",    "Lshldr",     ("Lshldr",),            ("Luparm",),            None),
    ("Lshldr",   "Luparm",     ("Lelbow",),            ("Lloarm",),            None),
    ("Lelbow",   "Lloarm",     ("Lwrist",),            ("Lhand",),             None),
    ("Lwrist",   "Lhand1",     ("L_indx1", "L_rng1"),  ("Lindex1", "Lfings1"), KNUCKLES_L),
    ("L_indx1",  "Lindex1",    ("L_indx2",),           ("Lindex2",),           None),
    ("L_indx2",  "Lindex2",    ("L_indx3",),           ("Lindex3",),           None),
    ("L_indx3",  "Lindex3",    None,                   None,                   None),
    ("L_mddl1",  "Lfings1",    ("L_mddl2",),           ("Lfings2",),           None),
    ("L_mddl2",  "Lfings2",    ("L_mddl3",),           ("Lfings3",),           None),
    ("L_mddl3",  "Lfings3",    None,                   None,                   None),
    ("L_rng1",   "Lfings1",    ("L_rng2",),            ("Lfings2",),           None),
    ("L_rng2",   "Lfings2",    None,                   None,                   None),
    ("L_thmb1",  "lthumb1",    ("L_thmb2",),           ("Lthumb2",),           None),
    ("L_thmb2",  "Lthumb2",    None,                   None,                   None),
    ("Rclav",    "Rshldr",     ("Rshldr",),            ("Ruparm",),            None),
    ("Rshldr",   "Ruparm",     ("Relbow",),            ("Rloarm",),            None),
    ("Relbow",   "Rloarm",     ("Rwrist",),            ("Rhand",),             None),
    ("Rwrist",   "Rhand1",     ("R_indx1", "R_rng1"),  ("Rindex1", "Rfings1"), KNUCKLES_R),
    ("R_indx1",  "Rindex1",    ("R_indx2",),           ("Rindex2",),           None),
    ("R_indx2",  "Rindex2",    ("R_indx3",),           ("Rindex3",),           None),
    ("R_indx3",  "Rindex3",    None,                   None,                   None),
    ("R_mddl1",  "Rfings1",    ("R_mddl2",),           ("Rfings2",),           None),
    ("R_mddl2",  "Rfings2",    ("R_mddl3",),           ("Rfings3",),           None),
    ("R_mddl3",  "Rfings3",    None,                   None,                   None),
    ("R_rng1",   "Rfings1",    ("R_rng2",),            ("Rfings2",),           None),
    ("R_rng2",   "Rfings2",    None,                   None,                   None),
    ("R_thmb1",  "Rthumb1",    ("R_thmb2",),           ("Rthumb2",),           None),
    ("R_thmb2",  "Rthumb2",    None,                   None,                   None),
]
# Doom 3's attach joints hang from Rhand, Rhand1 or Lhand1; Rhand1 sits on
# Rhand, so both count as the right hand.
HAND_OF = {"Rhand": "Rhand1", "Rhand1": "Rhand1", "Lhand": "Lhand1", "Lhand1": "Lhand1"}
TORSO_ROOT = "b1"          # Prey's torso channel is ( *b1 )
D3_TORSO_ROOT = "Waist"    # Doom 3's is ( *Waist )
GUN_JOINT = "Rattach_gun"  # every weapon's "joint_attach"

# Doom 3 anim name suffix -> the name Prey's player script asks for. Unlisted
# suffixes keep their name.
RENAME = {"punch_right": "fire1", "punch_left": "fire2", "throw": "fire",
          "throw_start": None, "throw_quick": None}


# ---------------------------------------------------------------------------
# math
# ---------------------------------------------------------------------------

I3 = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def q2m(x, y, z, w):
    x2, y2, z2 = x + x, y + y, z + z
    xx, xy, xz = x * x2, x * y2, x * z2
    yy, yz, zz = y * y2, y * z2, z * z2
    wx, wy, wz = w * x2, w * y2, w * z2
    return [[1 - (yy + zz), xy - wz, xz + wy], [xy + wz, 1 - (xx + zz), yz - wx], [xz - wy, yz + wx, 1 - (xx + yy)]]


def m2q(m):
    """Inverse of q2m, as x, y, z with w >= 0 (md5 files store x y z only)."""
    trace = m[0][0] + m[1][1] + m[2][2]
    if trace > 0:
        t = trace + 1.0
        s = 0.5 / math.sqrt(t)
        q = [(m[2][1] - m[1][2]) * s, (m[0][2] - m[2][0]) * s, (m[1][0] - m[0][1]) * s, s * t]
    else:
        nxt = [1, 2, 0]
        i = 0
        if m[1][1] > m[0][0]:
            i = 1
        if m[2][2] > m[i][i]:
            i = 2
        j = nxt[i]
        k = nxt[j]
        t = (m[i][i] - (m[j][j] + m[k][k])) + 1.0
        s = 0.5 / math.sqrt(t)
        q = [0.0, 0.0, 0.0, 0.0]
        q[i] = s * t
        q[3] = (m[k][j] - m[j][k]) * s
        q[j] = (m[j][i] + m[i][j]) * s
        q[k] = (m[k][i] + m[i][k]) * s
    if q[3] < 0:
        q = [-c for c in q]
    return q[0], q[1], q[2]


def tr(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def mul(a, b):
    return [[a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j] for j in range(3)] for i in range(3)]


def vmul(v, a):
    return [v[0] * a[0][j] + v[1] * a[1][j] + v[2] * a[2][j] for j in range(3)]


def vadd(a, b):
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def vsub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def norm(a):
    length = math.sqrt(dot(a, a)) or 1.0
    return [a[0] / length, a[1] / length, a[2] / length]


def axis_angle(axis, ang):
    """Row-vector rotation by ang radians about a unit axis."""
    x, y, z = axis
    c, s = math.cos(ang), math.sin(ang)
    t = 1 - c
    return [[t * x * x + c, t * x * y + s * z, t * x * z - s * y],
            [t * x * y - s * z, t * y * y + c, t * y * z + s * x],
            [t * x * z + s * y, t * y * z - s * x, t * z * z + c]]


def rot_between(a, b):
    """Shortest rotation taking direction a to direction b (a * R ~ b)."""
    a, b = norm(a), norm(b)
    v = cross(a, b)
    s = math.sqrt(dot(v, v))
    c = dot(a, b)
    if s < 1e-9:
        if c > 0:
            return [r[:] for r in I3]
        p = cross(a, [1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else cross(a, [0.0, 1.0, 0.0])
        return axis_angle(norm(p), math.pi)
    return axis_angle([v[0] / s, v[1] / s, v[2] / s], math.atan2(s, c))


def twist_onto(axis, a, b):
    """Rotation about axis taking a's component across axis onto b's."""
    pa = norm(vsub(a, [x * dot(a, axis) for x in axis]))
    pb = norm(vsub(b, [x * dot(b, axis) for x in axis]))
    ang = math.atan2(dot(cross(pa, pb), axis), dot(pa, pb))
    return axis_angle(axis, ang)


# ---------------------------------------------------------------------------
# md5 files
# ---------------------------------------------------------------------------

NUM = r"(-?[\d.]+(?:e[-+]?\d+)?)"
VEC = r"\(\s*" + r"\s+".join([NUM] * 3) + r"\s*\)"


def calcw(x, y, z):
    return math.sqrt(abs(1.0 - (x * x + y * y + z * z)))


class Skeleton:
    """An md5mesh's joints: names, parents and bind pose (object space)."""

    def __init__(self, text):
        body = re.search(r"joints\s*\{(.*?)\}", text, re.S).group(1)
        self.names, self.parents, self.pos, self.rot = [], [], [], []
        for m in re.finditer(r'"([^"]+)"\s+(-?\d+)\s+' + VEC + r"\s*" + VEC, body):
            v = [float(m.group(i)) for i in range(3, 9)]
            self.names.append(m.group(1))
            self.parents.append(int(m.group(2)))
            self.pos.append(v[:3])
            self.rot.append(q2m(v[3], v[4], v[5], calcw(*v[3:6])))
        self.index = {n: i for i, n in enumerate(self.names)}

    def subtree(self, root):
        r = self.index[root]
        inside = set()
        for i, p in enumerate(self.parents):
            if i == r or p in inside:
                inside.add(i)
        return inside


class Anim:
    def __init__(self, text):
        self.frameRate = int(re.search(r"frameRate\s+(\d+)", text).group(1))
        hier = re.search(r"hierarchy\s*\{(.*?)\}", text, re.S).group(1)
        self.hier = [(n, int(p), int(f), int(s)) for n, p, f, s in re.findall(r'"([^"]+)"\s+(-?\d+)\s+(\d+)\s+(\d+)', hier)]
        self.names = [h[0] for h in self.hier]
        self.bounds = [m.groups() for m in re.finditer(VEC + r"\s*" + VEC, re.search(r"bounds\s*\{(.*?)\}", text, re.S).group(1))]
        self.base = [[float(x) for x in m.groups()] for m in re.finditer(VEC + r"\s*" + VEC, re.search(r"baseframe\s*\{(.*?)\}", text, re.S).group(1))]
        self.frames = [[float(x) for x in m.group(1).split()] for m in re.finditer(r"frame\s+\d+\s*\{(.*?)\}", text, re.S)]

    def local(self, f):
        data = self.frames[f]
        out = []
        for i, (_, _, flags, start) in enumerate(self.hier):
            c = list(self.base[i])
            k = start
            for bit in range(6):
                if flags & (1 << bit):
                    c[bit] = data[k]
                    k += 1
            out.append((c[:3], q2m(c[3], c[4], c[5], calcw(c[3], c[4], c[5]))))
        return out


def write_anim(names, parents, frames, frame_rate, bounds, animated):
    """frames[f][joint] = (local pos, local rot). Joints in animated get all six
    components per frame; the rest keep frame 0's pose (the baseframe)."""
    n = len(names)
    starts = {}
    for i in range(n):
        if i in animated:
            starts[i] = len(starts) * 6
    out = ["MD5Version 10", 'commandline "d3weapons retarget"', "",
           f"numFrames {len(frames)}", f"numJoints {n}", f"frameRate {frame_rate}",
           f"numAnimatedComponents {len(starts) * 6}", "", "hierarchy {"]
    out += [f'\t"{names[i]}"\t{parents[i]} {63 if i in starts else 0} {starts.get(i, 0)}' for i in range(n)]
    out += ["}", "", "bounds {"]
    out += ["\t( %s %s %s ) ( %s %s %s )" % tuple(b) for b in bounds]
    out += ["}", "", "baseframe {"]
    out += ["\t( %.4f %.4f %.4f ) ( %.6f %.6f %.6f )" % (*p, *m2q(r)) for p, r in frames[0]]
    out.append("}")
    for f, joints in enumerate(frames):
        out += ["", f"frame {f} {{"]
        out += ["\t%.4f %.4f %.4f %.6f %.6f %.6f" % (*joints[i][0], *m2q(joints[i][1])) for i in sorted(starts)]
        out.append("}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# retargeting
# ---------------------------------------------------------------------------

class Retargeter:
    def __init__(self, d3_mesh_text, prey_mesh_text, prey_idle_text):
        self.src = Skeleton(d3_mesh_text)
        self.dst = Skeleton(prey_mesh_text)
        d = self.dst
        # bind pose, local to the parent
        self.dst_local = []
        for i, p in enumerate(d.parents):
            if p < 0:
                self.dst_local.append((d.pos[i], d.rot[i]))
            else:
                self.dst_local.append((vmul(vsub(d.pos[i], d.pos[p]), tr(d.rot[p])), mul(d.rot[i], tr(d.rot[p]))))
        # Prey's standing pose (object space), for the joints outside the torso
        idle = Anim(prey_idle_text)
        if idle.names != d.names:
            raise SystemExit("Prey's idle anim joints differ from the mesh's")
        self.stand = []
        for i, (lp, lr) in enumerate(idle.local(0)):
            p = d.parents[i]
            if p < 0:
                self.stand.append((lp, lr))
            else:
                pp, pr = self.stand[p]
                self.stand.append((vadd(pp, vmul(lp, pr)), mul(lr, pr)))
        self.torso = d.subtree(TORSO_ROOT)
        self.gun = d.index[GUN_JOINT]
        self.map = {d.index[a]: self.src.index[b] for a, b, *_ in JOINT_MAP}
        self.align = self._shared_pose()

    def _shared_pose(self):
        """Per mapped Prey joint: C with prey_rot = C * doom3_rot when both
        skeletons stand in the marine's bind pose."""
        d, s = self.dst, self.src
        pos = [p[:] for p in d.pos]
        rot = [[r[:] for r in m] for m in d.rot]
        children = {i: d.subtree(d.names[i]) for i in range(len(d.names))}

        def point(skel_pos, index, names):
            pts = [skel_pos[index[n]] for n in names]
            return [sum(p[k] for p in pts) / len(pts) for k in range(3)]

        def turn(j, r):
            pivot = pos[j]
            for k in children[j]:
                pos[k] = vadd(pivot, vmul(vsub(pos[k], pivot), r))
                rot[k] = mul(rot[k], r)

        for dname, sname, dend, send, across in JOINT_MAP:
            j = d.index[dname]
            if dend is None:
                continue
            want = vsub(point(s.pos, s.index, send), s.pos[s.index[sname]])
            turn(j, rot_between(vsub(point(pos, d.index, dend), pos[j]), want))
            if across:
                (da, db), (sa, sb) = across
                have = vsub(point(pos, d.index, db), point(pos, d.index, da))
                goal = vsub(point(s.pos, s.index, sb), point(s.pos, s.index, sa))
                turn(j, twist_onto(norm(want), have, goal))
        return {j: mul(rot[j], tr(s.rot[sj])) for j, sj in self.map.items()}

    def _source_frames(self, anim):
        """Doom 3 torso joints in object space, frame by frame, with the joints
        above the torso held in the bind pose."""
        s = self.src
        if anim.names != s.names:
            raise SystemExit("Doom 3 player anim joints differ from the mesh's")
        root = s.index[D3_TORSO_ROOT]
        inside = s.subtree(D3_TORSO_ROOT)
        rp = s.parents[root]
        frames = []
        for f in range(len(anim.frames)):
            loc = anim.local(f)
            world = {rp: (s.pos[rp], s.rot[rp])}
            for i in sorted(inside):
                p, r = loc[i]
                pp, pr = world[s.parents[i]]
                world[i] = (vadd(pp, vmul(p, pr)), mul(r, pr))
            frames.append(world)
        return frames

    def retarget(self, anim, attacher=None):
        """Prey md5anim text for a Doom 3 player anim. attacher names the Doom 3
        joint the weapon's world model hangs from; Rattach_gun follows it."""
        d = self.dst
        src_frames = self._source_frames(anim)
        att = self.src.index[attacher] if attacher else None
        out = []
        for sw in src_frames:
            world = []
            for i, p in enumerate(d.parents):
                if i not in self.torso:
                    world.append(self.stand[i])
                    continue
                pp, pr = world[p]
                lp, lr = self.dst_local[i]
                pos = vadd(pp, vmul(lp, pr))
                if i in self.map:
                    rot = mul(self.align[i], sw[self.map[i]][1])
                elif i == self.gun and att is not None:
                    pos, rot = self._gun(sw, att, world)
                else:
                    rot = mul(lr, pr)
                world.append((pos, rot))
            local = []
            for i, p in enumerate(d.parents):
                if p < 0:
                    local.append(world[i])
                else:
                    pp, pr = world[p]
                    local.append((vmul(vsub(world[i][0], pp), tr(pr)), mul(world[i][1], tr(pr))))
            out.append(local)
        bounds = anim.bounds if len(anim.bounds) == len(out) else [anim.bounds[0]] * len(out)
        return write_anim(d.names, d.parents, out, anim.frameRate, bounds, self.torso)

    def _gun(self, sw, att, world):
        """The attacher's place in the hand it hangs from, moved to Prey's hand.
        Its rotation stays the marine's: the gun points the same way."""
        s = self.src
        hand = s.index[HAND_OF.get(s.names[s.parents[att]], s.names[s.parents[att]])]
        dhand = next(j for j, sj in self.map.items() if sj == hand)
        ap, ar = sw[att]
        hp, hr = sw[hand]
        # offset in the Doom 3 hand's frame -> Prey hand's frame -> world
        off = vmul(vmul(vsub(ap, hp), tr(hr)), tr(self.align[dhand]))
        return vadd(world[dhand][0], vmul(off, world[dhand][1])), ar


def build(retargeter, read_d3, d3_model_body, attachers, anim_dir=ANIM_DIR):
    """attachers: {weapon: Doom 3 attach joint or None}. Returns the md5anims
    ({path: bytes}, under anim_dir) and the anim lines for Prey's player model,
    named d3w_<weapon>_<anim> (a weapon def's "playerAnimPrefix" is d3w_<weapon>)."""
    files, lines = {}, []
    anims = player_anims(d3_model_body, list(attachers))
    for w, attacher in attachers.items():
        if w not in anims:
            raise SystemExit(f"no Doom 3 player anims for {w}")
        for name, sources in anims[w]:
            paths = []
            for src in sources:
                path = f"{anim_dir}/{w}/{src.rsplit('/', 1)[-1]}"
                if path not in files:
                    files[path] = retargeter.retarget(Anim(read_d3(src)), attacher).encode("latin-1")
                paths.append(path)
            lines.append(f"anim d3w_{w}_{name}\t" + ", ".join(paths))
    return files, lines


def player_anims(d3_model_body, weapon_names):
    """{weapon: [(prey anim name, [doom 3 md5anim paths])]} from the marine's model decl."""
    anims = {}
    body = re.sub(r"//[^\n]*", "", d3_model_body)
    for m in re.finditer(r"\banim\s+(\w+)\s+([^\n{]+)", body):
        name, files = m.group(1), [f.strip() for f in m.group(2).split(",") if f.strip()]
        for w in weapon_names:
            if name.lower().startswith(w + "_"):
                suffix = name[len(w) + 1:].lower()
                suffix = RENAME.get(suffix, suffix)
                if suffix and (suffix, files) not in anims.get(w, []):
                    anims.setdefault(w, []).append((suffix, files))
    for w, lst in anims.items():
        have = {n for n, _ in lst}
        by = dict(lst)
        # Prey's player script also asks for these
        if "aside" not in have and "lower" in by:
            lst.append(("aside", by["lower"]))
        if "aim" not in have and "idle" in by:
            lst.append(("aim", by["idle"]))
        if "reload" not in have and "reload_start" not in have and "idle" in by:
            lst.append(("reload", by["idle"]))
    return anims
