RUNNING = "RUNNING"
STOPPED = "STOPPED"
SIMULATING = "SIMULATING"
EDITING_MESH = "EDITING_MESH"
SCALING_SHAPE = "SCALING_SHAPE"

status = STOPPED
physx_proc = None
rigidbody_bone_selected_num = 0  # 为了不用每次绘制ui都查询
tobe_update_kenimatic_pose_bones = []  # 帧间数据更新，防止获取缓慢，以及保存空刚体

is_rigidbody_setting_changing_by_script = False

log_content = ""

last_log_update_time = 0
log_update_time_interval = 1

scale_factor_for_draw = 0

setting_keyframe_temp_pose_bones_result_data = {}

# 用于提示子步数的风险，全局变量，保存在会话中，重启blender即重置
is_sub_step_num_alerted = False

# 用于缓存预设选项，防止无穷读文件
rigidbody_preset_items = []
current_rigidbody_data = {}
block_key_flag = False
rigidbody_setting_panel_flag = False

# 用于标志更新面板数据
detect_selected_pose_bones_flag = False
