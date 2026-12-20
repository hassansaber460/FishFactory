"""Pure-Python QR Code (Byte mode, ECC Level L, Versions 1-8) SVG generator.

Produces standard, scannable QR codes with zero external dependencies.
"""

from __future__ import annotations

# (version, total_codewords, ec_codewords_per_block, num_blocks_g1, data_cw_g1, num_blocks_g2, data_cw_g2, alignment_positions)
_VERSIONS = [
    (1, 26, 7, 1, 19, 0, 0, []),
    (2, 44, 10, 1, 34, 0, 0, [6, 18]),
    (3, 70, 15, 1, 55, 0, 0, [6, 22]),
    (4, 100, 20, 1, 80, 0, 0, [6, 26]),
    (5, 134, 26, 1, 108, 0, 0, [6, 30]),
    (6, 172, 18, 2, 68, 0, 0, [6, 34]),
    (7, 196, 20, 2, 78, 0, 0, [6, 22, 38]),
    (8, 242, 24, 2, 97, 0, 0, [6, 24, 42]),
]

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    res = data + [0] * degree
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _format_bits(mask: int) -> int:
    # ECC Level L = 01, format = (01 << 3) | mask
    data = (1 << 3) | mask
    rem = data << 10
    poly = 0b10100110111
    for i in range(14, 9, -1):
        if rem & (1 << i):
            rem ^= poly << (i - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _version_bits(ver: int) -> int:
    if ver < 7:
        return 0
    rem = ver << 12
    poly = 0b1111100100101
    for i in range(17, 11, -1):
        if rem & (1 << i):
            rem ^= poly << (i - 12)
    return (ver << 12) | rem


def encode_qr_matrix(text: str) -> list[list[bool]]:
    raw = text.encode("utf-8")
    # Pick smallest version (1..8) that fits 4-bit mode + 8-bit len + payload + 4-bit terminator
    chosen = None
    for spec in _VERSIONS:
        ver, _tot, _ec, b1, d1, b2, d2, _align = spec
        cap_bytes = b1 * d1 + b2 * d2
        if len(raw) + 2 <= cap_bytes:
            chosen = spec
            break
    if chosen is None:
        # Fallback: truncate gracefully if extraordinarily long URL
        chosen = _VERSIONS[-1]
        max_bytes = chosen[3] * chosen[4] + chosen[5] * chosen[6] - 2
        raw = raw[:max_bytes]

    ver, _tot, ec_len, b1, d1, b2, d2, align = chosen
    cap_bits = (b1 * d1 + b2 * d2) * 8

    bits: list[int] = []

    def _push(val: int, length: int):
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _push(0b0100, 4)  # Byte mode
    _push(len(raw), 8)
    for byte in raw:
        _push(byte, 8)
    for _ in range(min(4, cap_bits - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i:i + 8]:
            val = (val << 1) | b
        data_bytes.append(val)

    pad_bytes = [0xEC, 0x11]
    pad_idx = 0
    total_data_cw = b1 * d1 + b2 * d2
    while len(data_bytes) < total_data_cw:
        data_bytes.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    # Split into blocks and compute RS ECC
    blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    pos = 0
    for _ in range(b1):
        blk = data_bytes[pos:pos + d1]
        pos += d1
        blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_len))
    for _ in range(b2):
        blk = data_bytes[pos:pos + d2]
        pos += d2
        blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_len))

    # Interleave data & EC codewords
    codewords: list[int] = []
    max_d = max(d1, d2)
    for i in range(max_d):
        for blk in blocks:
            if i < len(blk):
                codewords.append(blk[i])
    for i in range(ec_len):
        for eblk in ec_blocks:
            if i < len(eblk):
                codewords.append(eblk[i])

    size = ver * 4 + 17
    mat: list[list[bool | None]] = [[None] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def _set(r: int, c: int, val: bool, func: bool = True):
        mat[r][c] = val
        if func:
            is_func[r][c] = True

    def _finder(r0: int, c0: int):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    _set(r, c, in_outer and (on_border or in_center))

    _finder(0, 0)
    _finder(0, size - 7)
    _finder(size - 7, 0)

    # Alignment patterns
    for ar in align:
        for ac in align:
            if (ar == 6 and ac == 6) or (ar == 6 and ac == size - 7) or (ar == size - 7 and ac == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    _set(ar + dr, ac + dc, max(abs(dr), abs(dc)) in (0, 2))

    # Timing patterns
    for i in range(8, size - 8):
        val = (i % 2 == 0)
        if not is_func[6][i]:
            _set(6, i, val)
        if not is_func[i][6]:
            _set(i, 6, val)

    # Dark module & reserve format info
    _set(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(8):
        is_func[8][size - 1 - i] = True
        is_func[size - 1 - i][8] = True

    if ver >= 7:
        vbits = _version_bits(ver)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r, c = i // 3, size - 11 + (i % 3)
            _set(r, c, bit)
            _set(c, r, bit)

    # Place data bits (zigzag upward/downward)
    cw_bits: list[bool] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            cw_bits.append(bool((cw >> shift) & 1))

    bit_idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[r][c]:
                    b = cw_bits[bit_idx] if bit_idx < len(cw_bits) else False
                    bit_idx += 1
                    # Apply mask 0: (r + c) % 2 == 0
                    if (r + c) % 2 == 0:
                        b = not b
                    mat[r][c] = b
        upward = not upward
        col -= 2

    # Format info (mask = 0) per ISO/IEC 18004 (k=0 is MSB bit 14, k=14 is LSB bit 0)
    fbits = _format_bits(0)
    for k in range(15):
        bit = bool((fbits >> (14 - k)) & 1)
        # Copy 1 (top-left)
        if k < 6:
            mat[8][k] = bit
        elif k == 6:
            mat[8][7] = bit
        elif k == 7:
            mat[8][8] = bit
        elif k == 8:
            mat[7][8] = bit
        else:
            mat[14 - k][8] = bit

        # Copy 2 (bottom-left + top-right)
        if k < 7:
            mat[size - 1 - k][8] = bit
        else:
            mat[8][size - 15 + k] = bit

    return [[bool(cell) for cell in row] for row in mat]


def make_qr_svg(text: str, pixel_size: int = 112) -> str:
    matrix = encode_qr_matrix(text)
    n = len(matrix)
    quiet = 4
    vb = n + quiet * 2
    rects = []
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                rects.append(f'<rect x="{c + quiet}" y="{r + quiet}" width="1" height="1"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{pixel_size}" height="{pixel_size}" '
        f'viewBox="0 0 {vb} {vb}" shape-rendering="crispEdges" role="img" aria-label="QR Code">'
        f'<rect width="{vb}" height="{vb}" fill="#ffffff"/>'
        f'<g fill="#0f172a">{"".join(rects)}</g>'
        f'</svg>'
    )
