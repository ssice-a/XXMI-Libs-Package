# 异环 Fork 修改说明

本文档面向模组作者、工具作者和后续维护者，说明本 fork 相比原版
3Dmigoto/XXMI 做了哪些异环专用改动，ini 应该怎么写，以及这些改动的边界和隐患。

本 fork 不是通用 3Dmigoto 语法扩展包。它专门针对异环当前渲染管线做了大量源码级 fast path，
目标是减少 ini 内的重复 HLSL、降低骨骼合并成本，并让大 IB 多子 mesh 的替换更稳定。

## 核心原则

1. 性能第一。热路径只做必要判断，不为了兼容宽松写法增加每个 draw/dispatch 的成本。
2. 复用第二。尽量复用现有 `TextureOverride`、`CommandList`、Resource 和绑定语法。
3. 整洁第三。新路径成立后，异环专用 ini 不再依赖旧的 `ShaderOverride + checktextureoverride` 触发链。

## 主要改动

### 无 check TextureOverride

原版常见写法是：

```ini
[ShaderOverride_XXX]
hash = ...
checktextureoverride = ib

[TextureOverride_YYY]
hash = ...
```

本 fork 为异环新增了直接在 `DrawIndexed` 入口命中的 TextureOverride fast path：

```ini
[TextureOverride_IB_4c512c5c_62346_52407]
hash = 4c512c5c
match_first_index = 52407
match_index_count = 62346
handling = skip
```

执行顺序：

```text
DrawIndexed
-> match_index_count fast table
-> match_first_index / draw context
-> 当前 IB resource hash
-> 执行 TextureOverride command list
-> 原 draw 或 skip
-> 执行 post command list
```

注意：

- `hash` 在这条 fast path 中表示当前绑定 IB 的完整 resource hash。
- 第一层预过滤必须写精确 `match_index_count`。
- 大 IB 内子 mesh 依赖 `match_first_index` 区分。
- 第一版只面向 `DrawIndexed`，不覆盖 indirect/instanced 入口。
- 不使用 region hash，不对大 IB 内局部区域重新算 hash。

### 命中后资源绑定

无 check 入口命中后，TextureOverride 内可以继续使用普通槽位绑定：

```ini
ib = ResourcePart_4c512c5c_62346_52407_part00_IB
ps-t5 = ResourceT5
ps-t7 = ResourceT7
```

也可以使用新增的智能匹配：

```ini
match = vs, 9f1ca2bd, ResourcePart_4c512c5c_62346_52407_part00_Texcoord
match = vb, dynamic, ResourcePart_4c512c5c_62346_52407_part00_RuntimeSkinnedPositionVB
match = vs, dynamic_prev, ResourcePart_4c512c5c_62346_52407_part00_RuntimePrevSkinnedPosition
```

`match = stage, hash, Resource` 会在全局扫描范围内查找当前绑定资源 hash，
找到后把对应槽位替换成目标 Resource。扫描范围由 `d3dx.ini` 控制：

```ini
[FastTextureOverride]
match_vb_slots = 0
match_vs_slots = 3-8
match_ps_slots = 0-8,18-24
auto_restore_draw_slots = 1
; auto_restore_dispatch_slots = 0
```

建议：

- 槽位明确且游戏后续不会继承错误状态时，可以直接用 `ps-t7 = Resource...`，成本最低。
- 槽位会在不同 pass 间错位时，用 `match = ...`。
- `match = dynamic_prev` 前应先执行同一 draw 的 `match = vb, dynamic, ...`，用 VB 锁定当前实例。

### 自动恢复 touched slots

`auto_restore_draw_slots = 1` 会在 fast TextureOverride draw 作用域结束后，恢复本次确实触碰过的
IB/VB/VS/PS 槽位。

它解决的问题是：异环很多连续 draw 会继承前一个状态，如果我们改了 IB/VB/VS/PS 槽位而不恢复，
后续原游戏 draw 可能消失或错绑。

