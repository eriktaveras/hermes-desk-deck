#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "../firmware/main/density.h"
int main(void){
 uint16_t *f=calloc(1000*600,2);assert(f);
 assert(deck_sample(f,0,0)==0);assert(deck_sample(f,799,479)==0);
 for(int i=0;i<600000;i++)f[i]=0xf800;
 for(int y=0;y<480;y++)for(int x=0;x<800;x++)assert(deck_sample(f,x,y)==0xf800);
 memset(f,0,1200000);f[300*1000+500]=0xffff;assert(deck_sample(f,400,240)==0xc618);
 memset(f,0,1200000);f[599*1000+999]=0xffff;assert(deck_sample(f,799,479)==0xc618);
 for(int y=0;y<600;y++)for(int x=0;x<1000;x++)f[y*1000+x]=(x+y)&0xffff;
 for(int y=0;y<480;y++)for(int x=0;x<800;x++)(void)deck_sample(f,x,y);
 free(f);return 0;
}
