#include <metal_stdlib>
using namespace metal;

struct Mesh { packed_float3 p, n, albedo; float metal, rough; };
struct U {
    float4x4 vp, model, light, oldVP, oldModel;
    float4 eye;     // camera centre, x projection scale
    float4 setup;   // width, height, focal plane, f-stop
    uint4 opt;      // layer, section, frame, particle count
};
struct Vary {
    float4 clip [[position]];
    float3 world;
    float3 normal;
    float3 local;
    float3 color;
    float2 mr;
    float4 before;
    float index [[flat]];
};

vertex Vary mainVS(device const Mesh* verts [[buffer(0)]], constant U& u [[buffer(1)]],
                   constant float4 *particles [[buffer(2)]], uint i [[vertex_id]], uint j [[instance_id]]) {
    Mesh v=verts[i];
    float4 local=float4(v.p,1), p=u.model*local, prev=u.oldModel*local;
    if (u.opt.x==5) {
        // Inscribed ore silhouette. The simulation contact sphere is unchanged.
        if(j<48) {
            float3 q=local.xyz;
            float3 axis=normalize(float3(sin(11.*j+1.),cos(7.*j+.5),sin(4.*j+3.)));
            float3 ridge=normalize(float3(axis.y,-axis.x,.36));
            float taper=min(.97,.78/max(.001,abs(dot(q,ridge))));
            taper=min(taper,.68/max(.001,abs(dot(q,axis))));
            float chip=.035*sin(9.*q.x+2.*j)*sin(7.*q.z+q.y*4.);
            local.xyz*=clamp(taper+chip,.61,.99);
        }
        p.xyz=particles[j].xyz+local.xyz*particles[j].w;
        prev.xyz=particles[54+j].xyz+local.xyz*particles[54+j].w;
    }
    Vary o;
    o.world=p.xyz; o.local=v.p; o.normal=(u.model*float4(v.n,0)).xyz;
    o.clip=u.vp*p; o.before=u.oldVP*prev;
    o.color=v.albedo; o.mr=float2(v.metal,v.rough);
    o.index=float(j);
    return o;
}
bool removed(float3 p,constant U& u) {
    return u.opt.x==4 && u.opt.y>0 && abs(p.x)<2.755 && p.y+.62*(p.z-3.35)>1.4;
}
fragment void shadowFS(Vary in [[stage_in]], constant U& u [[buffer(1)]]){
    if (removed(in.world,u) || in.world.z>8.8) discard_fragment();
}

