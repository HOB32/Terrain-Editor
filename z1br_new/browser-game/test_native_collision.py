import struct,unittest
from native_collision import decode_convex,CollisionLibrary

def tetra():
    raw=bytearray(56);raw[:8]=b'NXS\x01CVXM';struct.pack_into('<I',raw,8,13);struct.pack_into('<4I',raw,40,4,6,4,12)
    raw.extend(struct.pack('<12f',0,0,0,1,0,0,0,1,0,0,0,1));raw.extend(b'\0\0')
    for i in range(4):raw.extend(struct.pack('<4fHBB',0,1,0,0,i*3,3,0))
    raw.extend(bytes([0,2,1,0,1,3,0,3,2,1,2,3]));raw.extend(bytes(6*2+4*3+100))
    return b'CDTA'+struct.pack('<3I',4,4119585228,1)+struct.pack('<5I',8,0,0,0,len(raw))+raw

class CollisionTests(unittest.TestCase):
    def test_convex_vertices_and_faces(self):
        result=decode_convex(tetra());self.assertEqual(len(result['positions']),12);self.assertEqual(len(result['indices']),12);self.assertEqual(result['kind'],'native-convex')
    def test_truncation_rejected(self):
        with self.assertRaises(ValueError):decode_convex(tetra()[:-1])
    def test_unhandled_shape_rejected_instead_of_partial_collision(self):
        data=bytearray(tetra());struct.pack_into('<I',data,16,6)
        with self.assertRaises(ValueError):decode_convex(data)
    def test_polygon_index_rejected(self):
        data=bytearray(tetra());data[36+186]=255
        with self.assertRaises(ValueError):decode_convex(data)
    def test_unsupported_models_report_fallback(self):
        class Assets:
            def read(self,name):return b'<ActorRuntime><CollisionData fileName="x.cdt"/></ActorRuntime>' if name.endswith('.adr') else b'unsupported'
        self.assertEqual(CollisionLibrary(Assets()).model('test.adr')['kind'],'render-fallback')

if __name__=='__main__':unittest.main()
