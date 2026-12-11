# AGENTS.md

给接手 coatcheck 的 AI 和人看的交接文档。用中文写，代码和命令与语言无关。动手前请先读第 2 节和第 6 节。

> 写于 2026-12-11，作者 Claude，与 momo1061 一起完成。文中的数字都是当天实测的。之后代码会变，请以 `git log` 和你自己跑出来的结果为准，不要照抄这里的数字。

## 1. 这是什么

coatcheck 是零依赖的 Python 工具。把文本发给大模型之前，它把手机号、身份证、银行卡、API Key 等换成 `<PHONE_1>` 这样的占位符，映射存在本地的 vault 文件里。模型回复后，再按占位符还原。它对中国大陆的证件格式有专门的校验。用法见 `README.md` 和 `README.zh-CN.md`。

## 2. 现状（2026-12-11）

| 项目 | 状态 | 怎么知道的 |
|---|---|---|
| GitHub | https://github.com/momo1061/coatcheck ，`main` 在 `addd2c2`，等于 tag `v0.1.0` | `git ls-remote` 实测 |
| 推送 | 由 momo1061 在自己的 Windows 机器上完成（Actions 页面显示 pushed by momo1061）。沙箱里没有凭据，我从未推送过 | GitHub 页面 |
| CI | 提交 `addd2c2` 的第 1 次运行，6 个 job 全部成功，用时 42 秒。矩阵是 ubuntu-22.04 上的 Python 3.8 到 3.13 | 未登录查看运行页面，看不到日志 |
| 多版本测试 | 213 个测试在 CPython 3.8.20、3.9.25、3.10.12、3.11.18、3.12.16、3.13.18 上全部通过 | 我用 uv 在沙箱里跑的 |
| 规模 | `src/` 1390 行，`tests/` 1063 行。测试数：checksums 17、cli 47、detectors 109、engine 40 | `wc -l`、`pytest --collect-only` |
| PyPI | 没发布。当天 `pip download coatcheck` 查不到，名字当时空着，之后可能被占 | 实测 |
| 类型检查 | 没接入 CI。`mypy --strict src/coatcheck` 报 7 个错（`vault.py`、`cli.py`），默认模式报 1 个 | 实测 |
| 未提交的文件 | `AGENTS.md` 和 `scripts/adversarial_check.py`。另有 `.wtest`，是我测试写权限留下的 2 字节文件，已列入 `.git/info/exclude`，可以直接删 | `git status` |

没有验证过的事：Windows 和 macOS 上的行为；真实数据上的误报率和漏报率（只测过合成数据、随机数字串和 Python 标准库源码，见第 6 节）；发布到 PyPI 的流程。

## 3. 先做这五步（约十分钟）

```bash
git log --oneline -5 && git status
pip install -e ".[test]" && python -m pytest -q      # 应为 213 passed
python scripts/adversarial_check.py                    # 应为 70/70 payloads passed
python scripts/measure_false_positives.py              # 看当前误报率，对照第 6 节
```

然后读第 6 节。里面的问题都已复现过，每条带复现方法。

## 4. 代码地图（以提交 `addd2c2` 为准，行号会漂移，以符号名为准）

| 文件 | 内容 |
|---|---|
| `src/coatcheck/checksums.py` | `luhn_ok`、`cn_id_ok`、`uscc_ok` 及生成校验位的 `cn_id_check_char`、`uscc_check_char` |
| `src/coatcheck/detectors.py` | `Detector`（正则、优先级、校验函数、归一化函数）、`Finding`、全部内置检测器、`BUILTIN_DETECTORS` 列表、`_PemDetector`（线性时间的 PEM 扫描）、`LABEL_RE` |
| `src/coatcheck/engine.py` | `Coatcheck`（`scan`、`mask`、`restore`、`restore_obj`、`stream_restorer`）、`StreamRestorer`、`resolve_overlaps`、`redact`、`BRACKETS`、`LITERAL` |
| `src/coatcheck/vault.py` | `Vault`（`issue`、`reserve`、`save`、`load`）。文件格式是 JSON，带 `"coatcheck_vault": 1` |
| `src/coatcheck/cli.py` | `mask`、`restore`、`scan`、`labels` 四个子命令。`MSG` 和 `HELP` 两个字典存放中英文文案。退出码：0 正常，1 `scan` 发现内容，2 出错 |
| `tests/` | `_fixtures.py` 用算法生成合法的身份证、卡号、信用代码，不手写校验位 |
| `scripts/` | `adversarial_check.py` 测恶意输入的耗时，`measure_false_positives.py` 测误报率 |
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

