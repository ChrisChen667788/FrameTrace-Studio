// Native macOS renderer. The simulation is an input, never inferred from images.
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#include <cmath>
#include <cstdlib>
#include <cstdio>
#include <algorithm>
using namespace std;
struct Params {int w,h,frame,chapter,local,count,steps,samples;};
struct Vec {float x,y,z,w;};
static void require(bool ok, NSString *msg) {
    if (!ok) { fprintf(stderr,"%s\n",msg.UTF8String); exit(2); }
}
static void drawText(NSString *s, int x,int top, CGFloat sz, NSColor *color, bool mono=false) {
    NSFont *font=mono ? [NSFont monospacedSystemFontOfSize:sz weight:NSFontWeightMedium] :
                        [NSFont systemFontOfSize:sz weight:sz>60 ? NSFontWeightSemibold:NSFontWeightRegular];
    [s drawAtPoint:NSMakePoint(x,2160-top-sz*1.27)
       withAttributes:@{NSFontAttributeName:font,NSForegroundColorAttributeName:color}];
}
static void titles(id<MTLBuffer> overlay,Params p) {
    memset(overlay.contents,0,overlay.length);
    CGColorSpaceRef cs=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c=CGBitmapContextCreate(overlay.contents,p.w,p.h,8,p.w*4,cs,kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big);
    require(c!=nullptr,@"Could not create title canvas");
    CGContextScaleCTM(c,p.w/3840.,p.h/2160.);
    [NSGraphicsContext saveGraphicsState];
    [NSGraphicsContext setCurrentContext:[NSGraphicsContext graphicsContextWithCGContext:c flipped:NO]];
    int k=p.chapter;
    NSArray *headers=@[@"从转动到断键",@"筒壁如何传递运动",@"磨球与矿团的碰撞",@"液体也在改变轨迹",@"矿团内的连接何时断开？",@"从可视化到可验证"];
    NSArray *notes=@[@"球磨机  /  三维湿磨机理演示",@"旋转筒壁通过接触带动磨球与矿团。",@"慢放 8 倍。6 颗钢球与 12 组黏结矿团在筒内运动。",@"青色短线放大显示流速矢量，颗粒与载液交换动量。",@"慢放 5 倍。连接伸长超过示例阈值时，该连接断开。",@"同一组输入可以复算，真实矿样参数仍需标定。"];
    NSArray *topics=@[@"WET GRINDING",@"CONTACT",@"PARTICLES",@"DRAG EXCHANGE",@"BOND FAILURE",@"REPLAY"];
    NSColor *gold=[NSColor colorWithSRGBRed:1 green:.705 blue:.367 alpha:1];
    NSColor *pearl=[NSColor colorWithSRGBRed:.822 green:.897 blue:.95 alpha:1];
    drawText(@"FRAME TRACE    /    镜证",176,116,42,NSColor.whiteColor,true);
    drawText(@"INDUSTRIAL STUDIES     +     01",2830,126,37,pearl,true);
    drawText([NSString stringWithFormat:@"0%d   /   %@",k+1,topics[k]],182,1623,40,gold,true);
    if(k==4)drawText(@"跟踪矿团   /   剩余连接",182,1220,45,pearl);
    drawText(headers[k],170,1710,105,NSColor.whiteColor);
    drawText(notes[k],178,1880,49,pearl);
    drawText(@"三维数值示例   ·   非现场实测",3030,1902,38,pearl);
    [NSGraphicsContext restoreGraphicsState];CGContextRelease(c);CGColorSpaceRelease(cs);
}
int main(int argc, char **argv) {
 @autoreleasepool {
    if(argc!=7){fprintf(stderr,"film input.json mill.metal width first count samples > out.rgba\n");return 1;}
    int W=atoi(argv[3]),from=atoi(argv[4]),N=atoi(argv[5]),samples=atoi(argv[6]);
    require(W>=320&&W<=3840&&W%32==0&&from>=0&&from<720&&N>=1&&N<=720-from&&samples>=1&&samples<=8,@"Invalid range");
    int H=W*9/16;
    NSError *error=nil;
    auto gpu=MTLCreateSystemDefaultDevice();
    require(gpu!=nil,@"A Metal device is required");
    NSString *program=[NSString stringWithContentsOfFile:@(argv[2]) encoding:NSUTF8StringEncoding error:&error];
    require(program!=nil,@"Missing Metal program");
    auto lib=[gpu newLibraryWithSource:program options:nil error:&error];
    require(lib!=nil,error.localizedDescription);
    auto pipe=[gpu newComputePipelineStateWithFunction:[lib newFunctionWithName:@"mill"] error:&error];
    require(pipe!=nil,error.localizedDescription);
    NSData *json=[NSData dataWithContentsOfFile:@(argv[1])];
    require(json!=nil,@"Missing mill data");
    NSDictionary *doc=[NSJSONSerialization JSONObjectWithData:json options:0 error:&error];
    NSArray *frames=doc[@"frames"];
    require([doc[@"schema"] isEqual:@"frametrace.mill3d.v1"]&&[doc[@"fps"] intValue]==24&&
            [doc[@"omega"] floatValue]==2.25f&&[doc[@"strain"] floatValue]==0.006f&&
            frames.count>=72&&frames.count<5000,@"Expected the 24 fps demonstration preset");
    auto buf=[gpu newBufferWithLength:frames.count*128*sizeof(Vec) options:MTLResourceStorageModeShared];
    auto data=(Vec*)buf.contents;
    for(unsigned j=0;j<frames.count;j++) {
        NSArray *balls=frames[j][@"particles"],*fluid=frames[j][@"fluid"],*bonds=frames[j][@"bonds"];
        require(balls.count==54&&fluid.count==400,@"Unsupported sample geometry");
        for(int i=0;i<54;i++){
            NSDictionary *b=balls[i];require([b[@"id"] intValue]==i,@"Out of order");
            data[j*128+i]={[b[@"x"] floatValue],[b[@"y"] floatValue],[b[@"z"] floatValue],[b[@"r"] floatValue]};
        }
        for(int i=0;i<32;i++){
            NSArray *f=fluid[(i*113+51)%400];
            data[j*128+54+2*i]={[f[0] floatValue],[f[1] floatValue],[f[2] floatValue],0};
            data[j*128+55+2*i]={[f[3] floatValue],[f[4] floatValue],[f[5] floatValue],0};
        }
        for(int i=0;i<3;i++)data[j*128+118+i]={0,0,0,0};
        for(NSArray *b in bonds){
            int a=[b[0] intValue],e=[b[1] intValue];require(a>=0&&a<e&&e<48&&a/4==e/4,@"Invalid cluster");
            int t=a/4,bit=(a%4)*4+e%4;
            (&data[j*128+118+t/4].x)[t%4]+=(1<<bit);
        }
    }
    auto queue=[gpu newCommandQueue];
    auto img=[gpu newBufferWithLength:W*H*4 options:MTLResourceStorageModeShared];
    auto title=[gpu newBufferWithLength:W*H*4 options:MTLResourceStorageModeShared];
    int cuts[]={0,96,216,360,504,624,720},old=-1;
    fprintf(stderr,"%s  %dx%d / %d samples / %lu simulation steps\n",gpu.name.UTF8String,W,H,samples,(unsigned long)frames.count);
    for(int f=from;f<from+N;f++) @autoreleasepool {
        int k=int(upper_bound(cuts,cuts+7,f)-cuts)-1;
        Params p={W,H,f,k,f-cuts[k],cuts[k+1]-cuts[k],int(frames.count),samples};
        if(old!=k){titles(title,p);old=k;}
        auto cb=[queue commandBuffer];auto enc=[cb computeCommandEncoder];
        [enc setComputePipelineState:pipe];[enc setBytes:&p length:sizeof(p) atIndex:0];
        [enc setBuffer:buf offset:0 atIndex:1];[enc setBuffer:title offset:0 atIndex:2];
        [enc setBuffer:img offset:0 atIndex:3];
        [enc dispatchThreads:MTLSizeMake(W,H,1) threadsPerThreadgroup:MTLSizeMake(16,8,1)];
        [enc endEncoding];[cb commit];[cb waitUntilCompleted];
        require(cb.status==MTLCommandBufferStatusCompleted,cb.error.localizedDescription);
        if(fwrite(img.contents,4,W*H,stdout)!=size_t(W*H))return 2;
        if(f%24==0||f==from+N-1)fprintf(stderr,"frame %d   %.1f ms GPU\n",f,1000.*(cb.GPUEndTime-cb.GPUStartTime));
    }
 }
 return 0;
}
