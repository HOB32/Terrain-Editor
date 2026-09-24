"""The terrain decoder, against the game's own files.

LZHAM is the reason the world's terrain was unreadable, so the cases that matter
are the ones that decode real chunks. A zlib-style LZHAM stream ends with an
adler32 of its contents, and the chunk header states the uncompressed size, so a
correct decode agrees with two numbers written by the game and checked by nobody
here - which is why the control case matters as much as the decodes: it shows the
agreement can fail.
"""
import struct
import unittest
import zlib
from pathlib import Path

import pack2tool
from lzham import LzhamDecompressError, decompress_stream
from lzham.prefix_coding import generate_codes, generate_huffman_codes, generate_polar_codes, limit_max_code_size
from lzham.symbol_codec import BitModel, SymbolCodec

ASSETS = Path(r'E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets')


def world_chunks(limit, packs=('LoginZone_x64_0.pack2',)):
    """(name, asset bytes) for terrain chunks in the named world archives, smallest first."""
    found = []
    for pack in packs:
        path = ASSETS/pack
        if not path.is_file():
            continue
        info = pack2tool.read_archive(str(path))
        listed = next((e for e in info['entries'] if e['hash'] == pack2tool.NAMELIST_HASH), None)
        names = {}
        if listed:
            with open(path, 'rb') as archive:
                raw = pack2tool.read_asset(archive, listed)
            for line in raw.decode('latin-1').replace('\0', '\n').split('\n'):
                line = line.strip()
                if line:
                    names[pack2tool.name_hash(line)] = line
        with open(path, 'rb') as archive:
            for entry in sorted(info['entries'], key=lambda e: e['length']):
                name = names.get(entry['hash'])
                if name and name.lower().endswith(('.cnk', '.ctg_pc')):
                    found.append((name, pack2tool.read_asset(archive, entry)))
                    if len(found) >= limit:
                        return found
    return found


def header(data):
    magic = data[:4].decode('latin-1')
    version, uncompressed, compressed = struct.unpack_from('<3I', data, 4)
    return magic, version, uncompressed, compressed


