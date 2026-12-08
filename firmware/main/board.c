// Board timing/pinout: Elecrow CrowPanel Advance 7 V1.3/V1.4/V1.5 examples.
// Native driver and touch polling written for Desk Deck.
#include "board.h"
#include "ui.h"
#include "present.h"
#include <string.h>
#include "driver/i2c.h"
#include "driver/gpio.h"
#include "esp_lcd_panel_rgb.h"
#include "esp_lcd_panel_ops.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

static esp_lcd_panel_handle_t panel;
static uint16_t *framebuffer,*frames[2];
static unsigned front_index;
static SemaphoreHandle_t frame_done;
static volatile bool waiting_for_frame;
static int dirty_x0,dirty_y0,dirty_x1,dirty_y1;
static deck_rect previous_damage,current_rects[128];
static int current_count;
static lv_display_t *lv_display;
static bool more_space=true;
static int64_t perf_started;
static unsigned perf_flushes,perf_pixels,perf_convert,perf_presents,perf_copy,perf_wait,perf_visible;
static void render_event(lv_event_t *event){
    if(lv_event_get_code(event)==LV_EVENT_REFR_START){perf_started=esp_timer_get_time();perf_flushes=perf_pixels=perf_convert=perf_presents=perf_copy=perf_wait=perf_visible=0;current_count=0;dirty_x0=800;dirty_y0=480;dirty_x1=dirty_y1=0;}
    else if(perf_flushes){printf("DDPERF {\"page\":\"%s\",\"render_us\":%u,\"convert_us\":%u,\"flushes\":%u,\"pixels\":%u,\"ui_width\":%d,\"presents\":%u,\"mirror_us\":%u,\"vsync_us\":%u,\"visible_us\":%u}\n",ui_page(),(unsigned)(esp_timer_get_time()-perf_started),perf_convert,perf_flushes,perf_pixels,board_ui_width(),perf_presents,perf_copy,perf_wait,perf_visible);}
}
int board_ui_width(void){return 800;}
int board_layout_width(void){return 800;}
int board_ui_height(void){return 480;}
int board_layout_height(void){return 480;}
void board_density(bool dense){more_space=dense;}
static int touch_w=800,touch_h=480;
static int injected_x=-1,injected_y=-1,injected_ticks;
static unsigned touches;
static bool was_down,asleep,wake_consumed,standby;
static int saved_brightness=85,idle_minutes=5;
static int64_t last_touch_us;
void board_display_config(int brightness,int minutes){saved_brightness=brightness;idle_minutes=minutes;last_touch_us=esp_timer_get_time();if(!asleep)board_brightness(brightness);}
void board_sleep(void){asleep=true;standby=false;board_brightness(0);}
void board_standby(void){asleep=false;standby=true;board_brightness(saved_brightness<35?saved_brightness:35);}
void board_wake(void){asleep=false;standby=false;last_touch_us=esp_timer_get_time();board_brightness(saved_brightness);}
bool board_in_standby(void){return standby;}
bool board_asleep(void){return asleep;}
void board_idle_check(void){if(!asleep&&!standby&&idle_minutes>0&&esp_timer_get_time()-last_touch_us>(int64_t)idle_minutes*60000000)ui_standby();}
static void finish_touch(lv_indev_data_t *data,bool down,int x,int y){
    if(down){last_touch_us=esp_timer_get_time();if(asleep||standby){ui_wake();wake_consumed=true;}}
    x=799-x;y=479-y; /* Panel is mounted 180 degrees from its original orientation. */
    data->point.x=x;data->point.y=y;
    data->state=down&&!wake_consumed?LV_INDEV_STATE_PRESSED:LV_INDEV_STATE_RELEASED;
    if(!down)wake_consumed=false;
}
static uint8_t touch_addr=0x5d;

