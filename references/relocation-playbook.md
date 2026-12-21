# 重定位 playbook：代码点、cave、指针根和结构体字段

本文假设 `old_main` 和 `new_main` 是已经用 `hactool --intype=nso0 --uncompressed` 解压出来的 NSO0；所以 header 里的压缩 flag 已清零，可以直接按段映射。

## 0. 先建立“地址 → 文件偏移”映射

用 `scripts/nso_info.py` 或自己写：

```python
import struct

def segs(nso: bytes):
    out = []
    for name, fo, mo, sz in (
        ("text",   0x10, 0x14, 0x18),
        ("rodata", 0x20, 0x24, 0x28),
        ("data",   0x30, 0x34, 0x38),
    ):
        out.append((name, struct.unpack_from("<I", nso, fo)[0],
                    struct.unpack_from("<I", nso, mo)[0],
                    struct.unpack_from("<I", nso, sz)[0]))
    return out

def file_offset(nso, addr):
    for name, fo, mo, sz in segs(nso):
        if mo <= addr < mo + sz:
            return fo + (addr - mo)
    raise ValueError(hex(addr))

def read_u32(nso, addr):
    off = file_offset(nso, addr)
    return struct.unpack_from("<I", nso, off)[0]
```

注意：`build_id = nso[0x40:0x60]`，cheat 文件名用它的前 8 字节转大写 hex。text size 在 0x18，页对齐后 = `(text_size + 0xFFF) & ~0xFFF`。

## 1. 把旧代码补丁点映射到新版

旧 cheat 里的 `04000000 <addr> <value>` 有两类：

- **restore / 原指令**：`value` 是旧版本该地址的指令；
- **patch**：`value` 是一条跳转（`B`/`BL`），跳到 cave；或直接改指令（比如给某条指令换 opcode）。

### 1.1 用字节块投票定位

函数可能整体移位，中间还可能插入/删除代码，不能用统一的 delta 硬加。可以取旧 site 周围若干字节切成块，在新 text 中找唯一命中，按 delta 投票：

```python
def locate_site(old_text, new_text, old_site, radius=0x100, chunk=24):
    st = old_site - radius
    region = old_text[st:old_site + radius]
    votes = {}
    for off in range(0, len(region) - chunk + 1, 4):
        pat = region[off:off + chunk]
        i = new_text.find(pat)
        if i < 0:
            continue
        if new_text.find(pat, i + 1) >= 0:       # 只接受唯一命中
            continue
        delta = i - (st + off)
        votes[delta] = votes.get(delta, 0) + 1
    return sorted(votes.items(), key=lambda kv: -kv[1])[:5]
```

- 16/24 字节块通常足够；先试 24 或 32，不行再降到 16。
- 如果所有块都有多个命中（代码高度重复），换半径、换 chunk，或者找函数里更独特的常量/字符串/switch jump table。
- 得到候选 delta 后，`new_site = old_site + delta`，用 capstone 对新旧批量反汇编，逐行比较指令序列；**不要只信 delta**。
- 即便函数被拆开（案例中 magnet 函数被拆分到两个新函数），附近大量的相同指令块仍能投票成功。

### 1.2 检查新 site 的实际原指令

```python
new_orig = read_u32(new_main, new_site)
```

把 `new_orig` 转成指令文本（capstone）与旧 site 原指令对比：

- 只是地址或编码长度变化：原指令不变，cave 里可以照抄；
- **寄存器/立即数变了**：很可能是结构体字段偏移变化。例如旧 `str s0, [x19, #0x2C8]` 在新版变成 `str s0, [x19, #0x2E0]`。这时 cave 里嵌入的“原指令”必须改成新指令，`[Restore code]` 和该 group 的 restore 行也要改成新指令，不能写旧值。

判断 B / BL：

```python
def decode_branch(pc, word):
    op = word & 0xFC000000
    if op not in (0x14000000, 0x94000000):
        return None
    imm = word & 0x03FFFFFF
    if imm & 0x02000000:
        imm -= 0x04000000
    return pc + (imm << 2), op == 0x94000000
```

- `B`（0x14…）直接跳走；通常 cave 末尾用另一条 `B` 跳回 `site + 4`。
- `BL`（0x94…）会设置 LR；cave 通常以 `RET` 结束，自动回到 `site + 4`，不需要额外的返回分支。
- 不要只按“旧 patch 是 0x14 还是 0x94”决定，仍要反汇编确认。

## 2. 新 cave：搬到哪里

旧 cheat 的 cave 常见位置是 `.text` 的末尾页内空白：`text_size` 到下一个页边界之间。旧 txt 里的地址可能正好等于旧 `text_size`。

新版本：

