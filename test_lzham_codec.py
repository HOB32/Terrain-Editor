"""The LZHAM encoder, the fast decoder and the container, against the reference decoder.

The reference decoder (lzham.lzdecomp) is the yardstick: it decodes every shipped chunk
with the stream's adler32 and the container's size both agreeing. So:
  - anything the encoder writes must come back through it byte for byte;
  - the fast decoder must agree with it byte for byte on real game files;
  - a damaged stream must be refused by both, with LzhamDecompressError.
Game files come from the extracted KotK depot when it is on this PC.
"""
import glob
import os
import random
import unittest
from pathlib import Path

from lzham import (LzhamDecompressError, compress_stream, decompress_stream, decompress_stream_reference,
                   read_container, write_container, store_stream, ctg_textures)

DEPOT = Path(os.environ.get('Z1BR_EXTRACTED', r'C:\Users\Respr\h1z1-devhub-data\extracted\z1br-depot'))


def depot_files(pattern, picks=(0.5, 0.9)):
    files = sorted(glob.glob(str(DEPOT / pattern)), key=os.path.getsize)
    return [files[int(len(files) * q)] for q in picks] if files else []


class EncoderRoundTrips(unittest.TestCase):
    CASES = {
        'empty': b'',
        'one byte': b'A',
        'long zero run (huge lengths)': bytes(300_000),
        'text (rep matches)': b'The quick brown fox jumps over the lazy dog. ' * 400,
        'random (literals, no matches)': random.Random(1).randbytes(20_000),
        'period-4 pattern (overlapping copies)': b''.join(bytes([i & 255, 7, 7, 9]) for i in range(20_000)),
        'short repeats (len-2 matches, delta literals)': bytes(random.Random(2).choice(b'ab') for _ in range(30_000)),
    }

    def test_everything_it_writes_decodes_back(self):
        for name, data in self.CASES.items():
            with self.subTest(case=name):
                stream = compress_stream(data)
                self.assertEqual(stream[:2], b'\x5e\xd1', 'the game\'s zlib header (1 MiB window)')
                self.assertEqual(stream[2] >> 6, 0, 'slow updating, Huffman codes - the game\'s settings')
                self.assertEqual(decompress_stream_reference(stream), data)
                self.assertEqual(decompress_stream(stream), data)

    def test_it_compresses(self):
        text = self.CASES['text (rep matches)']
        self.assertLess(len(compress_stream(text)), len(text) // 50)
        noise = self.CASES['random (literals, no matches)']
        self.assertLess(len(compress_stream(noise)), len(noise) * 1.05, 'incompressible data barely grows')

    def test_stored_streams_decode_too(self):
        data = random.Random(3).randbytes(5000)
        self.assertEqual(decompress_stream_reference(store_stream(data)), data)


class DamagedStreams(unittest.TestCase):
    def test_a_flipped_bit_is_refused_by_both_decoders(self):
        stream = bytearray(compress_stream(b'hello world, hello terrain ' * 200))
        stream[len(stream) // 2] ^= 0x10
        for decode in (decompress_stream, decompress_stream_reference):
            with self.subTest(decoder=decode.__module__):
                with self.assertRaises(LzhamDecompressError):
                    decode(bytes(stream))

    def test_a_wrong_size_is_refused(self):
        stream = compress_stream(b'x' * 1000)
        with self.assertRaises(LzhamDecompressError):
            decompress_stream(stream, 999)


class Container(unittest.TestCase):
    def test_write_then_read(self):
        payload = b'\x01\x02\x03\x04' * 5000
        data = write_container('CNK0', 7, payload)
        c = read_container(data)
        self.assertEqual((c.magic, c.version, c.uncompressed), ('CNK0', 7, len(payload)))
        self.assertEqual(c.decode(), payload)

    def test_incompressible_payloads_fall_back_to_stored_blocks(self):
        payload = random.Random(4).randbytes(4000)
        c = read_container(write_container('CTG1', 1, payload))
        self.assertEqual(c.decode(), payload)
        self.assertLessEqual(c.compressed, len(payload) + 64)


@unittest.skipUnless(DEPOT.is_dir(), 'extracted KotK depot not on this PC')
class GameFiles(unittest.TestCase):
    def test_fast_decoder_matches_the_reference_on_real_chunks(self):
        for f in depot_files('cnk/Z2_*_3.cnk') + depot_files('ctg_pc/Z2_*_4.ctg_pc'):
            with self.subTest(file=Path(f).name):
                c = read_container(Path(f).read_bytes())
                self.assertEqual(decompress_stream(c.stream, c.uncompressed), decompress_stream_reference(c.stream))

    def test_real_payloads_recompress_and_decode_back(self):
        for f in depot_files('cnk/Z2_*_3.cnk', picks=(0.6,)):
            with self.subTest(file=Path(f).name):
                c = read_container(Path(f).read_bytes())
                payload = c.decode()
                again = read_container(write_container(c.magic, c.version, payload))
                self.assertEqual(again.decode(), payload)
                self.assertLess(again.compressed, len(payload) // 2)

    def test_baked_texture_files_hold_eight_dxt5_textures(self):
        for f in depot_files('ctg_pc/Z2_*_4.ctg_pc', picks=(0.9,)):
            textures = ctg_textures(read_container(Path(f).read_bytes()).decode())
            self.assertEqual(len(textures), 8)
            self.assertTrue(all(t[:4] == b'DDS ' and t[84:88] == b'DXT5' for t in textures))


class ReferenceLibrary(unittest.TestCase):
    """third_party/forgelight-chunk ships PlanetSide 2 chunks next to what the real LZHAM library
    (cnkdec) made of them: our decoder must give the same bytes (the reference keeps the 8-byte
    magic + version in front)."""

    def test_decoder_matches_the_real_lzham_library(self):
        base = Path(__file__).parent / 'third_party' / 'forgelight-chunk'
        pairs = [(f, base / 'decompressed' / f.name) for f in sorted((base / 'chunks').glob('*.cnk1'))]
        pairs = [(f, r) for f, r in pairs if r.is_file()]
        if not pairs:
            self.skipTest('third_party/forgelight-chunk not present')
        for f, ref in pairs:
            with self.subTest(file=f.name):
                self.assertEqual(read_container(f.read_bytes()).decode(), ref.read_bytes()[8:])


if __name__ == '__main__':
    unittest.main()
