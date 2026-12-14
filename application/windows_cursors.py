"""Convert recognized Windows cursor roles into a local XCursor theme."""
import io
import shutil
import struct
import subprocess
import tempfile

import atelier as core

WINDOWS_ROLES = {
    'normal': ('pointer', 'normal', 'arrow', 'normal select of replacement'),
    'link': ('link', 'hand', 'link select of replacement'),
    'text': ('text', 'ibeam', 'text select of replacement'),
    'busy': ('busy', 'wait'),
    'progress': ('working', 'appstarting'),
    'help': ('help',),
    'move': ('move', 'sizeall'),
    'resize_h': ('horz', 'horizontal', 'sizewe'),
    'resize_v': ('vert', 'vertical', 'sizens'),
    'resize_diag_a': ('dgn1', 'diagonal1', 'sizenwse'),
    'resize_diag_b': ('dgn2', 'diagonal2', 'sizenesw'),
    'precision': ('cross', 'precision', 'crosshair', 'precise select of replacement'),
    'forbidden': ('unavailable', 'no'),
}


def chunks(data):
    offset = 0
    while offset + 8 <= len(data):
        tag, size = struct.unpack_from('<4sI', data, offset)
        start = offset + 8
        end = start + size
        if end > len(data):
            raise ValueError('Le fichier ANI contient un bloc incomplet.')
        yield tag, data[start:end]
        offset = end + (size % 2)


def frames(source):
    data = source.read_bytes()
    if source.suffix.lower() == '.cur':
        yield data, 100
        return
    if data[:4] != b'RIFF' or data[8:12] != b'ACON':
        raise ValueError(f'Curseur ANI illisible · {source.name}')
    parts = dict(chunks(data[12:]))
    header = parts.get(b'anih', b'')
    if len(header) < 36:
        raise ValueError(f'En-tête ANI incomplet · {source.name}')
    icons = [image for tag, image in chunks(parts.get(b'LIST', b'')[4:]) if tag == b'icon']
    steps = struct.unpack_from('<I', header, 8)[0]
    default = struct.unpack_from('<I', header, 28)[0]
    if not icons or not 1 <= steps <= 120:
        raise ValueError(f'Animation ANI vide ou trop longue · {source.name}')
    sequence = [value for (value,) in struct.iter_unpack('<I', parts.get(b'seq ', b''))]
    rates = [value for (value,) in struct.iter_unpack('<I', parts.get(b'rate', b''))]
    for step in range(steps):
        index = sequence[step] if step < len(sequence) else step % len(icons)
        if index >= len(icons):
            raise ValueError(f'Image ANI introuvable · {source.name}')
        delay = rates[step] if step < len(rates) else default
        yield icons[index], max(16, min(60000, round(delay * 1000 / 60)))


def apply_and_mask(data, image, image_module):
    """Honor the 1-bit transparency mask used by classic Windows CUR files."""
    if len(data) < 22 or data[:4] != b'\x00\x00\x02\x00':
        return image
    offset = struct.unpack_from('<I', data, 18)[0]
    if offset + 40 > len(data):
        return image
    header, dib_width, dib_height, planes, depth, compression, _, _, _, colors, _ = \
        struct.unpack_from('<IiiHHIIiiII', data, offset)
    width, height = abs(dib_width), abs(dib_height) // 2
    if (header < 40 or width != image.width or height != image.height or
            depth not in (1, 4, 8, 16, 24, 32) or compression != 0):
        return image
    palette = (colors or (1 << depth)) * 4 if depth <= 8 else 0
    xor_stride = ((width * depth + 31) // 32) * 4
    and_offset = offset + header + palette + xor_stride * height
    and_stride = ((width + 31) // 32) * 4
    if and_offset + and_stride * height > len(data):
        return image

    alpha = image.getchannel('A')
    pixels = bytearray(alpha.tobytes())
    for file_y in range(height):
        row = data[and_offset + file_y * and_stride:and_offset + (file_y + 1) * and_stride]
        y = height - 1 - file_y
        for x in range(width):
            if row[x // 8] & (0x80 >> (x % 8)):
                pixels[y * width + x] = 0
    alpha.putdata(pixels)
    image.putalpha(alpha)
    return image


def convert_cursor(source, target, tool, image_module):
    with tempfile.TemporaryDirectory(prefix='atelier-frames-') as scratch:
        config = []
        for index, (data, delay) in enumerate(frames(source)):
            if data[:4] != b'\x00\x00\x02\x00' or len(data) < 22:
                raise ValueError(f'Image CUR illisible · {source.name}')
            x, y = struct.unpack_from('<HH', data, 10)
            with image_module.open(io.BytesIO(data)) as original:
                image = original.convert('RGBA')
                image = apply_and_mask(data, image, image_module)
                if image.width > 256 or image.height > 256 or x >= image.width or y >= image.height:
                    raise ValueError(f'Dimensions ou point actif invalide · {source.name}')
                # The nominal Xcursor size must match the actual image dimensions;
                # thumbnails alone leave small Windows cursors tiny at large sizes.
                for size in (24, 32, 48, 64):
                    scale = size / max(image.width, image.height)
                    dimensions = (max(1, round(image.width * scale)),
                                 max(1, round(image.height * scale)))
                    resized = image.resize(dimensions, image_module.Resampling.LANCZOS)
                    file = f'{index}-{size}.png'
                    resized.save(f'{scratch}/{file}')
                    hot_x = min(resized.width - 1, round(x * scale))
                    hot_y = min(resized.height - 1, round(y * scale))
                    config.append(f'{size} {hot_x} {hot_y} {file} {delay}')
        subprocess.run([tool, '-', str(target)], input='\n'.join(config) + '\n',
                       text=True, cwd=scratch, check=True, capture_output=True, timeout=15)


def convert_pack(files, theme):
    tool = shutil.which('xcursorgen')
    try:
        from PIL import Image
    except ImportError as error:
        raise ValueError('La conversion des curseurs Windows nécessite le paquet python3-pil.') from error
    if not tool:
        raise ValueError('La conversion des curseurs Windows nécessite xcursorgen (paquet x11-apps).')
    sources = {}
    for file in sorted(files):
        sources.setdefault(file.stem.casefold(), file)
    roles = {role: next((sources[name] for name in names if name in sources), None)
             for role, names in WINDOWS_ROLES.items()}
    if not roles['normal'] and len(files) == 1:
        roles['normal'] = files[0]
    if not roles['normal']:
        raise ValueError('Aucun pointeur principal reconnu. Sélectionne un seul curseur ou ajoute pointer.ani, arrow.cur ou leur équivalent.')
    cursors = theme / 'cursors'
    cursors.mkdir(parents=True)
    for role, source in roles.items():
        if source is None:
            continue
        first, *aliases = core.CURSOR_ROLES[role][1]
        try:
            convert_cursor(source, cursors / first, tool, Image)
        except (OSError, struct.error, subprocess.SubprocessError) as error:
            raise ValueError(f'Conversion impossible pour {source.name}.') from error
        for alias in aliases:
            (cursors / alias).symlink_to(first)
    (theme / 'index.theme').write_text(
        f'[Icon Theme]\nName={theme.name}\nInherits=Yaru\n# AtelierWindowsCursorTheme=1\n')
