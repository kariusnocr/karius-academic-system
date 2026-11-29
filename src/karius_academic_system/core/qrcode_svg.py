"""Bộ tạo mã QR chuẩn ISO/IEC 18004 (Byte mode, ECC Level M) thuần Python stdlib, xuất SVG trực tiếp.

Không phụ thuộc thư viện C/ngoài — hoạt động 100% ngoại tuyến trên Windows SAC, Linux và Android APK.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

# Bảng thông số ECC Level M cho các phiên bản QR 1..10:
# (total_codewords, ec_per_block, group1_blocks, group1_data_cw, group2_blocks, group2_data_cw, align_centers)
_VERSION_SPEC_M: List[Tuple[int, int, int, int, int, int, Tuple[int, ...]]] = [
    (0, 0, 0, 0, 0, 0, ()),  # placeholder v0
    (26, 10, 1, 16, 0, 0, ()),  # v1: max 14 bytes
    (44, 16, 1, 28, 0, 0, (6, 18)),  # v2: max 26 bytes
    (70, 26, 1, 44, 0, 0, (6, 22)),  # v3: max 42 bytes
    (100, 18, 2, 32, 0, 0, (6, 26)),  # v4: max 62 bytes
    (134, 24, 2, 43, 0, 0, (6, 30)),  # v5: max 84 bytes
    (172, 16, 4, 27, 0, 0, (6, 34)),  # v6: max 106 bytes
    (196, 18, 4, 31, 0, 0, (6, 22, 38)),  # v7: max 122 bytes
    (242, 22, 2, 38, 2, 39, (6, 24, 42)),  # v8: max 152 bytes
    (292, 22, 3, 36, 2, 37, (6, 26, 46)),  # v9: max 180 bytes
    (346, 26, 4, 43, 1, 44, (6, 28, 50)),  # v10: max 213 bytes
]

# Format info bits đã XOR mask 0x5412 cho ECC Level M (00) và mask 0..7
_FORMAT_BITS_M: Tuple[int, ...] = (
    0x5412,
    0x5125,
    0x5E7C,
    0x5B4B,
    0x45F9,
    0x40CE,
    0x4F97,
    0x4AA0,
)

# Version info bits (18-bit BCH) cho v7..v10
_VERSION_BITS: dict[int, int] = {
    7: 0x07C94,
    8: 0x085BC,
    9: 0x09A99,
    10: 0x0A4D3,
}

# Bảng log/exp cho trường hữu hạn GF(256) đa thức nguyên thủy 0x11D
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


def _rs_generator_poly(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        factor = _GF_EXP[i]
        for j, coef in enumerate(poly):
            next_poly[j] ^= coef
            next_poly[j + 1] ^= _gf_mul(coef, factor)
        poly = next_poly
    return poly


def _rs_encode(data: List[int], ec_len: int) -> List[int]:
    gen = _rs_generator_poly(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data) :]


def _choose_version(byte_len: int) -> int:
    for v in range(1, len(_VERSION_SPEC_M)):
        _, _, g1_b, g1_d, g2_b, g2_d, _ = _VERSION_SPEC_M[v]
        total_data_cw = g1_b * g1_d + g2_b * g2_d
        # Byte mode: 4-bit mode + (8-bit for v1..9 else 16-bit) length + data + 4-bit terminator
        len_bits = 8 if v <= 9 else 16
        cap_bytes = (total_data_cw * 8 - 4 - len_bits) // 8
        if byte_len <= cap_bytes:
            return v
    raise ValueError(f"Nội dung QR quá dài ({byte_len} bytes, tối đa 213 bytes ở ECC-M v10).")


def _encode_codewords(payload: bytes, version: int) -> List[int]:
    _, ec_per_block, g1_b, g1_d, g2_b, g2_d, _ = _VERSION_SPEC_M[version]
    total_data_cw = g1_b * g1_d + g2_b * g2_d

    bits: List[int] = []

    def _push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _push(0b0100, 4)  # Byte mode
    _push(len(payload), 8 if version <= 9 else 16)
    for b in payload:
        _push(b, 8)

    max_bits = total_data_cw * 8
    term = min(4, max_bits - len(bits))
    _push(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: List[int] = []
    for i in range(0, len(bits), 8):
        v = 0
        for b in bits[i : i + 8]:
            v = (v << 1) | b
        data_cw.append(v)

    pad_bytes = (0xEC, 0x11)
    pad_i = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[pad_i % 2])
        pad_i += 1

    blocks_data: List[List[int]] = []
    blocks_ec: List[List[int]] = []
    pos = 0
    for count, size in ((g1_b, g1_d), (g2_b, g2_d)):
        for _ in range(count):
            blk = data_cw[pos : pos + size]
            pos += size
            blocks_data.append(blk)
            blocks_ec.append(_rs_encode(blk, ec_per_block))

    interleaved: List[int] = []
    max_d = max(len(blk_d) for blk_d in blocks_data)
    for i in range(max_d):
        for blk_d in blocks_data:
            if i < len(blk_d):
                interleaved.append(blk_d[i])
    for i in range(ec_per_block):
        for ec in blocks_ec:
            interleaved.append(ec[i])
    return interleaved


def _build_base_matrix(version: int) -> Tuple[List[List[Optional[int]]], List[List[bool]]]:
    n = 17 + 4 * version
    mat: List[List[Optional[int]]] = [[None] * n for _ in range(n)]
    func: List[List[bool]] = [[False] * n for _ in range(n)]

    def _set(r: int, c: int, val: int) -> None:
        if 0 <= r < n and 0 <= c < n:
            mat[r][c] = val
            func[r][c] = True

    def _finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < n and 0 <= c < n:
                    if dr in (-1, 7) or dc in (-1, 7):
                        _set(r, c, 0)
                    elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                        _set(r, c, 1)
                    else:
                        _set(r, c, 0)

    _finder(0, 0)
    _finder(0, n - 7)
    _finder(n - 7, 0)

    # Alignment patterns
    centers = _VERSION_SPEC_M[version][6]
    for r0 in centers:
        for c0 in centers:
            if func[r0][c0]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if max(abs(dr), abs(dc)) in (0, 2) else 0
                    _set(r0 + dr, c0 + dc, val)

    # Timing patterns
    for i in range(8, n - 8):
        val = 1 if i % 2 == 0 else 0
        if not func[6][i]:
            _set(6, i, val)
        if not func[i][6]:
            _set(i, 6, val)

    # Dark module
    _set(4 * version + 9, 8, 1)

    # Reserve format info areas
    for i in range(9):
        if not func[8][i]:
            _set(8, i, 0)
        if not func[i][8]:
            _set(i, 8, 0)
    for i in range(8):
        _set(8, n - 1 - i, 0)
        _set(n - 1 - i, 8, 0)

    # Version info for v7+
    if version in _VERSION_BITS:
        vbits = _VERSION_BITS[version]
        for i in range(18):
            bit = (vbits >> i) & 1
            r = i // 3
            c = n - 11 + (i % 3)
            _set(r, c, bit)
            _set(c, r, bit)

    return mat, func


def _place_data(mat: List[List[Optional[int]]], func: List[List[bool]], codewords: List[int]) -> None:
    n = len(mat)
    bit_stream: List[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bit_stream.append((cw >> shift) & 1)

    bit_idx = 0
    col = n - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if upward else range(n)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[r][c]:
                    mat[r][c] = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    bit_idx += 1
        col -= 2
        upward = not upward


def _mask_cond(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0


def _apply_format_bits(mat: List[List[int]], mask_id: int) -> None:
    n = len(mat)
    bits = _FORMAT_BITS_M[mask_id]
    coords_a = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    coords_b = [
        (n - 1, 8), (n - 2, 8), (n - 3, 8), (n - 4, 8), (n - 5, 8), (n - 6, 8), (n - 7, 8),
        (8, n - 8), (8, n - 7), (8, n - 6), (8, n - 5), (8, n - 4), (8, n - 3), (8, n - 2), (8, n - 1),
    ]
    for i in range(15):
        bit = (bits >> (14 - i)) & 1
        ra, ca = coords_a[i]
        rb, cb = coords_b[i]
        mat[ra][ca] = bit
        mat[rb][cb] = bit


def _penalty(mat: List[List[int]]) -> int:
    n = len(mat)
    score = 0
    # Rule 1: runs of 5+
    for r in range(n):
        run = 1
        for c in range(1, n):
            if mat[r][c] == mat[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(n):
        run = 1
        for r in range(1, n):
            if mat[r][c] == mat[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    # Rule 2: 2x2 blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = mat[r][c]
            if v == mat[r][c + 1] == mat[r + 1][c] == mat[r + 1][c + 1]:
                score += 3
    # Rule 4: dark ratio balance
    dark = sum(sum(row) for row in mat)
    pct = (dark * 100) / float(n * n)
    score += int(abs(pct - 50.0) // 5) * 10
    return score


def encode_qr_matrix(text: str) -> List[List[int]]:
    """Mã hóa chuỗi UTF-8 thành ma trận vuông QR (0=trắng, 1=đen)."""
    payload = (text or "").encode("utf-8")
    version = _choose_version(len(payload))
    codewords = _encode_codewords(payload, version)
    base, func = _build_base_matrix(version)
    _place_data(base, func, codewords)

    n = len(base)
    best_mat: Optional[List[List[int]]] = None
    best_score = 10**9
    for mask_id in range(8):
        cand = [
            [
                (int(base[r][c] or 0) ^ (1 if (not func[r][c] and _mask_cond(mask_id, r, c)) else 0))
                for c in range(n)
            ]
            for r in range(n)
        ]
        _apply_format_bits(cand, mask_id)
        sc_val = _penalty(cand)
        if sc_val < best_score:
            best_score = sc_val
            best_mat = cand
    assert best_mat is not None
    return best_mat


def render_qr_svg(text: str, *, border: int = 2, size_px: int = 180) -> str:
    """Sinh chuỗi `<svg>` mã QR sắc nét (không cần thư viện ngoài) để nhúng trực tiếp vào Web UI."""
    mat = encode_qr_matrix(text)
    n = len(mat)
    dim = n + 2 * border
    parts: List[str] = []
    for r, row in enumerate(mat):
        for c, val in enumerate(row):
            if val:
                parts.append(f"M{c + border},{r + border}h1v1h-1z")
    path_d = "".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{size_px}" height="{size_px}" role="img" aria-label="QR Code ghép nối KAS LAN" '
        f'shape-rendering="crispEdges">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<path d="{path_d}" fill="#0c0e12"/>'
        f"</svg>"
    )
