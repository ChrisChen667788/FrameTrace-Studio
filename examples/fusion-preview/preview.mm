// Offline, trusted scene data exported from Blender. Logs never use stdout.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <simd/simd.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>
using namespace simd;
using std::vector; using std::isfinite;
using Device=id<MTLDevice>;
using Buf=id<MTLBuffer>;
using Tex=id<MTLTexture>;
using Pipe=id<MTLRenderPipelineState>;
using Compute=id<MTLComputePipelineState>;
constexpr int samples=64*36, nBalls=54, total=samples+nBalls;
struct Uniform {
    float4x4 vp,model,light,oldVP,oldModel;
    float4 eye, setup;
    uint4 opt;
};
struct Vertex {float data[11];};
struct Object { Buf mesh; int count, kind; };
static void ensure(bool good, NSString *msg){
    if(!good){fprintf(stderr,"%s\n",msg.UTF8String);exit(2);}
}
static NSString* join(NSString *folder,NSString *name){return [folder stringByAppendingPathComponent:name];}
static NSData* bytes(NSString *path){
    NSError *err=nil;
    auto data=[NSData dataWithContentsOfFile:path options:NSDataReadingMappedIfSafe error:&err];
    ensure(data!=nil,err.localizedDescription);
    return data;
}
static float scalar(id n){
    ensure([n isKindOfClass:[NSNumber class]] && isfinite([n floatValue]),@"Invalid numeric field");
    return [n floatValue];
}
static NSArray* checkedArray(id a, int count=-1){
    ensure([a isKindOfClass:[NSArray class]] && (count<0||[a count]==count),@"Invalid array dimensions");
    return a;
}
static float3 point(NSArray* a,int start=0){
    return {scalar(a[start]),scalar(a[start+1]),scalar(a[start+2])};
}
static float4x4 matrixOf(NSArray *a){
    checkedArray(a,16);
    float4x4 m;
    for(int i=0;i<16;i++)m.columns[i%4][i/4]=scalar(a[i]);
    return m;
}
struct Frame {
    float4x4 vp,drum,drive;
    float lens,focus,fstop;
    float3 eye;
    bool cut;
    int count;
    float4 particles[nBalls]{};
};
static Frame unpack(NSDictionary *f,float aspect){
    Frame r;
    auto c=matrixOf(f[@"camera"]);
    r.eye=c.columns[3].xyz;
    r.drum=matrixOf(f[@"drum"]);r.drive=matrixOf(f[@"drive"]);
    r.lens=scalar(f[@"lens"])/18.f;
    ensure(r.lens>0&&abs(determinant(c))>.000001f,@"Invalid camera");
    constexpr float nearZ=.025,farZ=115, q=farZ/(nearZ-farZ);
    float4x4 proj(float4{r.lens,0,0,0},float4{0,r.lens*aspect,0,0},
                 float4{0,0,q,-1},float4{0,0,q*nearZ,0});
    r.vp=proj*inverse(c);
    r.cut=scalar(f[@"cut"])!=0;
    r.fstop=f[@"fstop"]?scalar(f[@"fstop"]):4.f;
    r.focus=f[@"distance"]?scalar(f[@"distance"]):max(.5f,length(r.eye-float3{0,0,3.35})-(r.cut?.2f:1.6f));
    auto ps=checkedArray(f[@"particles"]);
    ensure(!ps.count||ps.count==nBalls,@"Expected 54 simulated particles");
    r.count=r.cut?int(ps.count):0;
    for(int j=0;j<r.count;j++){
        auto b=checkedArray(ps[j],4);float s=scalar(b[3]); ensure(s>0,@"Invalid radius");
        r.particles[j]=make_float4(point(b),s);
    }
    return r;
}
// Read each object exactly once. Do not materialize 1440 grids of NSNumber.
static vector<NSRange> offsets(NSData *data) {
    const auto *p=static_cast<const char*>(data.bytes);
    int nest=0;bool quote=false,escape=false;size_t start=0;
    vector<NSRange> out;
    for(size_t i=0;i<data.length;i++){
        char c=p[i];
        if(escape){escape=false;continue;}
        if(quote&&c=='\\'){escape=true;continue;}
        if(c=='"')quote=!quote;
        else if(!quote&&c=='{'){if(nest++==0)start=i;}
        else if(!quote&&c=='}'&&--nest==0)out.push_back(NSMakeRange(start,i-start+1));
    }
    ensure(!quote&&nest==0&&!out.empty(),@"Expected frame array");
    return out;
}
static float4x4 lightView(){
    float3 front=normalize(float3{-.55,.68,1.}), right=normalize(cross(float3{0,0,1},front)), up=cross(front,right);
    float3 center{0,0,3.1};
    float4x4 b(make_float4(right/8.9,-dot(right,center)/8.9),make_float4(up/8.9,-dot(up,center)/8.9),
              make_float4(-front/31.,.5+dot(front,center)/31.),float4{0,0,0,1});
    return transpose(b);
}
using Mesh=vector<Vertex>;
static void add(Mesh &m,float3 p,float3 n){
    m.push_back({p.x,p.y,p.z,n.x,n.y,n.z,1,1,1,.3,.26});
}
static void triangle(Mesh&m,float3 a,float3 b,float3 c){
    auto n=cross(b-a,c-a);if(length_squared(n)<1e-18f)return;
    n=normalize(n);add(m,a,n);add(m,b,n);add(m,c,n);
}
static Mesh sphere(){
    Mesh m;
    auto v=[](int i,int j){
        double t=i*2*M_PI/32.,l=(j/20.-.5)*M_PI;
        return float3{float(cos(t)*cos(l)),float(sin(t)*cos(l)),float(sin(l))};
    };
    for(int i=0;i<32;i++)for(int j=0;j<20;j++){
        auto a=v(i,j),b=v(i+1,j),c=v(i+1,j+1),d=v(i,j+1);
        for(float3 s:{a,b,c,a,c,d})add(m,s,s);
    }
    return m;
}
static Mesh water(NSArray *g){
    Mesh m; if(!checkedArray(g).count)return m;
    constexpr int cols=48,rows=24;
    checkedArray(g,cols*rows);
    vector<float3> p;
    for (NSArray* a in g)p.push_back(point(checkedArray(a,3)));
    for(int y=0;y<rows-1;y++)for(int x=0;x<cols-1;x++){
        int i=y*cols+x;
        triangle(m,p[i],p[i+1],p[i+cols]);
        triangle(m,p[i+cols],p[i+1],p[i+cols+1]);
    }
    return m;
}
static Mesh arrows(NSArray *flow) {
    Mesh m;checkedArray(flow);
    for(NSArray *a in flow){
        auto p=point(checkedArray(a,6)),d=point(a,3);float len=length(d);
        if(len<.001f)continue;
        auto z=normalize(d),x=normalize(cross(z,abs(z.z)>.91?float3{1,0,0}:float3{0,0,1}));
        auto y=cross(z,x);float radius=clamp(len*.035f,.0025f,.009f);
        float3 neck=p+z*(len-min(len*.29f,radius*6));
        auto radial=[&](int i){return radius*(x*cosf(i*M_PI/4)+y*sinf(i*M_PI/4));};
        for(int i=0;i<8;i++){
            auto b=radial(i),c=radial(i+1);
            triangle(m,p+b,p+c,neck+c);triangle(m,p+b,neck+c,neck+b);
            triangle(m,neck+2.4f*b,neck+2.4f*c,p+d);
        }
    }
    return m;
}
static Object buffer(Device dev,int kind,const void* data,size_t size){
    ensure(size%(3*sizeof(Vertex))==0&&size<=(1UL<<30),@"Invalid triangle data");
    if(!size)return {nil,0,kind};
    Buf b=[dev newBufferWithBytes:data length:size options:MTLResourceStorageModeShared];
    ensure(b!=nil,@"No GPU memory for mesh");
    return {b,int(size/sizeof(Vertex)),kind};
}
static Object build(Device dev,int kind,Mesh const& m){return buffer(dev,kind,m.data(),m.size()*sizeof(Vertex));}
static Tex texture(Device d,MTLPixelFormat fmt,int w,int h) {
    auto t=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:fmt width:w height:h mipmapped:NO];
    t.usage=MTLTextureUsageRenderTarget|MTLTextureUsageShaderRead;
    t.storageMode=MTLStorageModePrivate;
    auto x=[d newTextureWithDescriptor:t];ensure(x!=nil,@"Texture allocation failed");
    return x;
}
static Pipe pipeline(Device d,id<MTLLibrary> lib,bool shadows,bool alpha) {
    auto desc=[MTLRenderPipelineDescriptor new];
    desc.vertexFunction=[lib newFunctionWithName:@"mainVS"];
    desc.fragmentFunction=[lib newFunctionWithName:shadows?@"shadowFS":@"mainFS"];
    desc.depthAttachmentPixelFormat=MTLPixelFormatDepth32Float;
    if(!shadows){
        auto c=desc.colorAttachments[0]; c.pixelFormat=MTLPixelFormatRGBA16Float;
        desc.colorAttachments[1].pixelFormat=MTLPixelFormatRG16Float;
        if(alpha){
            c.writeMask=MTLColorWriteMaskRed|MTLColorWriteMaskGreen|MTLColorWriteMaskBlue;
            c.blendingEnabled=YES;
            c.sourceRGBBlendFactor=MTLBlendFactorSourceAlpha;
            c.destinationRGBBlendFactor=MTLBlendFactorOneMinusSourceAlpha;
            desc.colorAttachments[1].writeMask=MTLColorWriteMaskNone;
        }
    }
    NSError *err=nil;
    auto x=[d newRenderPipelineStateWithDescriptor:desc error:&err];
    ensure(x!=nil,err.localizedDescription);
    return x;
}
static Compute kernel(Device d,id<MTLLibrary> lib,NSString *name){
    NSError *err=nil; auto s=[d newComputePipelineStateWithFunction:[lib newFunctionWithName:name] error:&err];
    ensure(s!=nil,err.localizedDescription);return s;
}
static void store(FILE *report,unsigned frame,float *depth,int count){
    fprintf(report,"{\"frame\":%u,\"depth_m\":[",frame);
    int projected=0,visible=0,hits=0;
    for(int i=0;i<samples;i++)if(depth[i]>0 && isfinite(depth[i])){
        fprintf(report,"%s%.7g",hits++?",":"",depth[i]);
    }
    for(int j=0;j<count;j++){
        projected+=depth[samples+j]>.5;
        visible+=depth[samples+j]>1.5;
    }
    fprintf(report,"],\"visible\":%d,\"projected\":%d,\"total\":%d}\n",visible,projected,count);
    ensure(!ferror(report),@"Depth report write error");
}

