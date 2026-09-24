// Canonical 2016/17 weapon actors used by both the lobby preview and the zone.
// The current client table contains later aliases (AR15, RiotShotgun, Magnum,
// M40Sniper).  These actors are the old geometry/material families that are
// still present in the local asset packs.  Cosmetic skins keep their own item,
// icon, shader group and material effect; only the weapon actor and behaviour
// family are rebased.
const LEGACY_BY_PARAM=Object.freeze({
  2:'Weapon_Pistol_45Auto_3P.adr',
  6:'Weapons_M16A4_3P.adr',
  1373:'Weapon_M24_3P.adr',
  1374:'Weapons_PumpShotgun01_3P.adr',
  1388:'Weapons_Pistol_44Magnum01_3P.adr',
  1401:'Weapons_M9Auto_3P.adr',
  // Not Weapons_AK47_3P: in this build that is the 2018 AK. The old mesh ships as
  // Weapons_AK47Classic_3P; legacy-actors1315.py makes it skinnable under this name.
  1405:'Weapons_AK47Legacy_3P.adr',
  1406:'Weapons_M16A4_3P.adr',
  1414:'Weapons_Crossbow01_3P.adr',
  1454:'Weapons_MP7_3P.adr',
});

// 2016 item-sheet values for the four local practice loadout weapons.  The
// complete old weapon-definition reference payload is sent by weapons1315;
// these values keep the item preview/HUD in agreement with that payload.
const LEGACY_CORE=Object.freeze({
  6:Object.freeze({power:359,bulk:1500,active:7,passive:76,interaction:17}),
  1373:Object.freeze({power:360,bulk:1500,active:7,passive:76,interaction:17}),
  1374:Object.freeze({power:357,bulk:1500,active:7,passive:76,interaction:17}),
  1388:Object.freeze({power:356,bulk:250,active:7,passive:78,interaction:17}),
  1401:Object.freeze({power:354,bulk:100,active:7,passive:78,interaction:17}),
  1405:Object.freeze({power:358,bulk:1500,active:7,passive:76,interaction:17}),
});

function legacyModel(model,param) {
  const byParam=LEGACY_BY_PARAM[Number(param)];
  if(byParam)return byParam;
  const text=String(model||'');
  if(text==='Weapons_AR15_3P.adr')return LEGACY_BY_PARAM[6];
  if(text==='Weapons_RiotShotgun_3P.adr')return LEGACY_BY_PARAM[1374];
  if(text==='Weapons_Magnum_3P.adr')return LEGACY_BY_PARAM[1388];
  if(text==='Weapons_M40Sniper_3P.adr')return LEGACY_BY_PARAM[1373];
  if(text==='Weapons_M9_3P.adr')return LEGACY_BY_PARAM[1401];
  return text;
}

function legacyCore(param) { return LEGACY_CORE[Number(param)]; }

module.exports={LEGACY_BY_PARAM,LEGACY_CORE,legacyModel,legacyCore};
