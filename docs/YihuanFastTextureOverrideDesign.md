# Yihuan Fast TextureOverride Design

本文档记录异环这条优化路线的固定方向。目标不是扩展一套更通用的
3Dmigoto 语法，而是在当前游戏渲染管线下，把最热路径压到足够便宜。

## 约束优先级

1. 性能第一。每个 draw 上的额外工作都必须极少，不能为了兼容旧入口增加热路径判断。
2. 复用第二。继续复用现有 `TextureOverride`、`CommandList`、`match_*` 和资源绑定命令。
3. 整洁第三。新路径成立后，异环 draw 替换链路不再依赖 ShaderOverride 加 checktextureoverride 的旧触发方式。

## 当前观察

异环这一帧是典型延迟渲染。同一个角色/物体的大 IB 会在 depth、gbuffer、
motion、outline 等 pass 里反复 draw。VS/PS hash 会随 pass 变化，但
`IndexCount`、`StartIndexLocation` 和当前 IB 仍然稳定。

因此，角色/子 mesh 的 draw 级过滤不应以 shader hash 作为主入口。

## 固定决策

异环 draw 替换链路固定使用：

```text
IndexCount fast lookup -> match_* draw context -> current IB hash -> run matched TextureOverride
```

其中：

- 只针对 `DrawIndexed` 的当前 index buffer。
- `TextureOverride` 的 `hash` 在这条路径中解释为当前 IB hash。
- `match_index_count` 是第一层预过滤键，必须是精确值。
- `match_first_index` 用来定位大 IB 内的子 mesh，强烈要求配置。
- 其他 `match_*` 条件继续复用现有匹配逻辑。
- 命中后执行该 `TextureOverride` 的 pre/post command list。

推荐 ini 形态：

```ini
[TextureOverride_IB_xxxxxxxx_part]
hash = xxxxxxxx
match_index_count = 115740
match_first_index = 29448
handling = skip
run = CommandList_StoreSlots
; bind resources / drawindexed / restore...
```

不推荐，也不作为异环优化目标：

```ini
[ShaderOverride_SomeVS]
hash = ...
checktextureoverride = ib
```

## 当前实现状态

截至 2026-05-01，已经完成并通过游戏内帧分析验证的范围是：

- `TextureOverride` 可以在 `DrawIndexed` 入口直接命中，不再需要
  `ShaderOverride + checktextureoverride = ib`。
- fast table 使用 `match_index_count -> match_first_index -> candidates`，无候选 draw
  近似零成本退出；只有候选 draw 才读取当前 IB hash。
- `TextureOverride hash` 在这条快路径中表示当前绑定 IB 的完整 resource hash，
  第一阶段不使用 region hash。
- `[FastTextureOverride]` 的 `match_vb_slots` / `match_vs_slots` /
  `match_ps_slots` 已作为全局槽位扫描范围。
- `match = stage, hash, Resource` 已实现为有序 command-list 命令，
  可在同一个 override 里与 `drawindexed = auto` / `draw = from_caller`
  交替出现。
- 当前已实现的是静态 resource hash 匹配、Collector v1 的
  CS 收集 / CB shadow / BoneAtlas build / `post run` 触发，以及
  `dynamic_slots` + `match = ..., dynamic, Resource` 的同帧动态输出映射，
  以及 `dynamic_prev_of` + `match = vs, dynamic_prev, Resource` 的上一帧
  position 动态映射。
- `[FastTextureOverride] auto_restore_draw_slots = 1` 可显式开启 draw touched slot
  自动恢复；关闭时 frame analysis 会看到替换后的槽位，便于调试。
- `auto_restore_dispatch_slots` 默认关闭。Collector post run 使用私有高位 CS 槽位并显式清空。

## checktextureoverride 的作用

`checktextureoverride` 是原版 3Dmigoto 的通用桥接命令。它不是 match 语句，
而是从某个已经在运行的 command list 中，主动拿一个资源目标去查询
`TextureOverride`。

例如：

```ini
[ShaderOverride_SomeVS]
hash = ...
checktextureoverride = ib
```

运行逻辑是：

1. 当前 VS hash 命中 `ShaderOverride`。
2. 执行该 ShaderOverride 的 command list。
3. `checktextureoverride = ib` 读取当前绑定的 index buffer。
4. 计算或读取这个资源的 hash。
5. 在 `TextureOverride` 表中查这个 hash。
6. 再用 `match_first_index`、`match_index_count` 等 draw context 条件过滤。
7. 执行命中的 `TextureOverride` command list。

所以它的用途是：把 ShaderOverride、Present、Key、普通 CommandList 等入口，
转接到资源 hash 驱动的 TextureOverride。

## 为什么快路径不需要 checktextureoverride

异环优化路径已经在 `DrawIndexed` 本身拥有全部必要信息：

- `IndexCount`
- `StartIndexLocation`
- `BaseVertexLocation`
- 当前 IB 绑定状态
- 当前 draw 的 pre/post 执行时机

因此不需要先命中 ShaderOverride，再通过 `checktextureoverride = ib` 间接查询。
这层间接会带来额外命令执行、资源目标解析、pre/post 分发和常见 shader 上的重复检查。

快路径应直接在 `DrawIndexed` 入口完成候选筛选和 TextureOverride 执行。
这等价于把 `checktextureoverride = ib` 的必要功能内建进热路径，但只保留异环需要的
IB + draw 参数匹配能力。

## checktextureoverride 仍然适合的场景

这条异环 fast path 不使用 checktextureoverride，并不代表它在原版语义里无用。
它仍适合以下非热路径或通用场景：

- 从 `Present`、`Key`、`CommandList` 等非 draw 入口检查某个资源。
- 检查 `ps-t0`、`vs-t3`、`o0`、`oD` 等非 IB 目标。
- 在某个 ShaderOverride 命中后，用当前 render target 或 texture 再做二次门控。
- 旧 mod 兼容。

但对异环角色 draw 替换，入口固定为 DrawIndexed 快路径，不再使用
`ShaderOverride + checktextureoverride = ib`。

## 智能槽位绑定

异环同一个 mesh 在 depth、gbuffer、motion、outline 等 pass 中会使用不同的
VB/VS/PS 资源槽位布局。fast path 不应要求 ini 写死 `vs-t5` 永远是 UV、
`vs-t7` 永远是 normal 或 `vb0` 永远是最终 position，而应允许 ini 声明需要
匹配的槽位范围，再由运行时按当前实际资源自动绑定。

