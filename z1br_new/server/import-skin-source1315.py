"""Import a Dev Hub *skin source* package into the permanent custom-skin library.

`custom-skins1315.import_build` reads a devhub BUILD, which ships whole renumbered tables. A skin
SOURCE package is a different thing: originals, metadata and a `skin-project.json` describing one
skin against a stock actor. This turns one of those into a library entry.

It is deliberately limited to the straightforward case, which is the one that already works in
game: a stock actor with an animated material effect over it, and no forked model. The README of
the package states the split - "Base paint uses native appearance groups; animation uses a
material effect" - and this only does the second half.

    python import-skin-source1315.py "<package folder>" --key Skin_Custom_Something

`meshSize` is overridden to 0.0015. The package README is explicit that it is a surface offset in
metres, and the source ships 0.0, which puts the overlay exactly on the surface and lets it fight
with the geometry.
"""
import argparse
import json
from pathlib import Path
import re
import runpy
import shutil
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).parent
# The package's own value is 0.0, which z-fights; the local Magnum test settled on this.
SURFACE_OFFSET = '0.001500'


def load(package):
    package = Path(package)
    project = json.loads((package / 'metadata' / 'skin-project.json').read_text())
    effects = ET.parse(package / 'metadata' / 'source-effect.xml').getroot()
    if not len(effects):
        raise SystemExit('The package has no material effect to import')
    return package, project, effects


def build_effect(effects, project, name):
    """The package's effect, with the project's authored parameters applied over it."""
    effect = effects[0]
    effect.set('name', name)
    for parameter, value in project.get('params', {}).items():
        found = next((p for p in effect if p.get('name') == parameter), None)
        if found is None:
            raise SystemExit(f'The effect has no parameter {parameter!r}')
        found.set('value', value)
    offset = next((p for p in effect if p.get('name') == 'meshSize'), None)
    if offset is not None:
        offset.set('value', SURFACE_OFFSET)
    return effect


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('package')
    parser.add_argument('--key', required=True, help='library key, e.g. Skin_Custom_NomadNoFace')
    parser.add_argument('--rarity', type=int, default=8)
    parser.add_argument('--description', default=None)
    arguments = parser.parse_args()
    if not re.fullmatch(r'Skin_Custom_[A-Za-z0-9_]{3,60}', arguments.key):
        raise SystemExit('Key must look like Skin_Custom_Name')

    package, project, effects = load(arguments.package)
    library = runpy.run_path(str(HERE / 'custom-skins1315.py'))
    registry = library['load_registry']()
    ids = library['allocate'](registry, arguments.key, 1)
    library['save_registry'](registry)

    effect = build_effect(effects, project, arguments.key)
    source_id = int(effect.get('id'))

    # The icon: the package ships the stock one for this actor, which is the right picture.
    icons = {}
    icon_source = next((p for p in (package / 'originals').glob('Icon_*.dds')), None)
    if icon_source is None:
        raise SystemExit('The package has no inventory icon')
    icon_name = f'Icon_Custom_{arguments.key}_0.dds'
    icons[icon_name] = icon_source.read_bytes()

    entry = {
        'name': project['name'],
        'actor': project['actor'].lower(),
        'base_item_id': int(project['base_item']),
        'item_id': ids['reward'],
        'item_class': 25000,          # head slot, same class as the stock NoFace item
        'image_set_id': ids['imageSet'],
        'icon_files': [icon_name],
        'material_effect_id': source_id,
        'material_effect_name': arguments.key,
        # No pattern tint: this skin's whole look is the animated overlay, exactly as the source
        # package describes it. Region colours would fight the effect for the same surface.
        'region_effects': [],
        'region_colors': [],
        'appearance': {'method': 'native-effect', 'requires_server_mapping': True},
        'effect_notes': f"imported from {project.get('template_effect')}",
        'in_game_validated': False,
        'source_catalogue_id': None,
        'source_package': str(package),
    }
    images = [{'ID': str(ids['imageBase']), 'FILE_NAME': icon_name, 'CONTENT_ID': '0', '': ''}]
    image_set = {'ID': str(ids['imageSet']), 'DESCRIPTION': 'Custom.' + arguments.key, '': ''}
    mappings = [{'IMAGE_SET_ID': str(ids['imageSet']), '*IMAGE_TYPE': '4',
                 'IMAGE_ID': str(ids['imageBase']), '': ''}]
    library['_store'](arguments.key, entry, images, image_set, mappings, [effect], icons,
                      {'root': str(package), 'kind': 'skin-source'})

    registry = library['load_registry']()
    display = {'name': project['name'], 'rarity': arguments.rarity}
    if arguments.description:
        display['description'] = arguments.description
    registry['skins'][arguments.key]['display'] = display
    library['save_registry'](registry)
    print(json.dumps({'key': arguments.key, 'ids': ids, 'effect': source_id,
                      'actor': entry['actor'], 'baseItem': entry['base_item_id']}, indent=1))


if __name__ == '__main__':
    main()
