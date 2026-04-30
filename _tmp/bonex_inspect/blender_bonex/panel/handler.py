import bpy
import subprocess
from . import g
from ..utils.logger import logger
import json
from ..utils import const
import mathutils
from ..utils import utils
import math
import numpy as np
from ..utils.trans import t
import time
import os
import traceback
import functools

# from .rigidbody_bone import MeshRigidbody
from .rigidbody_bone import Rigidbody
import dataclasses

if bpy.app.version >= (5, 0, 0):
    from bpy_extras import anim_utils


def register_handlers():
    # if bpy.app.version < (3, 6, 1):
    #     # 这里不能弹窗，blender开启的时候处于的上下文，如果弹提示，会闪退
    #     # utils.ShowMessageBox(
    #     #     "Realtime simulation is not available below Blender 3.6.1", icon="ERROR"
    #     # )
    #     return

    if bpy.app.version < const.real_time_simulation_lowest_version:
        return

    if my_pre_animation_handler not in bpy.app.handlers.animation_playback_pre:
        bpy.app.handlers.animation_playback_pre.append(my_pre_animation_handler)

    if my_post_animation_handler not in bpy.app.handlers.animation_playback_post:
        bpy.app.handlers.animation_playback_post.append(my_post_animation_handler)

    if my_pre_frame_change_handler not in bpy.app.handlers.frame_change_pre:
        bpy.app.handlers.frame_change_pre.append(my_pre_frame_change_handler)

    if my_post_frame_change_handler not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(my_post_frame_change_handler)


def unregister_handlers():
    if bpy.app.version < const.real_time_simulation_lowest_version:
        return

    if my_pre_animation_handler in bpy.app.handlers.animation_playback_pre:
        bpy.app.handlers.animation_playback_pre.remove(my_pre_animation_handler)

    if my_post_animation_handler in bpy.app.handlers.animation_playback_post:
        bpy.app.handlers.animation_playback_post.remove(my_post_animation_handler)

    if my_pre_frame_change_handler in bpy.app.handlers.frame_change_pre:
        bpy.app.handlers.frame_change_pre.remove(my_pre_frame_change_handler)

    if my_post_frame_change_handler in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(my_post_frame_change_handler)


@utils.exception_handler(show_box=True)
@bpy.app.handlers.persistent
def my_pre_animation_handler(scene, depsgraph):
    settings = utils.get_settings()
    if settings.is_playback_simulate:
        logger.info("[BoneX] 开始动画播放处理，启动PhysX模拟")
        utils.log(t("animation_playback_start_physx"))
        start_physx_playback()


@utils.exception_handler(show_box=True)
@bpy.app.handlers.persistent
def my_post_animation_handler(scene, depsgraph):
    if not is_physx_running():
        return
    
    logger.info("[BoneX] 动画播放结束，停止PhysX模拟")
    utils.log(t("animation_playback_stop_physx"))
    stop_physx()

    if bpy.context.area:
        bpy.context.area.tag_redraw()

    # 停止动画时检查是否有关键帧数据，有就设置
    logger.debug("[BoneX] 检查并设置临时结果关键帧")
    set_keyframe_from_temp_result()


# 全局变量，用于记录上一次处理的帧，同时包含进程变量的id，防止和下一次执行混淆
last_processed_frame = None

# 这里判断是否在运行，在运行才接收数据K帧
@utils.exception_handler(show_box=False)
@bpy.app.handlers.persistent
def my_post_frame_change_handler(scene, depsgraph):
    if not is_physx_running():
        return
    
    # 获取当前帧号用于调试
    current_frame = bpy.context.scene.frame_current
    logger.debug(f"[BoneX] 帧变化处理 - 当前帧: {current_frame}")

    # 该处是为了处理多个视图层的时候，handler会多次执行，使用进程变量的id和上次处理的帧数进行判断
    # 一定要清空，不然连续播放的时候，还记录上一次的，这时候就会导致第一帧被跳过，然后报错帧不连续
    global last_processed_frame
    proc_var_id = id(g.physx_proc)
    last_processed_identity = f"{proc_var_id}_{current_frame}"
    if last_processed_identity == last_processed_frame:
        logger.debug(f"[BoneX] 跳过重复处理 - 帧ID: {last_processed_identity}")
        return
    last_processed_frame = last_processed_identity

    get_data_from_physx_and_update_back()


# 用于播放向physx更新
def get_data_from_physx_and_update_back():
    logger.debug("[BoneX] 开始与PhysX数据交换")

    # 获取当前场景帧的kinematic刚体,这一步的帧要准确,发送回physx
    kinematic_rigidbody_data = get_kenimatic_rigidbodys_data()
    current_keyframe = bpy.context.scene.frame_current
    force_field_data = get_force_field_data()

    next_frame_data = {
        "frame": current_keyframe,
        "kinematic_rigidbodys": kinematic_rigidbody_data,
        "force_field_data": force_field_data,
    }

    logger.debug(f"[BoneX] 发送帧数据到PhysX - 帧: {current_keyframe}, 运动学刚体数量: {len(kinematic_rigidbody_data)}")
    utils.log(t("send_frame_data_to_physx").format(frame=current_keyframe))

    print(json.dumps(next_frame_data), file=g.physx_proc.stdin, flush=True)

    try:
        start_time = time.time()
        while 1:
            # 死循环直至拿到数据
            if not is_physx_running():
                logger.warning("[BoneX] PhysX进程已停止，退出数据接收循环")
                return

            # 这行有阻塞死住的风险，因为C++那边如果没收到消息也会阻塞，所以要及时返回更新数据
            # 死阻塞情况，开启了手动模式，不需要返回消息就走完了程序
            # 测试C++抛出错误的情况
            # 读取line不是阻塞的，需要自己手动阻塞
            physx_output_data = get_physx_output_data()

            if not physx_output_data:
                continue

            # 读到有用的信息才更新，更新了信息C++才会进行下一帧模拟
            if physx_output_data.get("msg"):
                utils.log(t("physx_message").format(msg=physx_output_data['msg']))
                logger.debug(f"[BoneX] 收到PhysX消息: {physx_output_data['msg']}")
                continue

            logger.debug(f"[BoneX] 接收到PhysX帧数据: {physx_output_data.get('frame', 'unknown')}")
            break

        # output_data是上一帧的返回
        # frame_current本次需要给physx的更新数据

        # 开始播放的帧数是1则意味着输入physx的初始数据是第1帧的数据，第一个模拟得到的帧是第2帧
        # 如果开始播放的帧打有关键帧，则获取速度，如果无关键帧则打上初始关键帧
        # 第1帧获取初始数据送入physx，步进到第2帧
        current_keyframe = bpy.context.scene.frame_current
        physx_output_frame = physx_output_data["frame"]
        view_layers_count = len(bpy.context.scene.view_layers)
        # 有多个视图层的时候，这里的current_keyframe会永远比output慢一帧，不知道为什么，因此如果有多个视图层，则设置1的宽容度
        if current_keyframe != physx_output_frame:
            if view_layers_count == 1 or (
                view_layers_count > 1 and abs(current_keyframe - physx_output_frame) > 1
            ):
                raise Exception(
                    f"{t('playback_frame_discontinuous')}, frame err, current:{current_keyframe}, physx output:{physx_output_frame}, "
                )

        time_usage = round(time.time() - start_time, 3)
        utils.log(f"Blender got frame: {physx_output_frame}, time: {time_usage}s")

        # 播放的设置变换关键帧
        set_transform_from_data(
            physx_output_data,
            is_keyframe=utils.get_settings().is_playback_preview_set_keyframe,
        )

    except Exception as e:
        stop_physx()
        raise e


