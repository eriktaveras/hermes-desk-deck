#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <inttypes.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "driver/uart.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "esp_system.h"
#include "esp_random.h"
#include "esp_app_desc.h"
#include "esp_mac.h"
#include "mbedtls/base64.h"
#include "nvs_flash.h"
#include "board.h"
#include "ui.h"

static QueueHandle_t messages;
static unsigned boot_id,action_seq;
static char mac_string[18];
static void hello(void){printf("DDREADY {\"version\":\"0.6.0\",\"mac\":\"%s\",\"width\":800,\"height\":480,\"psram\":%u}\n",mac_string,(unsigned)heap_caps_get_total_size(MALLOC_CAP_SPIRAM));}
const char *ui_action(const char *kind,const char *target,bool retry){
    static char id[64],last_kind[20],last_target[181];
    if(!retry){snprintf(id,sizeof(id),"device-%08x-%u",boot_id,++action_seq);snprintf(last_kind,sizeof(last_kind),"%s",kind);snprintf(last_target,sizeof(last_target),"%s",target);}
    cJSON *a=cJSON_CreateObject();
    cJSON_AddStringToObject(a,"request_id",id);cJSON_AddStringToObject(a,"kind",last_kind);cJSON_AddStringToObject(a,"target",last_target);
    char *j=cJSON_PrintUnformatted(a);printf("DDACTION %s\n",j);free(j);cJSON_Delete(a);return id;
}
static void uart_rx(void *arg){
    char *line=malloc(32768);size_t n=0;uint8_t buf[256];bool overflow=false;
    while(true){int r=uart_read_bytes(UART_NUM_0,buf,sizeof(buf),pdMS_TO_TICKS(20));
        for(int i=0;i<r;i++){
            if(buf[i]=='\n'){
                if(n&&!overflow){line[n]=0;char *copy=strdup(line);if(xQueueSend(messages,&copy,0)!=pdTRUE)free(copy);}
                n=0;overflow=false;
            }else if(n<32767)line[n++]=buf[i];else overflow=true;
        }
    }
}
static void screenshot(void){
    lv_refr_now(NULL);
    const uint16_t *fb=board_framebuffer();
    uint8_t packed[384];char encoded[513];size_t n=0,chunk=0;
    printf("DDFRAME_BEGIN {\"width\":800,\"height\":480,\"encoding\":\"rle565le\",\"page\":\"%s\"}\n",ui_page());
    for(size_t i=0;i<800*480;){uint16_t pixel=fb[i],run=1;
        while(i+run<800*480&&fb[i+run]==pixel&&run<65535)run++;
        packed[n++]=run&255;packed[n++]=run>>8;packed[n++]=pixel&255;packed[n++]=pixel>>8;i+=run;
        if(n>=sizeof(packed)||i==800*480){size_t len;mbedtls_base64_encode((unsigned char *)encoded,sizeof(encoded),&len,packed,n);encoded[len]=0;
            uint32_t check=2166136261u;for(size_t k=0;k<n;k++)check=(check^packed[k])*16777619u;
            bool received=false;
            for(int attempt=0;attempt<6&&!received;attempt++){
                printf("DDFRAME %u %08x %s\n",(unsigned)chunk,(unsigned)check,encoded);
                int64_t deadline=esp_timer_get_time()+1500000;
                while(esp_timer_get_time()<deadline){
                    char *ack=NULL;if(xQueueReceive(messages,&ack,pdMS_TO_TICKS(50))!=pdTRUE)continue;
                    unsigned index=0;received=sscanf(ack,"DDACK %u",&index)==1&&index==chunk;bool nak=!strncmp(ack,"DDNAK",5);free(ack);if(received||nak)break;
                }
            }
            if(!received){printf("DDFRAME_ERROR ack_timeout\n");return;}
            n=0;chunk++;
        }
    }
    printf("DDFRAME_END {\"chunks\":%u}\n",(unsigned)chunk);
}
void app_main(void){
    boot_id=esp_random();setvbuf(stdout,NULL,_IONBF,0);
    uint8_t mac[6];ESP_ERROR_CHECK(esp_read_mac(mac,ESP_MAC_WIFI_STA));snprintf(mac_string,sizeof(mac_string),"%02x:%02x:%02x:%02x:%02x:%02x",mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
    uart_config_t uart={.baud_rate=460800,.data_bits=UART_DATA_8_BITS,.parity=UART_PARITY_DISABLE,.stop_bits=UART_STOP_BITS_1,.flow_ctrl=UART_HW_FLOWCTRL_DISABLE,.source_clk=UART_SCLK_DEFAULT};
    ESP_ERROR_CHECK(uart_param_config(UART_NUM_0,&uart));ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0,32768,8192,0,NULL,0));
    messages=xQueueCreate(8,sizeof(char*));
    esp_err_t nvs=nvs_flash_init();if(nvs!=ESP_OK)printf("DDWARN NVS unavailable: %s\n",esp_err_to_name(nvs));
    board_init();ui_init();
    xTaskCreatePinnedToCore(uart_rx,"deck_rx",4096,NULL,5,NULL,0);
    hello();
    int64_t last=0;
    while(true){
        char *line=NULL;
        while(xQueueReceive(messages,&line,0)==pdTRUE){
            if(strncmp(line,"DDSTATE ",8)==0){cJSON *j=cJSON_Parse(line+8);if(j)ui_state(j);}
            else if(strncmp(line,"DDRESULT ",9)==0){cJSON *j=cJSON_Parse(line+9);if(j){ui_result(j);cJSON_Delete(j);}}
            else if(strcmp(line,"DDCAPTURE")==0)screenshot();
            else if(strcmp(line,"DDHELLO")==0)hello();
            else if(strcmp(line,"DDSLEEP")==0)board_sleep();
            else if(strcmp(line,"DDRESTART")==0)esp_restart();
            else if(strncmp(line,"DDNAV ",6)==0)ui_navigate(line+6);
            else if(strncmp(line,"DDTOUCH ",8)==0){int x,y;if(sscanf(line+8,"%d %d",&x,&y)==2)board_inject_touch(x,y);}
            free(line);
        }
        ui_refresh();lv_timer_handler();
        int64_t now=esp_timer_get_time();
        if(now-last>3000000){printf("DDTELEM {\"version\":\"0.6.0\",\"page\":\"%s\",\"uptime\":%"PRId64",\"heap\":%u,\"touches\":%u,\"brightness\":%d,\"idle_minutes\":%d,\"asleep\":%s,\"standby\":%s,\"dot_mode\":%d,\"dot_frame\":%u,\"ui_width\":%d,\"ui_height\":%d,\"rotation\":180,\"layout_width\":%d,\"layout_height\":%d,\"double_buffered\":true,\"width\":800,\"height\":480,\"physical_width_mm\":156,\"physical_height_mm\":87,\"pixel_aspect\":1.075862,\"geometry_x_scale\":0.929487,\"density\":\"%s\"}\n",ui_page(),now/1000000,(unsigned)esp_get_free_heap_size(),board_touch_count(),ui_brightness(),ui_idle_minutes(),board_asleep()?"true":"false",board_in_standby()?"true":"false",ui_dot_mode(),ui_dot_frame(),board_ui_width(),board_ui_height(),board_layout_width(),board_layout_height(),ui_density_name());last=now;}
        vTaskDelay(pdMS_TO_TICKS(5));
    }
}
