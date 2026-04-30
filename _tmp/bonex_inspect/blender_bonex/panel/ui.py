import bpy
from . import op
from ..utils.trans import t
from . import g
from ..utils import utils, const
from .rigidbody_bone import Rigidbody, RigidbodyBone
from ..utils.logger import logger
from . import handler


def on_update_is_playback_simulate(self, context):
    # 校验is_playback_simulate，避免程序修改值进入死循环
    if (bpy.app.version < (3, 6, 1)) and self.is_playback_simulate == True:
        # 这里弹窗相当于阻塞ui，即使弹窗消失,鼠标移动到checkbox上会勾选，需要修复，这里的self无法使用report
        utils.ShowMessageBox(
            "Realtime simulation is not available below Blender 3.6.1", icon="ERROR"
        )

        self.is_playback_simulate = False


class BoneXRigidbodyModifyPanel(bpy.types.Panel):
    bl_label = t("rigidbody_modify")
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_RIGIDBODY_PANEL"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_order = 2

    bl_category = const.panel_tag_name

    def draw(self, context):
        settings = utils.get_settings()
        layout = self.layout
        if g.status != g.STOPPED:
            layout.row().operator(
                op.BoneXMainModalOperator.bl_idname, text=t("stop"), icon="PANEL_CLOSE"
            )

        else:
            row = layout.row()
            row.operator(
                op.BoneXMainModalOperator.bl_idname,
                text=t("start_modify"),
                icon="MESH_CUBE",
            )
            row.enabled = utils.is_valid_start()

        if g.status != g.STOPPED:
            layout.row().prop(
                utils.get_settings(),
                "shape_refresh_interval",
                text=t("shape_refresh_interval"),
            )

        if g.rigidbody_bone_selected_num == 0:
            layout.row().label(text=t("no_rigidbody_bone_selected"))
        if g.status != g.STOPPED and g.rigidbody_bone_selected_num > 0:
            layout.row().label(
                text=f'{t("selected_rigidbody")}: {g.rigidbody_bone_selected_num}'
            )
            layout.row().label(
                text=f'{t("para_from")}: {settings.pose_bone_name_para_from}'
            )

            preset_row = layout.row()
            col1 = preset_row.column()
            col2 = preset_row.column()
            col3 = preset_row.column()
            col4 = preset_row.column()
            col5 = preset_row.column()
            col1.scale_x = 8
            col2.scale_x = 1
            col3.scale_x = 1
            col4.scale_x = 1
            col5.scale_x = 1
            col1.label(text=f"{t('preset')}: ")
            col2.operator(
                op.BoneXApplyRigidbodyPresetOperator.bl_idname,
                text="",
                icon="CHECKMARK",
            )
            col3.operator(
                op.BoneXAddRigidbodyPresetOperator.bl_idname,
                text="",
                icon="ADD",
            )
            col4.operator(
                op.BoneXDeleteRigidbodyPresetOperator.bl_idname,
                text="",
                icon="PANEL_CLOSE",
            )
            col5.operator(
                op.BoneXSaveRigidbodyPresetOperator.bl_idname,
                text="",
                icon="DISK_DRIVE",
            )

            # row = layout.row()
            # row.operator(
            #     f"{const.addon_prefix}.apply_rigidbody_setting", icon="GREASEPENCIL"
            # )
            # row.scale_y = 2

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="CON_ARMATURE")


class BoneXRigidbodySettingPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_parent_id = "VIEW3D_PT_OIMOYU_BONEX_RIGIDBODY_PANEL"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_RIGIDBODY_SETTING_PANEL"
    bl_label = t("rigidbody_setting")

    @classmethod
    def poll(cls, context):
        return g.status != g.STOPPED

    def draw(self, context):
        settings = utils.get_settings()
        layout = self.layout
        if g.rigidbody_bone_selected_num == 0:
            layout.row().label(text=t("no_rigidbody_bone_selected"))
            return

        layout.row().prop(
            utils.get_settings(),
            "rigidbody_setting_type",
            expand=True,
        )

        if utils.get_settings().rigidbody_setting_type != "kinematic":
            layout.row().prop(
                utils.get_settings(), "rigidbody_setting_mass", text=t("mass")
            )
            layout.row().prop(
                utils.get_settings(), "rigidbody_setting_damping", text=t("damping")
            )

        layout.row().prop(
            utils.get_settings(),
            "rigidbody_setting_static_friction_coefficient",
            text=t("static_friction_coefficient"),
        )
        layout.row().prop(
            utils.get_settings(),
            "rigidbody_setting_dynamic_friction_coefficient",
            text=t("dynamic_friction_coefficient"),
        )
        layout.row().prop(
            utils.get_settings(),
            "rigidbody_setting_bounce_coefficient",
            text=t("bounce_coefficient"),
        )

        if utils.get_settings().rigidbody_setting_type != "kinematic":
            layout.row().prop(
                utils.get_settings(),
                "rigidbody_setting_centroid",
                expand=False,
            )
            layout.row().prop(settings, "rigidbody_setting_has_gravity")

        rigidbody_group_col = layout.column(align=True)
        rigidbody_group_box = rigidbody_group_col.box()
        rigidbody_group_box.label(text=t("rigidbody_group"))
        # 创建两行布尔值按钮，每行八个
        for i in range(2):
            row = rigidbody_group_box.row()
            for j in range(8):
                # 这里使用 layer_index 计算当前布尔值在数组中的位置
                layer_index = i * 8 + j
                row.prop(
                    utils.get_settings(),
                    "rigidbody_setting_group_layers",
                    index=layer_index,
                    toggle=True,
                    text="",
                )

        collision_group_col = layout.column(align=True)
        collision_group_box = collision_group_col.box()
        collision_group_box.label(text=t("collision_group"))
        for i in range(2):
            row = collision_group_box.row()
            for j in range(8):
                # 这里使用 layer_index 计算当前布尔值在数组中的位置
                layer_index = i * 8 + j
                row.prop(
                    utils.get_settings(),
                    "rigidbody_setting_collision_group_layers",
                    index=layer_index,
                    toggle=True,
                    text="",
                )
        # layout.row().prop(settings, "rigidbody_setting_is_ccd")

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="MATCUBE")


class BoneXJointSettingPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_parent_id = "VIEW3D_PT_OIMOYU_BONEX_RIGIDBODY_PANEL"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_JOINT_SETTING_PANEL"
    bl_label = t("joint_setting")

    @classmethod
    def poll(cls, context):
        return g.status != g.STOPPED

    def draw(self, context):
        settings = utils.get_settings()
        layout = self.layout
        if g.rigidbody_bone_selected_num == 0:
            layout.row().label(text=t("no_rigidbody_bone_selected"))
            return
        
        layout.row().prop(settings, "joint_setting_is_collide_with_neighbor")

        layout.row().prop(settings, "joint_setting_angle_stiffness")
        layout.row().prop(settings, "joint_setting_angle_damping")
        box = layout.box()
        box.label(text=t("angle_limit"), icon="DRIVER_ROTATIONAL_DIFFERENCE")
        box.row().prop(settings, "joint_setting_x_angle_limit")
        box.row().prop(settings, "joint_setting_y_angle_limit")
        box.row().prop(settings, "joint_setting_z_angle_limit")

        box = layout.box()
        box.label(text=t("distance_limit"), icon="DRIVER_DISTANCE")
        box.row().prop(settings, "joint_setting_x_linear_limit_upper")
        box.row().prop(settings, "joint_setting_x_linear_limit_lower")
        box.row().prop(settings, "joint_setting_y_linear_limit_upper")
        box.row().prop(settings, "joint_setting_y_linear_limit_lower")
        box.row().prop(settings, "joint_setting_z_linear_limit_upper")
        box.row().prop(settings, "joint_setting_z_linear_limit_lower")

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="GP_SELECT_STROKES")


class BoneXSimulationSettingPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_RIGIDBODY_SIMULATION_SETTING_PANEL"
    bl_label = t("simulation_setting")
    bl_order = 0

    bl_category = const.panel_tag_name

    def draw(self, context):
        settings = utils.get_settings()
        layout = self.layout

        box = layout.box()
        row = box.row()
        op = row.operator(f"{const.addon_prefix}.start_bake", icon="OUTLINER_OB_CAMERA")
        row.scale_y = 2.0
        row.enabled = not bpy.context.screen.is_animation_playing

        playback_row = box.row()
        col1 = playback_row.column()
        col2 = playback_row.column()
        # 调整第一列和第二列的宽度比为4:1
        col1.scale_x = 10
        col2.scale_x = 1
        col1.prop(
            settings,
            "is_playback_simulate",
            text=t("playback_simulate"),
            toggle=True,
            icon="REC",
        )
        col2.prop(
            settings,
            "is_playback_preview_set_keyframe",
            text="",
            toggle=True,
            icon="DECORATE_KEYFRAME",
        )

        # box.prop(settings, "set_keyframe_mode")

        box.prop(
            settings,
            "is_bake_range",
            text=t("bake_range"),
        )
        if settings.is_bake_range:
            row = box.row()
            row.enabled = settings.is_bake_range
            row.prop(settings, "bake_start")
            row.prop(settings, "bake_end")

        box.prop(settings, "is_selected_bone_only", text=t("selected_bone_only"))
        box.prop(
            settings, "is_inherit_linear_velocity", text=t("inherit_linear_velocity")
        )

        box.prop(settings, "threads_num")
        # box.prop(settings, "is_gpu", text="GPU")
        # box.prop(settings, "is_debug_mode", text="Debug")

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="OUTLINER_OB_CAMERA")


class BoneXLogPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_LOG_PANEL"
    bl_label = t("log")
    bl_order = 6

    bl_category = const.panel_tag_name

    def draw(self, context):
        settings = utils.get_settings()
        layout = self.layout

        layout.row().template_list(
            "UI_UL_list",
            "log_list",
            settings,
            "log_rows",
            settings,
            "log_row_index",
        )

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="WINDOW")


class BoneXToolPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_TOOL_PANEL"
    bl_label = t("tool")
    bl_order = 5

    bl_category = const.panel_tag_name

    def draw(self, context):
        settings = utils.get_settings()
        layout = self.layout

        row = layout.row()
        row.scale_y = 2.0
        row.operator(
            op.BoneXResetPoseBoneOperator.bl_idname,
            text=t("reset_pose_bone"),
            icon="FILE_REFRESH",
        )

        row = layout.row()
        row.operator(
            op.BoneXToggleDriverOperator.bl_idname,
            text=t("show_all_drivers"),
            icon="HIDE_OFF",
        ).action = "SHOW_ALL"
        row.operator(
            op.BoneXToggleDriverOperator.bl_idname,
            text=t("hide_all_drivers"),
            icon="HIDE_ON",
        ).action = "HIDE_ALL"
        row.operator(
            op.BoneXToggleDriverOperator.bl_idname,
            text=t("select_all_drivers"),
            icon="RESTRICT_SELECT_OFF",
        ).action = "SELECT_ALL"

        row = layout.row()
        row.scale_y = 2.0
        row.operator(
            op.BoneXSwitchDriverOperator.bl_idname,
            text=t("switch_driver"),
            icon="MOD_LENGTH",
        )

        # 使用row和column来创建按钮的布局
        row = layout.row()
        col1 = row.column()
        col2 = row.column()
        # 调整第一列和第二列的宽度比为4:1
        col1.scale_x = 10
        col2.scale_x = 1

        # 第一列的两个按钮
        col1.operator(
            op.BoneXToggleBonesConstraintsOperator.bl_idname,
            text=t("enable_selected_driver"),
            icon="CHECKMARK",
        ).action = "ENABLE"
        col1.operator(
            op.BoneXToggleBonesConstraintsOperator.bl_idname,
            text=t("disable_selected_driver"),
            icon="CANCEL",
        ).action = "DISABLE"

        # 第二列的第三个按钮
        col2.prop(
            settings,
            "is_toggle_constraint_keyframe",
            text="",
            toggle=True,
            icon="DECORATE_KEYFRAME",
        )

        col2.scale_y = 2.0

        row = layout.row()
        # row.scale_y = 2.0
        row.operator(
            op.BoneXRegenerateAllDriversOperator.bl_idname,
            text=t("regenerate_all_drivers"),
            icon="LINK_BLEND",
        )

        row = layout.row()
        # row.scale_y = 2.0
        row.operator(
            op.BoneXSelectAllPhysicsBonesOperator.bl_idname,
            text=t("select_all_physics_bones"),
            icon="RESTRICT_SELECT_OFF",
        )

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="TOOL_SETTINGS")


class BoneXSceneSettingPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    # bl_parent_id = "VIEW3D_PT_OIMOYU_BONEX_MAIN_PANEL"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_RIGIDBODY_SCENE_SETTING_PANEL"
    bl_label = t("scene_setting")
    bl_order = 1

    bl_category = const.panel_tag_name

    # @classmethod
    # def poll(cls, context):
    #     return g.status != g.STOPPED

    def draw(self, context):
        layout = self.layout
        settings = utils.get_settings()

        box = layout.box()
        box.prop(settings, "scene_setting_fps", text="FPS")
        box.prop(settings, "scene_setting_gravity", text=t("gravity"))
        box.row().prop(
            settings,
            "scene_setting_sub_step_num",
            text=t("sub_step_num"),
        )
        box.prop(
            settings,
            "scene_setting_position_iters",
            text=t("position_iters"),
        )
        box.prop(
            settings,
            "scene_setting_velocity_iters",
            text=t("velocity_iters"),
        )
        box.prop(
            settings,
            "scene_setting_is_enable_ground",
            text=t("enable_ground"),
        )

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="OUTLINER_OB_IMAGE")


class BoneXForceFieldSettingPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    # bl_parent_id = "VIEW3D_PT_OIMOYU_BONEX_RIGIDBODY_SCENE_SETTING_PANEL"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_FORCE_FIELD_PANEL"
    bl_label = t("force_field")
    bl_options = {"DEFAULT_CLOSED"}
    bl_category = const.panel_tag_name
    bl_order = 4

    def draw(self, context):
        layout = self.layout
        settings = utils.get_settings()

        row = layout.row()
        row.template_list(
            "UI_UL_list",
            "force_field_list",
            settings,
            "force_field_rows",
            settings,
            "force_field_row_index",
        )
        col = row.column(align=True)
        col.operator(
            BoneXModifyForceFieldOperator.bl_idname, icon="ADD", text=""
        ).action = "ADD"
        col.operator(
            BoneXModifyForceFieldOperator.bl_idname, icon="REMOVE", text=""
        ).action = "REMOVE"

        # 检查是否有选中的行
        if 0 <= settings.force_field_row_index < len(settings.force_field_rows):
            selected_row = settings.force_field_rows[settings.force_field_row_index]
            layout.prop(selected_row, "name", text=t("name"))
            layout.prop(selected_row, "obj", text=t("reference_obj"))
            layout.prop(selected_row, "base_factor", text=t("force_base_factor"))

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="FORCE_WIND")


class BoneXSoftConnectionSettingPanel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_idname = "VIEW3D_PT_OIMOYU_BONEX_SOFT_CONNECTION_PANEL"
    bl_label = t("soft_connection")
    bl_options = {"DEFAULT_CLOSED"}
    bl_category = const.panel_tag_name
    bl_order = 3

    def draw(self, context):
        layout = self.layout

        # 检查当前是否有活动的armature对象
        if not context.active_object or context.active_object.type != "ARMATURE":
            layout.label(text=t("no_armature_selected"))
            return

        armature_obj = context.active_object
        soft_connections = utils.get_armature_soft_connections(armature_obj)

        # 显示当前armature的soft_connections数量
        layout.label(text=f"{t('armature')}: {armature_obj.name}")
        layout.label(text=f"{t('soft_connection')} {t('count')}: {len(soft_connections)}")

        # # 显示操作按钮
        # row = layout.row()
        # row.operator("bonex.create_soft_connection", text=t("create_soft_connection"))
        # row.operator("bonex.delete_soft_connection", text=t("delete_soft_connection"))

        # layout.operator("bonex.set_soft_connection", text=t("set_soft_connection"))

        # 显示soft_connections列表
        if soft_connections:
            box = layout.box()
            for i, connection in enumerate(soft_connections):
                row = box.row()
                row.label(text=f"{i+1}. {connection.get('bone0', '')} - {connection.get('bone1', '')}")
                row.label(text=f"S:{connection.get('stiffness', 0):.1f} D:{connection.get('damping', 0):.1f}")
        else:
            layout.label(text=t("no_soft_connections"))

    def draw_header(self, context):
        layout = self.layout
        layout.label(text="", icon="OUTLINER_DATA_GREASEPENCIL")


class BoneXLogRowsType(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="name")  # type: ignore
    create_time: bpy.props.StringProperty(name="create time")  # type: ignore


class BoneXForceFieldRowsType(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="name", default=t("force_field"))  # type: ignore
    base_factor: bpy.props.FloatProperty(name="base_factor", default=1)  # type: ignore
    obj: bpy.props.PointerProperty(
        type=bpy.types.Object,
        poll=lambda self, obj: obj.type == "EMPTY"
        and obj.empty_display_type == "SINGLE_ARROW",
        description="force field obj",
    )  # type: ignore


# BoneXSoftConnectionRowsType 已删除，不再需要


class BoneXModifyForceFieldOperator(bpy.types.Operator):
    bl_idname = f"{const.addon_prefix}.modify_force_field"
    bl_label = "Modify Force Field"

    action: bpy.props.EnumProperty(
        items=[
            ("ADD", "Add", "Add a new force field row"),
            ("REMOVE", "Remove", "Remove the selected force field row"),
        ],
        name="Action",
    )  # type: ignore

    def execute(self, context):
        settings = utils.get_settings()
        if self.action == "ADD":
            new_item = settings.force_field_rows.add()
            new_item.name = t("force_field")
            settings.force_field_row_index = len(settings.force_field_rows) - 1
        elif self.action == "REMOVE":
            if settings.force_field_row_index >= 0:
                settings.force_field_rows.remove(settings.force_field_row_index)
                settings.force_field_row_index -= 1

        return {"FINISHED"}


