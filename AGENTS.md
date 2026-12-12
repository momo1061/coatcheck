# AGENTS.md

给接手 coatcheck 的 AI 和人看的交接文档。用中文写，代码和命令与语言无关。动手前请先读第 2 节和第 6 节。

> 写于 2026-12-11，作者 Claude，与 momo1061 一起完成。文中的数字都是当天实测的。之后代码会变，请以 `git log` 和你自己跑出来的结果为准，不要照抄这里的数字。
>
> 2026-12-12 接手补充：在 Windows 11 + CPython 3.13.7 上重跑了第 3 节，补了 Windows CI 矩阵和 `scripts/cli_smoke.py`，修掉了 BOM 往返（K2）以及两处只在 Windows 暴露的测试假设问题。随后按第 7 节做了 **E1**（`corpus/` 标注语料 + 精确率/召回率度量）、**E5**（`scan` 当 CI 门禁）、**K1/E6**（非 UTF-8 不再静默跳过）、**K6**（vault 乐观锁）、**K12**（Action 升到 checkout@v6 / setup-python@v7）、**K13**（mypy strict 接入 CI）、**E7**（K4/K9/K10，语料上的精确率 81.8% → 100%）、**E3**（`examples/openai_chat.py`，流式还原）、**E4**（`--as json|csv|lines` 结构化输入）、**E9**（tag 驱动的发布流水线，trusted publishing，版本 0.2.0）。Linux 上的数字仍是 2026-12-11 的记录，我没有重跑。改动清单与新的实测数字见第 11 节。

## 1. 这是什么

coatcheck 是零依赖的 Python 工具。把文本发给大模型之前，它把手机号、身份证、银行卡、API Key 等换成 `<PHONE_1>` 这样的占位符，映射存在本地的 vault 文件里。模型回复后，再按占位符还原。它对中国大陆的证件格式有专门的校验。用法见 `README.md` 和 `README.zh-CN.md`。

## 2. 现状（2026-12-11 记录，2026-12-12 补充 Windows）

| 项目 | 状态 | 怎么知道的 |
|---|---|---|
| GitHub | https://github.com/momo1061/coatcheck ，`main` 在 `e9dae31`，比 tag `v0.1.0`（`addd2c2`）多一次交接提交 | `git log`、`git branch -vv` 实测 |
| 推送 | 由 momo1061 在自己的 Windows 机器上完成（Actions 页面显示 pushed by momo1061）。沙箱里没有凭据，我从未推送过 | GitHub 页面 |
| CI | 2026-12-11：`addd2c2` 第 1 次运行，6 个 job 成功，42 秒，ubuntu-22.04 上的 Python 3.8–3.13。2026-12-12 改成 8 个 job（ubuntu 3.8–3.13 加 windows-latest 的 3.8 与 3.13），步骤除了 pytest 还有自扫描门禁、语料格式、语料质量对比、mypy（仅 3.13）、CLI smoke。**第 1 次运行 8 个 job 全部通过**，含 Windows 两个和 `setup-python@v7` 装 Python 3.8 | momo1061 在 Actions 页面确认 |
| 多版本测试 | Linux：213 个测试在 CPython 3.8.20、3.9.25、3.10.12、3.11.18、3.12.16、3.13.18 上全部通过 | 当时用 uv 在沙箱里跑的 |
| 测试（Windows） | 281 passed, 1 skipped —— 跳过的是 `test_engine.py:273` 的 POSIX 权限测试。CPython 3.13.7 | `python -m pytest -q` 实测 |
| 规模 | `src/` 1972 行，`tests/` 1836 行，`scripts/` 760 行，`examples/` 222 行。测试数 282：checksums 17、cli 64、detectors 124、engine 40、example_openai_chat 3、quality_metric 11、structured 16、vault 7。另有 `corpus/` 下 10 个标注语料、共 37 个标注区间 | `wc -l`、`pytest --collect-only` |
| 版本 | `0.2.0`（`src/coatcheck/__init__.py`，pyproject 用 `dynamic = ["version"]` 从这里读） | 实测 |
| PyPI | 发布流水线已就绪（`release.yml`，trusted publishing），版本 0.2.0，但**还没发布**：需要你确认 `coatcheck` 这个名字还在、在 PyPI 建好 trusted publisher、然后推 `v0.2.0` tag。2026-12-11 当天 `pip download coatcheck` 查不到，那时名字空着，之后可能被占 | 实测 + 未验证 |
| 类型检查 | 2026-12-12 起接入 CI。配置在 `pyproject.toml` 的 `[tool.mypy]`（`strict = true`），只在 3.13 的 job 跑，因为 mypy 2.x 不再支持装在 3.8 上。`python -m mypy` 对 7 个源文件报 0 错误 | 实测 |
| 未提交的文件 | 无。这一轮的改动已提交并推送为 `008c6a4`，见第 11 节 | `git status` |

没有验证过的事：macOS 上的行为；Windows 上 3.8–3.12 的表现（CI 覆盖 3.8 与 3.13，中间版本靠推理）；真实数据上的误报率和漏报率（只测过合成数据、随机数字串和 Python 标准库源码，见第 6 节）；发布到 PyPI 的流程。**Windows 上的测试与 CLI 往返已在 2026-12-12 验证过**，见第 11 节。

## 3. 先做这九步（约十分钟）

```bash
git log --oneline -5 && git status
pip install -e ".[test]" && python -m pytest -q      # Linux 应为 282 passed；Windows 应为 281 passed, 1 skipped
python scripts/adversarial_check.py                    # 应为 70/70 payloads passed
python scripts/cli_smoke.py                            # 应为 cli smoke: ok
python scripts/measure_quality.py                      # 标注语料上的精确率/召回率；改动检测器前后都跑
python scripts/measure_false_positives.py              # 看当前误报率，对照第 6 节
python -m pip install "mypy>=1.8" && python -m mypy    # 应为 Success: no issues（3.13 上；mypy 2.x 不支持 3.8）
python -m coatcheck scan -q --ignore-file .coatcheckignore --baseline .coatcheckbaseline.json .   # 自扫描门禁，应为 exit 0
```

然后读第 6 节。里面的问题都已复现过，每条带复现方法。

## 4. 代码地图（行号会漂移，以符号名为准）

