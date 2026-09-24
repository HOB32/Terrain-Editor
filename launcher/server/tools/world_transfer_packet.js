// Writes a sample zone "world transfer" packet (a7 0d + KotK login applicationData) as hex, for
// the offline emulator check in launcher/debugger/re/check_world_transfer.py.
//   node tools/world_transfer_packet.js > packet.hex
const path = require("node:path");
process.chdir(path.join(__dirname, ".."));
const { worldTransferPacket } = require("../protocol1087");
const packet = worldTransferPacket({
  serverAddress: "127.0.0.1:1118",
  serverTicket: "0000000000000001",
  guid: "0xaab49beaf56f2c5e",
  sessionId: "0x0000000000000001",
  characterName: "gei"
});
process.stdout.write(packet.toString("hex"));
