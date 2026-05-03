# 异环 Fast Path 性能回归与优化计划

本文档记录 2026-05-02 的固定视角 DLL 二分测试结论，以及后续源码优化方向。
它不替代 `YihuanFastTextureOverrideDesign.md`，只约束性能回归修复阶段。

## 测试结论

测试条件：

- 使用同一位置、同一视角。
- `E:\yh\d3dx.ini` 中 `include_recursive = Mods`、`Core\NTMI`、`[FastTextureOverride]`
  均处于注释状态。
- `hunting = 0`，`track_region_hashes = 0`。
- 性能截图以游戏内 Performance Monitor 的 FPS 为准。

版本结果：

| DLL | 对应提交 | FPS | 结论 |
| --- | --- | ---: | --- |
| `00_origin-master` | `99a79750` | 100.5 | 上游基线正常 |
| `02_collector` | `589d1248` | 103.4 | Collector v1 本身无稳定回归 |
| `02b_shadow-cache` | `72d2bc97` | 103.9 | CB shadow 本身无稳定回归 |
| `03_dynamic-resource` | `d89fa303` | 75.6 | 第一处稳定回归 |
| `04_auto-restore` | `bc88b2a4` | 60.4 | 第二处稳定回归 |
| `05_prev-copy` | `6346ccd4` | 61.1 | prev-copy 不是本轮主要回归 |
| `06_cs-auto-restore` | `9531df78` | 49.7 | 第三处稳定回归 |
| `07_v1` | `7b4472f6` | 49.1 | 与 06 基本一致 |
| `current` | `ec5237b3` | 49.3 | 与 06/07 基本一致 |

因此三段稳定回归分别是：

1. `72d2bc97 -> d89fa303`：动态资源区 / logical resource tracking。
2. `d89fa303 -> bc88b2a4`：draw 侧自动恢复 touched slots。
3. `6346ccd4 -> 9531df78`：Collector post run 的 CS 槽位自动恢复。

## 第一回归：DrawContext 被 restore 状态膨胀

`d89fa303` 引入：

- `CustomResource::dynamic_slots` 与 `dynamic_instances`。
- `ResourceCopyTarget::ActiveCustomResource()`。
- `HackerContext::ResolveActiveCustomResource()`。
- `mFastDynamicResourceMappings`。
- `logical_hash` / `logical_resource` 跟踪。
- `match = dynamic` 的槽位查找。
- draw 侧 restore 状态：
  - `fast_texture_restore_touched`
  - `fast_texture_vb_restore[]`
  - `fast_texture_vs_restore[]`
  - `fast_texture_ps_restore[]`

更精确的第一嫌疑不是动态资源本身，而是 `DrawContext` 在 `d89fa303` 开始携带 restore 槽位数组：

- `72d2bc97` 的 `DrawContext` 只有 shader/post command/call_info 等旧状态。
- `d89fa303` 的 `DrawContext` 增加了 VB/VS/PS restore 数组，并在析构时调用
  `ClearFastTextureRestoreSlots()`。
- 每个 `Draw` / `DrawIndexed` 都会创建一个栈上的 `DrawContext`。
- 即使 ini 全关、`auto_restore_draw_slots` 没启用、没有任何 fast override 命中，也会付出
  `DrawContext` 变大、缓存污染、析构逐槽 `Clear()` 的成本。

这解释了为什么第一刀能在空 ini 固定视角下直接从约 103fps 掉到约 75fps：它不是 GPU copy，
也不是 Performance Monitor 中某个显眼分类，而是每个 draw 都发生的 CPU 内存/对象生命周期成本。
游戏每帧一千多个 draw 时，这类“小成本”会被放大成稳定 1/4 帧率损失。

动态资源相关逻辑仍然是第二嫌疑，因为它也进入了部分公共路径：

- `ResourceCopyTarget::GetResource()` / `BindFlags()` / `ResourceCopyOperation::run()` 即使普通
  `Resource` 也要经过 `ActiveCustomResource()`。
