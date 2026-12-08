#include "ui.h"
#include "fonts.h"
#include "brand_icons.h"
#include "dot_avatar.h"
#include "dot_badges.h"
#include "board.h"
#include "lvgl.h"
#include "esp_timer.h"
#include "nvs.h"
#include "esp_system.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BG 0x0b1118
#define PANEL 0x141f2b
#define LINE 0x263645
#define TEXT 0xecf2f4
#define MUTED 0xa1b3c2
#define ORANGE 0xffb777
#define GREEN 0x83dcb2
#define BLUE 0x91b4d8
#define PURPLE 0xb3a2d5

static cJSON *state;
static lv_obj_t *body,*header_status,*clock_label,*nav[4],*toast_label,*retry_button,*header_dot,*alert_button;
static char route[16]="home",filter[32]="hermes-remote",machine[64]="all",selected[128]="",last_hash[65]="";
static int page,brightness=85,idle_minutes=5;
static char launch_tab[16]="apps",shortcut_challenge[65],shortcut_label[192];
static int launch_page;
static char hermes_challenge[65],hermes_title[160],hermes_description[300],hermes_job_id[100];
static char detail_origin[16]="home",review_origin[16],review_context[128];static int detail_origin_page;
static lv_obj_t *home_age,*last_action,*home_nexttime;
static char activity[16]="recent",pending_id[64];
static bool pending,dense=true,rebuild_root;
static lv_obj_t *detail_elapsed;
static lv_obj_t *home_elapsed;
static lv_obj_t *home_metrics,*dot_image,*dot_status,*standby_summary,*standby_task;
static lv_obj_t *standby_root;
static char return_route[16]="home";
static unsigned avatar_frame;
static int avatar_mode=-1;
static int64_t avatar_tick,celebrate_until;
static int previous_working,previous_done;
static bool have_counts;
static void update_dot(void);
static int P(int value){return value;}
static const lv_font_t *F(const lv_font_t *font){
    if(!dense)return font;
    if(font==&deck_font_12)return &deck_font_12;
    if(font==&deck_font_14)return &deck_font_14;
    if(font==&deck_font_16)return &deck_font_14;
    if(font==&deck_font_20)return &deck_font_16;
    if(font==&deck_font_24)return &deck_font_20;
    if(font==&deck_font_28)return &deck_font_24;
    return font;
}
static void set_text(lv_obj_t *label,const char *value){if(label&&strcmp(lv_label_get_text(label),value))lv_label_set_text(label,value);}
static lv_obj_t *system_values[4],*system_notes[4],*system_links[5];
static void build_root(void);
static int64_t pending_since;
static nvs_handle_t prefs;
static bool prefs_ready;
int ui_brightness(void){return brightness;}
int ui_idle_minutes(void){return idle_minutes;}
static bool save_prefs(int b,int idle){
    if(!prefs_ready)return false;
    if(nvs_set_u8(prefs,"brightness",b)!=ESP_OK||nvs_set_u8(prefs,"idle",idle)!=ESP_OK||nvs_commit(prefs)!=ESP_OK)return false;
    brightness=b;idle_minutes=idle;board_display_config(b,idle);return true;
}
static int64_t updated_us,toast_until;
static bool connected,dirty=true,old_fresh;
static const char *nav_names[]={"Home","Sessions","Actions","Homelab"};
static const char *nav_routes[]={"home","agents","apps","homelab"};
static const char *nav_icons[]={LV_SYMBOL_HOME,LV_SYMBOL_LIST,LV_SYMBOL_KEYBOARD,LV_SYMBOL_WIFI};

static cJSON *get(const cJSON *obj,const char *key){return cJSON_GetObjectItemCaseSensitive(obj,key);}
static const char *str(const cJSON *obj,const char *key){const cJSON *v=get(obj,key);return cJSON_IsString(v)?v->valuestring:"";}
static int number(const cJSON *obj,const char *key){const cJSON *v=get(obj,key);return cJSON_IsNumber(v)?v->valueint:0;}
static bool yes(const cJSON *obj,const char *key){return cJSON_IsTrue(get(obj,key));}
static cJSON *hermes(void){return get(state,"hermes");}
static bool is_hermes(cJSON *a){return !strcmp(str(a,"provider"),"hermes-remote");}
static void view_changed(void){cJSON *v=cJSON_CreateObject();cJSON_AddStringToObject(v,"page",route);cJSON_AddStringToObject(v,"source",filter);if(!strcmp(route,"detail"))cJSON_AddStringToObject(v,"session",selected);char *j=cJSON_PrintUnformatted(v);printf("DDVIEW %s\n",j);free(j);cJSON_Delete(v);}
static void time_hint(const cJSON *obj,const char *key,char *out,size_t size){
    cJSON *t=get(obj,key),*now=get(state,"server_time");
    if(cJSON_IsNumber(t)&&t->valuedouble>0&&cJSON_IsNumber(now)){
        int seconds=(int)(t->valuedouble-now->valuedouble-(esp_timer_get_time()-updated_us)/1000000.0);if(seconds>=0)snprintf(out,size,seconds<60?"In %ds":seconds<3600?"In %dm":seconds<86400?"In %dh":"In %dd",seconds<60?seconds:seconds<3600?seconds/60:seconds<86400?seconds/3600:seconds/86400);
        else {seconds=-seconds;snprintf(out,size,seconds<60?"%ds ago":seconds<3600?"%dm ago":seconds<86400?"%dh ago":"%dd ago",seconds<60?seconds:seconds<3600?seconds/60:seconds<86400?seconds/3600:seconds/86400);}
    }else snprintf(out,size,"Not reported");
}
static cJSON *array(const char *key){return get(state,key);}
static bool fresh(void){return updated_us>0&&esp_timer_get_time()-updated_us<10000000;}
static const char *state_name(const char *s){if(!strcmp(s,"working"))return "Working";if(!strcmp(s,"blocked"))return "Needs attention";if(!strcmp(s,"done"))return "Done";if(!strcmp(s,"idle"))return "Idle";if(!strcmp(s,"error"))return "Error";if(!strcmp(s,"disconnected"))return "Disconnected";return "No status";}
static uint32_t state_color(const char *s){if(!strcmp(s,"working"))return GREEN;if(!strcmp(s,"done"))return BLUE;if(!strcmp(s,"blocked"))return ORANGE;if(!strcmp(s,"error"))return 0xe09e9e;return MUTED;}

