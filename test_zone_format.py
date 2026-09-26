"""zone_format: every shipped zone of both clients reads and writes back byte for byte.

    py -3 test_zone_format.py
"""
import unittest

import steam_paths
import zone_format


def _clients():
    out = []
    root = steam_paths.find_assets(steam_paths.KOTK_DEPOT)
    if root:
        from asset_studio.packs1 import Packs1
        out.append(('kotk1087', Packs1(root)))
    root = steam_paths.find_assets()
    if root:
        from asset_studio.packs import Packs
        out.append(('steam1315', Packs(root)))
    return out


ZONES = ('Z1', 'Z2', 'PracticeZone', 'LoginZone')


class RoundTrip(unittest.TestCase):
    def test_shipped_zones(self):
        seen = 0
        for client, packs in _clients():
            for name in ZONES:
                if not packs.find(name + '.zone'):
                    continue
                with self.subTest(client=client, zone=name):
                    data = packs.read(name + '.zone')
                    self.assertEqual(zone_format.write(zone_format.read(data)), data)
                    seen += 1
        if not seen:
            self.skipTest('no game install found')

    def test_new_instance_and_decal(self):
        zone = {'version': 7, 'unknown': 7, 'grid': dict(zip(zone_format.GRID, (128, 64.0, 0.03125, 65, 8, -8, -8, 16, 16))),
                'objects': [{'actor': 'Common_Props_Campfire.adr', 'render_distance': 400.0, 'v7': 0, 'count': 1,
                             'instances': [zone_format.instance((10, 20, 30), (1.5, 0, 0))]}],
                'decals': [{'unknown': 0, 'position': [1, 2, 3, 1], 'rotation': [0, 1, 0, 0], 'id': 5, 'v7': 0,
                            'name': 'Scorch_Explosion_Burn', 'normal': [0, 1, 0, 0]}]}
        again = zone_format.read(zone_format.write(zone))
        self.assertEqual(again['objects'][0]['instances'][0][0], [10.0, 20.0, 30.0, 1.0])
        self.assertEqual(again['decals'][0]['name'], 'Scorch_Explosion_Burn')
        self.assertEqual(zone_format.write(again), zone_format.write(zone))


if __name__ == '__main__':
    unittest.main()
