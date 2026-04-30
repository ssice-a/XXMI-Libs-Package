from __future__ import annotations
from ..panel import op
import bpy
import blf
import gpu
from .logger import logger
import bmesh
from bpy_extras import view3d_utils, object_utils
from bpy_extras.object_utils import world_to_camera_view
import gpu_extras
from gpu_extras.batch import batch_for_shader
from . import utils
import mathutils
import numpy as np
from .trans import t
from ..panel import g
import math
import time
from . import const


def draw_rigidbody(self, op_instance, context):
    if op_instance.is_hide:
        return

    settings = utils.get_settings()
    is_recalc = True
    if time.time() - self._last_recalc_draw_time < settings.shape_refresh_interval:
        is_recalc = False

    shader = self.shader_3d_uniform_color
    shader.bind()

    if is_recalc:
        # 重置缓存
        self._last_recalc_draw_time = time.time()
        self._draw_data_cached = {"edge_data_list": [], "face_data_list": []}

        all_rigidbody_bones = op_instance.rigidbody_manager.rigidbody_bones

        # 排序all_rigidbody_bones，把选中的放在最后，这样重叠的时候就能绘制出来了
        all_rigidbody_bones = sorted(all_rigidbody_bones, key=lambda rb: utils.get_is_posebone_selected(rb.pose_bone))

        for rigidbody_bone in all_rigidbody_bones:
            rigidbody_data = rigidbody_bone.rigidbody.get_rigidbody_data()

            # 区分dyanmic和kinimatic
            if rigidbody_data["type"] == "kinematic":
                rgba = [0.5, 0.5, 0.5, 0.3]
            else:
                group_layers = list(rigidbody_data["group_layers"])
                # 随机颜色，空组则为随机颜色,不为空则为按字符串选颜色
                if not any(group_layers):
                    rgba = list(
                        utils.hsv_to_rgb(
                            utils.stable_random_from_obj(rigidbody_bone), 1, 1, 0.5
                        )
                    )
                else:
                    string_for_seed = "".join(["1" if x else "0" for x in group_layers])
                    rgba = list(
                        utils.hsv_to_rgb(
                            utils.stable_random_from_string(string_for_seed),
                            1,
                            1,
                            0.5,
                        )
                    )

            # 不可见则跳过
            if op_instance.is_only_draw_visible:
                if not bpy.context.visible_pose_bones or (
                    rigidbody_bone.pose_bone not in bpy.context.visible_pose_bones
                ):
                    continue

            # 未选中则跳过
            if settings.is_selected_bone_only:
                if (
                    not bpy.context.selected_pose_bones
                    or not rigidbody_bone.pose_bone in bpy.context.selected_pose_bones
                ):
                    continue

            # 区分是否选中
            if utils.get_is_posebone_selected(rigidbody_bone.pose_bone):
                rgba = utils.increase_rgba_brightness(rgba, 0.3)

            edge_color = rgba
            # 面
            if op_instance.is_show_face:
                edge_color = (1, 1, 1, 0.6)
                tri_idxs = face_idxs_to_tri_idxs(rigidbody_bone.rigidbody.face_idxs)
                vert_coords = rigidbody_bone.rigidbody.vert_coords(
                    is_local=False, is_driver_coords=True
                )

                self._draw_data_cached["face_data_list"].append(
                    {"color": rgba, "vert_coords": vert_coords, "tri_idxs": tri_idxs}
                )

            if op_instance.is_show_edge:
                # 刚体的线
                flattened_edges_coords = (
                    rigidbody_bone.rigidbody.flattened_edge_coords_for_draw()
                )

                self._draw_data_cached["edge_data_list"].append(
                    {
                        "color": edge_color,
                        "flattened_edges_coords": flattened_edges_coords,
                    }
                )

        if op_instance.is_show_soft_connection:
            # 软连接
            soft_connection_color = (1, 1, 0, 0.6)

            flattened_edges_coords = []

            # 遍历场景中所有的armature对象，获取其soft_connections
            for obj in bpy.context.view_layer.objects:
                if obj.type != "ARMATURE":
                    continue

                armature_obj = obj
                soft_connections = utils.get_armature_soft_connections(armature_obj)

                for connection in soft_connections:
                    bone0_name = connection.get("bone0")
                    bone1_name = connection.get("bone1")

                    if not bone0_name or not bone1_name:
                        continue

                    bone0 = armature_obj.pose.bones.get(bone0_name)
                    bone1 = armature_obj.pose.bones.get(bone1_name)

                    # 不可视则跳过
                    if op_instance.is_only_draw_visible:
                        if (
                            bone0 not in bpy.context.visible_pose_bones
                            or bone1 not in bpy.context.visible_pose_bones
                        ):
                            continue

                    # 未选中则跳过，1.没有选中的骨骼则跳过 2.软连接的两个骨骼，只要有一个不在选中骨骼中，就跳过，即仅当软连接的两个骨骼都被选中时才显示
                    if settings.is_selected_bone_only:
                        if not bpy.context.selected_pose_bones or (
                            not bone0 in bpy.context.selected_pose_bones
                            or not bone1 in bpy.context.selected_pose_bones
                        ):
                            continue

                    if not bone0 or not bone1:
                        continue

                    # 不是已启用刚体也跳过，留给他下一次激活刚体使用
                    if not bone0.get(const.bonex_enable_name) or not bone1.get(
                        const.bonex_enable_name
                    ):
                        continue

                    bone0_driver_obj = utils.get_driver_obj(bone0)
                    if bone0_driver_obj:
                        bone0_coords = list(bone0_driver_obj.location)
                    else:
                        bone0_coords = list(utils.get_pose_bone_center(bone0))

                    bone1_driver_obj = utils.get_driver_obj(bone1)
                    if bone1_driver_obj:
                        bone1_coords = list(bone1_driver_obj.location)
                    else:
                        bone1_coords = list(utils.get_pose_bone_center(bone1))

                    flattened_edges_coords.append(bone0_coords)
                    flattened_edges_coords.append(bone1_coords)

            self._draw_data_cached["edge_data_list"].append(
                {
                    "color": soft_connection_color,
                    "flattened_edges_coords": flattened_edges_coords,
                    "width": 2,
                }
            )

    for face_data in self._draw_data_cached["face_data_list"]:
        color = face_data["color"]
        vert_coords = face_data["vert_coords"]
        tri_idxs = face_data["tri_idxs"]
        shader.uniform_float("color", color)
        batch = batch_for_shader(
            shader,
            "TRIS",
            {"pos": vert_coords},
            indices=tri_idxs,
        )
        batch.draw(shader)

    for edge_data in self._draw_data_cached["edge_data_list"]:
        width = edge_data.get("width")
        if width:
            self.set_line_width(width)

        color = edge_data["color"]
        flattened_edges_coords = edge_data["flattened_edges_coords"]
        shader.uniform_float("color", color)
        batch = batch_for_shader(shader, "LINES", {"pos": flattened_edges_coords})
        batch.draw(shader)

        # 切换回去
        if width:
            self.set_line_width(0.5)


