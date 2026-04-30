from __future__ import annotations
from . import op  # 用于IDE提示

from ..utils import const
import bpy
import bmesh
import mathutils
from ..utils import utils
from . import g
from ..utils.trans import t
from bpy_extras.view3d_utils import location_3d_to_region_2d
from .rigidbody_bone import Rigidbody, BoxShape, CapsuleShape


class RigidbodyShapeEditor:
    def __init__(self, op_instance: op.BoneXMainModalOperator):
        self.op_instance = op_instance

        # 缩放的参数
        self._scaling_axes = []
        self._scaling_factor = None
        self._scaling_base_co_2d = None
        self._scaling_base_distance = None

        # 记录armature_obj以便返回
        self._preview_pose_bone = None

    def clear_scaling_para(self):
        self._scaling_axes = []
        self._scaling_factor = None
        self._scaling_base_co_2d = None
        self._scaling_base_distance = None

        for (
            rigidbody_bone
        ) in self.op_instance.rigidbody_manager.selected_rigidbody_bones:
            rigidbody_bone._scaling_temp_shape_data = None

    def start_scaling_shape(self, context, event):
        self.clear_scaling_para()
        rigidbody_bones = self.op_instance.rigidbody_manager.selected_rigidbody_bones
        if not rigidbody_bones:
            utils.ShowMessageBox(t("no_rigidbody_bone_selected"))
            return

        selected_bone_center_coords = [
            selected_rigidbody_bone.pose_bone.id_data.matrix_world
            @ (
                (
                    selected_rigidbody_bone.pose_bone.head
                    + selected_rigidbody_bone.pose_bone.tail
                )
                / 2
            )
            for selected_rigidbody_bone in rigidbody_bones
        ]

        scaling_base_co_3d = sum(selected_bone_center_coords, mathutils.Vector()) / len(
            selected_bone_center_coords
        )
        self._scaling_base_co_2d = location_3d_to_region_2d(
            context.region, context.region_data, scaling_base_co_3d
        )

        # 理论上不会报错，但以防万一
        if not self._scaling_base_co_2d:
            self._scaling_base_co_2d = mathutils.Vector([1, 1, 1])

        scaling_start_mouse_co_2d = mathutils.Vector(
            [event.mouse_region_x, event.mouse_region_y]
        )

        self._scaling_base_distance = (
            scaling_start_mouse_co_2d - self._scaling_base_co_2d
        ).length

        self._scaling_factor = 1

        # 初始化缩放基准数据，结束后一定要置空
        for rigidbody_bone in rigidbody_bones:
            rigidbody_bone.rigidbody._scaling_temp_shape_data = (
                rigidbody_bone.rigidbody.get_rigidbody_data(deepcopy=True)
            )["shape"]

        g.status = g.SCALING_SHAPE

    def stop_scaling_shape(self, apply_flag):
        rigidbody_bones = self.op_instance.rigidbody_manager.selected_rigidbody_bones
        for rigidbody_bone in rigidbody_bones:
            if not apply_flag:
                rigidbody_bone.pose_bone[const.rigidbody_data_name][
                    "shape"
                ] = rigidbody_bone.rigidbody._scaling_temp_shape_data
            rigidbody_bone.rigidbody._scaling_temp_shape_data = None
        g.status = g.RUNNING

    def stop_editing_mesh(self):
        # 保存数据到pose_bone
        obj = bpy.context.active_object
        shape_data = utils.get_shape_data_from_active_obj(obj)
        transform_matrix = utils.get_pose_matrix(self._preview_pose_bone, is_scale=True)
        shape_data["vert_coords"] = [
            transform_matrix.inverted() @ mathutils.Vector(vert_coord)
            for vert_coord in shape_data["vert_coords"]
        ]
        self._preview_pose_bone[const.rigidbody_data_name]["shape"] = shape_data

        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")

        self._preview_pose_bone.id_data.select_set(True)
        bpy.context.view_layer.objects.active = self._preview_pose_bone.id_data
        bpy.ops.object.mode_set(mode="POSE")

        utils.clear_editing_obj()
        g.status = g.RUNNING

    def start_editing_mesh(self):
        rigidbody_bone = self.op_instance.rigidbody_manager.get_active_rigidbody_bone()
        if not rigidbody_bone:
            utils.ShowMessageBox(t("no_active_bone"))
            return
        utils.clear_editing_obj()

        vert_coords = rigidbody_bone.rigidbody.vert_coords(is_local=False)
        face_idxs = rigidbody_bone.rigidbody.face_idxs
        # transform_matrix = utils.get_pose_matrix(rigidbody_bone.pose_bone, is_scale=True)
        # vert_coords = [
        #     transform_matrix @ mathutils.Vector(vert_coord)
        #     for vert_coord in vert_coords
        # ]
        utils.create_editing_obj(vert_coords, face_idxs)

        obj = bpy.data.objects[const.editing_obj_name]
        bpy.ops.object.mode_set(mode="OBJECT")

        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")

        self._preview_pose_bone = rigidbody_bone.pose_bone
        g.status = g.EDITING_MESH

    def switch_shape(self):
        active_rigidbody_bone = (
            self.op_instance.rigidbody_manager.get_active_rigidbody_bone()
        )
        if not active_rigidbody_bone:
            utils.ShowMessageBox(t("no_active_bone"))
            return

        current_shape_data = active_rigidbody_bone.rigidbody.get_rigidbody_data(
            deepcopy=True
        )["shape"]
        current_shape_type = current_shape_data["type"]
        target_shape_data = {}
        if current_shape_type == Rigidbody.BOX_TYPE:
            target_shape_data = CapsuleShape.default_shape_data
        elif current_shape_type == Rigidbody.CAPSULE_TYPE:
            target_shape_data = BoxShape.default_shape_data
        elif current_shape_type == Rigidbody.MESH_TYPE:
            target_shape_data = BoxShape.default_shape_data
        else:
            raise Exception(f"Unknow shape type: {current_shape_type}")
        pass

        selected_rigidbody_bones = (
            self.op_instance.rigidbody_manager.selected_rigidbody_bones
        )
        for rigidbody_bone in selected_rigidbody_bones:
            rigidbody_bone.pose_bone[const.rigidbody_data_name][
                "shape"
            ] = target_shape_data


    def generate_rigidbody_by_weighted_mesh(self):
        selected_rigidbody_bones = (
            self.op_instance.rigidbody_manager.selected_rigidbody_bones
        )

        if len(selected_rigidbody_bones) == 0:
            return [t("no_rigidbody_bone_selected")]

        selected_pose_bones = [
            selected_rigidbody_bone.pose_bone for selected_rigidbody_bone in selected_rigidbody_bones]

        armature_obj = selected_rigidbody_bones[0].pose_bone.id_data
        mesh_objs = utils.get_mesh_objs_from_armature_obj(armature_obj)
        if not mesh_objs:
            return [t(f"{armature_obj.name} armature_has_no_bind_mesh")]

        # 1.记录obj->vert->pose_bone->weight
        obj_to_vert_to_pose_bone_to_weight = {}
        # 按mesh遍历，因为顶点多，很重
        for mesh_obj in mesh_objs:
            obj_to_vert_to_pose_bone_to_weight[mesh_obj] = {}

            for vert in mesh_obj.data.vertices:  # 遍历网格对象的所有顶点
                obj_to_vert_to_pose_bone_to_weight[mesh_obj][vert] = {}
                for group in vert.groups:  # 遍历该顶点所有顶点组,这里的group是VertexGroupElement，代表某顶点的权重，只有值和索引
                    if group.group < len(mesh_obj.vertex_groups):
                        group_name = mesh_obj.vertex_groups[group.group].name
                        for pose_bone in selected_pose_bones:
                            if group_name == pose_bone.name:
                                obj_to_vert_to_pose_bone_to_weight[mesh_obj][vert][pose_bone] = group.weight
                    else:
                        # 不知道为什么某些情况会超出范围，这里只能跳过
                        continue

        # 转为方便遍历的形式，一个顶点只对应一个pose_bone
        pose_bone_to_obj_to_verts = {}
        for obj, vert_to_pose_bone_to_weight in obj_to_vert_to_pose_bone_to_weight.items():
            for vert, pose_bone_to_weight in vert_to_pose_bone_to_weight.items():
                max_weight = 0
                max_pose_bone = None

                # 找到权重最大的pose_bone
                for pose_bone, weight in pose_bone_to_weight.items():
                    if weight > max_weight:
                        max_weight = weight
                        max_pose_bone = pose_bone

                if max_pose_bone is not None:
                    if max_pose_bone not in pose_bone_to_obj_to_verts:
                        pose_bone_to_obj_to_verts[max_pose_bone] = {}
                    if obj not in pose_bone_to_obj_to_verts[max_pose_bone]:
                        pose_bone_to_obj_to_verts[max_pose_bone][obj] = []
                    pose_bone_to_obj_to_verts[max_pose_bone][obj].append(vert)

        # obj_to_bm = {}
        # for mesh_obj in mesh_objs:
        #     # bmesh的创建也很重，只进行一次，并且确保索引一致
        #     bm = bmesh.new()
        #     bm.from_mesh(mesh_obj.data)  # 复制bm，不是引用，后面ops修改也不会影响引用

        #     # 仅将ngon转换为三角形
        #     ngons = [face for face in bm.faces if len(face.verts) > 4]
        #     if ngons:
        #         bmesh.ops.triangulate(bm, faces=ngons)

        #     obj_to_bm[mesh_obj] = bm

        msgs = []
        success_count = 0
        fail_count = 0
        # 开始赋予形状
        for pose_bone, obj_to_verts in pose_bone_to_obj_to_verts.items():
            # shape_data = {
            #     "type": "mesh",
            #     "vert_coords": [],
            #     "edge_idxs": [],
            #     "face_idxs": []
            # }

            pose_bone_vert_coords = []
            try:
                for mesh_obj, verts in obj_to_verts.items():
                    # bm = obj_to_bm[mesh_obj]

                    # 获取顶点坐标（世界空间）
                    vert_coords = [(mesh_obj.matrix_world @ vert.co)[:]
                                for vert in verts]


                    # # 创建顶点索引映射（基于当前 shape_data["vert_coords"] 的长度）
                    # # 真实顶点索引到本地顶点索引
                    # vert_index_map = {v.index: i + len(shape_data["vert_coords"])
                    #                 for i, v in enumerate(verts)}
                    
                    # # 获取边的索引（基于新的顶点索引映射）
                    # edge_idxs = [
                    #     (vert_index_map[edge.verts[0].index],
                    #     vert_index_map[edge.verts[1].index])
                    #     for edge in bm.edges
                    #     if edge.verts[0].index in vert_index_map and edge.verts[1].index in vert_index_map
                    # ]

                    # # 获取面的索引（基于新的顶点索引映射）
                    # face_idxs = [
                    #     [vert_index_map[face_vert.index] for face_vert in face.verts]
                    #     for face in bm.faces
                    #     if all(vert.index in vert_index_map for vert in face.verts)
                    # ]

                    # 将顶点坐标转换到骨骼空间
                    transform_matrix = utils.driver_get_pose_matrix(pose_bone)
                    vert_coords = [
                        (transform_matrix.inverted() @ mathutils.Vector(vert_coord))[:]
                        for vert_coord in vert_coords
                    ]

                    pose_bone_vert_coords.extend(vert_coords)

                    # # 将数据添加到 envelope_data
                    # shape_data["vert_coords"].extend(vert_coords)
                    # shape_data["edge_idxs"].extend(edge_idxs)
                    # shape_data["face_idxs"].extend(face_idxs)

                if len(vert_coords) == 0:
                    msgs.append(f"bone:{pose_bone.name} {t('bone_has_no_weighted_mesh')} ")
                    fail_count += 1
                    continue

            except Exception as e:
                msgs.append(f"bone:{pose_bone.name} failed, error:{str(e)}.")
                fail_count += 1

            # 获取凸包
            shape_data = utils.create_shape_data_from_vert_coords(pose_bone_vert_coords)
            if not shape_data:
                msgs.append(f"bone:{pose_bone.name} failed to create convex.")
                fail_count += 1
                continue

            # 收集完
            pose_bone[const.rigidbody_data_name]["shape"] = shape_data
            success_count += 1

        msgs.append(f"{success_count} success, {fail_count} fail.")
        return msgs