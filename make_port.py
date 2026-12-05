"""Build the P75 firmware port for the GMK68 PCB (USB 36b0:3057).

Usage: python3 -I make_port.py [--raw] <P75 source> <GMK68 source> <outdir>
  e.g. python3 -I make_port.py p75-2026514.exe "MANBUMAO M68-机械键盘-V102.exe" out

Writes the update file (128-byte INGCHIPS header + app, the file to flash) and the VIA definition into <outdir>.
--raw also writes the app image without header (for 0x02027000; for SWD / INGCHIPS tools).

P75 source:   PMO's P75 updater (p75-2026514.exe) or the P75 update file (P75_with_header.bin).
GMK68 source: the MANBUMAO M68 updater (MANBUMAO M68-机械键盘-V102.exe), the GMK68 V102 update file or its
              raw app image. It provides the GMK68 key layout and LED map.
An updater EXE is searched for the update image it carries (128-byte INGCHIPS header + app). Either way the
app must be byte-identical (SHA-256) to the firmware this port was made from: P75 V1.02, GMK68 V102.

Needs llvm-mc and ld.lld (LLVM) on PATH to assemble patch.S.
Every patch site is checked against the original P75 bytes before it is written.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = 0x02027000
P75_SHA256 = '0a37ef03df3b863b4e18584184c17a1f4cb8e038dec34898bc19ac97722d945b'
NEW_PID = 0x3057

GMK68_SHA256 = 'e4b3b36b09002976e4ce0d95f3367fa5de256bc04f4940fde79a73e38be3f5b9'   # GMK68 V102 app


def load_firmware(path, app_sha, name, need_header):
    """Return (header or None, app) from an updater EXE, an update file (INGCHIPS header + app) or a raw app."""
    data = open(path, 'rb').read()
    cands = []
    if data[:2] == b'MZ' or data[:8] == b'INGCHIPS':      # updater EXE / update file: INGCHIPS header + app
        i = data.find(b'INGCHIPS')
        while i >= 0:
            h = data[i:i + 128]
            load, size = int.from_bytes(h[0x6A:0x6E], 'little'), int.from_bytes(h[0x6E:0x72], 'little')
            if len(h) == 128 and load == BASE and 0 < size <= len(data) - i - 128:
                cands.append((h, data[i + 128:i + 128 + size]))
            i = data.find(b'INGCHIPS', i + 1)
    elif not need_header:
        cands.append((None, data))                       # raw app image
    match = [c for c in cands if hashlib.sha256(c[1]).hexdigest() == app_sha]
    if not match:
        sys.exit('%s: no %s firmware found (%d candidate image(s), none with the expected SHA-256)%s'
                 % (path, name, len(cands), '; it needs the update header too' if need_header and not cands else ''))
    where = 'extracted from %s' % os.path.basename(path) if data[:2] == b'MZ' else 'read from %s' % os.path.basename(path)
    print('%s firmware %s (%d bytes app)' % (name, where, len(match[0][1])))
    return match[0]


ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                             epilog='See the module docstring / README for details.')
ap.add_argument('p75_source', help="PMO's P75 updater EXE, or the P75 V1.02 update file (with header)")
ap.add_argument('gmk68_source', help='the MANBUMAO M68 updater EXE, or the GMK68 V102 update file or raw app image')
ap.add_argument('outdir', help='output folder')
ap.add_argument('--raw', action='store_true',
                help='also write the app image without header (for 0x02027000, for SWD / INGCHIPS tools)')
args = ap.parse_args()
p75_in, gmk_in, outdir = args.p75_source, args.gmk68_source, args.outdir
p75_header, p75_app = load_firmware(p75_in, P75_SHA256, 'P75 V1.02', True)
gmk = load_firmware(gmk_in, GMK68_SHA256, 'GMK68 V102', False)[1]
img = bytearray(p75_app)
orig_len = len(img)


def patch(addr, old, new, what):
    o = addr - BASE
    if bytes(img[o:o + len(old)]) != old:
        sys.exit('unexpected bytes at 0x%08x (%s): %s' % (addr, what, img[o:o + len(old)].hex()))
    img[o:o + len(new)] = new
    print('  0x%08x  %-48s %s -> %s' % (addr, what, old.hex()[:24], new.hex()[:24]))


print('data patches:')
# 1. USB device descriptor: PID 0x302B -> 0x3057 (VID 0x36B0 unchanged)
patch(0x020378BE, b'\x2b\x30', NEW_PID.to_bytes(2, 'little'), 'USB idProduct 0x302B -> 0x%04X' % NEW_PID)

# 1b. USB product string (string index 2): "PMO P75 Gaming Keyboard" -> "ZUOYA GMK68".
#     The GET_DESCRIPTOR(string) handler (usb_handle_setup, 0x02033E1C) sends the length from the table at
#     0x02034344 (one u32 per string index), not bLength, so both the descriptor and its table entry change.
#     The new descriptor is shorter; the rest of the old one is zeroed and never sent.
OLD_PRODUCT, NEW_PRODUCT = 'PMO P75 Gaming Keyboard', 'ZUOYA GMK68'
old_sd = bytes([2 + 2 * len(OLD_PRODUCT), 3]) + OLD_PRODUCT.encode('utf-16-le')
new_sd = bytes([2 + 2 * len(NEW_PRODUCT), 3]) + NEW_PRODUCT.encode('utf-16-le')
assert len(new_sd) <= len(old_sd)
patch(0x02039A84, old_sd, new_sd.ljust(len(old_sd), b'\0'), 'USB product string -> "%s"' % NEW_PRODUCT)
patch(0x0203434C, len(old_sd).to_bytes(4, 'little'), len(new_sd).to_bytes(4, 'little'), 'product string length table entry')

# 1c. Bluetooth names. ble_set_local_name (0x0202BBDC) copies one 12-byte table entry per BT channel
#     (0x0202BC30 = BT3, 0x0202BC3C = BT2, 0x0202BC48 = BT1) into the advertising "complete local name"
#     (AD type 0x09, AD length 0x0D); the GATT Device Name reads the same buffer. The length is fixed by code,
#     so new names are NUL-padded to 12 bytes.
for a, ch in ((0x0202BC30, 3), (0x0202BC3C, 2), (0x0202BC48, 1)):
    patch(a, b'PMO P75 BT%d\0' % ch, (b'GMK68 BT%d' % ch).ljust(12, b'\0'), 'BLE name BT%d -> "GMK68 BT%d"' % (ch, ch))


def ramdata(image):
    """Decompress .data (__scatterload RLE, 0x0203C2F8 -> 0x200061A0, 0x470 bytes), as tools/mkram_p75.py."""
    src, d, i = image[0x0203C2F8 - BASE:], bytearray(), 0
    while len(d) < 0x470:
        t = src[i]; i += 1
        lit = t & 15 or src[i]
        i += 0 if t & 15 else 1
        run = t >> 4 or src[i]
        i += 0 if t >> 4 else 1
        d += src[i:i + lit - 1]; i += lit - 1
        d += bytes(run - 1)
    return bytes(d[:0x470])


# 1d. Startup default advertising name "Wave75" in the compressed .data initialiser (RAM 0x20006271, AD length 7).
#     It sits in a literal run, so the 6 bytes can be replaced in place; the check below proves that only those
#     6 bytes of the decompressed .data change.
before = ramdata(img)
patch(0x0203C34B, b'Wave75', b'GMK68\0', 'default BLE name "Wave75" -> "GMK68" (.data)')
after = ramdata(img)
changed = [i for i in range(0x470) if before[i] != after[i]]
assert [0x200061A0 + i for i in (changed[0], changed[-1])] == [0x20006271, 0x20006276] and len(changed) <= 6, changed

# 2. Charge-status input: P75 uses GPIO26, the GMK68 uses GPIO23 ("movs r0,#26" -> "movs r0,#23")
for a, use in ((0x0202850A, 'GIO_ReadValue'), (0x0202853A, 'GIO_ReadValue'), (0x020286A2, 'PINCTRL_SetPadMux'),
               (0x020286AA, 'GIO_SetDirection'), (0x020286B2, 'PINCTRL_Pull')):
    patch(a, b'\x1a\x20', b'\x17\x20', 'charge pin 26 -> 23 (%s)' % use)

# 3. Keyscan: 17 hardware columns (P75 list + in_col 2/GPIO2), list moved to the appended area
patch(0x02028D9A, b'\x10\x21', b'\x11\x21', 'keyscan column count 16 -> 17')
patch(0x02028E08, (0x02038886).to_bytes(4, 'little'), (0x0203C3D0).to_bytes(4, 'little'),
      'keyscan column list -> gmk68_col_list')

# ---- GMK68 layout --------------------------------------------------------------------------
# GMK68 logical matrix positions (from the GMK68 V102 default keymap) and its LED indices
# (from key_to_led_index_map @0x020433E2). The 17th column (col 16) is folded into row 0.
B = 0x02027000
gk = gmk[0x020424FE - B:0x020424FE - B + 0x180]
gled = gmk[0x020433E2 - B:0x020433E2 - B + 0x80]
MOD = {0x01: 0xE0, 0x02: 0xE1, 0x04: 0xE2, 0x08: 0xE3, 0x10: 0xE4, 0x20: 0xE5, 0x40: 0xE6, 0x80: 0xE7}


def p75pos(r, c):
    return (0, r) if c == 16 else (r, c)


gkeys = {}   # p75 (r,c) -> base QMK keycode
gleds = {}   # p75 (r,c) -> LED index
for r in range(6):
    for c in range(17):
        t, m, k = gk[(r * 18 + c) * 3:(r * 18 + c) * 3 + 3]
        if t == 0x10 and (k or m):
            code = k if k else MOD[m]
        elif t == 0x50:
            code = 'FN'
        else:
            continue
        gkeys[p75pos(r, c)] = code
        if gled[r * 18 + c] != 0xFF:
            gleds[p75pos(r, c)] = gled[r * 18 + c]
assert len(gkeys) == 68 and len(gleds) == 68, (len(gkeys), len(gleds))

# 4. Default keymaps (4 layers x 6 x 16, QMK 16-bit big-endian @0x020378C6):
#    L0 Win base, L1 Mac base, L2 Win Fn, L3 Mac Fn; layer stride 0x180.
KM = 0x020378C6
p75 = [[[int.from_bytes(img[KM - BASE + L * 0x180 + (r * 16 + c) * 2:][:2], 'big') for c in range(16)]
        for r in range(6)] for L in range(4)]
where = {}
for r in range(6):
    for c in range(16):
        where.setdefault(p75[0][r][c], (r, c))
new = [[[0] * 16 for _ in range(6)] for _ in range(4)]
# keep P75's encoder events (vol down/up at (5,3)/(5,4), encoder click at (0,14)); harmless without a knob
for (r, c) in ((5, 3), (5, 4), (0, 14)):
    for L in range(4):
        new[L][r][c] = p75[L][r][c]
for pos, code in gkeys.items():
    src = where.get(0x5222 if code == 'FN' else code)
    for L in range(4):
        new[L][pos[0]][pos[1]] = p75[L][src[0]][src[1]] if src else code
# 65%: Fn+Esc = `, Fn+1..= = F1..F12 (P75 has a separate F-row for these)
for L in (2, 3):
    new[L][1][0] = 0x0035
    for i in range(12):
        new[L][1][1 + i] = 0x003A + i
# connection mode keys on both Fn layers (handled by gmk68_custom_key in patch.S):
#   Fn+Tab = USB (0x7E32), Fn+Q/W/E = Bluetooth 1-3 (0x7E01-0x7E03), Fn+R = 2.4 GHz (0x7E04)
MODE_KEYS = {(2, 0): 0x7E32, (2, 1): 0x7E01, (2, 2): 0x7E02, (2, 3): 0x7E03, (2, 4): 0x7E04}
for L in (2, 3):
    for (r, c), kc in MODE_KEYS.items():
        assert new[L][r][c] == new[0][r][c], 'Fn layer key at %r is not a pass-through' % ((r, c),)
        new[L][r][c] = kc
# each layer is 0xC0 bytes of keycodes followed by 0xC0 bytes of zero padding (stride 0x180)
for L in range(4):
    a = KM + L * 0x180
    assert img[a - BASE + 0xC0:a - BASE + 0x180] == bytes(0xC0)
    km_bytes = b''.join(v.to_bytes(2, 'big') for row in new[L] for v in row)
    patch(a, bytes(img[a - BASE:a - BASE + 0xC0]), km_bytes,
          'default keymap layer %d (%s)' % (L, ('Win base', 'Mac base', 'Win Fn', 'Mac Fn')[L]))

# 5. Key -> LED index map (6 x 16 @0x020388A6, 0xFF = none): GMK68 LED chain order
LM = 0x020388A6
lm = bytearray([0xFF] * 96)
for (r, c), i in gleds.items():
    lm[r * 16 + c] = i
patch(LM, bytes(img[LM - BASE:LM - BASE + 96]), bytes(lm), 'key->LED map (68 LEDs, GMK68 order)')

# 5b. Indicator LEDs. P75 hard-codes LED numbers of its 80-LED chain for status indicators; on the GMK68's
#     68-LED chain they land on the wrong keys. New LED numbers follow the key (GMK68 LED map above), except the
#     connection indicators, which follow the new mode keys (Fn+Q/W/E = BT1-3, Fn+R = 2.4 GHz, Fn+Tab = USB).
#     P75 LED -> GMK68 LED
IND_LED = {14: 16, 15: 17, 16: 18, 17: 19,   # BT1/BT2/BT3/2.4 GHz: P75 keys 1-4 -> Q W E R
           28: 15,                           # Tab
           43: 30,                           # Caps Lock indicator
           49: 36,                           # H
           69: 56, 72: 59, 77: 65, 79: 67}   # Up, Win (lock), Left (+Down via 16-bit stores: 78 -> 66), Right
# (a) mode indicator (FUN_0202E970): "movs r7, #led" per mode; USB was LED 18 (P75 key 5) -> Tab (15)
for a, old, new in ((0x0202E9A8, 15, 17), (0x0202E9B0, 17, 19), (0x0202E9B4, 18, 15),
                    (0x0202E9BC, 14, 16), (0x0202E9C4, 16, 18), (0x0202E9CC, 14, 16)):
    patch(a, bytes([old, 0x27]), bytes([new, 0x27]), 'mode indicator LED %d -> %d' % (old, new))
# (b) status indicators (FUN_0202E720): STRB.W/STRH.W [r4, #imm12] with r4 = 0x2000804C and the
#     R/G/B buffers at +0x31/+0xD3/+0x175. Linear sweep of the function body (its literal pool starts at
#     0x0202E964); every store into a buffer must hit a known indicator LED.
LED_BUF = (0x31, 0xD3, 0x175)
found = set()
a = 0x0202E720
while a < 0x0202E964:
    h1 = int.from_bytes(img[a - BASE:a - BASE + 2], 'little')
    if h1 >> 11 not in (0b11101, 0b11110, 0b11111):
        a += 2
        continue
    h2 = int.from_bytes(img[a - BASE + 2:a - BASE + 4], 'little')
    if h1 in (0xF884, 0xF8A4):                  # strb.w / strh.w Rt, [r4, #imm12]
        off = h2 & 0xFFF
        for base in LED_BUF:
            led = off - base
            if 0 <= led < 0x50:
                assert led in IND_LED, 'unexpected indicator LED %d at 0x%08x' % (led, a)
                found.add(led)
                h2n = (h2 & 0xF000) | (base + IND_LED[led])
                patch(a, bytes(img[a - BASE:a - BASE + 4]),
                      h1.to_bytes(2, 'little') + h2n.to_bytes(2, 'little'),
                      '%s indicator LED %d -> %d' % ('strh' if h1 == 0xF8A4 else 'strb', led, IND_LED[led]))
    a += 4
assert found == set(IND_LED), sorted(found)

# 5c. Lighting-effect geometry. Position-based effects (reactive/ripple, snake, rings, spiral) don't use the
#     key->LED map: they use a 15-column x 6-row cell grid (column-major @0x02038B34, 0xFF = empty cell) and
#     orderings derived from it, all holding P75 LED numbers. Rebuilt for the GMK68 with the same cell
#     conventions (P75's own rows use the same column per key: Enter at 13, gap after LShift, ...). The GMK68's
#     5 rows go in grid rows 0-4, so the ring/spiral centres (cells (7,2), (4,2), (10,2)) sit mid-board.
GRID = 0x02038B34


def tab(a, n):
    return list(img[a - BASE:a - BASE + n])


p75grid = tab(GRID, 90)
p75cell = {p75grid[c * 6 + r]: (c, r) for c in range(15) for r in range(6) if p75grid[c * 6 + r] != 0xFF}
assert sorted(p75cell) == list(range(80))
G_ROWS = [   # base keycodes left to right per grid column; None = empty cell
    [0x29] + list(range(0x1E, 0x28)) + [0x2D, 0x2E, 0x2A, 0x49],                         # Esc 1..0 - = Bksp Ins
    [0x2B, 0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13, 0x2F, 0x30, 0x31, 0x4C],  # Tab..\ Del
    [0x39, 0x04, 0x16, 0x07, 0x09, 0x0A, 0x0B, 0x0D, 0x0E, 0x0F, 0x33, 0x34, None, 0x28, 0x4B],  # Caps..' Enter PgUp
    [0xE1, None, 0x1D, 0x1B, 0x06, 0x19, 0x05, 0x11, 0x10, 0x36, 0x37, 0x38, 0xE5, 0x52, 0x4E],  # LShift..RShift Up PgDn
    [0xE0, 0xE3, 0xE2, None, None, None, 0x2C, None, None, 0xE6, 'FN', 0xE4, 0x50, 0x51, 0x4F],  # Ctrl Win Alt Space RAlt Fn RCtrl arrows
]
led_of = {code: gleds[pos] for pos, code in gkeys.items()}
assert len(led_of) == 68
gcell = {}                                             # (col,row) -> GMK68 LED
for r, row in enumerate(G_ROWS):
    for c, code in enumerate(row):
        if code is not None:
            gcell[(c, r)] = led_of.pop(code)
assert not led_of, 'keys missing from the effect grid: %r' % led_of
ggrid = [gcell.get((c, r), 0xFF) for c in range(15) for r in range(6)]
patch(GRID, bytes(p75grid), bytes(ggrid), 'effect cell grid 15x6 (68 LEDs)')


def snake(grid, bottom_up):
    rows = []
    for r in range(6):
        leds = [grid[c * 6 + r] for c in range(15) if grid[c * 6 + r] != 0xFF]
        if r % 2 == 0:
            leds.reverse()
        rows.append(leds + [0xFF] * (15 - len(leds)))
    return [v for row in (rows[::-1] if bottom_up else rows) for v in row]


for a, up in ((0x02038F9C, False), (0x02038F42, True)):
    assert snake(p75grid, up) == tab(a, 90), 'snake rule does not reproduce P75 table 0x%08x' % a
    patch(a, bytes(tab(a, 90)), bytes(snake(ggrid, up)), 'effect snake order (%s)' % ('bottom-up' if up else 'top-down'))


def ring_table(a, ngroups, width):
    # Groups of cells painted together (rings). Keep every P75 cell the GMK68 also has; a GMK68 cell P75 lacks
    # joins the group(s) of its nearest P75 cell. Order inside a group doesn't matter (one colour per group).
    old = tab(a, ngroups * width)
    groups = [[p75cell[v] for v in old[g * width:(g + 1) * width] if v != 0xFF] for g in range(ngroups)]
    present = {cell for g in groups for cell in g}
    out = [[cell for cell in g if cell in gcell] for g in groups]
    for cell in sorted(set(gcell) - present):
        near = min(present & set(gcell), key=lambda q: ((q[0] - cell[0]) ** 2 + (q[1] - cell[1]) ** 2, q))
        for g, grp in zip(groups, out):
            if near in g:
                grp.append(cell)
    flat = []
    for grp in out:
        assert len(grp) <= width, 'ring group overflow at 0x%08x' % a
        flat += [gcell[cell] for cell in grp] + [0xFF] * (width - len(grp))
    assert set(flat) - {0xFF} == set(range(68)), 'ring table 0x%08x does not cover every LED' % a
    return old, flat


for a, n, w, what in ((0x02038FF6, 9, 12, 'spiral rings around (7,2)'), (0x02038A71, 12, 14, 'rings around (4,2)/(10,2)')):
    old, flat = ring_table(a, n, w)
    patch(a, bytes(old), bytes(flat), 'effect ' + what)

# The reactive effect gives Space a special role (press toggles its colour mode; the gradient effect cycles
# Space's colour). P75 tests LED 74 (0x4A, its Space); the GMK68's Space is LED 61.
G_SPACE = gcell[(6, 4)]
assert G_SPACE == 61
for a, old in ((0x0202A112, 0x284A), (0x0202A1E0, 0x2F4A)):           # cmp r0,#0x4a / cmp r7,#0x4a
    patch(a, old.to_bytes(2, 'little'), ((old & 0xFF00) | G_SPACE).to_bytes(2, 'little'), 'effect Space LED 74 -> %d' % G_SPACE)

# 5d. Settings save retry. The deferred save (FUN_02032624) writes a dirty table ~100 ticks after the last change,
#     but not while an LED frame is going out (FUN_0202E6C8: frame every 14 ms, write allowed only in the gap).
#     When it hits a frame it reloads the counter with -20 (0xFFEC), i.e. retries 120 ticks (1.2 s) later, so
#     saves often took ~5 s. One shared "movw r6, #0xffec" feeds all 12 tables: 99 retries on the next tick.
patch(0x02032642, bytes.fromhex('4ff6ec76'), bytes.fromhex('40f26306'), 'settings save retry 0xFFEC (-20) -> 99')

# 6. Code patches (patch.S)
HSV_LEN = 190        # P75's HSV->RGB (0x02034F14), replaced in place by gmk68_hsv_to_rgb
HSV_SHA = 'f30399347b579795'
print('code patches:')
with tempfile.TemporaryDirectory() as td:
    obj, elf = os.path.join(td, 'p.o'), os.path.join(td, 'p.elf')
    subprocess.run(['llvm-mc', '-triple=thumbv7em-none-eabi', '-mcpu=cortex-m4', '-filetype=obj',
                    os.path.join(HERE, 'patch.S'), '-o', obj], check=True)
    subprocess.run(['ld.lld', '-T', os.path.join(HERE, 'link.ld'), obj, '-o', elf], check=True,
                   stderr=subprocess.DEVNULL)
    # every call into the original image or the platform ROM must stay a Thumb BL, never a BLX (ARM state)
    dis = subprocess.run(['llvm-objdump', '-d', elf], check=True, capture_output=True, text=True).stdout
    assert '\tblx\t' not in dis, 'patch code contains a BLX'
    secs = {}
    for name, addr, old in (('.p_keydata', 0x0202CF84, bytes.fromhex('b1f5806f')),
                            ('.p_profile', 0x020332FA, bytes.fromhex('fef7b3fd')),
                            ('.p_mode', 0x020295F0, bytes.fromhex('f8b50024')),
                            ('.p_custkey', 0x0202CFD4, bytes.fromhex('b0b5a0f5fc41')),
                            ('.p_vialight', 0x02036F84, bytes.fromhex('4278022a')),
                            ('.p_hsv', 0x02034F14, bytes(img[0x02034F14 - BASE:0x02034F14 - BASE + HSV_LEN])),
                            ('.append', 0x0203C3D0, None)):
        out = os.path.join(td, name[1:] + '.bin')
        subprocess.run(['llvm-objcopy', '-O', 'binary', '--only-section=' + name, elf, out], check=True)
        data = open(out, 'rb').read()
        if name == '.p_hsv':   # replaced in place: original must be intact, rest of its 190 bytes -> nop
            assert hashlib.sha256(old).hexdigest().startswith(HSV_SHA) and len(data) <= HSV_LEN, len(data)
            data += b'\x00\xbf' * ((HSV_LEN - len(data)) // 2)
        if old is None:
            assert addr - BASE == len(img)
            img += data
            print('  0x%08x  %-48s %d bytes' % (addr, 'appended: columns, keydata, first boot, mode, VIA', len(data)))
        else:
            patch(addr, old, data, {'.p_keydata': 'KEYSCAN_KeyDataToRowColIdx -> b.w remap',
                                    '.p_profile': 'settings_load_all call -> first-boot check',
                                    '.p_mode': 'mode reader -> saved mode (KV 0xDE)',
                                    '.p_custkey': 'process_custom_keycode -> mode-key hook',
                                    '.p_hsv': 'VIA colour HSV->RGB -> QMK hsv_to_rgb',
                                    '.p_vialight': 'via_custom_value_command -> rainbow id hook'}[name])
while len(img) % 4:
    img.append(0xFF)

# ---- outputs ---------------------------------------------------------------------------------
os.makedirs(outdir, exist_ok=True)
app_out = os.path.join(outdir, 'P75_GMK68_3057_app_0x02027000.bin')
if args.raw:
    open(app_out, 'wb').write(img)


def crc16_modbus(d):
    c = 0xFFFF
    for x in d:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return c


hdr = bytearray(p75_header)
assert crc16_modbus(hdr[:0x7E]) == int.from_bytes(hdr[0x7E:0x80], 'big'), 'unknown header format'
hdr[0x3E:0x40] = crc16_modbus(img).to_bytes(2, 'big')            # payload CRC16-Modbus (BE)
hdr[0x44:0x46] = ((len(img) + 255) // 256).to_bytes(2, 'little')  # 256-byte block count
assert int.from_bytes(hdr[0x6A:0x6E], 'little') == BASE            # load address
hdr[0x6E:0x72] = len(img).to_bytes(4, 'little')                   # payload size
hdr[0x7E:0x80] = crc16_modbus(hdr[:0x7E]).to_bytes(2, 'big')      # header CRC16-Modbus (BE)
full_out = os.path.join(outdir, 'P75_GMK68_3057_with_header.bin')
open(full_out, 'wb').write(bytes(hdr) + bytes(img))

# VIA definition (load it in VIA: Settings -> "Show Design tab", then Design -> Load)
NAMES = {0x29: 'Esc', 0x2A: 'Backspace', 0x2B: 'Tab', 0x39: 'Caps Lock', 0x28: 'Enter', 0x2C: '',
         0x49: 'Ins', 0x4C: 'Del', 0x4B: 'PgUp', 0x4E: 'PgDn', 0x52: '↑', 0x50: '←', 0x51: '↓',
         0x4F: '→', 0xE0: 'Ctrl', 0xE1: 'Shift', 0xE2: 'Alt', 0xE3: 'Win', 0xE4: 'Ctrl', 0xE5: 'Shift',
         0xE6: 'Alt', 'FN': 'Fn'}
rows = [
    [((1, c), 1) for c in range(13)] + [((1, 13), 2), ((0, 1), 1)],
    [((2, 0), 1.5)] + [((2, c), 1) for c in range(1, 13)] + [((2, 13), 1.5), ((0, 2), 1)],
    [((3, 0), 1.75)] + [((3, c), 1) for c in range(1, 12)] + [((3, 13), 2.25), ((0, 3), 1)],
    [((4, 0), 2.25)] + [((4, c), 1) for c in range(2, 12)] + [((4, 13), 1.75), ((4, 15), 1), ((0, 4), 1)],
    [((5, 0), 1.25), ((5, 1), 1.25), ((5, 2), 1.25), ((5, 5), 6.25), ((5, 10), 1), ((5, 12), 1), ((5, 13), 1),
     ((5, 14), 1), ((5, 15), 1), ((0, 5), 1)],
]
kle = []
for row in rows:
    line = []
    for (r, c), w in row:
        assert (r, c) in gkeys, (r, c)
        if w != 1:
            line.append({'w': w})
        line.append('%d,%d' % (r, c))
    kle.append(line)
assert sum(len([x for x in l if isinstance(x, str)]) for l in kle) == 68
# Effect names 0-20 from PMO's own VIA definition for the P75 (pmo-p75-gaming-keyboard.json)
BL_EFFECTS = [
             'BL_OFF_MODE',
             'BL_WAVE_MODE',
             'BL_MIX_MODE',
             'BL_BREATH_MODE',
             'BL_LIGHT_MODE',
             'BL_ONE_KEY_MODE',
             'BL_RIPPLE_MODE',
             'BL_BIG_WINDMILL_MODE',
             'BL_LENGTHWAYS_WAVE_MODE',
             'BL_SNAKE_MODE',
             'BL_SPRING_MODE',
             'BL_WING_MODE',
             'BL_FLOWER_MODE',
             'BL_RAIN_MODE',
             'BL_RIPPLE_KEY_MODE',
             'BL_LASER_MODE',
             'BL_SHRINK_MODE',
             'BL_DOUBLE_DRAGON_MODE',
             'BL_CROSS_MODE',
             'BL_DOUBLE_SPRING_MODE',
             'BL_RIPPLE_OFF_MODE',
]


def effect_label(name):   # BL_BIG_WINDMILL_MODE -> "Big Windmill"
    assert name.startswith('BL_') and name.endswith('_MODE'), name
    return name[3:-5].replace('_', ' ').title()


via = {
    'name': 'Zuoya GMK68',
    'vendorId': '0x36B0',
    'productId': '0x%04X' % NEW_PID,
    'matrix': {'rows': 6, 'cols': 16},
    'keycodes': ['qmk_lighting'],
    # P75's VIA lighting handler (via_custom_value_command, 0x02036F84) answers channel 3 = per-key backlight with
    # value ids 1 brightness (0-90), 2 effect (0 = off, 1-20), 3 speed (0-9), 4 colour (hue, sat). VIA's built-in
    # qmk_rgblight menu uses channel 2 / ids 0x80-0x83, which the firmware ignores, so the menu is custom.
    # (Channel 2 ids 1-4 is P75's second light zone, absent on the GMK68.)
    'menus': [{'label': 'Lighting', 'content': [{'label': 'Backlight', 'content': [
        {'label': 'Brightness', 'type': 'range', 'options': [0, 90], 'content': ['id_gmk68_brightness', 3, 1]},
        {'label': 'Effect', 'type': 'dropdown', 'content': ['id_gmk68_effect', 3, 2],
         'options': [[effect_label(name), i] for i, name in enumerate(BL_EFFECTS)]},
        {'showIf': '{id_gmk68_effect} != 0', 'label': 'Effect Speed', 'type': 'range', 'options': [0, 9],
         'content': ['id_gmk68_effect_speed', 3, 3]},
        # value id 5 = rainbow flag, added by gmk68_via_lighting (patch.S). Off, Mix and Flower don't use it.
        {'showIf': '{id_gmk68_effect} != 0 && {id_gmk68_effect} != 2 && {id_gmk68_effect} != 12', 'label': 'Rainbow',
         'type': 'toggle', 'content': ['id_gmk68_rainbow', 3, 5]},
        {'showIf': '{id_gmk68_effect} != 0 && {id_gmk68_effect} != 2 && {id_gmk68_effect} != 12 && {id_gmk68_rainbow} == 0',
         'label': 'Color', 'type': 'color', 'content': ['id_gmk68_color', 3, 4]},
    ]}]}],
    'layouts': {'keymap': kle},
}
json.dump(via, open(os.path.join(outdir, 'gmk68_p75_via.json'), 'w'), indent=2)

print()
if args.raw:
    print('app image  : %s (%d bytes, was %d)' % (app_out, len(img), orig_len))
print('update file: %s (payload CRC 0x%04X, header CRC 0x%04X)' % (full_out, crc16_modbus(img),
                                                                  crc16_modbus(hdr[:0x7E])))
print('sha256 app :', hashlib.sha256(img).hexdigest())
