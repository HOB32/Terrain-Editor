const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { startGateway } = require('./local-gateway.cjs');
function request(port, method, path, headers = {}) {
  return new Promise((resolve,reject) => {
    const req = http.request({ host:'127.0.0.1', port, method, path, headers }, res => {
      let body = ''; res.on('data', b => body += b); res.on('end', () => resolve({status:res.statusCode,body}));
    }); req.on('error',reject); req.end();
  });
}
test('local XML session and request boundaries', async () => {
  const logs = [];
  const gateway = await startGateway({port:0, log:line => logs.push(line)});
  try {
    const port = gateway.server.address().port;
    const response = await request(port, 'POST', '/rest/auth/session/create');
    assert.equal(response.status,200);
    assert.match(response.body, /<sessionid>[A-Za-z0-9_-]{43}<\/sessionid>/);
    assert.match(response.body, /<status>SUCCESS<\/status>/);
    assert.equal((await request(port,'GET','/rest/auth/session/create')).status,404);
    assert.equal((await request(port,'POST','/rest/auth/session/create',{Origin:'https://example.com'})).status,403);
    assert.equal((await request(port,'POST','/rest/auth/session/create',{Host:'example.com'})).status,403);
    assert.equal((await request(port,'GET','/unknown')).status,404);
    assert.equal((await request(port,'POST','/h1z1xx/live/send-event')).status,204);
    assert.equal(JSON.parse((await request(port,'GET','/health')).body).gameplayReady,false);
    assert.ok(!logs.join('').includes(gateway.ticket));
  } finally { await new Promise(resolve => gateway.server.close(resolve)); }
});