# BoneXModifySoftConnectionOperator 已删除，不再需要


# class BoneXApplyRigidbodySettingOperator(bpy.types.Operator):
#     bl_idname = f"{const.addon_prefix}.apply_rigidbody_setting"
#     bl_label = t("apply_rigidbody_setting")

#     def execute(self, context):
#         if g.status != g.RUNNING:
#             utils.ShowMessageBox("not in running mode")
#             return {"FINISHED"}

#         # 获取要更新的data
#         get_base_rigidbody_data = utils.get_base_rigidbody_data_from_panel_setting()
#         selected_rigidbody_pose_bones = utils.get_selected_rigibody_pose_bones()
#         for pose_bone in selected_rigidbody_pose_bones:
#             rigidbody = MeshRigidbody(pose_bone)
#             # 获取pose_bone数据
#             pose_bone_rigidbody_data = rigidbody.get_rigidbody_data(deepcopy=True)
#             pose_bone_rigidbody_data.update(get_base_rigidbody_data)
#             pose_bone[const.rigidbody_data_name] = pose_bone_rigidbody_data

#         self.report(
#             {"INFO"},
#             f"{t('success_apply')}: {len(selected_rigidbody_pose_bones)}",
#         )
#         return {"FINISHED"}


# 因为面板的属性update不能传值，只能现场构造一个函数给他
# 面板属性名和json属性名不一致，下次不这么搞了
def create_rigidbody_property_update_function(property_name):
    def update_function(self, context):
        if g.is_rigidbody_setting_changing_by_script:
            return

        if g.status != g.RUNNING:
            utils.ShowMessageBox("not in running mode")
            return {"FINISHED"}

        # 获取要更新的data
        panel_rigidbody_data = utils.get_base_rigidbody_data_from_panel_setting()
        selected_rigidbody_pose_bones = utils.get_selected_rigibody_pose_bones()
        for pose_bone in selected_rigidbody_pose_bones:
            rigidbody = Rigidbody(pose_bone)
            # 获取pose_bone数据
            pose_bone[const.rigidbody_data_name][property_name] = panel_rigidbody_data[
                property_name
            ]

        # 如果是切换类型，且切换到kinematic，则删除driver，要在更新数据之后，因为函数有校验
        if property_name == "type":
            for pose_bone in bpy.context.selected_pose_bones:
                rigidbody_bone = RigidbodyBone(None, pose_bone)
                if panel_rigidbody_data[property_name] == "kinematic":
                    utils.delete_driver(pose_bone)
                if panel_rigidbody_data[property_name] == "dynamic":
                    utils.create_driver(pose_bone)

            # dynamic和kinematic的默认刚体组和碰撞组不同，如果切换前是默认值，则切换后也改为相应类型的默认值
            for pose_bone in selected_rigidbody_pose_bones:
                # 从dynamic切换到kinematic
                if (
                    not pose_bone.get(const.is_rigidbody_groupd_changed_name)
                    and panel_rigidbody_data["type"] == "kinematic"
                ):
                    pose_bone[const.rigidbody_data_name][
                        "group_layers"
                    ] = const.default_kinematic_rigidbody_group_layers
                    pose_bone[const.rigidbody_data_name][
                        "collision_group_layers"
                    ] = const.default_kinematic_rigidbody_collision_group_layers
                    g.detect_selected_pose_bones_flag = True
                    # self.rigidbody_manager.update_selected_rigidbody_bones()

                # 从kinematic切换到dynamic
                if (
                    not pose_bone.get(const.is_rigidbody_groupd_changed_name)
                    and panel_rigidbody_data["type"] == "dynamic"
                ):
                    pose_bone[const.rigidbody_data_name][
                        "group_layers"
                    ] = const.default_dynamic_rigidbody_group_layers
                    pose_bone[const.rigidbody_data_name][
                        "collision_group_layers"
                    ] = const.default_dynamic_rigidbody_collision_group_layers

        if property_name == "group_layers" or property_name == "collision_group_layers":
            # 设置用户已经更改过刚体组的flag，之后不再执行设置默认刚体组的操作
            for pose_bone in selected_rigidbody_pose_bones:
                pose_bone[const.is_rigidbody_groupd_changed_name] = True

        utils.log(f"update {property_name}: {len(selected_rigidbody_pose_bones)}")

    return update_function