1. 取 `new_text_size`（header 0x18）并页对齐，计算可写空间 `align_up(new_text_size, 0x1000) - new_text_size`。
2. 检查这段字节是否全 0（至少覆盖你要用的长度）。
3. 如果空间够，就以 `new_text_size` 作为新 cave 起点，沿用旧 cave 的相对布局（+0x00、+0x10……）。
4. 不够就找其它 code cave（函数之间的大块 0 padding、`.text` 里未使用区域），但要注意该页可执行；修改 `old cave - old_text_size` 的相对位置不是必须的。

新 cave 地址必须 4 字节对齐。检查 `new_text_size + 0x4C ≤ align_up(new_text_size, 0x1000)`（案例里末尾用了 0x4C 字节）。

重写分支：

```python
def branch(pc, target, link=False):
    delta = target - pc
    assert delta % 4 == 0
    imm = (delta >> 2) & 0x03FFFFFF
    return (0x94000000 if link else 0x14000000) | imm
```

- patch site：`branch(new_site, new_cave_group, link=(old was BL))`
- cave 返回：`branch(cave_addr_of_back_branch, new_site + 4, link=False)`
- cave 里的条件常量/浮点常量：照旧复制；除非你确认机制变了。

### trampoline 的两种模板

B 型（例如 Inf. HP / money max / Exp / movespeed）：

```
[site]
  B  cave+0            ; 或 BL（如果 cave 里最后 ret）
[cave+0x00] LDR s0, [literal]     ; 1C0000xx
[cave+0x04] <new original instr>  ; 例如新的 str s0,[x19,#0x2E0]
[cave+0x08] B  site+4             ; 跳回 patch 之后
[cave+0x0C] <float constant>
```

BL + RET 型（例如 hp no dec）：

```
[site]
  BL cave+0x30
[cave+0x30] fmov s8, wzr          ; 修改输入
[cave+0x34] <new original instr>
[cave+0x38] RET                   ; 回到 site+4
```

`LDR sN, label` 是 PC 相对编码。若 cave 布局保持（常量仍在 +0x0C），旧指令 `1C000060`/`1C000061` 可复用；若移动了常量，需要重算 imm19 或直接用新汇编。

## 3. 数据/指针链的地址重定位

### 3.1 读法

| 行 | 含义 |
|---|---|
| `580F0000 A` | `R = *(u64 *)(main + A)`，从 main NSO 的静态地址读一个 8 字节指针 |
| `580F1000 O` | `R = *(u64 *)(R + O)` |
| `780F0000 O` | `R += O`（不做解引用） |
| `640F0000 O V` | `*(u32 *)(R + O) = V` |

`580F0000` 的 root 位于 `.data`/`.bss`。它常常不是代码直接引用的（可能通过表或运行时初始化），所以不能只靠找 `ADRP`。

### 3.2 直接引用法

在旧 `.text` 找对 root 的引用：

- `ADRP xN, page` + `ADD xN, xN, #imm` → `page + imm`;
- `ADRP xN, page` + `LDR xT, [xN, #imm]` → `page + imm`；
- 也可能先把 page 装进寄存器，再在别处加/读。写个扫描器，对每条 `ADRP` 解出目标页，跟踪接下来若干条指令里的 `ADD`/`LDR`/`STR` 立即数，若等于 root 就记录。

解码 ADRP：

```python
imm = sign_extend(((immhi << 2) | immlo), 21) << 12
page = (pc & ~0xFFF) + imm
```

**容易错**：用 capstone 做寄存器跟踪时，`operand.reg` 是 capstone 的寄存器枚举，不是指令字里的 5-bit 寄存器号（第 5-9 位）。先把 ADRP 的目标寄存器从 capstone 的第一个 operand 取出，再用它比。

拿到所有引用后，用第 1 节的 chunk 投票找新代码对应位置，读新指令的 `page + imm`，就是新 root。

### 3.3 邻居位移法（没有直接引用时）

案例：旧 `0x083ABEE0` 没有直接代码引用，但相邻的：

- `0x083ABEC8` → 新 `0x083C2228`
- `0x083ABEE8` → 新 `0x083C2248`
- `0x083ABEF0` → 新 `0x083C2250`

三者相对旧地址位移都是 `+0x76360`，所以 root `0x083ABEE0` 的新地址就是 `0x083C2240`。

另两组：
- `0x083ADE78` → `0x083C41D0`（邻居 `0x083ADE60`→`0x083C41B8`、`0x083AD8E8`→`0x083C3C40`，位移 `+0x16358`）；
- `0x083A7BE8` → `0x083BDF40`（同 `+0x16358`，并由新代码 0x5C660C0/0x5C66154 对 0x83BDF40 的直接引用确认）。

核对方法：

