#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "../firmware/main/present.h"
int main(void){
 uint16_t *front=calloc(800*480,2),*back=calloc(800*480,2),*patch=malloc(800*480*2),*expected=malloc(800*480*2),*before=malloc(800*480*2);assert(front&&back&&patch&&expected&&before);
 patch[0]=0xf800;deck_store_rotated(back,patch,0,0,1,1);assert(back[479*800+799]==0xf800);assert(front[479*800+799]==0);
 memset(back,0,800*480*2);deck_rect previous={0};
 for(int iteration=0;iteration<100;iteration++){
  memcpy(before,front,800*480*2);memcpy(expected,front,800*480*2);
  deck_rect rectangles[4],bounds={800,480,0,0};
  for(int r=0;r<4;r++){
   int x=rand()%800,y=rand()%480,w=1+rand()%(800-x),h=1+rand()%(480-y);
   if(iteration%3==0){x=0;y=0;w=800;h=480;}
   for(int i=0;i<w*h;i++)patch[i]=(uint16_t)(iteration*7919+i+r);
   deck_store_rotated(back,patch,x,y,w,h);deck_store_rotated(expected,patch,x,y,w,h);
   rectangles[r]=(deck_rect){800-x-w,480-y-h,800-x,480-y};
   if(rectangles[r].x0<bounds.x0)bounds.x0=rectangles[r].x0;
   if(rectangles[r].y0<bounds.y0)bounds.y0=rectangles[r].y0;
   if(rectangles[r].x1>bounds.x1)bounds.x1=rectangles[r].x1;
   if(rectangles[r].y1>bounds.y1)bounds.y1=rectangles[r].y1;
  }
  assert(!memcmp(before,front,800*480*2));
  unsigned copied=deck_sync_damage(back,front,previous,rectangles,4);
  if(iteration%3==0)assert(copied==0);
  assert(!memcmp(back,expected,800*480*2));assert(!memcmp(before,front,800*480*2));
  uint16_t *old=front;front=back;back=old;previous=bounds;
 }
 free(front);free(back);free(patch);free(expected);free(before);return 0;
}
