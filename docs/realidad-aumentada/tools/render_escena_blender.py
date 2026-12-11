"""Escena-diagrama 3D real (Blender) de la composicion AR de Acto 1.
Suelo y=0, Camera3D de Godot (1.35 m, FOV 55), SegQuad hijo de la camara
a la profundidad de trabajo, perro Chiribaya (modelo real .glb del proyecto)
de pie sobre el suelo y luz direccional que proyecta la sombra en el piso.
Renderiza dos vistas transparentes:
  - main.png : vista espacial oblicua (diagrama)
  - pov.png  : vista desde la Camera3D (composicion final, recuadro)
"""
import bpy, math, sys
from pathlib import Path
from mathutils import Vector, Matrix, Quaternion

# Uso:
#   blender -b --python render_escena_blender.py -- [perro.glb] [persona.png] [salida_main.png] [salida_pov.png]
# Por defecto: modelo del repo, /tmp/persona.png y salidas en /tmp.
_args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
_root = Path(__file__).resolve().parents[3] if "__file__" in globals() else Path.cwd()
DOG_GLB = _args[0] if len(_args) > 0 else str(_root / "godot/models/perro_chiribaya_rig.glb")
PERSON_TEX = _args[1] if len(_args) > 1 else "/tmp/persona.png"
OUT_MAIN = _args[2] if len(_args) > 2 else "/tmp/escena_main.png"
OUT_POV = _args[3] if len(_args) > 3 else "/tmp/escena_pov.png"

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
AIDS = []  # objetos de diagrama a ocultar en la vista POV

def mat(name, color, rough=0.9, metallic=0.0, emission=None, estr=0.0, alpha=1.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Alpha"].default_value = alpha
    if emission:
        b.inputs["Emission Color"].default_value = (*emission, 1)
        b.inputs["Emission Strength"].default_value = estr
    if alpha < 1.0:
        m.surface_render_method = 'BLENDED'
    return m

def tube(name, p1, p2, r, material, aid=False):
    p1, p2 = Vector(p1), Vector(p2)
    d = p2 - p1; L = d.length
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=L, location=(p1+p2)/2)
    o = bpy.context.active_object; o.name = name
    o.rotation_mode = 'QUATERNION'
    o.rotation_quaternion = Vector((0,0,1)).rotation_difference(d.normalized())
    o.data.materials.append(material)
    try: o.visible_shadow = False
    except Exception: pass
    if aid: AIDS.append(o)
    return o

def orient(obj, center, xaxis, yaxis, zaxis):
    m3 = Matrix((Vector(xaxis), Vector(yaxis), Vector(zaxis))).transposed()
    obj.rotation_mode = 'QUATERNION'
    obj.rotation_quaternion = m3.to_quaternion()
    obj.location = center

def bbox_of(objs):
    """Bounding box real de la malla ya deformada por la armature (depsgraph)."""
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    mins = Vector((1e9,1e9,1e9)); maxs = Vector((-1e9,-1e9,-1e9))
    for o in objs:
        if o.type != 'MESH':
            continue
        eo = o.evaluated_get(dg)
        me = eo.to_mesh()
        co = np.empty(len(me.vertices)*3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        verts = co.reshape(-1,3)
        m3 = np.array(eo.matrix_world.to_3x3()); t = np.array(eo.matrix_world.translation)
        world = verts @ m3.T + t
        mins = Vector(map(min, mins, world.min(axis=0)))
        maxs = Vector(map(max, maxs, world.max(axis=0)))
        eo.to_mesh_clear()
    return mins, maxs

# ---------- suelo (ShadowFloor) ----------
bpy.ops.mesh.primitive_plane_add(size=80, location=(0,0,0))
floor = bpy.context.active_object; floor.name = "ShadowFloor"
floor.data.materials.append(mat("suelo", (0.13,0.19,0.23), rough=1.0))

# ---------- perro real ----------
pre_existing = set(scene.objects)
bpy.ops.import_scene.gltf(filepath=DOG_GLB)
for o in list(scene.objects):
    if o.name.startswith("Icosphere"):
        bpy.data.objects.remove(o, do_unlink=True)
dog_objs = [o for o in scene.objects if o not in pre_existing and o.type in ('MESH','ARMATURE')]
bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0,0,0))
dog_root = bpy.context.active_object; dog_root.name = "PerroChiribaya"
for o in dog_objs:
    o.parent = dog_root
    o.matrix_parent_inverse = dog_root.matrix_world.inverted()