def update_sub_step_num(self, context):
    if not g.is_sub_step_num_alerted:
        utils.ShowMessageBox(message=t("sub_step_num_tips"), icon="WARNING")
        g.is_sub_step_num_alerted = True  # 更新标志，确保只显示一次


def rigidbody_panel_setting_update(self, context):
    if g.is_rigidbody_setting_changing_by_script:
        return

    if g.status != g.RUNNING:
        utils.ShowMessageBox("not in running mode")
        return {"FINISHED"}

    # 获取要更新的data
    get_base_rigidbody_data = utils.get_base_rigidbody_data_from_panel_setting()
    selected_rigidbody_pose_bones = utils.get_selected_rigibody_pose_bones()
    for pose_bone in selected_rigidbody_pose_bones:
        rigidbody = Rigidbody(pose_bone)
        # 获取pose_bone数据
        pose_bone_rigidbody_data = rigidbody.get_rigidbody_data(deepcopy=True)
        pose_bone_rigidbody_data.update(get_base_rigidbody_data)
        pose_bone[const.rigidbody_data_name] = pose_bone_rigidbody_data

    utils.log(f"update rigidbody: {len(selected_rigidbody_pose_bones)}")


def get_rigidbody_preset_items(self, context):
    return g.rigidbody_preset_items


def on_rigidbody_preset_change(self, context):

    return