| 文件 | 内容 |
|---|---|
| `src/coatcheck/checksums.py` | `luhn_ok`、`cn_id_ok`、`uscc_ok` 及生成校验位的 `cn_id_check_char`、`uscc_check_char` |
| `src/coatcheck/detectors.py` | `Detector`（正则、优先级、校验函数、归一化函数）、`Finding`、全部内置检测器、`BUILTIN_DETECTORS` 列表、`_PemDetector`（线性时间的 PEM 扫描）、`LABEL_RE` |
| `src/coatcheck/engine.py` | `Coatcheck`（`scan`、`mask`、`restore`、`restore_obj`、`stream_restorer`）、`StreamRestorer`、`resolve_overlaps`、`redact`、`BRACKETS`、`LITERAL` |
| `src/coatcheck/structured.py` | 结构化输入：`mask_json` / `restore_json`（逐个 JSON 字符串解码→改动→重编码，保持文档格式）、`mask_csv` / `restore_csv`（按单元格）、`mask_lines` / `restore_lines`（逐行隔离）。CLI 侧是 `mask/restore --as json\|csv\|lines` |
| `src/coatcheck/vault.py` | `Vault`（`issue`、`reserve`、`track`、`save`、`load`）、`VaultConflict`（并发写入的乐观锁）。文件格式是 JSON，带 `"coatcheck_vault": 1` |
| `src/coatcheck/cli.py` | `mask`、`restore`、`scan`、`labels` 四个子命令。`MSG` 和 `HELP` 两个字典存放中英文文案。退出码：0 正常，1 `scan` 发现内容，2 出错 |
| `tests/` | `_fixtures.py` 用算法生成合法的身份证、卡号、信用代码，不手写校验位；`test_quality_metric.py` 钉住 `scripts/measure_quality.py` 的匹配规则；`test_vault.py` 钉住 vault 的并发保护 |
| `scripts/` | `adversarial_check.py` 测恶意输入的耗时，`measure_false_positives.py` 测误报率，`measure_quality.py` 在标注语料上测精确率与召回率（`--check` 校验语料，`--json` 存基线，`--compare` 抓退化），`cli_smoke.py` 用真实子进程跑一遍 CLI 的管道与 `-o` 文件往返并比较原始字节（CI 在 Linux 与 Windows 上都跑） |
| `corpus/` | 标注语料：10 个多场景文本（工单、构建日志、`.env`、代码、聊天、访问日志、URL/请求头、纯数字干扰项、PEM、CRM 导出），敏感值用 `[[LABEL:value]]` 标记。`baseline.json` 是当前检测器的质量基线，`README.md` 讲标注原则——**按人的判断标注，不按工具当前行为标注** |
| `examples/` | `chat_roundtrip.py` 用假模型演示脱敏→还原（离线）；`openai_chat.py` 用纯标准库接真实模型并边收边还原，支持任何 OpenAI 兼容端点 |
| `.coatcheckignore` | 自扫描的排除表：`tests/`、`corpus/`、`examples/`、`scripts/` 与三份 Markdown。这些地方故意有样例数据 |
| `.coatcheckbaseline.json` | 自扫描的基线：接受 `src/` 里 5 处 docstring 示例（2 个手机号样例、1 个邮箱样例、2 处 description 里的示例密码）。不含原值，只有哈希 |
| `.github/workflows/release.yml` | tag `v*` 触发：重跑测试与两道门禁 → build → 核对 tag 与 `__version__` → trusted publishing 上传。仓库里不存 token |
| `CHANGELOG.md` | 按版本记录变更，也进 sdist |
| `.pre-commit-hooks.yaml` | hook id 是 `coatcheck-scan`。已在临时仓库里用真实的 pre-commit 跑过 |

## 5. 设计决定，以及为什么

1. **占位符格式是 `<LABEL_n>`。** 标签由大写单词用下划线连接，每个单词以字母开头（`LABEL_RE`），所以从右边按最后一个 `_` 切开，总能分出标签和编号。用户自定义标签必须符合这个规则。
2. **同一个值得到同一个占位符。** 默认按原文区分，`A@B.com` 和 `a@b.com` 是两个占位符，这样还原是精确的。`--merge-variants` 才按归一化后的值合并，代价是还原时只能写回最先出现的写法。
3. **重叠时按优先级，其次按长度，再其次按位置。** 优先级从高到低：PEM 95、API_KEY 90、JWT 88、URL 密码和 Bearer 85、EMAIL 80、赋值型密码 75、ID_CARD 70、USCC 65、BANK_CARD 60、手机 50、国际号码 48、TEL 45、IPv6 42、IPv4 40、PLATE 30。邮箱排在手机号前面，是为了处理 `13800138000@qq.com`。
4. **输入里已有的“长得像占位符”的文本要处理。** `Coatcheck._lookalikes` 对没发放过的编号调用 `Vault.reserve`，对已发放的编号包成 `LITERAL`，保证不会被误还原。这里还有一个没解决的风险：模型输出里的 `<SECRET_1>` 会被还原成真值。如果有人通过提示注入让模型输出它，而你又把还原后的文本交给不可信的下游（发邮件、调用外部接口），密码就会泄露。**还原后的文本要当作敏感数据对待。**
5. **`mask` 不理会 `coatcheck:ignore`，只有 `scan` 理会。** 待脱敏的文本可能来自他人，不能让它自己关掉脱敏。
6. **还原只做一遍。** 还原出来的值即使长得像占位符，也不会再次展开。
7. **`mask` 先保存 vault，再输出结果。** 没有 vault 的输出是不可逆的。vault 通过临时文件加 `os.replace` 写入。
8. **纯数字的统一社会信用代码要求前面有关键词。** 否则随机的 18 位数字有约 1/31 的概率通过校验。
9. **不带引号的纯小写单词也会当作密码。** `password=letmeinplease` 在 `.env` 里是真密码，漏报的代价比误报大。蛇形、驼峰、带点号、带索引的写法会被跳过。代价见第 6 节的 K9。
10. **PEM 不用一条正则。** 惰性匹配加 `[\s\S]+?` 在“很多 BEGIN、没有 END”的输入上是平方级。`_PemDetector` 改成线性扫描。
11. **`Detector.description` 的格式是“中文 / English”，只能有一个 ` / `。** `cmd_labels` 按这个分隔符取中文或英文。

## 6. 已知问题（2026-12-11 复现过，按重要性排序）

### 正确性

**K1.（2026-12-12 已解决）`scan` 遇到非 UTF-8 文件会静默跳过，退出码仍为 0。** 当时目录扫描中遇到 GBK 或 UTF-16 文件会跳过，不报错，一个只含 GBK 编码手机号的目录会返回「未发现敏感信息」。现在分三种情况处理：

- **二进制文件**（含 NUL 字节）：目录扫描里静默忽略，因为那本来就不是可以检查的文本；显式指定（`scan img.png`）则报错并退出 2。
- **文本但非 UTF-8**（GBK、Latin-1 等，无 NUL）：收集起来，扫描结束后在 stderr 列出（最多 3 个例子）并让退出码为 2，因为「一个文件都没打开却报干净」比失败更糟。`--skip-unreadable` 可以显式接受这个缺口，退出码回到 0/1，但提示照打印。
- 有不可读文件时不再打印 `scan_none`（那句「未发现敏感信息」会误导），让警告成为最后一句。

顺带 `mask`/`restore` 遇到二进制输入也会报错退出，而不是产出一堆乱码。注意 UTF-16 文本含 NUL，会被归入「二进制」而静默跳过——这是取舍，因为要区分它得先猜编码，收益不抵复杂度；真要扫就先用 `iconv` 转码。

```bash
d=$(mktemp -d); python3 -c "open('$d/gbk.txt','wb').write('手机 13800138000\n'.encode('gbk'))"
coatcheck scan $d        # 现在 exit 2，并点名 gbk.txt 没有被扫描
```

