---
name: switch-cheat-porting
description: "Port Atmosphère/Breeze Nintendo Switch cheat codes (金手指) to a new game version. Use when a game update breaks an existing <OldBuildID>.txt: extract main NSO from NSP/NSZ, read the new Build ID, diff old/new AArch64 code, relocate static patch sites and trampoline caves, update pointer-chain roots and struct field offsets, and emit <NewBuildID>.txt for /atmosphere/contents/<TitleID>/cheats/."
metadata:
  short-description: Switch 金手指版本适配
---

# Switch 金手指版本适配（Atmosphère / Breeze）

目标：拿旧版 `cheats/<OldBuildID>.txt` 和旧/新两个版本的 `main` NSO，产出一份能放在更新后游戏上的 `<NewBuildID>.txt`。适用于 Atmosphère 实机与 Breeze（EdiZon 系）格式；模拟器若使用同一套 DMNT cheat VM，也可复用同一 txt。

## 材料与输出

**需要**

- 旧金手指 txt：包含 `[Restore code]`、代码补丁组、指针链组、结束标记。
- 旧版和新版游戏文件：NSP/XCI/NSZ，或已解包的 `ExeFS/main`。
- Title ID、旧 Build ID、运行平台（Atmosphère 实机 / 模拟器）。
- 能覆盖游戏固件版本的 `prod.keys`。新固件缺少 keys 时用 Lockpick_RCM 从对应系统版本导出，或找更新的公钥集合。
- 仅处理用户自己的游戏，个人使用；不要把游戏内容或密钥资料重新分发。

**产出**

- 新 txt：分组名称、顺序、数值和条件按键与旧版一致，所有代码地址、分支、指针链更新到新版。
- 文件名：`<NewBuildID>.txt`（即新版 NSO Build ID 的前 8 字节，大写 16 位 hex）。
- 放置位置：`/atmosphere/contents/<BaseTitleID>/cheats/<NewBuildID>.txt`。
- 旧版 txt 可以保留；Atmosphère 按 Build ID 选择对应文件。
- 同时把改动写一份简短说明，以便测试出问题时定位是哪个 group。

## 先记住的几点

- 金手指地址是 **main NSO 的模块内偏移**，不是绝对虚拟地址。`04000000` 默认写 main NSO；指针链的 `580F0000` 读 main NSO 的静态指针，然后 `580F1000` 逐级解引用。
- 旧 txt 是 source of truth：**不要改分组名、数值、按键、结束标记**，只改失效的地址/偏移/分支。
- 版本更新会同时改两类东西：
  1. **代码**：函数移位、补丁指令重排、补丁点原指令本身变化（常见于结构体字段偏移）。
  2. **数据**：全局指针变量移位、结构体字段偏移改变。
- code cave（放 trampoline 的空白代码）通常在 `.text` 末尾到页边界之间。旧版用那里，新版一般也要搬过去并重算所有 `B`/`BL`。
- 指针链的**中间偏移**（`580F1000`）和**最终字段偏移**（`780F0000`）不是一回事。能静态核对就核对，核对不了的中间偏移先保留并在交付时明确标注“需要实机验证”。

## 快速路径

### 1. 解包，拿两份 `main`

按 `references/extraction-and-keys.md` 操作。核心顺序：

1. `.nsz` → `.nsp`（`nsz -D`）；NSP 是 PFS0。
2. NSP → 各 NCA（`hactool --intype=pfs0 --outdir=...`）。
3. 找到 Program NCA（Content Type = Program，通常最大），解 ExeFS（必要时用 ticket 的 titlekey）。
4. ExeFS 里的 `main` 是 NSO0，解压成可反汇编的二进制。

读完新版 NSO header 的 `0x40` 处 ModuleId 后，取前 8 字节的大写 hex 作为 cheat 文件名。**先用旧版 `main` 验证**：它的前 8 字节必须等于旧 txt 文件名。

### 2. 盘点旧 txt