int main(int argc, char**argv){
 @autoreleasepool {
    if(argc!=5){fprintf(stderr,"preview <scene-directory> <width> <first-frame> <frame-count>\n");return 2;}
    int w=atoi(argv[2]), h=(w/16)*9, start=atoi(argv[3]), count=atoi(argv[4]);
    ensure(w>=320 && w<=4096 && w%16==0 && start>=1 && count>=1,@"Invalid render range");
    NSString *root=@(argv[1]);
    Device d=MTLCreateSystemDefaultDevice();ensure(d!=nil,@"Metal unavailable");
    auto exe=[NSProcessInfo processInfo].arguments[0];
    auto sh=join([exe stringByDeletingLastPathComponent],@"preview.metal");
    NSError *err=nil;
    auto str=[NSString stringWithContentsOfFile:sh encoding:NSUTF8StringEncoding error:&err];
    ensure(str!=nil,err.localizedDescription);
    auto lib=[d newLibraryWithSource:str options:nil error:&err];ensure(lib!=nil,err.localizedDescription);
    Pipe light=pipeline(d,lib,true,false),mainPipe=pipeline(d,lib,false,false),alpha=pipeline(d,lib,false,true);
    Compute probe=kernel(d,lib,@"probe"), finish=kernel(d,lib,@"finish");
    auto data=bytes(join(root,@"frames.json"));auto index=offsets(data);
    ensure(size_t(start-1)+count<=index.size(),@"Frame range exceeds input");
    vector<Object> shapes;
    for(NSString* name in @[@"static.bin",@"drum.bin",@"drive.bin",@"shell.bin"]) @autoreleasepool {
        auto raw=bytes(join(root,name));
        shapes.push_back(buffer(d,int(shapes.size()+1),raw.bytes,raw.length));
        fprintf(stderr,"%s : %d triangles\n",name.UTF8String,shapes.back().count/3);
    }
    shapes.push_back(build(d,5,sphere()));
    Tex shadow=texture(d,MTLPixelFormatDepth32Float,2048,2048), z=texture(d,MTLPixelFormatDepth32Float,w,h);
    Tex color=texture(d,MTLPixelFormatRGBA16Float,w,h), motion=texture(d,MTLPixelFormatRG16Float,w,h);
    auto desc=[MTLDepthStencilDescriptor new];
    desc.depthCompareFunction=MTLCompareFunctionLess;desc.depthWriteEnabled=true;
    auto depthWrite=[d newDepthStencilStateWithDescriptor:desc];
    desc.depthWriteEnabled=false;
    auto depthRead=[d newDepthStencilStateWithDescriptor:desc];
    auto queue=[d newCommandQueue];
    Buf image=[d newBufferWithLength:w*h*4 options:MTLResourceStorageModeShared];
    Buf depths=[d newBufferWithLength:total*sizeof(float) options:MTLResourceStorageModeShared];
    ensure(image&&depths,@"Output buffer allocation failed");
    NSString *path=join(root,[NSString stringWithFormat:@"depth-%d-%d.jsonl",start,count]);
    if(getenv("FT_DEPTH"))path=@(getenv("FT_DEPTH"));
    FILE *report=fopen(path.fileSystemRepresentation,"wx");ensure(report!=nullptr,@"Set FT_DEPTH to a new output file");
    fprintf(stderr,"%s / %d x %d / %d frames\n",d.name.UTF8String,w,h,count);
    Frame old{};
    for(int frame=start;frame<start+count;frame++) @autoreleasepool {
        NSDictionary *json=[NSJSONSerialization JSONObjectWithData:[data subdataWithRange:index[frame-1]] options:0 error:&err];
        ensure([json isKindOfClass:[NSDictionary class]],@"Invalid frame JSON");
        Frame f=unpack(json,float(w)/h);
        if(!f.cut) {
            for(float x:{-3.f,-2.f,-1.f,0.f,1.f,2.f,3.f})
                f.particles[f.count++]={x,0,3.35,-2};
            for(float x:{2.77f,3.39f,4.2f,5.22f,6.1f,7.39f})
                f.particles[f.count++]={x,3.37,2.57,-3};
        }
        if(frame==start||f.cut!=old.cut||f.count!=old.count||((frame-1)%240)==0)old=f;
        Uniform u{f.vp,matrix_identity_float4x4,lightView(),old.vp,matrix_identity_float4x4,
                  make_float4(f.eye,f.lens),float4{float(w),float(h),f.focus,f.fstop},
                  uint4{0,unsigned(f.cut),unsigned(frame),unsigned(f.count)}};
        float4 particles[nBalls*2];memcpy(particles,f.particles,sizeof(f.particles));
        memcpy(particles+nBalls,old.particles,sizeof(old.particles));
        shapes.resize(5);
        if(f.cut){
            shapes.push_back(build(d,7,water(json[@"water"])));
            shapes.push_back(build(d,8,arrows(json[@"flow"])));
        }
        auto cmd=[queue commandBuffer];
        for(int pass=0;pass<2;pass++){
            auto rp=[MTLRenderPassDescriptor renderPassDescriptor];
            auto dep=rp.depthAttachment;dep.texture=pass?z:shadow;dep.clearDepth=1.;
            dep.loadAction=MTLLoadActionClear;dep.storeAction=MTLStoreActionStore;
            if(pass)for(int k=0;k<2;k++){
                auto c=rp.colorAttachments[k];c.texture=k?motion:color;
                c.clearColor=k?MTLClearColorMake(0,0,0,0):MTLClearColorMake(.031,.061,.1,1.);
                c.loadAction=MTLLoadActionClear;c.storeAction=MTLStoreActionStore;
            }
            auto e=[cmd renderCommandEncoderWithDescriptor:rp];
            [e setCullMode:MTLCullModeNone];
            [e setVertexBytes:particles length:sizeof(particles) atIndex:2];
            if(pass)[e setFragmentTexture:shadow atIndex:0];
            else [e setDepthBias:.00005 slopeScale:1.2 clamp:.0015];
            for(auto &o:shapes){
                int k=o.kind;
                if(!o.count||(k==5&&(!f.count||!f.cut))||(!pass&&k>=7))continue;
                Uniform s=u;s.opt.x=k;
                if(!pass)s.vp=u.light;
                if(k==2||k==4){s.model=f.drum;s.oldModel=old.drum;}
                if(k==3){s.model=f.drive;s.oldModel=old.drive;}
                [e setRenderPipelineState:pass?(k>=7?alpha:mainPipe):light];
                [e setDepthStencilState:k>=7?depthRead:depthWrite];
                [e setVertexBuffer:o.mesh offset:0 atIndex:0];
                [e setVertexBytes:&s length:sizeof(s) atIndex:1];
                [e setFragmentBytes:&s length:sizeof(s) atIndex:1];
                [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:o.count instanceCount:k==5?f.count:1];
            }
            [e endEncoding];
        }
        auto enc=[cmd computeCommandEncoder];
        [enc setBytes:&u length:sizeof(u) atIndex:0];
        [enc setComputePipelineState:probe];[enc setBuffer:depths offset:0 atIndex:1];
        [enc setBytes:particles length:sizeof(particles) atIndex:2];[enc setTexture:z atIndex:0];[enc setTexture:color atIndex:1];
        [enc dispatchThreads:MTLSizeMake(samples+f.count,1,1) threadsPerThreadgroup:MTLSizeMake(128,1,1)];
        [enc setComputePipelineState:finish];[enc setBuffer:image offset:0 atIndex:1];
        [enc setTexture:color atIndex:0];[enc setTexture:z atIndex:1];[enc setTexture:motion atIndex:2];
        [enc dispatchThreads:MTLSizeMake(w,h,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        [enc endEncoding];[cmd commit];[cmd waitUntilCompleted];
        ensure(cmd.status==MTLCommandBufferStatusCompleted,cmd.error.localizedDescription);
        store(report,frame,(float*)depths.contents,f.count);
        ensure(fwrite(image.contents,4,w*h,stdout)==size_t(w*h),@"Image write failed");
        if(frame==start||frame%24==0||frame==start+count-1)
            fprintf(stderr,"Frame %d / %.2f ms GPU\n",frame,1000.*(cmd.GPUEndTime-cmd.GPUStartTime));
        old=f;
    }
    ensure(fclose(report)==0&&fflush(stdout)==0,@"Failed to finish stream");
 }
 return 0;
}
