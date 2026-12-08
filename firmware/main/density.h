#pragma once
#include <stdint.h>
/* Bilinear RGB565 sampling: a 1000x600 logical surface onto 800x480 pixels. */
static inline uint16_t deck_sample(const uint16_t *frame,int x,int y){
    int sx=x*5/4,sy=y*5/4,fx=2*(x%4)+1,fy=2*(y%4)+1;
    uint16_t a=frame[sy*1000+sx],b=frame[sy*1000+sx+1],c=frame[(sy+1)*1000+sx],d=frame[(sy+1)*1000+sx+1];
    unsigned wa=(8-fx)*(8-fy),wb=fx*(8-fy),wc=(8-fx)*fy,wd=fx*fy;
    unsigned r=(((a>>11)*wa+(b>>11)*wb+(c>>11)*wc+(d>>11)*wd)+32)>>6;
    unsigned g=((((a>>5)&63)*wa+((b>>5)&63)*wb+((c>>5)&63)*wc+((d>>5)&63)*wd)+32)>>6;
    unsigned blue=(((a&31)*wa+(b&31)*wb+(c&31)*wc+(d&31)*wd)+32)>>6;
    return (r<<11)|(g<<5)|blue;
}