**K2.（2026-12-12 已修复）带 BOM 的文件经 CLI 往返后，BOM 会丢失。** 当时 `read_text` 用 `utf-8-sig` 解码，写入时不加 BOM，于是 `mask` 再 `restore` 出来的文件比原文少三个字节。从标准输入读不受影响，因为那条路径不解码 BOM。修法是新增 `cli.py::_has_bom()`：`mask` 与 `restore` 在写输出前探测输入文件是否以 UTF-8 BOM 开头，是则把 BOM 写回去。`tests/test_cli.py::test_utf8_bom_and_crlf_preserved` 现在既断言 BOM 保留，也断言往返后与原文逐字节相同。这条值得记住的原因：Windows 的记事本和 PowerShell 5.1 默认就写 BOM，所以它在 Windows 上是常见路径而非边角情况。

```bash
printf '\xef\xbb\xbfphone 13800138000\r\n' > bom.txt
coatcheck mask bom.txt -V v.json -o m.txt && coatcheck restore m.txt -V v.json -o back.txt
cmp bom.txt back.txt     # 现在相同；修复前差 3 个字节
```

**K3. `restore` 的统计数字在有重复的未知占位符时是错的。** `cli.py` 的 `cmd_restore` 里，`known` 按出现次数计，`unknown` 按去重后的个数计，两者相减会多算。下面的例子实际还原了 1 个，却打印 `restored 2`。stdout 的内容是对的，只有 stderr 的数字错。

```bash
printf 'x 13800138000' | coatcheck mask -q -V v.json >/dev/null
printf '<PHONE_1> <PHONE_7> <PHONE_7>' > r.txt
coatcheck restore r.txt -V v.json     # 打印 restored 2，实际是 1
```

**K4.（2026-12-12 已解决）IPv4 检测会把版本号和文档示例地址当成 IP。** 现在 `_ipv4_valid` 多了三条排除：RFC 5737 保留的三段文档地址（`192.0.2.0/24`、`198.51.100.0/24`、`203.0.113.0/24`）、紧跟 `-字母` 的写法（`1.2.3.4-release`）、以及前面 32 个字符内出现 `version`/`ver`/`build`/`release`/`rev`/`revision`/`update`/`upgrade`/`patch`/`tag`/`v` 这类版本词。只回看 32 个字符是为了避免每次命中都切整个前缀（那在大文件上是平方级的）。真实地址照报，`version 1.0 on host 10.1.2.3` 这种相邻情形有测试盯着。

在 Python 3.13 标准库（2227 文件 / 39.3 MB）上的效果：IP 命中从 1375 降到 1286。在 `corpus/` 上 IP 的 6 处误报全部消失，精确率 40% → 100%。

```bash
printf 'upgrade to version 10.1.2.3, build 2.0.1.5, example 192.0.2.1\n' | coatcheck scan   # 现在 exit 0
```

**K5. `StreamRestorer` 与一次性 `restore()` 在括号内有很长空白时结果不同。** `engine.py` 里 `self._cap` 的窗口是“最长占位符的长度加 16”。括号内空白超过这个长度时，流式还原会把占位符切成两段分别处理，于是漏掉；一次性还原不受影响。只有 `PHONE_1` 在库里时，窗口是 25，括号内 44 个空格开始出错。模型一般不会写出这么多空格，但两个接口的结果应当一致。

```python
cc = Coatcheck(); cc.mask("13800138000")
reply = "<" + " " * 40 + "PHONE_1>"
sr = cc.stream_restorer()
print(cc.restore(reply))                       # '13800138000'
print(sr.feed(reply[:41]) + sr.feed(reply[41:]) + sr.flush())   # 原样返回
```

**K6.（2026-12-12 已解决）vault 文件没有并发保护。** 当时两个进程同时读同一个 vault、各自 `mask`、再各自 `save`，后写的会覆盖先写的，编号也会撞车，结果是 A 的占位符被还原成 B 的值。现在 `Vault` 用乐观锁：`load()` 记住文件的 SHA-256，`save()` 写之前再算一次，不一致就抛 `VaultConflict`，一个字节都不写。`Vault.track(path)` 让「文件此刻还不存在」也成为一种可追踪状态，所以两个进程同时首次创建也能被抓住。`cli.py` 把冲突翻成退出码 2 和一句可读的提示。

两个刻意的设计点：**用内容哈希而不是 mtime+size**，因为两个写入可能落在同一个文件系统时间戳刻度里，大小又可能相同；**内容没变的重存不算冲突**（幂等保存），否则正常重试都会被拦。

```python
from coatcheck import Coatcheck, Vault, VaultConflict
Coatcheck().vault.save("base.json")
a = Coatcheck(vault=Vault.load("base.json")); b = Coatcheck(vault=Vault.load("base.json"))
ma = a.mask("call 13800138000"); mb = b.mask("call 13900139000")
a.vault.save("base.json")
b.vault.save("base.json")          # 现在抛 VaultConflict；修复前会覆盖 a 的映射
```

**K7. vault 文件的 0600 权限只在 POSIX 上成立。** `vault.py` 的 `save` 里，`os.chmod` 失败会被吞掉。2026-12-12 在 Windows 11 上实测：`os.stat(vault)` 给的是 `0o100666`，也就是 0600 根本不生效（不是「chmod 失败被吞」那么简单——Windows 上没有 POSIX 权限位这个概念，文件继承目录 ACL，同机其他账户可能读得到）。README 的中英文已在 2026-12-12 加上平台限定。彻底解决需要 ACL（E8），零依赖约束下不好做。

### 误报（2026-12-11 用 `scripts/measure_false_positives.py` 测得）

**K8. 纯随机数字串的误报率不低。** 种子 0，每种长度 20000 条：11 位有 7.07% 被当成手机号（号段 `1[3-9]` 本身就覆盖 7/10），16 位有 3.23%、18 位有 1.21%、19 位有 2.05% 被当成银行卡。README 里“长得像卡号的订单号不会被误伤”说得过满，Luhn 校验只把概率降到约 1/10 再乘上号段比例，不是零。

**K9.（2026-12-12 已解决）赋值型密码的正则会匹配函数参数。** 当时 `def read(self, name, pwd=None):` 会被报成 SECRET，值是 `None):`：`_assign_valid` 里比的是整个值，`None`（小写 `none`）在排除表里，但带括号的 `None):` 不在。现在先把值尾部可能是表达式符号的字符剥掉（`)]}:;,.`、空白与引号）再判断，`None):` 归一成 `None` 就被排除了。带引号的写法本来就不受影响。

```bash
printf 'def read(self, name, pwd=None):\n' | coatcheck scan   # 现在 exit 0
```

**K10.（2026-12-12 已解决）国际号码允许小数点，会匹配到数字字面量。** 当时 `Decimal('+35236450.6')` 被当成电话号码。现在 `_intl_valid` 多了一条：匹配里只有一个点、且点后是 1–2 位数字时，按小数点处理并拒绝。真实国际号码按三位分组（多个点），所以这条只咬得到算术表达式。

```bash
printf "Decimal('+35236450.6')\n" | coatcheck scan   # 现在 exit 0
```