float hash(float2 p){
    float3 t=fract(p.xyx*float3(.1031,.1030,.0973));
    t+=dot(t,t.yzx+33.33);
    return fract((t.x+t.y)*t.z);
}
float noise(float2 p){
    float2 f=fract(p), a=f*f*(3.-2.*f), b=floor(p);
    return mix(mix(hash(b),hash(b+float2(1,0)),a.x),
               mix(hash(b+float2(0,1)), hash(b+1.),a.x),a.y);
}
float shadow(float3 p, float3 n, constant U& u, depth2d<float> atlas) {
    float3 l=(u.light*float4(p+n*.0045,1.)).xyz;
    if(any(abs(l.xy)>float2(.997))||l.z<0.||l.z>=1.)return 1.;
    float2 uv=l.xy*float2(.5,-.5)+.5;
    constexpr sampler s(coord::normalized, address::clamp_to_edge,
                        filter::linear,compare_func::less_equal);
    float q=0;
    for(int a=0;a<4;a++) {
        float2 d=float2((a&1)?1.:-1., (a&2)?1.:-1.);
        q+=atlas.sample_compare(s,uv+d*(.82/2048.),l.z-.00042);
    }
    return q*.25;
}
float3 keyDir(){return normalize(float3(-.55,.68,1.));}
float3 studio(float3 r,float rough,float3 p){
    float a=.009+.18*rough*rough;
    float3 result=mix(float3(.035,.040,.05),float3(.33,.45,.56),saturate(.5+.58*r.z));
    float u=abs(dot(r,normalize(float3(.35,.79,.5)))-.27+.012*p.x);
    float v=abs(dot(r,normalize(float3(.49,.04,-.76)))+.26);
    float3 edge=float3(.55,.82,1.)*smoothstep(.02,.58,r.z);
    result+=edge*(2.9*exp(-u*u/(a*.37))+.64*exp(-v*v/(a*.32)));
    float x=abs(r.x-.71), y=abs(r.y+.61-.01*p.z);
    result+=float3(1.,.55,.25)*smoothstep(.1,.71,r.z)*3.4*exp(-y*y/a);
    result+=float3(.7,.87,1.)*1.85*exp(-x*x/a)*smoothstep(-.12,.55,-r.y);
    float room=abs(r.z-.1+.052*r.x+.002*p.x);
    result+=float3(.72,.88,1.)*1.15*exp(-room*room/(a*.24));
    return result;
}
struct Pixel { half4 color [[color(0)]]; half2 velocity [[color(1)]]; };
fragment Pixel mainFS(Vary in [[stage_in]], constant U& u [[buffer(1)]],
                      depth2d<float> atlas [[texture(0)]]) {
    float3 p=in.world;
    if (removed(p,u))discard_fragment();
    uint kind=u.opt.x;
    float3 V=normalize(u.eye.xyz-p);
    float3 n=normalize(in.normal);
    if(dot(n,V)<0.) n=-n;
    float3 c=clamp(in.color,.003,4.);
    float metal=saturate(in.mr.x), rough=clamp(in.mr.y,.13,.92);
    float2 uv=float2(in.local.x+.43*in.local.y,in.local.z+.79*in.local.y);
    float2 grainUV=uv;
    float3 pert=float3(.23,.1,.4);
    if(kind==5) {
        grainUV=uv*.12+in.index*3.;
        if(in.index<48.) {
            c=mix(float3(.107,.039,.024),float3(.46,.179,.052),fract(in.index*.682));
            c*=.38+.75*noise(grainUV*36.)+.27*noise(grainUV*203.);
            float3 plane=normalize(cross(dfdx(p),dfdy(p)));
            if(dot(plane,V)<0.)plane=-plane;
            n=normalize(mix(plane,n,.25));
            rough=.59;metal=.036;
            pert=float3(1.7,1.8,1.3);
        } else {
            c=float3(.42,.48,.56);rough=.185;metal=.96;
        }
    }
    float clouds=noise(grainUV*5.8), detail=noise(grainUV*102.);
    float2 width=fwidth(grainUV);
    float micro=mix(noise(grainUV*493.),.5,smoothstep(.0007,.004,max(width.x,width.y)));
    float scratch=noise(grainUV*float2(14.,303.));
    float patina=smoothstep(.71,.89,clouds+.1*detail);
    c*=.89+.14*detail+.072*micro-.18*patina;
    rough=clamp(rough+.08*(scratch-.5)+.16*(clouds-.5)+.054*patina,.113,.91);
    n=normalize(n+pert*float3(detail-.5,micro-.5,scratch-.5)*.146);
    if(kind<5){
        float dust=smoothstep(.35,.97,n.z)*smoothstep(.21,.74,clouds+.1*detail);
        c=mix(c,float3(.38,.266,.152),.2*dust);
        rough=clamp(rough+.076*dust,.11,.95);
        if(kind==4){
            c*=float3(.48,.592,.69);metal=max(metal,.42);rough=clamp(.75*rough,.2,.52);
        }
    }
    float nV=saturate(dot(n,V));
    float3 L=keyDir(), R=reflect(-V,n);
    float nL=saturate(dot(n,L)), sh=shadow(p,n,u,atlas);
    float3 F0=mix(float3(.043),c,metal);
    float3 fres=F0+(1.-F0)*pow(1.-nV,5.);
    float3 skylight=mix(float3(.024,.032,.042),float3(.155,.233,.345),saturate(.47+.55*n.z));
    float3 fillDir=normalize(float3(.71,.68,.35));
    float3 rimDir=normalize(float3(.5,-.86,.4));
    float fill=saturate(dot(fillDir,n)),rim=saturate(dot(rimDir,n));
    float3 diffuse=skylight+fill*float3(.103,.192,.296)+rim*float3(1.39,.62,.2)
        +nL*mix(.049,1.,sh)*float3(1.18,1.28,1.33);
    float3 env=studio(R,rough,p);
    float3 spec=env*(1.-rough*.56)*(.32+.68*sh);
    spec+=float3(.89,.96,1.)*sh*pow(saturate(dot(R,L)),1.+13./rough)*4.;
    spec+=float3(1.,.54,.225)*pow(saturate(dot(R,rimDir)),5.+10./rough)*5.;
    float3 color=c*diffuse*(1.-metal*.94)+spec*fres;
    color+=float3(.18,.29,.42)*(.42+.58*sh)*pow(1.-nV,4.);
    float alpha=float(kind);
    if(kind==7) {
        float waves=noise(p.xy*16.+float(u.opt.z)*.002);
        n=normalize(n+float3(.15*(waves-.5),.094*(micro-.5),0.));
        color=float3(.008,.193,.213)*(.74+.53*clouds)+studio(reflect(-V,n),.14,p)*.095;
        alpha=.29+.29*pow(1.-nV,4.);
    }
    if(kind==8){color=float3(.025,1.32,1.67)*(.65+.35*nV);alpha=.89;}
    float3 haze=float3(.051,.115,.17);
    color=mix(color,haze,1.-exp(-.011*max(0.,in.clip.w>0.?1./in.clip.w-3.:0.)));
    if(kind<5 && p.z<1.4){
        float under=exp(-abs(p.y)*.35)*exp(-pow(abs(p.x*.203),4.));
        color*=1.-.54*under;
    }
    float2 uvNow=in.clip.xy/u.setup.xy;
    float2 before=in.before.xy/max(in.before.w,.001)*float2(.5,-.5)+.5;
    float2 motion=clamp((uvNow-before)*u.setup.xy,-26.,26.);
    return {half4(half3(color),half(alpha)),half2(motion)};
}

