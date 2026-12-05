# P75 firmware ported to the GMK68 PCB (USB 36b0:3057)

This port is a **binary patch of the P75 firmware**: the P75 code with a few small, documented patches. It was not rebuilt from source,
because the decompiled C is not recompilable. With it, the GMK68 gets the P75's VIA support (remapping, macros, lighting control from
the VIA app). Every change is listed below, and `make_port.py` checks the original bytes at each site before writing.

> **Tested on hardware (36b0:3057, 2026-12-05).** Flashed with `gmk68flash`; every key was checked with a keyboard tester.
> Read "Risks and recovery" before flashing another board.

> **AI disclaimer.** This port was developed with the help of AI (Anthropic's Claude), and so was this README. That includes
> reverse engineering both firmwares, writing the patches and the build script, and checking the results. It was tested on one
> keyboard (36b0:3057). Review the patches before you use them. Flashing modified firmware can leave a keyboard unusable, and
> you use it at your own risk.

## Files

| File | What |
|---|---|
| `make_port.py` | The build script: patches the P75 firmware, taking the GMK68 key layout and LED map from the stock GMK68 V102 firmware |
| `patch.S`, `link.ld` | The code patches (assembled with `llvm-mc`, linked at their target addresses with `ld.lld`) |

The build writes these files into the output folder you give it:

| Output | What |
|---|---|
| Update file | The firmware to flash, in the vendor format (128-byte `INGCHIPS` header + app), for `gmk68flash` or the vendor updater |
| Raw app image | Only with `--raw`: the same app without header (87,548 bytes, for 0x02027000), for SWD / INGCHIPS tools |
| VIA definition | VIA keyboard definition (JSON) for 36b0:3057 (6×16 matrix, GMK68 65% layout) |

**No prebuilt firmware.** This repository doesn't include the build output: the firmware would contain PMO's P75 code,
which isn't ours to redistribute. Build the firmware and the VIA definition yourself from the two vendor updaters, as
shown below.

To rebuild, from any folder:
```
python3 -I PATH/TO/make_port.py [--raw] P75_SOURCE GMK68_SOURCE OUTDIR
```
* **`P75_SOURCE` is the P75 firmware to patch:** PMO's P75 updater EXE, or the P75 V1.02 update file (with its header).
* **`GMK68_SOURCE` supplies the GMK68 key layout and LED map:** the MANBUMAO M68 updater EXE, or the GMK68 V102 firmware as an
  update file or raw app image.
* **`OUTDIR`** receives the update file and the VIA definition. Add **`--raw`** to also get the raw app image.
* In an updater EXE the script finds the update image it carries (128-byte `INGCHIPS` header + app). Each app must be byte-identical
  (SHA-256) to the firmware the port was made from, P75 V1.02 and GMK68 V102, otherwise the script stops. All input forms give the
  same output.
* Paths can be anything. Quote ones with spaces.

App SHA-256: `01be504c99cb8d0c1913f0b44f7111b5fa5e407f6b627e8e5b807e51c6f33c3e`.

## What was changed

The hardware of the two boards was compared from both firmwares (pin setup, peripherals, tables). They are the same PCB family:

* Both update files carry the same header project, `HS_KB_WH_V01`.
* The LED chain is the same: SPI on GPIO28, with GPIO18/27 power control.
* The USB-power detect pin is GPIO30 on both, and the battery ADC channels are the same.
* The matrix rows are identical, and so are the first 16 columns.

| # | Address | Change | Why |
|---|---|---|---|
| 1 | 0x020378BE | USB `idProduct` 0x302B → **0x3057** (VID stays 0x36B0) | Requested. The PID appears nowhere else |
| 1b | 0x02039A84, 0x0203434C | USB product string "PMO P75 Gaming Keyboard" → **"ZUOYA GMK68"**, and its entry in the string-length table | The string handler sends the length from the table at 0x02034344, not `bLength`, so both change. The shorter descriptor is zero-padded in place |
| 1c | 0x0202BC30, 0x0202BC3C, 0x0202BC48 | Bluetooth names "PMO P75 BT3/2/1" → **"GMK68 BT3/2/1"** | `ble_set_local_name` (0x0202BBDC) copies a fixed 12 bytes per channel into the advertising local name, which the GATT Device Name also reads, so the names are NUL-padded to 12 bytes |
| 1d | 0x0203C34B | Startup default Bluetooth name "Wave75" → **"GMK68"** in the compressed `.data` initialiser | The bytes are in a literal run. `make_port.py` decompresses `.data` before and after, and checks that only these bytes change |
| 2 | 0x0202850A, 0x0202853A, 0x020286A2, 0x020286AA, 0x020286B2 | Charge-status pin GPIO26 → **GPIO23** | GMK68 reads its charger status on GPIO23. The logic is otherwise identical (same code base) |
| 3 | 0x02028D9A | Keyscan column count 16 → **17** | GMK68 has a 17th column: keyscan `in_col` 2 on GPIO2. It carries Ins, Del, PgUp, PgDn and Right |
| 4 | 0x02028E08 + appended @0x0203C3D0 | Column list moved and extended with `{2, GPIO2}` | The original 16-entry list has no room after it |
| 5 | 0x0202CF84 + appended | `KEYSCAN_KeyDataToRowColIdx` → new version that folds **column 16 into row 0** ((r,16) → (0,r)) | The rest of P75 assumes a 6×16 matrix. Row 0 (P75's F-row) has no switches on the GMK68, so the 5 extra keys fit there without changing any other data structure |
| 6 | 0x020378C6 (+0x180 per layer) | **Default keymaps** rebuilt for the GMK68 layout (4 layers: Win, Mac, Win-Fn, Mac-Fn) | See "Keymap" |
| 7 | 0x020388A6 | **Key → LED map** rewritten for GMK68's 68-LED chain (taken from GMK68's own map) | Per-key lighting lands on the right keys |
| 8 | 0x020332FA + appended | **First boot does a factory reset** if P75's settings sector 0x02069000 is still erased | The settings sectors still hold GMK68 data (its 3-byte keymaps, macros), which P75 would misread. GMK68 never uses 0x02069000, so an erased sector means "first boot of the port". The stub also erases table 0xB (0x0206A000), which P75's reset skips. After that boot the sector holds data and later boots load settings normally |
| 10 | 0x020295F0 + appended | **Connection mode from saved state** instead of P75's GPIO24/25 switch: byte 0 of KV key 0xDE {mode, BT channel}, which P75 already writes when a mode switch completes | The GMK68 has no mode switch. Missing or invalid value means USB. **Safety net:** if the saved mode is wireless but the USB cable is powered at boot (VBUS, GPIO30), that boot uses USB, so the updater can always be reached by plugging in the cable |
| 11 | 0x0202CFD4 + appended | **Mode keys** hooked in front of `process_custom_keycode`: 0x7E01–0x7E03 = BT1–3, 0x7E04 = 2.4 GHz, new 0x7E32 = USB | Outside the key's mode, a press calls `FUN_0202E198(mode, channel)`, the same call P75 makes when its switch moves. Inside it, P75's own handler runs (channel change, hold to pair) |
| 12 | 0x0202E720, 0x0202E970 | **Indicator LEDs** remapped from P75's LED numbers to the GMK68 chain: BT1/BT2/BT3/2.4 GHz on Q/W/E/R, USB on Tab, and Caps Lock, Win lock, Tab, H and arrow indicators on their own keys | P75 hard-codes LED numbers; on the GMK68 they lit Ins/Tab/Q/W for the channels, and other wrong keys. `make_port.py` decodes every indicator store and checks that each one hits a known LED |
| 13 | 0x02038B34, 0x02038F42, 0x02038F9C, 0x02038FF6, 0x02038A71, 0x0202A112, 0x0202A1E0 | **Lighting-effect geometry** rebuilt for the GMK68: the 15×6 cell grid used by the reactive and ripple effects, both snake orders, the spiral and two-centre ring tables, and the Space-key test of the reactive effect (LED 74 → 61) | These tables hold P75 LED numbers by board position, so ripples started from the wrong key and spread over the wrong ones. The GMK68's 5 rows fill grid rows 0–4 with P75's column conventions. `make_port.py` checks that its snake rule reproduces P75's own tables, and that every rebuilt table covers all 68 LEDs |
| 14 | 0x02034F14 (in place) | **VIA colour conversion** (hue/saturation → RGB) replaced with QMK's `hsv_to_rgb`, same interface | **A bug in the P75 firmware itself:** the in-segment remainder is scaled 4× too far, so the mixed-in channel climbs back up in the second half of each hue segment, and some values wrap. Red near hue 255 came out magenta, green yellow, blue cyan. The new code (148 of the 190 bytes; the rest are NOPs) was checked against the reference algorithm on 327,680 inputs by interpreting its disassembly |
| 15 | 0x02036F84 + appended | **VIA rainbow switch**: `via_custom_value_command` answers a new channel-3 value, id 5, which gets and sets P75's colour-mode flag (0x200061B5: 1 = the effect's rainbow pattern, 0 = the fixed colour) and refreshes the effect | P75 only switches rainbow from the keyboard (Fn+Enter cycles 8 preset colours, then rainbow), and setting a colour in VIA turns it off with no way back in VIA. VIA's save command stores the flag with the other lighting settings |
| 16 | same hook | **Lighting changes from VIA save themselves**: every successful lighting set also marks settings table 1 (the 64-byte lighting record at 0x200061B0) dirty, which restarts the firmware's deferred save | P75 saves only when VIA sends its save command, and the flash write happens about 100 ticks later from whatever is in RAM. Changes VIA sent after that write (often the last one) were lost on replug. Repeated changes keep restarting the countdown, so a slider drag still costs one 64-byte flash record |
| 17 | same hook | **VIA reads the colour back** (channel 3, id 4): the stored RGB (0x200061B7..B9) is converted back to hue/saturation, the inverse of patch 14 | P75 doesn't answer that request, so VIA showed white (hue 0, saturation 0) after every reload. P75 keeps only RGB, which the Fn+Enter presets also set, so the conversion reports those too. Round trip within 2/256; the code was checked against a model on 362,149 colours by interpreting its disassembly |
| 18 | 0x02032642 | **Settings save retry** −20 → 99 ticks (`movw r6`), shared by all 12 settings tables | The deferred save skips a write that would overlap an LED frame (every 14 ms) and used to retry 1.2 s later, so saves often took ~5 s. Now it retries on the next tick: settings and keymap changes are stored about 1 s after the last change |
| 9 | header | Payload size, 256-byte block count, CRC16-Modbus of payload (0x3E) and of header (0x7E) recomputed | I checked both CRCs against the original P75 and GMK68 files before using them |

