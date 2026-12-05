/*
 * Code patches that make the P75 firmware run on the GMK68 PCB.
 * Assembled with llvm-mc and linked at fixed addresses by link.ld; make_port.py
 * copies each output section into the P75 image at its link address.
 */
        .syntax unified
        .arch   armv7e-m
        .cpu    cortex-m4
        .thumb

/* ---- 0x0202CF84: KEYSCAN_KeyDataToRowColIdx -> jump to the GMK68 version ---- */
        .section .p_keydata, "ax"
        b.w     gmk68_keydata_to_rowcol

/* ---- 0x020332FA: in app_profile_init, "bl settings_load_all" -> first-boot check ---- */
        .section .p_profile, "ax"
        bl      gmk68_settings_load

/* ---- 0x020295F0: connection-mode reader (P75: 3-position switch on GPIO24/25) -> saved mode ---- */
        .section .p_mode, "ax"
        b.w     gmk68_read_mode

/* ---- 0x0202CFD4: process_custom_keycode entry -> mode-key hook (replaces push + sub.w, 6 bytes) ---- */
        .section .p_custkey, "ax"
        b.w     gmk68_custom_key
        nop

/* ---- 0x02036F84: via_custom_value_command entry -> lighting hook (replaces ldrb + cmp, 4 bytes) ---- */
        .section .p_vialight, "ax"
        b.w     gmk68_via_lighting

/* ---- 0x02034F14: HSV -> RGB used by VIA's colour setting, replaced in place (190 bytes available) ----
 * P75's version scales the in-segment remainder 4x too far: in the second half of each hue segment the
 * mixed-in channel climbs back up (hue 255 = red came out magenta, green 85 yellow, blue 170 cyan) and some
 * values wrap. This is QMK's hsv_to_rgb with the same interface:
 *   in  r0 = h | s << 8 | v << 16      out r0 = R | G << 8 | B << 16 */
        .section .p_hsv, "ax"
        .global gmk68_hsv_to_rgb
        .type   gmk68_hsv_to_rgb, %function
gmk68_hsv_to_rgb:
        ubfx    r2, r0, #8, #8          /* s */
        ubfx    r3, r0, #16, #8         /* v */
        uxtb    r1, r0                  /* h */
        cbnz    r2, 1f
        orr.w   r0, r3, r3, lsl #8      /* grey: R = G = B = v */
        orr.w   r0, r0, r3, lsl #16
        bx      lr
1:      push    {r4, r5, r6, lr}
        add.w   r1, r1, r1, lsl #1
        lsls    r1, r1, #1              /* 6h: 0..1530 */
        lsrs    r4, r1, #8              /* region 0..5 */
        and     r1, r1, #0xff           /* remainder 0..255 */
        rsb.w   r5, r2, #255
        mul     r5, r5, r3
        lsrs    r5, r5, #8              /* p = v (255 - s) / 256 */
        mul     r6, r2, r1
        lsrs    r6, r6, #8
        rsb.w   r6, r6, #255
        mul     r6, r6, r3
        lsrs    r6, r6, #8              /* q = v (255 - s rem / 256) / 256 */
        rsb.w   r1, r1, #255
        mul     r1, r2, r1
        lsrs    r1, r1, #8
        rsb.w   r1, r1, #255
        mul     r1, r1, r3
        lsrs    r1, r1, #8              /* t = v (255 - s (255 - rem) / 256) / 256 */
        tbb     [pc, r4]
2:      .byte   (10f - 2b) / 2, (11f - 2b) / 2, (12f - 2b) / 2, (13f - 2b) / 2, (14f - 2b) / 2, (15f - 2b) / 2
        .balign 2
10:     mov     r0, r3                  /* (v, t, p) */
        mov     r2, r1
        mov     r4, r5
        b       16f
11:     mov     r0, r6                  /* (q, v, p) */
        mov     r2, r3
        mov     r4, r5
        b       16f
12:     mov     r0, r5                  /* (p, v, t) */
        mov     r2, r3
        mov     r4, r1
        b       16f
13:     mov     r0, r5                  /* (p, q, v) */
        mov     r2, r6
        mov     r4, r3
        b       16f
14:     mov     r0, r1                  /* (t, p, v) */
        mov     r2, r5
        mov     r4, r3
        b       16f
15:     mov     r0, r3                  /* (v, p, q) */
        mov     r2, r5
        mov     r4, r6
