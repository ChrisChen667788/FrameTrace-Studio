#include <metal_stdlib>
using namespace metal;
struct Params {int w,h,frame,chapter,local,count,steps,samples;};
struct Hit { float t; float3 n; int id; float ao; };
constant float PI=3.14159265359;
float hash(float2 p){float3 r=fract(float3(p.xyx)*float3(.1031,.103,.0973));r+=dot(r,r.yzx+33.33);return fract((r.x+r.y)*r.z);}
float noise(float2 x){float2 v=floor(x), w=fract(x);w=w*w*(3.-2.*w);
 return mix(mix(hash(v),hash(v+float2(1,0)),w.x),mix(hash(v+float2(0,1)),hash(v+1.),w.x),w.y);}
float2 turn(float2 v,float phi){return v*cos(phi)+float2(-v.y,v.x)*sin(phi);}
float3 studio(float3 r,float gloss,float lt){
 float3 u=normalize(float3(-.64+.15*lt,.74,.43));
 float3 f=normalize(float3(.65,.32,-.64));
 float3 k=float3(.06,.115,.18)+.16*saturate(r.y);
 float af=abs(dot(r,normalize(float3(.96,.21,-.2)))-lt*.16);
 float h=sin(11.*r.x+4*r.z+lt*.15);
 k+=float3(.78,.92,1.2)*(2.*smoothstep(.58,.96,dot(u,r))+2.4*pow(saturate(dot(u,r)),gloss));
 k+=float3(1,.52,.2)*6.*pow(saturate(dot(r,f)),.38*gloss);
 k+=float3(.8,.9,1.)*(.32+.68*smoothstep(-.68,-.34,h))*(.8+3.*exp(-af*af*gloss*3.))*smoothstep(.02,.24,r.y);
 k+=float3(.12,.33,.52)*4.*smoothstep(.82,.97,-r.x)*exp(-abs(r.y)*3.);
 k+=float3(.8,.37,.1)*.9*exp(-abs(r.y+.31)*19.);
 return k;
}
void ring(float3 ro,float3 rd,float lo,float hi,float inner,float outer,int id,thread Hit& hit){
 float2 d=rd.xy; float a=max(dot(d,d),.000001),b=dot(ro.xy,d);
 float2 ds=b*b-a*(dot(ro.xy,ro.xy)-float2(outer*outer,inner*inner));
 float2 roots=(-b+sqrt(max(ds,0.))*float2(-1,1))/a;
 for(int i=0;i<2;i++){
  float t=roots[i], z=ro.z+rd.z*t;
  if(t>.001&&t<hit.t&&z>=lo&&z<=hi&&ds[i]>0&&(i==0||inner>.001)){
   float side=i==0?1.:-1.;float3 n=float3(normalize(ro.xy+d*t)*side,0);
   float q=clamp((hi-z)/.006,0.,1.), l=clamp((z-lo)/.006,0.,1.);
   hit={t,normalize(n+float3(0,0,l-q)),id,i==0?1.:.62};
  }
 }
 float z=rd.z<0?hi:lo;
 float t=(z-ro.z)/rd.z;
 if(t>.001&&t<hit.t){
  float2 v=ro.xy+t*d;float r=length(v);
  if(r>inner&&r<outer){
   float bevel=smoothstep(outer-.006,outer,r)-(1.-smoothstep(inner,inner+.006,r));
   hit={t,normalize(float3(normalize(v)*bevel,rd.z<0?1.:-1.)),id,1.};
  }
 }
}
void ball(float3 ro,float3 rd,float4 obj,int id,thread Hit& hit){
 float3 p=ro-obj.xyz;float b=dot(p,rd),c=dot(p,p)-obj.w*obj.w,dd=b*b-c;
 if(dd>0){
  float t=-b-sqrt(dd);
  if(t>.001&&t<hit.t)hit={t,normalize(p+rd*t),id,1.};
 }
}
float lineDist(float3 ro,float3 rd,float3 a,float3 b,thread float& along,thread float& depth){
 float3 v=b-a,w=a-ro;
 float3 s=v-dot(v,rd)*rd;
 along=saturate(-dot(s,w)/max(dot(s,s),1.e-10));
 float3 q=w+along*v;depth=dot(q,rd);float3 j=q-rd*depth;return dot(j,j);
}
float3 scene(float3 ro,float3 rd,float phase,int k,float tt,device const float4 *grid,float blend){
 Hit hit={100.,float3(0),0,1.};
 bool cut=k==2||k==3||k==4;
 float3 K=float3(1,.51,.14),B=float3(.20,.74,.98);
 float3 cloud=float3(.007,.016,.031)+float3(.057,.102,.155)*exp(-7.*abs(rd.y-.05))*smoothstep(-1.,.4,rd.x);
 cloud+=float3(.09,.12,.14)*smoothstep(.1,.96,rd.y);
 float2 uvw=rd.xy/(abs(rd.z)+.18);
 float fog=exp(-abs(uvw.x*.78+uvw.y-.1)*6.);
 cloud+=float3(.04,.069,.094)*fog;
 float3 light=float3(0);
 ring(ro,rd,-.515,.50,1.,1.08,1,hit);
 ring(ro,rd,-.52,-.50,0.,1.01,8,hit);
 for(int n=0;n<2;n++){
  float z=n==1?.50:-.5;
  ring(ro,rd,z-.045,z+.045,.994,1.166,2,hit);
  ring(ro,rd,z-.026,z+.024,1.165,1.172,3,hit);
  ring(ro,rd,z*.716-.029,z*.716+.029,1.075,1.114,6,hit);
 }
 if(!cut){
  ring(ro,rd,.49,.558,.19,1.014,1,hit);
  ring(ro,rd,.553,.58,.19,.972,6,hit);
  ring(ro,rd,.572,.604,.19,.895,1,hit);
  ring(ro,rd,.596,.606,.77,.792,3,hit);
  ring(ro,rd,.6,.684,.19,.45,2,hit);
  ring(ro,rd,.673,.71,.19,.375,6,hit);
  ring(ro,rd,.701,1.02,.17,.304,2,hit);
  ring(ro,rd,.913,1.0,.20,.332,3,hit);
  ring(ro,rd,.996,1.031,.162,.326,6,hit);
  ring(ro,rd,.984,1.034,.164,.22,2,hit);
  ring(ro,rd,.19,.24,0.,.24,8,hit);
  ring(ro,rd,-.18,-.046,1.069,1.183,2,hit);
  ring(ro,rd,-.21,-.184,1.068,1.11,3,hit);
  ring(ro,rd,-.044,-.005,1.068,1.11,3,hit);
 }
 // Ray/bolt intersections evaluated in the nearest angular sector.
 for(int j=0;j<(cut?1:3);j++){
  float z=j==0?.545:j==1?.684:1.031;
  float rad=j==0?1.077:j==1?.406:.266;
  float size=j==0?.029:j==1?.023:.017;
  float2 pt=ro.xy+rd.xy*((z+.015-ro.z)/rd.z);
  if(abs(length(pt)-rad)>size*3.)continue;
  float step=2.*PI/(j==0?40.:j==1?20.:12.);
  float theta=step*round((atan2(pt.y,pt.x)-phase)/step)+phase;
  float3 offset=float3(rad*cos(theta),rad*sin(theta),0.);
  ring(ro-offset,rd,z,z+.009,0.,size*1.5,8,hit);
  ring(ro-offset,rd,z+.007,z+.013,0.,size*1.29,2,hit);
  ring(ro-offset,rd,z+.011,z+.04,0.,size,6,hit);
  ring(ro-offset,rd,z+.035,z+.042,0.,size*.51,8,hit);
 }
 if(cut){
  for(int i=0;i<54;i++){
   float4 obj=mix(grid[i],grid[i+128],blend);
   ball(ro,rd,obj,i<48?20+i:10,hit);
  }
  if(k==3){
   for(int g=0;g<32;g++){
    int m=54+2*g;
    float3 a=grid[m].xyz, u=mix(grid[m+1].xyz,grid[m+129].xyz,blend);
    float s=length(u), t,depth;
    float3 b=a+u*min(140.,.222/max(s,1.e-7f));
    float d=lineDist(ro,rd,a,b,t,depth);
    if(depth<hit.t)light+=B*(.11+1.3*t*t)*exp(-d*20000.)*saturate(890.*s);
   }
  }
  if(k==4||k==2){
   for(int c=0;c<12;c++){
    uint flags=uint(grid[118+c/4][c%4]);
    for(int a=0;a<3;a++)for(int b=a+1;b<4;b++){
     if(!(flags & (1u<<(a*4+b))))continue;
     int ia=4*c+a,ib=4*c+b;float t,depth;
     float3 u=mix(grid[ia].xyz,grid[128+ia].xyz,blend);
     float3 v=mix(grid[ib].xyz,grid[128+ib].xyz,blend);
     float d=lineDist(ro,rd,u,v,t,depth);
     if(k==4 && c==6 && depth<hit.t+.093) light+=K*exp(-d*172000.)*1.4;
     else if(k==2 && depth<hit.t+.014) light+=K*exp(-d*76000.)*.63;
    }
   }
  }
 }
 if(hit.id==0) return cloud;
 float3 pos=ro+rd*hit.t,n=hit.n;int id=hit.id;
 float phi=atan2(pos.y,pos.x)-phase;float r=length(pos.xy);
 float2 xy=turn(pos.xy,-phase);
 float2 coord=xy+pos.z*float2(.52,.82);
 float grain=noise(coord*248.),large=noise(coord*10.+.4*noise(coord*33.));
 float scrub=noise(float2(r*460.+pos.z*655.,cos(phi)*3.));
 float3 base=float3(.075,.15,.205);
 float gloss=67.,ao=hit.ao;
 if(id==2||id==10){base=float3(.45,.54,.63);gloss=112.;}
 if(id==3){base=float3(.8,.313,.073);gloss=71.;}
 if(id==6){base=float3(.206,.27,.317);gloss=140.;}
 if(id==8){base=float3(.022,.045,.064);gloss=18.;}
 if(id==1&&pos.z>.58){
   float b=abs(sin(9.*phi)); float spine=(1.-smoothstep(.042,.064,b*r))*smoothstep(.44,.48,r)*(1.-smoothstep(.74,.773,r));
   float s=1.-smoothstep(.006,.015,abs(b*r-.038));
   base=mix(base,float3(.22,.292,.36),spine);
   n=normalize(n+float3(-pos.y,pos.x,0)*s*sign(sin(18.*phi))*spine);
   ao*=.48+.52*smoothstep(.45,.51,r);
 }
 if(id==2 && pos.z<-.045&&r>1.16){
   float tooth=cos(phi*96.);
   n=normalize(n+float3(-pos.y,pos.x,0.)*.47*sin(phi*96.));
   ao*=.42+.58*smoothstep(-.45,-.20,tooth);
 }
 if(r>=.99&&r<=1.016&&pos.z<.5){
   float seam=abs(sin(phi*18.));
   n=normalize(n+float3(-pos.y,pos.x,0.)*.2*sin(phi*36.));
   ao*=.32+.68*smoothstep(0.,.12,seam);
 }
 if(id==8&&cut&&pos.z<-.49){
   float joints=abs(sin(12.*phi));
   ao*=.36+.64*smoothstep(.01,.04,joints);
   base+=float3(.012,.031,.044)*(1.-smoothstep(.002,.008,abs(fract(8.*r)-.5)));
 }
 if(id>=20){
   base=mix(float3(.155,.065,.027),float3(.58,.295,.075),fract(float(id)*.613));
   float3 facet=normalize(round(n*6.)/6.+.45*n);
   n=normalize(mix(n,facet,.7));gloss=9.;
   coord=n.xy+float(id)*.32;large=noise(coord*5.);grain=noise(coord*25.);scrub=noise(coord*72.);
   base*=.38+large*.82+.2*scrub;
 }
 if(cut&&id>=10){
   float occ=0.;
   for(int b=0;b<54;b++){
     float4 body=mix(grid[b],grid[b+128],blend);
     float3 l=body.xyz-pos;
     float r2=max(.00001,dot(l,l));
     occ+=saturate(dot(l,n)*rsqrt(r2))*body.w*body.w/r2;
   }
   ao*=exp(-occ*.73)*(.48+.52*smoothstep(0.,.069,1.-r));
 }
 float wear=smoothstep(.625,.79,large+.06*grain);
 float oil=smoothstep(.69,.83,noise(coord*4.2+float2(.16,.49)*large));
 if(id<10){base=mix(base,base*1.29+.04,wear*.51);base*=1.-oil*.27;}
 float ridge=grain-.5;
 n=normalize(n+(id>=20?.095:.017)*float3(ridge,scrub-.5,large-.5));
 float3 refl=reflect(rd,n);
 float3 L=normalize(float3(-.65+tt*.23,1.,.61));
 float ndl=saturate(dot(n,L)),fres=pow(1.-saturate(-dot(n,rd)),4.);
 float3 spec=studio(refl,gloss*(.8+.2*grain),tt);
 float3 col=base*(.1+.54*ndl+.32*saturate(dot(n,float3(.6,0.,.7))));
 col+=spec*(base+.13*fres)*(id>=20?.17:.77);
 col+=pow(saturate(dot(refl,L)),gloss)*float3(1.,.916,.84)*1.2;
 col+=K*pow(saturate(dot(refl,normalize(float3(.76,.33,.5)))),gloss*.4)*.87;
 col*=ao*(.90+.1*grain+.08*scrub);
 if(cut&&r<1.){
   float water=exp(-max(.53-pos.z,0.)*1.12);
   col=mix(float3(.014,.086,.115),col,water*.84+.16);
   col+=B*pow(saturate(dot(n,normalize(float3(.13,.57,-.8)))),3.)*.49;
 }
 return col+light;
}
kernel void mill(constant Params &p [[buffer(0)]],device const float4 *sim [[buffer(1)]],
 device const uchar4 *overlay [[buffer(2)]],device uchar4 *image [[buffer(3)]],uint2 g [[thread_position_in_grid]]){
 int idx=int(g.y)*p.w+int(g.x),k=p.chapter;
 float2 uv=(float2(g)+.5)/float2(p.w,p.h);
 float s=(p.local+.5)/p.count,j=s*s*(3.-2.*s);
 float3 sum=0;
 for(int a=0;a<p.samples;a++){
   float dt=(a+.5)/p.samples-.5;
   float2 aa=fract(float2(.75487766,.56984029)*(a+1.)+float2(.125,.326))-.5;
   float2 q=(float2(g)+.5+aa-float2(p.w,p.h)*.5)/p.h;
   q.y=-q.y;
   float frame=float(p.frame)+dt*.34;
   float when=clamp((frame-216.)/8.,0.,float(p.steps-1));
   if(k==4)when=clamp((frame-504.)/5.,0.,24.);
   int n=min(int(when),p.steps-2);
   float angle=when*2.25/24.;
   float3 target=float3(0,-.12,0),eye;
   float focal=1.45;
   if(k==0){eye=float3(3.9-j*1.5,1.4-.55*j,1.91+1.67*j);angle=(frame-216.)*2.25/24.;}
   if(k==1){target=float3(.46,.24,.48);eye=target+float3(1.06-.55*j,.29+.46*j,1.84+.52*j);angle=(frame-216.)*2.25/24.;}
   if(k==2){target=float3(.05,-.18-.446*j,0);eye=target+float3(.8-1.13*j,.60-.55*j,3.7-1.58*j);}
   if(k==3){target=float3(-.025,-.63+.15*j,0);eye=target+float3(-.59+.94*j,.17+.42*j,2.52+.88*j);}
   if(k==4){
     target=float3(0.);
     for(int b=24;b<28;b++)target+=.25*mix(sim[n*128+b].xyz,sim[n*128+128+b].xyz,when-n);
     target.y-=.085;eye=target+float3(.07+.20*j,.02+.21*j,1.04+.36*j);
   }
   if(k==5){eye=float3(-2.-1.91*j,.565+.88*j,3.87-.55*j);angle=(frame-216.)*2.25/24.;}
   float3 w=normalize(target-eye),u=normalize(cross(w,float3(0,1,0))),v=cross(u,w);
   float3 dir=normalize(w*focal+u*q.x+v*q.y);
   sum+=scene(eye,dir,angle,k,2.*j-1.,sim+128*n,when-n);
 }
 float3 c=sum/p.samples;
 c*=1.-.82*dot(uv-.5,uv-.5);
 c=c*(2.51*c+.03)/(c*(2.43*c+.59)+.14);
 c=pow(saturate(c),float3(.4545));
 c=mix(c,float3(.018,.038,.067),smoothstep(.64,1.,uv.y)*.95);
 c*=.61+.39*smoothstep(0.,.17,uv.y);
 float4 cap=float4(overlay[idx])/255.;
 float visible=smoothstep(0.,.09,s)*smoothstep(0.,.085,1.-s);
 if(k==4 && uv.y>.59 && uv.y<.63 && uv.x>.047 && uv.x<.197){
   int g=int((uv.x-.047)/.025);
   int flags=int(sim[128*(p.local/5)+119].z);
   if(abs(uv.y-.613)<.006 && fract((uv.x-.047)/.025)<.84)
     c=mix(c,g<int(popcount(uint(flags)))?float3(1.,.72,.34):float3(.21,.28,.33),visible);
 }
 c=cap.rgb*visible+(1.-cap.a*visible)*c;
 if(uv.y>.951&&uv.y<.9525&&uv.x>.046&&uv.x<.954)c=mix(c,(uv.x-.046)/.908<=(p.frame+1.)/720.?float3(1,.69,.31):float3(.19,.245,.29),.92);
 c*=smoothstep(0.,10.,float(p.frame+1))*smoothstep(0.,15.,720.-p.frame);
 image[idx]=uchar4(uchar3(saturate(c)*255.+.5),255);
}