1. 找到至少两个邻居的旧→新地址，确认位移相同；
2. 对 root 所在的数据区，比较旧/新的 64-bit 值序列（例如该块的指针值整体 +0x3E 或 +0x3C），看是否落在与邻居一致的偏移；
3. 有直接代码引用时优先用直接引用，邻居法只作交叉验证。

案例数据区的 64-bit 值看起来像运行时指针/池偏移；位移可能不是整齐的，所以**重点看邻居地址的位移，不要盲信值本身的差值**。

### 3.4 最终字段偏移 vs 中间链偏移

指针链：

```
580F0000 <root>        ; 根指针
580F1000 0xB8          ; root->+0xB8
580F1000 0            ; +0x00
580F1000 0x80          ; +0x80
580F1000 0x350         ; +0x350
780F0000 0x2C8         ; 最终字段
640F0000 0 440AC000
```

- **中间链偏移**在管理类对象上（例如 +0xB8、+0x80、+0x350）；**最终字段**在游戏对象上（例如 HP 0x2C8）。
- 新版通常改的是游戏对象的结构体，因此最终字段偏移要重点核对；中间链偏移如果找不到直接代码证据，先保留。
- 对最终字段，用旧/新代码差异判断：旧函数 `str s0, [x19, #0x2C8]` 在新版变成 `#0x2E0`，那么 chain 里的 `780F0000 2C8` 就要改成 `780F0000 2E0`。

## 4. 结构体字段偏移的推断

对同一个函数（或同类对象上的相邻函数）在新旧版做对齐反汇编，收集所有 `ldr/str [xN,#imm]`：

| 旧偏移 | 新偏移 | 说明 |
|---|---|---|
| 0x144 | 0x144 | 不变 |
| 0x1B0 | 0x1B8 | +8 |
| 0x2B8 | 0x2D0 | +0x18 |
| 0x2C0 | 0x2D8 | +0x18（速度补丁 store） |
| 0x2C8 | 0x2E0 | +0x18（HP） |
| 0x338/0x339 | 0x350/0x351 | +0x18 |
| 0x3F8/0x3FC | 0x410/0x414 | +0x18 |
| 0x400 | 0x418 | +0x18 |
| 0x4C0 | 0x4E0 | +0x20（后面又多 8） |

推断方式不是“找一个最大的偏移”而是找**夹逼证据**：如果 0x338→0x350、0x400→0x418 都是 +0x18，那 0x338 到 0x400 之间所有字段整体 +0x18（除非同时有插入和删除，概率极低）。所以：
- 0x350/0x354/0x358/0x35C → 0x368/0x36C/0x370/0x374；
- 0x3F8/0x3FC → 0x410/0x414。

有时候不同对象上有相同的偏移但含义不同，务必确认它们属于同一结构体（例如都是 HP 函数里的 x19）。不要用全局的“offset → offset”映射。

此外，注意补丁指令内嵌的是以 `x19` 还是 `x0` 为基址：案例旧 movespeed patch 的 cave 把 `str s0,[x19,#0x2C0]` 写成了 `str s0,[x0,#0x2C0]`，这是因为当时 x0==x19 的临时别名。新版可以直接用新原指令（x19 + 0x2D8），更稳。

## 5. 自动定位数据引用（脚本）

`scripts/cheat_tools.py` 提供：

- `locate`：unique-chunk 投票；
- `decode`/`encode`：B/BL；
- `verify`：检查 `[Restore code]` 与新版 main 的一致性、列出所有分支目标、检查 cave 范围；
- 解析 cheat 文本的 group 结构。

示例：

```bash
python scripts/cheat_tools.py locate old_main.nso new_main.nso 0x06063AF8
python scripts/cheat_tools.py verify adapted.txt new_main.nso
```

扫描 `ADRP` 引用和跟踪寄存器可以用 capstone 手写；`scripts/cheat_tools.py` 的 `verify` 不尝试理解所有数据语义，只做结构检查。

## 6. 交付前的清单

- [ ] 新旧 group 数量、名字、顺序一致；
- [ ] `[Restore code]` 的每个地址与新版 `main` 的 4 字节原指令一致；
- [ ] 所有 `B`/`BL` 目标落在预期的 site/cave；
- [ ] cave 地址在 `text_size` 之后、页边界之前，且原区域是 0；
- [ ] `[Restore code]`/各 group 的 restore 行使用新原指令；
- [ ] root 和最终字段偏移已根据新版代码更新；
- [ ] 中间链偏移未核对的，在交付说明里明确标注“需实机确认”；
- [ ] 旧版 txt 保留，新版文件名是 `<NewBuildID>.txt`；
- [ ] 在实机上按“简单静态码 → cave 码 → 指针码”的顺序测试，一次只开一个冲突组。
