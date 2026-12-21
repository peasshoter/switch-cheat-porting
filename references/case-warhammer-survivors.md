# 案例：Warhammer Survivors 2.1.2 → 3.0.0

这是一次完整成功案例。记录具体数字，方便日后核对流程和对照结果。

## 输入

- 游戏：Warhammer Survivors
- 本体 Title ID：`0100CAA026246000`
- 更新 Title ID：`0100CAA026246800`
- 旧版：游戏显示 `2.1.2`，旧 Build ID `83621B313B2FB3C8`（`...v131072...nsz`）
- 新版：游戏显示 `3.0.0`，新 Build ID `436A62A2B2436E4E`（`...v327680...nsp`）
- 平台：Atmosphère 实机；旧文件来自 Breeze / pspmaster
- 旧 txt 有 26 个分组、149 行代码行（文件 210 行）

> 包名中的 title version（`v131072`、`v327680`）与游戏内显示的 2.1.2 / 3.0.0 不是一回事；以 NSO Build ID 为准。

## 解包细节

- 旧版 `.nsz` 用 Python `nsz 5.0.0` 解成 NSP；新版本体直接是 NSP。
- NSP 用 `hactool` PFS0 提取。
- 新 NSP 的 program NCA：`84302faed6cab327f311fe697f559934.nca`；旧版解 NSZ 后为 `0f6d5f50d589a216161e7e56b74a22c0.nca`。
- 两个更新包的 ticket 相同：rights ID `0100CAA0262468000000000000000016`，ticket key generation `0x16`，NCA master key revision `0x15`。`titlekek_15` 可解；使用的 keyset 是 v22.1.0（`prod.keys` 含 `key_area_key_application_15`、`titlekek_15`）。
- ExeFS 用 hactool 解出 `main` / `main.npdm` / `rtld` / `sdk` / `subsdk0`。
- `main` 解压后：
  - old：text size `0x06236EB4`
  - new：text size `0x06249A44`
- NSO header 0x40 的 Build ID 前 8 字节即为 cheat 文件名，已验证 old 与旧文件名一致。

## 代码补丁点映射

| 语义 | 旧 site | 新 site | 新原指令 | 说明 |
|---|---:|---:|---|---|
| Inf. HP | `0x06063AF8` | `0x060C9B18` | `BD02E260` = `str s0, [x19, #0x2E0]` | 旧 `BD02CA60` = `str s0,[x19,#0x2C8]`；字段偏移变了 |
| hp no dec | `0x06063AF0` | `0x060C9B10` | `1E283800` = `fsub s0, s0, s8` | 原指令不变 |
| Exp 倍率 | `0x060610A4` | `0x060C70C4` | `1E202920` = `fadd s0, s9, s0` | 原指令不变 |
| money max | `0x05C0CD10` | `0x05C48EA0` | `BD008521` = `str s1, [x9, #0x84]` | 原指令不变 |
| movespeed 倍率 | `0x06067E7C` | `0x060CDEBC` | `BD02DA60` = `str s0, [x19, #0x2D8]` | 旧 `BD02C260` = `str s0,[x19,#0x2C0]`；字段偏移变了 |

## 代码 cave

- 旧 cave base = 旧 text size = `0x06236EB4`
- 新 cave base = 新 text size = `0x06249A44`
- 相对布局完全沿用旧版：
  - `+0x00` Inf. HP trampoline
  - `+0x10` Exp trampoline
  - `+0x20` money trampoline
  - `+0x30` hp no dec trampoline
  - `+0x3C` movespeed trampoline
- 新 text size 到页边界（`0x0624A000`）有 `0x5BC` 字节空白，实测为 0，足够且可执行。
- 生成的补丁分支（新）：
  - Inf. HP `0x060C9B18`: `1405FFCB` → `0x06249A44`；cave `+0x08` 回跳 `17FA0034` → `0x060C9B1C`
  - hp no dec `0x060C9B10`: `9405FFD9` → `0x06249A74`（BL；cave 以 `D65F03C0` = `ret` 结束）
  - Exp `0x060C70C4`: `14060A64` → `0x06249A54`；回跳 `17F9F59A` → `0x060C70C8`
  - money `0x05C48EA0`: `141802F1` → `0x06249A64`；回跳 `17E7FD0E` → `0x05C48EA4`
  - movespeed `0x060CDEBC`: `1405EEF1` → `0x06249A80`；回跳 `17FA110E` → `0x060CDEC0`