16:     orr.w   r0, r0, r2, lsl #8
        orr.w   r0, r0, r4, lsl #16
        pop     {r4, r5, r6, pc}
        .size   gmk68_hsv_to_rgb, . - gmk68_hsv_to_rgb

/* ---- appended after the original image (0x0203C3D0) ---- */
        .section .append, "ax"

/* KEYSCAN column list for the GMK68: P75's 16 columns plus the GMK68's 17th
 * column, keyscan in_col 2 on GPIO2. Format {in_col, gpio}. */
        .global gmk68_col_list
gmk68_col_list:
        .byte 11,37, 10,36, 18,21, 19,22, 0,0, 14,14, 13,13, 12,12
        .byte  5,31,  9,35,  8,34,  7,33, 6,32, 15,15,  4,4,  3,3
        .byte  2,2
        .balign 4

/*
 * uint8_t KEYSCAN_KeyDataToRowColIdx(const KEYSCAN_Ctx *ctx, uint32_t key_data,
 *                                    uint8_t *row, uint8_t *col)
 * Same as the SDK version, except that logical column 16 (the GMK68's extra
 * column) is folded into the unused row 0: (row r, col 16) -> (row 0, col r).
 * The rest of the P75 firmware keeps its 6 x 16 matrix. Row 0 has no
 * switches on the GMK68.
 */
        .thumb_func
        .global gmk68_keydata_to_rowcol
