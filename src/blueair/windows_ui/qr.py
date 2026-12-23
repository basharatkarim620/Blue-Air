"""Pure-Python QR Code generator (ISO/IEC 18004, Versions 1-15, Byte mode) & Tkinter renderer.

Zero external dependencies: implements GF(256) Reed-Solomon ECC, block
interleaving (including 2-group blocks), BCH(18, 6) version info (V7+), all 8
ISO mask patterns with 4 penalty evaluations, BCH(15, 5) format strings, ASCII
rendering, and crisp Tkinter Canvas rendering.
"""

from __future__ import annotations

from dataclasses import dataclass

# GF(256) tables with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11D).
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_encode(data: bytes | list[int], ec_count: int) -> list[int]:
    gen = _rs_generator_poly(ec_count)
    buf = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data) :]


# ISO/IEC 18004 Table 9 for Versions 1-15 (ECC levels L and M).
# Format: (total_data_codewords, ec_per_block, g1_blocks, g1_data, g2_blocks, g2_data)
_VERSION_SPECS: dict[tuple[int, str], tuple[int, int, int, int, int, int]] = {
    (1, "L"): (19, 7, 1, 19, 0, 0),
    (2, "L"): (34, 10, 1, 34, 0, 0),
    (3, "L"): (55, 15, 1, 55, 0, 0),
    (4, "L"): (80, 20, 1, 80, 0, 0),
    (5, "L"): (108, 26, 1, 108, 0, 0),
    (6, "L"): (136, 18, 2, 68, 0, 0),
    (7, "L"): (156, 20, 2, 78, 0, 0),
    (8, "L"): (194, 24, 2, 97, 0, 0),
    (9, "L"): (232, 30, 2, 116, 0, 0),
    (10, "L"): (274, 18, 2, 68, 2, 69),
    (11, "L"): (324, 20, 4, 81, 0, 0),
    (12, "L"): (370, 24, 2, 92, 2, 93),
    (13, "L"): (428, 26, 4, 107, 0, 0),
    (14, "L"): (461, 30, 3, 115, 1, 116),
    (15, "L"): (523, 22, 5, 87, 1, 88),
    (1, "M"): (16, 10, 1, 16, 0, 0),
    (2, "M"): (28, 16, 1, 28, 0, 0),
    (3, "M"): (44, 26, 1, 44, 0, 0),
    (4, "M"): (64, 18, 2, 32, 0, 0),
    (5, "M"): (86, 24, 2, 43, 0, 0),
    (6, "M"): (108, 16, 4, 27, 0, 0),
    (7, "M"): (124, 18, 4, 31, 0, 0),
    (8, "M"): (154, 22, 2, 38, 2, 39),
    (9, "M"): (182, 22, 3, 36, 2, 37),
    (10, "M"): (216, 26, 4, 43, 1, 44),
    (11, "M"): (254, 30, 1, 50, 4, 51),
    (12, "M"): (290, 22, 6, 36, 2, 37),
    (13, "M"): (334, 22, 8, 37, 1, 38),
    (14, "M"): (365, 24, 4, 40, 5, 41),
    (15, "M"): (415, 24, 5, 41, 5, 42),
}