class BoneXSettings(bpy.types.PropertyGroup):
    pose_bone_name_para_from: bpy.props.StringProperty()  # type: ignore

    rigidbody_setting_group_layers: bpy.props.BoolVectorProperty(
        name="Custom Layers",
        description="Custom layer simulation",
        size=16,  # 两行八列总共16个图层
        default=const.default_rigidbody_setting.rigidbody_setting_group_layers,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_group_layers",
            )
        ),
    )  # type: ignore
    rigidbody_setting_collision_group_layers: bpy.props.BoolVectorProperty(
        name="Custom Layers",
        description="Custom layer simulation",
        size=16,  # 两行八列总共16个图层
        default=const.default_rigidbody_setting.rigidbody_setting_collision_group_layers,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_collision_group_layers",
            )
        ),
    )  # type: ignore
    # rigidbody_setting_is_ccd: bpy.props.BoolProperty(
    #     name="CCD",
    #     description="",
    #     default=const.default_rigidbody_setting.rigidbody_setting_is_ccd,
    #     # update=rigidbody_panel_setting_update,
    # )  # type: ignore
    rigidbody_setting_has_gravity: bpy.props.BoolProperty(
        name=t("has_gravity"),
        description=t("has_gravity_desc"),
        default=const.default_rigidbody_setting.rigidbody_setting_has_gravity,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_has_gravity",
            )
        ),
    )  # type: ignore
    rigidbody_setting_type: bpy.props.EnumProperty(
        items=(
            ("dynamic", t("dynamic"), ""),
            ("kinematic", t("kinematic"), ""),
        ),
        default=const.default_rigidbody_setting.rigidbody_setting_type,
        description="",
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_type",
            )
        ),
    )  # type: ignore
    rigidbody_setting_centroid: bpy.props.EnumProperty(
        name=t("centroid"),
        items=(
            ("tail_of_bone", t("tail_of_bone"), ""),
            ("mid_of_bone", t("mid_of_bone"), ""),
            ("by_vertices", t("calculate_by_vertices"), ""),
        ),
        default=const.default_rigidbody_setting.rigidbody_setting_centroid,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_centroid",
            )
        ),
    )  # type: ignore
    rigidbody_setting_mass: bpy.props.FloatProperty(
        name=t("mass"),
        min=0.001,
        default=const.default_rigidbody_setting.rigidbody_setting_mass,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_mass",
            )
        ),
    )  # type: ignore
    rigidbody_setting_damping: bpy.props.FloatProperty(
        name=t("damping"),
        min=0,
        default=const.default_rigidbody_setting.rigidbody_setting_damping,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_damping",
            )
        ),
    )  # type: ignore
    rigidbody_setting_static_friction_coefficient: bpy.props.FloatProperty(
        name=t("static_friction_coefficient"),
        min=0,
        default=const.default_rigidbody_setting.rigidbody_setting_static_friction_coefficient,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_static_friction_coefficient",
            )
        ),
    )  # type: ignore
    rigidbody_setting_dynamic_friction_coefficient: bpy.props.FloatProperty(
        name=t("dynamic_friction_coefficient"),
        min=0,
        default=const.default_rigidbody_setting.rigidbody_setting_dynamic_friction_coefficient,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_dynamic_friction_coefficient",
            )
        ),
    )  # type: ignore
    rigidbody_setting_bounce_coefficient: bpy.props.FloatProperty(
        name=t("bounce_coefficient"),
        min=0,
        default=const.default_rigidbody_setting.rigidbody_setting_bounce_coefficient,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_rigidbody_setting.__class__,
                "rigidbody_setting_bounce_coefficient",
            )
        ),
    )  # type: ignore

    # joint配置基本属性
    joint_setting_angle_stiffness: bpy.props.FloatProperty(
        name=t("stiffness"),
        min=0,
        default=const.default_joint_setting.joint_setting_angle_stiffness,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_angle_stiffness",
            )
        ),
    )  # type: ignore

    joint_setting_is_collide_with_neighbor: bpy.props.BoolProperty(
        name=t("is_collide_with_neighbor_bone"),
        description=t("is_collide_with_neighbor_desc"),
        default=const.default_joint_setting.joint_setting_is_collide_with_neighbor,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_is_collide_with_neighbor",
            )
        ),
    )  # type: ignore
    
    joint_setting_angle_damping: bpy.props.FloatProperty(
        name=t("damping"),
        min=0,
        default=const.default_joint_setting.joint_setting_angle_damping,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_angle_damping",
            )
        ),
    )  # type: ignore
    joint_setting_x_angle_limit: bpy.props.FloatProperty(
        name="X " + t("angle_limit"),
        min=0.0001,
        max=180,
        default=const.default_joint_setting.joint_setting_x_angle_limit,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_x_angle_limit",
            )
        ),
    )  # type: ignore
    joint_setting_y_angle_limit: bpy.props.FloatProperty(
        name="Y " + t("angle_limit"),
        min=0.0001,
        max=180,
        default=const.default_joint_setting.joint_setting_y_angle_limit,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_y_angle_limit",
            )
        ),
    )  # type: ignore
    joint_setting_z_angle_limit: bpy.props.FloatProperty(
        name="Z " + t("angle_limit"),
        min=0.0001,
        max=180,
        default=const.default_joint_setting.joint_setting_z_angle_limit,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_z_angle_limit",
            )
        ),
    )  # type: ignore

    joint_setting_x_linear_limit_upper: bpy.props.FloatProperty(
        name="X " + t("upper"),
        min=0,
        default=const.default_joint_setting.joint_setting_x_linear_limit_upper,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_x_linear_limit_upper",
            )
        ),
    )  # type: ignore
    joint_setting_x_linear_limit_lower: bpy.props.FloatProperty(
        name="X " + t("lower"),
        min=0,
        default=const.default_joint_setting.joint_setting_x_linear_limit_lower,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_x_linear_limit_lower",
            )
        ),
    )  # type: ignore
    joint_setting_y_linear_limit_upper: bpy.props.FloatProperty(
        name="Y " + t("upper"),
        min=0,
        default=const.default_joint_setting.joint_setting_y_linear_limit_upper,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_y_linear_limit_upper",
            )
        ),
    )  # type: ignore
    joint_setting_y_linear_limit_lower: bpy.props.FloatProperty(
        name="Y " + t("lower"),
        min=0,
        default=const.default_joint_setting.joint_setting_y_linear_limit_lower,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_y_linear_limit_lower",
            )
        ),
    )  # type: ignore
    joint_setting_z_linear_limit_upper: bpy.props.FloatProperty(
        name="Z " + t("upper"),
        min=0,
        default=const.default_joint_setting.joint_setting_z_linear_limit_upper,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_z_linear_limit_upper",
            )
        ),
    )  # type: ignore
    joint_setting_z_linear_limit_lower: bpy.props.FloatProperty(
        name="Z " + t("lower"),
        min=0,
        default=const.default_joint_setting.joint_setting_z_linear_limit_lower,
        update=create_rigidbody_property_update_function(
            utils.get_metadata_for_field(
                const.default_joint_setting.__class__,
                "joint_setting_z_linear_limit_lower",
            )
        ),
    )  # type: ignore

    scene_setting_fps: bpy.props.IntProperty(
        name="FPS",
        min=1,
        default=const.default_fps,
        description=t("fps_tips"),
    )  # type: ignore
    scene_setting_gravity: bpy.props.FloatProperty(
        name=t("gravity"),
        default=const.default_gravity,
        description=t("gravity_tips"),
    )  # type: ignore
    scene_setting_sub_step_num: bpy.props.IntProperty(
        name=t("sub_step_num"),
        min=1,
        max=100,
        default=const.default_sub_step_num,
        description=t("sub_step_num_tips"),
        update=update_sub_step_num,
    )  # type: ignore
    scene_setting_position_iters: bpy.props.IntProperty(
        name=t("position_iters"),
        min=1,
        max=255,
        default=const.default_position_iters,
        description=t("position_iters_tips"),
    )  # type: ignore
    scene_setting_velocity_iters: bpy.props.IntProperty(
        name=t("velocity_iters"),
        min=1,
        max=255,
        default=const.default_velocity_iters,
        description=t("velocity_iters_tips"),
    )  # type: ignore
    scene_setting_is_enable_ground: bpy.props.BoolProperty(
        name=t("enable_ground"), default=const.default_is_enable_ground
    )  # type: ignore

    is_playback_simulate: bpy.props.BoolProperty(
        name=t("playback_simulate"),
        description=t("playback_simulate_tips"),
        default=False,
        update=on_update_is_playback_simulate,
        # update=lambda self, context: handler.register_handlers(),  # 尝试注册，防止没有注册上
    )  # type: ignore
    is_bake_range: bpy.props.BoolProperty(
        name=t("bake_range"),
        description=t("bake_range_tips"),
        default=False,
    )  # type: ignore
    bake_start: bpy.props.IntProperty(name=t("start"), min=0, default=1)  # type: ignore
    bake_end: bpy.props.IntProperty(name=t("end"), min=1, default=250)  # type: ignore
    is_selected_bone_only: bpy.props.BoolProperty(
        name=t("selected_bone_only"),
        description=t("selected_bone_only_tips"),
        default=False,
    )  # type: ignore
    is_playback_preview_set_keyframe: bpy.props.BoolProperty(
        name=t("playback_set_keyframe"),
        description=t("playback_set_keyframe_tips"),
        default=False,
    )  # type: ignore
    # set_keyframe_mode: bpy.props.EnumProperty(
    #     name=t("set_keyframe_mode"),
    #     description=t("set_keyframe_mode_tips"),
    #     items=(
    #         ("NORMAL", t("normal"), ""),
    #         ("FAST", t("fast"), ""),
    #     ),
    #     default="FAST",
    # )  # type: ignore
    is_inherit_linear_velocity: bpy.props.BoolProperty(
        name=t("inherit_linear_velocity"),
        description=t("inherit_linear_velocity_tips"),
        default=False,
    )  # type: ignore
    threads_num: bpy.props.IntProperty(
        name=t("threads_num"),
        description=t("threads_num_tips"),
        default=const.default_threads_num,
        min=1,
    )  # type: ignore
    is_gpu: bpy.props.BoolProperty(
        name="GPU",
        description=t("gpu_tips"),
        default=False,
    )  # type: ignore
    is_debug_mode: bpy.props.BoolProperty(
        name="Debug",
        description=t("debug_tips"),
        default=False,
    )  # type: ignore

    log_rows: bpy.props.CollectionProperty(type=BoneXLogRowsType)  # type: ignore
    log_row_index: bpy.props.IntProperty()  # type: ignore

    force_field_rows: bpy.props.CollectionProperty(type=BoneXForceFieldRowsType)  # type: ignore
    force_field_row_index: bpy.props.IntProperty()  # type: ignore

