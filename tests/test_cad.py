"""End-to-end STEP/GLB round trips and negative cases for both templates."""

from hashlib import sha256
from importlib.util import find_spec
import json
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

from frametrace import cad


class Parameters(unittest.TestCase):
    def test_examples(self):
        root = Path(__file__).resolve().parents[1] / 'examples' / 'industrial'
        for kind in ['flange','panel']:
            source = (root / (kind+'.svg')).read_bytes()
            self.assertTrue(ElementTree.fromstring(source).tag.endswith('svg'))
            self.assertEqual(cad.read_drawing(source), cad.defaults(kind))
            self.assertEqual(json.loads((root/(kind+'.json')).read_text()), cad.defaults(kind))
        p = dict(cad.defaults('panel'),width=1892.123)
        self.assertIn('>1892.123<',cad.drawing(p))
        self.assertEqual(p,cad.read_drawing(cad.drawing(p)))

    def test_strict_json(self):
        source = json.dumps(cad.defaults())
        self.assertEqual(cad.loads_params(source.encode()),cad.defaults())
        for bad in ['{"unit":"cm",'+source[1:],
                    source.replace('140','140.0000000000000000000000001'),
                    source.replace('140','1e9999'),b'\xff','[]','']:
            with self.assertRaises(ValueError):
                cad.loads_params(bad)

    def test_edits(self):
        svg = cad.drawing(cad.defaults())
        for bad in [svg.replace('>Ø 140<','>Ø 141<'),
                    svg.replace('</svg>','<script>1</script></svg>'),
                    svg.replace('"hole_count":8','"hole_count":6'),b'\xff',None,'']:
            with self.assertRaises(ValueError):
                cad.read_drawing(bad)

    def test_reject_missing_or_ambiguous(self):
        for kind in ['flange','panel']:
            for key in cad.defaults(kind):
                p = cad.defaults(kind)
                del p[key]
                with self.assertRaises(ValueError):
                    cad.validate(p)
        for patch in [dict(unit='in'),dict(thickness='8'),dict(thickness=0),
                      dict(hole_diameter=math.nan),dict(thickness=True),
                      dict(thickness=5000.1),dict(bore_diameter=13.1111),
                      dict(hole_count=8.0),dict(hole_count=2),dict(kind=[]),dict(extra=3)]:
            with self.assertRaises(ValueError):
                cad.validate(dict(cad.defaults(),**patch))

    def test_block_collisions(self):
        for kw in [dict(pitch_diameter=134),dict(pitch_diameter=68),dict(hole_count=48)]:
            with self.assertRaises(ValueError):
                cad.validate(dict(cad.defaults(),**kw))
        for kw in [dict(edge_y=3),dict(edge_x=79),dict(opening_diameter=100),
                   dict(edge_x=70,edge_y=40)]:
            with self.assertRaises(ValueError):
                cad.validate(dict(cad.defaults('panel'),**kw))


@unittest.skipUnless(find_spec('OCP'), 'Requires cadquery-ocp-novtk')
class Geometry(unittest.TestCase):
    def check_mesh(self,raw,report):
        signature,ver,total,jlen,tag = struct.unpack_from('<4sIII4s',raw)
        self.assertEqual((signature,ver,total,tag),(b'glTF',2,len(raw),b'JSON'))
        doc = json.loads(raw[20:20+jlen])
        data = raw[28+jlen:]
        self.assertEqual(struct.unpack_from('<I4s',raw,20+jlen),(len(data),b'BIN\0'))
        def read(index):
            obj = doc['accessors'][index]
            view = doc['bufferViews'][obj['bufferView']]
            start = view['byteOffset']
            rows = list(struct.iter_unpack('<fff' if obj['type']=='VEC3' else '<I',
                                          data[start:start+view['byteLength']]))
            self.assertEqual(len(rows),obj['count'])
            return rows
        points = read(0)
        normals = read(1)
        self.assertEqual(len(points),report['mesh']['vertices'])
        for i,axis in enumerate(zip(*points)):
            # Tessellation need not put a vertex exactly on an extremum.
            self.assertAlmostEqual((max(axis)-min(axis))*1000,
                                   report['dimensions_mm'][i],delta=.05)
        triangles = 0
        for part in doc['meshes'][0]['primitives']:
            indices = [x[0] for x in read(part['indices'])]
            for k in range(0,len(indices),3):
                a,b,c = indices[k:k+3]
                u = [x-y for x,y in zip(points[b],points[a])]
                v = [x-y for x,y in zip(points[c],points[a])]
                cross = [u[i-2]*v[i-1]-u[i-1]*v[i-2] for i in range(3)]
                self.assertGreater(sum(x*y for x,y in zip(cross,normals[a])),0)
                triangles += 1
        self.assertEqual(triangles,report['mesh']['triangles'])

    def test_build(self):
        for kind in ['flange','panel']:
            with self.subTest(kind=kind), TemporaryDirectory() as tmp:
                p = cad.defaults(kind)
                dest = Path(tmp)/kind
                result = cad.build(p,dest)
                self.assertEqual(result,json.loads((dest/'inspection.json').read_text()))
                self.assertTrue(result['passed'])
                self.assertFalse(result['manufacturing_approved'])
                self.assertEqual(result['solid_count'],1)
                self.assertEqual(result['hole_count'],p.get('hole_count',4))
                self.assertLess(result['relative_volume_error'],1e-8)
                self.assertLess(result['max_error_mm'],1e-5)
                for name,digest in result['sha256'].items():
                    self.assertEqual(sha256((dest/name).read_bytes()).hexdigest(),digest)
                self.check_mesh((dest/'model.glb').read_bytes(),result)
                with self.assertRaises(ValueError):
                    cad.build(p,dest)
                self.assertEqual(p,cad.read_drawing((dest/'drawing.svg').read_bytes()))

    def test_reject_other_revision(self):
        with TemporaryDirectory() as tmp:
            p = dict(cad.defaults(),hole_count=5,thickness=6.821)
            cad.build(p,tmp)
            step = Path(tmp)/'model.step'
            for patch in [dict(hole_count=4),dict(pitch_diameter=106),dict(thickness=6.82)]:
                self.assertFalse(cad.inspect_step(dict(p,**patch),step)['passed'])
            moved = cad.inspect_step(dict(p,pitch_diameter=106),step)
            self.assertLess(moved['relative_volume_error'],1e-8)
            self.assertAlmostEqual(moved['max_error_mm'],1)


if __name__=='__main__':
    unittest.main()
