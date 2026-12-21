# 提取 main NSO、处理 ticket 和 keys

这套流程在 Windows 上验证过；命令以 `hactool`（SciresM 版）为主，`nsz` 用 pip 安装的 Python 版。路径尽量放在 ASCII 目录里（见文末的 Windows 坑）。

## 1. 工具和 Python 依赖

- `hactool`（带 `--exefsdir`/`--titlekey`/`--intype=nso0 --uncompressed`）
- `nsz`（NSZ 解压）
- Python 3，以及 `scripts/requirements.txt` 中的 `capstone`、`pycryptodome`、`zstandard`、`keystone-engine`
- `prod.keys`：版本要能覆盖游戏固件

```bash
python -m pip install -r scripts/requirements.txt
```

## 2. NSP / NSZ → NCA

NSP 是 PFS0 容器，直接列出/提取其中文件。NSZ 是压缩过的 NSP，先用 `nsz` 解成 NSP。

```bash
# NSZ -> NSP（-D = decompress；--keys 指向 prod.keys）
nsz -D -o out_nsz --keys prod.keys game.nsz

# 列出 NSP / 提取 NCA、tik、cert、xml
hactool --intype=pfs0 --keyset=prod.keys -i game.nsp
hactool --intype=pfs0 --keyset=prod.keys --outdir=nsp_files game.nsp
```

NSP 里通常有 `*.tik`、`*.cert`、若干 `*.nca`、`*.cnmt.nca` 和 `*.cnmt.xml`。Program NCA 通常是最大的那个；用 `hactool --intype=nca ... -i` 看 `Content Type: Program` 确认。也可以按 NCA header 的 ContentType 字段（文件内 0x205，0=Program）筛选。

> 解压/提取本身不需要 titlekey；只有读 NCA 内容时才需要。不要在这一步被 "Invalid NCA header" 吓到，那通常是没给 keyset 或 keys 不够新。

## 3. Program NCA → ExeFS

如果 NCA 是 `Titlekey crypto`（有 Rights ID），需要对应 ticket 的 title key。先看 NCA 信息：

```bash
hactool --intype=nca --keyset=prod.keys -i program.nca
```

关注这些行：

- `Content Type: Program`
- `Master Key Revision: 0x15` / `KeyGeneration`（对应 NCA header 0x220）
- `Encryption Type: Titlekey crypto`
- `Rights ID: ...`
- `Section 0: ... Partition Type: ExeFS`（有的游戏 section 是 PartitionFS）

给 titlekey 解 ExeFS：

```bash
hactool --intype=nca --keyset=prod.keys \
  --titlekey=<TICKET_RAW_TITLEKEY_BLOCK> \
  --exefsdir=exefs program.nca
```

`--titlekey` 在本环境使用的 hactool 上接受 **ticket 里的原始 16 字节 title key block**，而不是已经用 titlekek 解出来的值。传预解密值会得到 `Error: section 0 is corrupted!`；传原始块后 hactool 会打印类似：

```
Titlekey (Encrypted) (From CLI)     <raw block>
Titlekey (Decrypted) (From CLI)     <decrypted key>
```

并且 section 0 正常。如果传原始块仍报 corrupted，依次查：

1. 这个 ticket 是不是该 Rights ID 对应的那个（update 的 Rights ID 末尾常是 `...16` 之类，不等于 base title id）。
2. `prod.keys` 里有没有 `key_area_key_application_<master_key_rev>`。
3. NCA 的 key generation / master key rev 是否超出了 keyset 覆盖范围。
4. ticket 的 titlekey 是否真的用 titlekek_<keygen-1> 解出来。

## 4. ticket → titlekey

Switch ticket 的签名区长度不固定。先读 0x0 的 signature type，算出 ticket body 的起点，再按 body 内偏移读字段：

| body 偏移 | 字段 |
|---|---|
| 0x40 | title key block（common ticket 取前 16 字节） |
| 0x140 | format version |
| 0x141 | title key type（0=common, 1=personalized） |
| 0x142 | ticket version（u16） |
| 0x144 | license type |
| 0x145 | key generation |
| 0x160 | rights ID（16 字节） |

签名类型与 body 起点：

| signature type | 签名长度 | padding | body 起点 |
|---|---|---|---|
| 0x10000 RSA-4096 SHA1 | 0x200 | 0x3C | 0x240 |
| 0x10001 RSA-2048 SHA1 | 0x100 | 0x3C | 0x140 |
| 0x10002 ECDSA SHA1 | 0x3C | 0x40 | 0x80 |
| 0x10003 RSA-4096 SHA256 | 0x200 | 0x3C | 0x240 |
| 0x10004 RSA-2048 SHA256 | 0x100 | 0x3C | 0x140 |
| 0x10005 ECDSA SHA256 | 0x3C | 0x40 | 0x80 |

`body = 4 + sig_len + pad`。不要直接读 ticket 文件的固定 0x145。

**key generation 与 titlekek 的对应**：本案例中 ticket 的 `body+0x145 = 0x16`、NCA 的 key generation 也是 0x16；实际用 `titlekek_15` 解密 title key（即 index = keygen - 1；generation 0/1 归到 0 的特殊情况）。用 `scripts/ticket_info.py ticket.tik --keys prod.keys` 可以直接看解析结果和候选解密。