The image grows by 556 bytes, and all P75 code and data stay at their original addresses.

## Keymap

* **Base layers (Win L0, Mac L1)** use the GMK68 V102 factory layout:
  * Esc 1…0 - = Bksp Ins
  * Tab … \ Del
  * Caps … Enter PgUp
  * LShift … RShift ↑ PgDn
  * Ctrl Win Alt Space RAlt Fn RCtrl ← ↓ →
* **The Fn layers (L2, L3) have P75's Fn functions**, placed by key identity (e.g. P75's Fn+A is now on the GMK68's A). On top of that:
  * Fn+Esc = \`.
  * Fn+1…= = F1…F12, because the GMK68 has no F-row.
  * Fn+Del held for about 3 s = P75 factory reset (custom keycode 0x7E00).
* **Connection mode keys (Fn layers):** Fn+Q/W/E = Bluetooth 1/2/3, Fn+R = 2.4 GHz, Fn+Tab = wired. In Bluetooth, hold Fn+Q/W/E for about 3 s to pair that channel, and hold Fn+R in 2.4 GHz mode to pair (P75's behaviour). The chosen mode is remembered across power cycles; with the cable plugged in at power-up the keyboard starts wired.
* **Not carried over:** P75's Fn+F-row media keys.
* **Everything can be changed in VIA.** Load the VIA definition from the build's output folder:
  1. In VIA, open Settings and enable "Show Design tab".
  2. On the Design tab, load the file.
  3. VIA then recognises the keyboard as 36b0:3057.
  * **Lighting in VIA** uses a custom menu (Lighting → Backlight): brightness 0–90, the P75's 21 effects (names from PMO's P75 VIA file), speed 0–9, a Rainbow switch (patch 15; hidden for Off, Mix and Flower, which have no fixed-colour mode), and colour (hidden while Rainbow is on). It talks to
    the firmware's lighting channel 3. VIA's built-in `qmk_rgblight` menu (channel 2, ids 0x80–0x83) is ignored by this firmware, so an
    older copy of the JSON shows lighting controls that do nothing: load the new file again.

## Limitations

* **PENDING (open as of 2026-12-05): the last lighting change is sometimes still lost on replug.** It happens less often since
  patches 16 (every VIA lighting set restarts the save countdown) and 18 (save retried on the next tick instead of 1.2 s later),
  but it happens. Known so far:
  * The save path itself checks out: table 1 is the 64-byte record at 0x200061B0, appended to the 0x0206B000 sector by
    `settings_save_table(1)`. The loader scan stops at 32 consecutive 0xFF bytes, which the record never contains.
  * The write waits ~100 ticks after the last change and is skipped while an LED frame is being sent (`FUN_0202E6C8`).
  * VIA's own traffic couldn't be captured (usbmon needs root).
  * Next steps: capture VIA's traffic (`sudo modprobe usbmon`) during a failing change. Check whether something else writes
    0x200061B0..EF after the save, or whether `settings_save_table` returns an error that only restarts the countdown. Count
    the main-loop calls of `FUN_02032624`: it also runs from `FUN_0202C5A8` on every pass, so "100 ticks" may not be 1 s.
    Also consider writing through on VIA's save command (0x09) instead of deferring.
* **Wireless status.** Tested on your keyboard on 2026-12-05: switching between BT1–3, pairing on BT1, and 2.4 GHz with the GMK68's own dongle all work,
  and the indicator LEDs light the right keys.
* **The updater's reboot command (0xA3) hangs the firmware.** It acknowledges the command, then stops without resetting: USB stays enumerated,
  but keys (wired and wireless) and host commands are dead until the cable is replugged. Reproduced twice, with and without VIA writes before
  it. The cause (the platform reset call or the port) isn't known, so `gmk68flash` no longer offers the command. Flashing uses the jump to
  the bootloader (0xC0), which has always worked.
* **P75's rotary encoder (GPIO5/6)** is still configured. If the GMK68 has no knob there, it does nothing (pins pulled up).
* **The 5 right-column keys can't wake the board from sleep or USB suspend.** P75's sleep pin tables list only its own 16 columns.
  The rest of the keys wake it normally.
* **Lighting:** P75 drives 80 LEDs and GMK68 has 68; the extra data falls off the end of the chain. Per-key mapping and the
  position-based effects (patch 13) follow the GMK68 layout. P75's extra light zones (LEDs 80–161, which the GMK68 doesn't have) are left as they are.
* **Battery:** the voltage-to-percent curve is P75's (same ADC channels; the divider is assumed equal).
* **Names:** the USB product string is "ZUOYA GMK68" (patch 1b). The Bluetooth names are "GMK68 BT1–3" (patch 1c).

## Risks and recovery (read before flashing)

* **Hardware revision.** Everything about the GMK68 hardware was derived from `GMK68_V102` firmware, which is USB **36b0:3013** ("MANBUMAO M68").
  Your board is **36b0:3057**. If that is a different PCB revision (different pins), the port can misbehave. The likely result is
  dead keys or LEDs, not damage: P75 only drives GPIO18/27 as outputs (LED power, same as GMK68), and everything else it sets up is an input.
* **The bootloader can only be entered from a running app.** Neither firmware has a key-held-at-boot path into the USB bootloader
  (0x02078000, PID 0x33FF); the vendor updater asks the running firmware to jump there.
  * The port keeps that updater channel (same `[CMD]`/`[Transport]` code as stock) and reports **36b0:3057**. So if it boots far enough
    to show up on USB, your board's vendor updater should still find it and can flash stock firmware back.
  * If it crashes before USB comes up, recovery needs the chip's ROM download mode (UART/boot pin) or SWD. Only flash if you have
    the stock 3057 updater/firmware, and ideally a way into SWD or ROM download mode.
* **Settings are wiped.** The first boot erases the settings sectors (0x02069000–0x02075FFF), including the GMK68's stored keymaps
  and macros. After going back to stock firmware, run its factory reset, because stock may misread P75's data.
* **The updater has not been tried with this file.** The vendor updater may check things other than the header (which was rebuilt in the same format).

## TODO

* **Windows version (to be worked on).** The firmware itself doesn't depend on the host OS. VIA and the vendor updater already
  work on Windows. But the build and flashing tools have only been used on Linux: `make_port.py` needs Python and LLVM
  (`llvm-mc`, `ld.lld`, `llvm-objcopy`, `llvm-objdump`), and `gmk68flash` is Linux-only for now. Windows support for both is
  planned.
* **The pending lighting-save issue** (see Limitations).

## License

The scripts, patches and documentation in this repository are released under the MIT license (see `LICENSE`). The license
doesn't cover the vendor firmware the build reads and patches: the P75 firmware (PMO) and the GMK68 V102 firmware (MANBUMAO).
They, and anything built from them, remain their owners' property.
