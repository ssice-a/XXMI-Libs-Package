import mathutils
import numpy as np
import copy
import bpy
from ..utils import utils
import time
from ..utils.logger import logger
from ..utils import const
from dataclasses import dataclass


class RigidbodyBone:
    def __init__(self, op_instance, pose_bone):
        self.pose_bone = pose_bone
        self.op_instance = op_instance

        self.is_selected = False

        self.rigidbody = Rigidbody(pose_bone)

    # def create_driver(self):
    #     # self.delete_driver()
    #     # 跳过kinematic骨骼
    #     if self.rigidbody.get_rigidbody_data()["type"] == "kinematic":
    #         return
    #     # return
    #     driver_name = utils.get_driver_name(self.pose_bone)
    #     if driver_name in bpy.data.objects:
    #         return

    #     # # 禁用已有约束
    #     # for constraint in self.pose_bone.constraints:
    #     #     constraint.influence = 0

    #     driver_obj = bpy.data.objects.new(driver_name, None)
    #     driver_obj.empty_display_type = "ARROWS"
    #     driver_obj.empty_display_size = 0.1
    #     driver_obj.rotation_mode = "QUATERNION"
    #     driver_obj.show_in_front = True
    #     driver_collection = utils.get_or_create_driver_collection()
    #     driver_collection.objects.link(driver_obj)
    #     driver_obj.hide_set(True)  # 显示隐藏要在link到viewlayer后才能调用，不然报错
    #     driver_obj.hide_viewport = True
    #     driver_obj[const.driver_flag_name] = True
    #     driver_obj[const.driver_armature_obj_name] = self.pose_bone.id_data.name
    #     driver_obj[const.driver_pose_bone_name] = self.pose_bone.name

    #     # driver_obj.location = utils.get_pose_bone_head(self.pose_bone)
    #     driver_obj.matrix_world = utils.get_pose_matrix(self.pose_bone, is_empty_obj=True)

    #     # bone track to rigid body, overwrite if exist
    #     constraint_name = const.driver_constraint_name
    #     for existing_constraint in self.pose_bone.constraints:
    #         if existing_constraint.name == constraint_name:
    #             self.pose_bone.constraints.remove(existing_constraint)
    #     constraint = self.pose_bone.constraints.new("COPY_TRANSFORMS")
    #     constraint.name = constraint_name
    #     constraint.target = driver_obj


# 还要删pose_bone的骨骼约束


class BoxShape:
    default_shape_data = {
        "type": "box",
        "length": 1,
        "width": 0.3,
        "depth": 0.3,
    }

    base_vert_coords = [
        [-1, -1, -1],
        [+1, -1, -1],
        [-1, +1, -1],
        [+1, +1, -1],
        [-1, -1, +1],
        [+1, -1, +1],
        [-1, +1, +1],
        [+1, +1, +1],
    ]

    edge_idxs = [
        (0, 1),
        (1, 3),
        (3, 2),
        (2, 0),
        (4, 5),
        (5, 7),
        (7, 6),
        (6, 4),
        (0, 4),
        (1, 5),
        (3, 7),
        (2, 6),
    ]

    face_idxs = [
        [1, 3, 7, 5],
        [0, 4, 6, 2],
        [4, 5, 7, 6],
        [0, 2, 3, 1],
        [3, 2, 6, 7],
        [0, 1, 5, 4],
    ]

    def __init__(self, pose_bone, shape_data):
        self.pose_bone = pose_bone
        self.shape_data = shape_data

    # 全局的
    def vert_coords(self, is_local=False, is_driver_coords=False):
        # 缩放
        transformed_vert_coords = np.array(self.base_vert_coords) * np.array(
            [
                self.width() / 2,
                self.depth() / 2,
                self.length() / 2,
            ]
        )
        if not is_local:
            # 变换
            if is_driver_coords:
                pose_matrix = utils.driver_get_pose_matrix(self.pose_bone)
            else:
                pose_matrix = utils.get_pose_matrix(
                    self.pose_bone,
                    is_scale=True,
                )

            for idx, coord in enumerate(transformed_vert_coords):
                vec = mathutils.Vector(coord)
                vec = pose_matrix @ vec
                transformed_vert_coords[idx] = vec

        return transformed_vert_coords.tolist()

    def width(self):
        width_factor = self.shape_data["width"]
        bone_length = self.pose_bone.length
        return bone_length * width_factor

    def length(self):
        length_factor = self.shape_data["length"]
        bone_length = self.pose_bone.length
        return bone_length * length_factor

    def depth(self):
        depth_factor = self.shape_data["depth"]
        bone_length = self.pose_bone.length
        return bone_length * depth_factor


