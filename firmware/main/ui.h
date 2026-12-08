#pragma once
#include "cJSON.h"
#include <stdbool.h>
void ui_init(void);
void ui_state(cJSON *data);
void ui_result(const cJSON *result);
void ui_refresh(void);
void ui_navigate(const char *page);
const char *ui_action(const char *kind,const char *target,bool retry);
int ui_brightness(void);
int ui_idle_minutes(void);
const char *ui_page(void);

void ui_standby(void);
void ui_wake(void);

int ui_dot_mode(void);

unsigned ui_dot_frame(void);

const char *ui_density_name(void);