全局 ini 显式声明参与智能匹配的槽位范围：

```ini
[FastTextureOverride]
match_vb_slots = 0
match_vs_slots = 3-8
match_ps_slots = 0-2,5,7,8,18
```

每个 fast `TextureOverride` 用重复 `match` 规则声明“看到什么资源就替换成什么资源”：

```ini
[TextureOverride_BoheBody]
hash = ...
match_index_count = ...
match_first_index = ...

match = vb, dynamic, ResourceBoheOutPosition
match = vs, dynamic, ResourceBoheOutNormal
match = ps, dynamic, ResourceBoheOutNormal

match = vs, ad3c9baf, ResourceBoheTexcoord
match = vs, 7fec12c0, ResourceBohePosition
match = vs, a75086a0, ResourceBoheOutline

match = ps, old_nm_hash, ResourceNM
match = ps, old_body_hash, ResourceBody
match = ps, old_t8_hash, ResourceT8
match = ps, old_t18_hash, ResourceT18
```

运行时语义固定为：

- `match_*_slots` 放在全局 ini，必须显式配置，并且支持不连续槽位。
- 只追踪 match mask 覆盖的 VB 槽与 VS/PS SRV 槽；例如只关心 `vs-t3..t8` 时，
  游戏设置 `vs-t20` 不产生任何 fast path 状态记录。
- `match = stage, hash, Resource` 是有序 command-list 命令，按 ini 中的出现顺序执行。
  它可以和显式槽位绑定、`drawindexed = auto` / `draw = from_caller` 混写。
- 静态 `match` 首次解析某个游戏原生槽位时，读取该槽位底层 resource 的
  `G->mResources[resource].hash`，对应 frame analysis 日志里的
  `view=... resource=... hash=...`，不是 `ppShaderResourceViews` 地址，
  也不是 `deduped` 文件名 hash。
- 槽位被 fast `match` 替换成 mod 资源后，源码层必须保留该槽位的
  `logical_hash`。后续 draw 如果继承了这个已替换槽位，仍按原游戏资源 hash
  做匹配，而不是按 mod 资源重新算 hash。自动恢复关闭时尤其依赖这点。
- `stage` 必须显式写 `vb`、`vs` 或 `ps`，用于选择全局 match 槽位范围和实际绑定 API。
- 命中 draw 后，有这个 hash 就把 replacement 绑定到该 hash 当前实际所在槽位。
- 没有这个 hash 就跳过该条 `match`，不让整个 override 失败。
- 同一个 hash 出现在多个 match 槽时，第一版全部绑定同一个 replacement。
  如果未来发现同 hash 多语义冲突，该 hash 不应作为智能绑定键。
- 同一个 command list 执行期间，`match` 使用本次执行开始时的原始槽位 hash 快照。
  因此下面这种写法是合法需求：第一次 `match` 改了槽位后，第二次 `match`
  仍然能按原始 hash 找到同一个原始槽位：

```ini
match = ps, f0840cef, ResourceBodyA
drawindexed = auto
match = ps, f0840cef, ResourceBodyB
drawindexed = auto
```

- 不同 `TextureOverride`、pre/post command list 之间不共享这份快照。
  若多次替换必须基于同一组原始槽位，应写在同一个 command list 执行链里。
- 当前解释器仍按 command list 书写顺序执行；因此同一次 draw 前应先写 dynamic
  `match`，再写 static hash `match`。
- dynamic 命中后会把该槽位的本次快照标记为已处理，后续 static hash `match`
  不会再次覆盖这个槽位。
- 后续 fast action stream 可以把同一 draw 段编译成固定 dynamic phase -> static phase；
  当前阶段不为通用 CommandList 解释器做跨命令重排。

动态蒙皮输出必须显式写成 `match`，但不填写 hash：

```ini
match = vb, dynamic, ResourceBoheOutPosition
match = vs, dynamic, ResourceBoheOutNormal
match = ps, dynamic, ResourceBoheOutNormal
```

这里的 `dynamic` 不是通配 hash。`Collector` 在 CS 阶段会建立 original resource pointer
到动态输出 resource pointer 的映射：

```text
original_u0 -> mod_u0
original_u1 -> mod_u1
```

draw 命中后，动态 `match` 只比较当前槽位底层 resource pointer 是否存在于对应
Resource 的 dynamic slot 映射中：

```text
match = vs, dynamic, ResourceBoheOutNormal
    current vs/ps t slot resource == original_u0 -> bind mod_u0

match = vb, dynamic, ResourceBoheOutPosition
    current vb slot resource == original_u1 -> bind mod_u1
```

动态 `match` 不需要也不应该填写 hash，因为 `u0/u1` 的 hash 可能在不同 pose、主体、
残影和多人同屏之间相同。真正能区分当前 draw 应该绑定哪一份动态输出的是原游戏输出的
resource pointer。

显式槽位绑定和智能绑定并存，但语义不同：

```ini
vs-t7 = ResourceA              ; explicit bind, always binds slot 7
match = vs, old_static_hash, ResourceA ; smart bind, binds whichever matched VS slot currently has old_static_hash
```

显式绑定按 action stream 顺序执行，不参与 hash 自动找槽，也不会被智能绑定规则改写。

## 槽位状态缓存

为避免在每个 draw 或每次 `VSSetShaderResources` 上调用 `GetResource()`，
fast path 维护当前槽位状态缓存：

当前 `match` 阶段已经采用懒解析：Set hook 只记录指针并使 hash 失效；
命中 draw 且 command list 实际执行到 `match` 行时，才解析需要的槽位。
dynamic `match` 只读取当前槽位的底层 resource pointer 并查询每帧动态映射表；
static hash `match` 才读取完整 resource hash。

```text
currentVB[slot]
currentVSSRV[slot]
currentPSSRV[slot]
vbSlotHash[slot]
vsSlotHash[slot]
psSlotHash[slot]
vbLogicalHash[slot]
vsLogicalHash[slot]
psLogicalHash[slot]
vbDirtyMask
vsDirtyMask
psDirtyMask
```

`IASetVertexBuffers` / `VSSetShaderResources` / `PSSetShaderResources` hook 只做极便宜的
指针记录：

```cpp
if ((setRangeMask & matchVsMask) == 0)
    pass_through();

if (newSrv != currentVSSRV[slot]) {
    currentVSSRV[slot] = newSrv;
    vsDirtyMask |= bit(slot);
}
```

这里不 `GetResource()`，不查 `G->mResources`，不计算 hash。只有目标
`DrawIndexed` 命中后，才解析 dirty match slots：