class CapsuleShape:
    default_shape_data = {
        "type": "capsule",
        "length": 1,
        "radius": 0.2,
    }

    base_vert_coords = [
        (0.0, 0.707, 0.707),
        (0.0, 1.0, 0.0),
        (0.0, 0.707, -0.707),
        (0.612, 0.354, 0.707),
        (0.866, 0.5, 0.0),
        (0.612, 0.354, -0.707),
        (0.612, -0.354, 0.707),
        (0.866, -0.5, 0.0),
        (0.612, -0.354, -0.707),
        (-0.0, -0.707, 0.707),
        (-0.0, -1.0, 0.0),
        (-0.0, -0.707, -0.707),
        (0.0, 0.0, -1.0),
        (0.0, 0.0, 1.0),
        (-0.612, -0.354, 0.707),
        (-0.866, -0.5, 0.0),
        (-0.612, -0.354, -0.707),
        (-0.612, 0.354, 0.707),
        (-0.866, 0.5, 0.0),
        (-0.612, 0.354, -0.707),
        (0.0, 1.0, 0.0),
        (0.866, 0.5, 0.0),
        (0.866, -0.5, 0.0),
        (-0.0, -1.0, 0.0),
        (-0.866, -0.5, 0.0),
        (-0.866, 0.5, 0.0),
    ]
    edge_idxs = [
        (0, 20),
        (1, 2),
        (3, 21),
        (4, 5),
        (5, 2),
        (1, 4),
        (3, 0),
        (6, 22),
        (7, 8),
        (5, 8),
        (22, 21),
        (3, 6),
        (9, 23),
        (10, 11),
        (11, 12),
        (9, 6),
        (8, 11),
        (23, 22),
        (13, 14),
        (14, 24),
        (15, 16),
        (16, 11),
        (10, 15),
        (14, 9),
        (17, 25),
        (18, 19),
        (19, 16),
        (15, 18),
        (17, 14),
        (13, 0),
        (2, 12),
        (13, 3),
        (5, 12),
        (13, 6),
        (8, 12),
        (13, 9),
        (16, 12),
        (13, 17),
        (19, 12),
        (2, 19),
        (18, 1),
        (0, 17),
        (20, 21),
        (25, 20),
        (7, 4),
        (10, 7),
        (23, 24),
        (24, 25),
        (10, 23),
        (7, 22),
        (21, 4),
        (1, 20),
        (18, 25),
        (15, 24),
    ]
    face_idxs = [
        [2, 1, 4, 5],
        [0, 13, 3],
        [12, 2, 5],
        [20, 0, 3, 21],
        [12, 5, 8],
        [21, 3, 6, 22],
        [5, 4, 7, 8],
        [3, 13, 6],
        [6, 13, 9],
        [12, 8, 11],
        [22, 6, 9, 23],
        [8, 7, 10, 11],
        [11, 10, 15, 16],
        [9, 13, 14],
        [12, 11, 16],
        [23, 9, 14, 24],
        [16, 15, 18, 19],
        [14, 13, 17],
        [12, 16, 19],
        [24, 14, 17, 25],
        [19, 18, 1, 2],
        [17, 13, 0],
        [12, 19, 2],
        [25, 17, 0, 20],
        [22, 23, 10, 7],
        [21, 22, 7, 4],
        [4, 1, 20, 21],
        [1, 18, 25, 20],
        [18, 15, 24, 25],
        [15, 10, 23, 24],
    ]
    upper_idxs = [0, 3, 6, 9, 13, 14, 17, 20, 21, 22, 23, 24, 25]

    def __init__(self, pose_bone, shape_data):
        self.pose_bone = pose_bone
        self.shape_data = shape_data

    # 全局的
    def vert_coords(self, is_local=False, is_driver_coords=False):
        radius = self.radius()
        length = self.length()

        if radius * 2 > length:
            length = radius * 2

        # 应用radius
        transformed_vert_coords = [
            (vert[0] * radius, vert[1] * radius, vert[2] * radius)
            for vert in self.base_vert_coords
        ]

        transformed_vert_coords = [
            (
                (vert[0], vert[1], vert[2] + (length - radius * 2) / 2)
                if vert_idx in self.upper_idxs
                else (vert[0], vert[1], vert[2] - (length - radius * 2) / 2)
            )
            for vert_idx, vert in enumerate(transformed_vert_coords)
        ]

        if not is_local:
            # 变换
            if is_driver_coords:
                pose_matrix = utils.driver_get_pose_matrix(self.pose_bone)
            else:
                pose_matrix = utils.get_pose_matrix(
                    self.pose_bone,
                    is_scale=True,
                )

            for idx, coord in enumerate(transformed_vert_coords):
                vec = mathutils.Vector(coord)
                vec = pose_matrix @ vec
                transformed_vert_coords[idx] = vec

        return transformed_vert_coords

    def radius(self):
        radius_factor = self.shape_data["radius"]
        bone_length = self.pose_bone.length
        return bone_length * radius_factor

    def length(self):
        length_factor = self.shape_data["length"]
        bone_length = self.pose_bone.length
        return bone_length * length_factor