`auto_restore_dispatch_slots` 已严格默认关闭，且不建议开启。Collector post run 使用 NTMI Core 私有
CS 高位槽位，并在命令末尾显式 `null` 清理；不要依赖自动恢复继承的原游戏 CS 状态。

旧键 `auto_restore_touched_slots` 已废弃并被忽略。

注意：

- 该开关会影响调试。开启后 FrameAnalysis 看到的是恢复后的游戏槽位，不一定是替换时的中间状态。
- 自动恢复只恢复槽位绑定，不回滚 CustomShader 写入的资源内容。
- 当前实现按 touched slot 恢复，避免全局每 draw 恢复造成性能回归。

## Collector 骨骼收集

异环的骨骼数据不适合用“每段都 dispatch 一次 HLSL 收集”的老方案。

原因：

- 游戏会对角色主体、残影、阴影、特效等阶段传入大量骨骼数据。
- 残影可能使用上一帧、上上帧等不同 pose。
- 多角色同屏时，同一角色资源会出现多个实例。
- 不做判断会后写覆盖前写；做大量判断又会导致 dispatch 数量膨胀。

本 fork 新增 `Collector*` section。它在 CS 阶段做轻量收集：

```ini
[CollectorSkinPart_4c512c5c]
group = cs-u1
match_cs_t0_hash = bed2036c
match_cs_u0_hash = 4c1f57af
match_cs_u1_hash = 689792de
collect = write, cs-t0, cs-cb0[1]
if cs-cb0[1] == 12675 && cs-cb0[2] == 14431
  post collect = build, Resource\NTMIv1\RuntimeGlobalT0
  map = cs-u1:ResourcePart_4c512c5c_52407_0_part00_RuntimeSkinnedPosition, cs-u1:ResourcePart_4c512c5c_52407_0_part00_RuntimeSkinnedPositionVB, cs-u0:ResourcePart_4c512c5c_52407_0_part00_RuntimeSkinnedNormal
  map = cs-u1:ResourcePart_4c512c5c_62346_52407_part00_RuntimeSkinnedPosition, cs-u1:ResourcePart_4c512c5c_62346_52407_part00_RuntimeSkinnedPositionVB, cs-u0:ResourcePart_4c512c5c_62346_52407_part00_RuntimeSkinnedNormal
  post run = CommandList_SkinParts_4c512c5c
endif
```

含义：

- `group = cs-u1`：用当前 `cs-u1` 底层 resource pointer 分组。不同角色实例、主体/残影阶段只要输出资源不同，就不会混在一起。
- `match_cs_*_hash`：用槽位资源 hash 过滤目标 CS 状态，不依赖 CS shader hash。
- `collect = write, cs-t0, cs-cb0[1]`：把当前 `cs-t0` 作为局部骨骼段记录下来，key 是 `cs-cb0[1]`。同 key 后写覆盖前写。
- `if cs-cb0[...]`：判断当前 dispatch 是否是一轮收集结束点。
- `post collect = build`：原游戏当前 dispatch 执行完后，按 key 从小到大把当前 group 的 `cs-t0` 拼成全局骨骼池。
- `map = ...`：每个子部件一条，显式声明原游戏输出槽位到动态输出 Resource 的映射。
- `post run`：运行角色后处理 CommandList，通常调用 NTMI Core 里的通用蒙皮 HLSL。

全局骨骼池推荐放在 Core 命名空间中，例如 `Resource\NTMIv1\RuntimeGlobalT0`。它是临时 scratch buffer，
多个角色、多个 mod 可以共享同一份；Collector build 后必须立刻 post skin，把结果写入各自的动态输出资源。

旧写法 `post collect = build, Atlas, cs-uN:Resource...` 仍兼容，但不推荐。推荐把 build 和 map 分开，
这样每个子部件一条 `map`，工具生成和人工检查都更清楚。

ini parser 当前不支持普通 value 换行续写，所以不要写成：

```ini
map = cs-u1:ResourceA,
      cs-u1:ResourceB,
      cs-u0:ResourceC
```

应写成单行一条 `map`。

## 动态资源区