1. VB 槽直接把当前 buffer pointer 当作底层 resource pointer 使用。
2. VS/PS SRV 槽在目标 draw 命中后才对当前 view 调一次 `GetResource()`，得到底层 resource pointer。
3. dynamic `match` 用底层 resource pointer 查询 `original -> dynamic slot` 映射，命中后绑定该 slot 的 Resource 实例，并把该槽位的本次快照 hash 置空，防止后续 static match 覆盖。
4. dynamic 绑定后会保留该槽位的逻辑原游戏 resource pointer。同一帧后续 draw 如果继承了这个已替换槽位，dynamic match 仍按原游戏 pointer 查映射，而不是按 mod 输出 pointer 查。
5. static hash `match` 优先使用槽位缓存的 `logical_hash`；如果没有，才用 resource 指针读取 `G->mResources[resource].hash`，并把它记录为该槽位的 `logical_hash`。
6. fast `match` 绑定 mod 资源时只改真实绑定，不清掉 `logical_hash`。只有游戏原生 `Set*` 重新绑定该槽位时，`logical_hash` 和 logical resource pointer 才失效并等待下一次懒解析。

非目标 draw 不查表。静态 hash 规则只在目标 draw 实际执行到该 `match` 时解析；
动态规则只查当前帧的 pointer map，不算 hash。

## Bit Layout Hint

bit 移位比较只作为批量绑定优化，不决定 override 是否失败。

若某一段槽位经常整体错位，例如：

```text
vs-t4 = PrevPosition
vs-t5 = Texcoord
vs-t6 = Position
vs-t7 = Normal
vs-t8 = Outline
```

可以用 hash slot mask 做一次 layout hint：

```cpp
starts =
    mask[PrevPosition]        &
    (mask[Texcoord] >> 1)     &
    (mask[Position] >> 2)     &
    (mask[Normal] >> 3)       &
    (mask[Outline] >> 4);
```

如果 `starts` 非零，就能得到这组连续布局的实际起点，并把连续槽位合并成一次
`VSSetShaderResources`。如果 layout hint 没命中，不丢弃 override，而是继续使用
每条 `match` 规则的 `slotMask` 做普通存在性绑定。深度 pass 没有 `t8` 时，
`Outline` 的 `slotMask` 为 0，直接跳过。

## 槽位恢复策略

默认策略仍然是不自动保存/恢复被 `match` 或显式绑定改写的槽位。这样 frame analysis 能看到真实替换后的槽位状态，且命中路径没有额外 `Get*`、`AddRef/Release` 与批量恢复成本。

已实现可选恢复模式，由全局 ini 显式开启：

```ini
[FastTextureOverride]
auto_restore_draw_slots = 0
; auto_restore_dispatch_slots = 0
```

语义固定为：

- 默认值为 `0`，保持当前行为。
- 开启后，只在 fast `TextureOverride` 已经命中的 draw 上生效；非候选 draw 没有额外成本。
- `match` 实际写入 IB/VB/VS/PS 槽位前保存该槽位的原始绑定。
- 原 draw 或 `handling = skip` 后继续执行 fast TextureOverride post command list。
- post command list 执行完后自动恢复 touched slots，然后再进入 ShaderOverride post。
- 当前 touched slots 来自 fast TextureOverride 范围内实际写入的 `IB`、`VB`、`VS SRV`、`PS SRV` 槽位，包括 `match = vb/vs/ps, hash|dynamic, Resource` 和显式 `ib = ...` / `vb0 = ...` / `vs-tN = ...` / `ps-tN = ...`。不保存全管线状态，也不恢复未写入槽位。
- `auto_restore_dispatch_slots` 是独立开关，默认严格关闭。Collector/dispatch 不再跟随 draw 自动恢复。
- 自动恢复只作为调试/兼容开关，不作为默认热路径。

因此：

- `match = ps, hash, ResourceX` 命中后，在默认模式下槽位保持为 `ResourceX`，直到游戏或 ini 后续改写它。
- 开启 `auto_restore_draw_slots = 1` 后，槽位只在当前 fast override 的 pre/draw/post 范围内保持替换，post 结束后恢复。
- fast path 会为被 `match` 改写的 VB/VS/PS 槽位保留逻辑原始 hash。也就是说，即使槽位当前真实资源已经是 `ResourceX`，后续命中的 fast `TextureOverride` 仍可用原游戏 hash 再次找到该槽位，直到游戏原生 `Set*` 调用重新绑定该槽位并刷新逻辑 hash。
- Collector post run 若需要临时绑定 `cs-t*`、`cs-u*`、`cs-cb*`，应优先使用 Core 私有高位 CS 槽位并在 command list 末尾显式 `null` 清空。`auto_restore_dispatch_slots` 默认关闭，避免对继承的游戏 CS 状态执行不可靠恢复。
- 若只想跳过原 draw，应使用 `handling = skip`。
- CustomShader 的 SRV/UAV 冲突保护仍可以在内部临时 null 并恢复，因为这是 D3D11 正确性保护，不是 TextureOverride 槽位语义恢复。

## CustomShader 读写冲突

D3D11 不允许同一底层 resource 同时作为 SRV 读和 UAV/RTV/DSV 写。fast
customshader op 必须处理这类冲突：

```text
if resource will be bound as CS UAV
and the same resource is currently bound in matched/touched VS/PS/CS SRV slots
then temporarily bind those SRV slots to null
dispatch
restore those SRV slots
```

这类 null 是 customshader 内部的读写冲突保护，不是跳过绘制语义。显式槽位绑定仍按
action stream 顺序执行；customshader 之后的显式绑定可以继续覆盖恢复后的状态。

## Fast Action Stream

Fast Action Stream 是后续性能阶段，不是当前已实现状态。

当前阶段为了复用和验证，仍然使用现有 CommandList 解释器执行命中的
`TextureOverride` command list，并只把 `match = stage, hash, Resource`
扩展成一个有序 command-list 操作。

后续极限性能版本才考虑在 ini 加载阶段只接受白名单语法，并将
TextureOverride、CommandList、CustomShader 展开/编译成顺序 action stream：

```text
OP_SAVE_TOUCHED_STATE
OP_RESOLVE_DIRTY_MATCH_SLOTS
OP_APPLY_MATCH_RULES
OP_BIND_EXPLICIT_SLOT
OP_COPY_RESOURCE
OP_RUN_CUSTOM_SHADER
OP_DRAW_INDEXED
OP_RESTORE_TOUCHED_STATE
```