static esp_err_t read_reg(uint16_t reg,uint8_t *data,size_t len){uint8_t a[2]={reg>>8,reg&255};return i2c_master_write_read_device(I2C_NUM_0,touch_addr,a,2,data,len,pdMS_TO_TICKS(15));}
static void write_reg(uint16_t reg,uint8_t value){uint8_t d[3]={reg>>8,reg&255,value};i2c_master_write_to_device(I2C_NUM_0,touch_addr,d,3,pdMS_TO_TICKS(15));}
void board_brightness(int percent){uint8_t v=percent<=0?245:244-(percent>100?100:percent)*244/100;i2c_master_write_to_device(I2C_NUM_0,0x30,&v,1,pdMS_TO_TICKS(50));}
static bool IRAM_ATTR frame_consumed(esp_lcd_panel_handle_t p,const esp_lcd_rgb_panel_event_data_t *e,void *ctx){
    BaseType_t wake=pdFALSE;
    if(waiting_for_frame){waiting_for_frame=false;xSemaphoreGiveFromISR(frame_done,&wake);}
    return wake==pdTRUE;
}
static void flush(lv_display_t *display,const lv_area_t *a,uint8_t *pixels){
    int64_t started=esp_timer_get_time();
    int w=a->x2-a->x1+1,h=a->y2-a->y1+1;
    deck_store_rotated(frames[front_index^1],(const uint16_t*)pixels,a->x1,a->y1,w,h);
    int x0=799-a->x2,y0=479-a->y2,x1=800-a->x1,y1=480-a->y1;
    if(x0<dirty_x0)dirty_x0=x0;
    if(y0<dirty_y0)dirty_y0=y0;
    if(x1>dirty_x1)dirty_x1=x1;
    if(y1>dirty_y1)dirty_y1=y1;
    assert(current_count<128);current_rects[current_count++]=(deck_rect){x0,y0,x1,y1};
    perf_flushes++;perf_pixels+=w*h;
    if(lv_display_flush_is_last(display)){
        int64_t copying=esp_timer_get_time();deck_sync_damage(frames[front_index^1],framebuffer,previous_damage,current_rects,current_count);perf_copy=(unsigned)(esp_timer_get_time()-copying);
        while(xSemaphoreTake(frame_done,0)==pdTRUE){}
        ESP_ERROR_CHECK(esp_lcd_panel_draw_bitmap(panel,0,0,800,480,frames[front_index^1]));
        int64_t waiting=esp_timer_get_time();waiting_for_frame=true;
        if(xSemaphoreTake(frame_done,pdMS_TO_TICKS(150))!=pdTRUE){waiting_for_frame=false;ESP_ERROR_CHECK(ESP_ERR_TIMEOUT);}
        perf_wait=(unsigned)(esp_timer_get_time()-waiting);front_index^=1;framebuffer=frames[front_index];perf_presents++;
        perf_visible=(unsigned)(esp_timer_get_time()-perf_started);
        previous_damage=(deck_rect){dirty_x0,dirty_y0,dirty_x1,dirty_y1};
    }
    perf_convert+=(unsigned)(esp_timer_get_time()-started);lv_display_flush_ready(display);
}
static void tick(void *arg){lv_tick_inc(2);}
void board_inject_touch(int x,int y){injected_x=x;injected_y=y;injected_ticks=4;}
unsigned board_touch_count(void){return touches;}
static void touch_read(lv_indev_t *indev,lv_indev_data_t *data){
    static uint16_t last_x,last_y;
    static bool held;
    if(injected_ticks>0){last_x=injected_x;last_y=injected_y;finish_touch(data,true,last_x,last_y);injected_ticks--;return;}
    uint8_t status=0;
    if(read_reg(0x814e,&status,1)==ESP_OK && (status&0x80)){
        unsigned count=status&0xf;
        if(count>0&&count<6){
            uint8_t raw[8];
            if(read_reg(0x814f,raw,8)==ESP_OK){
                int x=raw[1]|raw[2]<<8,y=raw[3]|raw[4]<<8;
                if(touch_w<touch_h){int t=x;x=y;y=t;}
                last_x=x<0?0:x>799?799:x;last_y=y<0?0:y>479?479:y;held=true;
                if(!was_down){touches++;printf("DDTOUCH {\"x\":%d,\"y\":%d,\"count\":%u}\n",last_x,last_y,touches);}
                was_down=true;
            }
        }else {held=false;was_down=false;}
        write_reg(0x814e,0);
    }
    finish_touch(data,held,last_x,last_y);
}
const uint16_t *board_framebuffer(void){return framebuffer;}
void board_init(void){
    i2c_config_t i2c={.mode=I2C_MODE_MASTER,.sda_io_num=15,.scl_io_num=16,.sda_pullup_en=1,.scl_pullup_en=1,.master.clk_speed=100000};
    ESP_ERROR_CHECK(i2c_param_config(I2C_NUM_0,&i2c));ESP_ERROR_CHECK(i2c_driver_install(I2C_NUM_0,I2C_MODE_MASTER,0,0,0));
    uint8_t touch_enable=250;i2c_master_write_to_device(I2C_NUM_0,0x30,&touch_enable,1,pdMS_TO_TICKS(50));
    vTaskDelay(pdMS_TO_TICKS(120));
    uint8_t res[4]={0};
    if(read_reg(0x8048,res,4)!=ESP_OK){touch_addr=0x14;read_reg(0x8048,res,4);}
    if(res[0]||res[1]){touch_w=res[0]|res[1]<<8;touch_h=res[2]|res[3]<<8;}
    ESP_LOGI("board","GT911 address 0x%02x resolution %dx%d",touch_addr,touch_w,touch_h);
    frame_done=xSemaphoreCreateBinary();assert(frame_done);
    esp_lcd_rgb_panel_config_t cfg={
        .clk_src=LCD_CLK_SRC_DEFAULT,
        .timings={.pclk_hz=16000000,.h_res=800,.v_res=480,.hsync_pulse_width=4,.hsync_back_porch=8,.hsync_front_porch=8,.vsync_pulse_width=4,.vsync_back_porch=8,.vsync_front_porch=8,.flags.pclk_active_neg=1},
        .data_width=16,.bits_per_pixel=16,.num_fbs=2,.bounce_buffer_size_px=800*10,.sram_trans_align=4,.psram_trans_align=64,
        .hsync_gpio_num=40,.vsync_gpio_num=41,.de_gpio_num=42,.pclk_gpio_num=39,.disp_gpio_num=-1,
        .data_gpio_nums={21,47,48,45,38,9,10,11,12,13,14,7,17,18,3,46},.flags.fb_in_psram=1,
    };
    ESP_ERROR_CHECK(esp_lcd_new_rgb_panel(&cfg,&panel));
    esp_lcd_rgb_panel_event_callbacks_t callbacks={.on_frame_buf_complete=frame_consumed};ESP_ERROR_CHECK(esp_lcd_rgb_panel_register_event_callbacks(panel,&callbacks,NULL));
    ESP_ERROR_CHECK(esp_lcd_panel_reset(panel));ESP_ERROR_CHECK(esp_lcd_panel_init(panel));
    ESP_ERROR_CHECK(esp_lcd_rgb_panel_get_frame_buffer(panel,2,(void **)&frames[0],(void **)&frames[1]));framebuffer=frames[0];
    lv_init();
    lv_display=lv_display_create(800,480);lv_display_set_color_format(lv_display,LV_COLOR_FORMAT_RGB565);
    void *drawbuf=heap_caps_malloc(800*64*2,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);assert(drawbuf);
    lv_display_set_buffers(lv_display,drawbuf,NULL,800*64*2,LV_DISPLAY_RENDER_MODE_PARTIAL);lv_display_set_flush_cb(lv_display,flush);
    lv_display_add_event_cb(lv_display,render_event,LV_EVENT_REFR_START,NULL);lv_display_add_event_cb(lv_display,render_event,LV_EVENT_REFR_READY,NULL);
    lv_indev_t *indev=lv_indev_create();lv_indev_set_type(indev,LV_INDEV_TYPE_POINTER);lv_indev_set_read_cb(indev,touch_read);
    esp_timer_handle_t timer;esp_timer_create_args_t t={.callback=tick,.name="lvgl_tick"};ESP_ERROR_CHECK(esp_timer_create(&t,&timer));ESP_ERROR_CHECK(esp_timer_start_periodic(timer,2000));
    board_brightness(85);
    ESP_LOGI("board","LCD 800x480 RGB565 ready, framebuffer=%p",framebuffer);
}