```python
# 核心逻辑：common ticket
enc = ticket[body+0x40:body+0x50]
key = titlekek[key_generation - 1]
titlekey = AES.new(key, AES.MODE_ECB).decrypt(enc)
```

personalized ticket（type 1）不是 AES-ECB 的 16 字节块，而是 RSA-2048/OAEP 风格的块，需要 `eticket_rsa_keypair`；普通场景较少见。

## 5. NSO0 → 解压 main

ExeFS 中有 `main`、`main.npdm`、`rtld`、`sdk`、`subsdk0`。`main` 是 NSO0，可能用 LZ4 或 zstd 压缩。解压：

```bash
hactool --intype=nso0 --uncompressed=main.uncompressed exefs/main
```

（本案例中 hactool 可自动识别 `main` 为 NSO0；若版本不认，显式加 `--intype=nso0`。）

NSO0 header（小端）：

| 偏移 | 字段 |
|---|---|
| 0x00 | "NSO0" |
| 0x04 | version |
| 0x08 | reserved |
| 0x0C | flags（bit0-2 段压缩，bit3-5 段 hash，bit6 execute-only，bit7 zstd） |
| 0x10 | text file offset |
| 0x14 | text memory offset |
| 0x18 | text size（解压后） |
| 0x1C | module name offset |
| 0x20 | rodata file offset |
| 0x24 | rodata memory offset |
| 0x28 | rodata size |
| 0x2C | module name size |
| 0x30 | data file offset |
| 0x34 | data memory offset |
| 0x38 | data size |
| 0x3C | bss size |
| 0x40 | ModuleId（Build ID 的来源，最多 32 字节） |
| 0x60 | text file size（压缩时） |
| 0x64 | rodata file size |
| 0x68 | data file size |

解压后（flags 的 bit0-2 清零）可以直接用 `file_off = seg.file_off + (addr - seg.mem_off)` 把模块地址映射到文件偏移。解压文件的常见规律是 `file = mem + 0x100`，但**按段算**更稳。

## 6. Build ID 与文件名

- Build ID 取 NSO0 header 0x40 处的 ModuleId。
- 本案例中 Atmosphère/Breeze 的 cheat 文件名使用其前 8 字节的大写 hex（例如 `83621B313B2FB3C8.txt`）；新版本是 `436A62A2B2436E4E.txt`。先用旧 `main` 的 ModuleId 对旧文件名验证一次，再给新版命名。
- 存放路径：`/atmosphere/contents/<BaseTitleID>/cheats/<BuildID>.txt`。更新包的 Title ID 通常比本体大 0x800，但 cheats 文件夹用本体 Title ID。
- 旧版本文件可以保留；Atmosphère 会根据运行中的 Build ID 选择对应 txt。

## 7. keys 不够新时

症状：

- `Invalid NCA header! Are keys correct?`
- `Master Key Revision: 0x15 (Unknown)`
- 能解 NCA header 但 `section 0 is corrupted`

处理顺序：

1. 用更新的 `prod.keys`（例如对应 22.x 的 keyset）。
2. 仍然缺：在 Switch 上用 **Lockpick_RCM**（Atmosphère 整合包里的 payload）从当前系统导出 `prod.keys`。不要向模型或聊天中贴密钥内容，文件留在本地即可。
3. 只用少量 key 的最小 keyset 有时能避开旧 `hactool` 对新 key 名称的解析问题，但缺的 key 不能靠删行补出来。

## 8. Windows / 旧 hactool 的坑

- **非 ASCII 路径**：`hactool` 用 ANSI 转换输出路径，遇到中文目录会报 `Failed to convert ... to UTF-16!`。把运行目录设到 ASCII 路径，传相对输出目录（例如 `--outdir=work\new_nsp`），或者先把工作目录映射成 ASCII 短路径（注意 8.3 短路径顶部的用户名/目录仍可能带中文）。
- **34-hex 的 key 行**：旧 `hactool` 读到 `mariko_master_kek_source_*` 这类 34 位 hex 值会 fatal：`Key (...) must be 32 hex digits!`。用只包含 `header_key`、`key_area_key_application_<rev>`、`titlekek_<rev>`、`master_key_<rev>` 等所需项的最小 keyset；或者改用支持新 keys 的 hactoolnet。
- 旧 `hactool` 的 `-t` 类型列表中不一定有 `nso0`，但这不影响 `--intype=nso0` 的使用；先 `--intype=nso0 -i` 看是否能识别。
- `hactool` 的 `-i` / `--list` 选项在不同版本差异较大；以 `hactool -h` 输出为准。

## 9. 最小命令清单

```bash
# NSZ -> NSP
nsz -D -o out_nsz --keys prod.keys update.nsz

# NSP -> NCAs / tickets
hactool --intype=pfs0 --keyset=prod.keys --outdir=nsp_files update.nsp

# 识别 Program NCA
hactool --intype=nca --keyset=prod.keys -i nsp_files/<prog>.nca

# ticket 信息（先看 keygen / rights id / enc titlekey）
python scripts/ticket_info.py nsp_files/<rights_id>.tik --keys prod.keys

# 解 ExeFS（titlekey 用 ticket 里的 raw block）
hactool --intype=nca --keyset=prod.keys --titlekey=<raw_block> \
  --exefsdir=exefs nsp_files/<prog>.nca

# NSO 解压
hactool --intype=nso0 --uncompressed=main.uncompressed exefs/main

# 检查 Build ID 和段布局
python scripts/nso_info.py main.uncompressed
```