届时 `run = CommandList_X` 在加载时展开进父 action stream，`run = CustomShader_X`
编译成固定的 bind/dispatch/copy/restore op block。运行时只顺序执行 op 数组，
不查字符串，不递归解释，不回退旧解释器。

## 实现要求

1. ini 解析阶段，把符合条件的 `TextureOverride` 编译进 fast table。
2. fast table 以精确 `match_index_count` 为第一层 key，并以内层 `match_first_index`
   继续缩小候选。
3. `DrawIndexed` 进入时，先按 `IndexCount` 查询候选；无候选直接返回。
4. 有候选时，再比较 `match_first_index` 等 draw context 条件。
5. draw context 命中后，再读取当前 IB hash 并比较 `hash`。
6. 当前静态阶段，`match` 在 command list 执行到该行时才解析对应 stage 的槽位快照，
   并立即绑定命中的 replacement。
7. 当前阶段继续复用现有 CommandList 解释器；预编译 fast action stream 是后续优化目标。
8. 该路径不执行 `checktextureoverride` 命令，也不要求 ShaderOverride 作为入口。

## 新增实现边界

以下能力不是当前 3Dmigoto 原版语法，必须作为异环 fast path 的新增白名单实现：

- `match_vb_slots` / `match_vs_slots` / `match_ps_slots`。
- `match = vb/vs/ps, hash|dynamic, Resource`。
- `Collector*` section。
- `match_cs_t*_hash` / `match_cs_u*_hash`。
- `cs-cb0[n]` 这种常量缓冲区 uint 索引读取。
- `[ResourceXXX] dynamic_slots = N` 动态资源实例池。
- `pre collect = write, ...` / `collect = write, ...`。
- `post collect = build, ...`。
- `Collector*` section 内的 `pre run` / `post run` 白名单 action。
- collector post context 中的动态资源池解析。
- `Collector*` 需要在 ini section 层允许 command-list 风格的重复 key、`if/else/endif`
  和无等号行，但不能交给原版 `ParseCommandList` 执行。

这些新语义不能回退到普通 CommandList 解释器，也不能通过
`ShaderOverride + checktextureoverride` 兼容实现。

## 开发计划与状态

1. Fast draw gate（已完成）
   - 在 ini 加载阶段建立 `match_index_count -> match_first_index -> candidates` fast table。
   - 在 `DrawIndexed` 中按 `IndexCount`、`match_first_index`、IB hash 过滤。
   - 支持 `handling = skip`、原 draw pass-through、pre command list 与 post command list。
   - 保留旧 `ShaderOverride + checktextureoverride = ib` 路径，但新 fast path 不依赖它。

2. Match slot state cache（已完成静态阶段）
   - 解析 `match_vb_slots` / `match_vs_slots` / `match_ps_slots`，支持不连续槽位列表。
   - Hook `IASetVertexBuffers` / `VSSetShaderResources` / `PSSetShaderResources`，只对 match slots 记录资源指针和 dirty bit。
   - 不在 Set hook 中调用 `GetResource()`。

3. Static match command（已完成）
   - 解析重复 `match = vb/vs/ps, hash, Resource` 为有序 CommandList 操作。
   - 同一 command list 执行期间维护原始槽位 hash 快照，支持 `match/draw/match/draw`。
   - 命中后立即绑定到当前实际槽位；是否恢复由 `auto_restore_draw_slots` 控制。
   - 同一 hash 出现在多个配置槽位时，当前策略是全部替换。

4. Dynamic match rule（已完成当前帧 resource pointer 映射）
   - 解析 `match = vb/vs/ps, dynamic, Resource`。
   - dynamic match 按 original resource pointer 查询 Collector 动态输出映射，命中后该槽位结束。
   - 当前仍按 command list 书写顺序执行，所以同一 draw 前应先写 dynamic match，再写 static hash match。
   - static hash match 按底层 resource hash 匹配。
   - `match = vs, dynamic_prev, ResourcePrev` 已用于 TAA previous position：它依赖前面
     成功的 `match = vb, dynamic, ResourceCurrentVB`，沿用该 draw 的 dynamic slot，
     再在 VS SRV 扫描范围内查找“逻辑 hash 等于原 VB、但 resource pointer 不等于原 VB”的槽位。

5. Fast action stream（后续极限性能阶段）
   - 将 fast TextureOverride 的白名单命令编译成 op 数组。
   - 支持显式槽位绑定、智能 hash 绑定、copy/reference、drawindexed、customshader dispatch。
   - `run = CommandList` 在加载期展开；不回退通用解释器。

6. Optional touched-slot auto restore（已完成）
   - 解析 `[FastTextureOverride] auto_restore_draw_slots = 0/1`，默认关闭。
   - `auto_restore_dispatch_slots` 是独立实验开关，默认关闭；Collector 不复用 draw restore。
   - fast command 改写槽位前保存实际 touched slots，在 fast post 后恢复。
   - 只保存/恢复实际 touched slots，不保存整条 D3D11 管线。
   - 该功能是显式可选开关，不能影响 fast table 为空或 IndexCount 无候选的路径。

7. CustomShader conflict guard
   - customshader op 执行前检查将要作为 UAV 写入的 resource。
   - 若同 resource 当前仍绑定在 matched/touched SRV 槽，临时 null，dispatch 后恢复。

8. Batch binding optimization
   - 对连续槽位合并 `SetShaderResources` 调用。
   - 对常见整体错位布局使用 bit layout hint 生成批量绑定。
   - layout hint 未命中时仍按 `slotMask` 执行有就绑、无就跳过。

9. Collector fast gate（已完成 v1）
   - 解析 `Collector*` section 和 `match_cs_*_hash`。
   - Hook `CSSetShaderResources` / `CSSetUnorderedAccessViews`，只追踪 collector 规则需要的槽。
   - `Dispatch` 时只比较 cached slot hash、resource pointer 和 cb0 shadow。
   - v1 只处理普通 `Dispatch`，不处理 `DispatchIndirect`。

10. Collector build（已完成 v1）
   - `collect = write, ...` / `pre collect = write, ...` 只记录 group、key 与 `cs-t0` 指针。
   - 结束段 `post collect = build, ...` 才把当前 group 写入 BoneAtlas。
   - BoneAtlas 按 `collect = write` 指定的 key 从小到大连续布局。
   - v1 只支持 Buffer -> Buffer `CopySubresourceRegion`，复制整个源 buffer。