@utils.exception_handler
@bpy.app.handlers.persistent
def my_pre_frame_change_handler(scene, depsgraph):
    # print("pre帧", bpy.context.scene.frame_current)
    pass


def start_physx_playback():
    logger.info("[BoneX] 开始启动PhysX播放模式")

    if not os.path.exists(const.physx_executable):
        logger.error(f"[BoneX] PhysX可执行文件不存在: {const.physx_executable}")
        utils.ShowMessageBox(f"bonex executable file missed. [{const.physx_executable}]")
        return

    current_frame = bpy.context.scene.frame_current
    logger.debug(f"[BoneX] 当前帧: {current_frame}")

    # 确保之前的进程已停止
    stop_physx()

    settings = utils.get_settings()

    # 设置为播放每一帧
    bpy.context.scene.sync_mode = "NONE"
    logger.debug("[BoneX] 已设置场景同步模式为NONE")

    logger.info("[BoneX] 正在获取PhysX初始化数据...")
    initial_variables = get_physx_init_data(is_playback_enable=True, is_bake=False)

    if not initial_variables["rigidbodys"]:
        logger.warning("[BoneX] 没有找到刚体数据，无法开始模拟")
        utils.log(t("no_rigidbody_simulation_not_start"))
        utils.ShowMessageBox(t("no_rigidbody_simulation_not_start"))
        return

    rigidbody_count = len(initial_variables["rigidbodys"])
    joint_count = len(initial_variables["joints"])
    logger.info(f"[BoneX] 初始化数据: 刚体数量={rigidbody_count}, 关节数量={joint_count}")
    utils.log(f"Physx ready to start. Rigidbody: {rigidbody_count}, joint: {joint_count}")

    utils.log("start physx playback")
    logger.info("[BoneX] 开始PhysX播放进程")
    # command = [const.physx_executable]
    # if settings.is_debug_mode:
    #     command.append("--debug")
    # g.physx_proc = subprocess.Popen(
    #     command,
    #     stdin=subprocess.PIPE,
    #     stdout=subprocess.PIPE,
    #     stderr=subprocess.PIPE,
    #     text=True,
    # )

    g.physx_proc = utils.create_physx_process(is_bake=False)

    # proc之后的代码不能出错,否则C++收不到信息就不能返回信息，在update那里阻塞
    try:
        # 1.输入
        json_string = json.dumps(initial_variables)

        # print(111111111)
        # print(len(json_string))
        
        # logger.debug(f"init data: {json_string}")
        # 发送初始变量到 C++ 程序
        # print(json_string)
        print(json_string, file=g.physx_proc.stdin, flush=True)

    except Exception as e:
        stop_physx()
        raise e

    # # 因为捕获的是frame change事件，只有帧改变才能捕获，因此开始帧无法捕获，因此第一帧手动跳转，并且会自动触发frame change
    # # 如果开始帧比场景开始帧小的时候，就会跳到场景开始帧的下一帧，也不会经过开始帧
    utils.goto_frame(initial_variables["start_frame"])


def stop_physx():
    if g.physx_proc:
        logger.info("[BoneX] 正在停止PhysX进程...")
        utils.log(t("stopping_physx_process"))

        # C++无法捕获的立即终止进程
        try:
            g.physx_proc.kill()
            logger.debug("[BoneX] 已发送终止信号给PhysX进程")

            g.physx_proc.wait()  # 这一句阻塞至确保进程被终止
            logger.info("[BoneX] PhysX进程已成功终止")

        except Exception as e:
            logger.error(f"[BoneX] 停止PhysX进程时发生错误: {e}")

        finally:
            g.physx_proc = None
            g.tobe_update_kenimatic_pose_bones = []

            global last_processed_frame
            last_processed_frame = ""

            logger.debug("[BoneX] 已清理PhysX相关变量")

        utils.ShowMessageBox(t("bonex_simulation_stopped"))

        # 模拟结束时强制停止播放
        if bpy.context.screen and bpy.context.screen.is_animation_playing:
            logger.debug("[BoneX] 停止动画播放")
            bpy.ops.screen.animation_cancel(restore_frame=False)

    try:
        g.shm.close()
        logger.debug("[BoneX] 已关闭共享内存")
    except Exception as e:
        logger.debug(f"[BoneX] 关闭共享内存时出错（可忽略）: {e}")
        pass


def is_physx_running():
    if g.physx_proc:
        if g.physx_proc.poll() is None:
            return True
        else:
            # 这一句话虽然是读取，但是会给c++一个空的响应，为
            stdout, stderr = g.physx_proc.communicate()
            stop_physx()
            if stderr:
                logger.debug(f"Error: {stderr}")
                utils.log(f"physx error: {stderr}")
            return False
    else:
        return False


