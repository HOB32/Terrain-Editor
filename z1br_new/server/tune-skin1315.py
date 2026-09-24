"""Retint the custom skins and reinstall, in one command.

Colour is a judgement call and every attempt costs a client restart, so this exists to make the
loop short enough to iterate without waiting on anyone.

    python tune-skin1315.py #FFA818            set the hue and rebuild
    python tune-skin1315.py #FFA818 --shape 0.5 0.75 1.0    also set shadow/midtone/highlight
    python tune-skin1315.py --flat #FFA818     one flat colour, no gradient (the diagnostic)
    python tune-skin1315.py --show             print what is installed now
    python tune-skin1315.py --reset            back to the built-in gold

What the numbers do, learned the hard way and written up in PROTOCOL-NOTES:

  * The tint REPLACES the diffuse texture's light and dark, so a flat colour renders the right
    colour with the carving washed out. The gradient is what puts the definition back.
  * The mask reads heavily toward the shadow stop, so a low shadow drags the whole helmet dark -
    0.30 was already muddy and 0.09 rendered black. Keep it at 0.35 or above.
  * Saturation matters more than the nominal hue. Dimming a desaturated gold gives khaki; the
    stock pumpkin's orange is fully saturated, which is why its dark end stays a rich brown.

Close the game before running this: the installer refuses to write under a running client.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
STATE = HERE / 'state' / 'skin-diagnostic.json'
CLIENT = HERE / '..' / '..' / 'work' / 'z1br-client'
ASSETS = r'E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets'
REFERENCE = r'C:\Users\Scott\Projects\local-test-h1z1\data\2016\dataSources\ServerItemDefinitions.json'
SKINS = r'C:\Users\Scott\Projects\h1z1_devhub\build\skins'


def parse_colour(text):
    match = re.fullmatch(r'#?([0-9a-fA-F]{6})', text.strip())
    if not match:
        raise SystemExit(f'Not a colour: {text!r} (expected something like #FFA818)')
    value = match.group(1)
    return [int(value[n * 2:n * 2 + 2], 16) / 255 for n in range(3)]


def installed():
    """The ramp currently in the client, read back rather than assumed."""
    out = subprocess.run(['node', '-e', r'''
const fs=require('node:fs'),path=require('node:path');
const {appearanceFile}=require('./verify-appearance1315.cjs');
const raw=fs.readFileSync(appearanceFile(path.resolve('../../work/z1br-client')));
let at=0;const u32=()=>{const v=raw.readUInt32LE(at);at+=4;return v;};
const str=()=>{const n=raw.readUInt32LE(at);at+=4;const s=raw.subarray(at,at+n).toString('utf8');at+=n;return s;};
const n=u32();at+=n*28;const items=u32();for(let i=0;i<items;i++){u32();const k=u32();at+=k*4;}
const groups=new Map(),gc=u32();
for(let i=0;i<gc;i++){const id=u32(),pc=u32(),ps={};
  for(let p=0;p<pc;p++){u32();const sem=str();const f=[0,4,8,12].map(o=>raw.readFloatLE(at+o));at+=16;u32();at+=1;str();u32();ps[sem]=f;}
  groups.set(id,ps);}
const rows=[];
for(const [id,label] of [[40002,'Golden Pumpkin'],[40007,'Golden Pumpkin v2'],[40006,'Golden Ape']]){
  const g=groups.get(id); if(!g)continue;
  rows.push(label.padEnd(20)+['Shadow','Midtone','Highlight']
    .map(l=>g['BaseTint'+l+'A'].slice(0,3).map(v=>v.toFixed(2)).join('/')).join('   '));
}
console.log(rows.join('\n'));
'''], cwd=HERE, capture_output=True, text=True)
    return out.stdout.strip() or out.stderr.strip()


def rebuild():
    stage = subprocess.run([sys.executable, 'patch-preview-assets.py',
                            '--client', str(CLIENT), '--assets', ASSETS,
                            '--reference', REFERENCE, '--wardrobe',
                            '--custom-skins', SKINS, '--stage'],
                           cwd=HERE, capture_output=True, text=True)
    if stage.returncode != 0:
        raise SystemExit('Build failed:\n' + (stage.stderr or stage.stdout)[-800:])
    apply = subprocess.run(['node', 'apply-preview-update.cjs', str(CLIENT)],
                           cwd=HERE, capture_output=True, text=True)
    message = (apply.stdout + apply.stderr).strip()
    if '"applied":true' not in message:
        raise SystemExit('Staged, but not installed - close the game and start the server, or '
                         'run this again.\n' + message)
    print('installed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('colour', nargs='?', help='hex colour, e.g. #FFA818')
    parser.add_argument('--shape', nargs=3, type=float, metavar=('SHADOW', 'MID', 'HIGH'),
                        help='ramp stops as fractions of the hue (default 0.38 0.70 1.0)')
    parser.add_argument('--flat', action='store_true', help='one colour, no gradient')
    parser.add_argument('--reset', action='store_true', help='back to the built-in gold')
    parser.add_argument('--show', action='store_true', help='print the installed ramp and stop')
    args = parser.parse_args()

    if args.show:
        print(installed())
        return
    if args.reset:
        STATE.unlink(missing_ok=True)
        print('reset to the built-in gold.')
    elif args.colour:
        saved = {'hue': parse_colour(args.colour), 'flat': bool(args.flat)}
        if args.shape:
            if not all(0 <= value <= 1 for value in args.shape):
                raise SystemExit('Ramp stops must be between 0 and 1')
            saved['shape'] = dict(zip(('Shadow', 'Midtone', 'Highlight'), args.shape))
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(saved, indent=1) + '\n')
        print('hue', [round(c, 3) for c in saved['hue']],
              'flat' if saved['flat'] else 'shape ' + str(saved.get('shape', 'default')))
    else:
        parser.print_help()
        return
    rebuild()
    print(installed())


if __name__ == '__main__':
    main()