- 列出所有 `[分组名]`，确认没有丢组。
- 记下 `[Restore code]` 里每个补丁点的原指令。
- 记下所有 `580F0000` 根地址、`580F1000`/`780F0000`/`640F0000` 链。
- 对代码补丁，记下旧 site、旧 cave 地址、旧 cave 相对布局。
- 对每个补丁，判断旧 patch 是 `B`（直接跳走，之后靠 cave 里的 `B` 跳回来）还是 `BL`（cave 里以 `ret` 返回，`x30`/LR 是返回地址）。

### 3. 重定位代码补丁

按 `references/relocation-playbook.md`：

- 用 old/new NSO 的 `.text` 字节做 **unique-chunk voting**：在旧 site 周围切 16/24/32 字节块，在 new text 中找唯一命中，投票选 delta。
- 用 capstone 反汇编新旧候选位置，确认函数/指令上下文一致，不要只看地址差。
- 读新 site 的实际 4 字节指令；如果和旧原指令不同，**新版 cave 和 restore 里必须嵌新指令**，不能照抄旧指令。
- 新 cave 地址：新版 `text_size`（向上页对齐之前的 text 末尾）后的空白区；确认字节是 0、在可执行映射页内、空间够用。通常沿用旧 cave 的相对布局（例如 +0x00/+0x10/+0x20/+0x30/+0x3C）。
- 用新地址重算所有分支：
  - `B`: `0x14000000 | (((target - pc) >> 2) & 0x03FFFFFF)`
  - `BL`: `0x94000000 | ...`
  - cave 内的返回 `B` 目标通常是 `site + 4`；`BL` trampoline 若以 `ret` 结束则不要额外的返回 `B`。
  - cave 内的 `LDR (literal)`（例如 `1C000060`、`1C000061`）按相对布局加载旁边的浮点常量；布局不变时原字可复用，否则按 PC 相对重算 imm19。

### 4. 重定位数据和指针链

- `580F0000` 的 root 是 `.data`/`.bss` 中存放 8 字节指针的位置。
- 在旧 `.text` 找 `ADRP+ADD`/`ADRP+LDR` 对 root 或邻近全局量的引用，定位新版本对应代码后读新立即数。注意 Capstone 的寄存器 operand 是枚举 ID，不能和指令字段里的 5-bit 寄存器号直接比。
- root 没有直接引用时：找同一数据块里相邻且被代码引用的全局量，若旧→新整体位移一致，就用该位移推 root；再用块内 64 位数据的相似变化交叉验证（例：一组数据整体 +0x3E）。
- 最终字段偏移：对比新旧版访问同一对象的函数，把 `ldr/str [xN,#imm]` 对齐。偏移变化常是分段常量：
  - 例：player 结构体 0x2C8→0x2E0、0x338→0x350、0x400→0x418，说明这一段整体 +0x18；
  - 若 0x4C0→0x4E0，说明后面又多 +8；
  - 若 0x144→0x144，字段没变。
- 只改有证据的字段。中间链偏移（`+0xB8`、`+0`、`+0x80`、`+0x350` 等）无证据时保留旧值，并在交付说明中明确标注；实机测试失败时优先回来查这些。
- 指针链的 `640F0000` 值是 4 字节原始位模式：浮点要按 `struct.pack('<f', value)` 转，不要写十进制。

### 5. 生成、自检、实机测试

- 用 `scripts/cheat_tools.py verify <new.txt> <new_main_uncompressed>` 检查：
  - `[Restore code]` 的每个原指令与新版 `main` 同地址 4 字节一致；
  - 所有 `B`/`BL` 的目标落在预期 site/cave；
  - cave 地址在 `text_size` 之后、页边界之前；
  - 分组数量与旧文件一致。
- 复制到 `/atmosphere/contents/<BaseTitleID>/cheats/<NewBuildID>.txt`，旧文件保留。
- 按顺序试：
  1. 数值/静态码（money max、Exp 2x 等）；
  2. cave 码（Inf. HP、hp no dec）；
  3. 指针链码（max Weapon Count、magnet Radius 等）。