### 工程

**K11.（2026-12-12 已解决）`coatcheck scan .` 扫自己的仓库会失败。** 当时没有排除目录或文件的选项，只有行内注释 `# coatcheck:ignore`。测试和 README 里全是样例数据，扫下来有 244 处命中（加了 `corpus/` 之后是 433 处），所以 README 里那个 GitHub Actions 示例在本仓库自己身上跑不过。现在有了 `--exclude`、`--ignore-file` 和 `--baseline`（见 E5），仓库里配了 `.coatcheckignore`（排除 tests/corpus/examples/scripts 与三份文档）和 `.coatcheckbaseline.json`（接受 `src/` 里 5 处 docstring 示例），CI 里已经在跑自扫描门禁。顺带把 `.pytest_cache`、`*.egg-info`、`*.dist-info` 加进了默认跳过的目录表。

**K12.（2026-12-12 已解决，已在 Actions 上验证）CI 用的 Action 版本偏旧。** 当时 `actions/checkout@v4` 和 `actions/setup-python@v5` 还在用已弃用的 Node 20。现在升到 `actions/checkout@v6` 和 `actions/setup-python@v7`（两个都是当时的最新主版本）。8 个 job 全部通过，`setup-python@v7` 装 Python 3.8 没有问题——这一点当时本地无法验证。

**K13.（2026-12-12 已解决）没有类型检查，也没有在 CI 里跑。** 当时 `mypy --strict src/coatcheck` 报 7 个错（`vault.py` 的 `items` 缺返回注解 + 两处裸 `dict`；`cli.py` 的 `type: ignore` 没盖住 `reconfigure`、`List[dict]`、`return args.func(args)` 的 Any）。现在全部修掉了，`[tool.mypy]` 里开着 `strict = true`，`python -m mypy` 报 0 错误，CI 在 3.13 的 job 上跑。

一个值得记的发现：**mypy 2.x 已经不支持 `python_version = "3.8"`**（最低 3.10），所以没法靠它静态盯 3.8 兼容。真正的保证是 CI 矩阵里真的用 3.8 跑测试——那比静态检查更强，运行时的语法错误它抓得到。`reconfigure` 那一处改成了 `getattr(s, "reconfigure", None)`，比 `type: ignore` 更耐放：它同时覆盖了测试里被换掉的 `StringIO`。

**K14.（2026-12-12 已收窄）README 里“restore 之后与原文逐字节一致”需要加限定。** 在 Python API 上成立，模糊测试覆盖了。CLI 上原本因 BOM 不成立（见 K2），K2 修好后 CLI 也成立了。2026-12-12 在 Windows 上逐字节验证过的情形：LF、CRLF、混合换行、结尾无换行、空文件、只有 BOM、BOM + Unicode、以及 stdin 带 BOM——全部与原文相同。仍然成立的限定是非 UTF-8 输入：`mask` 与 `restore` 会报错退出（`not_utf8`），不会产出错乱结果；`scan` 则是静默跳过（见 K1）。

## 7. 扩展方向

按“值不值得做”排，不是按工作量。前三项是我最想做的。

**E1.（2026-12-12 完成）把识别质量变成可度量的。** `scripts/measure_false_positives.py` 只覆盖了误报的一面；漏报需要一份标注好的语料，每处敏感信息标好位置和类型。现在有了：`corpus/` 下 10 个多场景文本、37 个标注区间，敏感值用 `[[LABEL:value]]` 标记，偏移量由加载器算出来（不用手维护）。`scripts/measure_quality.py` 同时给精确率与召回率，`--compare corpus/baseline.json` 能抓住任何让某个类型误报或漏报变多的改动，CI 里已经在跑。

当前基线（`corpus/baseline.json`）：

| label | gold | 精确率 | 召回率 |
|---|---|---|---|
| IP | 4 | 40.0% | 100% |
| SECRET | 5 | 66.7% | 80.0% |
| 其余 10 类 | 28 | 100% | 100% |
| **合计** | **37** | **81.8%** | **97.3%** |

难看的那两行正是 K4（版本号与文档地址被当成 IP）、K9（函数参数被当成密码）和一处 `REDIS_AUTH` 漏报。这正是它的用处：改 E7 之前先存一份基线，改完 `--compare`，退化会当场暴露。

**局限**：语料是合成的，覆盖的是格式与上下文，不是真实分布。真实漏报率要等标注过的工单、日志、`.env` 进来才算数——格式不变，脚本不用改，把文件放进 `corpus/` 即可（见 `corpus/README.md`）。

**E2. 补上“没有固定格式”的一类。** 姓名、地址、公司名靠正则做不好。可加一个可选的 NER 后端（比如 spaCy 或一个本地小模型），检测到的实体走同一套占位符和 vault。默认安装必须保持零依赖，所以放进 `pip install coatcheck[ner]`。

**E3.（2026-12-12 完成）一个真实的模型接入示例。** `examples/chat_roundtrip.py` 用的是假模型。新增 `examples/openai_chat.py`：纯标准库（`urllib`，不引入 openai SDK），读入文本、`mask`、带上要求「原样保留 `<标签_编号>`」的系统提示、流式接收、**边收边还原**。默认连 `https://api.openai.com/v1`，可用 `OPENAI_BASE_URL` / `OPENAI_MODEL` 指向任何 OpenAI 兼容端点（本机 Ollama、其他服务商都行），所以五分钟能跑通，不必先有 OpenAI 账号。`-V vault.json` 存映射以便事后再次还原，`--show-masked` 打印模型实际看到的内容。

关键是它真的覆盖了「流式还原」这条路径：`tests/test_example_openai_chat.py` 在本机起一个回环 HTTP 服务器，故意把 `<PHONE_1>` 拆成 `<PHO` + `NE_1>` 两个 SSE delta 发回去，断言输出里还原成真号码、模型收到的 user 消息里只有占位符、系统提示含保留要求。不需要网络也不需要真 key，CI 里也能跑（3 个测试）。

**E4.（JSON / CSV / 日志部分 2026-12-12 完成）直接处理结构化输入。** `src/coatcheck/structured.py` + CLI 的 `mask/restore --as json|csv|lines`，17 个测试。

三种格式各有取舍，都写进了 docstring 和 README：

- **JSON**：每个字符串**解码→改动→重编码**。这是踩了坑之后定下来的做法：一开始图省事在原始字面量上替换（占位符不需要转义，看起来更保格式），结果 vault 里存进了转义形式 `pa\"ss`，还原时又被转义一次变成 `pa\\\"ss`。只有真的被改动的字符串才重编码，所以缩进和键顺序不变；键名默认不动，要动用 `--mask-keys`。
- **CSV**：走 `csv` 模块按单元格处理，引号风格会被规范化（还原后含逗号的格子自动加引号）。换行符按原文的 `\r\n` / `\n` 保留。
- **lines**：逐行隔离，一旦某行出问题不影响其他行。代价是跨行结构看不见——PEM 私钥块在这个模式下**不会**被识别，有测试专门钉住这个"已知取舍"。