static lv_obj_t *box(lv_obj_t *parent,int x,int y,int w,int h,uint32_t color){lv_obj_t *o=lv_obj_create(parent);lv_obj_remove_style_all(o);lv_obj_set_pos(o,P(x),P(y));lv_obj_set_size(o,P(w),P(h));lv_obj_set_style_bg_color(o,lv_color_hex(color),0);lv_obj_set_style_bg_opa(o,LV_OPA_COVER,0);lv_obj_set_style_radius(o,8,0);lv_obj_set_style_border_color(o,lv_color_hex(LINE),0);lv_obj_set_style_border_width(o,0,0);lv_obj_remove_flag(o,LV_OBJ_FLAG_SCROLLABLE);return o;}
static lv_obj_t *text(lv_obj_t *p,const char *s,int x,int y,int width,const lv_font_t *font,uint32_t color){lv_obj_t *l=lv_label_create(p);lv_obj_set_pos(l,P(x),P(y));lv_obj_set_width(l,P(width));lv_obj_set_style_text_font(l,F(font),0);lv_obj_set_height(l,F(font)->line_height);lv_obj_set_style_text_color(l,lv_color_hex(color),0);lv_label_set_text(l,s);lv_label_set_long_mode(l,LV_LABEL_LONG_DOT);return l;}
typedef struct {char kind[20];char target[128];} click_data;
static void clicked(lv_event_t *e);
static void free_data(lv_event_t *e){free(lv_event_get_user_data(e));}
static lv_obj_t *button(lv_obj_t *p,const char *title,int x,int y,int w,int h,const char *kind,const char *target,bool primary){
    bool selection=primary&&(!strcmp(kind,"launch_tab")||!strcmp(kind,"lab_tab")||!strcmp(kind,"activity")||!strcmp(kind,"brightness")||!strcmp(kind,"idle")||!strcmp(kind,"density"));
    bool action=primary&&!selection;
    lv_obj_t *b=box(p,x,y,w,h,action?ORANGE:selection?0x253341:PANEL);lv_obj_add_flag(b,LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_bg_color(b,lv_color_hex(primary?0xd98955:0x343b40),LV_STATE_PRESSED);
    lv_obj_set_style_opa(b,LV_OPA_40,LV_STATE_DISABLED);
    if(title){lv_obj_t *l=text(b,title,0,0,w-12,&deck_font_14,action?BG:selection?ORANGE:TEXT);lv_obj_center(l);lv_obj_set_style_text_align(l,LV_TEXT_ALIGN_CENTER,0);}
    if(selection){lv_obj_t *line=box(b,12,h-3,w-24,2,ORANGE);lv_obj_set_style_radius(line,0,0);}
    click_data *d=calloc(1,sizeof(*d));snprintf(d->kind,sizeof(d->kind),"%s",kind);snprintf(d->target,sizeof(d->target),"%s",target?target:"");
    lv_obj_add_event_cb(b,clicked,LV_EVENT_CLICKED,d);lv_obj_add_event_cb(b,free_data,LV_EVENT_DELETE,d);return b;
}
static void toast(const char *s,bool ok){lv_label_set_text(toast_label,s);lv_obj_set_style_bg_color(toast_label,lv_color_hex(ok?0xe6e0d5:0xedbab4),0);lv_obj_remove_flag(toast_label,LV_OBJ_FLAG_HIDDEN);lv_obj_move_foreground(toast_label);toast_until=esp_timer_get_time()+3800000;}
static cJSON *find_session(const char *id){cJSON *a; cJSON_ArrayForEach(a,array("sessions")){if(!strcmp(str(a,"id"),id))return a;}return NULL;}
static bool matching(cJSON *a){
    const char *st=str(a,"state");
    bool active=!strcmp(activity,"all")||(!strcmp(activity,"recent")&&yes(a,"recent"))||(!strcmp(activity,"working")&&(!strcmp(st,"working")||!strcmp(st,"queued")))||(!strcmp(activity,"attention")&&(!strcmp(st,"blocked")||!strcmp(st,"error")));
    return active&&yes(a,"is_agent")&&(!strcmp(filter,"all")||(!strcmp(filter,"hermes-remote")&&is_hermes(a))||!strcmp(filter,str(a,"agent")))&&(!strcmp(machine,"all")||!strcmp(machine,str(a,"machine")));}
static void logo(lv_obj_t *parent,const char *id,int x,int y,bool small){
    const lv_image_dsc_t *source=brand_icon(id,small,dense);
    if(!source){const char *symbol=!strcmp(id,"hermes")?LV_SYMBOL_CHARGE:!strcmp(id,"codex")?LV_SYMBOL_EDIT:(!strcmp(id,"project")||!strcmp(id,"downloads"))?LV_SYMBOL_DIRECTORY:!strcmp(id,"obs")?LV_SYMBOL_VIDEO:LV_SYMBOL_KEYBOARD;text(parent,symbol,x,y,40,&deck_font_28,MUTED);return;}
    lv_obj_t *image=lv_image_create(parent);lv_image_set_src(image,source);lv_obj_set_pos(image,P(x+(source->header.h-source->header.w)/2),P(y));lv_obj_remove_flag(image,LV_OBJ_FLAG_CLICKABLE);
}
static const char *short_state(const char *value){return !strcmp(value,"blocked")?"Needs you":state_name(value);}
static void metrics_text(char *out,size_t len){cJSON *n,*node=NULL;cJSON_ArrayForEach(n,get(get(state,"homelab"),"hosts"))if(!strcmp(str(n,"id"),"hermes-host"))node=n;if(node&&yes(node,"online"))snprintf(out,len,"remote host CPU %d%% · RAM %d%%",number(node,"cpu"),number(node,"ram"));else snprintf(out,len,"remote host metrics unavailable");}
static lv_obj_t *avatar(lv_obj_t *parent,int x,int y){
    lv_obj_t *o=lv_image_create(parent);lv_image_set_src(o,dot_frame(0,0));lv_obj_set_pos(o,x,y);lv_obj_remove_flag(o,LV_OBJ_FLAG_CLICKABLE);return o;
}
static void accent(lv_obj_t *p,uint32_t color){
    lv_obj_set_style_bg_grad_color(p,lv_color_hex(0x111a28),0);lv_obj_set_style_bg_grad_dir(p,LV_GRAD_DIR_VER,0);
    lv_obj_set_style_border_color(p,lv_color_hex(color),0);
}
static const char *phase(cJSON *a){const char *v=str(a,"phase");return *v?v:short_state(str(a,"state"));}
static void activity_card(lv_obj_t *parent,cJSON *a,int x,int y,int w,int h){
    lv_obj_t *b=button(parent,NULL,x,y,w,h,"session",str(a,"id"),false);
    const char *st=fresh()&&connected?str(a,"state"):"disconnected";
    lv_obj_set_style_border_color(b,lv_color_hex(!strcmp(st,"working")?0x365c51:LINE),0);
    logo(b,str(a,"agent"),12,12,true);
    text(b,str(a,"name"),52,10,w-156,&deck_font_14,MUTED);
    lv_obj_t *status=text(b,short_state(st),w-112,10,100,&deck_font_12,state_color(st));lv_obj_set_style_text_align(status,LV_TEXT_ALIGN_RIGHT,0);
    lv_obj_t *title=text(b,str(a,"title"),12,38,w-24,&deck_font_20,TEXT);lv_obj_set_height(title,dense?42:26);
}
static bool active_session(cJSON *a){const char *v=str(a,"state");return !strcmp(v,"working")||!strcmp(v,"blocked")||!strcmp(v,"error")||!strcmp(v,"queued");}
static void home(void){
    bool live=fresh()&&yes(hermes(),"connected");cJSON *counts=get(hermes(),"counts");
    text(body,"Hermes · Hermes host",0,0,330,&deck_font_24,TEXT);home_age=text(body,"",0,29,390,&deck_font_12,MUTED);
    char label[80];const char *names[]={"Active","Need you"},*targets[]={"working","attention"};
    for(int i=0;i<2;i++){
        int n=i?number(counts,"blocked")+number(counts,"error"):number(counts,"active");
        if(live){if(!i&&n>4)snprintf(label,sizeof(label),"%02d Active (+%d)",n,n-4);else snprintf(label,sizeof(label),"%02d  %s",n,names[i]);}else snprintf(label,sizeof(label),"--  %s",names[i]);
        button(body,label,438+i*170,0,160,40,"activity_home",targets[i],false);
    }
    int active=0;cJSON *a;cJSON_ArrayForEach(a,array("sessions"))if(is_hermes(a)&&active_session(a))active++;
    lv_obj_t *list=box(body,0,48,500,176,PANEL);int shown=0;
    cJSON_ArrayForEach(a,array("sessions")){
        if(!is_hermes(a)||(active&&!active_session(a)))continue;
        if(shown>=4)break;
        lv_obj_t *row=button(list,NULL,6,4+shown*42,488,40,"session",str(a,"id"),false);lv_obj_set_style_bg_color(row,lv_color_hex(active?0x182b32:PANEL),0);
        logo(row,"hermes",6,7,true);text(row,str(a,"title"),42,1,277,&deck_font_16,TEXT);
        char meta[150];snprintf(meta,sizeof(meta),"%s · %s",phase(a),*str(a,"profile")?str(a,"profile"):str(a,"machine"));text(row,meta,42,23,352,&deck_font_12,MUTED);
        text(row,live?short_state(str(a,"state")):"Unconfirmed",326,3,96,&deck_font_12,state_color(str(a,"state")));
        lv_obj_t *open=button(row,"Open",420,0,68,40,"hermes_open",str(a,"id"),false);if(!live||pending)lv_obj_add_state(open,LV_STATE_DISABLED);
        shown++;
    }
    if(!shown){text(list,live?"No active runs reported":"Connecting to Hermes",14,34,472,&deck_font_20,TEXT);text(list,live?"Recent sessions will appear here.":"Checking the remote host source…",14,76,472,&deck_font_16,MUTED);button(list,"Open Hermes on Mac",14,120,260,44,"hermes_open","",false);}
    
    lv_obj_t *context=box(body,512,48,256,176,PANEL);cJSON *job=get(hermes(),"next_job");if(!cJSON_IsObject(job))job=cJSON_GetArrayItem(get(hermes(),"jobs"),0);
    text(context,"NEXT SCHEDULED",12,8,232,&deck_font_12,ORANGE);
    lv_obj_t *name=text(context,*str(job,"label")?str(job,"label"):*str(job,"name")?str(job,"name"):"No scheduled job reported",12,31,232,&deck_font_16,TEXT);lv_obj_set_height(name,40);
    time_hint(job,"next_run",label,sizeof(label));home_nexttime=text(context,label,12,76,232,&deck_font_12,MUTED);
    lv_obj_t *line=box(context,12,99,232,1,LINE);lv_obj_set_style_radius(line,0,0);
    text(context,"MODEL",12,109,232,&deck_font_12,MUTED);cJSON *model=get(hermes(),"model");name=text(context,*str(model,"name")?str(model,"name"):"Not reported",12,131,232,&deck_font_16,BLUE);lv_obj_set_height(name,38);
    text(body,"APPLICATIONS",0,232,188,&deck_font_12,MUTED);last_action=text(body,"",194,232,574,&deck_font_12,BLUE);
    int slot=0;const char *first="hermes";cJSON *f=NULL;cJSON_ArrayForEach(a,array("favorites"))if(!strcmp(str(a,"id"),first))f=a;
    for(int i=-1;i<cJSON_GetArraySize(array("favorites"))&&slot<6;i++){
        a=i<0?f:cJSON_GetArrayItem(array("favorites"),i);if(!a||(i>=0&&!strcmp(str(a,"id"),"hermes")))continue;
        const char *id=str(a,"id");lv_obj_t *b=button(body,NULL,slot++*130,252,118,48,"launch",id,false);logo(b,id,6,11,true);text(b,str(a,"label"),38,16,75,&deck_font_14,TEXT);
    }
    text(body,"remote host & AUTOMATIONS",0,304,768,&deck_font_12,MUTED);
    const char *titles[]={"Jobs","Workspaces","Shortcuts","remote host SSH","remote host panel","NAS files"},*icons[]={"hermes","vscode","shortcuts","terminal","lab_status","downloads"},*kinds[]={"launch_view","launch_view","launch_view","lab_ssh","lab_dashboard","lab_storage"},*ids[]={"hermes","workflows","shortcuts","hermes-host","hermes-host","nas"};
    for(int i=0;i<6;i++){lv_obj_t *b=button(body,i==1?titles[i]:NULL,i*130,324,118,48,kinds[i],ids[i],false);if(i!=1){logo(b,icons[i],6,11,true);text(b,titles[i],38,16,75,&deck_font_14,TEXT);}}
}
static void hermes_jobs(void){
    if(*hermes_challenge){
        lv_obj_t *p=box(body,0,64,768,244,PANEL);text(p,"REVIEW · Hermes host",16,14,736,&deck_font_12,ORANGE);lv_obj_t *l=text(p,hermes_title,16,48,736,&deck_font_24,TEXT);lv_obj_set_height(l,56);l=text(p,hermes_description,16,116,736,&deck_font_16,MUTED);lv_obj_set_height(l,78);text(p,"Single-use confirmation · Expires in 30 seconds",16,214,736,&deck_font_12,MUTED);
        button(body,"Cancel",0,324,140,48,"hermes_cancel","",false);button(body,"Open Hermes",152,324,212,48,"hermes_open","",false);lv_obj_t *b=button(body,pending?"Request sent…":"Confirm action",556,324,212,48,"hermes_confirm",hermes_challenge,true);if(pending||!fresh())lv_obj_add_state(b,LV_STATE_DISABLED);return;
    }
    cJSON *h=hermes(),*jobs=get(h,"jobs");
    if(*hermes_job_id){
        cJSON *job=NULL,*j;cJSON_ArrayForEach(j,jobs)if(!strcmp(str(j,"id"),hermes_job_id))job=j;
        if(!job){hermes_job_id[0]=0;return;}
        lv_obj_t *p=box(body,0,64,768,244,PANEL);text(p,str(job,"label"),16,16,736,&deck_font_24,TEXT);char msg[180],when[70];time_hint(job,"next_run",when,sizeof(when));snprintf(msg,sizeof(msg),"Next: %s",yes(job,"paused")?"Paused · No next run":when);text(p,msg,16,76,736,&deck_font_16,MUTED);time_hint(job,"last_run",when,sizeof(when));snprintf(msg,sizeof(msg),"Last: %s · %s",when,str(job,"last_state"));text(p,msg,16,115,736,&deck_font_16,MUTED);snprintf(msg,sizeof(msg),"Reported failures: %d",number(job,"failure_count"));text(p,msg,16,158,736,&deck_font_16,number(job,"failure_count")?ORANGE:TEXT);
        button(body,"Back",0,324,116,48,"hermes_cancel","",false);cJSON *action;int i=0;cJSON_ArrayForEach(action,get(h,"actions")){if(strcmp(str(action,"entity_id"),hermes_job_id))continue;lv_obj_t *b=button(body,str(action,"label"),128+i*216,324,204,48,"hermes_prepare",str(action,"target"),false);if(pending||!yes(h,"connected"))lv_obj_add_state(b,LV_STATE_DISABLED);if(++i==3)break;}return;
    }
    text(body,"Scheduled jobs · Hermes host · Tap to inspect",0,44,768,&deck_font_12,MUTED);cJSON *j;int i=0;cJSON_ArrayForEach(j,jobs){
        if(i==6)break;
        lv_obj_t *b=button(body,NULL,(i%3)*260,66+(i/3)*124,248,116,"hermes_job",str(j,"id"),false);lv_obj_t *l=text(b,str(j,"label"),12,10,224,&deck_font_16,TEXT);lv_obj_set_height(l,40);char when[70],info[130];time_hint(j,"next_run",when,sizeof(when));snprintf(info,sizeof(info),"%s · %s",yes(j,"paused")?"Paused":"Next",yes(j,"paused")?"No next run":when);text(b,info,12,60,224,&deck_font_12,MUTED);text(b,*str(j,"last_state")?str(j,"last_state"):"No result reported",12,88,224,&deck_font_12,number(j,"failure_count")?ORANGE:BLUE);i++;
    }
    if(!i)text(body,yes(h,"connected")?"No scheduled jobs reported":"Hermes source unavailable",16,160,736,&deck_font_20,MUTED);
    button(body,"Refresh",0,328,118,44,"hermes_refresh","",false);button(body,"Open Hermes",130,328,182,44,"hermes_open","",false);char info[90],target[20];int current=number(h,"job_page"),pages=number(h,"job_pages");if(pages<1)pages=1;snprintf(info,sizeof(info),"%d jobs · %d / %d",number(h,"job_count"),current+1,pages);text(body,info,330,342,270,&deck_font_14,MUTED);snprintf(target,sizeof(target),"%d",current?current-1:0);lv_obj_t *b=button(body,LV_SYMBOL_LEFT,620,328,68,44,"hermes_jobs",target,false);if(!current||pending)lv_obj_add_state(b,LV_STATE_DISABLED);snprintf(target,sizeof(target),"%d",current+1);b=button(body,LV_SYMBOL_RIGHT,700,328,68,44,"hermes_jobs",target,false);if(current+1>=pages||pending)lv_obj_add_state(b,LV_STATE_DISABLED);
}
static void apps(void){
    cJSON *launch=get(state,"launchpad");text(body,"Actions",0,7,156,&deck_font_24,TEXT);
    const char *names[]={"Apps","Workspaces","Mac shortcuts","Hermes jobs"},*tabs[]={"apps","workflows","shortcuts","hermes"};
    for(int i=0;i<4;i++)button(body,names[i],168+i*150,0,142,40,"launch_tab",tabs[i],!strcmp(launch_tab,tabs[i]));
    if(*hermes_challenge||!strcmp(launch_tab,"hermes")){hermes_jobs();}
    else if(!strcmp(launch_tab,"apps")){
        int count=cJSON_GetArraySize(array("favorites"))+cJSON_GetArraySize(get(launch,"apps"));
        char note[90];snprintf(note,sizeof(note),"%d apps & folders · Open on your Mac",count);text(body,note,0,43,768,&deck_font_12,MUTED);
        for(int i=0;i<count&&i<18;i++){
            int base=cJSON_GetArraySize(array("favorites"));cJSON *f=cJSON_GetArrayItem(i<base?array("favorites"):get(launch,"apps"),i<base?i:i-base);const char *id=str(f,"id");
            lv_obj_t *b=button(body,NULL,(i%6)*130,64+(i/6)*102,118,96,"launch",id,false);
            logo(b,id,37,5,false);lv_obj_t *l=text(b,str(f,"label"),4,68,110,&deck_font_16,TEXT);lv_obj_set_style_text_align(l,LV_TEXT_ALIGN_CENTER,0);
        }
    }else if(!strcmp(launch_tab,"workflows")){
        text(body,"One tap opens the listed tools. OBS opens without starting a recording.",0,43,768,&deck_font_12,MUTED);
        int i=0;cJSON *f;cJSON_ArrayForEach(f,get(launch,"workflows")){
            lv_obj_t *b=button(body,NULL,(i%3)*260,64+(i/3)*154,248,144,"workspace",str(f,"id"),false);
            logo(b,str(f,"icon"),12,13,true);text(b,str(f,"label"),52,16,184,&deck_font_20,TEXT);
            lv_obj_t *l=text(b,str(f,"description"),14,55,220,&deck_font_16,MUTED);lv_obj_set_height(l,38);
            text(b,"Open workspace  "LV_SYMBOL_RIGHT,14,118,220,&deck_font_14,ORANGE);if(++i==6)break;
        }
    }else if(*shortcut_challenge){
        text(body,"REVIEW MACOS SHORTCUT",0,55,768,&deck_font_12,ORANGE);
        lv_obj_t *p=box(body,0,80,768,234,PANEL);logo(p,"shortcuts",16,18,false);
        lv_obj_t *l=text(p,shortcut_label,84,24,660,&deck_font_24,TEXT);lv_obj_set_height(l,64);
        text(p,"Runs the existing shortcut on your Mac with its configured actions.",18,108,730,&deck_font_16,MUTED);
        text(p,"Review those actions in Shortcuts if needed. Confirmation expires in 30 seconds.",18,155,730,&deck_font_14,MUTED);
        button(body,"Cancel",0,328,120,44,"shortcut_cancel","",false);
        button(body,"Open Shortcuts",132,328,184,44,"launch","shortcuts",false);
        lv_obj_t *b=button(body,pending?"Starting…":"Run shortcut",584,328,184,44,"shortcut_confirm",shortcut_challenge,true);if(pending||!fresh())lv_obj_add_state(b,LV_STATE_DISABLED);
    }else{
        cJSON *job=get(launch,"job");char info[270];
        if(cJSON_IsObject(job))snprintf(info,sizeof(info),"%s · %s",str(job,"label"),str(job,"message"));
        else snprintf(info,sizeof(info),"%s",yes(launch,"available")?"Your macOS shortcuts · Tap to review before running":"Shortcuts unavailable · Check permissions on your Mac");
        text(body,info,0,44,768,&deck_font_12,cJSON_IsObject(job)?ORANGE:MUTED);
        int count=cJSON_GetArraySize(get(launch,"shortcuts")),pages=(count+8)/9;if(pages<1)pages=1;if(launch_page>=pages)launch_page=pages-1;
        for(int i=launch_page*9;i<count&&i<(launch_page+1)*9;i++){
            cJSON *f=cJSON_GetArrayItem(get(launch,"shortcuts"),i);int slot=i%9;
            lv_obj_t *b=button(body,NULL,(slot%3)*260,66+(slot/3)*88,248,80,"shortcut_prepare",str(f,"id"),false);
            logo(b,"shortcuts",10,10,true);lv_obj_t *l=text(b,str(f,"label"),48,11,188,&deck_font_16,TEXT);lv_obj_set_height(l,34);
            text(b,"Review & run  "LV_SYMBOL_RIGHT,12,60,224,&deck_font_12,MUTED);
            if(!yes(launch,"available")||pending||(job&&!strcmp(str(job,"state"),"running")))lv_obj_add_state(b,LV_STATE_DISABLED);
        }
        button(body,"Refresh",0,334,118,38,"shortcut_refresh","",false);button(body,"Edit on Mac",130,334,144,38,"launch","shortcuts",false);
        char pos[70];snprintf(pos,sizeof(pos),"%d shortcuts · %d / %d",count,launch_page+1,pages);text(body,pos,294,347,304,&deck_font_14,MUTED);
        lv_obj_t *b=button(body,LV_SYMBOL_LEFT,620,334,68,38,"launch_prev","",false);if(!launch_page)lv_obj_add_state(b,LV_STATE_DISABLED);
        b=button(body,LV_SYMBOL_RIGHT,700,334,68,38,"launch_next","",false);if(launch_page+1>=pages)lv_obj_add_state(b,LV_STATE_DISABLED);
    }
}
static void standby_page(void){
    lv_obj_t *root=lv_screen_active();
    standby_root=box(root,0,0,800,480,BG);lv_obj_set_style_radius(standby_root,0,0);lv_obj_set_style_border_width(standby_root,0,0);
    text(standby_root,"COMPANION",44,30,330,&deck_font_28,TEXT);text(standby_root,"YOUR CHATGPT DOT",44,66,330,&deck_font_12,ORANGE);
    lv_obj_t *stage=box(standby_root,24,94,340,306,0x172330);accent(stage,0x34475a);lv_obj_set_style_radius(stage,28,0);
    dot_image=avatar(stage,122,97);
    lv_image_set_pivot(dot_image,dot_frame(0,0)->header.w/2,dot_frame(0,0)->header.h/2);lv_image_set_scale(dot_image,384);
    dot_status=text(standby_root,"Agent activity",408,102,348,&deck_font_28,TEXT);
    standby_summary=text(standby_root,"",408,148,348,&deck_font_16,MUTED);lv_obj_set_height(standby_summary,60);
    standby_task=text(standby_root,"",408,224,348,&deck_font_24,TEXT);lv_obj_set_height(standby_task,112);
    text(standby_root,"Hermes · Hermes host · Reported activity",408,356,348,&deck_font_12,MUTED);
    text(standby_root,"Tap anywhere to return to your workspace",44,437,710,&deck_font_16,MUTED);
}
void ui_standby(void){if(!strcmp(route,"standby"))return;snprintf(return_route,sizeof(return_route),"%s",route);strcpy(route,"standby");board_standby();dirty=true;view_changed();}
void ui_wake(void){board_wake();if(!strcmp(route,"standby")){snprintf(route,sizeof(route),"%s",return_route);dirty=true;view_changed();}}
static void update_dot(void){
    if(!dot_image&&!header_dot)return;
    const cJSON *counts=get(hermes(),"counts");int working=number(counts,"working"),blocked=number(counts,"blocked"),errors=number(counts,"error");
    bool live=fresh()&&yes(hermes(),"connected");int mode=0;const char *label="All quiet";
    if(!live)label="Feed disconnected";
    else if(errors){mode=3;label="Check an agent";}
    else if(blocked){mode=2;label="Needs your input";}
    else if(working){mode=1;label="Agents at work";cJSON *a;cJSON_ArrayForEach(a,array("sessions")){if(is_hermes(a)&&!strcmp(str(a,"state"),"working")&&(strstr(phase(a),"test")||strstr(phase(a),"Review"))){mode=4;label="Checking the work";break;}}}
    else if(number(counts,"unknown")){label="Activity unconfirmed";}
    else if(esp_timer_get_time()<celebrate_until){mode=5;label="Work completed";}
    set_text(dot_status,label);
    if(standby_summary){char info[150];snprintf(info,sizeof(info),live?"%d working · %d need you\nHermes on Hermes host":"Reconnect Hermes on remote host to restore activity",working,blocked+errors);set_text(standby_summary,info);}
    if(standby_task){cJSON *a,*chosen=NULL;cJSON_ArrayForEach(a,array("sessions")){if(is_hermes(a)&&(!strcmp(str(a,"state"),"working")||!strcmp(str(a,"state"),"blocked")||!strcmp(str(a,"state"),"error"))){chosen=a;break;}}set_text(standby_task,!live?"Live updates unavailable":chosen?str(chosen,"title"):"Ready for your next idea");}
    int64_t now=esp_timer_get_time();int interval=mode==0?350000:220000;
    if(avatar_mode!=mode){avatar_mode=mode;avatar_frame=0;avatar_tick=0;}
    if(now-avatar_tick>=interval){if(dot_image)lv_image_set_src(dot_image,dot_frame(mode,avatar_frame));if(header_dot)lv_image_set_src(header_dot,dot_badge_frame(mode,avatar_frame));avatar_frame++;avatar_tick=now;}
}
static void machine_changed(lv_event_t *e){lv_dropdown_get_selected_str(lv_event_get_target(e),machine,sizeof(machine));if(!strcmp(machine,"All machines"))strcpy(machine,"all");page=0;dirty=true;}
static void tool_changed(lv_event_t *e){const char *ids[]={"hermes-remote","all","codex","claude-code"};unsigned n=lv_dropdown_get_selected(lv_event_get_target(e));snprintf(filter,sizeof(filter),"%s",ids[n<4?n:0]);page=0;dirty=true;view_changed();}
static lv_obj_t *dropdown(const char *options,int selected,int x,int width,lv_event_cb_t callback){
    lv_obj_t *m=lv_dropdown_create(body);lv_obj_set_pos(m,P(x),0);lv_obj_set_size(m,P(width),P(42));lv_obj_set_style_text_font(m,F(&deck_font_14),0);lv_obj_set_style_pad_top(m,12,0);
    lv_obj_set_style_bg_color(m,lv_color_hex(PANEL),0);lv_obj_set_style_text_color(m,lv_color_hex(TEXT),0);lv_obj_set_style_border_color(m,lv_color_hex(LINE),0);lv_obj_set_style_radius(m,10,0);
    lv_obj_t *list=lv_dropdown_get_list(m);lv_obj_set_style_bg_color(list,lv_color_hex(PANEL),0);lv_obj_set_style_text_color(list,lv_color_hex(TEXT),0);lv_obj_set_style_text_font(list,F(&deck_font_16),0);lv_obj_set_style_border_color(list,lv_color_hex(LINE),0);lv_obj_set_style_pad_ver(list,10,0);lv_obj_set_style_pad_row(list,12,0);lv_obj_set_style_bg_color(list,lv_color_hex(ORANGE),LV_PART_SELECTED|LV_STATE_CHECKED);lv_obj_set_style_text_color(list,lv_color_hex(BG),LV_PART_SELECTED|LV_STATE_CHECKED);
    lv_dropdown_set_options(m,options);lv_dropdown_set_selected(m,selected);lv_obj_add_event_cb(m,callback,LV_EVENT_VALUE_CHANGED,NULL);return m;
}
static void pagination(int count,int pages,const char *unit){
    char footer[100];snprintf(footer,sizeof(footer),"%d %s%s",count,unit,(!strcmp(route,"agents")&&!strcmp(activity,"recent"))?" · 24h, active or unknown age":"");text(body,footer,0,345,510,&deck_font_14,MUTED);
    lv_obj_t *p=button(body,LV_SYMBOL_LEFT,552,332,56,40,"prev","",false),*n=button(body,LV_SYMBOL_RIGHT,712,332,56,40,"next","",false);
    char position[40];snprintf(position,sizeof(position),"%d / %d",page+1,pages);lv_obj_t *label=text(body,position,613,345,94,&deck_font_14,TEXT);lv_obj_set_style_text_align(label,LV_TEXT_ALIGN_CENTER,0);
    if(page==0)lv_obj_add_state(p,LV_STATE_DISABLED);
    if(page+1>=pages)lv_obj_add_state(n,LV_STATE_DISABLED);
}
static void agents(void){
    text(body,"Sessions",0,8,330,&deck_font_24,TEXT);
    int selected_tool=0;const char *ids[]={"hermes-remote","all","codex","claude-code"};for(int i=0;i<4;i++)if(!strcmp(filter,ids[i]))selected_tool=i;
    dropdown("Hermes remote host\nAll sources\nCodex\nClaude",selected_tool,362,174,tool_changed);
    char options[512]="All machines";int selected_machine=0,idx=0;cJSON *entry;
    cJSON_ArrayForEach(entry,array("machines")){const char *name=str(entry,"name");if(strlen(options)+strlen(name)+2>=sizeof(options))break;strcat(options,"\n");strcat(options,name);idx++;if(!strcmp(machine,name))selected_machine=idx;}
    if(!selected_machine)strcpy(machine,"all");
    dropdown(options,selected_machine,548,220,machine_changed);
    const char *names[]={"Active","Needs you","Recent","All"},*values[]={"working","attention","recent","all"};
    for(int i=0;i<4;i++)button(body,names[i],i*195,48,183,40,"activity",values[i],!strcmp(activity,values[i]));
    int count=0;cJSON *a;cJSON_ArrayForEach(a,array("sessions"))if(matching(a))count++;
    int per_page=6;int pages=(count+per_page-1)/per_page;if(pages<1)pages=1;if(page>=pages)page=pages-1;
    int index=0,slot=0;
    cJSON_ArrayForEach(a,array("sessions")){
        if(!matching(a))continue;
        if(index++<page*per_page)continue;
        if(slot>=per_page)break;
        int x=(slot%3)*260,y=96+(slot/3)*112;slot++;
        activity_card(body,a,x,y,248,104);
        lv_obj_t *card=lv_obj_get_child(body,-1);
        // Compact cards reserve a bottom line for the actual operation and machine.
        lv_obj_t *title=lv_obj_get_child(card,3);lv_obj_set_y(title,40);lv_obj_set_height(title,42);
        char meta[130],age[64];time_hint(a,"last_activity",age,sizeof(age));snprintf(meta,sizeof(meta),"%s · %s",is_hermes(a)?str(a,"profile"):str(a,"machine"),age);text(card,meta,12,87,224,&deck_font_12,state_color(str(a,"state")));

    }
    if(!count){text(body,connected?"No matching sessions":"Waiting for your Mac",80,169,640,&deck_font_24,TEXT);text(body,connected?"Try another filter, or choose All for history.":"Sessions will return when your Mac reconnects.",80,212,640,&deck_font_16,MUTED);}
    pagination(count,pages,"sessions");
}
static void detail(void){
    cJSON *a=find_session(selected);button(body,LV_SYMBOL_LEFT,0,0,44,44,"back_detail","",false);
    if(a)logo(body,str(a,"agent"),58,5,true);
    text(body,a?str(a,"name"):"Session",104,0,600,&deck_font_24,TEXT);text(body,selected,104,31,600,&deck_font_14,MUTED);
    if(!a){text(body,strcmp(str(state,"view"),"detail")?"Loading session…":"This session is no longer available",20,135,720,&deck_font_24,MUTED);return;}
    lv_obj_t *p=box(body,0,62,468,220,PANEL);accent(p,0x3a4f66);
    lv_obj_t *title=text(p,str(a,"title"),16,14,436,&deck_font_24,TEXT);lv_obj_set_height(title,62);
    const char *st=fresh()&&connected?str(a,"state"):"disconnected";
    text(p,short_state(st),16,82,436,&deck_font_16,state_color(st));
    text(p,phase(a),16,109,436,&deck_font_20,TEXT);
    char facts[170];snprintf(facts,sizeof(facts),"%s · %s",str(a,"machine"),str(a,"source_label"));text(p,facts,16,145,436,&deck_font_14,MUTED);
    detail_elapsed=text(p,"",16,165,436,&deck_font_12,MUTED);
    cJSON *context=get(a,"context_percent"),*tokens=get(a,"tokens"),*progress=get(a,"progress");
    if(cJSON_IsNumber(context)){char age[60];time_hint(a,"context_observed_at",age,sizeof(age));snprintf(facts,sizeof(facts),"Context %d%% · Reported %s",context->valueint,age);}
    else if(cJSON_IsNumber(tokens))snprintf(facts,sizeof(facts),"Session usage · %d reported tokens",tokens->valueint);
    else if(cJSON_IsNumber(progress))snprintf(facts,sizeof(facts),"Reported progress %d%%",progress->valueint);
    else snprintf(facts,sizeof(facts),"Progress / context not reported");
    text(p,facts,16,183,436,&deck_font_14,BLUE);
    p=box(body,480,62,288,220,PANEL);text(p,"LATEST ACTIVITY",14,14,260,&deck_font_12,MUTED);
    cJSON *event;int i=0;cJSON_ArrayForEach(event,get(a,"timeline")){
        text(p,str(event,"label"),14,43+i*54,260,&deck_font_16,TEXT);
        char meta[110];snprintf(meta,sizeof(meta),"%s · %s",str(event,"state"),str(event,"time_label"));text(p,meta,14,67+i*54,260,&deck_font_12,MUTED);if(++i==3)break;
    }
    if(!i)text(p,"No detailed events reported",14,66,260,&deck_font_16,MUTED);
    lv_obj_t *b=button(body,pending?"Request sent…":is_hermes(a)?"Open Hermes":"Open on Mac  "LV_SYMBOL_RIGHT,0,324,248,48,is_hermes(a)?"hermes_open":"focus",selected,true);
    if(!fresh()||!connected||pending)lv_obj_add_state(b,LV_STATE_DISABLED);
    if(is_hermes(a)){
        cJSON *action;int i=0;cJSON_ArrayForEach(action,get(hermes(),"actions")){if(strcmp(str(action,"entity_id"),str(a,"id")))continue;button(body,str(action,"label"),260+i*172,324,160,48,"hermes_prepare",str(action,"target"),false);if(++i==3)break;}
    }else text(body,str(a,"where"),266,334,502,&deck_font_14,MUTED);

}
static void notices(void){
    text(body,"Alerts · All sources",0,6,420,&deck_font_24,TEXT);int count=cJSON_GetArraySize(array("notice_groups"));char summary[80];snprintf(summary,sizeof(summary),"%d unread groups",number(state,"unread_count"));lv_obj_t *label=text(body,summary,500,14,268,&deck_font_14,ORANGE);lv_obj_set_style_text_align(label,LV_TEXT_ALIGN_RIGHT,0);
    if(!count){text(body,"All clear",80,143,650,&deck_font_28,TEXT);text(body,"Completed work and requests for attention appear here.",80,188,650,&deck_font_16,MUTED);return;}
    int pages=(count+2)/3;if(page>=pages)page=pages-1;
    for(int i=0;i<3;i++){
        cJSON *a=cJSON_GetArrayItem(array("notice_groups"),page*3+i);if(!a)break;
        int y=48+i*86;lv_obj_t *b=button(body,NULL,0,y,678,76,"session",str(a,"session_id"),false);
        const char *agent=str(a,"agent");logo(b,!strcmp(agent,"Codex")?"codex":!strcmp(agent,"Hermes")?"hermes":!strcmp(agent,"Claude")?"claude-code":"terminal",12,15,true);
        lv_obj_t *title=text(b,str(a,"title"),58,10,470,&deck_font_16,number(a,"unread")?TEXT:MUTED);lv_obj_set_height(title,P(38));
        lv_obj_t *time=text(b,str(a,"time_label"),538,13,128,&deck_font_12,MUTED);lv_obj_set_style_text_align(time,LV_TEXT_ALIGN_RIGHT,0);
        char meta[120];snprintf(meta,sizeof(meta),"%s · %s · %s",!strcmp(str(a,"provider"),"hermes-remote")?"Hermes remote host":!strcmp(str(a,"provider"),"chatgpt")?"ChatGPT":"Herdr",str(a,"machine"),short_state(str(a,"state")));text(b,meta,58,53,368,&deck_font_12,MUTED);
        snprintf(meta,sizeof(meta),"%d %s · %d unread",number(a,"count"),number(a,"count")==1?"event":"events",number(a,"unread"));label=text(b,meta,436,53,230,&deck_font_12,number(a,"unread")?ORANGE:MUTED);lv_obj_set_style_text_align(label,LV_TEXT_ALIGN_RIGHT,0);
        lv_obj_t *read=button(body,"Read",688,y,80,76,"seen_group",str(a,"through"),false);if(!number(a,"unread")||pending)lv_obj_add_state(read,LV_STATE_DISABLED);
    }
    pagination(count,pages,"groups");
}
static void update_system(void){
    cJSON *stats=get(state,"stats"),*counts=get(state,"counts");
    char values[4][80],notes[4][100];
    snprintf(values[0],80,fresh()?"%d%%":"--",number(stats,"cpu"));snprintf(values[1],80,fresh()?"%d%%":"--",number(stats,"ram"));snprintf(values[2],80,"%u KiB",(unsigned)esp_get_free_heap_size()/1024);snprintf(values[3],80,"%s",fresh()?"USB connected":"Offline");
    snprintf(notes[0],100,"Mac processor usage");snprintf(notes[1],100,"Mac memory usage");snprintf(notes[2],100,"ESP32-S3 · Native 800 × 480");
    if(fresh()&&connected)snprintf(notes[3],100,"%d working · %d need you",number(counts,"working"),number(counts,"blocked")+number(counts,"error"));else snprintf(notes[3],100,"Live activity unavailable");
    for(int i=0;i<4;i++){set_text(system_values[i],values[i]);set_text(system_notes[i],notes[i]);}
    cJSON *sources=get(state,"sources"),*nodes=get(get(state,"homelab"),"hosts");
    for(int i=0;i<5;i++){
        bool live=fresh()&&(i<2?yes(sources,i==0?"herdr":"chatgpt"):yes(cJSON_GetArrayItem(nodes,i-2),"online"));
        set_text(system_links[i],live?"Ready":"Unavailable");if(system_links[i])lv_obj_set_style_text_color(system_links[i],lv_color_hex(live?GREEN:MUTED),0);
    }
}
static void system_page(void){
    text(body,"System",0,6,760,&deck_font_24,TEXT);
    const char *names[]={"MAC CPU","MAC MEMORY","PANEL FREE HEAP","DESK DECK"};
    for(int i=0;i<4;i++){lv_obj_t *p=box(body,(i%2)*390,48+(i/2)*132,378,120,PANEL);text(p,names[i],18,13,342,&deck_font_12,MUTED);system_values[i]=text(p,"",18,39,342,&deck_font_28,i==3?(fresh()?GREEN:ORANGE):TEXT);system_notes[i]=text(p,"",18,87,342,&deck_font_14,MUTED);}
    const char *links[]={"Herdr","ChatGPT","Homelab","Hermes host","NAS"};
    text(body,"CONNECTIONS",0,317,768,&deck_font_12,MUTED);
    for(int i=0;i<5;i++){lv_obj_t *p=box(body,i*156,334,144,38,PANEL);text(p,links[i],10,5,124,&deck_font_14,TEXT);system_links[i]=text(p,"",10,23,124,&deck_font_12,MUTED);}
    update_system();
}
static void settings(void){
    text(body,"Display",0,3,500,&deck_font_24,TEXT);text(body,"First tap returns to your workspace",0,34,750,&deck_font_14,MUTED);button(body,"Diagnostics",410,0,174,44,"nav","system",false);button(body,"Check shape",410,322,174,44,"nav","calibration",false);button(body,"Show Dot",594,0,174,44,"standby","",false);
    lv_obj_t *p=box(body,0,54,768,82,PANEL);text(p,"Brightness",18,7,600,&deck_font_16,TEXT);
    const char *levels[]={"35%","60%","85%","100%"},*nums[]={"35","60","85","100"};for(int i=0;i<4;i++)button(p,levels[i],18+i*184,32,180,42,"brightness",nums[i],brightness==atoi(nums[i]));
    p=box(body,0,144,768,82,PANEL);text(p,"Dot standby after inactivity",18,7,600,&deck_font_16,TEXT);
    const char *times[]={"Off","1 min","5 min","15 min"},*mins[]={"0","1","5","15"};for(int i=0;i<4;i++)button(p,times[i],18+i*184,32,180,42,"idle",mins[i],idle_minutes==atoi(mins[i]));
    p=box(body,0,234,768,82,PANEL);text(p,"Text size",18,7,600,&deck_font_16,TEXT);
    button(p,"Comfort · Larger text",18,32,360,42,"density","0",!dense);button(p,"Compact · More information",390,32,360,42,"density","1",dense);
    text(body,"800 × 480 · Rotated 180°",0,338,390,&deck_font_12,MUTED);
}
static lv_obj_t *lab_values[9],*lab_notes[9],*lab_bars[9],*lab_status,*lab_counts[3],*lab_ages[3],*lab_states[3];
static char lab_tab[16]="overview",lab_container[65]="",lab_challenge[64]="",lab_confirm_title[128]="",lab_confirm_host[64]="";
static cJSON *lab_data(void){return get(state,"homelab");}
static cJSON *lab_node(void){cJSON *n;cJSON_ArrayForEach(n,get(lab_data(),"hosts"))if(!strcmp(str(n,"id"),str(lab_data(),"selected")))return n;return NULL;}
static cJSON *lab_container_data(void){cJSON *c;cJSON_ArrayForEach(c,get(lab_data(),"containers"))if(!strcmp(str(c,"id"),lab_container))return c;return NULL;}
static bool lab_live(cJSON *node){return fresh()&&yes(node,"online");}
static double decimal(const cJSON *obj,const char *key){cJSON *v=get(obj,key);return cJSON_IsNumber(v)?v->valuedouble:0;}
static void lab_update(void){
    if(strcmp(route,"homelab"))return;
    cJSON *nodes=get(lab_data(),"hosts"),*n;int online=0,total=cJSON_GetArraySize(nodes);cJSON_ArrayForEach(n,nodes)if(lab_live(n))online++;
    char value[100],note[120];snprintf(note,sizeof(note),fresh()?"%d / %d reachable":"Mac disconnected",online,total);set_text(lab_status,note);
    if(strcmp(lab_tab,"overview"))return;
    const char *keys[]={"cpu","ram","disk"};
    for(int host=0;host<3;host++){
        n=cJSON_GetArrayItem(nodes,host);bool live=lab_live(n);
        set_text(lab_states[host],!fresh()?"No data":live?"Online":"Unavailable");
        for(int metric=0;metric<3;metric++){
            int k=host*3+metric;bool known=live&&cJSON_IsNumber(get(n,keys[metric]));double percent=decimal(n,keys[metric]);
            snprintf(value,sizeof(value),known?"%.0f%%":"--",percent);set_text(lab_values[k],value);
            if(!live)snprintf(note,sizeof(note),"Unavailable");
            else if(metric==0)snprintf(note,sizeof(note),known?"load %.1f · %d cores":"Measuring…",decimal(n,"load"),number(n,"cores"));
            else if(metric==1)snprintf(note,sizeof(note),"%.1f / %.1f GiB",decimal(n,"ram_used_gb"),decimal(n,"ram_total_gb"));
            else {double all=decimal(n,"disk_total_gb"),used=decimal(n,"disk_used_gb");snprintf(note,sizeof(note),all>1024?"%.1f / %.1f TiB":"%.0f / %.0f GiB",all>1024?used/1024:used,all>1024?all/1024:all);}
            set_text(lab_notes[k],note);
            if(lab_bars[k]){lv_bar_set_value(lab_bars[k],known?(int)percent:0,LV_ANIM_OFF);lv_obj_set_style_bg_color(lab_bars[k],lv_color_hex(percent>=85?ORANGE:GREEN),LV_PART_INDICATOR);}
        }
        snprintf(note,sizeof(note),live&&yes(n,"docker_available")?"%d running / %d · %d Docker alerts":"Container status unavailable",number(n,"running"),number(n,"container_count"),number(n,"attention"));set_text(lab_counts[host],note);
        int hours=number(n,"uptime")/3600;
        if(!live)snprintf(note,sizeof(note),"SSH unavailable · Retrying");
        else if(cJSON_IsNumber(get(n,"temperature")))snprintf(note,sizeof(note),"Uptime %dd %dh · %.0f C",hours/24,hours%24,decimal(n,"temperature"));
        else snprintf(note,sizeof(note),"Uptime %dd %dh",hours/24,hours%24);
        set_text(lab_ages[host],note);
    }
}
static void lab_pager(bool services){
    cJSON *d=lab_data();int current=number(d,services?"service_page":"page"),pages=number(d,services?"service_pages":"pages");if(pages<1)pages=1;
    char info[100],target[20];snprintf(info,sizeof(info),"%d %s · %d / %d",services?number(d,"service_count"):number(d,"filtered_count"),services?"services":"containers",current+1,pages);if(services&&strlen(info)+17<sizeof(info))strcat(info," · Opens on Mac");text(body,info,0,347,470,&deck_font_14,MUTED);
    if(!services){const char *f=str(d,"container_filter"),*next=!strcmp(f,"running")?"attention":!strcmp(f,"attention")?"all":"running";button(body,!strcmp(f,"running")?"Running":!strcmp(f,"attention")?"Needs check":"All",508,334,120,38,"lab_filter",next,false);}
    snprintf(target,sizeof(target),"%d",current?current-1:0);lv_obj_t *b=button(body,LV_SYMBOL_LEFT,640,334,58,38,services?"lab_services":"lab_page",target,false);if(!current||pending)lv_obj_add_state(b,LV_STATE_DISABLED);
    snprintf(target,sizeof(target),"%d",current+1);b=button(body,LV_SYMBOL_RIGHT,710,334,58,38,services?"lab_services":"lab_page",target,false);if(current+1>=pages||pending)lv_obj_add_state(b,LV_STATE_DISABLED);
}
static void homelab_page(void){
    cJSON *d=lab_data(),*node=lab_node();const char *host=str(d,"selected");bool online=lab_live(node);
    text(body,"Homelab",0,6,164,&deck_font_28,TEXT);
    const char *tabs[]={"Overview","Services","Containers"},*values[]={"overview","services","containers"};const int x[]={176,308,440},w[]={124,124,148};
    for(int i=0;i<3;i++)button(body,tabs[i],x[i],2,w[i],38,"lab_tab",values[i],!strcmp(lab_tab,values[i]));
    lab_status=text(body,"Checking…",600,16,116,&deck_font_12,MUTED);button(body,LV_SYMBOL_REFRESH,724,0,44,40,"lab_refresh","",false);
    if(!strcmp(lab_tab,"overview")){
        cJSON *n;int slot=0;cJSON_ArrayForEach(n,get(d,"hosts")){
            if(slot>=3)break;
            lv_obj_t *p=box(body,slot*260,54,248,272,PANEL);text(p,str(n,"label"),12,12,148,&deck_font_20,TEXT);lab_states[slot]=text(p,"",164,16,72,&deck_font_12,lab_live(n)?GREEN:MUTED);lv_obj_set_style_text_align(lab_states[slot],LV_TEXT_ALIGN_RIGHT,0);
            text(p,str(n,"role"),12,38,224,&deck_font_12,MUTED);
            const char *labels[]={"CPU","RAM","Disk"};
            for(int metric=0;metric<3;metric++){
                int y=64+metric*38,k=slot*3+metric;text(p,labels[metric],12,y,42,&deck_font_14,MUTED);lab_notes[k]=text(p,"",56,y+2,116,&deck_font_12,MUTED);
                lab_values[k]=text(p,"--",178,y-2,58,&deck_font_20,TEXT);lv_obj_set_style_text_align(lab_values[k],LV_TEXT_ALIGN_RIGHT,0);
                lab_bars[k]=lv_bar_create(p);lv_obj_set_pos(lab_bars[k],12,y+24);lv_obj_set_size(lab_bars[k],224,3);lv_obj_set_style_bg_color(lab_bars[k],lv_color_hex(LINE),0);lv_obj_set_style_bg_color(lab_bars[k],lv_color_hex(GREEN),LV_PART_INDICATOR);
            }
            lab_counts[slot]=text(p,"",12,196,224,&deck_font_12,BLUE);lab_ages[slot]=text(p,"",12,216,224,&deck_font_12,MUTED);
            button(p,"SSH",12,234,62,34,"lab_ssh",str(n,"id"),false);button(p,"Panel",82,234,70,34,"lab_dashboard",str(n,"id"),false);
            button(p,!strcmp(str(n,"id"),"nas")?"Files":"Docker",160,234,76,34,!strcmp(str(n,"id"),"nas")?"lab_storage":"lab_hostview",str(n,"id"),false);slot++;
        }
        const char *ids[]={"n8n.example.com","git.example.com","status.example.com","ai.example.com","netops.example.com"},*names[]={"n8n","Forgejo","Uptime","Open WebUI","NetOps"},*icons[]={"lab_n8n","lab_git","lab_status","lab_ai","netops"};
        for(int i=0;i<5;i++){lv_obj_t *b=button(body,NULL,i*156,334,144,38,"lab_open",ids[i],false);if(brand_icon(icons[i],true,dense))logo(b,icons[i],8,6,true);else text(b,LV_SYMBOL_WIFI,10,11,26,&deck_font_16,BLUE);text(b,names[i],42,12,94,&deck_font_14,TEXT);}
        lab_update();return;
    }
    cJSON *n;int slot=0;cJSON_ArrayForEach(n,get(d,"hosts")){
        if(slot>=3)break;
        lv_obj_t *b=button(body,NULL,slot++*260,50,248,34,"lab_select",str(n,"id"),false);if(!strcmp(host,str(n,"id"))){lv_obj_set_style_bg_color(b,lv_color_hex(0x253341),0);lv_obj_t *line=box(b,12,32,224,2,ORANGE);lv_obj_set_style_radius(line,0,0);}
        text(b,str(n,"label"),12,9,132,&deck_font_14,TEXT);lv_obj_t *l=text(b,lab_live(n)?"Online":"Unavailable",148,12,88,&deck_font_12,lab_live(n)?GREEN:MUTED);lv_obj_set_style_text_align(l,LV_TEXT_ALIGN_RIGHT,0);
    }
    if(!strcmp(lab_tab,"services")){
        cJSON *s;int i=0;cJSON_ArrayForEach(s,get(d,"services")){
            if(i>=9)break;
            lv_obj_t *b=button(body,NULL,(i%3)*260,96+(i/3)*76,248,70,"lab_open",str(s,"id"),false);i++;
            char icon[100];snprintf(icon,sizeof(icon),"lab_%s",str(s,"icon"));if(brand_icon(icon,true,dense))logo(b,icon,12,10,true);else text(b,LV_SYMBOL_WIFI,12,12,30,&deck_font_20,BLUE);
            text(b,str(s,"label"),52,12,184,&deck_font_20,TEXT);text(b,str(s,"domain"),12,45,224,&deck_font_12,MUTED);
        }
        if(!i)text(body,"No service links discovered for this host",16,160,736,&deck_font_20,MUTED);
        lab_pager(true);
    }else if(lab_challenge[0]){
        lv_obj_t *p=box(body,0,96,768,192,0x28251f);lv_obj_set_style_border_color(p,lv_color_hex(ORANGE),0);text(p,"CONFIRM CONTAINER ACTION",16,16,736,&deck_font_12,ORANGE);text(p,lab_confirm_title,16,54,736,&deck_font_24,TEXT);
        char msg[140];snprintf(msg,sizeof(msg),"Host: %s · Only this container is affected",lab_confirm_host);text(p,msg,16,112,736,&deck_font_16,MUTED);text(p,"Confirmation expires after 30 seconds",16,155,736,&deck_font_14,MUTED);
        button(body,"Cancel",0,334,120,38,"lab_cancel","",false);lv_obj_t *b=button(body,pending?"Running…":"Confirm action",620,334,148,38,"lab_confirm",lab_challenge,true);if(!online||pending)lv_obj_add_state(b,LV_STATE_DISABLED);
    }else if(lab_container[0]){
        cJSON *c=lab_container_data();if(!c){text(body,"Container is no longer on this page",16,150,736,&deck_font_20,MUTED);button(body,"Back",0,334,120,38,"lab_back","",false);return;}
        lv_obj_t *p=box(body,0,96,768,192,PANEL);text(p,str(c,"name"),16,14,736,&deck_font_24,TEXT);char info[220];snprintf(info,sizeof(info),"%s · %s",str(c,"state"),str(c,"status"));text(p,info,16,58,736,&deck_font_16,!strcmp(str(c,"state"),"running")?GREEN:MUTED);
        text(p,str(c,"image"),16,92,736,&deck_font_14,MUTED);text(p,str(c,"ports"),16,124,736,&deck_font_14,MUTED);snprintf(info,sizeof(info),"Container: %s · Host: %s",str(c,"id"),str(node,"label"));text(p,info,16,159,736,&deck_font_12,MUTED);
        button(body,LV_SYMBOL_LEFT"  Back",0,334,120,38,"lab_back","",false);const char *st=str(c,"state"),*op=!strcmp(st,"running")?"restart":"start";char target[128];snprintf(target,sizeof(target),"%s:%s:%s",host,str(c,"id"),op);
        lv_obj_t *b=button(body,!strcmp(op,"restart")?"Restart…":"Start…",648,334,120,38,"lab_prepare",target,true);if(!online||pending||(!strcmp(op,"start")&&strcmp(st,"exited")&&strcmp(st,"created")))lv_obj_add_state(b,LV_STATE_DISABLED);
    }else{
        cJSON *c;int i=0;cJSON_ArrayForEach(c,get(d,"containers")){
            if(i>=10)break;
            lv_obj_t *b=button(body,NULL,(i%2)*390,96+(i/2)*46,378,42,"lab_container",str(c,"id"),false);i++;
            text(b,str(c,"name"),12,4,354,&deck_font_16,TEXT);text(b,str(c,"status"),12,25,354,&deck_font_12,strstr(str(c,"status"),"unhealthy")?ORANGE:!strcmp(str(c,"state"),"running")?GREEN:MUTED);
        }
        if(!i)text(body,online?(yes(node,"docker_available")?"No containers match this filter":"Docker unavailable"):"Host unavailable. Reconnecting…",16,150,736,&deck_font_20,MUTED);
        lab_pager(false);
    }
    lab_update();
}

LV_IMAGE_DECLARE(calibration_reference);
LV_IMAGE_DECLARE(calibration_corrected);
static void calibration_page(void){
    text(body,"Check proportions",0,0,600,&deck_font_24,TEXT);button(body,"Back",650,0,118,40,"nav","settings",false);
    text(body,"Compare these shapes on the physical display.",0,34,768,&deck_font_14,MUTED);
    lv_obj_t *left=box(body,0,66,378,228,PANEL),*right=box(body,390,66,378,228,PANEL);
    text(left,"Uncorrected reference",16,12,346,&deck_font_16,MUTED);text(right,"Panel calibrated",16,12,346,&deck_font_16,GREEN);
    lv_obj_t *im=lv_image_create(left);lv_image_set_src(im,&calibration_reference);lv_obj_set_pos(im,49,28);
    im=lv_image_create(right);lv_image_set_src(im,&calibration_corrected);lv_obj_set_pos(im,(378-calibration_corrected.header.w)/2,28);
    text(body,"The right circle should look round and the right square should look square.",0,312,768,&deck_font_14,TEXT);
    text(body,"800 × 480 physical pixels · No framebuffer rescaling",0,335,768,&deck_font_12,MUTED);
}
static void redraw(void){
    if(standby_root){lv_obj_delete(standby_root);standby_root=NULL;}
    dot_image=dot_status=standby_summary=standby_task=detail_elapsed=home_elapsed=home_age=last_action=home_nexttime=NULL;
    memset(lab_values,0,sizeof(lab_values));memset(lab_notes,0,sizeof(lab_notes));memset(lab_bars,0,sizeof(lab_bars));memset(lab_counts,0,sizeof(lab_counts));memset(lab_ages,0,sizeof(lab_ages));memset(lab_states,0,sizeof(lab_states));lab_status=NULL;
    bool waiting=state&&*str(state,"view")&&strcmp(str(state,"view"),route)&&(!strcmp(route,"home")||!strcmp(route,"agents")||!strcmp(route,"apps")||!strcmp(route,"homelab")||!strcmp(route,"detail"));
    home_metrics=NULL;memset(system_values,0,sizeof(system_values));memset(system_notes,0,sizeof(system_notes));memset(system_links,0,sizeof(system_links));lv_obj_clean(body);if(waiting){text(body,"Loading view…",18,120,732,&deck_font_24,TEXT);text(body,"Receiving the selected view from your Mac",18,164,732,&deck_font_16,MUTED);}else if(!strcmp(route,"standby"))standby_page();else if(!strcmp(route,"home"))home();else if(!strcmp(route,"apps"))apps();else if(!strcmp(route,"agents"))agents();else if(!strcmp(route,"detail"))detail();else if(!strcmp(route,"notices"))notices();else if(!strcmp(route,"system"))system_page();else if(!strcmp(route,"homelab"))homelab_page();else if(!strcmp(route,"calibration"))calibration_page();else settings();
    for(int i=0;i<4;i++){bool active=!strcmp(route,nav_routes[i])||(!strcmp(route,"detail")&&i==1);lv_obj_set_style_bg_color(nav[i],lv_color_hex(active?0x253341:BG),0);lv_obj_set_style_text_color(lv_obj_get_child(nav[i],0),lv_color_hex(active?ORANGE:MUTED),0);}
    int unread=number(state,"unread_count");if(alert_button){lv_label_set_text(lv_obj_get_child(alert_button,0),unread?LV_SYMBOL_BELL "!":LV_SYMBOL_BELL);lv_obj_set_style_text_color(lv_obj_get_child(alert_button,0),lv_color_hex(unread?ORANGE:TEXT),0);}
    dirty=false;update_dot();
}
void ui_navigate(const char *name){if(!strcmp(name,"standby")){ui_standby();return;}if(board_asleep()||board_in_standby())ui_wake();if(!strcmp(name,"home")||!strcmp(name,"homelab")||!strcmp(name,"calibration")||!strcmp(name,"apps")||!strcmp(name,"agents")||!strcmp(name,"notices")||!strcmp(name,"system")||!strcmp(name,"settings")){shortcut_challenge[0]=0;if(strcmp(name,"apps"))hermes_challenge[0]=hermes_job_id[0]=0;snprintf(route,sizeof(route),"%s",name);page=0;dirty=true;view_changed();}}
const char *ui_page(void){return route;}
static void clicked(lv_event_t *e){
    click_data d=*(click_data*)lv_event_get_user_data(e);
    printf("DDCLICK {\"kind\":\"%s\",\"target\":\"%s\",\"page\":\"%s\"}\n",d.kind,d.target,route);
    if(!strcmp(d.kind,"lab_hostview")){strcpy(lab_tab,"containers");strcpy(d.kind,"lab_select");}
    if(!strcmp(d.kind,"lab_select")){lab_container[0]=lab_challenge[0]=0;}
    if(!strcmp(d.kind,"nav"))ui_navigate(d.target);
    else if(!strcmp(d.kind,"hermes_job")){snprintf(hermes_job_id,sizeof(hermes_job_id),"%.99s",d.target);dirty=true;}
    else if(!strcmp(d.kind,"hermes_cancel")){if(*hermes_challenge){hermes_challenge[0]=0;if(!strcmp(review_origin,"detail")){strcpy(route,"detail");view_changed();}}else hermes_job_id[0]=0;dirty=true;}
    else if(!strcmp(d.kind,"back_detail")){snprintf(route,sizeof(route),"%s",detail_origin);page=detail_origin_page;dirty=true;view_changed();}
    else if(!strcmp(d.kind,"launch_view")){hermes_challenge[0]=hermes_job_id[0]=0;snprintf(launch_tab,sizeof(launch_tab),"%.15s",d.target);launch_page=0;ui_navigate("apps");}
    else if(!strcmp(d.kind,"launch_tab")){hermes_challenge[0]=hermes_job_id[0]=0;snprintf(launch_tab,sizeof(launch_tab),"%.15s",d.target);shortcut_challenge[0]=0;launch_page=0;dirty=true;}
    else if(!strcmp(d.kind,"launch_prev")){if(launch_page)launch_page--;dirty=true;}
    else if(!strcmp(d.kind,"launch_next")){launch_page++;dirty=true;}
    else if(!strcmp(d.kind,"shortcut_cancel")){shortcut_challenge[0]=0;dirty=true;}
    else if(!strcmp(d.kind,"lab_tab")){snprintf(lab_tab,sizeof(lab_tab),"%.15s",d.target);lab_container[0]=lab_challenge[0]=0;dirty=true;}
    else if(!strcmp(d.kind,"lab_container")){snprintf(lab_container,sizeof(lab_container),"%.64s",d.target);lab_challenge[0]=0;dirty=true;}
    else if(!strcmp(d.kind,"lab_cancel")||!strcmp(d.kind,"lab_back")){lab_container[0]=lab_challenge[0]=0;dirty=true;}
    else if(!strcmp(d.kind,"home_more")){page=page?0:1;dirty=true;}
    else if(!strcmp(d.kind,"density")){if(prefs_ready&&nvs_set_u8(prefs,"density",atoi(d.target))==ESP_OK&&nvs_commit(prefs)==ESP_OK){dense=atoi(d.target);page=0;rebuild_root=true;}else toast("Could not save text size.",false);}
    else if(!strcmp(d.kind,"codex")){strcpy(filter,"codex");strcpy(machine,"all");strcpy(activity,"all");ui_navigate("agents");}
    else if(!strcmp(d.kind,"activity_home")){strcpy(filter,"hermes-remote");strcpy(machine,"all");snprintf(activity,sizeof(activity),"%.15s",d.target);ui_navigate("agents");}
    else if(!strcmp(d.kind,"activity")){snprintf(activity,sizeof(activity),"%.15s",d.target);page=0;dirty=true;}
    else if(!strcmp(d.kind,"filter")){snprintf(filter,sizeof(filter),"%.31s",d.target);page=0;dirty=true;}
    else if(!strcmp(d.kind,"machine")){
        int n=cJSON_GetArraySize(array("machines")),idx=-1;for(int i=0;i<n;i++)if(!strcmp(machine,str(cJSON_GetArrayItem(array("machines"),i),"name")))idx=i;
        if(idx+1<n)snprintf(machine,sizeof(machine),"%s",str(cJSON_GetArrayItem(array("machines"),idx+1),"name"));else strcpy(machine,"all");page=0;dirty=true;
    }
    else if(!strcmp(d.kind,"session")){snprintf(detail_origin,sizeof(detail_origin),"%s",route);detail_origin_page=page;snprintf(selected,sizeof(selected),"%s",d.target);strcpy(route,"detail");dirty=true;view_changed();}
    else if(!strcmp(d.kind,"next")){page++;dirty=true;}
    else if(!strcmp(d.kind,"prev")){if(page>0)page--;dirty=true;}
    else if(!strcmp(d.kind,"brightness")||!strcmp(d.kind,"idle")){int b=!strcmp(d.kind,"brightness")?atoi(d.target):brightness;int idle=!strcmp(d.kind,"idle")?atoi(d.target):idle_minutes;if(!save_prefs(b,idle))toast("Could not save preferences. Try again.",false);else toast("Screen preferences saved.",true);dirty=true;}
    else if(!strcmp(d.kind,"sleep"))board_sleep();
    else if(!strcmp(d.kind,"standby"))ui_standby();
    else if(!strcmp(d.kind,"retry")){if(fresh()&&!pending){ui_action(NULL,NULL,true);pending=true;pending_since=esp_timer_get_time();lv_obj_add_flag(retry_button,LV_OBJ_FLAG_HIDDEN);toast("Checking the same request with your Mac…",true);dirty=true;}}

    else if(pending)toast("Waiting for your Mac…",true);
    else if(fresh()){if(!strcmp(d.kind,"hermes_prepare")){snprintf(review_origin,sizeof(review_origin),"%s",route);snprintf(review_context,sizeof(review_context),"%s",!strcmp(route,"detail")?selected:hermes_job_id);}
        snprintf(pending_id,sizeof(pending_id),"%s",ui_action(d.kind,d.target,false));pending=true;pending_since=esp_timer_get_time();lv_obj_add_flag(retry_button,LV_OBJ_FLAG_HIDDEN);toast(!strncmp(d.kind,"hermes_",7)?(!strcmp(d.kind,"hermes_prepare")?"Preparing review…":"Request sent to remote host…"):!strncmp(d.kind,"lab_",4)?"Updating Homelab…":!strcmp(d.kind,"shortcut_prepare")?"Preparing review…":!strcmp(d.kind,"seen_group")?"Updating alerts…":"Request sent to your Mac…",true);if(!strcmp(route,"detail")||!strcmp(route,"notices")||!strcmp(route,"homelab"))dirty=true;}
    else toast("Connect the USB cable to your Mac.",false);
}
void ui_init(void){
    prefs_ready=nvs_open("desk_deck",NVS_READWRITE,&prefs)==ESP_OK;
    uint8_t value;if(prefs_ready&&nvs_get_u8(prefs,"brightness",&value)==ESP_OK&&value>=10&&value<=100)brightness=value;
    if(prefs_ready&&nvs_get_u8(prefs,"idle",&value)==ESP_OK&&(value==0||value==1||value==5||value==15))idle_minutes=value;
    board_display_config(brightness,idle_minutes);
    if(prefs_ready&&nvs_get_u8(prefs,"density",&value)==ESP_OK)dense=value!=0;
    build_root();
}
static void build_root(void){
    board_density(dense);home_metrics=NULL;standby_root=NULL;dot_image=dot_status=standby_summary=standby_task=detail_elapsed=home_elapsed=home_age=last_action=home_nexttime=NULL;
    lv_obj_t *root=lv_screen_active();lv_obj_clean(root);lv_obj_set_style_bg_color(root,lv_color_hex(BG),0);lv_obj_remove_flag(root,LV_OBJ_FLAG_SCROLLABLE);
    logo(root,"hermes",16,8,true);text(root,"HERMES / DESK DECK",52,12,252,&deck_font_14,TEXT);
    header_status=text(root,"Connecting…",304,14,250,&deck_font_12,MUTED);clock_label=text(root,"--:--",608,13,72,&deck_font_14,TEXT);
    lv_obj_t *portrait=button(root,NULL,562,4,40,40,"standby","",false);header_dot=lv_image_create(portrait);lv_image_set_src(header_dot,dot_badge_frame(0,0));lv_obj_set_pos(header_dot,4,4);lv_obj_remove_flag(header_dot,LV_OBJ_FLAG_CLICKABLE);
    alert_button=button(root,LV_SYMBOL_BELL,692,4,40,40,"nav","notices",false);
    button(root,LV_SYMBOL_SETTINGS,740,4,44,40,"nav","settings",false);
    body=lv_obj_create(root);lv_obj_remove_style_all(body);lv_obj_set_pos(body,P(16),P(48));lv_obj_set_size(body,P(768),P(372));lv_obj_remove_flag(body,LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_t *separator=box(root,16,428,768,1,LINE);lv_obj_set_style_radius(separator,0,0);
    for(int i=0;i<4;i++){char n[60];snprintf(n,sizeof(n),"%s  %s",nav_icons[i],nav_names[i]);nav[i]=button(root,n,16+i*196,432,180,44,"nav",nav_routes[i],false);lv_obj_set_style_text_font(lv_obj_get_child(nav[i],0),F(&deck_font_16),0);}
    toast_label=lv_label_create(root);lv_obj_set_width(toast_label,P(252));lv_obj_set_pos(toast_label,P(304),P(5));lv_obj_set_height(toast_label,P(38));lv_label_set_long_mode(toast_label,LV_LABEL_LONG_DOT);lv_obj_set_style_text_font(toast_label,F(&deck_font_12),0);lv_obj_set_style_text_color(toast_label,lv_color_hex(BG),0);lv_obj_set_style_text_align(toast_label,LV_TEXT_ALIGN_CENTER,0);lv_obj_set_style_pad_all(toast_label,7,0);lv_obj_set_style_radius(toast_label,8,0);lv_obj_set_style_bg_opa(toast_label,LV_OPA_COVER,0);lv_obj_add_flag(toast_label,LV_OBJ_FLAG_HIDDEN);retry_button=button(root,"Retry",496,4,60,40,"retry","",false);lv_obj_add_flag(retry_button,LV_OBJ_FLAG_HIDDEN);redraw();view_changed();
}
void ui_state(cJSON *data){
    bool payload_view_changed=strcmp(str(state,"view"),str(data,"view"))!=0;
    bool changed=strcmp(last_hash,str(data,"content_hash"))!=0;snprintf(last_hash,sizeof(last_hash),"%s",str(data,"content_hash"));
    bool shortcuts_changed=!cJSON_Compare(get(state,"favorites"),get(data,"favorites"),true);
    bool launchpad_changed=!cJSON_Compare(get(state,"launchpad"),get(data,"launchpad"),true);
    bool hermes_changed=strcmp(str(get(state,"hermes"),"content_hash"),str(get(data,"hermes"),"content_hash"))!=0;
    bool history_changed=!cJSON_Compare(get(state,"action_history"),get(data,"action_history"),true);
    bool groups_changed=!cJSON_Compare(get(state,"notice_groups"),get(data,"notice_groups"),true);
    bool machines_changed=!cJSON_Compare(get(state,"machines"),get(data,"machines"),true);
    bool lab_changed=strcmp(str(get(state,"homelab"),"content_hash"),str(get(data,"homelab"),"content_hash"))!=0;
    cJSON_Delete(state);state=data;connected=yes(state,"connected");updated_us=esp_timer_get_time();if(payload_view_changed)dirty=true;
    cJSON *counts=get(hermes(),"counts");int n=number(counts,"working");
    if(have_counts&&previous_working>n&&number(counts,"done")>previous_done)celebrate_until=esp_timer_get_time()+6000000;
    previous_working=n;previous_done=number(counts,"done");have_counts=true;
    if(!strcmp(route,"homelab")){if(lab_changed)dirty=true;}
    else if(!strcmp(route,"apps")){if(shortcuts_changed||launchpad_changed||hermes_changed||history_changed)dirty=true;}
    else if(!strcmp(route,"home")){if(hermes_changed||history_changed)dirty=true;}
    else if(!strcmp(route,"notices")){if(groups_changed)dirty=true;}
    else if(!strcmp(route,"system")){if(machines_changed)dirty=true;}
    else if(strcmp(route,"standby")&&strcmp(route,"settings")&&strcmp(route,"calibration")&&changed)dirty=true;
    if(!strcmp(route,"system"))update_system();
    if(!strcmp(route,"homelab"))lab_update();
    if(!strcmp(route,"home")&&home_metrics){char metrics[70];metrics_text(metrics,sizeof(metrics));set_text(home_metrics,metrics);}
    set_text(clock_label,str(state,"clock"));
}
void ui_result(const cJSON *result){if(strcmp(str(result,"request_id"),pending_id))return;pending=false;
    if(yes(result,"ok")&&*str(result,"hermes_confirmation")){
        if(strcmp(route,review_origin)||strcmp(!strcmp(route,"detail")?selected:hermes_job_id,review_context)){lv_obj_add_flag(retry_button,LV_OBJ_FLAG_HIDDEN);toast("Review cancelled. Select the action again.",false);return;}
        snprintf(hermes_challenge,sizeof(hermes_challenge),"%s",str(result,"hermes_confirmation"));snprintf(hermes_title,sizeof(hermes_title),"%s",str(result,"confirmation_title"));snprintf(hermes_description,sizeof(hermes_description),"%s",str(result,"confirmation_description"));strcpy(launch_tab,"hermes");ui_navigate("apps");
    }else if(*hermes_challenge)hermes_challenge[0]=0;

    if(yes(result,"ok")&&*str(result,"shortcut_confirmation")&&!strcmp(route,"apps")&&!strcmp(launch_tab,"shortcuts")){
        snprintf(shortcut_challenge,sizeof(shortcut_challenge),"%s",str(result,"shortcut_confirmation"));snprintf(shortcut_label,sizeof(shortcut_label),"%s",str(result,"shortcut_label"));
    }else if(!strcmp(str(result,"status"),"accepted")||!yes(result,"ok"))shortcut_challenge[0]=0;
    if(!strcmp(route,"apps"))dirty=true;
    if(yes(result,"ok")&&*str(result,"confirmation")){snprintf(lab_challenge,sizeof(lab_challenge),"%s",str(result,"confirmation"));snprintf(lab_confirm_title,sizeof(lab_confirm_title),"%s",str(result,"confirmation_title"));snprintf(lab_confirm_host,sizeof(lab_confirm_host),"%s",str(result,"confirmation_host"));}
    else if(lab_challenge[0]){lab_challenge[0]=lab_container[0]=0;}
    if(!strcmp(route,"homelab"))dirty=true;
lv_obj_add_flag(retry_button,LV_OBJ_FLAG_HIDDEN);toast(str(result,"message"),yes(result,"ok"));if(!strcmp(route,"detail")||!strcmp(route,"notices")||!strcmp(route,"homelab"))dirty=true;}
void ui_refresh(void){
    if(rebuild_root){rebuild_root=false;build_root();}
    board_idle_check();
    if(pending&&esp_timer_get_time()-pending_since>12000000){pending=false;dirty=true;toast("No reply yet. Check your Mac or retry the same request.",false);lv_obj_remove_flag(retry_button,LV_OBJ_FLAG_HIDDEN);}

    bool f=fresh();if(f!=old_fresh){dirty=true;old_fresh=f;}
    cJSON *job=get(get(state,"launchpad"),"job");
    const char *status=!f?"Connect your Mac":pending?"Request pending…":!strcmp(str(job,"state"),"running")?"Mac shortcut running":yes(hermes(),"connected")?"Hermes source connected":"Hermes source unavailable";
    if(strcmp(lv_label_get_text(header_status),status)){lv_label_set_text(header_status,status);lv_obj_set_style_text_color(header_status,lv_color_hex(f&&yes(hermes(),"connected")?GREEN:ORANGE),0);}
    if(toast_until&&esp_timer_get_time()>toast_until){lv_obj_add_flag(toast_label,LV_OBJ_FLAG_HIDDEN);toast_until=0;}
    // Never delete a touch target between press and release as live activity arrives.
    lv_indev_t *pointer=lv_indev_get_next(NULL);
    if(dirty&&(!pointer||lv_indev_get_state(pointer)!=LV_INDEV_STATE_PRESSED))redraw();
    if(!board_asleep())update_dot();
    if(home_age&&!strcmp(route,"home")){
        char age[70],info[170];time_hint(hermes(),"observed_at",age,sizeof(age));snprintf(info,sizeof(info),"%s · Observed %s",fresh()&&yes(hermes(),"connected")?(number(get(hermes(),"counts"),"active")?"Active runs":"Recent sessions"):"Source unavailable",age);set_text(home_age,info);
    }
    if(home_nexttime&&!strcmp(route,"home")){char when[70];time_hint(get(hermes(),"next_job"),"next_run",when,sizeof(when));set_text(home_nexttime,when);}
    if(last_action&&!strcmp(route,"home")){
        cJSON *last=cJSON_GetArrayItem(array("action_history"),0);char info[180];snprintf(info,sizeof(info),*str(last,"label")?"%s · %s · %s":"Actions run on Mac or remote host as labeled",str(last,"scope"),str(last,"status"),str(last,"label"));set_text(last_action,info);
    }
    if(detail_elapsed&&!strcmp(route,"detail")){
        cJSON *a=find_session(selected),*start=get(a,"started_at"),*server=get(state,"server_time");char elapsed[100];
        if(fresh()&&connected&&cJSON_IsNumber(start)&&cJSON_IsNumber(server)&&start->valuedouble>0&&!strcmp(str(a,"state"),"working")){
            int seconds=(int)(server->valuedouble-start->valuedouble+(esp_timer_get_time()-updated_us)/1000000);
            if(seconds<0)seconds=0;
            snprintf(elapsed,sizeof(elapsed),"Current turn · %dm %02ds elapsed",seconds/60,seconds%60);
        }else snprintf(elapsed,sizeof(elapsed),"%s",fresh()?"Updated from reported activity":"Live updates unavailable");
        set_text(detail_elapsed,elapsed);
    }
}

int ui_dot_mode(void){return avatar_mode;}

unsigned ui_dot_frame(void){return avatar_frame;}

const char *ui_density_name(void){return dense?"compact":"comfort";}