- **一次只开一个冲突组**：Exp 2x/5x/10x… 和 movespeed 5x/10x/20x 不要同时开；共享同一个 patch site 的组也不要同时开。
- 失败分类：
  - 一开就崩/死机：cave 地址、分支编码、cave 原指令写错了（先检查 site+4 的 B 和 `BL`/`ret` 语义）。
  - 游戏正常但数值不变：pointer chain 的 root 或最终字段偏移错了（最常见）；需要实机 pointer scan / 内存 dump 修正。
  - 数值不对/功能异常：字段语义或常量变了，先确认新版本是否改了机制。
- 让用户报告**具体 group 名**，再针对性修；不要在未验证前声称全部可用。

## 高频坑

- **hactool 的 Windows 路径**：输出路径含非 ASCII 字符时可能报 `Failed to convert ... to UTF-16!`。把工作目录设成 ASCII 路径，或者用相对输出目录。
- **旧 hactool 的 keyset**：遇到 `Key (...) must be 32 hex digits!`（常见于 34-hex 的 `mariko_master_kek_source_*`）会直接 fatal。造一个只含所需 key 的最小 keyset，或换新版 hactool/hactoolnet。
- **titlekey 不能预先解密再传**：在本环境使用的 hactool 上，`--titlekey` 应传 ticket 里的原始 16 字节 title key block（它会用 NCA keygen 对应的 titlekek 内部解密）。传预解密值会出现 `Error: section 0 is corrupted!`。如果传入原始块还是 corrupt，再查 keygen、`key_area_key_application_<rev>` 和 keyset 版本。
- **ticket 字段位置随签名类型变化**：先按签名字节算 body 起点，再读 body+0x40 的 title key block、body+0x145 的 key generation、body+0x160 的 rights ID。不要直接读固定 0x145。
- **NSO 文件偏移 ≠ 内存偏移**：解压后的 `main` 要用 NSO header 的分段信息做映射（通常是 file = mem + 0x100，但要按段算）。
- **`04000000 A V` 的 V 是 u32 数值**：和 NSO 文件里的字节比较时用 little-endian 读取（`struct.unpack_from('<I', ...)`），不要直接把内存字节序的 hex 当成值。
- **`580F0000`≠直接把地址放进寄存器**：它是“从 main NSO 的静态地址读 8 字节指针”；之后的 `580F1000` 才是解引用。
- **Build ID 长度**：本环境用 NSO ModuleId 前 8 字节（16 hex）作为文件名；大小写与旧文件保持一致（案例中为全大写）。别把整个 32 字节 ModuleId 写进文件名。
- **函数会被拆分/重排**：案例中旧的 magnet 函数在新版被拆到两个函数里，不要假定整个函数长度不变；用 chunk 搜索和上下文确认。
- **不要给所有数据地址统一加同一个 delta**：数据区有多个块，位移可能不同（案例里有 +0x76360、+0x16358 两种）。
- **最终判断交给实机**：静态核对能确认代码补丁和大部分字段，但中间指针链没有运行时内存时无法百分百确认。

## 参考资料

- `references/extraction-and-keys.md` — NSZ/NSP/NCA/NSO 提取、ticket/titlekey、密钥和路径问题。
- `references/relocation-playbook.md` — 代码/数据重定位算法、分支编码、字段偏移推断。
- `references/cheat-vm.md` — Atmosphère/Breeze cheat VM 行格式速查。
- `references/case-warhammer-survivors.md` — 本次真实案例（2.1.2 → 3.0.0）的完整地址和数字。
- `scripts/nso_info.py` — 读取 NSO0 header、Build ID、段映射。
- `scripts/ticket_info.py` — 解析 ticket、显示 keygen/rights id/加密 titlekey，并可选解密。
- `scripts/cheat_tools.py` — unique-chunk locate、分支编码/解码、cheat 文件校验。
- `scripts/requirements.txt` — Python 依赖。