class MeshShape:
    def __init__(self, pose_bone, shape_data):
        self.pose_bone = pose_bone
        self.shape_data = shape_data

    def vert_coords(self, is_local=False, is_driver_coords=False):
        local_vert_coords = self.pose_bone[const.rigidbody_data_name]["shape"][
            "vert_coords"
        ]
        if is_local:
            return local_vert_coords
        else:
            # 变换
            if is_driver_coords:
                pose_matrix = utils.driver_get_pose_matrix(self.pose_bone)
            else:
                pose_matrix = utils.get_pose_matrix(
                    self.pose_bone,
                    is_scale=True,
                )

            global_vert_coords = [
                pose_matrix @ mathutils.Vector(vert_coord)
                for vert_coord in local_vert_coords
            ]
            return global_vert_coords

            # global_vert_coords = self.pose_bone[const.rigidbody_data_name]["shape"].get(
            #     "global_vert_coords"
            # )
            # if not global_vert_coords:
            #     global_vert_coords = self.update_global_vert_coords()
            # return global_vert_coords

    @property
    def face_idxs(self):
        return self.pose_bone[const.rigidbody_data_name]["shape"]["face_idxs"]

    @property
    def edge_idxs(self):
        return self.pose_bone[const.rigidbody_data_name]["shape"]["edge_idxs"]

    # def update_global_vert_coords(self):
    #     local_vert_coords = self.pose_bone[const.rigidbody_data_name]["shape"][
    #         "vert_coords"
    #     ]
    #     transform_matrix = utils.get_pose_matrix(self.pose_bone, is_scale=True)
    #     global_vert_coords = [
    #         transform_matrix @ mathutils.Vector(vert_coord)
    #         for vert_coord in local_vert_coords
    #     ]
    #     self.pose_bone[const.rigidbody_data_name]["shape"][
    #         "global_vert_coords"
    #     ] = global_vert_coords

    #     return global_vert_coords


