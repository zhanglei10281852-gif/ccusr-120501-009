import json
from pathlib import Path
import struct
import unittest
import zlib


ROOT=Path(__file__).resolve().parents[1]/'fixtures'


class NativeInput(unittest.TestCase):
    def test_legacy_frames_and_restart(self):
        data=(ROOT/'legacy-gates.bin').read_bytes()
        boots=set()
        for i in range(0,len(data),16):
            packet=data[i:i+16]
            self.assertEqual(zlib.crc32(packet[:12]),struct.unpack_from('<I',packet,12)[0])
            boots.add(packet[3])
        self.assertEqual(boots,{3,4,10})

    def test_camera_has_incomplete_and_later_frame_material(self):
        items=json.loads((ROOT/'received-frames.json').read_text(encoding='utf-8'))
        later=json.loads((ROOT/'later-fragments.json').read_text(encoding='utf-8'))
        self.assertEqual(sum(item['id']==29 for item in items),2)
        self.assertEqual(len(bytes.fromhex(later['fragments'][0])),80)
