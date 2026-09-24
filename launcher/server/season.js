// Christmas season for the Z1BR zone servers. The Dev Hub's Terrain tool (Christmas tab,
// season_build.py) installs the client overlay Assets_287.pack and writes data/season.json;
// delete that file (or Uninstall in the tool) to go back to normal weather.
//
// What the server drives (decoded from the 1087 client, see season_build.py):
// - Snow cover: the client's weather simulator (H1Z1.exe 0x141813b10) sets the "Snow"
//   material parameter to 1 - clamp(0.2 * (temperature - 30), 0, 1) from UpdateWeatherData,
//   and the overlay switches on the passes that draw it. So the snow "gathers" as the
//   temperature is lowered from start_temp to end_temp over gather_minutes: none above
//   35F, full at 30F and below. Precipitation stays 0, or the same formula also draws rain
//   streaks (Rain = precipitation * f) while the temperature crosses 30-35F.
// - Falling snow: the overlay's EFX_Xmas_Snowfall composite, attached to the player's own
//   character (Character.AddEffectTagCompositeEffect) so it follows them; sent only to that
//   player, so nobody draws anyone else's snow.
// - Evening light for the decorations: the in-game clock (GameTimeSync) set to `time`.
const fs = require("node:fs");

const FILE = process.env.Z1BR_SEASON_FILE || `${__dirname}/data/season.json`;

function load() {
  if (process.env.Z1BR_SEASON === "0") return null;
  try {
    const season = JSON.parse(fs.readFileSync(FILE, "utf8"));
    return season?.enabled ? season : null;
  } catch {
    return null;
  }
}

const lerp = (a, b, t) => a + (b - a) * t;

// The weather for `minutes` into the season. Fog 0..1 maps onto h1z1-server's fog density
// range (the winter template uses 0.000235).
function weatherAt(season, base, minutes) {
  const w = season.weather ?? {};
  const gather = Number(w.gather_minutes ?? 20);
  const t = gather > 0 ? Math.min(1, Math.max(0, minutes / gather)) : 1;
  const temperature = season.snowCover === false ? 50 : lerp(Number(w.start_temp ?? 38), Number(w.end_temp ?? 27), t);
  const fog = Number(w.fog ?? 0.35);
  const overcast = Number(w.overcast ?? 0.75);
  const wind = Number(w.wind ?? 1.5);
  return {
    ...base,
    temperature,
    globalPrecipitation: 0,
    rainMinStrength: 0,
    rainminStrength: 0, // the 1080 schema's spelling
    rainRampupTimeSeconds: 1,
    overcast: overcast * 100,
    skyClarity: lerp(0.9, 0.15, overcast),
    fogDensity: lerp(0.00002, 0.0009, fog * fog),
    fogFloor: 60,
    fogGradient: lerp(0.0006, 0.004, fog),
    cloudWeight0: lerp(0.01, 0.12, overcast),
    cloudWeight1: lerp(0.01, 0.06, overcast),
    cloudWeight2: lerp(0.01, 0.12, overcast),
    cloudWeight3: lerp(0.01, 0.1, overcast),
    wind,
    windDirectionX: 2,
    windDirectionY: 0,
    windDirectionZ: 1,
    cloudFile: "sky_Z_clouds.dds",
    transitionTime: 20
  };
}

// Hooks the season into a ZoneServer2016 after start(). Returns the season or null.
function attach(server) {
  const season = load();
  if (!season) return null;
  // Only the season's own world (Z2: training and matches). The menu (LoginZone) keeps its
  // stock weather - it stalled once with the season on, and snow there is not needed.
  const zone = process.env.Z1BR_ZONE || "LoginZone";
  if (zone !== (season.zone ?? "Z2")) return null;
  const wm = server.weatherManager;
  const base = { ...(wm.templates?.winter ?? wm.weather ?? {}) };
  const started = Date.now();
  wm.dynamicEnabled = false;
  clearTimeout(wm.dynamicWorker);
  wm.weather = weatherAt(season, base, 0);
  // Weather goes out only while the snow is gathering, and only when the snow cover it
  // gives has moved by 10% or more since the last send; once gathered, nothing more is
  // sent (new players get it in SendZoneDetails). A resend storm is the first suspect in
  // client stalls, so keep it rare. Z1BR_SEASON_WEATHER_TICK=0 turns the ramp off.
  const cover = (w) => 1 - Math.min(1, Math.max(0, 0.2 * (w.temperature - 30)));
  let sentCover = cover(wm.weather);
  const gather = Number(season.weather?.gather_minutes ?? 20);
  if (process.env.Z1BR_SEASON_WEATHER_TICK !== "0" && gather > 0) {
    server._z1brSeasonTimer = setInterval(() => {
      const minutes = (Date.now() - started) / 60000;
      wm.weather = weatherAt(season, base, minutes);
      const now = cover(wm.weather);
      if (Math.abs(now - sentCover) >= 0.1 || (minutes >= gather && now !== sentCover)) {
        sentCover = now;
        if (Object.keys(server._clients ?? {}).length) wm.sendUpdateToAll(server);
      }
      if (minutes >= gather) clearInterval(server._z1brSeasonTimer);
    }, 30000);
  } else {
    wm.weather = weatherAt(season, base, gather);
  }
  if (Number.isFinite(Number(season.time))) {
    const tm = server.inGameTimeManager;
    tm.time = Math.round(Number(season.time) * 3600) % 86400;
    if (season.freezeTime !== false) {
      tm.stop();
      tm.timeFrozenByConfig = true;
    }
  }
  console.log(`season: ${season.name ?? "Christmas"} - snow cover ${season.snowCover === false ? "off" : "gathering over " +
    (season.weather?.gather_minutes ?? 20) + " min"}, snowfall effect ${season.snowfallEffect ?? "off"}, lighting ${season.lighting}`);
  return season;
}

// Falling snow around one player. Called whenever the character (re)appears.
function snowOn(server, client, season) {
  const effectId = Number(season?.snowfallEffect);
  if (!effectId || !client?.character) return;
  server.sendData(client, "Character.AddEffectTagCompositeEffect", {
    characterId: client.character.characterId,
    effectId,
    unknownDword1: effectId,
    unknownGuid: client.character.characterId,
    unknownDword2: 3
  });
}

module.exports = { load, attach, snowOn, weatherAt };