**K1. `scan` 遇到非 UTF-8 文件会静默跳过，退出码仍为 0。** 在 `cli.py` 的 `iter_files` 和 `cmd_scan` 里，目录扫描中遇到 GBK 或 UTF-16 文件会跳过，不报错。一个只含 GBK 编码手机号的目录，`scan` 返回“未发现敏感信息”。

```bash
d=$(mktemp -d); python3 -c "open('$d/gbk.txt','wb').write('手机 13800138000\n'.encode('gbk'))"
coatcheck scan $d        # exit 0，但文件根本没被读
```

修复方向：跳过时输出一行警告，并让退出码为 2，或者加 `--encoding` 选项。

**K2. 带 BOM 的文件经 CLI 往返后，BOM 会丢失。** `read_text` 用 `utf-8-sig` 解码，写入时不加 BOM。从标准输入读则不受影响，因为那条路径不解码 BOM。`tests/test_cli.py` 里的 `test_utf8_bom_and_crlf_preserved` 只检查了输出，没检查还原后是否与原文件逐字节相同。

```bash
printf '\xef\xbb\xbfphone 13800138000\r\n' > bom.txt
coatcheck mask bom.txt -V v.json -o m.txt && coatcheck restore m.txt -V v.json -o back.txt
cmp bom.txt back.txt     # 不同：BOM 丢了
```

**K3. `restore` 的统计数字在有重复的未知占位符时是错的。** `cli.py` 的 `cmd_restore` 里，`known` 按出现次数计，`unknown` 按去重后的个数计，两者相减会多算。下面的例子实际还原了 1 个，却打印 `restored 2`。stdout 的内容是对的，只有 stderr 的数字错。

```bash
printf 'x 13800138000' | coatcheck mask -q -V v.json >/dev/null
printf '<PHONE_1> <PHONE_7> <PHONE_7>' > r.txt
coatcheck restore r.txt -V v.json     # 打印 restored 2，实际是 1
```

**K4. IPv4 检测会把版本号和文档示例地址当成 IP。** `_ipv4_valid` 只排除了 `127.x`、`0.0.0.0` 和 `Chrome/120.0.0.0` 这种斜杠后的写法。`version 10.1.2.3`、`build 2.0.1.5` 和 RFC 5737 的文档地址（`192.0.2.0/24`、`198.51.100.0/24`、`203.0.113.0/24`）都会被标记。在 Python 3.10 标准库的 669 个文件里，165 处 IP 命中，其中 45 处是文档地址。

```bash
printf 'upgrade to version 10.1.2.3, build 2.0.1.5, example 192.0.2.1\n' | coatcheck scan
```

**K5. `StreamRestorer` 与一次性 `restore()` 在括号内有很长空白时结果不同。** `engine.py` 里 `self._cap` 的窗口是“最长占位符的长度加 16”。括号内空白超过这个长度时，流式还原会把占位符切成两段分别处理，于是漏掉；一次性还原不受影响。只有 `PHONE_1` 在库里时，窗口是 25，括号内 44 个空格开始出错。模型一般不会写出这么多空格，但两个接口的结果应当一致。

```python
cc = Coatcheck(); cc.mask("13800138000")
reply = "<" + " " * 40 + "PHONE_1>"
sr = cc.stream_restorer()
print(cc.restore(reply))                       # '13800138000'
print(sr.feed(reply[:41]) + sr.feed(reply[41:]) + sr.flush())   # 原样返回
```

**K6. vault 文件没有并发保护。** 两个进程同时读同一个 vault、各自 `mask`、再各自 `save`，后写的会覆盖先写的，编号也会撞车。结果是 A 的占位符被还原成 B 的值。

```python
from coatcheck import Coatcheck, Vault
Coatcheck().vault.save("base.json")
a = Coatcheck(vault=Vault.load("base.json")); b = Coatcheck(vault=Vault.load("base.json"))
ma = a.mask("call 13800138000"); mb = b.mask("call 13900139000")
a.vault.save("base.json"); b.vault.save("base.json")
print(ma, mb)                                  # 都是 <PHONE_1>
print(Coatcheck(vault=Vault.load("base.json")).restore(ma))   # 还原成了 13900139000
```

修复方向：保存时带上读到的版本号，写入前检查文件没被别人改过。单进程内的多轮对话不受影响。

**K7. vault 文件的 0600 权限只在 POSIX 上成立。** `vault.py` 的 `save` 里，`os.chmod` 失败会被吞掉。README 里“mode 0600”的说法在 Windows 上不成立。

