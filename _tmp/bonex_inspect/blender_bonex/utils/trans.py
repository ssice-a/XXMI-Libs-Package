import bpy


def t(input_string):
    user_lang = bpy.context.preferences.view.language
    trans_result = trans_dict.get(input_string)
    if trans_result is None:
        return input_string

    if "zh_" in user_lang:
        return trans_result[1]
    if "ja_" in user_lang:
        return trans_result[2]
    else:
        return trans_result[0]


trans_dict = {
    "start": ["Start", "开始", "スタート"],
    "stop": ["Stop", "停止", "停止する"],
    "quit": ["Quit", "退出", "終了"],
    "key": ["Key", "键", "キー"],
    "enter": ["Enter", "回车", "エンター"],
    "current_status": ["Current Status", "当前状态", "現在の状態"],
    "set_selected_bone": [
        "Set the selected bone as rigidbody",
        "设置选中骨骼为刚体",
        "選択したボーンを剛体として設定します",
    ],
    "unset_selected_bone": [
        "Unset the selected bone as rigidbody",
        "取消设置选中骨骼为刚体",
        "選択したボーンの剛体としての設定を解除します",
    ],
    "convert_shape_to_custom": [
        "Convert Shape To Custom Mesh",
        "形状转为自定义网格",
        "シェイプをカスタムメッシュに変換",
    ],
    "save_rigidbody_shape": ["Save Rigidbody Shape", "保存刚体形状", "剛体形状の保存"],
    "load_rigidbody_shape": [
        "Load Rigidbody Shape",
        "加载刚体形状",
        "剛体形状をロード",
    ],
    "rigidbody_setting": ["Rigidbody Setting", "刚体设置", "剛体設定"],
    "rigidbody_group": ["Rigidbody Group", "刚体组", "剛体グループ"],
    "collision_group": ["Collision Group", "碰撞组", "コリジョングループ"],
    "mass": ["Mass", "质量", "質量"],
    "apply_rigidbody_setting": [
        "Apply Rigidbody Setting",
        "应用刚体设置",
        "剛体設定を適用する",
    ],
    "scene_setting": ["Scene Setting", "场景设置", "シーン設定"],
    "gravity": ["Gravity", "重力", "重力"],
    "static_friction_coefficient": [
        "Static Friction Coefficient",
        "静摩擦系数",
        "静摩擦係数",
    ],
    "dynamic_friction_coefficient": [
        "Dynamic Friction Coefficient",
        "动摩擦系数",
        "動摩擦係数",
    ],
    "bounce_coefficient": [
        "Bounce Coefficient",
        "反弹系数",
        "バウンス係数",
    ],
    "no_rigidbody_bone_selected": [
        "No Rigidbody Bone Selected",
        "没有刚体骨骼被选中",
        "刚体 ボーンが選択されていません",
    ],
    "position_iters": [
        "Position iteration number",
        "位置计算迭代数",
        "位置計算反復回数",
    ],
    "velocity_iters": [
        "Velocity iteration number",
        "速度计算迭代数",
        "速度計算反復回数",
    ],
    "selected_rigidbody": [
        "Selected Rigidbody",
        "选中刚体",
        "選択された剛体",
    ],
    "success_apply": [
        "Successfully Apply",
        "成功应用",
        "正常に適用されました",
    ],
    "success_delete": [
        "Successfully Delete",
        "成功删除",
        "正常に削除されました",
    ],
    "para_from": [
        "Param from",
        "参数来自",
        "パラメータは",
    ],
    "simulation_setting": [
        "Simulation Setting",
        "模拟设置",
        "シミュレーション設定",
    ],
    "playback_simulate": [
        "Playback Simulate",
        "播放模拟",
        "再生シミュレート",
    ],
    "bake_all": [
        "Bake All",
        "全部烘焙",
        "ベイク すべて",
    ],
    "rigidbody": [
        "Rigidbody",
        "刚体",
        "剛体",
    ],
    "bake_range": [
        "Bake Range",
        "烘焙范围",
        "ベイク範囲",
    ],
    "start": [
        "Start",
        "开始",
        "開始",
    ],
    "end": [
        "End",
        "结束",
        "終了",
    ],
    "joint_setting": [
        "Joint Setting",
        "连接设置",
        "ジョイントの設定",
    ],
    "stiffness": [
        "Stiffness",
        "刚度",
        "剛性",
    ],
    "damping": [
        "Damping",
        "阻尼",
        "ダンピング",
    ],
    "angle_limit": [
        "Angle Limit",
        "角度限制",
        "角度制限",
    ],
    "distance_limit": [
        "Distance Limit",
        "位移限制",
        "距離限界",
    ],
    "upper": [
        "Upper",
        "上限",
        "上限",
    ],
    "lower": [
        "Lower",
        "下限",
        "下限",
    ],
    "selected_bone_only": [
        "Selected Bone Only",
        "仅选择的骨骼",
        "選択ボーンのみ",
    ],
    "sub_step_num": [
        "Sub-Step Number",
        "子步数",
        "サブステップ数",
    ],
    "operation_not_allow_here": [
        "This operation is not allowed here, quit modify mode and try again",
        "这里不允许该操作，退出修改模式后重试",
        "ここではこの操作は許可されていません，変更モードを終了して再試行してください。",
    ],
    "enable_ground": [
        "Enable Ground",
        "启用地面",
        "地面有効",
    ],
    "log": [
        "Log",
        "日志",
        "ログ",
    ],
    "playback_set_keyframe": [
        "Playback Set Keyframe",
        "播放模拟设置关键帧",
        "再生セットのキーフレーム",
    ],
    "tool": [
        "Tool",
        "工具",
        "ツール",
    ],
    "no_active_bone": [
        "No Active Bone",
        "没有活跃的骨骼",
        "アクティブなボーンがありません",
    ],
    "not_in_pose_mode": [
        "Not in pose mode",
        "不在姿态模式下",
        "ポーズモードではありません",
    ],
    "disable_selected_driver": [
        "Disable selected bones driver constraint",
        "禁用选中骨骼的驱动器约束",
        "選択したボーンのコンストレイントを無効にする",
    ],
    "enable_selected_driver": [
        "Enable selected bones driver constraint",
        "启用选中骨骼的驱动器约束",
        "選択したボーンのコンストレイントを有効にする",
    ],
    "force_field": [
        "Force Field",
        "力场",
        "力場",
    ],
    "name": [
        "Name",
        "名称",
        "名前",
    ],
    "force_base_factor": [
        "Force Base Factor",
        "力场基础系数",
        "力場基本係数",
    ],
    "reference_obj": [
        "Reference Object",
        "参照物体",
        "参照オブジェクト",
    ],
    "no_rigidbody_simulation_not_start": [
        "No rigidbodys, BoneX playback simulation not start",
        "没有刚体，BoneX播放模拟没有开始",
        "リジッドボディがないため、BoneX 再生シミュレーションが開始されません",
    ],
    "inherit_linear_velocity": [
        "Inherit Linear Velocity",
        "继承线性速度",
        "線速度の継承",
    ],
    "scale_rigidbody": [
        "Scale Rigidbody",
        "缩放刚体",
        "剛体をスケールする",
    ],
    "switch_rigidbody_shape": [
        "Switch Rigidbody Shape",
        "切换刚体形状",
        "剛体の形状を切り替える",
    ],
    "is_show_face": ["Show face", "显示面", "表示面"],
    "is_show_edge": ["Show edge", "显示边", "表示エッジ"],
    "is_front": ["Display In Front", "显示在前面", "前面に表示"],
    "is_hide_shape": ["Hide Shape", "隐藏形状", "形状を隠す"],
    "enable": ["Enable", "启用", "有効化"],
    "disable": ["Disable", "禁用", "無効化"],
    "start_modify": ["Start Modify", "开始修改", "変更の開始"],
    "rigidbody_modify": ["Rigidbody Modify", "刚体修改", "剛体の変更"],
    "bonex_simulation_stopped": [
        "BoneX simulation stopped",
        "BoneX模拟已停止",
        "BoneX シミュレーションが停止しました",
    ],
    "clear_selected_rigidbody_data": [
        "Clear Selected Rigidbody Data",
        "清除选中刚体数据",
        "選択した刚体 データをクリア",
    ],
    "is_toggle_constraint_keyframe_tips": [
        "Set key frame for enable/disable bone constraint",
        "为启用/禁用骨骼约束设置关键帧",
        "ボーンコンストレイントを有効/無効にするためのキーフレームを設定します",
    ],
    "bake_range_tips": [
        "Set simulation range for baking",
        "为烘焙设置模拟范围",
        "ベイク処理のシミュレーション範囲を設定する",
    ],
    "playback_set_keyframe_tips": [
        "If enable, set keyframe for playback simulation",
        "如果启用，则在播放模拟中设置关键帧",
        "有効にした場合、再生シミュレーション用のキーフレームを設定します",
    ],
    "playback_simulate_tips": [
        "If enable, simulate during playback",
        "如果启用，则在播放过程实时模拟",
        "有効にした場合、再生中にシミュレートします",
    ],
    "selected_bone_only_tips": [
        "If enable, only selected bones will be simulated",
        "如果启用，则仅模拟选中的骨骼",
        "有効にすると、選択したボーンのみがシミュレートされます",
    ],
    "inherit_linear_velocity_tips": [
        "If enabled, linear velocity is calculated as the initial velocity based on the relative displacements of the two frames preceding the starting simulation frame",
        "如果启用，则会根据开始模拟帧的前两帧的相对位移计算线性速度作为初始速度",
        "有効にすると、シミュレーションの開始フレームに先行する 2 つのフレームの相対変位に基づいて、線速度が初期速度として計算されます。",
    ],
    "debug_tips": [
        "If enable, simulated result are displayed in the PhysX Visual Debugger",
        "如果启用，则模拟结果会显示在PhysX Visual Debugger中",
        "有効にすると、シミュレーション結果が PhysX ビジュアル デバッガーに表示されます。",
    ],
    "left_click": [
        "Left Click",
        "左键单击",
        "左クリック",
    ],
    "apply": [
        "Apply",
        "应用",
        "適用する",
    ],
    "set_scale_axis": [
        "Set Scale Axis",
        "设置缩放轴",
        "スケール軸の設定",
    ],
    "scale_factor": [
        "Scale Factor",
        "缩放系数",
        "スケール係数",
    ],
    "bake_done": [
        "Bake Done",
        "烘焙完成",
        "ベイク完了",
    ],
    "fps_tips": [
        "Consistent with blender, the higher the fps, the higher speed the scene will be.",
        "与blender保持一致，fps越高则场景速度越快",
        "Blender と同様に、fps が高いほど、シーンの速度も速くなります。",
    ],
    "gravity_tips": [
        "The force parallel to the Z axis is normally -9.81",
        "平行与Z轴的力，正常来说为-9.81",
        "Z 軸に平行な力は通常 -9.81 です。",
    ],
    "position_iters_tips": [
        "The higher the value, the more accurate the location of the simulation results",
        "值越高，则模拟结果的位置越准确",
        "値が大きいほど、シミュレーション結果の位置がより正確になります。",
    ],
    "velocity_iters_tips": [
        "The higher the value, the more accurate the speed of the simulation results",
        "值越高，则模拟结果的速度越准确",
        "値が大きいほど、シミュレーション結果の速度がより正確になります。",
    ],
    "toggle_selected_bone_constraint": [
        "set selected bones driver constraints influence to be 1 or 0",
        "将选中骨骼的驱动器约束影响设置为 1 或 0",
        "選択したボーンののドライバー コンストレイント インフルエンスを 1 または 0 に設定します。",
    ],
    "paste_shape_from_active": [
        "Paste Rigidbody Shape From Active Bone",
        "从活跃骨骼粘贴刚体形状",
        "アクティブなボーンから剛体シェイプを貼り付け",
    ],
    "success_paste_from": [
        "Successfully Copy From",
        "成功粘贴来自",
        "貼り付けに成功しました。対象",
    ],
    "paste_count": [
        "Paste Count",
        "粘贴数量",
        "ペースト数",
    ],
    "set_keyframe_mode": [
        "Keyframe Mode",
        "关键帧模式",
        "キーフレームのモード",
    ],
    "normal": [
        "Normal",
        "正常",
        "標準",
    ],
    "fast": [
        "Fast",
        "快速",
        "高速",
    ],
    "set_keyframe_mode_tips": [
        "Select Normal for slow speed. Select Fast, the speed is fast, but the existing keyframes will become linear.This option is available for both playback and baking.",
        "选择'正常'，速度慢。选择'快速'，速度快，但是已有关键帧会变成线性。该选项适用于播放和烘焙。",
        "低速の場合は『標準』を選択します。『高速』を選択すると、速度は速くなりますが、既存のキーフレームが線形に変化します。このオプションは再生とベイクの両方に使用できます。",
    ],
    "no_driver_or_pose_bone_selected": [
        "No Driver Or Pose Bone Selected",
        "没有驱动器或姿态骨骼被选中",
        "ドライバーまたはポーズボーンが選択されていません",
    ],
    "is_only_draw_visible": [
        "Show Visible Bones Rigidbody Shape Only",
        "只显示可视骨骼的刚体形状",
        "表示されているボーンの 剛体 シェイプのみを表示",
    ],
    "show_all_drivers": [
        "Show All Drivers",
        "显示全部驱动器",
        "すべてのドライバーを表示",
    ],
    "hide_all_drivers": [
        "Hide All Drivers",
        "隐藏全部驱动器",
        "すべてのドライバーを隠す",
    ],
    "select_all_drivers": [
        "Select All Drivers",
        "选择全部驱动器",
        "すべてのドライバーを選択",
    ],
    "switch_driver": [
        "Switch To Driver",
        "切换至驱动器",
        "ドライバーに切り替え",
    ],
    "reset_pose_bone": [
        "Reset Pose Bone",
        "重置骨骼姿态",
        "ポーズボーンをリセット",
    ],
    "selected_rigidbody_bone_less_than_2": [
        "Selected Rigidbody Bone Less Than 2",
        "选中的刚体骨骼少于2",
        "選択された 剛体 ボーンは 2 未満です",
    ],
    "gpu_tips": [
        "To use GPU acceleration, you need to download the required DLL files in the same directory as physx.exe",
        "要使用GPU加速，您需要将下载所需DLL文件放在physx.exe同一目录下",
        "GPU アクセラレーションを使用するには、必要な DLL ファイルを physx.exe と同じディレクトリにダウンロードする必要があります。",
    ],
    "threads_num": [
        "Threads Number",
        "线程数",
        "スレッド数",
    ],
    "threads_num_tips": [
        "The number of threads used in simulation is generally the number of physical cores of the CPU.",
        "模拟使用的线程数，一般来说为CPU物理核心数为宜",
        "シミュレーションで使用されるスレッドの数は、通常、CPU の物理コアの数です。",
    ],
    "armature": [
        "Armature",
        "骨架",
        "アーマチュア",
    ],
    "chain_num_less_than_3": [
        "Selected Chain Number Less Than 3",
        "选中的链数量小于3",
        "選択されたチェーン番号は 3 未満です",
    ],
    "selected_rigidbody_bone_not_2": [
        "Selected Rigidbody Bone Count is not 2",
        "选中的刚体骨骼的数量不为2",
        "選択した剛体のボーン数が 2 ではありません",
    ],
    "shape_refresh_interval": [
        "Rigidbody Shape Refresh Interval",
        "刚体形状刷新间隔",
        "剛体形状の更新間隔",
    ],
    "shape_refresh_interval_tip": [
        "If you feel laggy in rigidbody modify mode, increase refresh interval time",
        "如果您感觉在刚体修改模式下卡顿，请增加刷新间隔时间",
        "剛体編集モードを使用していてカクツキを感じた場合は、リフレッシュ間隔時間を延長してください。",
    ],
    "soft_connection": [
        "Soft Connection",
        "软连接",
        "ソフトコネクション",
    ],
    "is_show_soft_connection": [
        "Show Soft Connection",
        "显示软连接",
        "ソフトコネクションを表示",
    ],
    "pair": [
        "Pair",
        "成对",
        "ペア",
    ],
    "tube": [
        "Tube",
        "管状",
        "チューブ",
    ],
    "plane": [
        "Planar",
        "面状",
        "プレーン",
    ],
    "set_soft_connection": [
        "Set Soft Connection Param",
        "设置软连接参数",
        "ソフト接続パラメータの設定",
    ],
    "create_soft_connection": [
        "Create Soft Connection",
        "创建软连接",
        "ソフトコネクションの作成",
    ],
    "delete_soft_connection": [
        "Delete Soft Connection",
        "删除软连接",
        "ソフトコネクションの削除",
    ],
    "no_armature_selected": [
        "No Armature Selected",
        "未选择骨架",
        "アーマチュアが選択されていません",
    ],
    "count": [
        "Count",
        "数量",
        "数",
    ],
    "no_soft_connections": [
        "No Soft Connections",
        "无软连接",
        "ソフトコネクションなし",
    ],
    "bone": [
        "Bone",
        "骨骼",
        "骨",
    ],
    "playback_frame_discontinuous": [
        'Playback frames are discontinuous, please check whether "Play Every Frame" is selected',
        '播放帧不连续，请检查是否已经选中了"Play Every Frame"',
        "再生フレームが不連続です。「Play Every Frame」が選択されているかどうかを確認してください",
    ],
    "create_additional_constraint": [
        "Create Addtional Constraint",
        "创建额外的约束",
        "追加のコンストレイントを作成する",
    ],
    "are_you_sure": [
        "Are you sure?",
        "你确定吗？",
        "本当にですか？",
    ],
    "delete_additional_constraint": [
        "Delete Addtional Constraint",
        "删除额外的约束",
        "追加のコンストレイントの削除",
    ],
    "sub_step_num_tips": [
        "Split one animation frame into multiple small frames, and simulation them. Used to solve the penetration problem of high-speed moving objects. This is performance heavy operation,if not necessary, set it as 1.",
        "将一个动画帧拆分成多个小帧，然后进行模拟。用于解决高速运动物体的穿透问题。这是性能消耗很大的操作，如无必要，请设置为1。",
        "1 つのアニメーション フレームを複数の小さなフレームに分割し、シミュレーションします。高速移動するオブジェクトの貫通問題を解決するために使用されます。これはパフォーマンスに大きな負荷がかかる操作なので、必要ない場合は 1 に設定してください。",
    ],
    "preset": [
        "Preset",
        "预设",
        "プリセット",
    ],
    "rigidbody_preset": [
        "Rigidbody Preset",
        "刚体预设",
        "剛体のプリセット",
    ],
    "apply_rigidbody_preset_tips": [
        "Apply the current preset to the selected rigidbody. After applying, the selected rigidbody data will be overwritten by the preset parameters",
        "将当前预设应用到选中刚体上。应用后，选中的刚体数据会被预设参数覆盖",
        "選択した剛体に現在のプリセットを適用します。適用後、選択した剛体のデータはプリセットパラメータによって上書きされます。",
    ],
    "save_current_rigidody_preset": [
        "Save Current Rigidody As Preset",
        "保存当前刚体作为预设",
        "現在の剛体をプリセットとして保存します",
    ],
    "save_rigidbody_preset": [
        "Save Rigidbody Preset",
        "保存刚体预设",
        "剛体プリセットの保存",
    ],
    "apply_rigidbody_preset": [
        "Apply Rigidbody Preset",
        "应用刚体预设",
        "剛体プリセットを適用する",
    ],
    "add_rigidbody_preset": [
        "Add Rigidbody Preset",
        "添加刚体预设",
        "剛体プリセットを追加する",
    ],
    "delete_rigidbody_preset": [
        "Delete Rigidbody Preset",
        "删除刚体预设",
        "剛体プリセットの保存",
    ],
    "get_rigidbody_data_fail": [
        "Failed to obtain rigid body data",
        "获取刚体数据失败",
        "剛体データの取得に失敗しました",
    ],
    "success_save": [
        "Successfully Save",
        "成功保存",
        "保存に成功しました",
    ],
    "save_rigidbody_preset_tips": [
        "Save the current rigidbody parameters to the preset. After saving, the selected preset parameters will be overwritten",
        "将当前刚体参数保存到预设。保存后，选中的预设参数将会被覆盖",
        "現在の剛体パラメータをプリセットに保存します。保存後、選択したプリセットパラメータは上書きされます。",
    ],
    "delete_rigidbody_preset_tips": [
        "The selected preset will be deleted",
        "选中的预设将会被删除",
        "選択したプリセットは削除されます",
    ],
    "preset_name": [
        "Preset Name",
        "预设名",
        "デフォルト名",
    ],
    "preset_name_empty": [
        "Preset Name is Empty",
        "预设名为空",
        "プリセット名が空です",
    ],
    "chain_length_inconsistent": [
        "bone chain count inconsistent",
        "骨链数量不一致",
        "ボーンチェーンの数が一致していません",
    ],
    "has_gravity": [
        "Enable gravity",
        "开启重力",
        "重力を有効にする",
    ],
    "has_gravity_desc": [
        "Controls whether the rigid body is affected by gravity",
        "控制该刚体是否受到重力的作用",
        "リジッド ボディが重力の影響を受けるかどうかを制御します",
    ],
    "regenerate_all_drivers": [
        "Regenerate all Drivers",
        "重新生成所有驱动器",
        "すべてのドライバーを再生成",
    ],
    "regenerate_all_drivers_tips": [
        "Make sure all kinematic rigidbody drivers exist",
        "确保所有kinematic刚体驱动器都存在",
        "すべてのkinematic剛体ドライバーが存在することを確認する",
    ],
    "select_all_physics_bones": [
        "Select All Physics Bones",
        "选择所有物理骨骼",
        "すべての物理ボーンを選択",
    ],
    "centroid": [
        "Centroid",
        "重心",
        "重心",
    ],
    "calculate_by_vertices": [
        "Calculate by vertices",
        "根据顶点计算",
        "頂点ごとに計算",
    ],
    "tail_of_bone": [
        "Tail of bone",
        "骨骼尾部",
        "骨の尾",
    ],
    "mid_of_bone": [
        "Midpoint of bone",
        "骨骼中点",
        "骨の中点",
    ],
    "reset_rigidbody_transform": [
        "Reset rigidbody transform",
        "重置刚体变换",
        "剛体変換をリセット",
    ],
    "bone_has_no_weighted_mesh": [
        "Bone has no weighted mesh",
        "骨骼没有权重网格",
        "ボーンにはウェイト付けされたメッシュがありません",
    ],
    "armature_has_no_bind_mesh": [
        "Armature has no bind mesh",
        "骨架没有绑定网格",
        "アーマチュアにバインドされたメッシュがありません",
    ],
    "generate_rigidbody_shape_by_weight_mesh": [
        "Generate Rigidbody Shape By Weighted Mesh",
        "根据权重网格生成刚体形状",
        "ウェイトメッシュによる剛体形状の生成",
    ],
    "is_collide_with_neighbor_bone": [
        "Collide With Neighbor Bone",
        "与相邻骨骼碰撞",
        "隣接するボーンと衝突",
    ],
    "is_collide_with_neighbor_desc": [
        "If enable, the rigidbody will collide with neighbor bone(bones with parent-child relation)",
        "如果启用，刚体将与相邻骨骼（具有父子关系的骨骼）发生碰撞",
        "有効にすると、剛体は隣接するボーン（親子関係にあるボーン）と衝突します",
    ],
    "animation_playback_start_physx": [
        "Starting animation playback, launching PhysX simulation",
        "开始动画播放处理，启动PhysX模拟",
        "アニメーション再生を開始し、PhysXシミュレーションを起動します",
    ],
    "animation_playback_stop_physx": [
        "Animation playback ended, stopping PhysX simulation",
        "动画播放结束，停止PhysX模拟",
        "アニメーション再生が終了し、PhysXシミュレーションを停止します",
    ],
    "send_frame_data_to_physx": [
        "Sending frame data to PhysX - Frame: {frame}",
        "发送帧数据到PhysX - 帧: {frame}",
        "フレームデータをPhysXに送信中 - フレーム: {frame}",
    ],
    "physx_message": [
        "PhysX message: {msg}",
        "PhysX消息: {msg}",
        "PhysXメッセージ: {msg}",
    ],
    "stopping_physx_process": [
        "Stopping PhysX process...",
        "正在停止PhysX进程...",
        "PhysXプロセスを停止中...",
    ]
}
