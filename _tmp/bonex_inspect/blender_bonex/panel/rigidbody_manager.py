import bpy
import mathutils
from ..utils import utils
from ..utils.logger import logger
import time
import bmesh
from .rigidbody_bone import RigidbodyBone
from ..utils import const
from . import g


class RigidbodyManager:
    def __init__(self, op_instance):
        self.op_instance = op_instance

        self.selected_rigidbody_bones = []
        self.rigidbody_bones = []

        self.update_selected_rigidbody_bones(is_update_prop=False)
        self.update_all_rigidbody_bones()

    def update_rigidbody_bones(self):
        self.update_selected_rigidbody_bones()
        self.update_all_rigidbody_bones()

    def update_selected_rigidbody_bones(self, is_update_prop=True):
        # 选中的
        selected_rigidbody_pose_bones = utils.get_selected_rigibody_pose_bones()
        self.selected_rigidbody_bones = []
        for pose_bone in selected_rigidbody_pose_bones:
            self.selected_rigidbody_bones.append(
                RigidbodyBone(self.op_instance, pose_bone)
            )

        # 更新设置面板
        self.update_rigidbody_setting_panel(is_update_prop=is_update_prop)

    def update_all_rigidbody_bones(self):
        # 全部的
        all_rigibody_pose_bones = utils.get_rigibody_pose_bones()
        self.rigidbody_bones = []
        for pose_bone in all_rigibody_pose_bones:
            rigidbody_bone = RigidbodyBone(self.op_instance, pose_bone)
            self.rigidbody_bones.append(rigidbody_bone)

    def get_active_rigidbody_bone(self):
        # 只能在姿态模式
        if utils.get_context_obj_mode() != "POSE":
            return None

        rigidbody_bone = None
        if len(self.selected_rigidbody_bones) == 0:
            return None

        rigidbody_bone = next(
            (
                rigidbody_bone
                for rigidbody_bone in self.selected_rigidbody_bones
                if rigidbody_bone.pose_bone == bpy.context.active_pose_bone
            ),
            None,
        )
        if not rigidbody_bone:
            rigidbody_bone = self.selected_rigidbody_bones[-1]

        return rigidbody_bone

    def update_rigidbody_setting_panel(self, is_update_prop=True):
        if not is_update_prop:
            return

        # 更新设置面板
        settings = utils.get_settings()
        g.rigidbody_bone_selected_num = len(self.selected_rigidbody_bones)

        rigidbody_bone = self.get_active_rigidbody_bone()
        if not rigidbody_bone:
            return None
        settings.pose_bone_name_para_from = rigidbody_bone.pose_bone.name
        rigidbody_data = rigidbody_bone.rigidbody.get_rigidbody_data()

        # 缓存当前刚体数据，用于预设的保存
        g.current_rigidbody_data = rigidbody_data.to_dict()

        utils.update_rigidbody_panel_setting_from_pose_bone_data(rigidbody_data)