- `VertexBufferBinding` / `FastShaderResourceBinding` 增加 logical state，相关清理和同步更复杂。
- `ResolveFastTextureSlotResource()` 会把槽位 resource pointer 作为动态匹配依据，这条路径必须只在
  确实有 dynamic match 时可达。

优化原则：

- `DrawContext` / `DispatchContext` 默认必须保持轻量，不能因为可选 restore 功能膨胀所有 draw。
- restore context 只能在明确需要自动恢复的作用域中懒创建。
- 没有 `dynamic_slots`、没有 `match = dynamic/dynamic_prev`、没有 Collector dynamic mapping 时，动态资源系统必须是零成本。
- 普通 `Resource` 和普通 hash match 不应调用 `ActiveCustomResource()`。
- logical resource 只服务 dynamic match，不应污染普通 static hash match 的热路径。

建议方案：

0. 先拆 restore context：
   - `DrawContext` 不再继承或内嵌 restore 槽位数组。
   - `DispatchContext` 不再继承或内嵌 restore 槽位数组。
   - `mFastTextureRestoreContext` 只在 `auto_restore_draw_slots = 1` 且已经进入 fast override
     作用域时指向一个懒创建对象。
   - 无命中、无自动恢复、空 ini 的 draw 路径不创建、不清理 restore 数组。
1. 增加全局布尔：
   - `G->mFastDynamicResourcesEnabled`
   - `G->mFastDynamicMatchEnabled`
   - `G->mFastDynamicPrevEnabled`
2. 解析 ini 后根据实际内容一次性计算：
   - 任意 `[Resource] dynamic_slots > 0` 才启用 dynamic resource。
   - 任意 `match = *, dynamic, Resource` 才启用 dynamic match。
   - 任意 `dynamic_prev_of` / `match = vs, dynamic_prev, Resource` 才启用 dynamic prev。
3. `ResourceCopyTarget::ActiveCustomResource()` 先做超短路：
   - 如果 `!G->mFastDynamicResourcesEnabled`，直接返回 `custom_resource`。
   - 如果 `custom_resource->dynamic_slots <= 0`，直接返回 `custom_resource`。
4. `ResourceCopyOperation::run()` 中只在目标 `Resource` 真的有 `dynamic_slots > 0` 时创建
   `active_dst` 变体；普通资源保持旧逻辑。
5. `mFastDynamicResourceMappings` 只在 collector dynamic mapping 存在时维护。
6. `logical_resource` 只在 dynamic match 的 `RunFastTextureResourceCopy()` 中写入；普通 hash match
   继续只写 logical hash 或完全不写 logical state。

验收目标：

- 在当前空 ini / 无 fast section 的测试场景中，`current` 应恢复到 `02b` 接近水平。
- 如果只启用 static hash match，不启用 dynamic match，FPS 不应接近 `03` 的 75fps。
- 如果只做 restore context 拆除就能让 FPS 大幅回升，说明第一刀主因已经确认；dynamic 冷路径作为第二步继续压榨。

实施记录：

- 2026-05-02：已先实施 restore context 懒作用域化。
- `DrawContext` / `DispatchContext` 已不再继承 `FastTextureRestoreContext`。
- draw 侧只在 fast TextureOverride 命中且 `auto_restore_draw_slots = 1` 时创建 restore scope。
- collector post run 侧的自动恢复已拆到 `auto_restore_dispatch_slots`，默认关闭。
- Release x64 通过 MSBuild 构建。
- 游戏内空 ini 固定视角复测约 102.8fps，第一回归主因确认。
- fast TextureOverride 的 exact draw key 建议单 owner：
  - 同一个 `hash + match_first_index + match_index_count` 不应由多个 fast TextureOverride 同时抢占。
  - 多个 owner 会让前一个 override 改过的槽位污染后一个 override 的 `match = 原始hash` 判断。
  - 按性能第一原则，不在热路径做多 owner 兼容；冲突应由 ini/命名空间层解决。

## 第二回归：Draw 侧 Auto Restore 成本过高

`bc88b2a4` 引入：