### 误报（2026-12-11 用 `scripts/measure_false_positives.py` 测得）

**K8. 纯随机数字串的误报率不低。** 种子 0，每种长度 20000 条：11 位有 7.07% 被当成手机号（号段 `1[3-9]` 本身就覆盖 7/10），16 位有 3.23%、18 位有 1.21%、19 位有 2.05% 被当成银行卡。README 里“长得像卡号的订单号不会被误伤”说得过满，Luhn 校验只把概率降到约 1/10 再乘上号段比例，不是零。

**K9. 赋值型密码的正则会匹配函数参数。** `def read(self, name, pwd=None):` 会被报成 SECRET，值是 `None):`。`_assign_valid` 排除了小写的 `none`，但 `None):` 带了括号，绕过了这个判断。带引号的写法不受影响：`def f(passwd=''): pass` 和 `x = dict(password=None)` 都不会命中。Python 标准库里因此有 30 处 SECRET 命中，抽查下来没有一处是真密码。

```bash
printf 'def read(self, name, pwd=None):\n' | coatcheck scan   # exit 1
```

**K10. 国际号码允许小数点，会匹配到数字字面量。** `Decimal('+35236450.6')` 被当成电话号码。这是标准库里唯一的一处 PHONE 命中，来自 `_pydecimal.py`。

### 工程

**K11. `coatcheck scan .` 扫自己的仓库会失败。** 没有排除目录或文件的选项，只有行内注释 `# coatcheck:ignore`。测试和 README 里全是样例数据，扫下来有 244 处命中。所以 README 里那个 GitHub Actions 示例（`coatcheck scan -q .`）在本仓库自己身上是跑不过的。需要 `--exclude` 或忽略文件。

**K12. CI 用的 Action 版本偏旧。** 第一次运行里，6 个 job 都警告 `actions/checkout@v4` 和 `actions/setup-python@v5` 还在用已弃用的 Node 20。升级到当前主版本即可，先看 changelog。

**K13. 没有类型检查，也没有在 CI 里跑。** `mypy --strict src/coatcheck` 报 7 个错，默认模式报 1 个（`cli.py` 第 100 行，`reconfigure` 的 `type: ignore` 没盖住实际的错误码）。

**K14. README 里“restore 之后与原文逐字节一致”需要加限定。** 在 Python API 上成立，模糊测试覆盖了。在 CLI 上，带 BOM 的文件不成立（见 K2）。

## 7. 扩展方向

按“值不值得做”排，不是按工作量。前三项是我最想做的。

**E1. 把识别质量变成可度量的。** `scripts/measure_false_positives.py` 只覆盖了误报的一面。漏报需要一份标注好的语料：真实的工单、日志、`.env` 文件，每处敏感信息标好位置和类型。有了它，改动一个正则就能看到误报和漏报各变了多少，而不是靠感觉。这是后面所有检测器改动的前提。

**E2. 补上“没有固定格式”的一类。** 姓名、地址、公司名靠正则做不好。可加一个可选的 NER 后端（比如 spaCy 或一个本地小模型），检测到的实体走同一套占位符和 vault。默认安装必须保持零依赖，所以放进 `pip install coatcheck[ner]`。

**E3. 一个真实的模型接入示例。** `examples/chat_roundtrip.py` 用的是假模型。加一个 `examples/openai_chat.py`：读入文本、脱敏、带上“请原样保留 `<标签_编号>`”的系统提示、流式接收、边收边还原。让人能在五分钟内跑通一次真的对话。

**E4. 直接处理 JSON、YAML、CSV 和日志。** 对 JSON 按字符串值脱敏（键名可配置是否脱敏），还原时用 `restore_obj`，避免还原出的引号把 JSON 弄坏。CSV 按列。日志按行，这样一行出错不影响其他行。

**E5. 让 `scan` 能当 CI 门禁用。** 加 `--exclude`、忽略文件、基线文件（只对新增的命中失败）。然后给本仓库自己配上，让 `coatcheck scan` 在自己身上能通过（见 K11）。

**E6. 编码问题。** K1 和 K2：非 UTF-8 文件给出警告和退出码，BOM 往返保持不变。

**E7. 降低误报。** K4、K9、K10：版本号和文档地址不报 IP，函数签名里的参数不报密码，国际号码不允许小数点。每改一处，用 E1 的语料看漏报有没有上升。

