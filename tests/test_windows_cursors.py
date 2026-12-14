import io
import struct
import unittest

from PIL import Image

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'application'))
import windows_cursors


def indexed_cursor_with_and_mask():
    width, height = 8, 2
    palette = bytearray(256 * 4)
    palette[:4] = bytes((40, 100, 220, 0))
    xor_stride = ((width * 8 + 31) // 32) * 4
    xor = bytes(xor_stride * height)
    # Bottom-up rows, each padded to a DWORD. Top right and bottom left are clear.
    and_mask = bytes((0x80, 0, 0, 0, 0x01, 0, 0, 0))
    dib = struct.pack('<IiiHHIIiiII', 40, width, height * 2, 1, 8, 0,
                      len(xor), 0, 0, 256, 0)
    resource = dib + palette + xor + and_mask
    entry = struct.pack('<BBBBHHII', width, height, 0, 0, 0, 0,
                        len(resource), 22)
    return struct.pack('<HHH', 0, 2, 1) + entry + resource


class WindowsCursorTransparencyTests(unittest.TestCase):
    def test_classic_windows_and_mask_becomes_alpha(self):
        raw = indexed_cursor_with_and_mask()
        with Image.open(io.BytesIO(raw)) as original:
            image = windows_cursors.apply_and_mask(raw, original.convert('RGBA'), Image)
        alpha = image.getchannel('A')
        self.assertEqual(alpha.getpixel((7, 0)), 0)
        self.assertEqual(alpha.getpixel((0, 1)), 0)
        self.assertEqual(alpha.getpixel((0, 0)), 255)
        self.assertEqual(alpha.getpixel((7, 1)), 255)
        self.assertEqual(image.getpixel((0, 0))[:3], (220, 100, 40))


if __name__ == '__main__':
    unittest.main()
