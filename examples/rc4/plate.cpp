#include <cmath>
#include <algorithm>
#include <cstdint>
using namespace std;
inline float sat(float x){return clamp(x,0.f,1.f);}
struct V{
float x,y,z;
V operator+(V a){return{x+a.x,y+a.y,z+a.z};}
V operator*(float a){return{x*a,y*a,z*a};}
};
float dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
float expo(float x){return expf(-x*x);}
constexpr float PI=3.1415926535f;
struct Body{
 float dx,cosA,sinA,co,si,slope;
 V holes[8];
 void init(float a,float b,float ofs){
   dx=ofs;cosA=cosf(a);sinA=sinf(a);co=cosf(b);si=sinf(b);slope=si/co;
   for(int i=0;i<8;i++)holes[i]={57*cosf(i*PI/4),57*sinf(i*PI/4),0};
 }
 // Project in axial coordinates. At the camera side +z and -y.
 V paint(float u,float v,int &code){
   float x=u, y=v/co,z=-38;
   float edge=999;int place=0;V n={0,0,1};
   auto circle=[&](float cx,float cy,float r,float lo,float hi,int mat,bool inner){
     float rx=x-cx;if(fabsf(rx)>=r) return;
     float ry=sqrt(r*r-rx*rx);
     float center=y-cy;
     float zNear=(center+ry)/slope,zFar=(center-ry)/slope;
     if(zNear<lo||zFar>hi||(!inner&&z>=min(zNear,hi)))return;
     if(!inner){
       z=min(zNear,hi);place=mat;
       if(zNear>hi){
         n={0,0,1};edge=r-sqrt(rx*rx+(center-slope*z)*(center-slope*z));
       }else{n={rx/r,-ry/r,0};edge=min(hi-z,z-lo);}
     }else if(zFar<=lo){
       z=-38;place=0;
     }else{
       z=zFar;place=2;n={-rx/r,-ry/r,0};edge=min(hi-z,z-lo);
     }
   };
   circle(0,0,75,-11,11,1,false);
   const float cy=y-slope*11;
   float radius=sqrt(x*x+cy*cy);
   if(place==1 && z==11){
     if(radius<33)circle(0,0,33,-11,11,1,true);
     else{
       edge=min(edge,radius-33);
       if(radius>44&&radius<70){
         for(auto c:holes){
           float ax=x-c.x,ay=cy-c.y,r2=ax*ax+ay*ay;
           if(r2<64){circle(c.x,c.y,8,-11,11,1,true);break;}
           if(r2<100)edge=min(edge,sqrt(r2)-8);
         }
       }
     }
   }
   const float ax=cosA*dx,ay=sinA*dx;
   circle(ax,ay,23,-18,26,3,false);
   code=place;
   if(!place){
     const float d=sqrt((x-3)*(x-3)+(y-11)*(y-11));
     float q=sat((d-60)/28);
     float q2=0.65*q+0.35*sat((d-70)/9);
     float grid=(1-sat(4.0*fabsf(remainderf(u,14))))+(1-sat(4.0*fabsf(remainderf(v,14))));
     float it= q2*(.18+expo(d/118)*0.74+grid*.3);
     return V{34,55,76}*it+V{6,12,19};
   }
   float fy=y-z*slope;
   bool pin=place==3;
   float rx=x-(pin?ax:0),ry=fy-(pin?ay:0);
   float r=sqrt(rx*rx+ry*ry);
   float theta=atan2f(ry,rx),brush=sin(theta+2.5f)*.9f+sin(4*theta+.6f)+.48f*sin(7*theta);
   float tex=0;
   float ao=1,lit=0,shine=0;
   if(n.z==1){
     float phase=(r+3)*11.3;
     tex=sin(phase)*.034+sin(phase*2.73)*.017;
     lit=.56+brush*.128+.42*expo((x+.48*fy+47)/33);
     shine=0.39*expo((x-.5*fy-44)/21)+0.29*expo((x+.47*fy+48)/26);
     ao=1-.23*expo(edge/2);
     if(!pin){
       ao*=1-.58*expo((sqrt((x-ax-4)*(x-ax-4)+(fy-ay-4)*(fy-ay-4))-23)/10);
     }
   }else{
     float t=n.x+.15*n.y;
     tex=.025*sin(z*17)+.014*sin(z*9.9);
     lit=.34+.23*sin(9.5*t)+.12*cos(13.0*t);
     shine=.67*expo((t+.25)/.12)+.35*expo((t-.63)/.065)+.21*expo((t+.59)/.16);
     ao=place==2?(0.2+.72*sat((z+11)/22)):(0.52+.48*sat((z+11)/13));
     if(pin)ao*=.5+.5*sat((z-2)/15);
   }
   float bevel=expo(edge/.45)*.71;
   V base=pin?V{244,139,50}:V{154,181,210};
   V highlight=pin?V{250,184,96}:V{174,217,254};
   V px=(base*(lit+tex)+highlight*shine)*ao+V{9,15,20}+V{160,190,208}*bevel;
   return px;
 }
};
extern "C" void render(uint8_t *rgb,uint8_t *lab,int w,int h,float a,float b,float ofs,float zoom){
   Body scene;scene.init(a,b,ofs);
   for(int j=0;j<h;j++)for(int i=0;i<w;i++){
      int code;
      V p=scene.paint((i-w*.5)/zoom,(h*.5-j)/zoom,code);
      int k=w*j+i;lab[k]=code;
      rgb[k*3]=min(255.f,p.x);rgb[k*3+1]=min(255.f,p.y);rgb[k*3+2]=min(255.f,p.z);
   }
}

// RGB and part labels for a synthetic, stationary exposure check. The result
// is visual only; numerical dimensions and contact come from OCCT.
#include <vector>
#include <cstdio>
int main(){
 constexpr int w=3840,h=2160;
 std::vector<uint8_t> rgb(3*w*h), labels(w*h);
 render(rgb.data(),labels.data(),w,h,.07f,.69f,4,14);
 if(fwrite(rgb.data(),1,rgb.size(),stdout)!=rgb.size())return 1;
 return fwrite(labels.data(),1,labels.size(),stdout)==labels.size()?0:1;
}