def get_physx_init_rigidbodys(start_frame, fps, is_inherit_linear_velocity=False):
    g.tobe_update_kenimatic_pose_bones = []
    rigidbodys = {}

    rigibody_pose_bones = utils.get_tobe_simulate_rigibody_pose_bones()
    if not rigibody_pose_bones:
        return {}

    # 三个顶点physx报错无法构成刚体，四个顶点physx有可能报错共面
    # 要在根源删除不可用的，后面有两个，一个rigidbody一个joint，如果只在rigidbody跳过会导致joint获取不到
    for pose_bone in rigibody_pose_bones[:]:  # 使用切片创建副本以避免迭代时修改列表
        rigidbody = Rigidbody(pose_bone)
        pose_bone_rigidbody_data = rigidbody.get_rigidbody_data(deepcopy=True)
        shape_data = rigidbody.get_physx_shape_data()   # 这里mesh只返回了vert_coords，1.0.20用了face idx报错了

        # 如果满足条件，删除当前元素，这里会导致潜在的删除问题，导致c++的.at()获取不到然后抛错误
        if shape_data["type"] == "mesh" and len(shape_data["vert_coords"]) < 4:
            rigibody_pose_bones.remove(pose_bone)  # 删除当前元素

    # # 确保mesh类型已经更新，这里主动删除，获取不到则自动更新
    # for pose_bone in rigibody_pose_bones:
    #     if pose_bone[const.rigidbody_data_name]["shape"] == "mesh":
    #         pose_bone[const.rigidbody_data_name]["shape"]["global_vert_coords"] = None

    # # 检查是不是四元数旋转，历史代码，之前在直接在骨骼上K帧，所以需要强行改为四元数
    # for pose_bone in rigibody_pose_bones:
    #     utils.set_pose_bone_rotation_mode(pose_bone)

    # # 获取初始速度 ,不用设置flag防止update触发，因为进程还未启动，没有达到触发条件
    # # 角速度方案不可行，旋转中心不一致，physx质心在骨骼尾，骨骼旋转中心，不匹配，但是只匹配线速度已足够
    # 一定是前两帧的速度，因为physx第一帧也是进行模拟的
    rigibody_pose_bone_prev_rotation_map = {}
    rigibody_pose_bone_prev_location_map = {}
    rigibody_pose_bone_linear_velocity_map = {}
    rigibody_pose_bone_angular_velocity_map = {}
    if is_inherit_linear_velocity:
        one_frame_time = 1 / fps
        utils.goto_frame(start_frame - 2)
        rigibody_pose_bone_prev_location_map = {
            pose_bone: utils.get_pose_bone_tail(pose_bone)
            for pose_bone in rigibody_pose_bones
        }
        # rigibody_pose_bone_prev_rotation_map = {
        #     pose_bone: utils.get_pose_bone_global_rotation(pose_bone)
        #     for pose_bone in rigibody_pose_bones
        # }
        utils.goto_frame(start_frame - 1)
        rigibody_pose_bone_linear_velocity_map = {
            pose_bone: (utils.get_pose_bone_tail(pose_bone) - prev_location)
            / one_frame_time
            for pose_bone, prev_location in rigibody_pose_bone_prev_location_map.items()
        }
        # rigibody_pose_bone_angular_velocity_map = {
        #     pose_bone: utils.calc_angular_velocity(
        #         prev_rotation,
        #         utils.get_pose_bone_global_rotation(pose_bone),
        #         one_frame_time,
        #     )
        #     for pose_bone, prev_rotation in rigibody_pose_bone_prev_rotation_map.items()
        # }

    for pose_bone in rigibody_pose_bones:
        rigidbody = Rigidbody(pose_bone)

        rigidbody_data = {}
        pose_bone_rigidbody_data = rigidbody.get_rigidbody_data(deepcopy=True)
        shape_data = rigidbody.get_physx_shape_data()

        rigidbody_data["shape"] = shape_data
        location = list(utils.get_pose_bone_head(pose_bone))
        rotation = list(utils.get_pose_bone_global_rotation(pose_bone))
        rigidbody_data["location"] = location
        rigidbody_data["rotation"] = rotation
        # rigidbody_data["bone_length"] = pose_bone.length
        # pose_bone.length是骨架空间下的长度，可能骨架有缩放，骨架的父级可能也有缩放
        rigidbody_data["bone_length"] = utils.get_pose_bone_length(pose_bone)
        # 设置初始速度
        if (
            rigibody_pose_bone_linear_velocity_map.get(pose_bone)
            and rigibody_pose_bone_linear_velocity_map[pose_bone].length != 0
        ):
            rigidbody_data["linear_velocity"] = list(
                rigibody_pose_bone_linear_velocity_map[pose_bone]
            )
        # if rigibody_pose_bone_angular_velocity_map[pose_bone].length != 0:
        #     rigidbody_data["angular_velocity"] = list(
        #         rigibody_pose_bone_angular_velocity_map[pose_bone]
        #     )

        # 全局的设置
        settings = utils.get_settings()
        rigidbody_data["position_iters"] = settings.scene_setting_position_iters
        rigidbody_data["velocity_iters"] = settings.scene_setting_velocity_iters

        # 只获取rigidbody的数据
        for field in dataclasses.fields(const.default_rigidbody_setting.__class__):
            field_breif_name = str(field.metadata)
            # 这里要get，因为用户可能会用更新前的参数，防止没有这个参数
            rigidbody_data[field_breif_name] = pose_bone_rigidbody_data.get(
                field_breif_name, field.default
            )

        identity = utils.get_pose_bone_rigidbody_identity(pose_bone)
        rigidbodys[identity] = rigidbody_data

        # 提前保存kinematic类型的pose_bone
        if rigidbody_data["type"] == "kinematic":
            g.tobe_update_kenimatic_pose_bones.append(pose_bone)

    # 遍历各个链的根骨骼父级，如果没有创建，需要创建并标识
    not_exist_parent_pose_bones = get_not_exist_parent_pose_bones(rigibody_pose_bones)
    for pose_bone in not_exist_parent_pose_bones:
        rigidbody_data = {}

        location = list(utils.get_pose_bone_head(pose_bone))
        rotation = list(utils.get_pose_bone_global_rotation(pose_bone))

        rigidbody_data["type"] = "kinematic"
        rigidbody_data["location"] = location
        rigidbody_data["rotation"] = rotation
        rigidbody_data["is_hidden"] = True

        identity = utils.get_pose_bone_rigidbody_identity(pose_bone)
        rigidbodys[identity] = rigidbody_data

        g.tobe_update_kenimatic_pose_bones.append(pose_bone)

    return rigidbodys


