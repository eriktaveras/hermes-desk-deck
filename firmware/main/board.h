#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "lvgl.h"
void board_init(void);
void board_brightness(int percent);
const uint16_t *board_framebuffer(void);
void board_inject_touch(int x,int y);
unsigned board_touch_count(void);

void board_display_config(int brightness,int minutes);
void board_idle_check(void);
void board_sleep(void);
bool board_asleep(void);

void board_density(bool dense);
int board_ui_width(void);
int board_ui_height(void);

int board_layout_width(void);
int board_layout_height(void);

void board_standby(void);
void board_wake(void);
bool board_in_standby(void);
