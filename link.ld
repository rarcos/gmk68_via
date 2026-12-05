settings_load_all = 0x02031e64;
settings_erase_table = 0x02031da0;
kv_get = 0x0200acb8;                 /* platform ROM: kv_get(key, uint16_t *len) */
FUN_0202e6fc = 0x0202e6fc;
get_connection_mode = 0x0202e16c;
get_bt_channel = 0x0202e164;
switch_mode = 0x0202e198;
custkey_resume = 0x0202cfda;
PINCTRL_SetPadMux = 0x0202ff10;
GIO_SetDirection = 0x0202c4b4;
PINCTRL_Pull = 0x0202fd68;
GIO_ReadValue = 0x0202c498;
FUN_0202b980 = 0x0202b980;
via_light_resume = 0x02036f88;
settings_mark_dirty = 0x02032584;
SECTIONS
{
  .p_keydata 0x0202cf84 : { KEEP(*(.p_keydata)) }
  .p_profile 0x020332fa : { KEEP(*(.p_profile)) }
  .p_mode    0x020295f0 : { KEEP(*(.p_mode)) }
  .p_custkey 0x0202cfd4 : { KEEP(*(.p_custkey)) }
  .p_vialight 0x02036f84 : { KEEP(*(.p_vialight)) }
  .p_hsv     0x02034f14 : { KEEP(*(.p_hsv)) }
  .append    0x0203c3d0 : { KEEP(*(.append)) }
}