11. Dynamic resource slots
   - 不新增 `type = DynamicBuffer`；仍然复用普通 `[ResourceXXX]`。
   - 通过 `dynamic_slots = N` 声明该 Resource 可以按 collector group 拆成 N 个运行时实例。
   - 在 collector post context 中，普通 `ResourceXXX` 会自动解析到当前分配的 dynamic slot。
   - 未进入 dynamic context 时，Resource 仍按普通固定资源语义工作。

12. Dynamic output mapping
   - collector 结束段 build 成功后，为当前 group 分配 dynamic slot。
   - 在 `post run` 前提交 original resource pointer 到 dynamic slot 的映射，避免 post run 改写 `cs-u*` 后丢失原游戏指针。
   - 同一 collector group 会尽量复用上一帧的 dynamic slot；短时间未出现的 group 会被清理。
   - 本帧 original resource pointer 映射每帧清空并重建；dynamic 输出池固定大小，超过 `dynamic_slots` 后按环形复用。
   - draw 智能绑定固定先查 dynamic match，再查 static hash match。
   - 如果声明了 `dynamic_prev_of`，运行时按 collector group 维护 current/prev dynamic slot 双缓冲，用于 TAA previous position；不再执行 current -> prev 的 full copy。

## Collector 骨骼收集与 Palette 蒙皮

异环的 f33 蒙皮 CS 使用局部 `cs-t0` 骨骼 palette，并在 shader 内部按 8-bit bone
index 解包：

```text
bone0 = packed & 0xff
bone1 = (packed >> 8) & 0xff
bone2 = (packed >> 16) & 0xff
bone3 = packed >> 24
```

因此第一版不 patch f33，也不重写完整蒙皮 CS。固定采用：

```text
收集各段 cs-t0 -> build 全局 BoneAtlas -> PackPalette -> 借原 f33 输出 mod_u0/mod_u1
```

`BoneAtlas` 是临时工作区，可以逐轮覆盖。每个 pose 轮次必须分配独立的动态输出
`mod_u0/mod_u1`，至少保留到本帧后续 draw 完成。

### 动态资源定义

动态输出仍然使用原版风格的 `[ResourceXXX]` section，不新增单独的动态资源 section，
也不新增 `type = DynamicBuffer`。区别只在显式声明 `dynamic_slots`：

```ini
[ResourceBoheOutNormal]
dynamic_slots = 16
type = Buffer
format = R16G16B16A16_SNORM

[ResourceBoheOutPosition]
dynamic_slots = 16
type = Buffer
format = R32_FLOAT

[ResourceBoheOutPositionVB]
dynamic_slots = 16
type = Buffer
stride = 12

[ResourceBohePrevPosition]
dynamic_slots = 16
dynamic_prev_of = ResourceBoheOutPosition
type = Buffer
stride = 12
```

含义：

- `dynamic_slots = 16` 表示这个 Resource 在 collector post context 内可以解析成 16 个运行时实例。
- 动态实例懒创建，并复用该 Resource 自身的 desc/format/stride/override 配置。
- collector 每个 group build 成功后分配一个 slot；post skin 写入该 slot，draw 侧按原游戏 resource pointer 找回同一个 slot。
- `dynamic_prev_of = ResourceBoheOutPosition` 表示该 Resource 使用 `ResourceBoheOutPosition`
  的上一帧 dynamic slot。源码按 collector group 轮换 current/prev slot；
  第一次或 group 断帧后没有可用 prev 时，prev 退化为 current。
- 普通静态资源继续使用原版 `[ResourceXXX]`，不需要声明动态语义。
- 未进入 collector dynamic context 时，Resource 仍按普通固定资源语义工作。

### CS 过滤入口

CS 收集不维护 shader hash 作为主规则，也不再通过 `TextureOverride + filter_index`
绕一层标签。fast collector 直接比较当前 CS 绑定槽位的底层 resource hash：

```ini
[CollectorYHPlayerBodyBones]
group = cs-u0

match_cs_t0_hash = 695f7d04
match_cs_u0_hash = 52a23f59

collect = write, cs-t0, cs-cb0[1]

if cs-cb0[1] == 50316 && cs-cb0[2] == 8666
    post collect = build, ResourceBoheBoneAtlas
    map = cs-u1:ResourceBoheOutPosition, cs-u1:ResourceBoheOutPositionVB, cs-u0:ResourceBoheOutNormal
    post run = CommandList_BoheSkinPost
endif
```

其中：

- `group = cs-u0` 使用当前 `cs-u0` 底层 resource pointer 分组，避免多人同屏、
  主体/残影混在一起。v1 只支持单个 group 槽位。
- `match_cs_t0_hash` / `match_cs_u0_hash` 确认这是目标 CS 状态；可以继续加
  `match_cs_tN_hash` / `match_cs_uN_hash` 缩小命中范围。
- `cs-cb0[1]` 作为 segment key，`collect = write` 是 keyed overwrite。
- `cs-cb0[1]` 与 `cs-cb0[2]` 的组合判断当前 dispatch 是否为这一轮结束段。
- `collect` 在原 Dispatch 前执行，`post collect` / `post run` 在原 Dispatch 后执行。
- `post collect = build, Atlas` 只负责构建 BoneAtlas；`map = cs-uN:ResourceXXX...` 负责声明原游戏输出 resource pointer 到动态输出 Resource slot 的映射。

`Collector*` 是异环 fast path 新增 section，不是原版 `ShaderOverride`，
也不是普通 `CommandList`。加载阶段应把这些声明编译成 native collector rule。
运行时不能每次 `Dispatch` 都走通用 CommandList 表达式解释器；热路径只比较 cached
slot hash、resource pointer 和必要的 cb0 shadow 值。

`match_cs_*_hash` 不是每次 Dispatch 现算。`CSSetShaderResources` /
`CSSetUnorderedAccessViews` 只对 collector 规则用到的 `cs-t*` / `cs-u*` 槽记录 view
指针与 dirty bit；只有槽位变化时才解析底层 resource 并读取
`G->mResources[resource].hash`。

### collect 语义

`collect` 固定格式：

```ini
collect = 功能, 参数...
```

当前只定义两个功能：

```ini
collect = write, cs-t0, cs-cb0[0]
pre collect = write, cs-t0, cs-cb0[0]
post collect = build, ResourceBoheBoneAtlas
map = cs-u1:ResourceBoheOutPosition, cs-u0:ResourceBoheOutNormal
```

含义：