def draw_desc(self, op_instance, context):
    font_id = 0

    region = context.region
    width, height = region.width, region.height

    blf.color(font_id, 1, 1, 1, 0.6)

    font_size = self.get_font_size()
    self.set_font_size(font_size)
    base_x, base_y = width / 20, height * 13 / 16

    def position_generator(base_x, base_y, line_height):
        while True:
            blf.position(font_id, base_x, base_y, 0)
            yield
            base_y -= line_height

    pos_gen = position_generator(base_x, base_y, font_size)

    next(pos_gen)
    blf.draw(font_id, f"{t('current_status')}: {t(g.status)}")

    if g.status == g.RUNNING:
        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"C {t('key')} - {t('set_selected_bone')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"V {t('key')} - {t('unset_selected_bone')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+Alt+Shift+C - {t('clear_selected_rigidbody_data')}",
        )

        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+L - {t('is_show_edge')}: {t('enable') if op_instance.is_show_edge else t('disable')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"F {t('key')} - {t('is_show_face')}: {t('enable') if op_instance.is_show_face else t('disable')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"H {t('key')} - {t('is_hide_shape')}: {t('enable') if op_instance.is_hide else t('disable')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+H - {t('is_only_draw_visible')}: {t('enable') if op_instance.is_only_draw_visible else t('disable')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+F - {t('is_front')}: {t('enable') if op_instance.is_front else t('disable')}",
        )

        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"S {t('key')} - {t('scale_rigidbody')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"T {t('key')} - {t('switch_rigidbody_shape')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"E {t('key')} - {t('convert_shape_to_custom')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+E - {t('generate_rigidbody_shape_by_weight_mesh')} (test)",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+M - {t('paste_shape_from_active')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Alt+R - {t('reset_rigidbody_transform')}",
        )

        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"W {t('key')} - {t('is_show_soft_connection')}: {t('enable') if op_instance.is_show_soft_connection else t('disable')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Shift+W - {t('set_soft_connection')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+W - {t('create_soft_connection')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Alt+W - {t('delete_soft_connection')}",
        )

        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"Ctrl+Q - {t('create_additional_constraint')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"Alt+Q - {t('delete_additional_constraint')}",
        )

        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"ESC - {t('quit')}",
        )

    if g.status == g.SCALING_SHAPE:
        next(pos_gen)

        next(pos_gen)
        blf.draw(
            font_id,
            f"{t('scale_factor')}: {g.scale_factor_for_draw}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"X,Y,Z - {t('set_scale_axis')}",
        )

        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"{t('left_click')} - {t('apply')}",
        )
        next(pos_gen)
        blf.draw(
            font_id,
            f"ESC - {t('quit')}",
        )

    if g.status == g.EDITING_MESH:
        next(pos_gen)
        next(pos_gen)
        blf.draw(
            font_id,
            f"E, ESC - {t('quit')}",
        )


