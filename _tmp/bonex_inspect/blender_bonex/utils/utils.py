from .logger import logger
import bpy
import mathutils
import math
from . import const
import os
import bmesh
import time
from collections import deque
import random
import colorsys
import numpy as np
import json
from ..panel import g
import dataclasses
import datetime
import hashlib
import subprocess
import functools
import traceback


def safe_execute(func, *args, **kwargs):
    try:
        func(*args, **kwargs)
    except Exception as e:
        logger.exception(f"An exception occurred in {func.__name__}: {e}")


def ShowMessageBox(message="", title="Message", icon="INFO"):
    def draw(self, context):
        self.layout.label(text=message)

    bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)


def get_settings():
    return bpy.context.scene.bonex_settings


def remove_scale_from_matrix(matrix):
    location, rotation, scale = matrix.decompose()

    translation_matrix = mathutils.Matrix.Translation(location)

    rotation_matrix = rotation.to_matrix().to_4x4()

    no_scale_matrix = translation_matrix @ rotation_matrix

    return no_scale_matrix


def get_pose_matrix(pose_bone, is_scale=False, is_empty_obj=False):
    armature_obj = pose_bone.id_data
    bone_length = pose_bone.length

    matrix_world = armature_obj.matrix_world

    (
        location,
        rotation,
        scale,
    ) = pose_bone.matrix.decompose()

    translation_matrix = mathutils.Matrix.Translation(location)
    rotation_matrix = rotation.to_matrix().to_4x4()

    # 组合世界矩阵和骨骼的位置、旋转变换
    pose_matrix = matrix_world @ translation_matrix @ rotation_matrix

    # 给空物体变换到骨骼上的情况，不需要这个变换
    if not is_empty_obj:
        init_rotation_matrix = mathutils.Matrix(
            [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
        ).to_4x4()
        pose_matrix = pose_matrix @ init_rotation_matrix

    # 平移骨骼长度的一半，是在最初的全局坐标系下进行偏移，所以右乘
    if is_scale:
        center_translation = mathutils.Matrix.Translation((0, 0, +0.5 * bone_length))
        pose_matrix = pose_matrix @ center_translation

    return pose_matrix


def driver_get_pose_matrix(pose_bone):
    driver_obj = get_driver_obj(pose_bone)
    if not driver_obj:
        # 如果驱动器对象不存在，则暂时取用骨骼的，并且尝试创建驱动器对象
        create_driver(pose_bone)

        return get_pose_matrix(
            pose_bone,
            is_scale=True,
        )

    else:
        pose_matrix = driver_obj.matrix_world

        bone_length = pose_bone.length
        init_rotation_matrix = mathutils.Matrix(
            [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
        ).to_4x4()
        pose_matrix = pose_matrix @ init_rotation_matrix

        # 平移骨骼长度的一半，是在最初的全局坐标系下进行偏移，所以右乘
        center_translation = mathutils.Matrix.Translation((0, 0, +0.5 * bone_length))
        pose_matrix = pose_matrix @ center_translation

        return pose_matrix


def get_pose_bone_tail(pose_bone):
    armature_obj = pose_bone.id_data
    return armature_obj.matrix_world @ pose_bone.tail


def get_pose_bone_head(pose_bone):
    armature_obj = pose_bone.id_data
    return armature_obj.matrix_world @ pose_bone.head


def get_pose_bone_center(pose_bone):
    armature_obj = pose_bone.id_data
    return armature_obj.matrix_world @ pose_bone.center


# 只用于输出给physx，绘图不用，因为绘图有pose_matrix做变换，paste形状也要，因为是直接处理，没有matrix_world
def get_pose_bone_length(pose_bone):
    return (get_pose_bone_head(pose_bone) - get_pose_bone_tail(pose_bone)).length


# def get_pose_bone_rotation(pose_bone):
#     armature_obj = pose_bone.id_data
#     initial_rotation = mathutils.Matrix(
#         [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
#     ).to_quaternion()
#     if pose_bone.parent and pose_bone.bone.use_inherit_rotation:
#         rotation_quaternion = (
#             armature_obj.matrix_world.to_quaternion()
#             @ pose_bone.bone.matrix.to_quaternion()
#             @ pose_bone.parent.matrix.to_quaternion()
#             @ pose_bone.rotation_quaternion
#             @ initial_rotation
#         )
#     else:
#         rotation_quaternion = (
#             armature_obj.matrix_world.to_quaternion()
#             @ pose_bone.bone.matrix_local.to_quaternion()
#             @ pose_bone.rotation_quaternion
#             @ initial_rotation
#         )
#     return rotation_quaternion


def calc_angular_velocity(quat1, quat2, time_delta):
    quat1.normalize()
    quat2.normalize()

    # 计算四元数的差异作为相对旋转
    delta_quat = quat2 @ quat1.inverted()

    # 转换为轴-角表示
    angle = 2 * math.acos(delta_quat.w)
    if abs(angle) < 0.0001:
        # 避免除以0的情况
        axis = mathutils.Vector((0, 0, 1))
    else:
        axis = mathutils.Vector((delta_quat.x, delta_quat.y, delta_quat.z)).normalized()

    # 如果角度大于π，采用最短路径
    if angle > math.pi:
        angle -= 2 * math.pi

    # 角速度的大小（弧度/秒）
    angle_velocity_magnitude = angle / time_delta

    # 构建角速度向量
    angle_velocity_vector = axis * angle_velocity_magnitude

    return angle_velocity_vector


# rest位置的全局坐标
def get_bone_head_from_pose_bone(pose_bone):
    # bone.id_data是armature对象不是obj
    bone = pose_bone.bone
    armature_obj = pose_bone.id_data
    return armature_obj.matrix_world @ bone.head_local


def set_pose_bone_head_location(pose_bone, coord):
    # 直接设置位置不好搞，先把pose_bone的局部变换矩阵转成全局坐标，然后改变全局矩阵的平移部分，然后变换回局部
    armature_obj = pose_bone.id_data
    target_location_global = coord
    pb = pose_bone
    mw = armature_obj.convert_space(
        pose_bone=pb, matrix=pb.matrix, from_space="POSE", to_space="WORLD"
    )
    mw.translation = target_location_global
    pb.matrix = armature_obj.convert_space(
        pose_bone=pb, matrix=mw, from_space="WORLD", to_space="POSE"
    )


def calculate_pose_bone_location_from_global(pose_bone, global_target_location):
    armature_obj = pose_bone.id_data
    armature_space_target = armature_obj.matrix_world.inverted() @ mathutils.Vector(
        global_target_location
    )
    current_head_armature_space = armature_obj.matrix_world.inverted() @ (
        armature_obj.matrix_world @ pose_bone.head
    )
    location_offset = armature_space_target - current_head_armature_space
    new_local_location = pose_bone.location + location_offset
    return new_local_location


def get_tobe_simulate_rigibody_pose_bones(is_only_dynamic=False):
    settings = get_settings()

    is_selected_bone_only = settings.is_selected_bone_only
    all_tobe_simulate_rigibody_pose_bones = get_rigibody_pose_bones(
        is_selected_only=is_selected_bone_only
    )

    if is_only_dynamic:
        return [
            pose_bone
            for pose_bone in all_tobe_simulate_rigibody_pose_bones
            if pose_bone[const.rigidbody_data_name]["type"] == "dynamic"
        ]
    else:
        return all_tobe_simulate_rigibody_pose_bones


def get_rigibody_pose_bones(is_selected_only=False):
    def is_valid_bone(pose_bone):
        return pose_bone.get(const.bonex_enable_name)

    if is_selected_only:
        # 从选中的骨骼中筛选
        if not bpy.context.selected_pose_bones:
            return []

        return [
            pose_bone
            for pose_bone in bpy.context.selected_pose_bones
            if is_valid_bone(pose_bone)
        ]
    else:
        # 从场景中所有Armature的骨骼中筛选
        return [
            pose_bone
            for armature_obj in bpy.context.view_layer.objects
            if armature_obj.type == "ARMATURE"
            for pose_bone in armature_obj.pose.bones
            if is_valid_bone(pose_bone)
        ]


def get_selected_rigibody_pose_bones():
    if not bpy.context.selected_pose_bones:
        return []

    return [
        pose_bone
        for pose_bone in bpy.context.selected_pose_bones
        if pose_bone.get(const.bonex_enable_name)
    ]


def hsv_to_rgb(h, s, v, a=None):
    if s == 0.0:
        rgb = v, v, v
    else:
        i = int(h * 6.0)
        f = h * 6.0 - i
        p = v * (1.0 - s)
        q = v * (1.0 - s * f)
        t = v * (1.0 - s * (1.0 - f))
        i %= 6
        if i == 0:
            rgb = v, t, p
        if i == 1:
            rgb = q, v, p
        if i == 2:
            rgb = p, v, t
        if i == 3:
            rgb = p, q, v
        if i == 4:
            rgb = t, p, v
        if i == 5:
            rgb = v, p, q

    return rgb if a is None else (*rgb, a)


def stable_random_from_obj(obj):
    obj_id = id(obj)
    random.seed(obj_id)
    stable_random_value = random.random()
    return stable_random_value


def stable_random_from_string(s):
    random.seed(s)
    stable_random_value = random.random()
    return stable_random_value


def increase_rgba_brightness(rgba, increment):
    r, g, b, a = rgba
    r = min(r + increment, 1)
    g = min(g + increment, 1)
    b = min(b + increment, 1)

    return [r, g, b, a]


def is_valid_start():
    current_mode = get_context_obj_mode()
    if current_mode not in ["POSE", "EDIT", "OBJECT"]:
        return False

    if current_mode == "POSE":
        return True

    elif current_mode == "OBJECT":
        return True

    elif current_mode == "EDIT":
        if bpy.context.object.name == const.editing_obj_name:
            return True
        else:
            return False

    return False


# def get_base_rigidbody_data_from_panel_setting():
#     settings = get_settings()

#     rigidbody_data = {}
#     rigidbody_data["type"] = settings.rigidbody_setting_type
#     rigidbody_data["mass"] = settings.rigidbody_setting_mass
#     rigidbody_data["static_friction_coefficient"] = (
#         settings.rigidbody_setting_static_friction_coefficient
#     )
#     rigidbody_data["dynamic_friction_coefficient"] = (
#         settings.rigidbody_setting_dynamic_friction_coefficient
#     )
#     rigidbody_data["bounce_coefficient"] = settings.rigidbody_setting_bounce_coefficient

#     rigidbody_data["group_layers"] = settings.rigidbody_setting_group_layers
#     rigidbody_data["collision_group_layers"] = (
#         settings.rigidbody_setting_collision_group_layers
#     )

#     return rigidbody_data


# def get_default_base_rigidbody_data():
#     rigidbody_data = {}
#     rigidbody_data["type"] = const.default_rigidbody_type
#     rigidbody_data["mass"] = const.default_rigidbody_mass
#     rigidbody_data["static_friction_coefficient"] = (
#         const.default_rigidbody_static_friction_coefficient
#     )
#     rigidbody_data["dynamic_friction_coefficient"] = (
#         const.default_rigidbody_dynamic_friction_coefficient
#     )
#     rigidbody_data["bounce_coefficient"] = const.default_rigidbody_bounce_coefficient

#     rigidbody_data["group_layers"] = const.default_rigidbody_group_layers
#     rigidbody_data["collision_group_layers"] = (
#         const.default_rigidbody_collision_group_layers
#     )
#     return rigidbody_data


# def update_rigidbody_panel_setting_from_rigidbody_data(rigidbody_data):
#     # 调用需要在特定上下文，如draw就不行
#     settings = get_settings()

#     settings.rigidbody_setting_type = rigidbody_data.get(
#         "type",
#         const.default_rigidbody_type,
#     )
#     settings.rigidbody_setting_mass = rigidbody_data.get(
#         "mass",
#         const.default_rigidbody_mass,
#     )
#     settings.rigidbody_setting_static_friction_coefficient = rigidbody_data.get(
#         "static_friction_coefficient",
#         const.default_rigidbody_static_friction_coefficient,
#     )
#     settings.rigidbody_setting_dynamic_friction_coefficient = rigidbody_data.get(
#         "dynamic_friction_coefficient",
#         const.default_rigidbody_dynamic_friction_coefficient,
#     )
#     settings.rigidbody_setting_bounce_coefficient = rigidbody_data.get(
#         "bounce_coefficient",
#         const.default_rigidbody_bounce_coefficient,
#     )

#     settings.rigidbody_setting_group_layers = rigidbody_data.get(
#         "group_layers", const.default_rigidbody_group_layers
#     )
#     settings.rigidbody_setting_collision_group_layers = rigidbody_data.get(
#         "collision_group_layers",
#         const.default_rigidbody_collision_group_layers,
#     )


def update_rigidbody_panel_setting_from_pose_bone_data(rigidbody_data):
    g.is_rigidbody_setting_changing_by_script = True

    settings = get_settings()
    # 遍历 DefaultRigidbodyData 实例的所有字段
    for field in dataclasses.fields(const.default_rigidbody_setting.__class__):
        # 获取字段名称和值
        field_name = field.name
        default_field_value = getattr(const.default_rigidbody_setting, field_name)
        field_breif_name = str(field.metadata)

        setattr(
            settings,
            field_name,
            rigidbody_data.get(field_breif_name, default_field_value),
        )

    for field in dataclasses.fields(const.default_joint_setting.__class__):
        # 获取字段名称和值
        field_name = field.name
        default_field_value = getattr(const.default_joint_setting, field_name)
        field_breif_name = str(field.metadata)

        setattr(
            settings,
            field_name,
            rigidbody_data.get(field_breif_name, default_field_value),
        )

    g.is_rigidbody_setting_changing_by_script = False


# 用于获取panel的setting，在点击apply的时候使用
def get_base_rigidbody_data_from_panel_setting():
    settings = get_settings()
    rigidbody_data = {}

    for field in dataclasses.fields(const.default_rigidbody_setting.__class__):
        field_breif_name = str(field.metadata)
        setting_value = getattr(settings, field.name)
        rigidbody_data[field_breif_name] = setting_value

    for field in dataclasses.fields(const.default_joint_setting.__class__):
        field_breif_name = str(field.metadata)
        setting_value = getattr(settings, field.name)
        rigidbody_data[field_breif_name] = setting_value

    return rigidbody_data


# 用于获取默认值，创建rigidbody时更新字典
def get_default_base_rigidbody_data():
    rigidbody_data = {}

    for field in dataclasses.fields(const.default_rigidbody_setting.__class__):
        field_breif_name = str(field.metadata)
        default_value = getattr(const.default_rigidbody_setting, field.name)

        rigidbody_data[field_breif_name] = default_value

    for field in dataclasses.fields(const.default_joint_setting.__class__):
        field_breif_name = str(field.metadata)
        default_value = getattr(const.default_joint_setting, field.name)
        rigidbody_data[field_breif_name] = default_value

    return rigidbody_data


def get_pose_bone_rigidbody_identity(pose_bone):
    armature_obj = pose_bone.id_data
    return f"{armature_obj.name}{const.identity_delimiter}{pose_bone.name}"


def get_pose_bone_global_rotation(pose_bone):
    armature_obj = pose_bone.id_data
    return (
        armature_obj.matrix_world.to_quaternion()
        @ pose_bone.matrix.to_quaternion()
        @ mathutils.Matrix([[1, 0, 0], [0, 0, 1], [0, -1, 0]]).to_4x4().to_quaternion()
    )


def get_context_obj_mode():
    if not bpy.context.object:
        return None
    return bpy.context.object.mode


def get_bone_depth(pose_bone):
    depth = 0
    while pose_bone.parent:
        depth += 1
        pose_bone = pose_bone.parent
    return depth


def get_start_frame(is_playback):
    scene_frame_start = bpy.context.scene.frame_start

    if is_playback:
        # 当前所处帧数和场景开始帧数
        return max(bpy.context.scene.frame_current, scene_frame_start)

    settings = get_settings()
    if settings.is_bake_range:
        return settings.bake_start

    return scene_frame_start


def get_end_frame(is_playback):
    scene_frame_end = bpy.context.scene.frame_end
    if is_playback:
        return scene_frame_end

    settings = get_settings()
    if settings.is_bake_range:
        return settings.bake_end

    return scene_frame_end


def goto_frame(frame):
    bpy.context.scene.frame_set(frame)
    # bpy.context.view_layer.update()


def batch_physx_rigidbody_data_by_depth(rigidbody_bone_data):
    # 辅助函数：获取骨骼的父级深度
    def get_bone_depth(armature, bone_name):
        depth = 0
        bone = armature.pose.bones[bone_name]
        while bone.parent:
            depth += 1
            bone = bone.parent
        return depth

    # 字典，用于存储按深度分组的骨骼字典
    depth_groups = {}

    if rigidbody_bone_data is None:
        return {}

    # 遍历输入字典，计算每个骨骼的深度并进行分组
    for rigidbody_identity, rigidbody_data in rigidbody_bone_data.items():
        armature_name, bone_name = rigidbody_identity.split(const.identity_delimiter)
        armature_obj = bpy.context.view_layer.objects.get(armature_name)

        # 验证骨架对象存在
        if not armature_obj:
            continue
        pose_bone = armature_obj.pose.bones.get(bone_name)
        if not pose_bone:
            continue

        depth = get_bone_depth(armature_obj, bone_name)

        # 将具有相同深度的骨骼添加到同一批次的字典中
        if depth not in depth_groups:
            depth_groups[depth] = {}
        depth_groups[depth][rigidbody_identity] = rigidbody_data

    # 将字典按深度排序并转换为列表
    sorted_batches = [depth_groups[depth] for depth in sorted(depth_groups)]
    return sorted_batches


def log(content, is_info_bar=False):
    settings = get_settings()
    N = 50
    current_time = datetime.datetime.now().strftime("%H:%M:%S")

    excess_entries = len(settings.log_rows) - N
    if excess_entries > 0:
        for _ in range(excess_entries):
            settings.log_rows.remove(0)

    log_entry = settings.log_rows.add()
    log_entry.name = f"[{current_time}] {content}"
    log_entry.create_time = current_time

    # if is_info_bar:
    #     g.tobe_report_msg = content

    if bpy.context.area:
        bpy.context.area.tag_redraw()


# def clear_log():
#     settings = get_settings()
#     entries_to_remove = len(settings.log_rows)
#     for _ in range(entries_to_remove):
#         settings.log_rows.remove(0)

#     if bpy.context.area:
#         bpy.context.area.tag_redraw()


def clear_editing_obj():
    objs = bpy.data.objects
    if const.editing_obj_name not in objs:
        return
    obj = objs[const.editing_obj_name]
    bpy.data.objects.remove(obj, do_unlink=True)

    # 也顺便清理mesh对象
    if const.editing_obj_name in bpy.data.meshes:
        mesh = bpy.data.meshes[const.editing_obj_name]
        bpy.data.meshes.remove(mesh)


def create_editing_obj(vert_coords, face_idxs):
    mesh = bpy.data.meshes.new(name=const.editing_obj_name)
    obj = bpy.data.objects.new(const.editing_obj_name, mesh)

    scene = bpy.context.scene
    scene.collection.objects.link(obj)

    bm = bmesh.new()

    verts = [bm.verts.new(mathutils.Vector(vert_coord)) for vert_coord in vert_coords]
    faces = []
    for face_idx in face_idxs:
        if len(face_idx) == 3:
            face = bm.faces.new(
                (verts[face_idx[0]], verts[face_idx[1]], verts[face_idx[2]])
            )
        elif len(face_idx) == 4:
            face = bm.faces.new(
                (
                    verts[face_idx[0]],
                    verts[face_idx[1]],
                    verts[face_idx[2]],
                    verts[face_idx[3]],
                )
            )
        faces.append(face)

    bm.to_mesh(mesh)
    bm.free()


def set_pose_bone_rotation_mode(pose_bone):
    if pose_bone.rotation_mode != "QUATERNION":
        pose_bone.rotation_mode = "QUATERNION"


# 该函数默认只有一个mesh obj绑定了armature对象，如果有多个mesh obj，则会漏掉
def get_mesh_objs_from_armature_obj(armature_obj):
    objs = []
    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue

        for mod in obj.modifiers:
            if mod.type == "ARMATURE" and mod.object == armature_obj:
                objs.append(obj)

    return objs


def create_shape_data_from_vert_coords(vert_coords):
    # 获取凸包
    # 创建 bmesh 对象
    bm = bmesh.new()
    try:
        # 将 vert_coords 添加到 bmesh 中
        for co in vert_coords:
            bm.verts.new(co)  # 添加顶点
        # 确保 bmesh 更新
        bm.verts.ensure_lookup_table()
        # 计算凸包
        hull = bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=True) # 原始顶点会作为unused保留，应该从返回值取数据

        # 提取凸包的顶点坐标作为列表
        convex_vert_coords = [v.co[:] for v in hull["geom"] if isinstance(v, bmesh.types.BMVert)]
        # 创建凸包顶点到局部索引的映射
        convex_vert_index_map = {v: i for i, v in enumerate(v for v in hull["geom"] if isinstance(v, bmesh.types.BMVert))}
        # 提取边的顶点索引（基于 convex_vert_coords 的索引）
        edge_indices = []
        for e in hull["geom"]:
            if isinstance(e, bmesh.types.BMEdge):
                edge_indices.append((convex_vert_index_map[e.verts[0]], convex_vert_index_map[e.verts[1]]))
        # 提取面的顶点索引（基于 convex_vert_coords 的索引）
        face_indices = []
        for f in hull["geom"]:
            if isinstance(f, bmesh.types.BMFace):
                face_indices.append([convex_vert_index_map[v] for v in f.verts])

        shape_data = {
            "type": "mesh",
            "vert_coords": convex_vert_coords,
            "edge_idxs": edge_indices,
            "face_idxs": face_indices
        }
        return shape_data
    
    finally:
        bm.free()

def get_shape_data_from_active_obj(obj):
    if obj is None or obj.type != "MESH":
        raise Exception("Object is not mesh")

    if obj.mode != "EDIT":
        raise Exception("Object is not in edit mode")

    # 直接从编辑模式下的网格获取数据
    bm = bmesh.from_edit_mesh(obj.data)

    vert_coords = [v.co[:] for v in bm.verts]

    # 获取凸包
    shape_data = create_shape_data_from_vert_coords(vert_coords)

    return shape_data

    # # 创建一个新的bmesh来操作，不直接影响原始bm
    # bm_copy = bm.copy()

    # # 仅将ngon转换为三角形
    # ngons = [face for face in bm_copy.faces if len(face.verts) > 4]
    # if ngons:
    #     bmesh.ops.triangulate(bm_copy, faces=ngons)

    # envelope_data = {}
    # envelope_data["type"] = "mesh"
    # envelope_data["vert_coords"] = [(vert.co)[:] for vert in bm_copy.verts]
    # envelope_data["edge_idxs"] = [
    #     (edge.verts[0].index, edge.verts[1].index) for edge in bm_copy.edges
    # ]
    # envelope_data["face_idxs"] = [
    #     [vert.index for vert in face.verts] for face in bm_copy.faces
    # ]

    # # 释放复制的bm
    # bm_copy.free()

    # return envelope_data


# 本例中只能返回字符串
def get_metadata_for_field(dataclass_type, field_name):
    for field in dataclasses.fields(dataclass_type):
        if field.name == field_name:
            return str(field.metadata)

    raise Exception(f"can not found metadata from {field_name}")


def paste_shape_data_from_pose_bone(from_pose_bone, to_pose_bone):
    # 除了mesh之外，其他保存的都是相对值
    shape_type = from_pose_bone[const.rigidbody_data_name]["shape"]["type"]
    if shape_type == "mesh":
        to_pose_bone[const.rigidbody_data_name]["shape"] = from_pose_bone[
            const.rigidbody_data_name
        ]["shape"]
        return

    shape_data = from_pose_bone[const.rigidbody_data_name]["shape"].to_dict()
    ratio = get_pose_bone_length(from_pose_bone) / get_pose_bone_length(to_pose_bone)
    if shape_type == "box":
        shape_data["length"] *= ratio
        shape_data["width"] *= ratio
        shape_data["depth"] *= ratio

        to_pose_bone[const.rigidbody_data_name]["shape"] = shape_data
        return

    elif shape_type == "capsule":
        shape_data["radius"] *= ratio
        shape_data["length"] *= ratio

        to_pose_bone[const.rigidbody_data_name]["shape"] = shape_data
        return

    else:
        raise Exception(f"unkown shape type {shape_type}")


def batch_bones_by_parent_depth(pose_bones):
    def get_bone_depth(pose_bone):

        depth = 0
        while pose_bone.parent:
            depth += 1
            pose_bone = pose_bone.parent
        return depth

    depth_dict = {}
    for bone in pose_bones:
        depth = get_bone_depth(bone)
        if depth not in depth_dict:
            depth_dict[depth] = [bone]
        else:
            depth_dict[depth].append(bone)

    batches = [depth_dict[depth] for depth in sorted(depth_dict)]

    return batches


def get_driver_name(pose_bone):
    armature_obj = pose_bone.id_data
    md5_str = generate_md5_id(
        f"bonex_driver_{armature_obj.name}{const.identity_delimiter}{pose_bone.name}"
    )
    return "bonex_driver_" + md5_str


def get_driver_obj(pose_bone):
    driver_name = get_driver_name(pose_bone)
    return bpy.context.view_layer.objects.get(driver_name)


def generate_md5_id(input_string):
    hasher = hashlib.md5()
    hasher.update(input_string.encode("utf-8"))
    return hasher.hexdigest()


def create_collection(collection_name):
    if collection_name in bpy.data.collections:
        collection = bpy.data.collections[collection_name]
    else:
        collection = bpy.data.collections.new(collection_name)
        bpy.context.scene.collection.children.link(collection)
    return collection


def get_or_create_driver_collection():
    main_collection = get_or_create_main_collection()
    driver_collection_name = const.driver_collection_name
    driver_collection = bpy.data.collections.get(driver_collection_name)
    if not driver_collection:
        driver_collection = bpy.data.collections.new(driver_collection_name)
        main_collection.children.link(driver_collection)
    return driver_collection


def get_or_create_main_collection():
    main_collection_name = const.main_collection_name
    main_collection = create_collection(main_collection_name)
    return main_collection


def group_pose_bones(pose_bones):
    def visit_pose_bone(pose_bone, visited, chain):
        # 递归访问骨骼，构建链，并标记为已访问
        if pose_bone in visited:
            return
        visited.add(pose_bone)

        # 这个pose_bones上一个函数输入的变量
        if pose_bone in pose_bones:
            chain.append(pose_bone)

        for child in pose_bone.children:
            visit_pose_bone(child, visited, chain)

    visited = set()  # 已访问骨骼记录
    groups = []  # 分组结果

    for pose_bone in pose_bones:
        if pose_bone not in visited:
            chain = []
            visit_pose_bone(pose_bone, visited, chain)
            if chain:
                groups.append(chain)

    return groups


def find_closest_pairs(pose_bones_groups, exclude_farthest=False):
    def calc_pose_bones_center(bones):
        coords = [get_pose_bone_center(bone) for bone in bones]
        centroid = sum(coords, mathutils.Vector()) / len(coords)
        return centroid

    centroids = [calc_pose_bones_center(group) for group in pose_bones_groups]
    distances = []
    # 计算每个中心点与其他所有中心点的距离，每个元素是(idx,distance)，元素的索引代表某个链的索引，元素内部是个元组，元组第一个是idx代表某个链对idx对应的某个链，第二个代表距离，因此索引没有乱
    for index, center in enumerate(centroids):
        distances.append(
            [
                (i, (center - centroids[i]).length)
                for i in range(len(centroids))
                if i != index
            ]
        )

    # 获取最近的两个group构成unique_pairs，获取前进行sort，防止重复
    closest_pairs = []
    for idx, dist_list in enumerate(distances):
        sorted_dists = sorted(dist_list, key=lambda x: x[1])
        closest_pairs.append((idx, sorted_dists[0][0]))
        closest_pairs.append((idx, sorted_dists[1][0]))
    # 上面循环取的closest_pairs还是有重复的配对，要另外自己去重
    unique_pairs = set(tuple(sorted((a, b))) for a, b in closest_pairs)

    if exclude_farthest:
        # 获取connection_dict，key代表某group，value是列表，列表的每一个元素第一个值是配对的group，第二个值是配对的距离
        connection_dict = {}
        for a, b in unique_pairs:
            if a not in connection_dict:
                connection_dict[a] = []
            if b not in connection_dict:
                connection_dict[b] = []
            connection_dict[a].append((b, (centroids[a] - centroids[b]).length))
            connection_dict[b].append((a, (centroids[b] - centroids[a]).length))
        max_connections = max(len(conns) for conns in connection_dict.values())

        # 一下逻辑删除不应该出现的连接
        # 1.最大连接数是2，意味着头尾相连了，直接删除最长的pair即可
        # 2.最大连接数大于2，意味着是正常的披风形状，从pair中删除直至大于2的节点只剩2，操作对象都是unique_pairs
        if max_connections == 2:
            # 找到最长的连接并删除
            all_distances = [
                (a, b, (centroids[a] - centroids[b]).length) for a, b in unique_pairs
            ]
            longest_pair = max(all_distances, key=lambda x: x[2])
            unique_pairs.remove((longest_pair[0], longest_pair[1]))
        elif max_connections > 2:
            # 删除具有三个连接的节点中最长的连接，为什么要套一个list，因为要对dict自身进行修改
            for node1, connections in list(connection_dict.items()):
                if len(connections) > 2:
                    connections_sorted = sorted(
                        connections, key=lambda x: x[1], reverse=True
                    )
                    # 留2个最近的，其他的都删了
                    for node2, distance in connections_sorted[:-2]:
                        # 删除方法是，先排序后删除，因为unique_pairs建立的时候也是这样建立的
                        pair = tuple(sorted((node1, node2)))
                        unique_pairs.discard(
                            pair
                        )  # 使用discard代替remove，避免KeyError异常

    group_pairs = [
        [pose_bones_groups[a], pose_bones_groups[b]] for a, b in unique_pairs
    ]

    return group_pairs


def create_physx_process(
    is_bake=False,
):
    settings = get_settings()
    command = [const.physx_executable]
    if is_bake:
        command.append("--bake")
    if settings.is_debug_mode:
        command.append("--debug")
    if settings.is_gpu:
        command.append("--gpu")
        # 校验文件
        physx_dir = os.path.dirname(const.physx_executable)
        dll1_name = "PhysXGpu_64.dll"
        dll2_name = "PhysXDevice64.dll"
        dll1_path = os.path.join(physx_dir, dll1_name)
        dll2_path = os.path.join(physx_dir, dll2_name)

        if not os.path.exists(dll1_path) or not os.path.exists(dll2_path):
            msg1 = f"file missing in: {physx_dir}"
            log(msg1)
            if not os.path.exists(dll1_path):
                msg2 = f"file missing: {dll1_name}"
                log(msg2)
            if not os.path.exists(dll2_path):
                msg3 = f"file missing: {dll2_name}"
                log(msg3)

    # 线程数
    command.append(f"-threads_num")
    command.append(f"{settings.threads_num}")

    return subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def get_armature_soft_connections(armature_obj):
    """获取armature对象的soft_connections数据"""
    if not armature_obj.get(const.rigidbody_data_name):
        armature_obj[const.rigidbody_data_name] = {}

    armature_data = armature_obj[const.rigidbody_data_name]
    if const.soft_connections_key not in armature_data:
        armature_data[const.soft_connections_key] = []

    return armature_data[const.soft_connections_key]


def set_armature_soft_connections(armature_obj, soft_connections):
    """设置armature对象的soft_connections数据"""
    if not armature_obj.get(const.rigidbody_data_name):
        armature_obj[const.rigidbody_data_name] = {}

    armature_obj[const.rigidbody_data_name][const.soft_connections_key] = soft_connections


def add_soft_connection(armature_obj, pose_bone0, pose_bone1, stiffness, damping):
    name = f"{armature_obj.name}{const.identity_delimiter}{pose_bone0.name}{const.identity_delimiter}{pose_bone1.name}"

    # 获取当前的soft_connections列表
    soft_connections = get_armature_soft_connections(armature_obj)

    # 转换为普通Python列表以避免Blender属性列表的限制
    soft_connections_list = list(soft_connections)

    # 查找并删除已存在的同名软连接
    soft_connections_list = [conn for conn in soft_connections_list if conn.get("name") != name]

    # 添加新的软连接
    new_connection = {
        "name": name,
        "bone0": pose_bone0.name,
        "bone1": pose_bone1.name,
        "stiffness": stiffness,
        "damping": damping
    }
    soft_connections_list.append(new_connection)

    # 保存回armature
    set_armature_soft_connections(armature_obj, soft_connections_list)


def clean_soft_connection():
    # 删除重复的软连接和不存在骨架或骨骼已被删除的软连接
    # 删除rigidbodydata为空的软，即刚体数据已被清空

    # 遍历场景中所有的armature对象
    for obj in bpy.context.view_layer.objects:
        if obj.type != "ARMATURE":
            continue

        armature_obj = obj
        soft_connections = get_armature_soft_connections(armature_obj)

        # 转换为普通Python列表以避免Blender属性列表的限制
        soft_connections_list = list(soft_connections)

        seen = set()  # 用于存储已经检查过的项
        valid_connections = []  # 存储有效的连接

        for connection in soft_connections_list:
            pose_bone0_name = connection.get("bone0")
            pose_bone1_name = connection.get("bone1")

            # 检查骨骼是否存在
            pose_bone0 = armature_obj.pose.bones.get(pose_bone0_name)
            pose_bone1 = armature_obj.pose.bones.get(pose_bone1_name)

            # 不删除的情况：连接完整，且骨骼都存在，且都有刚体数据
            if (
                pose_bone0_name
                and pose_bone1_name
                and pose_bone0
                and pose_bone1
                and pose_bone0.get(const.rigidbody_data_name)
                and pose_bone1.get(const.rigidbody_data_name)
            ):
                # 检查是否重复
                bone_pair = tuple(sorted((pose_bone0_name, pose_bone1_name)))
                identifier = (armature_obj.name, bone_pair)

                if identifier not in seen:
                    seen.add(identifier)
                    valid_connections.append(connection)

        # 更新armature的soft_connections
        set_armature_soft_connections(armature_obj, valid_connections)


def calc_actor0_anchor_location(pose_bone0, pose_bone1):
    armature_obj = pose_bone0.id_data
    # 计算pose_bone1头部在rest状态下相对于pose_bone0头部在rest状态下的相对位移，参考坐标系为pose_bone1的局部坐标系，作为actor0的锚点
    init_rotation = (
        mathutils.Matrix([[1, 0, 0], [0, 0, 1], [0, -1, 0]]).to_4x4().to_quaternion()
    )
    # rest状态下的全局相对位移
    global_relative_location = get_bone_head_from_pose_bone(
        pose_bone1
    ) - get_bone_head_from_pose_bone(pose_bone0)

    parent_global_rest_rotation = (
        armature_obj.matrix_world.to_quaternion()
        @ pose_bone0.bone.matrix_local.to_quaternion()
        @ init_rotation
    )
    actor0_anchor_location = list(
        parent_global_rest_rotation.inverted() @ (global_relative_location)
    )
    return actor0_anchor_location


def calc_actor0_anchor_rotation(pose_bone0, pose_bone1):
    # 2.获取rest状态的相对旋转
    init_rotation = (
        mathutils.Matrix([[1, 0, 0], [0, 0, 1], [0, -1, 0]]).to_4x4().to_quaternion()
    )
    # 如果有父级，matrix_local
    global_rest_rotation = pose_bone1.bone.matrix_local.to_quaternion() @ init_rotation
    parent_global_rest_rotation = (
        pose_bone0.bone.matrix_local.to_quaternion() @ init_rotation
    )
    relative_rotation = parent_global_rest_rotation.inverted() @ global_rest_rotation
    return relative_rotation


def get_selected_soft_connection_rows(selected_rigibody_pose_bones):
    if not selected_rigibody_pose_bones:
        return []

    armature_obj = selected_rigibody_pose_bones[0].id_data
    # 获取所有选中骨骼的名称集合
    selected_bone_name_set = {
        pose_bone.name for pose_bone in selected_rigibody_pose_bones
    }

    # 从armature属性中获取soft_connections
    soft_connections = get_armature_soft_connections(armature_obj)

    selected_soft_connections = []
    for connection in soft_connections:
        bone0 = connection.get("bone0")
        bone1 = connection.get("bone1")
        # 检查连接中的骨骼是否都在选中的骨骼集合中
        if bone0 in selected_bone_name_set and bone1 in selected_bone_name_set:
            selected_soft_connections.append(connection)

    return selected_soft_connections


def delete_driver(pose_bone, is_obj=True, is_constraint=True):
    driver_name = get_driver_name(pose_bone)

    # 删obj
    if is_obj:
        if driver_name in bpy.data.objects:
            obj = bpy.data.objects[driver_name]
            bpy.data.objects.remove(obj, do_unlink=True)

    if is_constraint:
        # 查找并删除具有指定名称的约束
        for constraint in pose_bone.constraints:
            if constraint.name in [
                const.driver_constraint_name,
                const.driver_location_limit_constraint_name,
                const.driver_angle_limit_constraint_name,
            ]:
                pose_bone.constraints.remove(constraint)
                # 这里不要break，要遍历完


def create_driver(pose_bone):
    # self.delete_driver()
    # 跳过kinematic骨骼
    if (
        pose_bone.get(const.rigidbody_data_name)
        and pose_bone.get(const.rigidbody_data_name)["type"] == "kinematic"
    ):
        return

    # return
    driver_name = get_driver_name(pose_bone)

    make_sure_bonex_collection_not_exclude() # 确保两个集合没有被exclude，否则driver_obj.hide_set会报错。并且要放在bpy.context.view_layer.objects.get(driver_name)的前面，否则，这句也获取不到dirver_obj，会导致创建.001

    # 驱动器不存在则添加
    driver_obj = bpy.context.view_layer.objects.get(driver_name)
    if not driver_obj:
        driver_obj = bpy.data.objects.new(driver_name, None)
        driver_obj.empty_display_type = "ARROWS"
        driver_obj.empty_display_size = 0.1
        driver_obj.rotation_mode = "QUATERNION"
        driver_obj.show_in_front = True
        
        # 这些flag标记要放前面，后面那个hide_set函数很危险，如果抛出错误会导致创建的空物体成孤儿
        driver_obj[const.driver_flag_name] = True
        driver_obj[const.driver_armature_obj_name] = pose_bone.id_data.name
        driver_obj[const.driver_pose_bone_name] = pose_bone.name

        driver_collection = get_or_create_driver_collection()
        driver_collection.objects.link(driver_obj)
        driver_obj.hide_set(True)  # 显示隐藏要在link到viewlayer后才能调用，不然报错，这里报错有可能是用户未知的操作导致 driver_obj 虽然存在但是无法看到，只能删除bonex几何才重新显示
        driver_obj.hide_viewport = True


        # 设置驱动器变换匹配骨骼
        driver_obj.matrix_world = get_pose_matrix(pose_bone, is_empty_obj=True)

    # 覆盖骨骼约束
    driver_constraint_name = const.driver_constraint_name
    driver_location_limit_constraint_name = const.driver_location_limit_constraint_name
    driver_angle_limit_constraint_name = const.driver_angle_limit_constraint_name
    for existing_constraint in pose_bone.constraints:
        if existing_constraint.name in [
            driver_constraint_name,
            driver_location_limit_constraint_name,
            driver_angle_limit_constraint_name,
        ]:
            pose_bone.constraints.remove(existing_constraint)

    driver_constraint = pose_bone.constraints.new("COPY_TRANSFORMS")
    driver_constraint.name = driver_constraint_name
    driver_constraint.target = driver_obj


# def clean_driver():
#     # 清理驱动器，找armature和bone是否存在
#     for obj in bpy.data.objects:
#         if not obj.get(const.driver_flag_name):
#             continue

#         armature_name = obj.get(const.driver_armature_obj_name)
#         pose_bone_name = obj.get(const.driver_pose_bone_name)

#         armature_obj = bpy.context.view_layer.objects.get(armature_name)
#         if not armature_obj:
#             bpy.data.objects.remove(obj, do_unlink=True)
#             continue

#         pose_bone = armature_obj.pose.bones.get(pose_bone_name)
#         if not pose_bone:
#             bpy.data.objects.remove(obj, do_unlink=True)
#             continue


def clean_driver(op_for_report=None):
    # 删除所有没有使用的驱动器对象
    # 骨架对象不存在，要删除。posebone不存在，也要删除。约束不存在，也要删除。约束target和obj不一致，也要删除。
    total_reason = ""

    for obj in bpy.data.objects:
        delete_reason = ""

        # 检查是否为空对象且是否有驱动器标志
        if obj.type != "EMPTY" or not obj.get(const.driver_flag_name):
            continue

        # 获取骨架对象名称
        driver_armature_obj_name = obj.get(const.driver_armature_obj_name)
        if not driver_armature_obj_name:
            delete_reason = "Driver does not have Armature property"

        # 获取骨架对象
        elif (
            not (driver_armature_obj := bpy.data.objects.get(driver_armature_obj_name))
            or driver_armature_obj.type != "ARMATURE"
        ):
            delete_reason = "The Armature object does not exist or is of the wrong type"

        # 获取姿态骨骼名称
        elif not (driver_pose_bone_name := obj.get(const.driver_pose_bone_name)):
            delete_reason = "Driver do not have Pose Bone property"

        # 获取姿态骨骼
        elif not (
            driver_pose_bone := driver_armature_obj.pose.bones.get(
                driver_pose_bone_name
            )
        ):
            delete_reason = "Pose bone does not exist"

        # 检查是否存在指定名称的约束
        else:
            found_constraint = False
            for existing_constraint in driver_pose_bone.constraints:
                if existing_constraint.name == const.driver_constraint_name:
                    found_constraint = True
                    # 检查约束的目标是否和当前对象一致
                    if existing_constraint.target != obj:
                        delete_reason = (
                            "Pose Bone constraint target does not match driver"
                        )
                    break

            if not found_constraint:
                delete_reason = "Driver constraint was not found"

        # 如果有删除原因，删除对象
        if delete_reason:
            total_reason += f"Delete Driver({obj.name}), {delete_reason}"
            bpy.data.objects.remove(obj, do_unlink=True)

    if op_for_report and total_reason:
        op_for_report.report(
            {"INFO"},
            total_reason,
        )


def make_sure_all_drivers():
    # 确保所有驱动器存在
    for obj in bpy.data.objects:
        if obj.type != "ARMATURE":
            continue

        armature_obj = obj
        for pose_bone in armature_obj.pose.bones:
            if pose_bone.get(const.bonex_enable_name):
                create_driver(pose_bone)


def clean_force_field():
    pass


def make_sure_bonex_collection_visible():
    # 大纲可见性解释 https://blender.stackexchange.com/questions/260783/excluding-collections-from-view-layer-using-script

    # 这里要用try，有些用户乱移bonex集合
    try:
        # 这里获取的是Collection
        main_collection = get_or_create_main_collection()
        driver_collection = get_or_create_driver_collection()

        # # 集合的激活标（由于未知原因，设置exclude为False不起作用，但是设置为True起作用）
        # bpy.context.scene.view_layers[0].layer_collection.children[
        #     main_collection.name
        # ].exclude = True  # 这里获取的是LayerCollection

        # 设置主集合
        # 选择标
        main_collection.hide_select = False
        # 显示器标
        main_collection.hide_viewport = False
        # 渲染标
        # main_collection.hide_render = False
        # 眼睛标
        for view_layer in bpy.context.scene.view_layers:
            view_layer.layer_collection.children[main_collection.name].hide_viewport = (
                False
            )

        # 设置驱动器集合
        # 选择标
        driver_collection.hide_select = False
        # 显示器标
        driver_collection.hide_viewport = False
        # 渲染标
        # main_collection.hide_render = False
        # 眼睛标
        for view_layer in bpy.context.scene.view_layers:
            view_layer.layer_collection.children[main_collection.name].children[
                driver_collection.name
            ].hide_viewport = False
    except:
        pass


def make_sure_bonex_collection_not_exclude():
    main_collection = get_or_create_main_collection()
    driver_collection = get_or_create_driver_collection()
    try:
        bpy.context.view_layer.layer_collection.children[main_collection.name].exclude = False
        bpy.context.view_layer.layer_collection.children[main_collection.name].children[driver_collection.name].exclude = False
    except Exception as e:
        pass
    


def set_obj_visible(obj, is_obj_visible):
    # 眼睛标
    obj.hide_set(not is_obj_visible)
    # 选择标
    obj.hide_select = not is_obj_visible
    # 显示器标
    obj.hide_viewport = not is_obj_visible


def exception_handler(show_box=False):
    # 装饰器外面再包一层，用于接收参数
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                err_traceback = traceback.format_exc()
                err_msg = f"Error: {e}\nTraceback:\n{err_traceback}"
                log(err_msg)  # 记录错误日志
                if show_box:
                    ShowMessageBox(err_msg)  # 显示对话框
                raise e  # 重新抛出异常，保持异常的传递

        return wrapper

    return decorator


def update_rigidbody_preset_items():
    items = []
    # 遍历目录
    for filename in os.listdir(const.preset_dir):
        if filename.endswith(".json"):
            preset_basename = filename.rstrip(".json")
            items.append((preset_basename, preset_basename, ""))
    g.rigidbody_preset_items = items



def get_is_posebone_selected(posebone):
    if bpy.app.version[0] == 5:
        return posebone.select
    else:
        return posebone.bone.select
    
    
def set_is_posebone_selected(posebone, select):
    if bpy.app.version[0] == 5:
        posebone.select = select
    else:
        posebone.bone.select = select