- collector 名字来自当前 `[CollectorXXX]` section。
- `collect = ...` 默认是 pre，等价于 `pre collect = ...`。
- `write` 是 keyed overwrite 收集模式。
- `cs-t0` 是本段局部骨骼 palette。
- `cs-cb0[0]` 是本段 firstindex / segment start key。
- 同一个 pose group 内相同 key 重复出现时，后来的覆盖前面的。
- 不写 BoneAtlas，不分配动态输出，不建立映射。

结束段后执行：

```ini
post collect = build, ResourceBoheBoneAtlas
map = cs-u1:ResourceBoheOutPosition, cs-u0:ResourceBoheOutNormal
```

含义：

- 只 build 当前 `group = ...` resource pointer 对应的 group。
- 按 key 从小到大，把收集到的 `cs-t0` 源 buffer 整个连续复制到 `ResourceBoheBoneAtlas`。
- build 成功后按 collector group 分配 dynamic slot，并按 `map = ...` 把 `cs-u1` / `cs-u0` 当前底层 resource pointer 映射到声明的动态输出 Resource。
- build 成功后才执行 `post run`；build 失败会清理当前 group，且不执行 `post run`。

`collect` / `pre collect` / `post collect` 只允许出现在 `Collector*` fast section 内。它们不进入
原版 CommandList 解释器，也不使用 `filter_index` 作为中间标签。

`if` 条件的求值时机固定为 dispatch 命中时。`BeforeDispatch` 负责计算 pre actions 与
post predicate，并把待执行的 post actions 挂到当前 `DispatchContext`；
`AfterDispatch` 只执行已经记录的 post actions，不重新从 GPU 读取 cb0。

### BoneAtlas 布局

`write` 模式不依赖 dispatch 顺序。每个 group build 时按 `collect = write` 指定的 key
从小到大排序，
将各段 `cs-t0` 连续写入 BoneAtlas：

```text
firstindex 0     -> t0_A -> BoneAtlas offset 0
firstindex 126   -> t0_B -> BoneAtlas offset after A
firstindex 5322  -> t0_C -> BoneAtlas offset after B
firstindex 50316 -> t0_D -> BoneAtlas offset after C
```

外部 BoneLookup / BoneRemap 必须按同一规则生成。`PackPalette` 只读取：

```text
ResourceBoheBoneAtlas
ResourceBoheBoneLookup
```

不生成也不传递 `SegmentInfo`。如果 LOD 的 key 集合不同，外部维护本体骨骼到 LOD
骨骼的映射表，`PackPalette` 使用对应 LOD lookup 取骨骼。collector 本身不理解 LOD
语义，只负责按 key build 当前 group 的 BoneAtlas。

### 后处理绑定

除 collect/build 外，全部使用普通 CommandList 显式绑定：

```ini
[CommandList_BoheSkinPost]
; BoneAtlas -> <=256 palette
cs-t0 = ResourceBoheBoneAtlas
cs-t1 = ResourceBoheBoneLookup
cs-u0 = ResourceBohePalette
run = CustomShaderBohePackPalette

; 借原 f33 协议蒙皮
cs-t0 = ResourceBohePalette
cs-t1 = ResourceBoheBlend
cs-t2 = ResourceBoheNormalInput
cs-t3 = ResourceBohePositionInput
cs-u0 = ResourceBoheOutNormal
cs-u1 = ResourceBoheOutPosition
run = CustomShaderBoheBorrowF33
```

`ResourceBoheOutNormal` / `ResourceBoheOutPosition` 如果声明了 `dynamic_slots`，会在
collector post context 中解析为本轮 dynamic slot。`post run` 内仍使用普通
Resource/CommandList 写法，源码层只负责把这些 Resource 路由到当前 slot。

`post run` 执行期间必须暂停 collector fast gate，避免 `CommandList_BoheSkinPost`
里的自定义 dispatch 再次触发本 collector。

### 命名空间与共享

`[CollectorXXX]` 的 section 名就是 collector/source 名字，并沿用 3Dmigoto 的
namespace 思路。不同 ini 中同名 Collector 默认会被各自 namespace 隔离；真正要共享的
Collector 应放在框架公共 ini 中，或后续通过显式 source 引用公共 Collector。

不同角色如果结束条件、静态输入或骨骼布局不同，应定义不同 Collector。相同角色的多人同屏
不需要多个 Collector；同一个 Collector 会按原游戏输出 resource pair 自动分组。

第一版不自动合并“名字不同但 match signature 相同”的 Collector。源码可以给出 warning，
但不猜测两个 mod 是否真的想共享同一个 source。

### 分组与映射

Collector v1 内部按 `group = cs-u0` 指定的单个底层 resource pointer 分组：

```text
group key = collector_id + current cs-u0 resource pointer
```

同皮肤多人、主体和残影即使 IB/VB/hash/firstindex 相同，只要原游戏输出的 group
resource 不同，就会形成不同 group。collector 结束段 build 成功后会提交 original
resource pointer 到动态输出 slot 的映射：

```text
original_u0_A/original_u1_A -> mod_u0_A/mod_u1_A
original_u0_B/original_u1_B -> mod_u0_B/mod_u1_B
```

draw 智能绑定只查 resource pointer 映射：

```text
vb slot resource == original_u1 -> bind mod_u1
vs/ps t slot resource == original_u0 -> bind mod_u0
```

映射语义由 `post collect` 和 draw 侧 `match` 共同决定：

- `post collect = ..., cs-u0:ResourceBoheOutNormal` 表示当前原游戏 `cs-u0` resource pointer 可以映射到该 Resource 的当前 dynamic slot。
- `match = vs, dynamic, ResourceBoheOutNormal` 表示只在 VS SRV 槽中查这个映射。
- `match = vb, dynamic, ResourceBoheOutPosition` 表示只在 VB 槽中查这个映射。
- 跨类型替换不会自动发生，必须由 ini 显式写对应 stage 的 `match`。

动态映射每帧清空并重建。动态输出池固定大小；同一 collector group 尽量跨帧复用稳定
slot，新 group 超过 `dynamic_slots` 后按环形复用，不运行时无限创建资源。

## 期望 ini 写法

全局只声明哪些槽位参与智能匹配，不在这里写具体替换资源：

```ini
[FastTextureOverride]
match_vb_slots = 0
match_vs_slots = 3-8
match_ps_slots = 0-2,5,7,8,18
```

当前已可用的静态贴图替换最小写法：

