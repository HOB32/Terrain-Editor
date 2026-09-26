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
    const route = (req.url || '').split('?')[0];
    if (route === '/modmenu' || route.startsWith('/modmenu/')) return modmenuRoute(req, res, route, log, expectedHost);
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
// The Moderator Menu (modmenu1315.cjs): the page, its state and its actions. Same rules as the
// rest of the gateway - this PC only, the exact Host - except that the page's own requests carry
// Origin http://127.0.0.1:8090, which is accepted; any other Origin is refused.
function modmenuRoute(req, res, route, log, expectedHost) {
  const origin = req.headers.origin;
  const allowed = req.socket.remoteAddress === '127.0.0.1' && req.headers.host === expectedHost &&
    (origin === undefined || origin === `http://${expectedHost}`);
  const reply = (status, body, type = 'application/json') => {
    const data = typeof body === 'string' ? body : JSON.stringify(body);
    log(JSON.stringify({ event: 'http', method: req.method, path: route.slice(0, 160), status }));
    res.writeHead(status, { 'Content-Type': type, 'Content-Length': Buffer.byteLength(data), 'Cache-Control': 'no-store',
      'Connection': 'close', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
      ...(type.startsWith('text/html') ? { 'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'" } : {}) });
    res.end(data);
  };
  if (!allowed) { req.resume(); return reply(403, { error: 'Forbidden' }); }
  const menu = require('./modmenu1315.cjs');
  const query = new URL(req.url, `http://${expectedHost}`).searchParams;
  try {
    if (req.method === 'GET' && route === '/modmenu') {
      req.resume();
      return reply(200, require('node:fs').readFileSync(require('node:path').join(__dirname, 'modmenu1315.html'), 'utf8'), 'text/html; charset=utf-8');
    }
    if (req.method === 'GET' && route === '/modmenu/api/state') {
      req.resume();
      const state = menu.state(query.get('t') || '');
      return reply(state.status || 200, state);
    }
    if (req.method === 'POST' && route === '/modmenu/api/act') {
      let body = '', size = 0;
      req.setEncoding('utf8');
      req.on('data', chunk => { size += chunk.length; if (size > 16384) { req.destroy(); } else body += chunk; });
      req.on('end', () => {
        let result;
        try { const input = JSON.parse(body || '{}'); result = menu.act(String(input.t || ''), String(input.action || ''), input.args || {}); }
        catch (error) { result = { error: error.message, status: 400 }; }
        reply(result.status || 200, result);
      });
      return;
    }
    req.resume();
    return reply(404, { error: 'Not found' });
  } catch (error) { return reply(500, { error: error.message }); }
}
module.exports = { startGateway };