**E8. vault 的健壮性。** K6 的乐观锁；可选的加密（用口令派生密钥，标准库就能做，不必引入依赖）；保存时的 fsync。

**E9. 发布。** 发到 PyPI（发之前再确认一次名字还在）；打 tag 时用 GitHub Actions 构建并发布；接入 `mypy --strict` 和 `adversarial_check.py` 到 CI。

**E10. 更多地区的格式。** 台湾、香港、澳门的证件，韩国和日本的电话号码，IBAN。每加一种，都要带校验位验证和一组“不该命中”的测试。不要只加正则。

**E11. 性能。** 现在 11.3 MB 的标准库源码扫一次约 3.6 秒，1.5 MB 日志脱敏约 0.5 秒。如果要扫整个代码库，可以考虑 Aho-Corasick 做预过滤，或者多进程按文件切分。先有基准再优化。

## 8. 改代码时的约束

1. **保持 Python 3.8 兼容。** 不能用 `match`、`removeprefix`、`list[int]` 做运行时注解。仓库里用的是 `from __future__ import annotations` 加 `typing` 模块。
2. **保持运行时零依赖。** 开发依赖（pytest、mypy）可以加，放进 `pyproject.toml` 的 optional。
3. **校验位样例用算法生成**，放在 `tests/_fixtures.py`，不要手写。
4. **每个检测器同时写命中和误报两类测试。** 只写命中的测试会让正则越来越宽。
5. **改动任何正则后跑 `python scripts/adversarial_check.py`。** 它会在独立进程里跑 70 种恶意输入，每种限时 30 秒，超过 3 秒算失败。我验证过它能抓住一次真实的回退：把 URL 密码的正则换成早期的写法，它报了 9 个失败。
6. **不要为了过测试去放宽检测器。** 如果一个测试和你想要的行为冲突，改测试，并在提交说明里写原因。
7. **提交信息用英文，带 `Co-Authored-By: Claude <noreply@anthropic.com>`。** 作者信息保持 momo1061。不要 amend 已经推送的提交，新建提交。这个目录所在的盘不允许删除文件，git 会留下 `.git/HEAD.lock` 这样的空锁文件，无害，但删不掉。
8. **中英文文档一起改。** `README.md` 和 `README.zh-CN.md`，以及 `cli.py` 里的 `MSG` 和 `HELP`。
9. **不要把 vault 文件提交进 git。** `.gitignore` 已经排除了 `vault.json`。

## 9. 这次构建中踩过的坑

- **正则的平方级回溯。** 早期版本里有三处：赋值型密码的无界惰性前缀 `[A-Za-z0-9_.-]*?`，URL 密码的 `\b[a-z][a-z0-9+.-]*://`，PEM 的 `[\s\S]+?`。它们在 `a.a.a.…`、`a-a-a…` 这类输入上会卡到超时。修法是给量词加上界，用负向后顾锚定匹配起点，以及把 PEM 改成手写的线性扫描。`scripts/adversarial_check.py` 就是为了守住这个修法。
- **一个会破坏正则的写法。** 早期 `SECRET_ASSIGNMENT` 的正则里嵌了一个 `.replace(...)` 来拼接分支，结果把正则弄坏了。不要在正则字面量上做字符串替换。
- **沙箱里的文件系统限制。** 我用的环境里，`D:\claudeworkfiles` 这个挂载点允许创建和覆盖，但不允许删除。所以 `.wtest` 删不掉。如果你也在类似环境里，把构建和测试放在 `/tmp` 一类的本地盘上，最后再复制过去。
- **提交历史。** 发布前我 amend 过两次（改作者信息）。因为当时还没推送，所以 GitHub 上只有一个提交 `addd2c2`。以后不要再 amend 它。

## 10. 给下一个 AI 的话

先跑第 3 节的命令，再读第 6 节，然后问用户想做哪一项。不要一次性把第 7 节全做了。

用户 momo1061 希望文档和命令行提示保持中英双语，这个偏好已经体现在仓库里。改动时两份 README 和 `cli.py` 的文案一起改。

这个项目的价值在于“可逆”和“误报少”。加功能时如果必须在两者中选，保住可逆，因为它是这个工具区别于普通脱敏器的地方。误报可以在文档里诚实写出来（第 6 节的 K8 就是这样），但不要为了看起来干净而悄悄放宽检测。

最后，仓库页面上的描述是 momo1061 写的：“This is a great project created by momo and Claude, thank you Claude!” 提交 `addd2c2` 在 GitHub 上显示作者为 momo1061 和 claude。谢谢你把它交给我做。

<!--END-->