- `BackupFastTextureTouchedTarget()`。
- `BackupFastTextureTouchedSlot()`。
- `RestoreFastTextureTouchedSlots()`。
- `ResourceCopyTarget::SetResource()` 和 `ResourceCopyOperation::run()` 中自动调用 backup。

核心风险：

- `IAGetIndexBuffer`、`IAGetVertexBuffers`、`VSGetShaderResources`、`PSGetShaderResources`
  都是 D3D immediate context 状态查询，频繁调用容易让 CPU/GPU pipeline 更难并行。
- 当前 backup 被挂在通用 `SetResource()` / `ResourceCopyOperation::run()` 上，语义太宽。
- 自动恢复应该是明确作用域能力，不应该成为所有 command list resource copy 的隐形成本。

优化原则：

- 默认关闭。
- 只有在 fast override 命中或 Collector post run 的明确作用域内才允许 backup。
- 只恢复实际 touched slots。
- 用户显式写普通 `ps-t5 = ResourceT5` 时，不应因为全局开关让所有普通 copy 都进入 backup 检查。

建议方案：

1. 将 `mFastTextureRestoreContext` 拆成两个作用域：
   - draw fast override restore scope。
   - collector post restore scope。
2. `ResourceCopyTarget::SetResource()` 不再无条件调用 `BackupFastTextureTouchedTarget()`。
3. 改为在 fast action 执行器外层包装：
   - 执行 `match = ...`、`ib = ...`、`vb = ...` 等会触碰 pipeline slot 的命令前，显式 backup。
   - 纯 `ResourceA = copy ResourceB` 不触碰 pipeline slot，不 backup。
4. 对 draw 侧自动恢复继续由 `[FastTextureOverride] auto_restore_draw_slots = 1` 控制。
5. Collector/dispatch 恢复拆到独立开关 `auto_restore_dispatch_slots`，默认严格关闭；旧键
   `auto_restore_touched_slots` 废弃并忽略。

验收目标：

- `auto_restore_draw_slots = 0` 时，`04` 的回归不应出现。
- `auto_restore_draw_slots = 1` 只在真正命中 fast override 时产生额外成本。

实施记录：

- 2026-05-02：已先实施 draw 侧 shadow backup 方案 A。
- `BackupFastTextureTouchedSlot()` 的 `ib`、`vb`、`vs`、`ps` 备份不再调用
  `IAGetIndexBuffer`、`IAGetVertexBuffers`、`VSGetShaderResources`、`PSGetShaderResources`。
- 备份数据改为来自 `mCurrentIndexBufferBinding`、`mCurrentVertexBuffersBindings`、
  `mFastCurrentVSSRV`、`mFastCurrentPSSRV`。
- `ResourceCopyTarget::SetResource()` 在写入 `ib/vb/vs/ps` 后同步更新 shadow state；
  因此即使两个 draw 之间游戏没有重新绑定槽位，后续备份/恢复仍能看到我们改过后的真实继承状态。
- `SyncFastTextureTrackedBinding()` 不再反查 D3D 状态，只写 logical hash/resource。
- 当 `auto_restore_draw_slots = 1` 且存在 fast TextureOverride 表时，
  `IASetVertexBuffers`、`VSSetShaderResources`、`PSSetShaderResources` 会维护轻量 shadow；
  这里只做指针赋值和失效 hash，不算 hash、不 AddRef、不 GetResource。
- CS SRV/UAV/CB 的 post restore 仍保留在第三回归处理，不混入本次 draw 侧修复。
- Release x64 通过 MSBuild 构建。

## 第三回归：Collector CS Auto Restore 成本过高

`9531df78` 引入 Collector post run 的 CS 槽位恢复：

- `CSGetShaderResources`。
- `CSGetUnorderedAccessViews`。
- `CSGetConstantBuffers`。
- post run 后对应 `CSSet*` 恢复。

测试显示：

- `05_prev-copy` 约 61fps。
- `06_cs-auto-restore` 约 49.7fps。

说明第三段回归主要来自 CS restore，而不是 prev-copy。

最终原则：