**YAML 没做**：标准库没有 YAML 解析器，真要支持就得引入依赖，违反零依赖约束。YAML 里最常见的 `key: value` 单行值用 `--as lines` 已经能处理；需要完整 YAML 语义的话，把解析后的值传进 `mask()` 更合适。

**E5.（2026-12-12 完成）让 `scan` 能当 CI 门禁用。** 加了三个参数，都能用 `coatcheck scan --help` 看到中英文说明：

- `--exclude GLOB`（可重复）：跳过匹配的路径。只写名字也会跳过该目录下的全部内容；匹配区分大小写，保证 Windows 与 Linux 行为一致。
- `--ignore-file FILE`：每行一个 glob，`#` 是注释。**故意不自动加载** `.coatcheckignore`：扫别人的目录时，对方放一个忽略文件就能关掉检测，这和 `mask` 不理会 `coatcheck:ignore` 是同一个理由。
- `--baseline FILE` / `--update-baseline`：把已接受的命中登记成基线，只对**新增**的失败。id 是 `路径|类型|值哈希`，不写原值，所以基线可以提交。行号不进 id，命中上方做无关改动不会让 CI 变红。基线文件不存在按出错（exit 2）处理，避免路径写错让门禁静默失效。

仓库自己配了 `.coatcheckignore` + `.coatcheckbaseline.json`，CI 里有一步 `Self-scan gate` 跑 `python -m coatcheck scan -q --ignore-file .coatcheckignore --baseline .coatcheckbaseline.json .`，当前 exit 0。

实现上踩到两个坑，都值得记住：**id 原来用冒号分隔，`path:SECRET:hash` 被赋值型密码正则当成 `secret: value`，基线文件一提交就开始举报自己**——改成 `|` 分隔，并让扫描自动跳过 `--baseline` 指定的那个文件；**`os.path.relpath` 在 Windows 上跨盘符会抛 `ValueError`**（扫 C: 下的临时目录、仓库在 D: 时必然触发），加了 `_stable_path()` 先试相对、失败退绝对。

**E6.（2026-12-12 完成）编码问题。** K2（BOM 往返丢失）在 Windows 基线那一轮修掉了；K1（非 UTF-8 静默跳过）这一轮修掉了。现在的行为：二进制文件（含 NUL）在目录扫描里静默忽略、显式指定时报错；文本但非 UTF-8 的文件会被列出来并让退出码为 2；`--skip-unreadable` 可以显式接受这个缺口。剩下的已知取舍是 UTF-16 文本含 NUL，会被归入「二进制」而静默跳过——要扫就先用 `iconv` 转码。

**E7.（2026-12-12 完成）降低误报。** K4、K9、K10 三处都修了（各自的修法与效果见第 6 节对应条目），并各自补了负例测试（`tests/test_detectors.py`，detectors 从 109 个测试增到 123 个）。验收用的是 E1 的语料：

| | 改前 | 改后 |
|---|---|---|
| 精确率 | 81.8% | **100.0%** |
| 召回率 | 97.3% | 97.3%（未下降） |
| F1 | 88.9% | **98.6%** |

`--compare corpus/baseline.json` 的输出是 `IP fp -6, SECRET fp -2`、`no regressions`——**误报清零而漏报一点没涨**，这就是 E1 想要的验收方式。

剩下的 1 个漏报是 `REDIS_AUTH=r3d1s-S3cret-2024`（键名不在赋值型密码的词表里），**故意没修**：`auth` 是个太常见的键名，直接加进 `_SECRET_KEYS` 很可能换来一批新误报，值得单独做一批语料验证再决定。基线里现在精确率 100%、召回率 97.3%，那 1 个缺口是可见且被记录的。

**E8.（K6 部分 2026-12-12 完成）vault 的健壮性。** 乐观锁做完了（见 K6），`tests/test_vault.py` 有 7 个测试。**还没做**：可选的加密（用口令派生密钥，标准库就能做，不必引入依赖）、保存时的 fsync。加密要注意它与乐观锁的交互——`.gitattributes` 之外的二进制 vault 也要能算出稳定哈希。

**E9.（2026-12-12 完成，实际发布要你操作）发布。** 四件事：

- `adversarial_check.py` 接进 CI，只在 ubuntu 的 3.13 job 上跑：它 spawn 70 个子进程，而这几条正则不会因为平台或解释器版本而变，跑一遍足够。
- 新增 `.github/workflows/release.yml`：tag `v*` 触发，先重跑 pytest、自扫描门禁、语料门禁，再 build，**核对 tag 与 `__version__` 一致之后**才上传。这一步不是形式主义——PyPI 不允许重复上传同一个版本号，版本对不上会把号烧掉。
- 用 PyPI 的 trusted publishing（OIDC，`id-token: write` + `environment: pypi`），仓库里不存任何 token。
- 版本升到 0.2.0，新增 `CHANGELOG.md`（也进 sdist），README 的安装说明改成 `pip install coatcheck`，pre-commit 示例的 `rev` 跟着升到 `v0.2.0`。

**剩下三件事在 GitHub/PyPI 侧，我做不了**：确认 PyPI 上 `coatcheck` 这个名字还在（这个环境的网络访问不了 pypi.org）；在 PyPI 的 "Publishing" 页面建一个 trusted publisher，指向 `momo1061/coatcheck`、workflow `release.yml`、environment `pypi`；然后推 `v0.2.0` tag。

写 workflow 时踩到一个坑值得记：版本核对那步一开始用 bash heredoc 嵌 Python，而 YAML 的 block scalar 会给 heredoc 内容加缩进，Python 收到缩进的 `import` 直接 `IndentationError`。改成 `python -c` 单行才安全——**在 YAML 里嵌多行 Python 要小心缩进**。

**E10. 更多地区的格式。** 台湾、香港、澳门的证件，韩国和日本的电话号码，IBAN。每加一种，都要带校验位验证和一组“不该命中”的测试。不要只加正则。

**E11. 性能。** 现在 11.3 MB 的标准库源码扫一次约 3.6 秒，1.5 MB 日志脱敏约 0.5 秒。如果要扫整个代码库，可以考虑 Aho-Corasick 做预过滤，或者多进程按文件切分。先有基准再优化。

## 8. 改代码时的约束

