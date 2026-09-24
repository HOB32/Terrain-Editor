// Per-PC locations, so the workspace runs from the dev hub on any machine.
// - Client: Z1BR_CLIENT, else %LOCALAPPDATA%\z1br-new\client (prepared by ../setup_client.py from the
//   Steam H1Z1 install; kept out of OneDrive because it holds the game).
// - h1emu transport (SOEServer, LoginServer, h1emu-core): Z1BR_SERVER may name a local-test-h1z1
//   checkout; otherwise the dev hub's launcher/server install of npm h1z1-server is used. Only the
//   login/transport layer is taken from it - the BR1315 world is served by this folder's modules.
const fs=require('node:fs');
const path=require('node:path');

function clientRoot() {
  if(process.env.Z1BR_CLIENT) return path.resolve(process.env.Z1BR_CLIENT);
  const local=process.env.LOCALAPPDATA||path.join(require('node:os').homedir(),'AppData','Local');
  return path.join(local,'z1br-new','client');
}

const LOGIN='out/servers/LoginServer/loginserver.js';
function serverRoot() {
  const candidates=[process.env.Z1BR_SERVER,
    path.resolve(__dirname,'../../launcher/server/node_modules/h1z1-server')].filter(Boolean);
  const found=candidates.find(root=>fs.existsSync(path.join(root,LOGIN)));
  if(!found) throw new Error('h1z1-server not found. Run "npm install" in launcher/server or set Z1BR_SERVER. Tried: '+candidates.join(', '));
  return found;
}
function serverModule(relative,root=serverRoot()) { return require(path.join(root,relative)); }
// h1emu-core sits beside h1z1-server in an npm install, and under it in a source checkout.
function h1emuCore(root=serverRoot()) { return require(require.resolve('h1emu-core',{paths:[root]})); }

module.exports={clientRoot,serverRoot,serverModule,h1emuCore};
