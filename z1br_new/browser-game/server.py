"""Read-only localhost bridge for the browser gameplay prototype.

Uses this DevHub checkout's native readers. No game files are uploaded.
"""
from pathlib import Path
import argparse, json, mimetypes, secrets, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT/'portable/studio'), str(ROOT/'server'), str(ROOT/'Resources/runtime/Lib/site-packages')]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8875)
    parser.add_argument('--assets', type=Path, default=Path('C:/Program Files (x86)/Steam/steamapps/common/H1Z1/Resources/Assets'))
    parser.add_argument('--client', type=Path, default=ROOT/'out/local-client-release/Z1BR-Portable')
    parser.add_argument('--project', default='e4229deb952b42e09220bbfff8be3b33')
    args = parser.parse_args()
    from terrain_pipeline.workspace import Workspace
    from terrain_pipeline.native_packs import Packs
    from studio_assets import Blobs
    class Assets:
        def __init__(self): self.packs=Packs(args.assets); self.root=args.client
        def __getattr__(self, key): return getattr(self.packs,key)
    blobs=Blobs(); home=args.client/'z1br/studio/state/terrain'
    workspace=Workspace(home,Assets(),blobs)
    from native_collision import CollisionLibrary
    collision=CollisionLibrary(workspace.assets)
    status={'phase':'loading','message':'Reading native map and building placements…'}
    token=secrets.token_urlsafe(32)
    def load():
        try:
            if args.project and (home/'projects'/args.project/'project.json').is_file():
                workspace.load(args.project)
                spawns=[{'name':name,'position':p[:3]} for name,p in zip(['Christmas estate','Police and shops'],workspace.mode.get('spawns',[]))]
            else:
                workspace.open('Z2');spawns=[]
            status.update(phase='ready',message='Native world ready',state={k:v for k,v in workspace.snapshot().items() if k in ('zone','worldGeneration','revision','terrainRevision','projectName')},spawns=spawns or [{'name':'PV North','position':[1012,4,1216]}])
        except Exception as error: status.update(phase='error',message=str(error))
    threading.Thread(target=load,daemon=True).start()
    shared={'world-stream.js','world-ground.js','world-materials.js','world-weather-preview.js'}
    class Handler(BaseHTTPRequestHandler):
        def reply(self,data,mime='application/json',code=200):
            self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
        def do_GET(self):
            try:
                url=urlsplit(self.path);query=parse_qs(url.query)
                if url.path=='/':return self.reply((HERE/'web/index.html').read_text(encoding='utf-8').replace('__TOKEN__',token).encode(),'text/html; charset=utf-8')
                if url.path=='/status':return self.reply(json.dumps(status).encode())
                if url.path in ('/menu-art/title.png','/menu-art/loading.png'):
                    name={'/menu-art/title.png':'title_load_background__342d8793.png','/menu-art/loading.png':'load_rotator_01__48e19af1.png'}[url.path]
                    target=ROOT/'out/menu-art-extracted/png/loading-screens'/name
                    if target.is_file():return self.reply(target.read_bytes(),'image/png')
                    return self.reply(b'Native menu art has not been extracted on this computer.','text/plain',404)
                if url.path=='/terrain-world-texture':
                    if query.get('world',[''])[0]!=workspace.world.token:raise ValueError('World changed')
                    return self.reply(workspace.world.texture(query['name'][0]),'image/png')
                if url.path.startswith(('/blob/','/terrain-blob/')):
                    data,mime=blobs.values[url.path.rsplit('/',1)[1]];return self.reply(data,mime)
                relative=url.path.lstrip('/')
                bases=[HERE/'web']
                if relative in shared:bases.append(ROOT/'portable/studio/web')
                if relative.startswith('vendor/'):
                    bases += [ROOT/'portable/studio/web',args.client/'z1br/studio/web']
                for base in bases:
                    target=(base/relative).resolve()
                    if target.is_relative_to(base.resolve()) and target.is_file() and target.suffix in ('.js','.mjs','.css','.png','.svg'):
                        return self.reply(target.read_bytes(),mimetypes.guess_type(str(target))[0] or 'application/javascript')
                self.reply(b'Not found','text/plain',404)
            except Exception as error:self.reply(json.dumps({'error':str(error)}).encode(),code=400)
        def do_POST(self):
            try:
                if self.path!='/api' or self.headers.get('X-Browser-Token')!=token:raise ValueError('Invalid local session')
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=65536:raise ValueError('Invalid request length')
                data=json.loads(self.rfile.read(size));action=data.get('action')
                if action not in ('terrain-world-info','terrain-world-model','terrain-world-chunk'):raise ValueError('This play server is read-only')
                if status['phase']!='ready':raise ValueError(status['message'])
                body=data.get('body',{});result=workspace.world_read(action,body)
                if action=='terrain-world-model':result={**result,'physics':collision.model(body['actor'])}
                self.reply(json.dumps(result).encode())
            except Exception as error:self.reply(json.dumps({'error':str(error)}).encode(),code=400)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    print(f'ROTK Browser Lab: http://127.0.0.1:{args.port}/',flush=True)
    server.serve_forever()

if __name__=='__main__':main()