class Draw:
    def __init__(self):
        self.title_handler = None
        self.temp_handler = None
        self.snap_vertex_handler = None

        self._draw_2d_handler = None
        self._draw_3d_handler = None

        self._last_recalc_draw_time = 0
        self._draw_data_cached = {}

    def get_font_size(self):
        region = bpy.context.region
        width, height = region.width, region.height
        font_size = max(10, min(width, height) // 60)
        return font_size

    def draw_2d(self, op_instance, context):
        if repr(op_instance).endswith("invalid>"):
            self.clear()
        draw_desc(self, op_instance, context)

    def draw_3d(self, op_instance, context):
        if g.status not in [g.RUNNING, g.SCALING_SHAPE]:
            return

        if repr(op_instance).endswith("invalid>"):
            self.clear()

        if not op_instance.is_front:
            gpu.state.depth_test_set("LESS")

        else:
            gpu.state.depth_test_set("NONE")

        # gpu.state.point_size_set(5)

        draw_rigidbody(self, op_instance, context)

    def set_line_width(self, line_width):
        gpu.state.line_width_set(line_width)

    def set_font_size(self, font_size):
        font_id = 0
        if bpy.app.version[0] == 3:
            # # 3.x got 3
            blf.size(font_id, font_size, 72)
        elif bpy.app.version[0] == 4:
            # 4.0 got 2
            blf.size(font_id, font_size)

    def start(self, op_instance):
        logger.debug("start draw")

        if bpy.app.version[0] == 3:
            if bpy.app.version[0] >= 6:
                # 3.6
                self.shader_3d_uniform_color = gpu.shader.from_builtin("UNIFORM_COLOR")
                self.shader_2d_uniform_color = gpu.shader.from_builtin(
                    "2D_UNIFORM_COLOR"
                )
                self.shader_3d_smooth_color = gpu.shader.from_builtin("3D_SMOOTH_COLOR")

            else:
                # 3.3
                self.shader_3d_uniform_color = gpu.shader.from_builtin(
                    "3D_UNIFORM_COLOR"
                )
                self.shader_2d_uniform_color = gpu.shader.from_builtin(
                    "2D_UNIFORM_COLOR"
                )
                self.shader_3d_smooth_color = gpu.shader.from_builtin("3D_SMOOTH_COLOR")

        elif bpy.app.version[0] == 4 or bpy.app.version[0] == 5:
            # 4.0
            self.shader_3d_uniform_color = gpu.shader.from_builtin("UNIFORM_COLOR")
            self.shader_2d_uniform_color = gpu.shader.from_builtin("UNIFORM_COLOR")

            self.shader_3d_smooth_color = gpu.shader.from_builtin("SMOOTH_COLOR")

        if not self._draw_2d_handler:
            self._draw_2d_handler = bpy.types.SpaceView3D.draw_handler_add(
                self.draw_2d,
                (op_instance, bpy.context),
                "WINDOW",
                "POST_PIXEL",
            )
        if not self._draw_3d_handler:
            self._draw_3d_handler = bpy.types.SpaceView3D.draw_handler_add(
                self.draw_3d,
                (op_instance, bpy.context),
                "WINDOW",
                "POST_VIEW",
            )

    def clear(self):
        if self._draw_2d_handler:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_2d_handler, "WINDOW")
            self._draw_2d_handler = None

        if self._draw_3d_handler:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_3d_handler, "WINDOW")
            self._draw_3d_handler = None


def face_idxs_to_tri_idxs(face_idxs):
    tri_indices = []

    for face in face_idxs:
        if len(face) == 3:
            tri_indices.append(face)
        else:
            for i in range(1, len(face) - 1):
                tri_indices.append([face[0], face[i], face[i + 1]])

    return tri_indices


draw = Draw()