动态资源本质是同一个 Resource 的多个 runtime slot，用来保存多实例或多阶段的蒙皮输出。

示例：

```ini
[ResourcePart_4c512c5c_62346_52407_part00_RuntimeSkinnedPositionVB]
dynamic_slots = 16
type = Buffer
stride = 12
```

Collector build 成功后，会按当前 group 分配 dynamic slot，并建立：

```text
原游戏输出 resource pointer + 目标 Resource -> dynamic slot
```

后续 draw 中：

```ini
match = vb, dynamic, ResourcePart_4c512c5c_62346_52407_part00_RuntimeSkinnedPositionVB
```

会根据当前绑定的原游戏 resource pointer 查表，自动绑定该实例对应的动态 VB。

两层区分：

- 多角色/同角色同屏：靠 `group = cs-u1` 的 resource pointer 区分。
- 同一角色内不同部位：靠 `ResourcePart_...` 目标 Resource 区分。

隐患：

- 如果游戏复用同一个 `cs-u1` 输出 resource pointer 表示两个不同实例，会被视为同一 group。
- `dynamic_slots` 必须大于等于可能同时存在的实例/阶段数量，否则 slot 轮换会覆盖仍被使用的数据。
- `map` 中声明的 Resource 必须和 draw 侧 `match = dynamic` 使用的 Resource 对应。

## TAA previous position

异环某些 pass 需要上一帧蒙皮 position 来计算 TAA/velocity。

本 fork 提供：

```ini
[ResourcePart_..._RuntimePrevSkinnedPosition]
dynamic_slots = 16
dynamic_prev_of = ResourcePart_..._RuntimeSkinnedPosition
type = Buffer
format = R32_FLOAT
```

draw 侧写：

```ini
match = vb, dynamic, ResourcePart_..._RuntimeSkinnedPositionVB
match = vs, dynamic_prev, ResourcePart_..._RuntimePrevSkinnedPosition
```

语义：

- `dynamic_prev_of` 表示该 Resource 使用目标 current Resource 的历史 slot。
- `dynamic_prev` 不单独用 hash 决定实例，而是依赖前面的 `vb dynamic` 锁定当前 draw。
- 找不到历史 slot 时会退化到当前 slot，避免首帧或新实例空绑。

隐患：

- 真正正确的 previous 依赖游戏 previous resource pointer 与当前实例能被匹配上。
- 如果动态 slot 数不足，previous 可能被后来的实例覆盖。
- TAA 问题一般表现为速度/法线/边缘斑点，不一定是贴图问题。

## NTMI Core 与角色 ini 分工

Core 只放通用数据和通用 HLSL，不放角色/游戏特定 collector。

推荐分工：

- `Core\NTMI\NTMI-Skinning.ini`
  - 共享 scratch 资源 `ResourceRuntimeGlobalT0`
  - 通用 `CommandList\NTMIv1\SkinFromBoundSlots`
  - 通用 custom shader 绑定约定
- `Mods\<mod>\*-Data.ini`
  - palette、meta table 等静态数据
  - 使用独立 namespace，如 `Data_4c512c5c`
- `Mods\<mod>\<ib_hash>.ini`
  - Resource 定义
  - Collector
  - 角色 post skin CommandList
  - Draw replacement TextureOverride

当前通用 HLSL 约定：

```text
cs-t64 = Resource\NTMIv1\RuntimeGlobalT0，Collector build 出来的全局骨骼池
cs-t65 = 当前 part 的 palette
cs-t66 = blend/index 输入
cs-t67 = frame/normal 输入
cs-t68 = position 输入
cs-u6  = normal/frame 输出 UAV
cs-u7  = position 输出 UAV
$\NTMIv1\vertex_count = 自己导出的顶点数
```

`vertex_count` 是自定义模型该 part 的顶点数，不是 index count。

## Blender 导入导出工具需要输出什么

工具至少需要生成：