mins, maxs = bbox_of(dog_objs)
print("DOG raw bbox", tuple(round(v,2) for v in mins), tuple(round(v,2) for v in maxs))
s = 0.55 / (maxs.z - mins.z)
dog_root.scale = (s,s,s)
dog_root.rotation_euler = (0,0,math.radians(85))  # perfil: cabeza hacia +X
bpy.context.view_layer.update()

# ---------- ejes de la camara de Godot ----------
V = Vector((-1.7,-2.0,1.35))                       # Camera3D (altura real de act1.tscn)
axis_dir = (Vector((0.6,0.4,0.45)) - V).normalized()  # hacia la zona del perro
horiz = Vector((axis_dir.x, axis_dir.y, 0)).normalized()
lateral = Vector((horiz.y, -horiz.x, 0))           # hacia el lado visible
Zq = -axis_dir                                     # normal del SegQuad hacia la camara
Xq = lateral.copy()
Yq = Zq.cross(Xq).normalized()
Xq = Yq.cross(Zq).normalized()

# posicionar el perro: pies en el suelo, detras del SegQuad y desfasado lateral
# (en la vista POV la silueta le ocluye el centro y asoman cabeza y cola)
dog_ground = Vector((V.x, V.y, 0)) + horiz*2.3 + lateral*0.72
mins, maxs = bbox_of(dog_objs)
center = (mins+maxs)/2
dog_root.location += Vector((dog_ground.x-center.x, dog_ground.y-center.y, -mins.z))
bpy.context.view_layer.update()
mins, maxs = bbox_of(dog_objs)
print("DOG bbox min", tuple(round(v,2) for v in mins), "max", tuple(round(v,2) for v in maxs))

# ---------- SegQuad (Sprite3D hijo de la Camera3D) ----------
# Profundidad de trabajo del diagrama (en el sistema es variable, ver seg_quad.gd).
# El alto sigue la formula real: 2*profundidad*tan(FOV/2).
DEPTH_Q = 1.35
H_Q = 2*DEPTH_Q*math.tan(math.radians(27.5))
W_Q = H_Q * 16/9
Cq = V + axis_dir*DEPTH_Q
bpy.ops.mesh.primitive_plane_add(size=1, location=(0,0,0))
quad = bpy.context.active_object; quad.name = "SegQuad"
quad.scale = (W_Q, H_Q, 1)
orient(quad, Cq, Xq, Yq, Zq)
qm = bpy.data.materials.new("SegQuadTex"); qm.use_nodes = True
qb = qm.node_tree.nodes["Principled BSDF"]
tex = qm.node_tree.nodes.new("ShaderNodeTexImage")
tex.image = bpy.data.images.load(PERSON_TEX)
qm.node_tree.links.new(tex.outputs["Color"], qb.inputs["Base Color"])
qm.node_tree.links.new(tex.outputs["Alpha"], qb.inputs["Alpha"])
qm.node_tree.links.new(tex.outputs["Color"], qb.inputs["Emission Color"])
qb.inputs["Emission Strength"].default_value = 0.35
qb.inputs["Roughness"].default_value = 1.0
qm.surface_render_method = 'DITHERED'
quad.data.materials.append(qm)
try: quad.visible_shadow = False
except Exception: pass

corners_q = [Cq + Xq*sx*W_Q/2 + Yq*sy*H_Q/2 for sx,sy in ((-1,-1),(1,-1),(1,1),(-1,1))]

# ---------- camara fisica en V (diagramatica) ----------
cam_mat   = mat("camara", (0.16,0.18,0.20), rough=0.55, metallic=0.35)
dark_mat  = mat("camara_dark", (0.08,0.09,0.10), rough=0.6, metallic=0.2)
glass_mat = mat("lente", (0.05,0.25,0.32), rough=0.15, emission=(0.2,0.7,0.8), estr=0.8)
bpy.ops.mesh.primitive_cube_add(location=V)
body = bpy.context.active_object; body.name = "CamBody"; body.scale = (0.19,0.14,0.11)
orient(body, V-axis_dir*0.04, Xq, Yq, Zq); body.data.materials.append(cam_mat); AIDS.append(body)
bpy.ops.mesh.primitive_cylinder_add(radius=0.075, depth=0.17, location=V+axis_dir*0.13)
lens = bpy.context.active_object; lens.name = "CamLens"
lens.rotation_mode='QUATERNION'; lens.rotation_quaternion = Vector((0,0,1)).rotation_difference(axis_dir)
lens.data.materials.append(dark_mat); AIDS.append(lens)
bpy.ops.mesh.primitive_circle_add(radius=0.058, location=V+axis_dir*0.22)
glass = bpy.context.active_object; glass.name = "CamGlass"
glass.rotation_mode='QUATERNION'; glass.rotation_quaternion = Vector((0,0,1)).rotation_difference(axis_dir)
glass.data.materials.append(glass_mat); AIDS.append(glass)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.022, location=V+Yq*0.13+axis_dir*0.05)
dot = bpy.context.active_object; dot.name="CamLED"
dot.data.materials.append(mat("led",(0.8,0.1,0.05),emission=(1,0.15,0.05),estr=3)); AIDS.append(dot)
for o in (body, lens, glass, dot):
    try: o.visible_shadow = False
    except Exception: pass
