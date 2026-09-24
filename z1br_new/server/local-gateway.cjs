const http = require('node:http');
const { createHash, randomBytes } = require('node:crypto');

async function startGateway({ port = 8090, log = console.log, session } = {}) {
  const ticket = session ? session.ticket : randomBytes(32).toString('base64url');
  const key = createHash('sha512').update('h1z1-kotk-local-gateway').digest('base64');
  const xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<createsessionresponse><country>GB</country><securityKey>' + key +
    '</securityKey><sessionid>' + ticket +
    '</sessionid><status>SUCCESS</status></createsessionresponse>';
  let expectedHost;
  const server = http.createServer((req, res) => {
    req.resume();
    const pathname = (req.url || '').split('?')[0];
    const allowed = req.socket.remoteAddress === '127.0.0.1' &&
      req.headers.host === expectedHost && req.headers.origin === undefined;
    let status = 403, body = 'Forbidden\n', type = 'text/plain';
    if (allowed) {
      status = 404; body = 'Not found\n';
      if (req.method === 'GET' && req.url === '/health') {
        status = 200; body = JSON.stringify({ service: 'z1br-local-development', gameplayReady: false });
        type = 'application/json';
      } else if (req.method === 'POST' && req.url === '/rest/auth/session/create') {
        if(session&&!session.active) {status=401; body='Local launch session expired\n';}
        else {status = 200; body = xml; type = 'application/xml;charset=UTF-8';}
      } else if (req.method === 'POST' && req.url === '/h1z1xx/live/send-event') {
        status = 204; body = '';
      }
    }
    // Never log headers, query strings, POST bodies, or the session ticket.
    log(JSON.stringify({ event: 'http', method: req.method, path: pathname.slice(0,160), status }));
    res.writeHead(status, { 'Content-Type': type, 'Content-Length': Buffer.byteLength(body),
      'Cache-Control': 'no-store', 'Connection': 'close' });
    res.end(body);
  });
  server.maxConnections = 8;
  server.requestTimeout = 5000;
  server.headersTimeout = 5000;
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', resolve);
  });
  expectedHost = `127.0.0.1:${server.address().port}`;
  if(session) server.once('close',()=>session.revoke());
  return { server, ticket, session, url: `http://${expectedHost}/rest/auth/session/create` };
}
module.exports = { startGateway };