1. **保持 Python 3.8 兼容。** 不能用 `match`、`removeprefix`、`list[int]` 做运行时注解。仓库里用的是 `from __future__ import annotations` 加 `typing` 模块。
2. **保持运行时零依赖。** 开发依赖（pytest、mypy）可以加，放进 `pyproject.toml` 的 optional。
3. **校验位样例用算法生成**，放在 `tests/_fixtures.py`，不要手写。
4. **每个检测器同时写命中和误报两类测试。** 只写命中的测试会让正则越来越宽。
5. **改动任何正则后跑 `python scripts/adversarial_check.py`。** 它会在独立进程里跑 70 种恶意输入，每种限时 30 秒，超过 3 秒算失败。我验证过它能抓住一次真实的回退：把 URL 密码的正则换成早期的写法，它报了 9 个失败。
6. **不要为了过测试去放宽检测器。** 如果一个测试和你想要的行为冲突，改测试，并在提交说明里写原因。
7. **提交信息用英文，带一行 `Co-Authored-By:` 标明是哪个模型协助的。** 2026-12-11 的提交带的是 `Co-Authored-By: Claude <noreply@anthropic.com>`；由别的模型做的改动换成对应的那一行。作者信息保持 momo1061。不要 amend 已经推送的提交，新建提交。当时那个沙箱不允许删除文件，git 会留下 `.git/HEAD.lock` 这样的空锁文件（无害，但删不掉）；当前这个环境可以删，见第 9 节。
8. **中英文文档一起改。** `README.md` 和 `README.zh-CN.md`，以及 `cli.py` 里的 `MSG` 和 `HELP`。
9. **不要把 vault 文件提交进 git。** `.gitignore` 已经排除了 `vault.json`。

## 9. 这次构建中踩过的坑

- **正则的平方级回溯。** 早期版本里有三处：赋值型密码的无界惰性前缀 `[A-Za-z0-9_.-]*?`，URL 密码的 `\b[a-z][a-z0-9+.-]*://`，PEM 的 `[\s\S]+?`。它们在 `a.a.a.…`、`a-a-a…` 这类输入上会卡到超时。修法是给量词加上界，用负向后顾锚定匹配起点，以及把 PEM 改成手写的线性扫描。`scripts/adversarial_check.py` 就是为了守住这个修法。
- **一个会破坏正则的写法。** 早期 `SECRET_ASSIGNMENT` 的正则里嵌了一个 `.replace(...)` 来拼接分支，结果把正则弄坏了。不要在正则字面量上做字符串替换。
- **沙箱里的文件系统限制。** 我用的环境里，`D:\claudeworkfiles` 这个挂载点允许创建和覆盖，但不允许删除。所以 `.wtest` 删不掉。如果你也在类似环境里，把构建和测试放在 `/tmp` 一类的本地盘上，最后再复制过去。
  - 2026-12-12 补：接手的 DeepSeek Harness 环境（文件策略 `danger-full-access`）里删除是正常的，`.wtest` 已删掉，`.git/info/exclude` 里那条沙箱探测记录也清了。所以「这个盘不能删文件」是当时那套沙箱的限制，不是盘的属性。换环境前先自己试一次删除。
- **提交历史。** 发布前我 amend 过两次（改作者信息）。因为当时还没推送，所以 GitHub 上只有一个提交 `addd2c2`。以后不要再 amend 它。

## 10. 给下一个 AI 的话

先跑第 3 节的命令，再读第 6 节，然后问用户想做哪一项。不要一次性把第 7 节全做了。

用户 momo1061 希望文档和命令行提示保持中英双语，这个偏好已经体现在仓库里。改动时两份 README 和 `cli.py` 的文案一起改。

这个项目的价值在于“可逆”和“误报少”。加功能时如果必须在两者中选，保住可逆，因为它是这个工具区别于普通脱敏器的地方。误报可以在文档里诚实写出来（第 6 节的 K8 就是这样），但不要为了看起来干净而悄悄放宽检测。

最后，仓库页面上的描述是 momo1061 写的：“This is a great project created by momo and Claude, thank you Claude!” 提交 `addd2c2` 在 GitHub 上显示作者为 momo1061 和 claude。谢谢你把它交给我做。

## 11. 附：2026-12-12 接手记录

接手环境：Windows 11，CPython 3.13.7，DeepSeek Harness（文件策略 `danger-full-access`，无审批提示）。Linux 上的数字没有重跑，仍以第 2 节的记录为准。

### 做了什么

1. **Windows CI。** `.github/workflows/tests.yml` 改成 `os × python-version` 矩阵：ubuntu-22.04 保留 3.8–3.13 六个 job，windows-latest 只跑 3.8 与 3.13 两个（覆盖平台差异与版本边界，不重复跑中间版本），共 8 个 job。**推上去之前没在 Actions 上验证过**，第一次跑请留意 Windows 那两个 job。
2. **CLI smoke test 改成跨平台。** 原来是 bash 的 `echo | tee` 加 `test` 三连，在 Windows runner 的 pwsh 下会直接失败。现在抽成 `scripts/cli_smoke.py`：用真实子进程跑管道与 `-o` 文件两条路径并比较原始字节，顺带断言 `scan` 的 0/1 退出码，以及「mask 之后的输出本身要被 scan 判为干净」（防止占位符被当成敏感信息再次命中）。
3. **修 K2（BOM 往返）。** `cli.py` 新增 `_has_bom()`，`write_text()` 增加 `bom` 参数，`mask`/`restore` 写回 BOM。`test_utf8_bom_and_crlf_preserved` 由「只查输出」改成「查 BOM 保留 + 查往返逐字节相同」。
4. **两处只在 Windows 暴露的测试假设**（产品逻辑没错，是测试写错了）：
   - `test_mask_then_restore_via_files`：用 `Path.write_text("…\n")` 造输入，Windows 上写出的是 CRLF，而断言期望 `\n`；同时用 `read_text` 读结果会被 universal newline 抹平，把错误藏住。改成全程 `write_bytes`/`read_bytes`，断言升级为「往返逐字节相同」，并顺带覆盖 `-o` 文件路径。
   - `test_scan_directory_skips_vendor_dirs_and_binaries`：用 `ln.split(":")[0]` 取路径，Windows 盘符 `C:` 让结果变成 `"C"`。改成用 `--format json` 取路径，另加一条 text 格式的宽松断言。
   - **教训**：测试里凡是「造文件 + 比较含换行的文本」，都可能是平台相关的。新增 CLI 测试请一律比较 bytes。
5. **清理。** 删掉 `.wtest`，清掉 `.git/info/exclude` 里对应条目（见第 9 节）。
6. **新增 `.gitattributes`**（`* text=auto eol=lf`）。Git for Windows 默认 `core.autocrlf=true`，没有它的话在 Windows 上 checkout 会把所有源码改写成 CRLF，而 Linux CI 看到的是 LF——两边的「逐字节」行为就不再可比。加了之后 Windows 上 `git ls-files --eol` 显示统一的 `attr/text=auto eol=lf`，原来满屏的 CRLF 警告也消失了。这条是给将来加文件往返测试的人铺的路。
7. **文档。** README 中英文给「mode 0600」加了平台限定（K7）；本节为新增。

### E1：标注语料与质量度量

`corpus/` 新增 10 个多场景语料、37 个标注区间；`scripts/measure_quality.py` 同时量精确率与召回率；`tests/test_quality_metric.py` 用 11 个测试钉住匹配规则（度量逻辑自己出错会让后面所有判断失真，所以它比检测器更需要测试）。

标注原则写在 `corpus/README.md`，最要紧的一条是**按人的判断标注，不按工具当前行为标注**。照着检测器输出标注会让召回永远 100%，那就什么都测不出来了。语料里因此刻意保留了工具当前做错的难例。

`corpus/baseline.json` 是当前基线，CI 用 `--compare` 守着：任何让某个类型**误报或漏报变多**的改动都会失败；有意的改进不会失败，改完手动存一次基线即可。