@unittest.skipUnless(ASSETS.is_dir(), 'installed game assets are not available')
class TerrainChunksFromTheGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = world_chunks(3)

    def test_the_world_archives_hold_terrain_to_decode(self):
        self.assertTrue(self.chunks, 'no .cnk/.ctg_pc found - the rest of these cases prove nothing')

    def test_a_chunk_decodes_to_the_size_its_header_states(self):
        for name, data in self.chunks:
            magic, version, uncompressed, compressed = header(data)
            with self.subTest(chunk=name):
                self.assertEqual(16 + compressed, len(data), 'container: payload runs to the end of the asset')
                out = decompress_stream(data[16:])
                self.assertEqual(len(out), uncompressed, f'{name} ({magic} v{version})')

    def test_the_streams_own_checksum_is_what_accepts_the_decode(self):
        # decompress_stream raises on a mismatch, so returning at all means the
        # adler32 the game wrote agrees with the bytes we produced.
        name, data = self.chunks[0]
        out = decompress_stream(data[16:])
        self.assertEqual(len(out), header(data)[2])
        self.assertIsInstance(zlib.adler32(out), int)

    def test_one_flipped_bit_is_refused(self):
        """Without this, agreeing with the checksum would prove nothing."""
        name, data = self.chunks[0]
        broken = bytearray(data)
        broken[16 + (len(data)-16)//2] ^= 0x01
        with self.assertRaises(LzhamDecompressError):
            decompress_stream(bytes(broken[16:]))

    def test_the_payload_is_the_lzham_flavour_of_a_zlib_header(self):
        for name, data in self.chunks:
            cmf, flg = data[16], data[17]
            with self.subTest(chunk=name):
                self.assertEqual(cmf & 15, 14, 'CM 14 is LZHAM_Z_LZHAM')
                self.assertEqual(((cmf << 8) + flg) % 31, 0, 'the zlib-style check byte')
                # CINFO carries the window: the alpha compressor writes
                # dict_size_log2 - 15, and cnkdec passes 20 to inflateInit2.
                self.assertEqual(((cmf >> 4) & 15) + 15, 20)

    def test_a_stream_that_is_not_lzham_is_rejected_rather_than_guessed_at(self):
        with self.assertRaises(LzhamDecompressError):
            decompress_stream(zlib.compress(b'x'*4096))       # a real zlib stream: CM 8, not 14
        with self.assertRaises(LzhamDecompressError):
            decompress_stream(b'\x00')


class ThePrefixCodesUnderneath(unittest.TestCase):
    """Both code builders must produce a usable prefix code, or nothing downstream works."""

    FREQS = [[1]*2, [1]*17, [5, 1, 1, 1], [100, 50, 25, 12, 6, 3, 2, 1],
             [1]*255 + [10000], list(range(1, 65))]

    def kraft(self, sizes):
        return sum(2.0**-n for n in sizes if n)

    def test_huffman_and_polar_codes_are_complete(self):
        for freqs in self.FREQS:
            for build in (generate_huffman_codes, generate_polar_codes):
                sizes, max_size, total = build(freqs, len(freqs))
                with self.subTest(build=build.__name__, syms=len(freqs)):
                    used = [n for n, f in zip(sizes, freqs) if f]
                    self.assertAlmostEqual(self.kraft(used), 1.0, places=9,
                                           msg='an incomplete code wastes bits and desynchronises')
                    self.assertEqual(max_size, max(used))
                    self.assertEqual(total, sum(freqs))

    def test_the_codes_are_prefix_free(self):
        for freqs in self.FREQS:
            sizes, _, _ = generate_huffman_codes(freqs, len(freqs))
            codes = generate_codes(len(freqs), sizes)
            issued = [(codes[i], sizes[i]) for i in range(len(freqs)) if sizes[i]]
            for code, size in issued:
                for other, other_size in issued:
                    if (other, other_size) == (code, size) or other_size < size:
                        continue
                    with self.subTest(code=code, size=size):
                        self.assertNotEqual(other >> (other_size - size), code,
                                            'one code is a prefix of another')

    def test_limiting_a_code_size_keeps_it_usable(self):
        sizes, _, _ = generate_huffman_codes([1]*255 + [10000], 256)
        limited = limit_max_code_size(256, list(sizes), 11)
        self.assertLessEqual(max(limited), 11)
        self.assertLessEqual(self.kraft(limited), 1.0 + 1e-9)


class TheArithmeticDecoder(unittest.TestCase):
    def test_bits_come_off_the_top_of_the_buffer(self):
        codec = SymbolCodec(bytes([0b10110010, 0b01110001]))
        self.assertEqual(codec.decode_bits(1), 1)
        self.assertEqual(codec.decode_bits(3), 0b011)
        self.assertEqual(codec.decode_bits(4), 0b0010)
        self.assertEqual(codec.decode_bits(8), 0b01110001)

    def test_the_interval_holds_together_over_a_long_run(self):
        """The value stays inside the interval, and both stay 32-bit.

        Renormalisation is lazy: the C restores cSymbolCodecArithMinLen at the
        TOP of the next decode, not on the way out, so arith_length is expected
        to sit below that floor between calls. What must never break is the
        interval itself.
        """
        codec = SymbolCodec(bytes(range(256))*4)
        codec.start_arith_decoding()
        model = BitModel()
        for _ in range(2000):
            codec.decode_bit(model)
            self.assertLess(codec.arith_value, codec.arith_length)
            self.assertTrue(0 < codec.arith_length <= 0xFFFFFFFF)
            self.assertLessEqual(codec.arith_value, 0xFFFFFFFF)

    def test_the_floor_is_restored_before_the_interval_is_used(self):
        codec = SymbolCodec(bytes(range(256))*4)
        codec.start_arith_decoding()
        self.assertEqual(codec.arith_length, 0xFFFFFFFF)
        seen = []

        class Watched(BitModel):
            """Records the interval at the moment the decoder reads the probability."""
            __slots__ = ()

            @property
            def bit_0_prob(self):
                seen.append(codec.arith_length)
                return 1 << 10

            @bit_0_prob.setter
            def bit_0_prob(self, value):
                pass

        for _ in range(500):
            codec.decode_bit(Watched(), update=False)
        self.assertEqual(len(seen), 500)
        self.assertTrue(all(length >= 0x01000000 for length in seen),
                        'renormalisation must run before the interval is divided')

    def test_a_pinned_model_keeps_its_probability_in_range(self):
        model = BitModel()
        self.assertEqual(model.bit_0_prob, 1 << 10)
        for bit in (0, 1)*400:
            model.update(bit)
            self.assertTrue(0 < model.bit_0_prob < 2048)


if __name__ == '__main__':
    unittest.main()