- Inf. HP / money / movespeed 的 `LDR sN, literal` 字（`1C000060` / `1C000061`）保持不变，因为常量仍在 `cave + 0x0C`。
- cave 内嵌的原指令用**新版原指令**：Inf. HP 用 `BD02E260`，movespeed 用 `BD02DA60`；`[Restore code]` 也一样。

## 数据根与指针链

### root 映射

| 用途 | 旧 root | 新 root | 位移 | 证据 |
|---|---:|---:|---:|---|
| 玩家链 | `0x083ABEE0` | `0x083C2240` | `+0x76360` | 邻居 `0x83ABEC8→0x83C2228`、`0x83ABEE8→0x83C2248`、`0x83ABEF0→0x83C2250` |
| RunCoins 链 | `0x083ADE78` | `0x083C41D0` | `+0x16358` | 邻居 `0x83ADE60→0x83C41B8`、`0x83AD8E8→0x83C3C40`；数据块模式一致 |
| magnet Radius 链 | `0x083A7BE8` | `0x083BDF40` | `+0x16358` | 新代码 0x5C660C0/0x5C66154 的 `adrp #0x83BD000 + #0xF40`；数据值 +0x3E |

### 结构体字段

玩家对象（同一个 `x19`）：

| 旧 | 新 | 变化 |
|---:|---:|---|
| `0x144` | `0x144` | 不变（invincibility；在新移速函数里仍是 `ldr/str s?, [x19,#0x144]`） |
| `0x1B0` | `0x1B8` | +8 |
| `0x2B8` | `0x2D0` | +0x18 |
| `0x2C0` | `0x2D8` | +0x18 |
| `0x2C4` | `0x2DC` | +0x18 |
| `0x2C8` | `0x2E0` | +0x18（HP） |
| `0x2E1` / `0x2E2` | `0x2F9` / `0x2FA` | +0x18 |
| `0x318` | `0x330` | +0x18 |
| `0x338` / `0x339` | `0x350` / `0x351` | +0x18 |
| `0x350` | `0x368` | +0x18 |
| `0x354` | `0x36C` | +0x18 |
| `0x358` | `0x370` | +0x18 |
| `0x35C` | `0x374` | +0x18 |
| `0x3F8` | `0x410` | +0x18 |
| `0x3FC` | `0x414` | +0x18 |
| `0x400` | `0x418` | +0x18 |
| `0x4C0` | `0x4E0` | +0x20（后面又多 8） |
| `0x4CC` | `0x4EC` | +0x20 |
| `0x4D0` | `0x4F0` | +0x20 |

`0x350..0x35C` 的“+0x18”不是直接逐个读到的，而是由 `0x338→0x350`、`0x400→0x418` 夹逼得到；`0x3F8/0x3FC` 同理。

### magnet Radius 的特别情况

- 旧 magnet 函数 `0x5BF9B90` 在新版被拆开：
  - 新版主体函数 `0x5C66090`
  - 旧 tail（写 radius）的对应代码在 `0x5C34720` 函数，`0x5C34824` 仍是 `str s0, [x19, #0x80]`
- 旧的 getter 调用 `0x57B4C30` 在新版对应 `0x580FAF0`（`ldr s0, [x0, #0x10]; ret`）
- 半径字段 `+0x80` 保持不变。
- 旧 `[magnet Radius]` 的中间链（`+B8→+0→+350→+2E8→+80`）在新版没有直接运行时证据；交付时保留并在实机确认。GBAtemp 的同 BID 帖在 2026-12-15 单独更新过 `[magnet Radius]`，说明这是最需要验证的码之一。

## 最终补充

- 新 Build ID 文件：`436A62A2B2436E4E.txt`
- 26 个分组、149 行代码行，与原文件一致
- `[Restore code]` 已更新为新版版：
  - `060C9B18 BD02E260`
  - `060C9B10 1E283800`
  - `060C70C4 1E202920`
  - `05C48EA0 BD008521`
  - `060CDEBC BD02DA60`
- 用户 2026-12-21 在 Atmosphère 实机确认可用。
