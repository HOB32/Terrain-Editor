// Shared packet plumbing for the world gateway.
//
// Several runtimes listen to the same `appdata` event. Each used to run the native gateway parser
// and JSON.parse on its own, so one client packet was decoded six times. `parse` decodes a buffer
// once and hands the same result to every listener.
//
// `limiter` is a per-client token bucket. Replies that cost real work or real bytes (re-issuing
// equipment on a weapon switch, admin commands, item-use answers) spend a token; a client that
// hammers a key gets its latest request answered instead of queueing hundreds of identical
// replies behind the SOE reliable channel. Budgets are per connection, so one noisy client cannot
// starve the rest.
const decoded=new WeakMap();
const FAILED=Object.freeze({name:undefined});

function parse(protocol,data) {
  if(data===null||typeof data!=='object')return FAILED;
  let packet=decoded.get(data);
  if(packet===undefined) {
    try{packet=JSON.parse(protocol.parse(data));}catch{packet=FAILED;}
    if(packet&&packet.tunnel_data&&!Buffer.isBuffer(packet.tunnel_data))packet.tunnel_data=Buffer.from(packet.tunnel_data);
    decoded.set(data,packet||FAILED);
  }
  return packet||FAILED;
}

function limiter({perSecond,burst=perSecond,now=Date.now}) {
  if(!(perSecond>0)||!(burst>0))throw new Error('Invalid rate limit');
  const buckets=new WeakMap();
  const take=client=>{
    const time=now();
    let bucket=buckets.get(client);
    if(!bucket){bucket={tokens:burst,time,dropped:0};buckets.set(client,bucket);}
    bucket.tokens=Math.min(burst,bucket.tokens+(time-bucket.time)*perSecond/1000);bucket.time=time;
    if(bucket.tokens<1){bucket.dropped++;return false;}
    bucket.tokens-=1;return true;
  };
  // Number of requests refused since the last call; lets a runtime log one line, not thousands.
  take.dropped=client=>{const bucket=buckets.get(client);if(!bucket)return 0;const count=bucket.dropped;bucket.dropped=0;return count;};
  return take;
}
module.exports={parse,limiter};