```ini
[TextureOverride_TEST_YihuanVelocityBody_85b15a7f]
hash = 83527398
match_first_index = 29448
match_index_count = 115740

match = ps, f0840cef, ResourceTEST_YihuanVelocityBodyDDS
drawindexed = auto

[ResourceTEST_YihuanVelocityBodyDDS]
filename = Mods\Body.dds
```

若同一命中 draw 中需要先换一张图 draw 一次，再换另一张图 draw 一次，应写在同一个
command list 执行链内：

```ini
match = ps, f0840cef, ResourceBodyA
drawindexed = auto
match = ps, f0840cef, ResourceBodyB
drawindexed = auto
```

这里第二条 `match` 仍然使用本次 command list 开始时的原始槽位快照，不会被第一条
`match` 改写后的槽位状态干扰。

动态资源仍使用普通 `[ResourceXXX]`，通过 `dynamic_slots` 声明运行时资源池：

```ini
[ResourceBoheBoneAtlas]
type = Buffer
; 具体 desc 按现有 Resource 语法声明

[ResourceBoheOutNormal]
dynamic_slots = 16
type = Buffer
format = R16G16B16A16_SNORM

[ResourceBoheOutPosition]
dynamic_slots = 16
type = Buffer
stride = 12
```

Collector 负责 CS 阶段过滤、收集局部骨骼，并在结束段后构建 BoneAtlas 与动态输出上下文：

```ini
[CollectorYHPlayerBodyBones]
group = cs-u0

match_cs_t0_hash = 695f7d04
match_cs_u0_hash = 52a23f59

collect = write, cs-t0, cs-cb0[1]

if cs-cb0[1] == 50316 && cs-cb0[2] == 8666
    post collect = build, ResourceBoheBoneAtlas
    map = cs-u1:ResourceBoheOutPosition, cs-u0:ResourceBoheOutNormal
    post run = CommandList_BoheSkinPost
endif
```

后处理继续使用普通 CommandList 风格。`post run` 触发现有 command list；
声明了 `dynamic_slots` 的 Resource 会在当前 collector post context 内解析到本轮 slot：

```ini
[CommandList_BoheSkinPost]
cs-t0 = ResourceBoheBoneAtlas
cs-t1 = ResourceBoheBoneLookup
cs-u0 = ResourceBohePalette
run = CustomShaderBohePackPalette

cs-t0 = ResourceBohePalette
cs-t1 = ResourceBoheBlend
cs-t2 = ResourceBoheNormalInput
cs-t3 = ResourceBohePositionInput
cs-u0 = ResourceBoheOutNormal
cs-u1 = ResourceBoheOutPosition
run = CustomShaderBoheBorrowF33
```

TextureOverride 只负责 draw 阶段：先由 `IndexCount / FirstIndex / IB hash` 命中，再按
`match` 规则在当前实际槽位中替换资源。动态替换必须显式写 `match`，但不写 hash：

```ini
[TextureOverride_BoheBody]
hash = ib_hash
match_index_count = 8666
match_first_index = 50316

; dynamic phase: compare current slot resource pointer with Collector mapping
match = vb, dynamic, ResourceBoheOutPosition
match = vs, dynamic, ResourceBoheOutNormal
match = ps, dynamic, ResourceBoheOutNormal

; static phase: only runs when dynamic phase did not hit this slot
match = vs, ad3c9baf, ResourceBoheTexcoord
match = vs, 7fec12c0, ResourceBohePosition
match = ps, old_body_hash, ResourceBoheBodyDiffuse

drawindexed = auto
```

TAA previous position 使用 `dynamic_prev_of` 显式声明上一帧副本池，draw 侧先用
`vb dynamic` 锁定当前 draw 的 dynamic slot，再用 `dynamic_prev` 找原游戏 previous
position 的 VS SRV 槽位：

```ini
[ResourceBohePrevPosition]
dynamic_slots = 16
dynamic_prev_of = ResourceBoheOutPosition
type = Buffer
stride = 12

[TextureOverride_BoheBody]
hash = ib_hash
match_index_count = 8666
match_first_index = 50316

match = vb, dynamic, ResourceBoheOutPositionVB
match = vs, dynamic_prev, ResourceBohePrevPosition
match = vs, dynamic, ResourceBoheOutNormal
drawindexed = auto
```

`dynamic_prev` 不写 hash。前一条 `vb dynamic` 会记录当前 draw 的 current/prev slot，
`dynamic_prev` 使用其中的 prev slot，并扫描
`match_vs_slots` 中逻辑 hash 等于原 VB、但底层 resource pointer 不等于原 VB 的槽位。
这样不同 pass 里 previous position 不管落在 `vs-t4` 还是其他 VS SRV 槽，都能按内容匹配。

`dynamic_prev_of` 的值按普通 Resource 引用解析，`ResourceXXX` 前缀大小写不敏感，并沿用当前 ini namespace。

同一 stage 可以写多条 `match`，运行时按 command list 书写顺序执行。为了避免语义混乱，
约定同一 draw 前先写 dynamic / dynamic_prev，再写 static hash match；每条 `match`
都会使用本次 command list 开始时的槽位快照，因此前一条替换不会污染后一条的匹配依据。

## 风险与校验

- `cs-cb0[0]` 必须确认为当前游戏管线下稳定的 segment key。
- `cs-cb0[n]` 必须来自 CPU shadow，不能在 Dispatch 热路径做 staging copy / Map。
- Collector CB shadow 只追踪绑定到 collector 关心 `cs-cb*` 槽位的 buffer；
  `Map/Unmap/UpdateSubresource/Copy*` 对无关 CB 不更新 shadow，watched 标记默认保留 120 帧。
- Collector v1 只覆盖普通 `CSSetConstantBuffers`；若游戏改用
  `CSSetConstantBuffers1` 和 `FirstConstant`，需要单独扩展 shadow offset 语义。
