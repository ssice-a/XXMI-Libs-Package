from __future__ import annotations
import bpy
from ..utils import const
from ..utils.logger import logger
from ..utils import utils
from ..utils.draw import draw
from ..utils.trans import t
from . import g
import time
import bmesh
import mathutils
from bpy_extras import view3d_utils
from bpy_extras.io_utils import ExportHelper, ImportHelper
import os
import json
import re
from .rigidbody_manager import RigidbodyManager
from . import handler
import time
from .rigidbody_shape_editor import RigidbodyShapeEditor
from .rigidbody_bone import Rigidbody
import math


class BoneXMainModalOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.start"
    bl_label = "Start BoneX Modify"
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rigidbody_manager = RigidbodyManager(self)

        self.rigidbody_shape_editor = RigidbodyShapeEditor(self)

        self._mode = utils.get_context_obj_mode()
        self._selected_pose_bones = bpy.context.selected_pose_bones

        self.is_front = True
        self.is_show_edge = True
        self.is_show_face = False
        self.is_hide = False
        self.is_only_draw_visible = False
        self.is_show_soft_connection = True

        
    def modal(self, context, event):
        try:
            # 预设功能部分
            # 输入状态阻塞按键
            if event.type == "MOUSEMOVE":
                g.block_key_flag = False
            if g.block_key_flag and event.value == "PRESS":
                return {"PASS_THROUGH"}
            if g.rigidbody_setting_panel_flag:
                self.rigidbody_manager.update_rigidbody_bones()
                g.rigidbody_setting_panel_flag = False
                pass

            # 及时刷新ui
            if context.area:
                context.area.tag_redraw()

            result = self.process_stop(context, event)
            if result:
                return result

            result = self.process_running(context, event)
            if result:
                return result

            result = self.process_mode_switch(context, event)
            if result:
                return result

            result = self.process_scaling_shape(context, event)
            if result:
                return result

            result = self.process_editing_mesh(context, event)
            if result:
                return result

            result = self.process_ui_block(context, event)
            if result:
                return result

        except Exception as e:
            self.clear(context)
            self.__class__.set_stop_flag()
            raise e

        return {"PASS_THROUGH"}

    def invoke(self, context, event):
        if g.status != g.STOPPED:
            self.__class__.stop()
        else:
            self.start(context)
            return {"RUNNING_MODAL"}

        return {"FINISHED"}

    def start(self, context):
        logger.debug("modal start")
        draw.start(self)
        g.status = g.RUNNING
        utils.clean_soft_connection()
        utils.clean_driver()

        self.rigidbody_manager.update_rigidbody_bones()

        self._timer = context.window_manager.event_timer_add(0.1, window=context.window)
        context.window_manager.modal_handler_add(self)

    def stop():
        logger.debug("modal stop")
        BoneXMainModalOperator.set_stop_flag()

    def clear(self, context):
        logger.debug("modal clear")
        context.window_manager.event_timer_remove(self._timer)
        BoneXMainModalOperator.set_stop_flag()
        draw.clear()

        # 重绘ui
        for area in context.screen.areas:
            if area.type == "PROPERTIES":
                area.tag_redraw()

    def set_stop_flag():
        g.status = g.STOPPED

    def process_stop(self, context, event):
        if g.status == g.STOPPED or not utils.is_valid_start():
            self.clear(context)
            return {"FINISHED"}

        if event.type in ["ESC"] and event.value == "PRESS" and g.status == g.RUNNING:
            g.status = g.STOPPED
            return {"RUNNING_MODAL"}

    def process_running(self, context, event):
        if g.status != g.RUNNING:
            return

        # 非组合按键
        if not event.ctrl and not event.shift and not event.alt:
            if event.type == "V" and event.value == "PRESS":
                # 只删约束，不删驱动器，不然动画全没了
                selected_pose_bones = bpy.context.selected_pose_bones
                if selected_pose_bones:
                    for pose_bone in selected_pose_bones:
                        utils.delete_driver(pose_bone, is_obj=False)

                selected_pose_bones = bpy.context.selected_pose_bones
                if selected_pose_bones:
                    for pose_bone in selected_pose_bones:
                        pose_bone["bonex_enable"] = False
                    self.rigidbody_manager.update_rigidbody_bones()

                return {"RUNNING_MODAL"}

            if event.type == "C" and event.value == "PRESS":
                utils.clean_driver()
                selected_pose_bones = bpy.context.selected_pose_bones
                if selected_pose_bones:
                    for pose_bone in selected_pose_bones:
                        pose_bone["bonex_enable"] = True

                        utils.create_driver(pose_bone)
                    self.rigidbody_manager.update_rigidbody_bones()

                utils.clean_soft_connection()

                return {"RUNNING_MODAL"}

            if event.type == "E" and event.value == "PRESS":
                self.rigidbody_shape_editor.start_editing_mesh()
                return {"RUNNING_MODAL"}

            if event.type == "F" and event.value == "PRESS":
                self.is_show_face = not self.is_show_face
                return {"RUNNING_MODAL"}

            if event.type == "H" and event.value == "PRESS":
                self.is_hide = not self.is_hide
                return {"RUNNING_MODAL"}

            if event.type == "S" and event.value == "PRESS":
                self.rigidbody_shape_editor.start_scaling_shape(context, event)
                return {"RUNNING_MODAL"}

            if event.type == "T" and event.value == "PRESS":
                self.rigidbody_shape_editor.switch_shape()
                return {"RUNNING_MODAL"}

            if event.type == "W" and event.value == "PRESS":
                self.is_show_soft_connection = not self.is_show_soft_connection
                return {"RUNNING_MODAL"}

        if event.type in ["R", "G", "S"] and event.value == "PRESS" and event.alt:
            bpy.ops.bonex.reset_pose_bone()
            # return {"RUNNING_MODAL"}

        if event.type == "E" and event.value == "PRESS" and event.ctrl:
            msgs = self.rigidbody_shape_editor.generate_rigidbody_by_weighted_mesh()
            for msg in msgs:
                self.report(
                    {"INFO"},
                    msg
                )
            return {"RUNNING_MODAL"}

        if event.type == "W" and event.value == "PRESS" and event.ctrl:
            bpy.ops.bonex.create_soft_connection("INVOKE_DEFAULT")
            return {"RUNNING_MODAL"}

        if event.type == "W" and event.value == "PRESS" and event.alt:
            bpy.ops.bonex.delete_soft_connection("INVOKE_DEFAULT")
            return {"RUNNING_MODAL"}

        if event.type == "W" and event.value == "PRESS" and event.shift:
            bpy.ops.bonex.set_soft_connection("INVOKE_DEFAULT")
            return {"RUNNING_MODAL"}

        if event.type == "Q" and event.value == "PRESS" and event.ctrl:
            bpy.ops.bonex.create_additional_constraint("INVOKE_DEFAULT")
            return {"RUNNING_MODAL"}

        if event.type == "Q" and event.value == "PRESS" and event.alt:
            bpy.ops.bonex.delete_additional_constraint("INVOKE_DEFAULT")
            return {"RUNNING_MODAL"}

        if event.type == "L" and event.value == "PRESS" and event.ctrl:
            self.is_show_edge = not self.is_show_edge
            return {"RUNNING_MODAL"}

        if event.type == "H" and event.value == "PRESS" and event.ctrl:
            self.is_only_draw_visible = not self.is_only_draw_visible
            return {"RUNNING_MODAL"}

        if event.type == "F" and event.value == "PRESS" and event.ctrl:
            self.is_front = not self.is_front
            return {"RUNNING_MODAL"}
        if (
            event.type == "C"
            and event.value == "PRESS"
            and event.shift
            and event.ctrl
            and event.alt
        ):
            selected_pose_bones = bpy.context.selected_pose_bones
            if selected_pose_bones:
                for pose_bone in selected_pose_bones:
                    # 删自定义属性
                    keys_to_delete = [key for key in pose_bone.keys() if "bonex" in key]
                    for key in keys_to_delete:
                        del pose_bone[key]

                    if const.bonex_enable_name in pose_bone.keys():
                        del pose_bone[const.bonex_enable_name]

                    if const.rigidbody_data_name in pose_bone.keys():
                        del pose_bone[const.rigidbody_data_name]

                    # 删驱动器
                    utils.delete_driver(pose_bone)

                self.rigidbody_manager.update_rigidbody_bones()
                utils.clean_soft_connection()

                self.report(
                    {"INFO"},
                    f"apply: {len(selected_pose_bones)}",
                )
            else:
                utils.ShowMessageBox(t("no_rigidbody_bone_selected"))
            return {"RUNNING_MODAL"}

        # # 监听单击事件更新mesh顶点坐标
        # if event.type in ["LEFTMOUSE", "RET"] and event.value == "RELEASE":
        #     rigidbody_bone = self.rigidbody_manager.get_active_rigidbody_bone()
        #     if rigidbody_bone:
        #         if (
        #             rigidbody_bone.rigidbody.get_rigidbody_data()["shape"]["type"]
        #             == "mesh"
        #         ):
        #             rigidbody_bone.rigidbody.get_current_shape().update_global_vert_coords()

        # 粘贴形状
        if event.type == "M" and event.value == "PRESS" and event.ctrl:
            active_rigidbody_bone = self.rigidbody_manager.get_active_rigidbody_bone()
            if not active_rigidbody_bone:
                utils.ShowMessageBox(t("no_active_bone"))
                return {"RUNNING_MODAL"}

            count = 0
            for (
                tobe_set_rigidbody_bone
            ) in self.rigidbody_manager.selected_rigidbody_bones:
                tobe_set_pose_bone = tobe_set_rigidbody_bone.pose_bone
                # 跳过活跃物体
                if tobe_set_pose_bone == active_rigidbody_bone.pose_bone:
                    continue

                utils.paste_shape_data_from_pose_bone(
                    active_rigidbody_bone.pose_bone, tobe_set_rigidbody_bone.pose_bone
                )
                count += 1

            self.report(
                {"INFO"},
                f"{t('success_paste_from')}: {active_rigidbody_bone.pose_bone.name}, {t('paste_count')}: {count}",
            )
            return {"RUNNING_MODAL"}

        self.process_selected_pose_bone_change(context, event)

    def process_mode_switch(self, context, event):
        if self._mode == utils.get_context_obj_mode():
            return

        self.rigidbody_manager.update_rigidbody_bones()
        self._mode = utils.get_context_obj_mode()
        # 不能阻塞

    def process_scaling_shape(self, context, event):
        if g.status != g.SCALING_SHAPE:
            return

        if event.type == "MOUSEMOVE":
            moust_co_2d = mathutils.Vector([event.mouse_region_x, event.mouse_region_y])
            scaling_current_distance = (
                moust_co_2d - self.rigidbody_shape_editor._scaling_base_co_2d
            ).length
            self.rigidbody_shape_editor._scaling_factor = (
                scaling_current_distance
                / self.rigidbody_shape_editor._scaling_base_distance
            )
            # 更新scale系数
            for rigidbody_bone in self.rigidbody_manager.selected_rigidbody_bones:
                rigidbody_bone.rigidbody.set_temp_scaling_shape_data(
                    self.rigidbody_shape_editor._scaling_factor,
                    self.rigidbody_shape_editor._scaling_axes,
                )

            g.scale_factor_for_draw = round(
                self.rigidbody_shape_editor._scaling_factor, 2
            )

        if event.type == "ESC" and event.value == "PRESS":
            self.rigidbody_shape_editor.stop_scaling_shape(apply_flag=False)
            # 这里取消缩放
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            self.rigidbody_shape_editor.stop_scaling_shape(apply_flag=True)
            return {"RUNNING_MODAL"}

        # 设置缩放轴
        if event.type in ["X", "Y", "Z"] and event.value == "PRESS":
            if event.shift:
                axis_set = set(["X", "Y", "Z"])
                if self.rigidbody_shape_editor._scaling_axes == [
                    axis_set - set([event.type])
                ]:
                    self.rigidbody_shape_editor._scaling_axes = []
                else:
                    self.rigidbody_shape_editor._scaling_axes = axis_set - set(
                        [event.type]
                    )

            else:
                if self.rigidbody_shape_editor._scaling_axes == [event.type]:
                    self.rigidbody_shape_editor._scaling_axes = []
                else:
                    self.rigidbody_shape_editor._scaling_axes = [event.type]

        return {"RUNNING_MODAL"}

    def process_editing_mesh(self, context, event):
        if g.status != g.EDITING_MESH:
            return

        if event.type in ["ESC", "RET", "E"] and event.value == "PRESS":
            self.rigidbody_shape_editor.stop_editing_mesh()
            return {"RUNNING_MODAL"}

        if event.type == "TAB" and event.value == "PRESS":
            return {"RUNNING_MODAL"}

        if event.type == "S" and event.value == "PRESS" and event.ctrl:
            return {"RUNNING_MODAL"}

    def process_selected_pose_bone_change(self, context, event):
        if utils.get_context_obj_mode() != "POSE":
            return

        # if event.type != "TIMER":
        #     print(event.type, event.value)

        # 上次的查询flag，则更新
        if g.detect_selected_pose_bones_flag:
            # 更新时机不同，TIMER事件出现太快了，blender还没来得及更新选中骨骼
            if event.type not in ["LEFTMOUSE", "RIGHTMOUSE"] and event.type != "TIMER":
                selected_pose_bones = bpy.context.selected_pose_bones
                # 仅在不一致的时候更新，防止面板的点击也更新
                # if self._selected_pose_bones != selected_pose_bones:

                self._selected_pose_bones = selected_pose_bones
                self.rigidbody_manager.update_selected_rigidbody_bones()

                g.detect_selected_pose_bones_flag = False

        if (
            (
                event.type in ["LEFTMOUSE", "RIGHTMOUSE"]
                and event.value in ["RELEASE", "PRESS"]
            )
            or event.type in ["A", "L"]
            or (
                event.type in ["LEFTMOUSE", "RIGHTMOUSE"]
                and event.value == "CLICK_DRAG"
            )
        ):
            g.detect_selected_pose_bones_flag = True

        # 不能阻塞，因为是单击事件

    def process_ui_block(self, context, event):
        if (
            g.status == g.RUNNING
            and event.type in ["X"]
            and not event.ctrl
            and not event.shift
            and not event.alt
        ):
            utils.ShowMessageBox(t("operation_not_allow_here"))
            return {"RUNNING_MODAL"}

        if event.type == "Z" and event.value == "PRESS" and event.ctrl:
            utils.ShowMessageBox(t("operation_not_allow_here"))
            return {"RUNNING_MODAL"}


class BoneXBakeAllModalOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.start_bake"
    bl_label = t("bake_all")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bake_start_time = 0

    def invoke(self, context, event):
        if not os.path.exists(const.physx_executable):
            utils.ShowMessageBox(f"bonex executable file missed. [{const.physx_executable}]")
            return {"FINISHED"}

        # 直至非running_modal的返回值
        context.window_manager.modal_handler_add(self)
        # 这里一定一定要加定时器，不然卡住不动
        self._timer = bpy.context.window_manager.event_timer_add(
            0.005, window=context.window
        )

        self._bake_start_time = time.time()
        handler.start_physx_bake()
        # g.status = g.SIMULATING
        g.status = g.STOPPED

        return {"RUNNING_MODAL"}

    def clear(self):
        bpy.context.window_manager.event_timer_remove(self._timer)
        g.status = g.STOPPED

    def modal(self, context, event):
        quit_condition = event.type == "ESC" and event.value == "PRESS"
        not_running_condition = not handler.is_physx_running()
        # 判断是否结束
        if quit_condition or not_running_condition:
            handler.stop_physx()

            if quit_condition:
                self.report(
                    {"INFO"},
                    f"Quit bake, not apply keyframe",
                )

            self.clear()
            return {"FINISHED"}

        # 不断读取数据，有数据则k帧，k帧过程会阻塞ui
        physx_output_data = handler.get_physx_output_data()
        if physx_output_data:
            if physx_output_data.get("msg"):
                msg = physx_output_data.get("msg")
                utils.log(msg)
                logger.debug(msg)
                pass

            # 获取到数据，开始k帧
            frame_datas = physx_output_data.get("frame_datas")
            if frame_datas:
                utils.log("start seting keyframe")
                handler.set_transform_from_datas(frame_datas, is_keyframe=True)
                # utils.log("done seting keyframe")

                time_usage = round(time.time() - self._bake_start_time, 1)
                msg = f"{t('bake_done')}, {time_usage}s"
                utils.log(msg)
                self.report({"INFO"}, msg)

                if g.physx_proc:
                    print("exit", file=g.physx_proc.stdin, flush=True)
                self.clear()
                return {"FINISHED"}

        return {"RUNNING_MODAL"}


class BoneXToggleBonesConstraintsOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.enable_selected_bones_contraints"
    bl_label = "toggle bone constraint"
    bl_description = t("toggle_selected_bone_constraint")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    action: bpy.props.EnumProperty(
        items=[
            ("ENABLE", "Enable", ""),
            ("DISABLE", "Disable", ""),
        ],
        name="Action",
    )  # type: ignore

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.mode != "POSE":
            utils.ShowMessageBox(t("not_in_pose_mode"))
            return {"FINISHED"}

        settings = utils.get_settings()
        is_keyframe = settings.is_toggle_constraint_keyframe

        influence_value = 0
        if self.action == "ENABLE":
            influence_value = 1
        elif self.action == "DISABLE":
            influence_value = 0
        else:
            raise Exception(f"unknown action: {self.action}")

        for pose_bone in context.selected_pose_bones:
            for constraint in pose_bone.constraints:
                if constraint.name not in [
                    const.driver_constraint_name,
                    const.driver_location_limit_constraint_name,
                    const.driver_angle_limit_constraint_name,
                ]:
                    # # 其他的约束反向设置
                    # constraint.influence = 1 if influence_value == 0 else 0
                    continue

                # # 应用骨骼约束带来的影响(如果骨骼有控制器的话，这部分无效)，pose_bone无法直接修改matrix，他是由位移旋转缩放计算而来的属性
                # print(pose_bone.matrix)
                # matrix_with_constraint = pose_bone.matrix.copy()

                constraint.influence = influence_value
                if is_keyframe:
                    constraint.keyframe_insert(
                        data_path="influence", frame=bpy.context.scene.frame_current
                    )

                # bpy.context.view_layer.update()
                # pose_bone.matrix = matrix_with_constraint

        self.report({"INFO"}, f"{self.action}: {len(context.selected_pose_bones)}")
        return {"FINISHED"}


class BoneXResetPoseBoneOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.reset_pose_bone"
    bl_label = "reset pose bone"
    # bl_description = t("toggle_driver")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        if bpy.context.mode != "POSE":
            utils.ShowMessageBox(t("not_in_pose_mode"))
            return {"FINISHED"}

        selected_pose_bones = bpy.context.selected_pose_bones

        # # 先把对象属性处理了,不要代码处理了，外部处理
        # for pose_bone in selected_pose_bones:
        #     pose_bone.location = (0, 0, 0)
        #     pose_bone.scale = (1, 1, 1)

        #     # pose_bone.rotation_quaternion = (1, 0, 0, 0)
        #     # 根据旋转模式重置旋转
        #     if pose_bone.rotation_mode == "QUATERNION":
        #         pose_bone.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        #     elif pose_bone.rotation_mode == "AXIS_ANGLE":
        #         pose_bone.rotation_axis_angle = (0.0, 1.0, 0.0, 0.0)
        #     else:  # 'XYZ', 'XZY', 'YXZ', 'YZX', 'ZXY', 'ZYX' (Euler angles)
        #         pose_bone.rotation_euler = (0.0, 0.0, 0.0)

        # 批量禁用driver约束，然后只调用一次update，节省性能
        for pose_bone in selected_pose_bones:
            # 禁用driver
            for constraint in pose_bone.constraints:
                if constraint.name in [
                    const.driver_constraint_name,
                    const.driver_location_limit_constraint_name,
                    const.driver_angle_limit_constraint_name,
                ]:
                    constraint.influence = 0
                    break
        bpy.context.view_layer.update()

        for pose_bone in selected_pose_bones:
            driver_obj = utils.get_driver_obj(pose_bone)
            if not driver_obj:
                continue
            driver_obj.matrix_world = utils.get_pose_matrix(
                pose_bone, is_empty_obj=True
            )

        # 启用driver
        for pose_bone in selected_pose_bones:
            # 禁用driver
            for constraint in pose_bone.constraints:
                if constraint.name in [
                    const.driver_constraint_name,
                    const.driver_location_limit_constraint_name,
                    const.driver_angle_limit_constraint_name,
                ]:
                    constraint.influence = 1
                    break

        return {"FINISHED"}


class BoneXRegenerateAllDriversOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.regenerate_all_drivers"
    bl_label = "Regenerate All Drivers"
    bl_description = t("regenerate_all_drivers_tips")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        utils.clean_driver(self)
        utils.make_sure_all_drivers()
        self.report(
            {"INFO"},
            f"Successfully regenerate all drivers",
        )
        return {"FINISHED"}


class BoneXSelectAllPhysicsBonesOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.select_all_physics_bones"
    bl_label = "Select All Physics Bones"
    bl_description = t("select_all_physics_bones")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.mode != "POSE":
            utils.ShowMessageBox(t("not_in_pose_mode"))
            return {"FINISHED"}

        count = 0
        armature_obj = obj
        
        # 取消选择所有骨骼
        for pose_bone in armature_obj.pose.bones:
            utils.set_is_posebone_selected(pose_bone, False)
        
        # 选择所有启用了物理的骨骼
        for pose_bone in armature_obj.pose.bones:
            if pose_bone.get(const.bonex_enable_name):
                utils.set_is_posebone_selected(pose_bone, True)
                count += 1

        self.report(
            {"INFO"},
            f"Selected {count} physics bones",
        )
        return {"FINISHED"}


class BoneXSwitchDriverOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.switch_driver"
    bl_label = "switch driver"
    # bl_description = t("toggle_driver")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        if bpy.context.mode not in ["OBJECT", "POSE"]:
            utils.ShowMessageBox(t("no_driver_or_pose_bone_selected"))
            return {"FINISHED"}

        if bpy.context.mode == "OBJECT":
            utils.make_sure_bonex_collection_visible()

            selected_objs = bpy.context.selected_objects
            pose_bones = []
            for obj in selected_objs:
                if not obj.get(const.driver_flag_name):
                    continue
                armature_obj_name = obj.get(const.driver_armature_obj_name)
                pose_bone_name = obj.get(const.driver_pose_bone_name)
                if not armature_obj_name or not pose_bone_name:
                    continue
                armature_obj = bpy.context.view_layer.objects.get(armature_obj_name)
                if not armature_obj:
                    continue
                pose_bone = armature_obj.pose.bones.get(pose_bone_name)
                if not pose_bone:
                    continue
                pose_bones.append(pose_bone)
                obj.hide_set(True)
                obj.hide_viewport = True

            if not pose_bones:
                utils.ShowMessageBox(t("no_driver_or_pose_bone_selected"))
                return {"FINISHED"}

            target_armature_obj = pose_bones[0].id_data
            bpy.ops.object.select_all(action="DESELECT")
            target_armature_obj.select_set(True)
            bpy.context.view_layer.objects.active = target_armature_obj
            bpy.ops.object.mode_set(mode="POSE")
            for pb in target_armature_obj.pose.bones:
                utils.set_is_posebone_selected(pb, False)

            for pose_bone in pose_bones:
                if pose_bone.id_data != target_armature_obj:
                    continue
                utils.set_is_posebone_selected(pose_bone, True)

        elif bpy.context.mode == "POSE":
            selected_pose_bones = bpy.context.selected_pose_bones
            driver_objs = []
            for pose_bone in selected_pose_bones:
                driver_obj = utils.get_driver_obj(pose_bone)
                if not driver_obj:
                    continue
                driver_objs.append(driver_obj)

            if not driver_objs:
                utils.ShowMessageBox(t("no_driver_or_pose_bone_selected"))
                return {"FINISHED"}

            bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.object.select_all(action="DESELECT")
            for driver_obj in driver_objs:
                utils.set_obj_visible(driver_obj, True)

                driver_obj.select_set(True)
        return {"FINISHED"}


class BoneXToggleDriverOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.toggle_driver"
    bl_label = "toggle driver"
    # bl_description = t("toggle_driver")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    action: bpy.props.EnumProperty(
        items=[
            ("SHOW_ALL", "Show All", ""),
            ("HIDE_ALL", "Hide All", ""),
            ("SELECT_SELECTED", "Select Selected", ""),
            ("SELECT_ALL", "Select All", ""),
        ],
        name="Action",
    )  # type: ignore

    def execute(self, context):
        settings = utils.get_settings()
        driver_objs = []
        selected_pose_bones = []
        if self.action.endswith("SELECTED"):
            obj = context.active_object
            if not obj or obj.mode != "POSE":
                utils.ShowMessageBox(t("not_in_pose_mode"))
                return {"FINISHED"}

            for pose_bone in bpy.context.selected_pose_bones:
                selected_pose_bones.append(pose_bone)
                driver_obj = utils.get_driver_obj(pose_bone)
                if driver_obj:
                    driver_objs.append(driver_obj)

        elif self.action.endswith("ALL"):
            driver_objs = [
                obj
                for obj in bpy.context.view_layer.objects
                if obj.get(const.driver_flag_name)
            ]

        if self.action.startswith("SHOW") or self.action.startswith("SELECT"):
            for obj in driver_objs:
                utils.set_obj_visible(obj, True)

        elif self.action.startswith("HIDE"):
            for obj in driver_objs:
                utils.set_obj_visible(obj, False)

        if self.action.startswith("SELECT"):
            if not driver_objs:
                return {"FINISHED"}

            utils.make_sure_bonex_collection_visible()

            bpy.context.view_layer.objects.active = bpy.context.view_layer.objects[0]
            try:
                # 在某些情况，会报 RuntimeError: Operator bpy.ops.object.mode_set.poll() Context missing active object
                # 但是忽略也能够成功切换模式
                bpy.ops.object.mode_set(mode="OBJECT")
            except:
                pass
            bpy.ops.object.select_all(action="DESELECT")
            for obj in driver_objs:
                obj.select_set(True)
            bpy.context.view_layer.objects.active = driver_objs[0]

        return {"FINISHED"}


class BoneXDeleteSoftConnectionOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.delete_soft_connection"
    bl_label = t("delete_soft_connection")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        # 清理重复和不存在的软连接
        utils.clean_soft_connection()

        selected_rigibody_pose_bones = utils.get_selected_rigibody_pose_bones()
        if not selected_rigibody_pose_bones:
            utils.ShowMessageBox(t("no_rigidbody_bone_selected"))
            return {"FINISHED"}

        armature_obj = selected_rigibody_pose_bones[0].id_data
        # 获取所有选中骨骼的名称集合
        selected_bone_name_set = {
            pose_bone.name for pose_bone in selected_rigibody_pose_bones
        }

        # 从armature属性中获取soft_connections
        soft_connections = utils.get_armature_soft_connections(armature_obj)

        # 转换为普通Python列表以避免Blender属性列表的限制
        soft_connections_list = list(soft_connections)

        # 过滤掉要删除的连接
        remaining_connections = []
        for connection in soft_connections_list:
            bone0 = connection.get("bone0")
            bone1 = connection.get("bone1")
            # 如果连接的两个骨骼都不在选中集合中，则保留
            if not (bone0 in selected_bone_name_set and bone1 in selected_bone_name_set):
                remaining_connections.append(connection)

        # 更新armature的soft_connections
        utils.set_armature_soft_connections(armature_obj, remaining_connections)

        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)


class BoneXSetSoftConnectionOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.set_soft_connection"
    bl_label = t("set_soft_connection")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    stiffness: bpy.props.FloatProperty(name=t("stiffness"), min=0, default=1000)  # type: ignore
    damping: bpy.props.FloatProperty(name=t("damping"), min=0, default=10)  # type: ignore

    def execute(self, context):
        # 清理重复和不存在的软连接
        utils.clean_soft_connection()

        armature_obj = context.active_object
        if not armature_obj or armature_obj.mode != "POSE":
            utils.ShowMessageBox(t("not_in_pose_mode"))
            return {"FINISHED"}
        selected_rigibody_pose_bones = utils.get_selected_rigibody_pose_bones()
        if len(selected_rigibody_pose_bones) < 1:
            utils.ShowMessageBox(t("no_rigidbody_bone_selected"))
            return {"FINISHED"}

        selected_soft_connections = utils.get_selected_soft_connection_rows(
            selected_rigibody_pose_bones
        )
        for connection in selected_soft_connections:
            connection["stiffness"] = self.stiffness
            connection["damping"] = self.damping

        # 更新armature的soft_connections
        armature_obj = selected_rigibody_pose_bones[0].id_data
        soft_connections = utils.get_armature_soft_connections(armature_obj)
        utils.set_armature_soft_connections(armature_obj, soft_connections)
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)


class BoneXDeleteAdditionalConstraintOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.delete_additional_constraint"
    bl_label = t("delete_additional_constraint")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        selected_rigibody_pose_bones = utils.get_selected_rigibody_pose_bones()

        for pose_bone in selected_rigibody_pose_bones:
            # 遍历骨骼的所有约束
            for constraint in pose_bone.constraints:
                if constraint.name in [
                    const.driver_location_limit_constraint_name,
                    const.driver_angle_limit_constraint_name,
                ]:
                    # 删除匹配的约束
                    pose_bone.constraints.remove(constraint)
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)


class BoneXCreateAdditionalConstraintOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.create_additional_constraint"
    bl_label = t("create_additional_constraint")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    displacement_x_upper: bpy.props.FloatProperty(name=f"{t('distance_limit')} x {t('upper')}", min=0, default=0)  # type: ignore
    displacement_x_lower: bpy.props.FloatProperty(name=f"{t('distance_limit')} x {t('lower')}", min=0, default=0)  # type: ignore
    displacement_y_upper: bpy.props.FloatProperty(name=f"{t('distance_limit')} y {t('upper')}", min=0, default=0)  # type: ignore
    displacement_y_lower: bpy.props.FloatProperty(name=f"{t('distance_limit')} y {t('lower')}", min=0, default=0)  # type: ignore
    displacement_z_upper: bpy.props.FloatProperty(name=f"{t('distance_limit')} z {t('upper')}", min=0, default=0)  # type: ignore
    displacement_z_lower: bpy.props.FloatProperty(name=f"{t('distance_limit')} z {t('lower')}", min=0, default=0)  # type: ignore

    angle_x_upper: bpy.props.FloatProperty(name=f"{t('angle_limit')} x {t('upper')}", min=0, max=180, default=0)  # type: ignore
    angle_x_lower: bpy.props.FloatProperty(name=f"{t('angle_limit')} x {t('lower')}", min=0, max=180, default=0)  # type: ignore
    angle_y_upper: bpy.props.FloatProperty(name=f"{t('angle_limit')} y {t('upper')}", min=0, max=180, default=0)  # type: ignore
    angle_y_lower: bpy.props.FloatProperty(name=f"{t('angle_limit')} y {t('lower')}", min=0, max=180, default=0)  # type: ignore
    angle_z_upper: bpy.props.FloatProperty(name=f"{t('angle_limit')} z {t('upper')}", min=0, max=180, default=0)  # type: ignore
    angle_z_lower: bpy.props.FloatProperty(name=f"{t('angle_limit')} z {t('lower')}", min=0, max=180, default=0)  # type: ignore

    def execute(self, context):
        selected_rigibody_pose_bones = utils.get_selected_rigibody_pose_bones()

        # 先删除再创建
        bpy.ops.bonex.delete_additional_constraint()

        for pose_bone in selected_rigibody_pose_bones:
            # 跳过kinematic
            rigidbody_data = pose_bone.get(const.rigidbody_data_name)
            if not rigidbody_data or rigidbody_data.get("type") == "kinematic":
                continue

            driver_location_limit_constraint = pose_bone.constraints.new(
                "LIMIT_LOCATION"
            )
            driver_location_limit_constraint.name = (
                const.driver_location_limit_constraint_name
            )
            driver_location_limit_constraint.use_min_x = True
            driver_location_limit_constraint.use_max_x = True
            driver_location_limit_constraint.use_min_y = True
            driver_location_limit_constraint.use_max_y = True
            driver_location_limit_constraint.use_min_z = True
            driver_location_limit_constraint.use_max_z = True

            driver_location_limit_constraint.min_x = -self.displacement_x_lower
            driver_location_limit_constraint.max_x = self.displacement_x_upper
            driver_location_limit_constraint.min_y = -self.displacement_y_lower
            driver_location_limit_constraint.max_y = self.displacement_y_upper
            driver_location_limit_constraint.min_z = -self.displacement_z_lower
            driver_location_limit_constraint.max_z = self.displacement_z_upper
            driver_location_limit_constraint.owner_space = "LOCAL"  # 设置为局部空间

            driver_angle_limit_constraint = pose_bone.constraints.new("LIMIT_ROTATION")
            driver_angle_limit_constraint.name = (
                const.driver_angle_limit_constraint_name
            )
            driver_angle_limit_constraint.use_limit_x = True
            driver_angle_limit_constraint.use_limit_y = True
            driver_angle_limit_constraint.use_limit_z = True
            # 角度为弧度
            driver_angle_limit_constraint.min_x = -math.radians(self.angle_x_lower)
            driver_angle_limit_constraint.max_x = math.radians(self.angle_x_upper)
            driver_angle_limit_constraint.min_y = -math.radians(self.angle_y_lower)
            driver_angle_limit_constraint.max_y = math.radians(self.angle_y_upper)
            driver_angle_limit_constraint.min_z = -math.radians(self.angle_z_lower)
            driver_angle_limit_constraint.max_z = math.radians(self.angle_z_upper)
            driver_angle_limit_constraint.owner_space = "LOCAL"  # 设置为局部空间

        return {"FINISHED"}

    def invoke(self, context, event):
        # 获取data，设置默认值
        rigibody_pose_bones = utils.get_selected_rigibody_pose_bones()
        if not rigibody_pose_bones:
            utils.ShowMessageBox(t("no_rigidbody_bone_selected"))
            return {"FINISHED"}
        pose_bone = rigibody_pose_bones[-1]
        rigidbody_data = pose_bone.get(const.rigidbody_data_name)
        joint_x_angle_limit = rigidbody_data.get("joint_x_angle_limit", 0)
        joint_y_angle_limit = rigidbody_data.get("joint_y_angle_limit", 0)
        joint_z_angle_limit = rigidbody_data.get("joint_z_angle_limit", 0)

        self.angle_x_upper, self.angle_x_lower = (
            joint_x_angle_limit,
            joint_x_angle_limit,
        )
        self.angle_y_upper, self.angle_y_lower = (
            joint_y_angle_limit,
            joint_y_angle_limit,
        )
        self.angle_z_upper, self.angle_z_lower = (
            joint_z_angle_limit,
            joint_z_angle_limit,
        )

        joint_x_distance_limit_upper = rigidbody_data.get(
            "joint_x_distance_limit_upper", 0
        )
        joint_x_distance_limit_lower = rigidbody_data.get(
            "joint_x_distance_limit_lower", 0
        )
        joint_y_distance_limit_upper = rigidbody_data.get(
            "joint_y_distance_limit_upper", 0
        )
        joint_y_distance_limit_lower = rigidbody_data.get(
            "joint_y_distance_limit_lower", 0
        )
        joint_z_distance_limit_upper = rigidbody_data.get(
            "joint_z_distance_limit_upper", 0
        )
        joint_z_distance_limit_lower = rigidbody_data.get(
            "joint_z_distance_limit_lower", 0
        )

        self.displacement_x_upper = joint_x_distance_limit_upper
        self.displacement_x_lower = joint_x_distance_limit_lower
        self.displacement_y_upper = joint_y_distance_limit_upper
        self.displacement_y_lower = joint_y_distance_limit_lower
        self.displacement_z_upper = joint_z_distance_limit_upper
        self.displacement_z_lower = joint_z_distance_limit_lower

        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout

        layout.label(text=t("angle_limit"), icon="DRIVER_ROTATIONAL_DIFFERENCE")
        layout.prop(self, "angle_x_upper", text=f"X {t('upper')}")
        layout.prop(self, "angle_x_lower", text=f"X {t('lower')}")
        layout.prop(self, "angle_y_upper", text=f"Y {t('upper')}")
        layout.prop(self, "angle_y_lower", text=f"Y {t('lower')}")
        layout.prop(self, "angle_z_upper", text=f"Z {t('upper')}")
        layout.prop(self, "angle_z_lower", text=f"Z {t('lower')}")

        layout.label(text=t("distance_limit"), icon="DRIVER_DISTANCE")
        layout.prop(self, "displacement_x_upper", text=f"X {t('upper')}")
        layout.prop(self, "displacement_x_lower", text=f"X {t('lower')}")
        layout.prop(self, "displacement_y_upper", text=f"Y {t('upper')}")
        layout.prop(self, "displacement_y_lower", text=f"Y {t('lower')}")
        layout.prop(self, "displacement_y_upper", text=f"Z {t('upper')}")
        layout.prop(self, "displacement_y_lower", text=f"Z {t('lower')}")


class BoneXCreateSoftConnectionOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.create_soft_connection"
    bl_label = t("create_soft_connection")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    # 输入字段属性
    type: bpy.props.EnumProperty(
        name="Type",
        description="Choose an option",
        items=[
            ("PAIR", t("pair"), "Option 1", "GP_ONLY_SELECTED", 0),
            ("PLANE", t("plane"), "Option 2", "MESH_GRID", 1),
            ("TUBE", t("tube"), "Option 3", "MESH_CYLINDER", 2),
        ],
        default="PAIR",
    )  # type: ignore
    stiffness: bpy.props.FloatProperty(name=t("stiffness"), min=0, default=1000)  # type: ignore
    damping: bpy.props.FloatProperty(name=t("damping"), min=0, default=10)  # type: ignore

    def execute(self, context):
        # 清理重复和不存在的软连接
        utils.clean_soft_connection()

        armature_obj = context.active_object
        if not armature_obj or armature_obj.mode != "POSE":
            utils.ShowMessageBox(t("not_in_pose_mode"))
            return {"FINISHED"}
        selected_rigibody_pose_bones = utils.get_selected_rigibody_pose_bones()
        if len(selected_rigibody_pose_bones) < 2:
            utils.ShowMessageBox(t("selected_rigidbody_bone_less_than_2"))
            return {"FINISHED"}

        if self.type in ["TUBE", "PLANE"]:
            pose_bones_groups = utils.group_pose_bones(selected_rigibody_pose_bones)
            # 校验长度
            first_length = len(pose_bones_groups[0])
            length_list = [len(i) for i in pose_bones_groups]
            if any(length != first_length for length in length_list):
                utils.ShowMessageBox(
                    t("chain_length_inconsistent") + ": " + str(length_list)
                )
                return {"FINISHED"}

            if self.type == "TUBE":
                if len(pose_bones_groups) < 3:
                    utils.ShowMessageBox(t("chain_num_less_than_3"))
                    return {"FINISHED"}
                pose_bones_pairs = utils.find_closest_pairs(pose_bones_groups)
                count = 0
                for pose_bones0, pose_bones1 in pose_bones_pairs:
                    for pose_bone0, pose_bone1 in zip(pose_bones0, pose_bones1):
                        utils.add_soft_connection(
                            armature_obj=armature_obj,
                            pose_bone0=pose_bone0,
                            pose_bone1=pose_bone1,
                            stiffness=self.stiffness,
                            damping=self.damping,
                        )
                        count += 1

                self.report(
                    {"INFO"},
                    f"add soft connection: {count}",
                )

            elif self.type == "PLANE":
                if len(pose_bones_groups) < 3:
                    utils.ShowMessageBox(t("chain_num_less_than_3"))
                    return {"FINISHED"}

                pose_bones_pairs = utils.find_closest_pairs(
                    pose_bones_groups, exclude_farthest=True
                )
                count = 0
                for pose_bones0, pose_bones1 in pose_bones_pairs:
                    for pose_bone0, pose_bone1 in zip(pose_bones0, pose_bones1):
                        utils.add_soft_connection(
                            armature_obj=armature_obj,
                            pose_bone0=pose_bone0,
                            pose_bone1=pose_bone1,
                            stiffness=self.stiffness,
                            damping=self.damping,
                        )
                        count += 1

                self.report(
                    {"INFO"},
                    f"add soft connection: {count}",
                )

        elif self.type == "PAIR":
            if len(selected_rigibody_pose_bones) != 2:
                utils.ShowMessageBox(t("selected_rigidbody_bone_not_2"))
                return {"FINISHED"}
            utils.add_soft_connection(
                armature_obj=armature_obj,
                pose_bone0=selected_rigibody_pose_bones[0],
                pose_bone1=selected_rigibody_pose_bones[1],
                stiffness=self.stiffness,
                damping=self.damping,
            )

        # plane添加完好像有重复项
        utils.clean_soft_connection()

        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)


class BoneXAddRigidbodyPresetOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.add_rigidbody_preset"
    bl_label = t("add_rigidbody_preset")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    preset_name: bpy.props.StringProperty(
        name="Text", description="Enter some text"
    )  # type:ignore

    def execute(self, context):
        settings = utils.get_settings()
        rigidbody_data = g.current_rigidbody_data
        if not rigidbody_data:
            self.report({"ERROR"}, f"{t('get_rigidbody_data_fail')}")
            return {"FINISHED"}

        if self.preset_name == "":
            self.report({"ERROR"}, f"{t('preset_name_empty')}")
            return {"FINISHED"}

        preset_basename = self.preset_name
        preset_path = os.path.join(const.preset_dir, f"{preset_basename}.json")
        with open(preset_path, "w") as json_file:
            json.dump(rigidbody_data, json_file)

        self.report({"INFO"}, f"{t('success_save')}: {preset_basename}")
        utils.update_rigidbody_preset_items()
        return {"FINISHED"}

    def invoke(self, context, event):
        # 用一个标志来阻塞快捷键，在输入框的时候，快速按两次键盘，第二次键盘按下会被正在运行的模态运算符捕获，开启add框的时候标志阻塞，退出add框的时候标志不阻塞
        g.block_key_flag = True

        wm = context.window_manager
        utils.update_rigidbody_preset_items()
        return context.window_manager.invoke_props_dialog(self, width=600)

    def draw(self, context):
        layout = self.layout
        settings = utils.get_settings()

        layout.prop(self, "preset_name", text=t("preset_name"))


class BoneXSaveRigidbodyPresetOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.save_rigidbody_preset"
    bl_label = t("save_rigidbody_preset")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        settings = utils.get_settings()
        rigidbody_data = g.current_rigidbody_data
        if not rigidbody_data:
            self.report({"ERROR"}, f"{t('get_rigidbody_data_fail')}")
            return {"FINISHED"}

        preset_basename = settings.rigidbody_preset_enum
        if preset_basename == "":
            self.report({"ERROR"}, f"{t('preset_name_empty')}")
            return {"FINISHED"}
        preset_path = os.path.join(const.preset_dir, f"{preset_basename}.json")
        with open(preset_path, "w") as json_file:
            json.dump(rigidbody_data, json_file)

        self.report({"INFO"}, f"{t('success_save')}: {preset_basename}")
        utils.update_rigidbody_preset_items()
        return {"FINISHED"}

    def invoke(self, context, event):
        wm = context.window_manager
        utils.update_rigidbody_preset_items()
        return context.window_manager.invoke_props_dialog(self, width=600)

    def draw(self, context):
        layout = self.layout
        settings = utils.get_settings()
        layout.row().prop(settings, "rigidbody_preset_enum", text="")
        layout.row().label(text=t("save_rigidbody_preset_tips"))


class BoneXDeleteRigidbodyPresetOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.delete_rigidbody_preset"
    bl_label = t("delete_rigidbody_preset")
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        settings = utils.get_settings()
        preset_basename = settings.rigidbody_preset_enum
        if preset_basename == "":
            self.report({"ERROR"}, f"{t('preset_name_empty')}")
            return {"FINISHED"}
        preset_path = os.path.join(const.preset_dir, f"{preset_basename}.json")

        os.remove(preset_path)

        self.report({"INFO"}, f"{t('success_delete')}: {preset_basename}")
        utils.update_rigidbody_preset_items()
        return {"FINISHED"}

    def invoke(self, context, event):
        wm = context.window_manager
        utils.update_rigidbody_preset_items()
        return context.window_manager.invoke_props_dialog(self, width=600)

    def draw(self, context):
        layout = self.layout
        settings = utils.get_settings()
        layout.row().prop(settings, "rigidbody_preset_enum", text="")
        layout.row().label(text=t("delete_rigidbody_preset_tips"))


class BoneXApplyRigidbodyPresetOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.apply_rigidbody_preset"
    bl_label = t("apply_rigidbody_preset")
    # bl_options = {"REGISTER", "UNDO"}
    bl_options = {"REGISTER", "UNDO"}  # 不加UNDO撤回的话，会导致用户前一个步骤也撤回

    def execute(self, context):
        settings = utils.get_settings()
        preset_basename = settings.rigidbody_preset_enum
        if preset_basename == "":
            self.report({"ERROR"}, f"{t('preset_name_empty')}")
            return {"FINISHED"}
        preset_path = os.path.join(const.preset_dir, f"{preset_basename}.json")
        rigidbody_data = {}
        with open(preset_path, "r") as json_file:
            rigidbody_data = json.load(json_file)
            if not rigidbody_data:
                self.report({"ERROR"}, "err")
                return {"FINISHED"}

        rigidbody_pose_bones = utils.get_selected_rigibody_pose_bones()
        for pose_bone in rigidbody_pose_bones:
            pose_bone[const.rigidbody_data_name] = rigidbody_data
        self.report(
            {"INFO"},
            f"{t('success_apply')}: {len(rigidbody_pose_bones)}, {t('preset')}: {preset_basename}",
        )
        g.rigidbody_setting_panel_flag = True
        utils.update_rigidbody_preset_items()
        return {"FINISHED"}

    def invoke(self, context, event):
        wm = context.window_manager
        utils.update_rigidbody_preset_items()
        return context.window_manager.invoke_props_dialog(self, width=600)

    def draw(self, context):
        layout = self.layout
        settings = utils.get_settings()
        layout.row().prop(settings, "rigidbody_preset_enum", text="")
        layout.row().label(text=t("apply_rigidbody_preset_tips"))


classes = (
    BoneXMainModalOperator,
    BoneXBakeAllModalOperator,
    BoneXToggleBonesConstraintsOperator,
    BoneXToggleDriverOperator,
    BoneXResetPoseBoneOperator,
    BoneXSwitchDriverOperator,
    BoneXCreateSoftConnectionOperator,
    BoneXDeleteSoftConnectionOperator,
    BoneXSetSoftConnectionOperator,
    BoneXCreateAdditionalConstraintOperator,
    BoneXDeleteAdditionalConstraintOperator,
    BoneXSaveRigidbodyPresetOperator,
    BoneXApplyRigidbodyPresetOperator,
    BoneXDeleteRigidbodyPresetOperator,
    BoneXAddRigidbodyPresetOperator,
    BoneXRegenerateAllDriversOperator,
    BoneXSelectAllPhysicsBonesOperator,
)