- 当断即断，Collector/dispatch CS 自动恢复默认关闭，生产路径不依赖 `CSGet*` 或 shadow 恢复。
- `auto_restore_dispatch_slots` 仅保留为实验/调试开关，默认 `0`；ini 未写时也视为关闭。
- Collector post run 使用 NTMI Core 私有高位槽位，并在 command list 末尾显式 `null` 清空。

建议方案：

1. Collector tracking 已维护 `mCollectorCurrentCSSRV` / `mCollectorCurrentCSUAV` / `mCollectorCurrentCSCB`：
   - backup CS SRV/UAV/CB 时优先使用这些 shadow。
   - 只有 shadow 缺失时才允许 fallback 到 `CSGet*`，并计入性能统计。
2. Collector post command list 的 touched slots 应在解析期预扫描：
   - `cs-tN = ...`
   - `cs-uN = ...`
   - `cs-cbN = ...`
3. post run 进入前按 touched slot 列表从 shadow 复制备份，不做全量数组扫描，不调用 D3D Get。
4. post run 结束后只恢复 touched slot。
5. 如果某个 slot shadow 不可信，则给 warning 或跳过恢复，而不是默认 `CSGet*`。

验收目标：

- `06` 回到接近 `05_prev-copy`。
- Collector post run 仍不污染原游戏后续 dispatch。

实施记录：

- 2026-05-02：已实施第三刀第一版，Collector CS auto restore 改为 shadow backup。
- `BackupFastTextureTouchedSlot()` 的 `cs-t`、`cs-u`、`cs-cb` 备份优先读取
  `mCollectorCurrentCSSRV`、`mCollectorCurrentCSUAV`、`mCollectorCurrentCSCB`。
- shadow 已知时不调用 D3D `CSGet*`。
- shadow 未知但 command list 确实触碰该 CS 槽位时，只对该单槽位执行窄
  `CSGetShaderResources`、`CSGetUnorderedAccessViews` 或 `CSGetConstantBuffers` 备份。
  这是 correctness fallback，不回到全局 restore 扫描。
- `ResourceCopyTarget::SetResource()` 中 `cs-cb` 和 `cs-u` 的提前返回路径已补充
  `SyncFastTextureSetResource()`，避免 command list 写入后 shadow 不更新。
- `SyncFastTextureSetResource()` 已扩展到 `cs-t`、`cs-u`、`cs-cb`。
- 缺少 shadow 时不再把 unknown 当作 null；否则会清掉游戏原本继承的 CS 槽位。
- 当前 fallback 只发生在 post run 真正写入该槽位时，成本与 touched slot 数量成正比。
- 当前 parser 还没有递归预扫描 collector `post run` 的全部嵌套 command list touched slots；
  若某个游戏原本会在高位或低位 CS 槽位保留状态，而该槽位没有被 collector match/collect/post collect 覆盖，
  可能被恢复为 null。该问题已记录，后续如实际命中再做窄化 parser 预扫描。
- Release x64 通过 MSBuild 构建，DLL 已复制到 `E:\yh\d3d11.dll`。

正确性补充：

- 2026-05-02：已确认上述风险不是纯性能问题，而是正确性问题。
- Collector 的 `post run` 曾通过嵌套 command list 写入 `cs-t1/t2/t3/t64/t65/t66`、`cs-u0/u1` 等槽位；
  但 parser 目前主要只把 collector 的 match/collect/post collect 槽位加入 shadow。
- 如果某个被 `post run` 写入的槽位没有 shadow，restore 不能把 unknown 当作 null 恢复。
  否则会清掉游戏原本依赖继承的 CS 槽位。
- 在 `FrameAnalysis-2026-05-02-044336` 中，后续原游戏 f33 dispatch 只重新绑定
  `cs-u0/u1/t0`，低槽位 `cs-t1/t2/t3` 依赖之前的继承状态。
  因此 collector post run 后错误清槽，会导致后续原生蒙皮输入缺失，出现模型部分消失。