// Metal 0..1 depth, Blender camera lens, near 0.025 m, far 115 m.
float linearZ(float d){return .025*115./(115.-d*(115.-.025));}
float rangeAt(float2 frag,float d,constant U& u){
    float2 slopes=(frag*2.-u.setup.xy)/(u.eye.w*u.setup.x);
    return linearZ(d)*sqrt(1.+dot(slopes,slopes));
}
kernel void probe(constant U& u [[buffer(0)]],device float *out [[buffer(1)]],
                  constant float4 *particles [[buffer(2)]], depth2d<float,access::read> depth [[texture(0)]],
                  texture2d<half,access::read> objectIDs [[texture(1)]],
                  uint i [[thread_position_in_grid]]){
    if(i<64*36){
        uint2 k=uint2(i%64,i/64);
        uint2 xy=uint2((float2(k)+.5)*u.setup.xy/float2(64,36));
        float d=depth.read(xy);
        out[i]=d>=1.?0.:rangeAt(float2(xy)+.5,d,u);
    }else if(i<64*36+u.opt.w){
        float4 p=particles[i-64*36];
        float4 cp=u.vp*float4(p.xyz,1);
        out[i]=0.;
        if(cp.w<=0.||abs(cp.x)>=cp.w||abs(cp.y)>=cp.w||cp.z<0.||cp.z>=cp.w)return;
        float2 xy=(cp.xy/cp.w*float2(.5,-.5)+.5)*u.setup.xy;
        uint2 idx=uint2(xy);
        float d=depth.read(idx);
        uint id=uint(objectIDs.read(idx).a+.5h);
        if(p.w<0.){
            // Anchor ray must terminate on the intended physical subassembly.
            bool expected=(p.w==-3.)?(id==3):(id==2||id==4);
            out[i]=(d<1.&&expected)?2.:1.;
            return;
        }
        float dist=rangeAt(float2(idx)+.5,d,u);
        float front=length(p.xyz-u.eye.xyz)-p.w;
        out[i]=(d<1. && id==5 && dist>=front-.003 && dist<=front+max(.006,p.w*.45))?2.:1.;
    }
}
kernel void finish(constant U& u [[buffer(0)]],device uchar4 *pixels [[buffer(1)]],
                   texture2d<half,access::sample> scene [[texture(0)]],
                   depth2d<float,access::read> depth [[texture(1)]],
                   texture2d<half,access::read> velocity [[texture(2)]],
                   uint2 gid [[thread_position_in_grid]]) {
    if(gid.x>=u.setup.x||gid.y>=u.setup.y)return;
    float2 uv=(float2(gid)+.5)/u.setup.xy;
    float2 offset=uv-.5;
    float d=depth.read(gid),z=linearZ(d);
    float2 motion=float2(velocity.read(gid).xy);
    float3 col=float3(scene.read(gid).rgb);
    float invd=1./max(.08,z);
    float pixel=u.setup.x/1920.;
    float focus=u.setup.z;
    float focalMM=u.eye.w*18.;
    float diameter=focalMM*focalMM/(max(.8,u.setup.w)*max(1.,focus*1000.-focalMM))*abs(1.-focus*invd)*u.setup.x/36.;
    float blur=clamp(diameter*.91,0.,3.4*pixel);
    float ao=0.;
    constexpr sampler linearClamp(coord::normalized,address::clamp_to_edge,filter::linear);
    if(d<1.) {
        float2 disk=float2(1.,0.);
        float radius=clamp(u.eye.w*u.setup.x*.056*invd,3.,26.*pixel);
        float weight=1.;
        for (int i=0;i<10;i++){
            float h=(i+.5)/10.;
            float2 delta=disk*sqrt(h);
            int2 probeAt=clamp(int2(float2(gid)+delta*radius),int2(0),int2(u.setup.xy)-1);
            float dz=z-linearZ(depth.read(uint2(probeAt)));
            ao+=smoothstep(.004,.023,dz)*(1.-smoothstep(.039,.255,dz));
            float2 a=uv+(delta*blur+motion*(h-.5)*.41)/u.setup.xy;
            float b=linearZ(depth.read(uint2(clamp(a*u.setup.xy,float2(0.),u.setup.xy-1.))));
            float k=1.-smoothstep(.04,.62,z-b);
            col+=k*float3(scene.sample(linearClamp,a).rgb);
            weight+=k;
            disk=float2(-.737368*disk.x-.67549*disk.y,.67549*disk.x-.737368*disk.y);
        }
        col=col/weight*exp(-.149*ao);
    }
    float vignette=1.-.95*dot(offset,offset);
    col*=.72*vignette;
    col=max(float3(0.),col-float3(.009,.008,.007));
    col=col*(2.51*col+.03)/(col*(2.43*col+.59)+.14);
    col=pow(saturate(col),float3(.454545));
    col+=(hash(float2(gid))-.5)/255.;
    pixels[gid.y*uint(u.setup.x)+gid.x]=uchar4(uchar3(saturate(col)*255.+.5),255);
}
