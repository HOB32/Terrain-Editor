"""The Moderator Menu's catalogue (modmenu-catalog1315.json), read from the Steam client's own tables.

    py -3 z1br_new/server/build-modmenu-catalog.py

vehicles   Vehicles.txt ids with their locale names and the drivable model each uses (Models.txt)
npcs       animals and zombies from Models.txt (model id + file)
models     every Models.txt row that is a world prop or structure (searchable spawn list)
effects    stock composite effects worth firing from the menu (ActorCompositeEffectDefinitions.xml)
weather    the weather templates the server can send (data/2016 weather.json names)
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import steam_paths                                     # noqa: E402
from asset_studio.packs import Packs                   # noqa: E402
from asset_studio.localization import Labels           # noqa: E402

# the drivable model of each vehicle id (Models.txt; *_proxy / _Destroyed / _Static are not the car)
VEHICLE_MODELS = {1: 'Common_OffRoader.adr', 2: 'Common_PickupTruck.adr', 3: 'Common_Vehicle_PoliceCar01.adr',
                  4: 'Vehicle_Sedan01.adr', 5: 'Vehicle_Common_ATV01.adr', 13: 'Common_Parachute01.adr'}
NPC_PATTERNS = [('Deer', r'^Deer001\.adr$|^Deer_Buck\.adr$'), ('Wolf', r'^Wolf001\.adr$'), ('Bear', r'^Bear_Brown\.adr$'),
                ('Rabbit', r'^Rabbit_Tan\.adr$'), ('Zombie', r'^Zombie(Male|Female)\d+\.adr$|^ZombieMale_Bob_(Tshirt|Shredded)\.adr$')]
EFFECTS = ['PFX_Seasonal_Fireworks_TripleBurst', 'PFX_Seasonal_Halloween_Bats_ExplosionSkeleton',
           'PFX_Seasonal_Holiday_Snow_Explosion', 'PFX_Seasonal_SnowPile', 'EFX_Fire_Campfire', 'EFX_SmokePlume_01',
           'PFX_RallyPoint_Smoke_Orange', 'PFX_RallyPoint_Smoke_Green', 'PFX_RallyPoint_Smoke_Purple',
           'PFX_RallyPoint_Smoke_Yellow', 'PFX_LootBag_Pumpkin_Spawn_01', 'PFX_Reward_Helmet_PumpkinMask_Fire_Green',
           'PFX_Skirmish_GoldenGun_Impact_KillFireworks', 'EFX_Ash_Area']


def table(packs, name):
    text = packs.read(name).decode('latin-1').replace('\r', '')
    lines = [l for l in text.split('\n') if l.strip()]
    head = lines[0].lstrip('#*').split('^')
    return [dict(zip(head, l.split('^'))) for l in lines[1:] if not l.startswith('#')]


def main():
    packs = Packs(steam_paths.find_assets())
    labels = Labels(steam_paths.find_assets())
    models = table(packs, 'Models.txt')
    by_file = {m['MODEL_FILE_NAME'].lower(): int(m['ID']) for m in models if m.get('ID', '').isdigit()}
    vehicles = []
    for v in table(packs, 'Vehicles.txt'):
        vid = int(v['ID'])
        model = VEHICLE_MODELS.get(vid)
        vehicles.append({'id': vid, 'name': labels.get(v.get('NAME_ID')) or f'Vehicle {vid}',
                         'type': int(v.get('VEHICLE_TYPE') or 0), 'control': int(v.get('VEHICLE_CONTROL_TYPE') or 0),
                         'model': by_file.get(model.lower()) if model else None, 'modelFile': model})
    npcs = []
    for kind, pattern in NPC_PATTERNS:
        for m in models:
            if re.search(pattern, m['MODEL_FILE_NAME'], re.I):
                npcs.append({'kind': kind, 'model': int(m['ID']), 'file': m['MODEL_FILE_NAME']})
    props = [{'model': int(m['ID']), 'file': m['MODEL_FILE_NAME']} for m in models
             if m.get('ID', '').isdigit() and re.search(r'props|structures|vehicle|crate|flora|tree|rock', m['MODEL_FILE_NAME'], re.I)
             and not re.search(r'destroyed_|_proxy|itemspawner|npcspawner|_collision|survivor', m['MODEL_FILE_NAME'], re.I)]
    composites = packs.read('ActorCompositeEffectDefinitions.xml').decode('utf-8', 'replace')
    effects = []
    for name in EFFECTS:
        m = re.search(r'<EffectDefinition name="' + re.escape(name) + r'" id="(\d+)"', composites)
        if m:
            effects.append({'name': name, 'id': int(m.group(1))})
    # the same h1emu weather.json the server's skyTemplate() reads (template names only)
    f = HERE.parents[1] / 'launcher' / 'server' / 'node_modules' / 'h1z1-server' / 'data' / '2016' / 'dataSources' / 'weather.json'
    weather = sorted(json.loads(f.read_text(encoding='utf-8'))) if f.is_file() else []
    out = {'vehicles': vehicles, 'npcs': npcs, 'props': props, 'effects': effects, 'weather': weather}
    (HERE / 'modmenu-catalog1315.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
    print(json.dumps({k: len(v) for k, v in out.items()}))


if __name__ == '__main__':
    main()