1. 每个 part 的 IB、position、blend、frame/normal、texcoord、outline 等静态资源。
2. 每个 part 的动态输出资源：
   - RuntimeSkinnedPosition
   - RuntimeSkinnedPositionVB
   - RuntimeSkinnedNormal
   - RuntimePrevSkinnedPosition
3. 每个 part 的 palette，描述本 part 如何从全局骨骼池取骨骼。
4. Collector：
   - `group`
   - `match_cs_*_hash`
   - `collect`
   - 结束条件 `if cs-cb0[...]`
   - `post collect = build`
   - 每个 part 一条 `map`
   - `post run`
5. 一个扁平化的 `CommandList_SkinParts_<ib_hash>`，按 part 顺序绑定 palette/输入/输出并调用 Core。
6. Draw replacement TextureOverride：
   - `hash`
   - `match_first_index`
   - `match_index_count`
   - `handling = skip`
   - `ib = ...`
   - `match = vb, dynamic, ...`
   - `match = vs, dynamic_prev, ...`
   - `match = vs, dynamic, ...`
   - 必要的静态 `match` 或显式槽位绑定
   - `drawindexed`

工具不应生成：

- `ShaderOverride + checktextureoverride = ib` 作为异环主路径。
- 每个局部骨骼段一次 dispatch 的 BoneStore 收集逻辑。
- 每个 part 一个额外 skin wrapper；推荐生成单个扁平化 `CommandList_SkinParts_<ib_hash>`。
- Core 内的角色专用 Collector。

## 性能注意事项

- 关闭不需要的 hunting、FrameAnalysis、日志和 texture update tracking。
- `match_ps_slots` 范围越大，PS 智能匹配越贵；确定槽位时优先显式 `ps-tN = Resource`。
- Collector 只 shadow 关心的 CS CB 槽位，不做 GPU readback；缺 shadow 时跳过。
- `auto_restore_draw_slots` 只应在需要防止 draw 状态污染时开启。
- `auto_restore_dispatch_slots` 默认关闭。NTMI/Collector 的 CS 槽位请使用高位私有槽位并显式清空。
- `post run` 中不要写多余的槽位；写了就可能触发 restore 和额外状态同步。
- 全局骨骼池只作为临时工作资源：build 后立刻 post skin 并保存动态输出，不应依赖它跨 draw 保留语义。

## 常见问题

### 为什么不用 shader hash 作为入口？

异环同一角色会在 depth、gbuffer、velocity、outline、残影等 pass 中使用不同 VS/PS。
shader hash 更新后很容易全部失效；IB hash + `match_first_index` / `match_index_count` 更贴近子 mesh 身份。

### 为什么 Collector 要用 group？

因为同屏多实例和残影阶段会拥有不同输出资源。`group = cs-u1` 让每个输出 resource pointer
拥有独立收集记录和 dynamic slot，避免动作串。

### 一个角色内不同部位怎么区分？

同一个 group 下，不同 part 使用不同 `ResourcePart_...`。动态查表键是
“原游戏 resource pointer + 目标 Resource”，不是单独的 resource pointer。

### 为什么 `map` 要显式写三项？

因为 position SRV、position VB、normal 是三个不同用途的动态资源。显式写出来能让工具和人都清楚：
这个 part 的输出有哪些，后续 draw 侧应该匹配哪些 Resource。

### `post collect = build` 后面还能继续写旧的映射参数吗？

源码仍兼容，但推荐改成多条 `map = ...`。旧写法过长，不利于工具生成和人工排错。
## 2026-05-03：Draw 触发 Collector Finalize

这一版解决的是异环中最麻烦的一类不稳定性：同一个角色在不同视角、残影/交互状态、同屏多实例时，游戏的 CS dispatch 顺序并不总是稳定。旧的 `if cs-cb0[...] -> post collect/post run` 把“最后一次 dispatch”当成蒙皮触发点，一旦顺序变化，可能会把别的阶段的骨骼池当成当前 draw 的骨骼池，导致蒙皮错乱。

新推荐语义是：