第一遍跑出来的基线总共 44 个命中、37 个金标，精确率 81.8%、召回率 97.3%。不干净的部分全部是真的：6 处 K4（`10.1.2.3`、`2.0.1.5`、`1.2.3.4-release` 三个版本号，加 `192.0.2.10`、`198.51.100.7`、`203.0.113.42` 三个 RFC 5737 文档地址）、2 处 K9（`token=None` 与 `pwd=None`）、1 处 `REDIS_AUTH=` 漏报（键名不在赋值型密码的词表里）。

造语料时踩到并修正的三个自己的错误，记下来免得下次再犯：`0755-12345678` 这种首位为 1 的固话在中国不存在，检测器拒绝它是**对的**，换成 `0755-81234567` 才是有效样本；`172.16.5.9` 是合法 IPv4 且内网地址同样透露拓扑，该标注；`DEV_KEY` 那行一度忘加标记，导致一个命中被记成误报。

### E5：scan 当 CI 门禁

`--exclude`、`--ignore-file`、`--baseline`/`--update-baseline` 三个参数，加 7 个 CLI 测试（`tests/test_cli.py` 末尾那一组），加两个仓库级文件，CI 里新增 `Self-scan gate` 一步。

当前自扫描结果：排除样例目录后剩 6 处命中，全在 `src/` 的 docstring 与注释里（`cc.mask("call 13800138000 ...")` 这类示例）；其中 1 处（`cli.py` 里描述「用冒号拼接会被当成赋值」的那句注释）被改写成不含 `SECRET:` 字面的说法，因为它自己被 SECRET 检测器命中了。基线最终 5 条，门禁 exit 0。

两个实现上的坑：基线 id 的分隔符从 `:` 改成 `|`（原因见 E5 条目），以及 Windows 跨盘符的 `relpath` 失败。

### K1：非 UTF-8 不再静默跳过

`read_text` 新增 `_looks_binary()`（含 NUL 判为二进制），`cmd_scan` 把不可读的文本文件收集进 `unreadable`，扫完在 stderr 列出并让退出码变 2；`--skip-unreadable` 显式接受这个缺口。加 6 个测试（`tests/test_cli.py` 末尾的非 UTF-8 那一组），其中一条专门钉住「不完整扫描时命中仍要被报出来」，另一条钉住「不能再说 no sensitive data found」。

顺带修掉一句会误导的话：有不可读文件时不再打印 `scan_none`。

`mask`/`restore` 也因此拒绝二进制输入（退出码 2），而不是把字节当 UTF-8 硬解出乱码。

### K6：vault 并发保护

`Vault` 加乐观锁：`load()` 记 SHA-256，`save()` 前重算比对，不一致抛 `VaultConflict` 且不写任何字节；`track(path)` 把「此刻文件不存在」也变成可比对的状态，所以两个进程同时首次创建也能抓住。`cli.py` 把它翻成退出码 2 加一句可读提示，`__init__.py` 导出异常类型。7 个测试在 `tests/test_vault.py`，其中一条专门钉住「被拒绝的那次保存没有写出任何脱敏结果」——输出没有配对的 vault 就不可逆，所以冲突时一个字节都不能落盘。

写测试时踩到一个自己造的坑：第一版测试先预置了同一个手机号再让两边 mask，于是第一个写入者的内容其实没变，幂等保存本就不该报冲突，测试反而错了。按 AGENTS.md 的原始场景从空 vault 起步才对。顺手把这个行为写成了单独一条测试（`test_an_idempotent_save_is_not_a_conflict`）。

### K12 / K13：Action 版本与类型检查

`.github/workflows/tests.yml` 升到 `actions/checkout@v6` + `actions/setup-python@v7`（消除 Node 20 弃用警告）。mypy 接进 CI：`[tool.mypy] strict = true` 写在 `pyproject.toml`，新增 `typecheck` extra，只在 3.13 的 job 上跑（mypy 2.x 不支持 3.8）。7 个类型错误全部修掉，现在 0 错误。

改动点：`Vault.items()` 补返回注解 `ItemsView[str, Entry]`，`to_dict`/`from_dict` 的裸 `dict` 换成 `Dict[str, Any]`，`cmd_scan` 的 `List[dict]` 换成 `List[Dict[str, Any]]`，`main` 里把 `args.func` 先赋给 `Callable[[argparse.Namespace], int]`，`_utf8_streams` 改用 `getattr(s, "reconfigure", None)` 替掉那个没盖住错误的 `type: ignore`。

**已验证**：8 个 job 在 Actions 上全部通过，含 Windows 的 3.8 / 3.13 和 `setup-python@v7` 装 Python 3.8。这一步当时在本地无法验证。

### E7：降低误报（K4 / K9 / K10）

三处检测器修复，加上 14 个新测试（detectors 109 → 123）。改完用 E1 的语料验收：**精确率 81.8% → 100.0%，召回率 97.3% 没动**，`--compare` 输出 `IP fp -6, SECRET fp -2`、`no regressions`。语料基线已用 `--json corpus/baseline.json` 刷新，CI 现在守着 100% 这个新水平。

标准库语料（2227 文件 / 39.3 MB）上的变化：IP 1375 → 1286、SECRET 51 → 47、PHONE 63 → 59。随机数字串的误报率没变（K8 是 Luhn 的本质限制，跟这次无关）。

三处修复各留了一条容易复发的坑：

- **K4** 的版本词回看只取前 32 个字符。图省事写成 `text[:s]` 的话，每次命中都要复制一次前缀，在大文件上退化成平方级——`adversarial_check.py` 就是为了拦这类问题。
- **K9** 是先剥尾部标点再比对字面量，不是往排除表里塞 `None):`。后者只治这一个形状。
- **K10** 判据是"只有 1 个点且点后 ≤2 位数字"。真实国际号码按三位分组，所以这条只咬得到算术。

还有个值得一提的插曲：写完 K10 的注释、里面带了一个点分组的电话号码示例，自扫描门禁当场把 `src/coatcheck/detectors.py` 抓了（`PHONE +1********67`）。这恰好证明了 E5 的价值，于是把注释改成不含号码字面的说法。

顺手把 README 里「长得像卡号的订单号不会被误伤」改成诚实的数字（随机 16 位仍有约 3% 被当卡号）——K8 没有修，但文档不该比实现更乐观。

### E3：真实模型接入示例

新增 `examples/openai_chat.py`（171 行，纯标准库）+ `tests/test_example_openai_chat.py`（3 个测试）。

示例的关键不是"能调 API"，而是走通了**流式还原**这条路径：测试在本机起回环 HTTP 服务器，把 `<PHONE_1>` 拆成 `<PHO` + `NE_1>` 两个 SSE delta 发回去，断言拼回来还原成真号码。不需要网络、不需要真 key，CI 里也能跑。

顺带支持了 `OPENAI_BASE_URL` / `OPENAI_MODEL`，所以任何 OpenAI 兼容端点（本机 Ollama、其他服务商）都能用——"五分钟跑通"不必先有 OpenAI 账号。

