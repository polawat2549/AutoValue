"""Run inside Blender 4.x+: blender --background --python convert_mesh.py -- mesh.obj car.glb"""

import sys
from pathlib import Path

import bpy

source, target = sys.argv[sys.argv.index("--") + 1 :]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=str(Path(source).resolve()))
if not any(obj.type == "MESH" for obj in bpy.context.scene.objects):
    raise RuntimeError("Imported scene contains no mesh")
bpy.ops.export_scene.gltf(filepath=str(Path(target).resolve()), export_format="GLB")
