#include "../firmware/CorridorLight/LightControl.h"
extern "C" __attribute__((section(".entry"))) int check() {
    LightControl c;
    int i=0;
    auto test=[&](uint32_t t,bool motion,float lux,int expected,bool valid=true,int ai=0){
        ++i;
        c.step(t,motion,true,valid,lux,ai,ai>0,10000);
        return c.count==expected;
    };
    if(!test(0,1,5,5)||!test(1000,1,25,5)||!test(4999,1,65,5)||
       !test(5000,1,25,3)||!test(6000,1,5,3)||!test(9999,1,65,3)||
       !test(10000,1,65,0)||!test(11000,1,5,0)||!test(15000,1,5,5)||
       !test(16000,1,-1,0,false)||!test(17000,1,25,3)||
       !test(23000,0,5,5)||!test(27000,0,5,0)||!test(27001,1,45,1)||
       !test(28000,1,25,1,true,4)||!test(32001,1,25,4,true,4)||!c.aiUsed) return i;
    c=LightControl();
    if(!test(0xffffff00u,1,25,3)||!test(4743,1,45,3)||!test(4744,1,45,1))return i;
    return 0;
}
int main(){return check();}
