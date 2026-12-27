"""Local studio for FrameTrace-generated GLBs. Run with a background Blender.
blender -b -t 4 -P frametrace/studio.py -- /absolute/model.glb /absolute/image.png
"""
import json
from pathlib import Path
import struct
import sys

import bpy
from mathutils import Vector


def point(obj, target=(0,0,0)):
    obj.rotation_euler=(Vector(target)-obj.location).to_track_quat('-Z','Y').to_euler()


def softbox(name, pos, power, colour, width, height):
    lamp=bpy.data.lights.new(name, 'AREA')
    lamp.energy=power
    lamp.shape='RECTANGLE'
    lamp.size=width
    lamp.size_y=height
    lamp.color=colour
    obj=bpy.data.objects.new(name,lamp)
    bpy.context.scene.collection.objects.link(obj)
    obj.location=pos
    point(obj)
    return obj


def metal(mat, base, roughness, edge):
    if mat.node_tree is None:
        mat.use_nodes=True
    n=mat.node_tree.nodes
    l=mat.node_tree.links
    n.clear()
    shader=n.new('ShaderNodeBsdfPrincipled')
    shader.inputs['Base Color'].default_value=(*base,1)
    shader.inputs['Metallic'].default_value=.88
    shader.inputs['Roughness'].default_value=roughness
    l.new(shader.outputs[0],n.new('ShaderNodeOutputMaterial').inputs[0])
    # Tiny shading-only edge highlights and satin tooling marks. Never modify CAD.
    coords=n.new('ShaderNodeTexCoord')
    scale=n.new('ShaderNodeVectorMath')
    scale.operation='MULTIPLY'
    scale.inputs[1].default_value=(4,12,680)
    l.new(coords.outputs['Object'],scale.inputs[0])
    noise=n.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value=1.6
    noise.inputs['Detail'].default_value=1.2
    l.new(scale.outputs[0],noise.inputs[0])
    bump=n.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value=.17
    bump.inputs['Distance'].default_value=.0006
    l.new(noise.outputs[0],bump.inputs['Height'])
    bevel=n.new('ShaderNodeBevel')
    bevel.samples=4
    bevel.inputs['Radius'].default_value=edge
    l.new(bump.outputs[0],bevel.inputs['Normal'])
    l.new(bevel.outputs[0],shader.inputs['Normal'])


def render(src,dest):
    if not bpy.app.background:
        raise ValueError('Run in a separate background process.')
    if src.suffix.lower()!='.glb' or dest.suffix.lower()!='.png' or dest.exists():
        raise ValueError('Expected an existing local GLB and a new PNG destination.')
    if src.stat().st_size>16_000_000:
        raise ValueError('Unexpected file size.')
    data=src.read_bytes()
    magic,version,total,n,tag=struct.unpack_from('<4sIII4s',data)
    if (magic,version,total,tag)!=(b'glTF',2,len(data),b'JSON'):
        raise ValueError('GLB header mismatch.')
    gltf=json.loads(data[20:20+n])
    if (gltf['asset'].get('generator')!='FrameTrace CAD' or len(gltf['nodes'])!=1 or
        set(gltf)-{'asset','scene','scenes','nodes','meshes','materials','accessors',
                   'bufferViews','buffers'} or len(gltf['buffers'])!=1 or
        set(gltf['buffers'][0])!={'byteLength'}):
        raise ValueError('Use only locally generated FrameTrace CAD meshes.')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(src))
    part,=bpy.context.selected_objects
    panel=part.name=='panel'
    size=2/max(part.dimensions.x,part.dimensions.z)
    part.scale=(size,size,size)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    h=part.dimensions.z
    by_slot=[((.66,.72,.79),.32),((.56,.62,.72),.29),((.38,.42,.49),.33)]
    for mat,props in zip(part.data.materials,by_slot):
        metal(mat,*props,min(.005,part.dimensions.y*.05))

    scene=bpy.context.scene
    scene.render.engine='CYCLES'
    scene.cycles.device='CPU'
    scene.cycles.samples=24
    scene.cycles.use_denoising=True
    scene.cycles.max_bounces=4
    scene.render.threads_mode='FIXED'
    scene.render.threads=4
    scene.render.resolution_x=1600
    scene.render.resolution_y=1200
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'
    scene.render.image_settings.color_mode='RGB'
    scene.view_settings.view_transform='AgX'
    scene.view_settings.look='AgX - Medium High Contrast'
    scene.world=bpy.data.worlds.new('Cool grey')
    scene.world.color=(.12,.15,.21)
    bpy.ops.mesh.primitive_plane_add(size=120,location=(0,0,-h/2))
    floor=bpy.context.object
    stone=bpy.data.materials.new('Graphite')
    if stone.node_tree is None:
        stone.use_nodes=True
    surface=stone.node_tree.nodes.get('Principled BSDF')
    surface.inputs['Base Color'].default_value=(.015,.025,.043,1)
    surface.inputs['Metallic'].default_value=.41
    surface.inputs['Roughness'].default_value=.45
    floor.data.materials.append(stone)

    softbox('Key',(-3.3,-3.6,3.0),335,(1,.96,.93),3.8,2.0)
    softbox('White strip',(-1.75,-2.8,-.22),118,(.95,.97,1),1.4,2.9)
    softbox('Overhead',(.35,.5,4.4),340,(1,.94,.88),4,1)
    softbox('Edge',(2.5,2.2,.9),170,(.67,.83,1),1.1,3.5)
    softbox('Rim',(-2.5,1.4,1.8),156,(.59,.8,1),1,2)
    bpy.ops.object.camera_add(location=(3.05,-5.4,1.90 if panel else 2.05))
    cam=bpy.context.object
    cam.data.lens=87 if panel else 72
    point(cam,(.04,0,-.035))
    scene.camera=cam
    dest.parent.mkdir(parents=True,exist_ok=True)
    scene.render.filepath=str(dest)
    bpy.ops.render.render(write_still=True)


if __name__=='__main__':
    source,image=(Path(v).resolve() for v in sys.argv[sys.argv.index('--')+1:])
    render(source,image)