- 同一 group 内 key 应唯一；重复 key 只表示覆盖同一段。
- `cs-t0` copy 大小来自 view/resource 描述，不能使用 `cs-cb0[2]`。
- `write` 收集到的 `cs-t0/u0/u1` resource pointer 必须 `AddRef` 到 group build 或帧末清理。
- build 失败、BoneAtlas 容量不足时，整组跳过，不建立映射。
- `dynamic_slots` 按 collector group 尽量跨帧复用稳定 slot；新 group 超过 slot 数时仍会环形覆盖，所以 slot 数必须按目标同屏上限配置。
- dynamic mapping 在 build 成功后、`post run` 前提交；这样可以先保存原游戏 `cs-u*` resource pointer，再让 `post run` 自由改写 CS 槽位。
- `dynamic_prev_of` 依赖每个 collector group 的 current/prev dynamic slot；如果同屏数超过 `dynamic_slots` 导致 slot 被覆盖，previous position 会退化为错误的上一实例。
- post skin 内部 dispatch 必须暂停 collector，避免递归收集自身。
- post skin 修改的 CS 状态不走默认自动恢复；NTMI Core 使用 `cs-t64/t65/t66/t67/t68` 与 `cs-u6/u7` 私有高位槽位，并在 post run 末尾显式 `null` 清空。`auto_restore_dispatch_slots` 仅保留给实验/调试。
- PackPalette / BorrowF33 前必须处理 SRV/UAV 同 resource 读写冲突。
- 未完成 group 在帧末清理，避免跨帧混入。

## 性能原则

- 不在每个 draw 上遍历全部 TextureOverride。
- 不在非候选 draw 上执行通用 CommandList 解释器；当前阶段只有 fast gate 命中后才复用它。
  后续 fast action stream 再把命中路径也降成白名单 op 数组。
- 不在每个 draw 上做 shader hash 判断作为主过滤。
- 不为旧 `ShaderOverride + checktextureoverride` 写热路径兼容分支。
- 无候选 `IndexCount` 的 draw 必须近似零成本退出。
- CS collector 热路径不运行通用 CommandList 解释器；`Dispatch` 判断只比较 cached
  slot hash、resource pointer 和 cb0 shadow。
- `collect = write, ...` / `pre collect = write, ...` 只记录指针与 key，不执行 copy/dispatch。
- `post collect = build, ...` 只在结束段后执行 BoneAtlas build 和 dynamic slot 激活；平时 collect 不跑 copy/dispatch。

## NTMI Core 边界

当前公共蒙皮执行器拆到 `Core/NTMI`，并使用 `namespace = NTMIv1`。Core 只放通用执行协议、共享 scratch 资源和公共 HLSL，不放角色 hash、collector 结束条件、IB/first_index、贴图或角色 palette 数据。

Core 固定 ABI：
```ini
cs-t64 = 当前 Collector build 出来的全局骨骼池
cs-t65 = 当前部件 palette
cs-t66 = 当前部件 blend
cs-t67 = 当前部件 frame/normal 输入
cs-t68 = 当前部件 position 输入
cs-u6  = 当前部件 normal/frame 输出
cs-u7  = 当前部件 position 输出

$\NTMIv1\local_t0_rows = local_bone_count * 3
$\NTMIv1\vertex_count = vertex_count
run = CommandList\NTMIv1\SkinFromBoundSlots
```

角色 ini 仍然负责：
- `Collector*` section。collector 是角色和游戏管线相关的命中规则，不进入 Core。
- 静态数据资源，例如 `Resource\YihuanData_4c512c5c\CharacterMetaTable` 和 palette。
- `TextureOverride` draw 命中、智能 `match` 绑定和最终 `drawindexed`。
- post 阶段把角色资源绑定到 Core ABI，再调用 `CommandList\NTMIv1\SkinFromBoundSlots`。

`BoneStore` 作为结构名废弃。角色数据 namespace 使用更中性的 `YihuanData_xxx`；公共 HLSL 使用 `Core/NTMI/Shaders`。这样多个角色和多个 mod 可以共享同一套 Core HLSL，但每个角色仍然保留自己的 collector、palette、meta 和 draw 规则。

## 当前阶段与下一步

截至当前实现，已经完成并验证的核心链路是：

1. `DrawIndexed` 入口 fast TextureOverride，不再依赖 `ShaderOverride + checktextureoverride = ib`。
2. 静态 `match = vb/vs/ps, hash, Resource` 智能槽位绑定。
3. Collector v1：CS 槽位 hash + CB shadow 命中、`collect = write` 轻量收集、`post collect = build` 构建 BoneAtlas。
4. `dynamic_slots` + `match = vb/vs/ps, dynamic, Resource`：同角色同屏时按原游戏 resource pointer 找回对应动态输出 slot。
5. `dynamic_prev_of` + `match = vs, dynamic_prev, Resource`：collector group 使用 current/prev dynamic slot 双缓冲，draw 侧按当前 VB dynamic slot 自动绑定 TAA previous position，不再做 full copy。
6. NTMI Core：公共 BuildLocalT0 + SkinFromLocalT0 HLSL，角色 ini 只负责绑定 ABI 槽位和调用 `CommandList\NTMIv1\SkinFromBoundSlots`。

还没有完成的关键能力：

1. 可选 fast action stream。
   - 当前命中后仍复用现有 CommandList 解释器。
   - 后续可以把 `match`、固定槽位绑定、draw、post run 等白名单 op 编译成更薄的 action stream。
## Draw 侧触发 Collector 的最终方案

异环中不能长期依赖“某个 dispatch 是本轮最后一次蒙皮”这个假设。相同角色在不同视角、同屏多实例、残影/交互状态下，CS dispatch 顺序可能变化；如果在 dispatch 端立即 build + post run，容易把错误阶段的骨骼发给当前 draw。

新的执行边界是：

```text
Dispatch:
  match_cs_*_hash
  collect = write, cs-t0, cs-cb0[n]
  snapshot map source resource pointers

DrawIndexed:
  Fast TextureOverride hit
  collector = CollectorXXX, vb0
  use current draw vb0 resource pointer to find collector group
  build RuntimeGlobalT0
  commit dynamic mappings
  run skin command list
  bind dynamic/dynamic_prev resources
  draw replacement
```

推荐 ini：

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

`collector = CollectorXXX, vb0` 的 `vb0` 是当前 draw 的原始游戏 VB resource pointer。它必须和 CS 阶段 `group = cs-u1` 收集到的输出资源属于同一个底层 resource，这样 draw 才能找到对应的骨骼组。

`map = ...` 的源资源不会在 draw 时重新读取当前 CS 槽位，而是在 collect 命中时快照。这样 post run 之前即使游戏已经执行了别的 dispatch，dynamic mapping 也不会被新的 CS 槽位污染。

失败策略是严格报错，不做原 draw fallback。`Collector finalize failed` 表示 ini 的 collector 条件、group、map、build 或 draw source 不一致；此时应该修配置，而不是让引擎静默画回原模型。

旧的 `if/post collect/post run` 仍可用于 dispatch 顺序稳定的场景，但不再推荐作为异环角色主路径。