- 后续修复方向：
  1. restore entry 必须区分 `known null` 与 `unknown`。
  2. 只有 known backup 才允许恢复；unknown backup 默认不恢复，不能清槽。
  3. parser 应递归预扫描 collector `post run` 的 command list touched slots，尽量把需要恢复的槽位提前纳入 shadow。
- 2026-05-03：废弃 CS 自动恢复作为默认方案。NTMI Core HLSL ABI 改为私有高位槽位：
  `cs-t64/t65/t66/t67/t68` 与 `cs-u6/u7`。Collector post run 结束后显式清空这些槽位。

`dynamic_prev` 实施记录：

- 2026-05-02：`dynamic_prev` 改为通过游戏 previous resource pointer 查询历史 dynamic slot。
- `mFastDynamicResourceMappings` 不再每帧整表清空，改为 TTL 历史表，当前 TTL 为 120 帧。
- `dynamic` 仍要求映射来自当前帧，避免 collector 没跑时错误绑定 stale current。
- `dynamic_prev` 允许查询 TTL 历史；找不到 previous pointer 映射时 fallback 到当前 dynamic slot，保证首帧或新 group 不空绑。
- 日志中 `match dynamic_prev ... mapped=1` 表示 previous resource pointer 成功命中历史 slot；
  `mapped=0` 表示 fallback 到当前 slot。

## 后续性能边界

完成上述三段后再评估：

- command list interpreter 开销。
- `Resource = copy UAV` 的 publish copy 次数。
- dynamic match 槽位扫描是否需要预编译 action stream。
- 是否需要把 `[FastTextureOverride]` 的 static/dynamic match 合并成一次槽位快照。

暂不优先处理：

- `prev-copy` full copy。测试显示它不是当前空 ini / 固定视角主要回归。
- Collector CB shadow。`02b` 无回归。
- Shader hash / texture hash。当前截图中这些类别开销不是主因。

## 下一步执行顺序

1. 先拆 `DrawContext` / `DispatchContext` 中的 restore context，让空 ini draw 热路径恢复轻量。
2. 构建并复测当前 DLL 空 ini 固定视角。
3. 修 dynamic resource 冷路径。
4. 构建并复测 static-only / dynamic-disabled 场景。
5. 修 draw auto restore 作用域。
6. 构建并复测 `auto_restore_draw_slots = 0/1`。
7. 修 Collector CS restore 使用 shadow 而非 `CSGet*`。
8. 构建并复测完整 bohe ini。

每一步只改一个回归源，避免多个优化混在一起导致无法判断收益。
## 2026-05-03 Correctness Update：Collector Finalize 移到 Draw

性能优化后的下一处正确性问题来自 dispatch 顺序假设。异环在不同视角、残影、交互动作和同屏多实例下，角色蒙皮 CS 的顺序并不稳定；继续依赖 `if cs-cb0[...]` 在 dispatch 端立即 `post run`，会出现“收集到了骨骼，但发给了错误 draw”的问题。

新的热路径设计：

- Dispatch 只做轻量 collect，不运行蒙皮 command list。
- collect 命中时快照 `map = cs-u*:Resource...` 里的源 resource pointer。
- DrawIndexed fast TextureOverride 命中后，通过 `collector = CollectorXXX, vb0` 用当前 draw 的真实 VB resource pointer 找 group。
- 找到 group 后再 build 全局骨骼池、提交 dynamic mapping、执行 skin command list。

这不会回滚前面已经确认的性能优化：

- `collector = ..., vb0` 会把对应 VB 槽位加入轻量 shadow 跟踪，不需要全局 `IAGetVertexBuffers` 扫描。
- draw source 缺失时只在命中该 command 时窄 fallback 查询一次，不回到每 draw 查询。
- CS 自动恢复仍默认关闭，NTMI Core 继续使用高位私有 CS 槽位并显式清空。

失败策略：

- 不做 fallback 原 draw。
- 失败时按 overlay warning / log 风格输出 `Collector finalize failed`，包含 collector section、group resource 和 command 行。
- 这样可以暴露错误配置，避免“看起来没崩但骨骼/动态槽位其实错了”的隐性问题。