def get_physx_init_data(is_playback_enable=True, is_bake=False):
    settings = utils.get_settings()
    # 发送初始变量到 C++ 程序
    start_frame = utils.get_start_frame(is_playback=is_playback_enable)
    end_frame = utils.get_end_frame(is_playback=is_playback_enable)
    fps = settings.scene_setting_fps

    rigidbodys = get_physx_init_rigidbodys(
        start_frame, fps, is_inherit_linear_velocity=settings.is_inherit_linear_velocity
    )
    joints = get_physx_init_joints()

    initial_variables = {
        "rigidbodys": rigidbodys,
        "joints": joints,
        "scale": {"length": 1, "speed": 9.81},
        "sub_step_num": settings.scene_setting_sub_step_num,
        "gravity": settings.scene_setting_gravity,
        "fps": fps,
        "start_frame": start_frame,
        "end_frame": end_frame,
        "is_enable_ground": settings.scene_setting_is_enable_ground,
    }

    # 烘焙的话则获取完整的kinematic数据
    if is_bake:
        initial_variables["frame_data"] = {}
        for target_frame in range(start_frame, end_frame + 1):
            # 移动到目标帧数
            utils.goto_frame(target_frame)
            kenimatic_rigidbody_data = get_kenimatic_rigidbodys_data()
            force_field_data = get_force_field_data()

            initial_variables["frame_data"][str(target_frame)] = {
                "kinematic_rigidbodys": kenimatic_rigidbody_data,
                "force_field_data": force_field_data,
            }

    return initial_variables


def get_physx_init_joints():
    settings = utils.get_settings()

    physx_init_joints = {}
    rigibody_pose_bones = utils.get_tobe_simulate_rigibody_pose_bones()
    if not rigibody_pose_bones:
        return {}
    for pose_bone in rigibody_pose_bones:
        parent = pose_bone.parent
        if not parent:
            continue

        armature_obj = pose_bone.id_data

        # # 1.获取rest状态的局部相对位移
        actor0_anchor_location = utils.calc_actor0_anchor_location(parent, pose_bone)

        # # 2.获取rest状态的相对旋转
        relative_rotation = utils.calc_actor0_anchor_rotation(parent, pose_bone)

        # 添加joint，这里是基准信息，计算得来，下面的自定义信息，从面板得来
        joint_data = {
            "type": "D6",
            "actor0_id": utils.get_pose_bone_rigidbody_identity(parent),
            "actor0_anchor_location": actor0_anchor_location,
            "actor1_id": utils.get_pose_bone_rigidbody_identity(pose_bone),
            "actor1_anchor_location": [0, 0, 0],
            "relative_rotation": list(relative_rotation),
        }

        # 获取joint基准设置，并更新到字典里
        rigidbody = Rigidbody(pose_bone)
        pose_bone_data = rigidbody.get_rigidbody_data(deepcopy=True)
        # 只获取joint的数据
        for field in dataclasses.fields(const.default_joint_setting.__class__):
            field_breif_name = str(field.metadata)
            joint_data[field_breif_name] = pose_bone_data.get(field_breif_name, field.default)

        identity = f"{armature_obj.name}{const.identity_delimiter}{parent.name}{const.identity_delimiter}{pose_bone.name}"
        physx_init_joints[identity] = joint_data

    # 添加软连接
    utils.clean_soft_connection()

    # 遍历场景中所有的armature对象，获取其soft_connections
    for obj in bpy.context.view_layer.objects:
        if obj.type != "ARMATURE":
            continue

        armature_obj = obj
        soft_connections = utils.get_armature_soft_connections(armature_obj)

        for connection in soft_connections:
            bone0_name = connection.get("bone0")
            bone1_name = connection.get("bone1")
            stiffness = connection.get("stiffness", 0.0)
            damping = connection.get("damping", 0.0)

            # 检验数据有没有缺失
            if not bone0_name or not bone1_name:
                continue

            pose_bone0 = armature_obj.pose.bones.get(bone0_name)
            pose_bone1 = armature_obj.pose.bones.get(bone1_name)
            if not pose_bone0 or not pose_bone1:
                continue

            actor0_anchor_location = utils.calc_actor0_anchor_location(
                pose_bone0, pose_bone1
            )

            identity = f"{armature_obj.name}{const.identity_delimiter}{bone0_name}{const.identity_delimiter}{bone1_name}{const.identity_delimiter}soft_connection"
            physx_init_joints[identity] = {
                "type": "soft_connection",
                "actor0_id": utils.get_pose_bone_rigidbody_identity(pose_bone0),
                "actor0_anchor_location": actor0_anchor_location,
                "actor1_id": utils.get_pose_bone_rigidbody_identity(pose_bone1),
                "actor1_anchor_location": [0, 0, 0],
                "stiffness": stiffness,
                "damping": damping,
            }

    return physx_init_joints


def get_not_exist_parent_pose_bones(pose_bones):
    parent_pose_bones = []
    for pose_bone in pose_bones:
        parent_pose_bone = pose_bone.parent
        if not parent_pose_bone:
            continue

        if parent_pose_bone not in pose_bones:
            parent_pose_bones.append(parent_pose_bone)
    return parent_pose_bones


def set_keyframe_for_obj(obj, input_keyframe):
    obj.keyframe_insert(data_path="location", frame=input_keyframe)
    obj.keyframe_insert(data_path="rotation_quaternion", frame=input_keyframe)

# 仅用于bake，playback不用goto frame
def set_transform_from_datas(output_datas, is_keyframe):
    g.setting_keyframe_temp_pose_bones_result_data = {}

    for output_data in output_datas:
        physx_output_frame = output_data["frame"]
        utils.goto_frame(physx_output_frame)
        set_transform_from_data(output_data, is_keyframe=is_keyframe)

    set_keyframe_from_temp_result()


# def set_keyframe_from_temp_result():
#     try:
#         # 考虑过后不用batch，只有获取时才需要，这里直接应用即可
#         for (
#             pose_bone,
#             frame_location_pairs,
#         ) in g.setting_keyframe_temp_pose_bones_result_data.items():
#             add_pose_bone_location_rotation_keyframes_fast(
#                 pose_bone, frame_location_pairs
#             )

#         g.setting_keyframe_temp_pose_bones_result_data = {}
#     except Exception as e:
#         raise e
#     finally:
#         # 确保一定清空，不然每次结束都会走一遍
#         g.setting_keyframe_temp_pose_bones_result_data = {}


def set_keyframe_from_temp_result():
    try:
        # 考虑过后不用batch，只有获取时才需要，这里直接应用即可
        for (
            driver_obj,
            frame_location_pairs,
        ) in g.setting_keyframe_temp_pose_bones_result_data.items():
            add_object_location_rotation_keyframes_fast(
                driver_obj, frame_location_pairs
            )

        g.setting_keyframe_temp_pose_bones_result_data = {}
    except Exception as e:
        raise e
    finally:
        # 确保一定清空，不然每次结束都会走一遍
        g.setting_keyframe_temp_pose_bones_result_data = {}


