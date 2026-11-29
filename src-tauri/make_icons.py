import struct, zlib, os

os.makedirs('src-tauri/icons', exist_ok=True)

def chunk(t, d):
    return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)

def png(sz):
    raw = b''
    c = sz / 2.0
    r = sz * 0.35
    for y in range(sz):
        raw += b'\x00'
        for x in range(sz):
            inside = (x - c) ** 2 + (y - c) ** 2 < r * r
            raw += bytes([110, 231, 183, 255]) if inside else bytes([20, 40, 80, 255])
    data = b'\x89PNG\r\n\x1a\n'
    data += chunk(b'IHDR', struct.pack('>IIBBBBB', sz, sz, 8, 6, 0, 0, 0))
    data += chunk(b'IDAT', zlib.compress(raw, 9))
    data += chunk(b'IEND', b'')
    return data

for sz, name in [(32, '32x32.png'), (128, '128x128.png'), (256, '128x128@2x.png'), (256, 'icon.png')]:
    with open(f'src-tauri/icons/{name}', 'wb') as f:
        f.write(png(sz))

imgs = [(16, png(16)), (32, png(32)), (48, png(48)), (256, png(256))]
hdr = struct.pack('<HHH', 0, 1, len(imgs))
entries = b''
blobs = b''
offset = 6 + 16 * len(imgs)
for sz, img in imgs:
    w = 0 if sz == 256 else sz
    entries += struct.pack('<BBBBHHII', w, w, 0, 0, 1, 32, len(img), offset)
    blobs += img
    offset += len(img)
with open('src-tauri/icons/icon.ico', 'wb') as f:
    f.write(hdr + entries + blobs)
print('ok')
