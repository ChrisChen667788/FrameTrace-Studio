import * as T from "three";

// Visual aids only. Keep the GLB vertex positions and inspection data untouched.
export function bench() {
  const plane = new T.PlaneGeometry(60, 60);
  const shader = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    uniforms: {
      radius: { value: 1 },
      aspect: { value: 1 },
      showGrid: { value: 1 },
      fade: { value: 1 },
      disc: { value: 1 },
    },
    vertexShader: `varying vec2 at;
    void main(){ at=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
    fragmentShader: `varying vec2 at;
    uniform float radius,aspect,showGrid,fade,disc;
    float line(vec2 pos){
     vec2 fw=max(fwidth(pos),vec2(.0001));
     vec2 c=abs(fract(pos-.5)-.5)/fw;
     return (1.-min(1.,min(c.x,c.y)))*(1.-smoothstep(.18,.5,max(fw.x,fw.y)));
    }
    void main(){
     vec2 p=at*vec2(1.,1./max(.2,aspect))/radius;
     float r=mix(max(abs(p.x),abs(p.y)),length(p),disc);
     float shade=.72*(1.-smoothstep(.61,1.34,r))+.18*(1.-smoothstep(.8,1.72,r));
     float grid=(line(at*5.)*.088+line(at)*.085)*(1.-smoothstep(.75,4.25,length(at)))*showGrid;
     float opacity=shade+grid*(1.-shade);
     vec3 rgb=mix(vec3(.015,.022,.038),vec3(.50,.66,.83),grid*(1.-shade)/max(.001,opacity));
     gl_FragColor=vec4(rgb,opacity*fade);
    }`,
  });
  const mesh = new T.Mesh(plane, shader);
  return mesh;
}

export function finish(
  material: T.MeshStandardMaterial,
  circular: boolean,
  dark: boolean,
) {
  const top = material.name === "Face";
  const bore = material.name === "Bores";
  material.roughness = top ? 0.36 : 0.27;
  material.metalness = 0.77;
  material.polygonOffset = true;
  material.polygonOffsetFactor = 1;
  material.polygonOffsetUnits = 1;
  material.customProgramCacheKey = () =>
    ["finish", top, bore, circular, dark].join("-");
  material.onBeforeCompile = (s) => {
    s.vertexShader =
      "varying vec3 at;\n" +
      s.vertexShader.replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
      vec4 pLocal=vec4(position,1.);
      #ifdef USE_INSTANCING
        pLocal=instanceMatrix*pLocal;
      #endif
      at=(modelMatrix*pLocal).xyz;`,
      );
    s.fragmentShader =
      "varying vec3 at;\n" +
      s.fragmentShader.replace(
        "#include <opaque_fragment>",
        `
      vec3 eye=normalize(cameraPosition-at);
      vec3 n=inverseTransformDirection(normal,viewMatrix);
      vec3 reflected=reflect(-eye,n);
      vec2 radial=normalize(at.xy+vec2(.00001));
      vec2 machining=${circular ? "radial" : "vec2(0.,1.)"};
      float a=dot(machining,normalize(eye.xy+vec2(.0001)));
      float radialGain=pow(abs(a),6.);
      float brushed=fract(sin(dot(floor(at.xy*1180.),vec2(12.9898,78.233)))*43758.5453)-.5;
      float uv=${circular ? "length(at.xy)" : "at.y"};
      float grain=sin(uv*645.)*.05*(1.-smoothstep(1.,5.,fwidth(uv)*645.))+brushed*.075;
      float edge=pow(1.-clamp(dot(eye,n),0.,1.),2.);
      float key=pow(clamp(.5+.5*dot(reflected.xy,vec2(-.82,-.57)),0.,1.),19.);
      float strip=pow(clamp(.5+.5*dot(reflected.xy,vec2(.32,.94)),0.,1.),12.);
      vec3 film=outgoingLight;
      ${
        top
          ? `
        float shine=.19+.43*radialGain+.18*at.y-.15*at.x;
        film=film*.16+vec3(.69,.8,.99)*shine+vec3(.54,.49,.4)*pow(radialGain,2.);
        film*=1.+grain;
      `
          : `
        film=film*.23+vec3(.055,.076,.118)+key*vec3(.43,.61,.84)+strip*vec3(.76,.72,.64)+vec3(.07,.11,.15)*edge;
        film*=1.+.2*at.z+grain*.5;
        ${bore ? "film*=.4+.22*smoothstep(-.1,.12,at.z);" : ""}
      `
      }
      outgoingLight=max(vec3(0.),film)*${dark ? ".175" : "1."};
      #include <opaque_fragment>`,
      );
  };
}
