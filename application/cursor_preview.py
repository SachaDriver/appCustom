"""Tiny, dependency-free preview renderer for XCursor images."""
import struct
import zlib


def _chunk(name, data):
    payload = name + data
    return struct.pack('>I', len(data)) + payload + struct.pack('>I', zlib.crc32(payload) & 0xffffffff)


def png_for_cursor(path):
    data = path.read_bytes()
    if len(data) > 16 * 1024 * 1024 or len(data) < 16:
        return None
    magic, header_size, _version, count = struct.unpack_from('<IIII', data)
    if magic != 0x72756358 or header_size < 16 or header_size > len(data) or count > 2048:
        return None
    frames = []
    for index in range(count):
        position = header_size + index * 12
        if position + 12 > len(data):
            return None
        kind, _subtype, offset = struct.unpack_from('<III', data, position)
        if kind != 0xfffd0002 or offset + 36 > len(data):
            continue
        chunk_size, chunk_type, _subtype, _version, width, height, _xhot, _yhot, _delay = \
            struct.unpack_from('<IIIIIIIII', data, offset)
        if (chunk_type != kind or chunk_size < 36 or not 1 <= width <= 256 or
                not 1 <= height <= 256 or offset + chunk_size + width * height * 4 > len(data)):
            continue
        pixels = struct.unpack_from(f'<{width * height}I', data, offset + chunk_size)
        frames.append((width, height, pixels))
    if not frames:
        return None
    width, height, pixels = max(frames, key=lambda frame: min(frame[0], frame[1]))
    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)
        for pixel in pixels[y * width:(y + 1) * width]:
            alpha = pixel >> 24
            if alpha:
                # XCursor pixels use premultiplied ARGB; PNG stores straight RGBA.
                red = min(255, ((pixel >> 16 & 255) * 255 + alpha // 2) // alpha)
                green = min(255, ((pixel >> 8 & 255) * 255 + alpha // 2) // alpha)
                blue = min(255, ((pixel & 255) * 255 + alpha // 2) // alpha)
            else:
                red = green = blue = 0
            scanlines.extend((red, green, blue, alpha))
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', ihdr) +
            _chunk(b'IDAT', zlib.compress(scanlines)) + _chunk(b'IEND', b''))
