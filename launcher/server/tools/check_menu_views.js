// Offline check of the menu cameras (StaticView replies), no game needed. Decodes each reply
// the zone server would send and runs it through the client's own math:
//   handler 0xaa4020: camera = F0..F2 + F6 * dir(F3 + F4, F5), dir(a,p) = (cos p sin a, sin p, cos p cos a)
//   camera tick 0x6e60a1: yaw = atan2(dx, dz) + F7, pitch = atan2(dy, flat) + F8 toward the actor
//   actor turned to F3 (0x534270); headings are atan2(x, z) (StaticViewLocations "mesa")
// then projects the character (feet, waist, head) onto a 16:9 screen with the view's FOV.
// Screen x: 0 = left edge, 1 = right edge (the skin grid covers roughly x > 0.46);
// screen y: 0 = top, 1 = bottom.
//   node tools/check_menu_views.js [x y z]
const path = require("node:path");
process.chdir(path.join(__dirname, ".."));
const p = require("../protocol1087");
const feet = process.argv.length >= 5 ? process.argv.slice(2, 5).map(Number) : p.menuSpot() ?? [-1860.44, 102.3, 3281.14];
// Stage objects (LoginZone_objects.json: [name, x, y, z]) with rough radii; anything this
// close to the line from the camera to the character hides the character.
const objects = require("../data/client/LoginZone_objects.json");
const RADIUS = [[/SemiVolvo|ShippingContainer|SemiTrailer/, 4], [/AbandonedTruck|CarLift/, 3], [/Sedan|Truck|Car/, 2.5],
  [/TrashPile|Pileof/, 1.5], [/Door|Window|Vent|HVAC|Bumper/, 0], [/./, 0.7]];
const radiusOf = (name) => RADIUS.find(([re]) => re.test(name))[1];
function blockers(cam, targets) {
  const hits = new Set();
  for (const [name, x, y, z] of objects) {
    const r = radiusOf(name);
    if (!r || Math.hypot(x - feet[0], z - feet[2]) > 25) continue;
    for (const t of targets) {
      for (let s = 0; s <= 1; s += 0.05) {
        const q = [cam[0] + (t[0] - cam[0]) * s, cam[1] + (t[1] - cam[1]) * s, cam[2] + (t[2] - cam[2]) * s];
        if (Math.hypot(q[0] - x, q[2] - z) < r && q[1] > y - 0.5 && q[1] < y + r + 1.5 && Math.hypot(t[0] - x, t[2] - z) > 0.4) {
          hits.add(`${name}@(${x.toFixed(1)},${z.toFixed(1)})`);
        }
      }
    }
  }
  return [...hits];
}
const views = p.menuViews();
const heading = Number(views.heading ?? 0);
const names = ["kotkdefault", "kotkcharacter", "kotkappearance", "kotkappearancegear", "kotkappearancegearhead",
  "kotkappearancegearface", "kotkappearancegeareyes", "kotkappearancegearchest", "kotkappearancegearhands",
  "kotkappearancegearlegs", "kotkappearancegearfeet", "kotkappearancegearback", "kotkappearancegearbodyarmor",
  "kotkappearanceweaponsguns", "kotkappearanceemotes"];
const aspect = 16 / 9;
let bad = 0;
for (const name of names) {
  const b = p.staticViewReply(name, feet, heading);
  const F = Array.from({ length: 10 }, (_, i) => b.readFloatLE(7 + 4 * i));
  const a = F[3] + F[4], pc = F[5];
  const cam = [F[0] + F[6] * Math.cos(pc) * Math.sin(a), F[1] + F[6] * Math.sin(pc), F[2] + F[6] * Math.cos(pc) * Math.cos(a)];
  const d = feet.map((v, i) => v - cam[i]);
  const yaw = Math.atan2(d[0], d[2]) + F[7];
  const pitch = Math.atan2(d[1], Math.hypot(d[0], d[2])) + F[8];
  // camera basis (left-handed, y up): forward f, right r, up u
  const f = [Math.cos(pitch) * Math.sin(yaw), Math.sin(pitch), Math.cos(pitch) * Math.cos(yaw)];
  const r = [Math.cos(yaw), 0, -Math.sin(yaw)];
  const u = [f[1] * r[2] - f[2] * r[1], f[2] * r[0] - f[0] * r[2], f[0] * r[1] - f[1] * r[0]]; // up = forward x right
  const t = Math.tan((F[9] * Math.PI / 180) / 2);
  const project = (h) => {
    const w = [feet[0] - cam[0], feet[1] + h - cam[1], feet[2] - cam[2]];
    const z = w[0] * f[0] + w[1] * f[1] + w[2] * f[2];
    const x = w[0] * r[0] + w[1] * r[1] + w[2] * r[2];
    const y = w[0] * u[0] + w[1] * u[1] + w[2] * u[2];
    // Screen x mirrored: calibrated against an in-game screenshot (side +0.40 with the old
    // unmirrored sign put the character at 0.72 where this predicted 0.28).
    return z <= 0 ? null : [0.5 - x / (z * t * aspect) / 2, 0.5 - y / (z * t) / 2];
  };
  // facing: the character's heading against the direction from it to the camera
  const toCam = Math.atan2(cam[0] - feet[0], cam[2] - feet[2]);
  let turn = Math.abs(((toCam - F[3]) % (2 * Math.PI) + 3 * Math.PI) % (2 * Math.PI) - Math.PI);
  const pts = [0, 1.0, 1.75].map(project);
  const fmt = (q) => q ? `(${q[0].toFixed(2)}, ${q[1].toFixed(2)})` : "behind camera";
  const facing = turn < 0.2 ? "faces camera" : turn > Math.PI - 0.2 ? "back to camera" : `turned ${(turn * 180 / Math.PI).toFixed(0)} deg`;
  const around = F[4] > 3 ? " (camera behind by design)" : "";
  const waist = pts[1];
  const blocked = blockers(cam, [0.1, 1.0, 1.7].map((h) => [feet[0], feet[1] + h, feet[2]]));
  const ok = waist && (F[4] > 3 || turn < 0.2) && (name === "kotkdefault" ? waist[0] > 0.5 : waist[0] < 0.46) && waist[0] > 0.05 &&
    !blocked.length;
  if (!ok) bad++;
  console.log(`${ok ? "ok " : "BAD"} ${name.padEnd(28)} ${facing}${around}; feet ${fmt(pts[0])} waist ${fmt(pts[1])} head ${fmt(pts[2])}` +
    ` camera (${cam.map((v) => v.toFixed(1)).join(", ")})${blocked.length ? " BLOCKED BY " + blocked.join(", ") : " clear view"}`);
}
process.exit(bad ? 1 : 0);