class Rigidbody:
    MESH_TYPE = "mesh"
    BOX_TYPE = "box"
    CAPSULE_TYPE = "capsule"

    def __init__(self, pose_bone):
        self.pose_bone = pose_bone
        self._scaling_temp_shape_data = None

    def get_current_shape(self):
        rigidbody_data = self.get_rigidbody_data()
        shape_data = rigidbody_data["shape"]
        if shape_data["type"] == self.BOX_TYPE:
            return BoxShape(self.pose_bone, shape_data)
        elif shape_data["type"] == self.CAPSULE_TYPE:
            return CapsuleShape(self.pose_bone, shape_data)
        elif shape_data["type"] == self.MESH_TYPE:
            return MeshShape(self.pose_bone, shape_data)
        else:
            # 顺便清除数据
            del self.pose_bone[const.rigidbody_data_name]
            raise Exception("Invalid shape type")

    def vert_coords(self, is_local=False, is_driver_coords=False):
        return self.get_current_shape().vert_coords(
            is_local=is_local, is_driver_coords=is_driver_coords
        )

        # # 动态的，性能不好换成静态，不能换，因为要动画
        # return coords_original_to_pose_bone(
        #     self.get_current_shape().vert_coords(),
        #     self.pose_bone,
        # )

    @property
    def edge_idxs(self):
        shape = self.get_current_shape()
        return shape.edge_idxs

    @property
    def face_idxs(self):
        shape = self.get_current_shape()
        return shape.face_idxs

    @property
    def default_rigidbody_data(self):
        # 初始状态的默认shape
        # default_shape_data = BoxShape.default_shape_data
        default_shape_data = CapsuleShape.default_shape_data

        rigidbody_data = utils.get_default_base_rigidbody_data()
        rigidbody_data["shape"] = default_shape_data

        return rigidbody_data

    def flattened_edge_coords_for_draw(self):
        vert_coords = self.vert_coords(is_local=False, is_driver_coords=True)
        edges_coords = [
            (vert_coords[edge_idx[0]], vert_coords[edge_idx[1]])
            for edge_idx in self.edge_idxs
        ]
        return [coord for edge in edges_coords for coord in edge]

    def get_rigidbody_data(self, deepcopy=False):
        store = self.pose_bone.get(const.rigidbody_data_name)
        if not store:
            self.pose_bone[const.rigidbody_data_name] = self.default_rigidbody_data
            store = self.pose_bone[const.rigidbody_data_name]

        if deepcopy:
            return store.to_dict()
        else:
            return store

    def get_physx_shape_data(self):
        rigidbody_data = self.get_rigidbody_data(deepcopy=True)
        shape_data = rigidbody_data["shape"]
        bone_length = utils.get_pose_bone_length(self.pose_bone)
        if shape_data["type"] == self.MESH_TYPE:
            # keys_to_keep = ["type", "vert_coords"]
            # filtered_dict = {k: shape_data[k] for k in keys_to_keep if k in shape_data}

            # bug回顾,骨架缩放+自定义网格有问题,引擎获取数据的时候收到了骨架缩放的影响:①位置缩放了②0.5个骨骼长度偏移量也缩放了,改动思路:①修改pose_matrix,太复杂了,需要大量时间 ②修改physx获取顶点数据的地方,代价是增加一点点启动时间,因为这里仅仅启动调用
            # 这里是一个补救措施,送入引擎之前先缩放, 1.0.10
            scaled_coordinates = []
            scale_matrix = self.pose_bone.id_data.matrix_world.to_3x3()
            for coord in shape_data.get("vert_coords"):
                vec = mathutils.Vector(coord)
                scaled_vec = scale_matrix @ vec
                scaled_coordinates.append(list(scaled_vec))
            filtered_dict = {
                "type": shape_data.get("type"),
                "vert_coords": scaled_coordinates,
            }

            return filtered_dict
        elif shape_data["type"] == self.BOX_TYPE:
            shape_data["length"] *= bone_length
            shape_data["width"] *= bone_length
            shape_data["depth"] *= bone_length
            return shape_data

        elif shape_data["type"] == self.CAPSULE_TYPE:
            shape_data["length"] *= bone_length
            shape_data["radius"] *= bone_length

            return shape_data

    def set_temp_scaling_shape_data(self, scale_factor, axis_list):
        if not self._scaling_temp_shape_data:
            return

        current_shape_data = self.get_rigidbody_data()["shape"]

        y_scale_factor, x_scale_factor, z_scale_factor = 1, 1, 1

        if not axis_list:
            y_scale_factor, x_scale_factor, z_scale_factor = (
                scale_factor,
                scale_factor,
                scale_factor,
            )
        if "X" in axis_list:
            x_scale_factor = scale_factor
        if "Y" in axis_list:
            y_scale_factor = scale_factor
        if "Z" in axis_list:
            z_scale_factor = scale_factor

        if current_shape_data["type"] == "box":
            current_shape_data["length"] = (
                self._scaling_temp_shape_data["length"] * y_scale_factor
            )
            current_shape_data["width"] = (
                self._scaling_temp_shape_data["width"] * x_scale_factor
            )
            current_shape_data["depth"] = (
                self._scaling_temp_shape_data["depth"] * z_scale_factor
            )

        elif current_shape_data["type"] == "capsule":
            if x_scale_factor != 1:
                current_shape_data["radius"] = (
                    self._scaling_temp_shape_data["radius"] * x_scale_factor
                )
            if z_scale_factor != 1:
                current_shape_data["radius"] = (
                    self._scaling_temp_shape_data["radius"] * z_scale_factor
                )

            current_shape_data["length"] = (
                self._scaling_temp_shape_data["length"] * y_scale_factor
            )

        elif current_shape_data["type"] == "mesh":
            base_point_vector = mathutils.Vector((0, 0, 0))
            bone_matrix_world = (
                self.pose_bone.id_data.matrix_world @ self.pose_bone.matrix
            )

            scaled_vert_coords = []
            for coord in self._scaling_temp_shape_data["vert_coords"]:
                if axis_list:
                    scaled_vert = coord
                    for axis in axis_list:
                        vert_vec = mathutils.Vector(scaled_vert)
                        vert_to_base_vec = vert_vec - base_point_vector

                        axis_vector = None
                        if axis == "X":
                            axis_vector = bone_matrix_world.col[0].to_3d().normalized()
                        elif axis == "Y":
                            axis_vector = bone_matrix_world.col[1].to_3d().normalized()
                        elif axis == "Z":
                            axis_vector = bone_matrix_world.col[2].to_3d().normalized()
                        else:
                            continue

                        # 按轴
                        proj_on_axis = axis_vector * (vert_to_base_vec.dot(axis_vector))
                        perp_to_axis = vert_to_base_vec - proj_on_axis
                        scaled_proj_on_axis = proj_on_axis * scale_factor
                        scaled_vert = (
                            base_point_vector + scaled_proj_on_axis + perp_to_axis
                        )
                else:
                    vert_vec = mathutils.Vector(coord)
                    vert_to_base_vec = vert_vec - base_point_vector

                    # 按基准点
                    scaled_vert = base_point_vector + vert_to_base_vec * scale_factor

                scaled_vert_coords.append(scaled_vert)

            self.pose_bone[const.rigidbody_data_name]["shape"][
                "vert_coords"
            ] = scaled_vert_coords

        else:
            raise Exception(f"Unknown envelope: {current_shape_data['type']}")

    # def coords_original_to_pose_bone(coords, pose_bone):
    #     transform_matrix = utils.get_pose_matrix(pose_bone, is_scale=True)
    #     transformed_coords = [
    #         list(transform_matrix @ mathutils.Vector(vert_coord)) for vert_coord in coords
    #     ]
    #     return transformed_coords
