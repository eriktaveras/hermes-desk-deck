"""Generate original, anonymous orb animations using only Python's standard library."""
from pathlib import Path
import math
ROOT=Path(__file__).resolve().parents[1]/'firmware/main'
COLORS=[(118,169,214),(88,221,177),(249,195,91),(242,106,132),(181,148,245),(110,223,190)]
def pixels(w,h,mode,frame):
    result=[];phase=frame*math.pi/2;radius=w*(.34+.016*math.sin(phase));cy=h*.49+math.sin(phase)*w*.015
    for y in range(h):
        for x in range(w):
            d=math.hypot(x-w/2,y-cy);alpha=round(255*max(0,min(1,radius+.7-d)))
            light=max(.25,min(1,1-(y/h)*.45+(w/2-x)/w*.15))
            rgb=[round(c*light) for c in COLORS[mode]]
            # Two simple eyes, blinking in the idle animation.
            eye=(abs(x-w*.39)<w*.025 or abs(x-w*.61)<w*.025) and abs(y-h*.47)<w*(.012 if frame==3 else .04)
            if eye:rgb=[14,24,35]
            result += [rgb[2],rgb[1],rgb[0],alpha]
    return result
parts=['/* Original procedural artwork; regenerate with tools/generate_companion.py. */\n#include "lvgl.h"\n#include "dot_avatar.h"\n#include "dot_badges.h"\n']
for prefix,w,h in [('orb',96,112),('badge',32,32)]:
    for mode in range(6):
        for frame in range(4):
            name=f'{prefix}_{mode}_{frame}';data=pixels(w,h,mode,frame)
            parts.append(f'static const uint8_t {name}_data[]={{\n')
            parts += [','.join(map(str,data[i:i+64]))+',\n' for i in range(0,len(data),64)]
            parts.append(f'}};\nstatic const lv_image_dsc_t {name}={{.header={{.magic=LV_IMAGE_HEADER_MAGIC,.cf=LV_COLOR_FORMAT_ARGB8888,.w={w},.h={h},.stride={w*4}}},.data_size=sizeof({name}_data),.data={name}_data}};\n')
    parts.append(f'static const lv_image_dsc_t *{prefix}_frames[6][4]={{'+','.join('{'+','.join(f'&{prefix}_{m}_{f}' for f in range(4))+'}' for m in range(6))+'};\n')
parts += ['unsigned dot_frames(int mode){(void)mode;return 4;}\n','const lv_image_dsc_t *dot_frame(int mode,unsigned frame){return orb_frames[mode>=0&&mode<6?mode:0][frame%4];}\n','const lv_image_dsc_t *dot_badge_frame(int mode,unsigned frame){return badge_frames[mode>=0&&mode<6?mode:0][frame%4];}\n']
(ROOT/'icons/companion.c').write_text(''.join(parts))
(ROOT/'dot_avatar.h').write_text('#pragma once\n#include "lvgl.h"\nconst lv_image_dsc_t *dot_frame(int mode,unsigned frame);\nunsigned dot_frames(int mode);\n')
(ROOT/'dot_badges.h').write_text('#pragma once\n#include "lvgl.h"\nconst lv_image_dsc_t *dot_badge_frame(int mode,unsigned frame);\n')
(ROOT/'brand_icons.h').write_text('#pragma once\n#include "lvgl.h"\nconst lv_image_dsc_t *brand_icon(const char *name,bool small,bool compact);\n')
(ROOT/'icons/lookup.c').write_text('#include "brand_icons.h"\n/* Vendor artwork is intentionally not bundled in the community edition. */\nconst lv_image_dsc_t *brand_icon(const char *name,bool small,bool compact){(void)name;(void)small;(void)compact;return NULL;}\n')
print('Generated anonymous companion: 6 states, 4 frames per state, two sizes')
