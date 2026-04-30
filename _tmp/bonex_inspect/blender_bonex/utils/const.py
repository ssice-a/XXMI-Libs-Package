from dataclasses import dataclass, field, fields
import os
import bpy

root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
preset_dir = os.path.join(root_dir, "preset")

# physx_executable = r"E:\blender\BLENDER\physx\x64\Debug\physx.exe"
physx_executable = r"E:\blender\BLENDER\physx\x64\Release\physx.exe"

panel_tag_name = "BoneX"
addon_prefix = "bonex"
editing_obj_name = "BoneXTemp"

identity_delimiter = "_&@&_"

rigidbody_data_name = "bonex_data"
bonex_enable_name = "bonex_enable"
is_rigidbody_groupd_changed_name = "bonex_is_rigidbody_groupd_changed"
soft_connections_key = "soft_connections"

main_collection_name = "bonex"
driver_collection_name = "driver"

driver_constraint_name = "bonex_driver"
driver_location_limit_constraint_name = "bonex_driver_location_limit"
driver_angle_limit_constraint_name = "bonex_driver_angle_limit"
# soft_connection_name = "bonex_soft_connection"

driver_flag_name = "is_bonex_driver"
driver_armature_obj_name = "bonex_driver_armature_obj_name"
driver_pose_bone_name = "bonex_driver_pose_bone_name"

default_sub_step_num = 1
default_gravity = -9.81
default_fps = 24
default_position_iters = 255
default_velocity_iters = 255
default_is_enable_ground = False
default_threads_num = max(int(os.cpu_count() / 2), 2)

default_dynamic_rigidbody_group_layers = [False, True] + [False] * 14
default_dynamic_rigidbody_collision_group_layers = [True, False] + [True] * 14
default_kinematic_rigidbody_group_layers = [True] + [False] * 15
default_kinematic_rigidbody_collision_group_layers = [True] * 16


@dataclass(frozen=True)
class DefaultRigidbodySetting:
    rigidbody_setting_type: str = field(default="dynamic", metadata="type")
    rigidbody_setting_centroid: str = field(default="mid_of_bone", metadata="centroid")
    rigidbody_setting_mass: float = field(default=5.0, metadata="mass")
    rigidbody_setting_damping: float = field(default=1, metadata="damping")
    rigidbody_setting_static_friction_coefficient: float = field(
        default=0, metadata="static_friction_coefficient"
    )
    rigidbody_setting_dynamic_friction_coefficient: float = field(
        default=0, metadata="dynamic_friction_coefficient"
    )
    rigidbody_setting_bounce_coefficient: float = field(
        default=0, metadata="bounce_coefficient"
    )
    rigidbody_setting_group_layers: list = field(
        default_factory=lambda: default_dynamic_rigidbody_group_layers,
        metadata="group_layers",
    )
    rigidbody_setting_collision_group_layers: list = field(
        default_factory=lambda: default_dynamic_rigidbody_collision_group_layers,
        metadata="collision_group_layers",
    )
    # rigidbody_setting_is_ccd: bool = field(default=False, metadata="is_ccd")
    rigidbody_setting_has_gravity: bool = field(default=True, metadata="has_gravity")


default_rigidbody_setting = DefaultRigidbodySetting()


@dataclass(frozen=True)
class DefaultJointSetting:
    joint_setting_is_collide_with_neighbor: bool = field(default=False, metadata="is_collide_with_neighbor")

    joint_setting_angle_stiffness: float = field(
        default=200, metadata="joint_angle_stiffness"
    )
    joint_setting_angle_damping: float = field(
        default=0, metadata="joint_angle_damping"
    )
    joint_setting_x_angle_limit: float = field(
        default=90, metadata="joint_x_angle_limit"
    )
    joint_setting_y_angle_limit: float = field(
        default=0, metadata="joint_y_angle_limit"
    )
    joint_setting_z_angle_limit: float = field(
        default=90, metadata="joint_z_angle_limit"
    )

    joint_setting_x_linear_limit_upper: float = field(
        default=0, metadata="joint_x_distance_limit_upper"
    )
    joint_setting_x_linear_limit_lower: float = field(
        default=0, metadata="joint_x_distance_limit_lower"
    )
    joint_setting_y_linear_limit_upper: float = field(
        default=0, metadata="joint_y_distance_limit_upper"
    )
    joint_setting_y_linear_limit_lower: float = field(
        default=0, metadata="joint_y_distance_limit_lower"
    )
    joint_setting_z_linear_limit_upper: float = field(
        default=0, metadata="joint_z_distance_limit_upper"
    )
    joint_setting_z_linear_limit_lower: float = field(
        default=0, metadata="joint_z_distance_limit_lower"
    )


default_joint_setting = DefaultJointSetting()


real_time_simulation_lowest_version = (3, 6, 1)


def get_metadata_for_field(dataclass_type, field_name):
    for field in fields(dataclass_type):
        if field.name == field_name:
            return field.metadata
    return None


current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.dirname(current_dir)
physx_executable = os.path.join(root_dir, "physx", "physx.exe")

current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.dirname(current_dir)
physx_executable = (lambda: os.path.join(root_dir, "physx", "physx.exe") if not bpy.app.debug else r"E:\blender\BLENDER\插件\blender-BoneX\build\physx\physx.exe")()

current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.dirname(current_dir)
physx_executable = os.path.join(root_dir, "physx", "physx.exe")