bev = body.modifiers.new("bev", 'BEVEL'); bev.width = 0.02; bev.segments = 2
# tripode
tripod_top = Vector((V.x, V.y, 0.35))
tube("TripodePole", Vector((V.x,V.y,0.05)), V+Vector((0,0,-0.13)), 0.025, dark_mat, aid=True)
for i,a in enumerate((200, 320, 80)):
    foot = Vector((V.x+0.5*math.cos(math.radians(a)), V.y+0.5*math.sin(math.radians(a)), 0.02))
    tube(f"TripodeLeg{i}", tripod_top, foot, 0.018, dark_mat, aid=True)

# ---------- frustum y bordes ----------
line_mat = mat("frustum", (0.55,0.72,0.78), rough=0.6, emission=(0.45,0.65,0.7), estr=1.1)
teal_mat = mat("segquad_edge", (0.1,0.85,0.65), rough=0.5, emission=(0.1,0.9,0.65), estr=1.6)
faint_mat = mat("frustum_far", (0.4,0.6,0.65), emission=(0.3,0.55,0.6), estr=0.7, alpha=0.4)
lens_tip = V + axis_dir*0.22
for i,c in enumerate(corners_q):
    tube(f"Frustum{i}", lens_tip, c, 0.006, line_mat, aid=True)
for i in range(4):
    tube(f"SegEdge{i}", corners_q[i], corners_q[(i+1)%4], 0.011, teal_mat, aid=True)

# ---------- luz y mundo ----------
bpy.ops.object.light_add(type='SUN', location=(3,-1,6))
sun = bpy.context.active_object; sun.name="DirectionalLight3D"
sun.data.energy = 3.5; sun.data.color = (1.0,0.95,0.88)
sun.rotation_euler = (dog_ground + Vector((0,0,0.3)) - sun.location).to_track_quat('-Z','Y').to_euler()
world = bpy.data.worlds.new("W"); scene.world = world; world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs[0].default_value = (0.10,0.16,0.22,1); bg.inputs[1].default_value = 0.55

def look_at(cam, target):
    cam.rotation_mode='QUATERNION'
    cam.rotation_quaternion = (Vector(target)-cam.location).to_track_quat('-Z','Y')

# ---------- camara principal del diagrama ----------
bpy.ops.object.camera_add(location=(1.0,-5.4,2.95))
cam_main = bpy.context.active_object; cam_main.name="DiagramCam"
look_at(cam_main, (-0.45,-0.45,0.5))
cam_main.data.lens = 38
scene.camera = cam_main
scene.render.engine = 'BLENDER_EEVEE'
scene.render.resolution_x = 1600; scene.render.resolution_y = 1000
scene.render.resolution_percentage = 100
scene.render.film_transparent = True
scene.render.filepath = OUT_MAIN
bpy.ops.render.render(write_still=True)
print("RENDER MAIN OK")

# ---------- POV desde la Camera3D de Godot ----------
for o in AIDS: o.hide_render = True
bpy.ops.object.camera_add(location=V)
cam_pov = bpy.context.active_object; cam_pov.name="GodotPOV"
cam_pov.rotation_mode='QUATERNION'
cam_pov.rotation_quaternion = axis_dir.to_track_quat('-Z','Y')
cam_pov.data.sensor_fit = 'VERTICAL'; cam_pov.data.sensor_height = 24
cam_pov.data.lens = 24/(2*math.tan(math.radians(27.5)))  # FOV vertical 55
scene.camera = cam_pov
scene.render.resolution_x = 960; scene.render.resolution_y = 540
scene.render.filepath = OUT_POV
bpy.ops.render.render(write_still=True)
print("RENDER POV OK")
print("V", tuple(V), "Cq", tuple(round(v,2) for v in Cq), "dog_ground", tuple(round(v,2) for v in dog_ground))