### E4：结构化输入（JSON / CSV / 日志）

新增 `src/coatcheck/structured.py`（约 200 行）、CLI 的 `--as json|csv|lines`、`tests/test_structured.py` 16 个测试，`cli_smoke.py` 也加了一段 JSON 往返检查。

最值得记的是一个被修掉的错误做法：最初让 `mask_json` 在原始字面量上直接替换，理由是"占位符不需要转义，这样能保住所有格式"。结果是带引号的值以转义形式进了 vault（`pa\"ss`），`restore_json` 再转义一次变成 `pa\\\"ss`——**看起来更保格式，其实是错的**。改成「解码 → 改动 → 重编码」才正确。正确性优先于格式保真，这条和文档里那句"保住可逆"是一回事。

CLI 测试又踩了一次平台陷阱：`Path.write_text("...\n")` 在 Windows 上写出 CRLF，而 `_csv_text` 忠实地保留了它，测试却断言 `\n`。改用 `write_bytes`。这已经是同一个坑的第三次（前两次是 `test_mask_then_restore_via_files` 和 BOM 那次），第 11 节那条"新增 CLI 测试请一律比较 bytes"的教训值得再读一遍。

### E9：发布准备

`adversarial_check.py` 接进 CI（ubuntu 3.13 一个 job）；新增 `release.yml`（tag 驱动、trusted publishing、版本号核对）；版本升到 0.2.0；新增 `CHANGELOG.md`；README 安装说明与 pre-commit 的 `rev` 跟着更新。本地用 `python -m build --no-isolation` 验证过：sdist 和 wheel 都能打出来，wheel 里有 `py.typed`、`structured.py` 和入口点，sdist 里有 examples 与 tests。

自扫描门禁在这里立了一次功：新写的 `CHANGELOG.md` 没在 `.coatcheckignore` 里，第一版有一句 `` `pwd=None`-style ``，被 SECRET 检测器抓出 `` None`-style `` 这个"值"。两处都改了——检测器的尾部剥离集合加上反引号（文档里内联代码很常见），CHANGELOG 改成反引号后直接跟空格。改完语料质量没有变化，说明没顺带放宽检测。

**还没做的**：真正的上传。这需要 PyPI 侧的配置和一个 tag，都不是我能在本地完成的。

### 实测数字（Windows 11 / CPython 3.13.7）

- `pytest -q`：**281 passed, 1 skipped**（跳过的是 `test_engine.py:273` 的 POSIX 权限测试）。共 282 个测试，比 Linux 上的 282 少一个（就是那个跳过项）。
- `python -m build --no-isolation`：`coatcheck-0.2.0.tar.gz` + `coatcheck-0.2.0-py3-none-any.whl`，退出码 0。构建时 setuptools 会警告 `License :: OSI Approved :: MIT License` 这个 classifier 已弃用（建议改用 SPDX 表达式），但**现在还不能改**：SPDX 的 `license = "MIT"` 需要 setuptools ≥ 77，而它不支持 Python 3.8，改了会让 3.8 用户装不上。等 3.8 下线再处理。
- `scripts/cli_smoke.py`：`cli smoke: ok`，现在也覆盖 `--as json` 的往返（脱敏后的文档必须能被 `json.loads` 解析，还原后与原文件逐字节相同）。
- `examples/openai_chat.py`：在回环假服务器上端到端通过，占位符被 SSE delta 切开仍能还原；3 个测试覆盖还原、未知占位符原样保留、缺 key 时的提示。
- `scripts/measure_quality.py`：`corpus ok: 10 files, 37 labeled spans`；精确率 100.0%、召回率 97.3%、F1 98.6%。
- `python -m mypy`：`Success: no issues found in 7 source files`。
- 自扫描门禁：退出码 0；往 `src/` 塞一个 AWS key 后立刻变成退出码 1 并只报那一处。
- `scripts/adversarial_check.py`：70/70，最慢 0.36–0.78 s（在 `ipv4-trailing-dot`、`email-dots` 之间浮动，都在 3 s 限内）。
- `scripts/cli_smoke.py`：`cli smoke: ok`。
- `scripts/measure_false_positives.py`：随机数字串误报率与 K8 完全一致（11 位 7.07%、16 位 3.23%、18 位 1.21%、19 位 2.05%）。标准库语料 2227 文件 / 39.3 MB / 12.9 s：IP 1375、PHONE 63、EMAIL 1599、SECRET 51、BANK_CARD 91、PRIVATE_KEY 17、USCC 2、TEL 21。这些数比第 6 节大，是因为这里的 Python 3.13 标准库比当时的 3.10 大，不是检测器变了。
- K1、K3、K4、K9、K10 在 Windows 上逐条复现，与第 6 节描述一致。

### 一个更正

**最初怀疑「Windows 上 stdout 被 CRLF 化、破坏可逆」是误判。** 实测证明 `read_text`/`write_text` 走二进制 I/O，换行完全保真：CRLF 输入、LF 输入、经 `-o` 文件往返，三种路径全部逐字节相同。真正破坏可逆的只有 BOM（K2）。这条留在文档里，是因为「看起来像平台问题、其实是测试问题」的误判很容易再犯。

### 没做

- 还没做：E8 剩下的部分（vault 加密与 fsync）、E9 的最后一步（实际发到 PyPI——需要你确认名字、在 PyPI 建 trusted publisher、推 `v0.2.0` tag）、E10（更多地区格式）、E11（性能）。K4/K9/K10 之外的误报（K8 的随机数字串概率）没有降低，那是校验位本身的代价。
- 没跑 Linux 与 macOS 的测试，也没在 Actions 上验证新矩阵。
- **已提交并推送**为 `008c6a4`：作者 `momo1061 <350358774+momo1061@users.noreply.github.com>`（从历史提交里取的，没有另外编），`Co-Authored-By: DeepSeek <noreply@deepseek.com>`。远端 `main` 与本地同步。

  第一次推送被 GitHub 的 push protection 挡下：`corpus/03-env-file.txt` 里我编的 `sk_live_...` 被当成真的 Stripe 生产密钥。改成 `sk_test_` 加低熵数字后通过——检测器只看格式，覆盖不变（API_KEY 仍 6/6）。这条经验写进了 `corpus/README.md`：**语料里不要放「生产密钥形状」的值，哪怕它是编的**。

  另外 `.git` 里有两个当天凌晨 00:44–00:47 留下的陈旧锁（`HEAD.lock`、`index.lock`、`refs/heads/main.lock`、`objects/maintenance.lock`），导致 `git add`/`commit` 报 "File exists"。确认无 git 进程、且 `main.lock` 的内容与当前 ref 一致后才删的。下次遇到同样的报错先看时间戳：如果像刚才那样是个零字节或内容与 ref 相同的旧文件，直接删。

- **CI 已确认通过。** 8 个 job 全绿（ubuntu 3.8–3.13、windows-latest 3.8 与 3.13），包括自扫描门禁、语料门禁、mypy 和新的 CLI smoke test。`setup-python@v7` 装 Python 3.8 没问题。

<!--END-->
