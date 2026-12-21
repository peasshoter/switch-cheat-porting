# switch-cheat-porting

[![skills.sh](https://skills.sh/b/peasshoter/switch-cheat-porting?style=for-the-badge)](https://skills.sh/peasshoter/switch-cheat-porting/switch-cheat-porting)

一个用于把 Switch 金手指（Atmosphère / Breeze 的 `<BuildID>.txt`）从旧游戏版本适配到新版本的 Agent Skill。

> 已用真实案例在 Atmosphère 实机验证：**Warhammer Survivors 2.1.2 → 3.0.0**，Build ID `83621B313B2FB3C8` → `436A62A2B2436E4E`。适配后的金手指经用户确认可用。

## 它解决什么

游戏更新后，旧版 `<OldBuildID>.txt` 经常因为代码移位、code cave 失效、全局指针变量移位或结构体字段偏移变化而不能用。本 skill 把完整流程整理成可重复执行的工作流：

1. 从旧/新 NSP、NSZ 或 XCI 提取 `ExeFS/main` NSO，读取新 Build ID（NSO ModuleId 前 8 字节）。
2. 盘点旧 txt：分组、条件按键、`[Restore code]` 原指令、补丁 site、cave 和指针链。
3. 用 unique-chunk voting 配合 Capstone 反汇编，定位新旧版本中对应的补丁点。
4. 读取新 site 的真实指令，重建 cave trampoline，并重算 `B` / `BL` 分支。
5. 通过 ADRP/ADD 或 ADRP/LDR 引用、邻近全局量位移、结构体字段对比，更新指针链 root 与最终字段偏移。
6. 生成 `<NewBuildID>.txt`，用 `scripts/cheat_tools.py verify` 自检，并在实机上按组测试。

完整步骤见 [SKILL.md](SKILL.md)，真实案例见 [references/case-warhammer-survivors.md](references/case-warhammer-survivors.md)。

## 安装

```bash
npx skills add peasshoter/switch-cheat-porting
```

也可以克隆后手动复制到用户级 skills 目录：

```bash
git clone https://github.com/peasshoter/switch-cheat-porting.git
mkdir -p ~/.agents/skills
cp -r switch-cheat-porting ~/.agents/skills/switch-cheat-porting
```

Windows 的用户级目录是 `%USERPROFILE%\.agents\skills\`。

## 使用

直接对 agent 说：

```text
帮我适配一下《XXX》新版本的金手指。
旧版 txt：...
新版游戏文件：...
Title ID：...
平台：Atmosphère 实机
```

也可以明确点名 `switch-cheat-porting` skill。

### 需要的材料

- 旧版 `<OldBuildID>.txt`
- 旧版和新版游戏文件（NSP / NSZ / XCI，或已解出的 `ExeFS/main`）
- Title ID、旧 Build ID、新 Build ID
- 与游戏固件版本匹配的 `prod.keys`（只在本地使用）
- `hactool`、`nsz`，以及 `pip install -r scripts/requirements.txt`

## 辅助脚本

```bash
python scripts/nso_info.py new_main.nso
python scripts/ticket_info.py path/to/ticket.tik --keys prod.keys
python scripts/cheat_tools.py locate old_main.nso new_main.nso 0x06063AF8
python scripts/cheat_tools.py verify 436A62A2B2436E4E.txt new_main.nso
```

- `scripts/nso_info.py` — 读取 NSO0 header、Build ID、段映射
- `scripts/ticket_info.py` — 解析 ticket、keygen、rights ID、title key 候选
- `scripts/cheat_tools.py` — 定位新 site、分支编码/解码、校验 restore 指令与 cave

## 目录结构

```text
switch-cheat-porting/
├── SKILL.md
├── references/
│   ├── extraction-and-keys.md
│   ├── relocation-playbook.md
│   ├── cheat-vm.md
│   └── case-warhammer-survivors.md
└── scripts/
    ├── nso_info.py
    ├── ticket_info.py
    ├── cheat_tools.py
    └── requirements.txt
```

## 范围与注意

- 仅用于自己合法拥有的游戏，面向单机/离线场景。
- 本仓库不包含游戏文件、`prod.keys`、ticket 或任何成品金手指。
- 不用于在线多人作弊、绕过反作弊或规避 DRM。
- 静态校验通过不代表所有分组都可用；最终以实机测试为准，无法静态核对的中间指针链偏移需要运行时内存验证。
- 参考案例中包含具体的 Title ID、Build ID 和地址/指令值；这些只是方法演示，不包含游戏数据或密钥。

## 来源

根据一次真实的 Switch 金手指版本适配工作流整理，覆盖 Atmosphère/Breeze 的 DMNT Cheat VM 与 AArch64 重定位经验。

## License

[MIT](LICENSE)