gmk68_keydata_to_rowcol:
        cmp.w   r1, #0x400
        itt     eq
        moveq   r0, #0
        bxeq    lr
        push    {r4, lr}
        ubfx    r4, r1, #5, #5
        and     r1, r1, #0x1f
        ldrb    r4, [r0, r4]            /* row index */
        add     r0, r1
        ldrb    r0, [r0, #0x14]         /* column index */
        cmp     r0, #16
        bne     1f
        mov     r0, r4                  /* col = row */
        movs    r4, #0                  /* row = 0  */
1:      strb    r4, [r2]
        strb    r0, [r3]
        movs    r0, #1
        pop     {r4, pc}

/*
 * The first time the port boots on a GMK68, the settings sectors still hold
 * the GMK68 firmware's data, which P75 would misread (for example, the GMK68
 * 3-byte keymaps). P75's table 0xC sector (0x02069000) is never used by the
 * GMK68 firmware. If its first word is erased flash, call settings_load_all(1),
 * the P75 factory reset that erases every table and writes the defaults
 * (including table 0xC), after erasing table 0xB, which that reset skips.
 * On later boots it behaves as settings_load_all(0).
 */
        .thumb_func
        .global gmk68_settings_load
gmk68_settings_load:
        ldr     r1, =0x02069000
        ldr     r1, [r1]
        adds    r1, #1
        bne     2f
        push    {r4, lr}
        movs    r0, #0x0b               /* table 0xB (0x0206A000) is not part of P75's */
        bl      settings_erase_table    /* factory reset, but holds GMK68 data too     */
        pop     {r4, lr}
        movs    r0, #1
2:      b.w     settings_load_all
        .ltorg

/*
 * uint8_t read_connection_mode(void)   (replaces P75 0x020295F0)
 * The GMK68 has no mode switch, so the mode comes from byte 0 of KV key 0xDE {mode, bt_channel}.
 * P75 already writes that byte whenever a mode switch completes (0x02035B10 -> 0x0203378A) and
 * creates the key as {3, 1} (USB, channel 1). Missing or invalid -> USB.
 * If the saved mode is wireless but the USB cable is powered, USB is used for this boot (the saved
 * mode is kept; it is only rewritten when a switch completes). Callers: boot (0x02030088) and the
 * wake-by-GPIO24/25 path (0x020295AA), which cannot trigger on the GMK68.
 * Side effects kept from the original: 0x200067E4 = mode * 0x101, and FUN_0202E6FC(0, 0) for USB.
 */
        .thumb_func
        .global gmk68_read_mode
gmk68_read_mode:
        push    {r4, lr}
        sub     sp, #8
        movs    r4, #0
        strh    r4, [sp, #4]
        movs    r0, #0xde
        add     r1, sp, #4
        bl      kv_get                  /* r0 = value pointer or 0; [sp+4] = value length */
        movs    r4, #3
        cbz     r0, 1f
        ldrh    r1, [sp, #4]
        cmp     r1, #2
        bne     1f
        ldrb    r1, [r0]
        subs    r2, r1, #1
        cmp     r2, #2
        it      ls
        movls   r4, r1                  /* 1 = Bluetooth, 2 = 2.4 GHz, 3 = USB */
        cmp     r4, #3
        beq     1f
        /* Safety net: USB power present (VBUS on GPIO30, set up as the battery code does) -> USB.
         * If a wireless mode ever failed, plugging in the cable brings back USB and the updater. */
        movs    r0, #30
        movs    r1, #0
        bl      PINCTRL_SetPadMux
        movs    r0, #30
        movs    r1, #0
        bl      GIO_SetDirection        /* input */
        movs    r0, #30
        movs    r1, #0
        bl      PINCTRL_Pull            /* no pull, as at 0x0202869A */
        movs    r0, #200
0:      subs    r0, #1                  /* let the input settle */
        bne     0b
        movs    r0, #30
        bl      GIO_ReadValue
        cmp     r0, #0
        it      ne
        movne   r4, #3
1:      ldr     r0, =0x200067e4
        orr     r1, r4, r4, lsl #8
        strh    r1, [r0]
        cmp     r4, #3
        bne     2f
        movs    r0, #0
        movs    r1, #0
        bl      FUN_0202e6fc
2:      mov     r0, r4
        add     sp, #8
        pop     {r4, pc}

/*
 * process_custom_keycode(keycode, arg, pressed) entry hook.
 *   0x7E01-0x7E03 (Fn+Q/W/E)  Bluetooth channel 1-3
 *   0x7E04        (Fn+R)      2.4 GHz
 *   0x7E32        (Fn+Tab)    USB (new keycode; P75 has no handler for it, so it is otherwise a no-op)
 * Not in the key's mode: a press requests the switch through switch_mode(mode, channel)
 * (FUN_0202E198, the call P75 makes when its mode switch moves) and the key is consumed;
 * releases are dropped. Already in that mode: the original handler runs (channel change or
 * hold-to-pair for BT1-3, hold-to-pair for 2.4 GHz). Every other keycode goes to the original.
 */
        .thumb_func
        .global gmk68_custom_key
gmk68_custom_key:
        push    {r0, r1, r2, r4, r5, lr}
        sub.w   r3, r0, #0x7e00
        cmp     r3, #0x32
        bne     1f
        movs    r4, #3                  /* USB */
        movs    r5, #0
        b       3f
1:      subs    r3, #1
        cmp     r3, #3
        bhi     6f                      /* not a mode key */
        bne     2f
        movs    r4, #2                  /* 2.4 GHz */
        movs    r5, #0
        b       3f
2:      movs    r4, #1                  /* Bluetooth, channel r3 + 1 */
        adds    r5, r3, #1
3:      bl      get_connection_mode
        cmp     r0, r4
        beq     5f
        ldr     r2, [sp, #8]            /* pressed? */
        cbz     r2, 7f
        cbnz    r5, 4f
        bl      get_bt_channel          /* keep the current BT channel, as the P75 switch path does */
        mov     r5, r0
4:      mov     r0, r4
        mov     r1, r5
        bl      switch_mode
        b       7f
5:      cmp     r4, #3
        beq     7f                      /* Fn+Tab while already wired */
6:      pop     {r0, r1, r2, r4, r5, lr}
        push    {r4, r5, r7, lr}        /* the two instructions replaced at 0x0202CFD4 */
        sub.w   r1, r0, #0x7e00
        b.w     custkey_resume
7:      pop     {r0, r1, r2, r4, r5, pc}
        .ltorg

/* VIA custom values (via_custom_value_command, 0x02036F84):
 * - channel 3 (per-key backlight), new value id 5 = rainbow on/off: P75's colour-mode flag 0x200061B5
 *   (1 = the effect's rainbow pattern, 0 = the fixed colour). P75 only sets it from Fn+Enter (0x7E12/0x7E13)
 *   and clears it when VIA sets a colour. Set refreshes the effect like VIA's effect change (FUN_0202B980).
 * - every successful set (command 7) also marks settings table 1 (the 64-byte lighting record at 0x200061B0)
 *   dirty, which restarts the firmware's deferred save (~100 ticks after the last change). P75 saves only on
 *   VIA's id_custom_save, and VIA web can send that before its last value, so the last change was often lost.
 * r0 = VIA report: [0] command (7 set, 8 get, 9 save), [1] channel, [2] value id, [3..] value. */
        .thumb_func
gmk68_via_lighting:
        ldrb    r3, [r0]
        cmp     r3, #7
        bne     1f
        push    {r4, lr}
        mov     r4, r0
        bl      3f                      /* do the set */
        ldrb    r0, [r4]
        cmp     r0, #0xff               /* the handler answers 0xFF for an unknown channel */
        beq     2f
        movs    r0, #1
        movs    r1, #0
        bl      settings_mark_dirty
2:      pop     {r4, pc}
1:      cmp     r3, #8                  /* get: channel 3 id 5 (rainbow) or id 4 (colour) */
        bne     4f
        ldrb    r2, [r0, #1]
        cmp     r2, #3
        bne     4f
        ldrb    r2, [r0, #2]
        cmp     r2, #4
        beq     gmk68_get_color
        cmp     r2, #5
        bne     4f
        ldr     r1, =0x200061b5
        ldrb    r3, [r1]
        strb    r3, [r0, #3]
        bx      lr
3:      push    {lr}                    /* set rainbow, else the original handler */
        bl      5f
        pop     {lr}
        bne     4f
        ldrb    r3, [r0, #3]
        cmp     r3, #0
        it      ne
        movne   r3, #1
        strb    r3, [r1]
        b.w     FUN_0202b980            /* tail call */
4:      ldrb    r2, [r0, #1]            /* the two instructions replaced at 0x02036F84 */
        cmp     r2, #2
        b.w     via_light_resume        /* flags from cmp feed the beq there */
5:      ldrb    r2, [r0, #1]            /* Z set if channel 3 / id 5; r1 = &rainbow flag */
        ldr     r1, =0x200061b5
        cmp     r2, #3
        it      eq
        ldrbeq  r2, [r0, #2]
        it      eq
        cmpeq   r2, #5
        bx      lr
        .ltorg

/* VIA get colour (channel 3, id 4). P75 doesn't answer it, so VIA showed hue 0 / sat 0 (white) after every
 * reload. P75 keeps only the converted RGB (0x200061B7..B9, also set by the Fn+Enter presets), so this turns
 * it back into hue/saturation, the inverse of gmk68_hsv_to_rgb (round trip within 2/256):
 *   d = max - min; s = (255 d + max / 2) / max
 *   x = 256 (g - b) / d (max = r), 512 + 256 (b - r) / d (max = g), 1024 + 256 (r - g) / d (max = b)
 *   h = (x mod 1536 + 3) / 6.  r0 = VIA report: hue -> [3], saturation -> [4]. */
        .thumb_func
gmk68_get_color:
        push    {r4, r5, r6, lr}
        ldr     r1, =0x200061b7
        ldrb    r2, [r1]                /* R */
        ldrb    r3, [r1, #1]            /* G */
        ldrb    r4, [r1, #2]            /* B */
        mov     r5, r2                  /* max */
        cmp     r3, r5
        it      hi
        movhi   r5, r3
        cmp     r4, r5
        it      hi
        movhi   r5, r4
        mov     r6, r2                  /* min */
        cmp     r3, r6
        it      lo
        movlo   r6, r3
        cmp     r4, r6
        it      lo
        movlo   r6, r4
        subs    r6, r5, r6              /* d; 0 = grey (also black) */
        beq     4f
        movs    r1, #255
        mul     r1, r1, r6
        add.w   r1, r1, r5, lsr #1
        udiv    r1, r1, r5              /* saturation */
        cmp     r5, r2
        bne     1f
        subs    r3, r3, r4              /* max = R: g - b */
        lsls    r3, r3, #8
        sdiv    r3, r3, r6
        b       3f
1:      cmp     r5, r3
        bne     2f
        subs    r3, r4, r2              /* max = G: 512 + (b - r) */
        lsls    r3, r3, #8
        sdiv    r3, r3, r6
        add.w   r3, r3, #512
        b       3f
2:      subs    r3, r2, r3              /* max = B: 1024 + (r - g) */
        lsls    r3, r3, #8
        sdiv    r3, r3, r6
        add.w   r3, r3, #1024
3:      cmp     r3, #0
        it      lt
        addlt.w r3, r3, #1536
        adds    r3, r3, #3
        movs    r2, #6
        udiv    r3, r3, r2
        strb    r3, [r0, #3]            /* hue (256 wraps to 0) */
        strb    r1, [r0, #4]
        pop     {r4, r5, r6, pc}
4:      movs    r3, #0
        strb    r3, [r0, #3]
        strb    r3, [r0, #4]
        pop     {r4, r5, r6, pc}
        .ltorg
