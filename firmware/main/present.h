#pragma once
#include <stdint.h>
#include <string.h>
/* Store an LVGL rectangle in the hidden physical buffer, rotated 180 degrees. */
static inline void deck_store_rotated(uint16_t *target,const uint16_t *source,int x,int y,int w,int h){
    for(int row=0;row<h;row++){
        uint16_t *out=target+(479-y-row)*800+(799-x);
        const uint16_t *in=source+row*w;
        for(int col=0;col<w;col++)*out--=*in++;
    }
}
/* Keep the recycled buffer coherent after a frame is safely presented. */
static inline void deck_sync_rect(uint16_t *target,const uint16_t *source,int x0,int y0,int x1,int y1){
    for(int y=y0;y<y1;y++)memcpy(target+y*800+x0,source+y*800+x0,(x1-x0)*2);
}

typedef struct {int x0,y0,x1,y1;} deck_rect;
/* Recycle only old damage that this refresh has not already overwritten. */
static inline unsigned deck_sync_damage(uint16_t *target,const uint16_t *source,deck_rect previous,deck_rect *drawn,int count){
    for(int i=1;i<count;i++){
        deck_rect value=drawn[i];int j=i;
        while(j>0&&drawn[j-1].x0>value.x0){drawn[j]=drawn[j-1];j--;}
        drawn[j]=value;
    }
    unsigned copied=0;
    for(int y=previous.y0;y<previous.y1;y++){
        int cursor=previous.x0;
        for(int i=0;i<count&&cursor<previous.x1;i++){
            deck_rect r=drawn[i];
            if(y<r.y0||y>=r.y1||r.x1<=cursor||r.x0>=previous.x1)continue;
            int start=r.x0>cursor?r.x0:cursor;
            if(start>cursor){memcpy(target+y*800+cursor,source+y*800+cursor,(start-cursor)*2);copied+=start-cursor;}
            cursor=r.x1<previous.x1?r.x1:previous.x1;
        }
        if(cursor<previous.x1){memcpy(target+y*800+cursor,source+y*800+cursor,(previous.x1-cursor)*2);copied+=previous.x1-cursor;}
    }
    return copied;
}