# soft_connection_rows 和 soft_connection_row_index 已删除，不再需要

    is_toggle_constraint_keyframe: bpy.props.BoolProperty(
        name="",
        description=t("is_toggle_constraint_keyframe_tips"),
        default=False,
    )  # type: ignore

    shape_refresh_interval: bpy.props.FloatProperty(
        name=t("shape_refresh_interval"),
        default=0.02,
        min=0,
        description=t("shape_refresh_interval_tip"),
    )  # type: ignore
    rigidbody_preset_enum: bpy.props.EnumProperty(
        name=t("rigidbody_preset"),
        items=get_rigidbody_preset_items,
        update=on_rigidbody_preset_change,  # 添加update回调
    )  # type: ignore


classes = (
    BoneXLogRowsType,
    BoneXForceFieldRowsType,
    BoneXModifyForceFieldOperator,
    BoneXSettings,
    BoneXSimulationSettingPanel,
    BoneXSceneSettingPanel,
    BoneXRigidbodyModifyPanel,
    BoneXRigidbodySettingPanel,
    BoneXJointSettingPanel,
    # BoneXApplyRigidbodySettingOperator,
    BoneXForceFieldSettingPanel,
    BoneXSoftConnectionSettingPanel,
    BoneXToolPanel,
    BoneXLogPanel,
)