_ALIGNMENT_CENTERS: dict[int, list[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
    11: [6, 30, 54],
    12: [6, 32, 58],
    13: [6, 34, 62],
    14: [6, 26, 46, 66],
    15: [6, 26, 48, 70],
}

_MAX_VERSION = 15

_ECC_FORMAT_BITS = {"L": 0b01, "M": 0b00}


@dataclass(frozen=True)
class QRCode:
    version: int
    size: int
    ecc: str
    mask: int
    matrix: tuple[tuple[bool, ...], ...]

    def to_ascii(self, border: int = 2) -> str:
        return render_ascii(self, border=border)


def _format_bits(ecc: str, mask_id: int) -> int:
    data = (_ECC_FORMAT_BITS[ecc] << 3) | mask_id
    rem = data << 10
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0x537 << shift
    return ((data << 10) | rem) ^ 0x5412


def _mask_condition(mask_id: int, r: int, c: int) -> bool:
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
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask_id == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    if mask_id == 7:
        return ((r + c) % 2 + (r * c) % 3) % 2 == 0
    raise ValueError(f"invalid mask id {mask_id}")


def _version_bits(version: int) -> int:
    """ISO/IEC 18004 BCH(18, 6) version info with generator polynomial 0x1F25."""
    data = version << 12
    rem = data
    for shift in range(5, -1, -1):
        if rem & (1 << (shift + 12)):
            rem ^= 0x1F25 << shift
    return data | rem


def _count_bits_for_version(version: int) -> int:
    return 8 if version <= 9 else 16


def _remainder_bits_for_version(version: int) -> int:
    if version == 1:
        return 0
    if 2 <= version <= 6:
        return 7
    if 7 <= version <= 13:
        return 0
    return 3


def _encode_data_bits(payload: bytes, version: int, ecc: str) -> list[int]:
    total_data_cw, ec_per_block, g1_blocks, g1_data, g2_blocks, g2_data = _VERSION_SPECS[(version, ecc)]
    bits: list[int] = []

    def push_bits(val: int, width: int) -> None:
        for i in range(width - 1, -1, -1):
            bits.append((val >> i) & 1)

    # Byte mode indicator (0100) + 8-bit (V1..9) or 16-bit (V10..15) character count.
    push_bits(0b0100, 4)
    push_bits(len(payload), _count_bits_for_version(version))
    for b in payload:
        push_bits(b, 8)

    max_data_bits = total_data_cw * 8
    terminator = min(4, max_data_bits - len(bits))
    push_bits(0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(bits) < max_data_bits:
        push_bits(pad_bytes[pad_idx % 2], 8)
        pad_idx += 1

    data_cw = [0] * total_data_cw
    for i in range(total_data_cw):
        val = 0
        for bit_idx in range(8):
            val = (val << 1) | bits[i * 8 + bit_idx]
        data_cw[i] = val

    # Split into Group 1 and optional Group 2 blocks and compute Reed-Solomon ECC.
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    pos = 0
    for _ in range(g1_blocks):
        block = data_cw[pos : pos + g1_data]
        pos += g1_data
        data_blocks.append(block)
        ec_blocks.append(_rs_encode(block, ec_per_block))
    for _ in range(g2_blocks):
        block = data_cw[pos : pos + g2_data]
        pos += g2_data
        data_blocks.append(block)
        ec_blocks.append(_rs_encode(block, ec_per_block))

    interleaved: list[int] = []
    max_data_in_block = max(g1_data, g2_data)
    for col in range(max_data_in_block):
        for blk in data_blocks:
            if col < len(blk):
                interleaved.append(blk[col])
    for col in range(ec_per_block):
        for ec in ec_blocks:
            interleaved.append(ec[col])

    out_bits: list[int] = []
    for cw in interleaved:
        for i in range(7, -1, -1):
            out_bits.append((cw >> i) & 1)
    rem = _remainder_bits_for_version(version)
    if rem:
        out_bits.extend([0] * rem)
    return out_bits


def _build_base_matrix(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            modules[r][c] = dark
            is_func[r][c] = True

    def draw_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_func(r, c, False)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_func(r, c, True)
                else:
                    set_func(r, c, False)

    draw_finder(0, 0)
    draw_finder(0, size - 7)
    draw_finder(size - 7, 0)

    # Timing patterns.
    for i in range(8, size - 8):
        dark = i % 2 == 0
        set_func(6, i, dark)
        set_func(i, 6, dark)

    # Alignment patterns (skip only the three corners overlapping finder patterns).
    centers = _ALIGNMENT_CENTERS[version]
    last_idx = len(centers) - 1
    for ri, cr in enumerate(centers):
        for ci, cc in enumerate(centers):
            if (ri == 0 and ci == 0) or (ri == 0 and ci == last_idx) or (ri == last_idx and ci == 0):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) in (0, 2)
                    set_func(cr + dr, cc + dc, dark)

    # Dark module at (4 * version + 9, 8).
    set_func(4 * version + 9, 8, True)

    # Reserve format information strips.
    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(size - 8, size):
        is_func[8][i] = True
    for i in range(size - 7, size):
        is_func[i][8] = True

    # Version information blocks (Versions 7+).
    if version >= 7:
        v_bits = _version_bits(version)
        for idx in range(18):
            bit = bool((v_bits >> idx) & 1)
            r, c = idx // 3, size - 11 + (idx % 3)
            set_func(r, c, bit)
            set_func(c, r, bit)

    return modules, is_func


def _place_codewords(modules: list[list[bool]], is_func: list[list[bool]], bits: list[int]) -> None:
    size = len(modules)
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
                    modules[r][c] = bool(bits[bit_idx]) if bit_idx < len(bits) else False
                    bit_idx += 1
        upward = not upward
        col -= 2


def _apply_format(modules: list[list[bool]], ecc: str, mask_id: int) -> None:
    size = len(modules)
    fmt = _format_bits(ecc, mask_id)
    # Top-left strip (bit 14 -> 0).
    coords_tl = [
        (8, 0),
        (8, 1),
        (8, 2),
        (8, 3),
        (8, 4),
        (8, 5),
        (8, 7),
        (8, 8),
        (7, 8),
        (5, 8),
        (4, 8),
        (3, 8),
        (2, 8),
        (1, 8),
        (0, 8),
    ]
    # Split strip: bottom-left (bits 14..8) + top-right (bits 7..0).
    coords_split = [
        (size - 1, 8),
        (size - 2, 8),
        (size - 3, 8),
        (size - 4, 8),
        (size - 5, 8),
        (size - 6, 8),
        (size - 7, 8),
        (8, size - 8),
        (8, size - 7),
        (8, size - 6),
        (8, size - 5),
        (8, size - 4),
        (8, size - 3),
        (8, size - 2),
        (8, size - 1),
    ]
    for idx in range(15):
        bit = bool((fmt >> (14 - idx)) & 1)
        r1, c1 = coords_tl[idx]
        r2, c2 = coords_split[idx]
        modules[r1][c1] = bit
        modules[r2][c2] = bit


def _penalty_score(modules: list[list[bool]]) -> int:
    size = len(modules)
    penalty = 0

    # Rule 1: 5+ consecutive same-color modules in rows/cols.
    for r in range(size):
        run_color = modules[r][0]
        run_len = 1
        for c in range(1, size):
            if modules[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_color = modules[r][c]
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    for c in range(size):
        run_color = modules[0][c]
        run_len = 1
        for r in range(1, size):
            if modules[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_color = modules[r][c]
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    # Rule 2: 2x2 same-color blocks.
    for r in range(size - 1):
        for c in range(size - 1):
            v = modules[r][c]
            if modules[r][c + 1] == v and modules[r + 1][c] == v and modules[r + 1][c + 1] == v:
                penalty += 3

    # Rule 3: 1:1:3:1:1 finder-like patterns with 4 light modules on either side.
    pat_a = [True, False, True, True, True, False, True, False, False, False, False]
    pat_b = [False, False, False, False, True, False, True, True, True, False, True]
    for r in range(size):
        row = modules[r]
        for c in range(size - 10):
            seg = row[c : c + 11]
            if seg == pat_a or seg == pat_b:
                penalty += 40
    for c in range(size):
        for r in range(size - 10):
            seg = [modules[r + k][c] for k in range(11)]
            if seg == pat_a or seg == pat_b:
                penalty += 40

    # Rule 4: dark module balance deviation from 50%.
    dark = sum(1 for row in modules for cell in row if cell)
    total = size * size
    pct = (dark * 100) // total
    prev_5 = abs(pct - 50) // 5
    next_5 = abs((pct + 5) - 50) // 5
    penalty += min(prev_5, next_5) * 10
    return penalty


def encode_qr(
    data: str | bytes,
    ecc: str = "L",
    min_version: int = 1,
    max_version: int = _MAX_VERSION,
) -> QRCode:
    """Encode `data` into a Version 1-15 Byte-mode QR code with Reed-Solomon ECC."""
    payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    ecc = ecc.upper()
    if ecc not in _ECC_FORMAT_BITS:
        raise ValueError(f"unsupported ECC level {ecc!r}; use 'L' or 'M'")
    if not (1 <= min_version <= max_version <= _MAX_VERSION):
        raise ValueError(f"QR version bounds must be within 1..{_MAX_VERSION}")

    chosen_version: int | None = None
    for v in range(min_version, max_version + 1):
        total_data_cw = _VERSION_SPECS[(v, ecc)][0]
        # Mode (4b) + char count (8b or 16b) + terminator (4b) = 2 bytes (V1..9) or 3 bytes (V10+).
        overhead_bytes = 2 if v <= 9 else 3
        max_bytes = total_data_cw - overhead_bytes
        if len(payload) <= max_bytes:
            chosen_version = v
            break
    if chosen_version is None:
        overhead_bytes = 2 if max_version <= 9 else 3
        max_cap = _VERSION_SPECS[(max_version, ecc)][0] - overhead_bytes
        raise ValueError(f"QR payload too long ({len(payload)} bytes > {max_cap} byte max for V{max_version}-{ecc})")

    bits = _encode_data_bits(payload, chosen_version, ecc)
    base, is_func = _build_base_matrix(chosen_version)
    _place_codewords(base, is_func, bits)
    size = len(base)

    best_mask = 0
    best_penalty = 10**9
    best_matrix: list[list[bool]] | None = None
    for mask_id in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_condition(mask_id, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format(cand, ecc, mask_id)
        score = _penalty_score(cand)
        if score < best_penalty:
            best_penalty = score
            best_mask = mask_id
            best_matrix = cand

    assert best_matrix is not None
    return QRCode(
        version=chosen_version,
        size=size,
        ecc=ecc,
        mask=best_mask,
        matrix=tuple(tuple(row) for row in best_matrix),
    )


def render_ascii(qr: QRCode, border: int = 2) -> str:
    """Render QRCode as Unicode half-block ASCII art (crisp in terminals)."""
    b = max(0, border)
    full = qr.size + 2 * b

    def at(r: int, c: int) -> bool:
        rr, cc = r - b, c - b
        if 0 <= rr < qr.size and 0 <= cc < qr.size:
            return qr.matrix[rr][cc]
        return False

    lines: list[str] = []
    for r in range(0, full, 2):
        row_chars = []
        for c in range(full):
            top = at(r, c)
            bot = at(r + 1, c) if r + 1 < full else False
            if top and bot:
                row_chars.append("█")
            elif top:
                row_chars.append("▀")
            elif bot:
                row_chars.append("▄")
            else:
                row_chars.append(" ")
        lines.append("".join(row_chars))
    return "\n".join(lines)


def render_tk_canvas(
    canvas,
    qr_or_data: QRCode | str | bytes,
    *,
    pixel_size: int = 200,
    quiet_zone: int = 2,
    dark: str = "#0B1020",
    light: str = "#F8FAFC",
    ecc: str = "L",
) -> QRCode:
    """Draw `qr_or_data` crisply onto a Tkinter Canvas (no Pillow/qrcode deps)."""
    qr = qr_or_data if isinstance(qr_or_data, QRCode) else encode_qr(qr_or_data, ecc=ecc)
    total_modules = qr.size + 2 * quiet_zone
    mod_px = max(2, pixel_size // total_modules)
    actual_px = mod_px * total_modules
    offset = max(0, (pixel_size - actual_px) // 2)

    canvas.delete("all")
    canvas.configure(width=pixel_size, height=pixel_size, bg=light, highlightthickness=0)
    canvas.create_rectangle(0, 0, pixel_size, pixel_size, fill=light, outline="")
    for r, row in enumerate(qr.matrix):
        y0 = offset + (r + quiet_zone) * mod_px
        y1 = y0 + mod_px
        for c, is_dark in enumerate(row):
            if is_dark:
                x0 = offset + (c + quiet_zone) * mod_px
                x1 = x0 + mod_px
                canvas.create_rectangle(x0, y0, x1, y1, fill=dark, outline="")
    return qr