```ini
[CollectorSkinPart_4c512c5c]
group = cs-u1
match_cs_t0_hash = bed2036c
match_cs_u0_hash = 4c1f57af
match_cs_u1_hash = 689792de
collect = write, cs-t0, cs-cb0[1]
build = Resource\NTMIv1\RuntimeGlobalT0
map = cs-u1:ResourcePart_4c512c5c_52407_0_part00_RuntimeSkinnedPosition, cs-u1:ResourcePart_4c512c5c_52407_0_part00_RuntimeSkinnedPositionVB, cs-u0:ResourcePart_4c512c5c_52407_0_part00_RuntimeSkinnedNormal
run = CommandList_SkinParts_4c512c5c

[TextureOverride_IB_4c512c5c_52407_0]
hash = 4c512c5c
match_first_index = 0
match_index_count = 52407
handling = skip
collector = CollectorSkinPart_4c512c5c, vb0
ib = ResourcePart_4c512c5c_52407_0_part00_IB
match = vb, dynamic, ResourcePart_4c512c5c_52407_0_part00_RuntimeSkinnedPositionVB
match = vs, dynamic_prev, ResourcePart_4c512c5c_52407_0_part00_RuntimePrevSkinnedPosition
drawindexed = 45321,0,0
```

执行流程变为：

1. CS 阶段只负责收集：按 `match_cs_*_hash` 和 `collect` 写入当前 `group` 的骨骼段。
2. 收集时同时快照 `map = cs-u*:Resource...` 里的源 resource pointer。后续 draw 触发 finalize 时不再读取当时的 CS 槽位，避免被别的 dispatch 污染。
3. TextureOverride 命中 draw 后，`collector = CollectorXXX, vb0` 使用当前 draw 的原始 `vb0` resource pointer 找到对应 collector group。
4. 找到 group 后才 build `Resource\NTMIv1\RuntimeGlobalT0`，建立 dynamic mapping，并执行 `run = CommandList...` 完成蒙皮。
5. 后续 `match = vb, dynamic, Resource...` / `match = vs, dynamic_prev, Resource...` 使用刚建立的 dynamic slot 绑定正确实例。

这样三类情况都按同一条规则处理：

- 同角色不同视角 dispatch 顺序变化：draw 侧用当前 draw 的真实 `vb0` 反查 group，不再依赖“哪一次 dispatch 是最后一次”。
- 残影/交互等同 IB 不同蒙皮数据：只要输出资源不同，`group = cs-u1` 会分到不同组。
- 多个相同角色同屏：每个实例的 `cs-u1 -> vb0` resource pointer 不同，dynamic slot 独立分配。

旧写法仍兼容：

```ini
if cs-cb0[1] == 12675 && cs-cb0[2] == 14431
  post collect = build, Resource\NTMIv1\RuntimeGlobalT0
  post run = CommandList_SkinParts_4c512c5c
endif
```

但对异环角色主路径不推荐继续使用。它适合 dispatch 顺序稳定、确实能可靠识别结束段的场景。

失败处理采用严格报错，不做静默 fallback。也就是说：

- 找不到 collector section；
- draw 源槽位未绑定；
- 当前 draw 的 `vb0` 找不到已收集 group；
- BoneAtlas build 失败；
- dynamic map 源资源不完整；

都会按仓库现有 warning 风格输出 `Collector finalize failed`，并让 mod 结果显式失败。这里不自动回滚原 draw，因为静默 fallback 会掩盖 collector 条件或映射错误，反而干扰排查。

注意事项：

- `collector = ..., vb0` 会自动把对应 VB 槽位纳入轻量跟踪；通常不需要额外靠 `match_vb_slots = 0` 才能读取。
- `map` 的源指针在 collect 命中时快照，因此 `map` 必须写全该 part 后续 draw 要使用的动态输出资源。
- `build` 后的全局骨骼池仍是 scratch buffer，只保证本次 finalize/post skin 立即使用，不建议跨 draw 保存语义。
- 若游戏复用同一个 `cs-u1/vb0` resource pointer 表示多个不同实例，这一设计仍会把它们视为同一 group；这是资源指针分组的边界。
