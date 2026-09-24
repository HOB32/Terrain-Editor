const {Writer}=require('./login16.cjs');
// Prototype -> account-recipe IDs from the installed skin-slot and conversion tables.
// These describe the local preview outfit, not ownership in any online service.
const DEFAULT_SKINS=Object.freeze([[2158,1843],[2827,2839],[3250,3262],[2570,3695],
  [2038,2022],[2121,4812],[2125,3692],[2271,3675],[2254,2297],[2870,2873],
  [2209,2313],[2215,2397],[2563,2313],[2668,2315],[2109,1821],[2229,3698],
  [10,3699],[1374,3701],[83,3707],[1373,3700],[1997,3702],[1718,3704],
  [84,3858],[3378,2275],[1986,3706],[2246,5330],[2,3705],[2230,8395],
  [3522,4668],[4967,8557]]
  .map(pair=>Object.freeze(pair)));
function skinMap(w,skins) {
  w.uint32(skins.length);
  for(const [prototype,item] of skins)
    w.uint32(prototype).uint32(prototype).uint64(0x7100000000000000n+BigInt(item)).uint32(item).uint8(0);
  return w;
}
function manager(skins=DEFAULT_SKINS) {
  // Native reader 0x1411466c0: selected ID, current collection, collection map.
  const w=new Writer(0x9b).uint8(0x23).uint32(1).uint32(1).string('Local');
  skinMap(w,skins).uint32(0).uint32(1).uint32(1).uint32(1).string('Local');
  return skinMap(w,skins).uint32(0).finish();
}
module.exports={DEFAULT_SKINS,skinMap,manager};