# playback和bake共用的函数
def set_transform_from_data(output_data, is_keyframe=True):
    settings = utils.get_settings()
    initial_rotation = mathutils.Matrix(
        [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    ).to_quaternion()
    physx_output_frame = output_data["frame"]
    # physx返回的东西没有dynamic刚体的话，就是None，可能只送入了kinematic刚体
    if not output_data["rigidbodys"]:
        return
    for rigidbody_identity, rigidbody_data in output_data["rigidbodys"].items():
        splits = rigidbody_identity.split(const.identity_delimiter)
        obj_name = splits[0]
        bone_name = splits[1]
        armature_obj = bpy.context.view_layer.objects.get(obj_name)
        if not armature_obj:
            utils.log(f"no armature: {obj_name}")
            logger.debug(f"no armature: {obj_name}")
            continue
        pose_bone = armature_obj.pose.bones.get(bone_name)
        if not pose_bone:
            utils.log(f"no bone: {bone_name}")
            logger.debug(f"no bone: {bone_name}")
            continue

        # if rigidbody_data["location"][0] is None:
        #     print(rigidbody_identity)
        #     continue

        tartget_location = mathutils.Vector(rigidbody_data["location"])
        target_rotation = (
            mathutils.Quaternion(rigidbody_data["rotation"]) @ initial_rotation
        )

        driver_name = utils.get_driver_name(pose_bone)
        driver_obj = bpy.data.objects.get(driver_name)
        if not driver_obj:
            continue

        # 不管是normal还是fast都要设置，不然失效
        driver_obj.location = tartget_location
        driver_obj.rotation_quaternion = target_rotation

        # # 计算总旋转四元数
        # combined_rotation = target_rotation @ initial_rotation
        # # 创建位置矩阵
        # location_matrix = mathutils.Matrix.Translation(tartget_location)
        # # 创建旋转矩阵
        # rotation_matrix = combined_rotation.to_matrix().to_4x4()
        # # 合成全局变换矩阵
        # transform_matrix = location_matrix @ rotation_matrix
        # # 更新对象的matrix_world
        # driver_obj.matrix_world = transform_matrix

        if is_keyframe:
            if not g.setting_keyframe_temp_pose_bones_result_data.get(driver_obj):
                g.setting_keyframe_temp_pose_bones_result_data[driver_obj] = []
            g.setting_keyframe_temp_pose_bones_result_data[driver_obj].append(
                (
                    physx_output_frame,
                    tartget_location,
                    target_rotation,
                )
            )

            # if settings.set_keyframe_mode == "FAST":
            #     if not g.setting_keyframe_temp_pose_bones_result_data.get(driver_obj):
            #         g.setting_keyframe_temp_pose_bones_result_data[driver_obj] = []
            #     g.setting_keyframe_temp_pose_bones_result_data[driver_obj].append(
            #         (
            #             physx_output_frame,
            #             tartget_location,
            #             target_rotation,
            #         )
            #     )
            # elif settings.set_keyframe_mode == "NORMAL":
            #     set_keyframe_for_obj(driver_obj, physx_output_frame)
            # else:
            #     raise Exception(
            #         f"Unknow set keyframe mode: {settings.set_keyframe_mode}"
            #     )

    return

    # output_data是physx返回的数据，
    physx_output_frame = output_data["frame"]

    # 如果要打关键帧，则提前删除已存在的，并提前打上空关键帧，后面如果是active的刚体，则再附加打帧,方法不可行，如果已有关键帧，删除当前关键帧，位置和旋转就是中间值，而不是前值

    rigidbodys_batches = utils.batch_physx_rigidbody_data_by_depth(
        output_data["rigidbodys"]
    )
    pose_bone_keyframe_data = {}
    for rigidbodys in rigidbodys_batches:
        # 只在同一个batch更新
        bpy.context.view_layer.update()  # stupid thing
        for rigidbody_identity, rigidbody_data in rigidbodys.items():
            splits = rigidbody_identity.split(const.identity_delimiter)
            obj_name = splits[0]
            bone_name = splits[1]
            armature_obj = bpy.context.scene.objects.get(obj_name)
            if not armature_obj:
                utils.log(f"no armature: {obj_name}")
                logger.debug(f"no armature: {obj_name}")
                continue
            pose_bone = armature_obj.pose.bones.get(bone_name)
            if not pose_bone:
                utils.log(f"no bone: {bone_name}")
                logger.debug(f"no bone: {bone_name}")
                continue

            # 2.输出
            tartget_location = mathutils.Vector(rigidbody_data["location"])
            target_rotation = mathutils.Quaternion(rigidbody_data["rotation"])
            initial_rotation = mathutils.Matrix(
                [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
            ).to_quaternion()

            if pose_bone.parent:
                if not pose_bone.bone.use_connect:
                    pass
                    # 需要求的是骨骼的姿态位置相对于父级骨骼的姿态位置的相对位移，
                    # 两个全局位置可以求出全局位置的相对位移，并且附加上两个初始位置的相对位移，然后再应用上父级骨骼的局部坐标系旋转
                    # 初始相对位置需要使用rest位置求，并且父级骨骼的当前姿态可能会影响，考虑从根部求解并逐级应用
                    # pose_relative_location = (
                    #     pose_bone.parent.matrix.inverted() @ tartget_location
                    # )
                    # rest_relative_location = (
                    #     (
                    #         pose_bone.parent.bone.matrix_local.to_quaternion()
                    #         @ initial_rotation.inverted()
                    #     ).inverted()
                    #     @ (
                    #         utils.get_bone_head_from_pose_bone(pose_bone)
                    #         - utils.get_bone_head_from_pose_bone(pose_bone.parent)
                    #     )  # rest全局坐标系相对位移，左乘一个父骨骼全局坐标系的旋转四元数的逆，为父骨骼的坐标系的相对位移
                    #     @ initial_rotation.to_matrix()
                    # )
                    # # 当没有勾选local location的时候，这个成立，勾选后，按这个会沿着局部坐标轴位移，因此需要旋转
                    # pose_bone.location = pose_relative_location - rest_relative_location

                    # 勾选local_location，坐标系是当前骨骼的坐标系，不勾选坐标系为父级的坐标系，如果没有父级就是全局坐标系
                    utils.set_pose_bone_head_location(pose_bone, tartget_location)

                if pose_bone.bone.use_inherit_rotation:
                    # 仅对继承旋转有效，使用matrix是因为需要父级真实rest的矩阵，否则要一层一层迭代上去
                    pass
                    pose_bone.rotation_quaternion = (
                        pose_bone.bone.matrix.inverted().to_quaternion()
                        @ pose_bone.parent.matrix.inverted().to_quaternion()
                        @ (
                            armature_obj.matrix_world.to_quaternion().inverted()
                            @ target_rotation
                        )
                        @ initial_rotation
                    )

                else:
                    pose_bone.rotation_quaternion = (
                        pose_bone.bone.matrix_local.inverted().to_quaternion()
                        @ (
                            armature_obj.matrix_world.to_quaternion().inverted()
                            @ target_rotation
                        )
                        @ initial_rotation
                    )

            else:
                # # 如果有父级，matrix就是相对父级的变换
                # # matrix_local和matrix如果没有父级应该是一样的
                # pose_bone.location = (
                #     pose_bone.bone.matrix_local.inverted() @ tartget_location
                # )
                utils.set_pose_bone_head_location(pose_bone, tartget_location)

                pose_bone.rotation_quaternion = (
                    pose_bone.bone.matrix_local.inverted().to_quaternion()
                    @ (
                        armature_obj.matrix_world.to_quaternion().inverted()
                        @ target_rotation
                    )
                    @ initial_rotation
                )

            # if pose_bone.name == "b_8_4_st7tP31xRHdXNEie":
            #     bpy.context.scene.objects["Empty"].location = tartget_location
            #     bpy.context.scene.objects["Empty"].rotation_quaternion = target_rotation
            # set_keyframe_for_obj(bpy.context.scene.objects["Empty"], physx_output_frame)

            if is_keyframe:
                if settings.set_keyframe_mode == "FAST":
                    location, rotation_quaternion, _ = (
                        pose_bone.matrix_basis.decompose()
                    )
                    if not g.setting_keyframe_temp_pose_bones_result_data.get(
                        pose_bone
                    ):
                        g.setting_keyframe_temp_pose_bones_result_data[pose_bone] = []
                    g.setting_keyframe_temp_pose_bones_result_data[pose_bone].append(
                        (
                            physx_output_frame,
                            location,
                            rotation_quaternion,
                        )
                    )
                elif settings.set_keyframe_mode == "NORMAL":
                    set_keyframe_for_obj(pose_bone, physx_output_frame)
                else:
                    raise Exception(
                        f"Unknow set keyframe mode: {settings.set_keyframe_mode}"
                    )


# # 批量的话速度比ops快，但是会将已有的关键帧变成线性的
# def add_pose_bone_location_rotation_keyframes_fast(
#     pose_bone, frame_location_rotation_pairs
# ):
#     obj = pose_bone.id_data
#     obj_name = obj.name
#     bone_name = pose_bone.name

#     # 确保对象有动画数据和动作
#     if obj.animation_data is None:
#         obj.animation_data_create()
#     if obj.animation_data.action is None:
#         obj.animation_data.action = bpy.data.actions.new(name=f"{obj_name}_Action")

#     action = obj.animation_data.action

#     # 处理位置关键帧
#     for axis in range(3):  # X, Y, Z
#         path = f'pose.bones["{bone_name}"].location'
#         fcurve = action.fcurves.find(path, index=axis)
#         if fcurve is None:
#             fcurve = action.fcurves.new(data_path=path, index=axis)

#         # 创建关键帧字典：帧号 -> 关键帧值
#         keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
#         # 更新字典，优先考虑新的关键帧值
#         for frame, location, _ in frame_location_rotation_pairs:
#             keyframe_dict[frame] = location[axis]

#         # 准备扁平化的关键帧数据列表
#         keyframe_items = sorted(keyframe_dict.items())
#         keyframe_points = [item for pair in keyframe_items for item in pair]

#         # 更新F-Curve关键帧点
#         fcurve.keyframe_points.clear()
#         fcurve.keyframe_points.add(count=len(keyframe_items))
#         fcurve.keyframe_points.foreach_set("co", keyframe_points)
#         for keyframe in fcurve.keyframe_points:
#             keyframe.interpolation = "LINEAR"

#     # 处理旋转关键帧（类似位置关键帧的处理方式）
#     for axis in range(4):  # Quaternion W, X, Y, Z
#         path = f'pose.bones["{bone_name}"].rotation_quaternion'
#         fcurve = action.fcurves.find(path, index=axis)
#         if fcurve is None:
#             fcurve = action.fcurves.new(data_path=path, index=axis)

#         # 创建关键帧字典：帧号 -> 关键帧值
#         keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
#         # 更新字典，优先考虑新的关键帧值
#         for frame, _, rotation in frame_location_rotation_pairs:
#             keyframe_dict[frame] = rotation[axis]

#         # 准备扁平化的关键帧数据列表
#         keyframe_items = sorted(keyframe_dict.items())
#         keyframe_points = [item for pair in keyframe_items for item in pair]

#         # 更新F-Curve关键帧点
#         fcurve.keyframe_points.clear()
#         fcurve.keyframe_points.add(count=len(keyframe_items))
#         fcurve.keyframe_points.foreach_set("co", keyframe_points)
#         for keyframe in fcurve.keyframe_points:
#             keyframe.interpolation = "LINEAR"


# # 未知原因弃用
# def add_object_location_rotation_keyframes_fast(obj, frame_location_rotation_pairs):
#     obj_name = obj.name

#     # 确保对象有动画数据和动作
#     if obj.animation_data is None:
#         obj.animation_data_create()
#     if obj.animation_data.action is None:
#         obj.animation_data.action = bpy.data.actions.new(name=f"{obj_name}_Action")

#     action = obj.animation_data.action

#     # 处理位置关键帧
#     for axis in range(3):  # X, Y, Z axes
#         path = f"location"
#         fcurve = action.fcurves.find(path, index=axis)
#         if fcurve is None:
#             fcurve = action.fcurves.new(data_path=path, index=axis)

#         # 创建关键帧字典：帧号 -> 关键帧值
#         keyframe_dict = {
#             frame: location[axis]
#             for frame, location, _ in frame_location_rotation_pairs
#         }

#         # 更新F-Curve关键帧点
#         fcurve.keyframe_points.clear()
#         fcurve.keyframe_points.add(count=len(keyframe_dict))
#         fcurve.keyframe_points.foreach_set(
#             "co", [item for pair in sorted(keyframe_dict.items()) for item in pair]
#         )
#         for keyframe in fcurve.keyframe_points:
#             keyframe.interpolation = "LINEAR"

#     # 处理旋转关键帧（使用四元数）
#     for axis in range(4):  # Quaternion W, X, Y, Z axes
#         path = f"rotation_quaternion"
#         fcurve = action.fcurves.find(path, index=axis)
#         if fcurve is None:
#             fcurve = action.fcurves.new(data_path=path, index=axis)

#         # 创建关键帧字典：帧号 -> 关键帧值
#         keyframe_dict = {
#             frame: rotation[axis]
#             for frame, _, rotation in frame_location_rotation_pairs
#         }

#         # 更新F-Curve关键帧点
#         fcurve.keyframe_points.clear()
#         fcurve.keyframe_points.add(count=len(keyframe_dict))
#         fcurve.keyframe_points.foreach_set(
#             "co", [item for pair in sorted(keyframe_dict.items()) for item in pair]
#         )
#         for keyframe in fcurve.keyframe_points:
#             keyframe.interpolation = "LINEAR"


# def add_object_location_rotation_keyframes_fast_multiple_action(obj, frame_location_rotation_pairs):
#     obj_name = obj.name

#     # 没有动画数据则新建
#     if obj.animation_data is None:
#         obj.animation_data_create()
#     if obj.animation_data.action is None:
#         obj_action_name = f"{obj_name}_Action"

#         try:
#             # 有可能之前已经新建了，但是用户删除了，先删除再新建
#             exist_action = bpy.data.actions.get(obj_action_name)
#             if exist_action:
#                 bpy.data.actions.remove(exist_action)            
#         except:
#             pass

#         new_action = bpy.data.actions.new(name=obj_action_name)
#         obj.animation_data.action = new_action
        
#         # 4.4以后，创建关键帧非常复杂，涉及到actioin layer slot fcurve group ，新建action的时候，还要分配slot，还要绑定到action上
#         # https://developer.blender.org/docs/release_notes/4.4/python_api/#additions_1
#         if bpy.app.version >= (4, 4, 0):
#             #  这里仅仅是兼容性处理
#             slot = new_action.slots.new(id_type='OBJECT', name=obj_name)
#             obj.animation_data.action_slot = slot


#     action = obj.animation_data.action

#     for axis in range(3):
#         path = "location"
#         fcurve = action.fcurves.find(path, index=axis)
#         if fcurve is None:
#             fcurve = action.fcurves.new(data_path=path, index=axis)

#         # 创建帧和值的映射: frame number -> keyframe value
#         keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
#         # 从已有关键帧数据更新数据
#         for frame, location, _ in frame_location_rotation_pairs:
#             keyframe_dict[frame] = location[axis]

#         # Prepare flattened keyframe data list
#         keyframe_items = sorted(keyframe_dict.items())
#         keyframe_points = [item for pair in keyframe_items for item in pair]

#         # 设置关键帧
#         fcurve.keyframe_points.clear()
#         fcurve.keyframe_points.add(count=len(keyframe_items))
#         fcurve.keyframe_points.foreach_set("co", keyframe_points)
#         for keyframe in fcurve.keyframe_points:
#             keyframe.interpolation = "LINEAR"

#     # Handle rotation keyframes
#     for axis in range(4):
#         path = "rotation_quaternion"
#         fcurve = action.fcurves.find(path, index=axis)
#         if fcurve is None:
#             fcurve = action.fcurves.new(data_path=path, index=axis)

#         # Create a keyframe dictionary: frame number -> keyframe value
#         keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
#         # Update the dictionary with new keyframe values, prioritizing new ones
#         for frame, _, rotation in frame_location_rotation_pairs:
#             keyframe_dict[frame] = rotation[axis]

#         # Prepare flattened keyframe data list
#         keyframe_items = sorted(keyframe_dict.items())
#         keyframe_points = [item for pair in keyframe_items for item in pair]

#         # Update F-Curve keyframe points
#         fcurve.keyframe_points.clear()
#         fcurve.keyframe_points.add(count=len(keyframe_items))
#         fcurve.keyframe_points.foreach_set("co", keyframe_points)
#         for keyframe in fcurve.keyframe_points:
#             keyframe.interpolation = "LINEAR"


def add_object_location_rotation_keyframes_fast(obj, frame_location_rotation_pairs):
    """
    为对象添加位置和旋转关键帧
    兼容 Blender 4.3及以下、4.4-4.5、5.0及以上版本
    """
    obj_name = obj.name
    
    # 确保对象有动画数据
    if obj.animation_data is None:
        obj.animation_data_create()
    
    # 根据版本处理 action 和 slot
    if bpy.app.version >= (5, 0, 0):
        # 5.0+ 使用共享 action
        action = bpy.data.actions.get(const.addon_prefix)
        if not action:
            action = bpy.data.actions.new(name=const.addon_prefix)
        
        obj.animation_data.action = action
        
        action_slot = action.slots.get(f"OB{obj_name}")
        if not action_slot:
            action_slot = action.slots.new(id_type='OBJECT', name=obj_name)
        obj.animation_data.action_slot = action_slot
        
    elif bpy.app.version >= (4, 4, 0):
        # 4.4-4.5 每个对象独立 action
        action_name = f"{obj_name}_Action"
        action = bpy.data.actions.get(action_name)
        if not action:
            action = bpy.data.actions.new(name=action_name)
        
        obj.animation_data.action = action
        
        action_slot = action.slots.get(f"OB{obj_name}")
        if not action_slot:
            action_slot = action.slots.new(id_type='OBJECT', name=obj_name)
        obj.animation_data.action_slot = action_slot
        
    else:
        # 4.3及以下 传统方式
        action_name = f"{obj_name}_Action"
        if not obj.animation_data.action or obj.animation_data.action.name != action_name:
            action = bpy.data.actions.get(action_name)
            if not action:
                action = bpy.data.actions.new(name=action_name)
            obj.animation_data.action = action
        else:
            action = obj.animation_data.action
    
    # 获取或创建 F-Curve 的辅助函数
    def get_fcurve(path, axis):
        if bpy.app.version >= (5, 0, 0):
            channelbag = anim_utils.action_ensure_channelbag_for_slot(action, action_slot)
            return channelbag.fcurves.ensure(path, index=axis, group_name="bonex_group")
        else:
            fcurve = action.fcurves.find(path, index=axis)
            return fcurve or action.fcurves.new(data_path=path, index=axis)
    
    # 批量设置关键帧的辅助函数
    def set_keyframes(fcurve, keyframe_dict):
        keyframe_items = sorted(keyframe_dict.items())
        keyframe_points = [item for pair in keyframe_items for item in pair]
        
        fcurve.keyframe_points.clear()
        fcurve.keyframe_points.add(count=len(keyframe_items))
        fcurve.keyframe_points.foreach_set("co", keyframe_points)
        for kp in fcurve.keyframe_points:
            kp.interpolation = "LINEAR"
    
    # 处理位置关键帧
    for axis in range(3):
        fcurve = get_fcurve("location", axis)
        keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
        for frame, location, _ in frame_location_rotation_pairs:
            keyframe_dict[frame] = location[axis]
        set_keyframes(fcurve, keyframe_dict)
    
    # 处理旋转关键帧
    for axis in range(4):
        fcurve = get_fcurve("rotation_quaternion", axis)
        keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
        for frame, _, rotation in frame_location_rotation_pairs:
            keyframe_dict[frame] = rotation[axis]
        set_keyframes(fcurve, keyframe_dict)


def add_object_location_rotation_keyframes_fast_tradition(obj, frame_location_rotation_pairs):
    obj_name = obj.name

    # 没有动画数据则新建
    if obj.animation_data is None:
        obj.animation_data_create()
    if obj.animation_data.action is None:
        obj_action_name = f"{obj_name}_Action"

        try:
            # 有可能之前已经新建了，但是用户删除了，先删除再新建
            exist_action = bpy.data.actions.get(obj_action_name)
            if exist_action:
                bpy.data.actions.remove(exist_action)            
        except:
            pass

        new_action = bpy.data.actions.new(name=obj_action_name)
        obj.animation_data.action = new_action
        
        # 4.4以后，创建关键帧非常复杂，涉及到actioin layer slot fcurve group ，新建action的时候，还要分配slot，还要绑定到action上
        # https://developer.blender.org/docs/release_notes/4.4/python_api/#additions_1
        if bpy.app.version >= (4, 4, 0):
            #  这里仅仅是兼容性处理
            slot = new_action.slots.new(id_type='OBJECT', name=obj_name)
            obj.animation_data.action_slot = slot


    action = obj.animation_data.action

    for axis in range(3):
        path = "location"
        fcurve = action.fcurves.find(path, index=axis)
        if fcurve is None:
            fcurve = action.fcurves.new(data_path=path, index=axis)

        # 创建帧和值的映射: frame number -> keyframe value
        keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
        # 从已有关键帧数据更新数据
        for frame, location, _ in frame_location_rotation_pairs:
            keyframe_dict[frame] = location[axis]

        # Prepare flattened keyframe data list
        keyframe_items = sorted(keyframe_dict.items())
        keyframe_points = [item for pair in keyframe_items for item in pair]

        # 设置关键帧
        fcurve.keyframe_points.clear()
        fcurve.keyframe_points.add(count=len(keyframe_items))
        fcurve.keyframe_points.foreach_set("co", keyframe_points)
        for keyframe in fcurve.keyframe_points:
            keyframe.interpolation = "LINEAR"

    # Handle rotation keyframes
    for axis in range(4):
        path = "rotation_quaternion"
        fcurve = action.fcurves.find(path, index=axis)
        if fcurve is None:
            fcurve = action.fcurves.new(data_path=path, index=axis)

        # Create a keyframe dictionary: frame number -> keyframe value
        keyframe_dict = {kp.co.x: kp.co.y for kp in fcurve.keyframe_points}
        # Update the dictionary with new keyframe values, prioritizing new ones
        for frame, _, rotation in frame_location_rotation_pairs:
            keyframe_dict[frame] = rotation[axis]

        # Prepare flattened keyframe data list
        keyframe_items = sorted(keyframe_dict.items())
        keyframe_points = [item for pair in keyframe_items for item in pair]

        # Update F-Curve keyframe points
        fcurve.keyframe_points.clear()
        fcurve.keyframe_points.add(count=len(keyframe_items))
        fcurve.keyframe_points.foreach_set("co", keyframe_points)
        for keyframe in fcurve.keyframe_points:
            keyframe.interpolation = "LINEAR"


def get_kenimatic_rigidbodys_data():
    kinematic_rigidbodys_data = {}
    rigibody_pose_bones = g.tobe_update_kenimatic_pose_bones
    for pose_bone in rigibody_pose_bones:
        single_kinematic_rigidbody_data = {
            "location": list(utils.get_pose_bone_head(pose_bone)),
            "rotation": list(utils.get_pose_bone_global_rotation(pose_bone)),
        }
        identity = utils.get_pose_bone_rigidbody_identity(pose_bone)
        kinematic_rigidbodys_data[identity] = single_kinematic_rigidbody_data

    return kinematic_rigidbodys_data


def get_force_field_data():
    settings = utils.get_settings()
    force_field_vector = mathutils.Vector((0, 0, 0))

    force_field_rows = settings.force_field_rows
    for force_field_row in force_field_rows:
        if not force_field_row.obj:
            continue
        obj = bpy.context.view_layer.objects.get(force_field_row.obj.name)
        if not obj:
            continue

        # 从对象的世界变换矩阵中提取Z轴方向的单位向量
        z_axis_unit_vector = obj.matrix_world.to_3x3().col[2].normalized()
        z_scale = obj.scale[2]
        vector = z_axis_unit_vector * abs(z_scale) * force_field_row.base_factor

        force_field_vector += vector

    return list(force_field_vector)


def start_physx_bake():
    if not os.path.exists(const.physx_executable):
        utils.ShowMessageBox(f"bonex executable file missed. [{const.physx_executable}]")
        return

    stop_physx()
    initial_data = get_physx_init_data(is_playback_enable=False, is_bake=True)
    json_string = json.dumps(initial_data)
    settings = utils.get_settings()

    if not initial_data["rigidbodys"]:
        utils.log(t("no_rigidbody_simulation_not_start"))
        utils.ShowMessageBox(t("no_rigidbody_simulation_not_start"))
        return

    # utils.log("start physx bake")
    # logger.debug("start bake proccess")
    # command = [const.physx_executable, "--bake"]
    # if settings.is_debug_mode:
    #     command.append("--debug")
    # # 进程，启动！不要给shell=True，不然kill不掉
    # g.physx_proc = subprocess.Popen(
    #     command,
    #     stdin=subprocess.PIPE,
    #     stdout=subprocess.PIPE,
    #     stderr=subprocess.PIPE,
    #     text=True,
    # )
    g.physx_proc = utils.create_physx_process(is_bake=True)

    # 发送初始变量到 C++ 程序
    print(json_string, file=g.physx_proc.stdin, flush=True)


def get_physx_output_data():
    physx_output_data = {}
    if is_physx_running():
        physx_output_string = g.physx_proc.stdout.readline().strip()

        if not physx_output_string:
            return physx_output_data

        try:
            physx_output_data = json.loads(physx_output_string)
            if not isinstance(physx_output_data, dict):
                raise ValueError("not dict")
        except:
            return {"msg": physx_output_string}

    return physx_output_data
