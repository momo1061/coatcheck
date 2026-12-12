# coatcheck

[English](README.md)

把文本发给大模型之前，先把敏感信息换成占位符；拿到回复后，再原样换回来。

名字取自“寄存外套”：你交出外套（真实数据），拿到一张号牌（占位符，如 `<PHONE_1>`），模型答完后凭号牌取回外套。模型全程看不到手机号、身份证、API Key 和密码，你拿到的回复里却仍然是真实内容。

```text
请联系 13800138000，邮箱 zhang@example.com
        │ mask（脱敏）
        ▼
请联系 <PHONE_1>，邮箱 <EMAIL_1>          ──►  大模型  ──►  “好的，我会拨打 <PHONE_1>，并发邮件到 < email_1 >。”
                                                                  │ restore（还原）
                                                                  ▼
                                            “好的，我会拨打 13800138000，并发邮件到 zhang@example.com。”
```

- **可逆。** 占位符能还原成与原文逐字节一致的内容。测试里有针对随机输入的模糊测试来验证这一点。
- **懂中国大陆的数据格式。** 居民身份证（校验出生日期和 ISO 7064 校验码）、手机号与固话、银行卡（发卡行号段加 Luhn 校验）、统一社会信用代码（GB 32100 校验码）、车牌（含新能源）。
- **误报少。** 带校验位的数据都会校验，大部分长得像的都会被排除。但这只是降低概率、不是消除：随机 16 位数字仍有约 3% 能通过卡号校验，所以偶尔会有一串订单号被标记。版本号和文档示例地址不再被当成 IP。`password = new_password` 这类变量名不会被当成密码。
- **支持流式。** 占位符被拆在两个数据块里（`<PHO` 和 `NE_1>`）也能正确还原，所以模型还在输出时就可以边收边还原。
- **容忍模型改写格式。** `< phone_1 >`、`<Phone_1>` 同样能还原；映射文件里没有的占位符会原样保留。
- **零依赖。** 只用标准库，Python 3.8 及以上。一个命令行工具，一个可导入的库。

## 安装

```bash
pip install coatcheck
```

想连示例、语料和脚本一起要，就从源码装：

```bash
git clone https://github.com/momo1061/coatcheck && cd coatcheck
pip install -e ".[test]"
```

需要 Python 3.8 或更新。运行时零依赖。

## 命令行

```bash
# 1. 脱敏。映射保存到 vault.json（不存在则创建，已存在则追加）
coatcheck mask ticket.txt --vault vault.json > masked.txt

# 2. 把 masked.txt 发给模型

# 3. 还原回复。从标准输入读取，边读边还原
cat reply.txt | coatcheck restore --vault vault.json
```

用 `examples/support_ticket.txt` 做示例（`--lang zh` 时提示为中文）：

```text
$ coatcheck mask examples/support_ticket.txt --vault vault.json
masked 7 value(s) into 7 placeholder(s); vault: vault.json
warning: the vault contains the original values in plain text; keep it private and out of git
Customer: 张伟, phone <PHONE_1> (backup <PHONE_2>)
Email: <EMAIL_1>
ID card: <ID_CARD_1>
Card on file: <BANK_CARD_1>
Server: <IP_1>, DB_URL=postgres://admin:<SECRET_1>@db.internal:5432/crm
Issue: login fails since the last deploy. Please summarise and draft a reply.
```

脱敏后的文本写到标准输出，统计信息写到标准错误，所以管道不会被污染。设置环境变量 `COATCHECK_VAULT=路径` 可以省掉 `--vault`。提示语言跟随 `LANG`，也可以用 `--lang zh` 或 `--lang en` 强制指定。

| 选项 | 作用 |
|---|---|
| `--only PHONE,EMAIL` / `--skip IP` | 选择要识别的类型，`coatcheck labels` 可列出全部类型。 |
| `--allow 值`、`--allow-file 文件` | 白名单：这些值永远不脱敏（客服邮箱、测试号码等）。 |
| `--rule 'NAME=正则'` | 增加自己的类型，如 `--rule 'EMPLOYEE_ID=\bE\d{6}\b'`、`--rule 'PERSON=张伟\|李四'`。 |
| `--brackets angle\|square\|brace\|double` | 占位符样式：`<X_1>`、`[X_1]`、`{X_1}`、`{{X_1}}`。`restore` 要用相同样式。 |
| `--merge-variants` | 同一实体的不同写法（`A@B.com` 与 `a@b.com`，`138 0013 8000` 与 `13800138000`）共用一个占位符；还原时写回最先出现的写法。 |
| `-o 文件`、`-q` | 输出到文件；不输出统计信息。 |

## Python 接口

```python
from coatcheck import Coatcheck

cc = Coatcheck()
prompt = cc.mask("请联系 13800138000，邮箱 zhang@example.com")
# '请联系 <PHONE_1>，邮箱 <EMAIL_1>'

cc.restore("好的，我会拨打 <PHONE_1>，并发邮件到 < email_1 >。")
# '好的，我会拨打 13800138000，并发邮件到 zhang@example.com。'
```

一个 `Coatcheck` 对象持有一份映射，所以多轮对话共用同一套编号，一次 `restore()` 即可还原所有轮次。同一个值始终得到同一个占位符，模型因此能看出两处提到的是同一个人。

流式还原：

```python
sr = cc.stream_restorer()
for chunk in llm_stream(prompt):
    print(sr.feed(chunk), end="")
print(sr.flush(), end="")
```

结构化输出。请对解析后的对象还原，而不是对 JSON 文本还原，因为还原出的值若含引号或反斜杠，会破坏 JSON：

```python
data = cc.restore_obj(json.loads(reply))      # 任意层级的字符串（键和值）
```

自定义规则与持久化：

```python
from coatcheck import Coatcheck, Detector, Vault

cc = Coatcheck(
    extra=[Detector.custom("EMPLOYEE_ID", r"\bE\d{6}\b"), Detector.custom("PERSON", "张伟|李四")],
    skip=["IP"],
)
cc.mask("张伟 (E123456) 登录自 10.1.2.3")   # '<PERSON_1> (<EMPLOYEE_ID_1>) 登录自 10.1.2.3'

cc.vault.save("vault.json")                  # 原子写入；POSIX 上权限 0600
cc = Coatcheck(vault=Vault.load("vault.json"))
```

两个可直接运行的示例。

`examples/chat_roundtrip.py` 不需要网络也不需要 key：用一个假模型模拟真实模型的坏行为（一个占位符改成小写、一个塞进空格、一个被切成两半），用来观察还原能不能跟上。

`examples/openai_chat.py` 用纯标准库接真实的模型（OpenAI 兼容的 chat 接口），并且**在回复还在到达时就完成还原**：

```bash
export OPENAI_API_KEY=...            # 任何 OpenAI 兼容的 key
python examples/openai_chat.py "联系 13800138000 或 a@b.com，帮我回一条短信"

# 换成别的服务商，或本机跑的模型：
export OPENAI_BASE_URL=http://localhost:11434/v1
export OPENAI_MODEL=qwen2.5:7b
```

系统提示会要求模型把每个占位符原样抄回来。`--show-masked` 打印模型实际看到的内容，`-V vault.json` 把映射保存下来，之后还能再还原同一条回复。

## 结构化输入：JSON、CSV、日志

自由文本可以就地替换。JSON 不行：如果还原出的值里带引号或反斜杠，会提前结束字符串、把后面全弄坏。加 `--as` 后文档会被保持合法：

```bash
coatcheck mask    --as json config.json -V vault.json -o masked.json
coatcheck restore --as json reply.json  -V vault.json -o restored.json

coatcheck mask --as csv export.csv -V vault.json
coatcheck mask --as lines app.log  -V vault.json
```

Python 侧有同一套函数：

```python
from coatcheck import Coatcheck, mask_json, restore_json

cc = Coatcheck()
masked = mask_json(open("config.json", encoding="utf-8").read(), cc)  # 只动值，不动键
reply = restore_json(model_reply, cc)                                 # 结果仍是合法 JSON
```

三点值得知道：

- **`--as json`** 会把每个字符串解码、改动、再编码，所以带引号的值能被正确转义回来。只有**真的被改动**的字符串才会重新编码，缩进和键顺序不受影响。键名默认不动，要动请加 `--mask-keys`。
- **`--as csv`** 通过 csv 模块重新序列化，引号风格会被规范化：某个单元格在还原后含有逗号，会被自动加上引号。
- **`--as lines`** 逐行独立处理，一行出问题不影响其他行。代价是跨行结构看不见——PEM 私钥块在这个模式下**不会**被识别，可能含有私钥的输入请用默认的文本模式。

## 能识别什么

| 类型 | 识别内容 | 校验方式 |
|---|---|---|
| `ID_CARD` | 居民身份证，18 位 | 出生日期合法，ISO 7064 MOD 11-2 校验码 |
| `PHONE` | 大陆手机号（`138-0013-8000`、`+86 …`、`0086…`），以 `+` 开头的国际号码 | 号段 `1[3-9]`、长度精确、前后不能紧邻字母或数字 |
| `TEL` | 带区号的固话，400/800 电话 | 区号后必须有分隔符 |
| `BANK_CARD` | Visa、Mastercard、Amex、JCB、银联等 6 开头的卡，连续或分组书写均可 | 发卡行号段、长度、Luhn |
| `USCC` | 统一社会信用代码 | GB 32100 校验码；纯数字的代码还需要附近出现“信用代码”“税号”等关键词 |
| `PLATE` | 车牌，含新能源、警牌、学牌 | 省份简称、字母不含 I 和 O、至少三位数字 |
| `EMAIL` | 电子邮箱 | |
| `IP` | IPv4、IPv6 | 跳过 `127.x`、`0.0.0.0` 和 `Chrome/120.0.0.0` 这类版本号 |
| `API_KEY` | OpenAI、Anthropic、GitHub、GitLab、AWS、Google、Slack、Stripe、Hugging Face、npm、阿里云、腾讯云 | 厂商前缀与长度 |
| `JWT` | JSON Web Token | |
| `PRIVATE_KEY` | PEM 私钥块 | 必须有对应的 END 行 |
| `SECRET` | `password=…` 形式的赋值、URL 里的密码、`Bearer` 令牌、`密码：…` | 跳过占位符、`None`、读环境变量、`self.password`、`getpass()`、`${VAR}`，以及蛇形或驼峰命名的变量名 |

两个匹配重叠时，优先级高的胜出，其次取更长的。身份证号不会同时又被当成银行卡。

## 扫描模式：用于 CI 与 pre-commit

`coatcheck scan` 只报告，不改动文件。发现敏感信息时退出码为 1，干净为 0，出错为 2。

```text
$ coatcheck scan src/ docs/
src/seed.py:12:20: PHONE 13*******00
src/config.py:5:14: SECRET [hidden, 8 chars]
```

输出只含位置和打码后的片段，不会打印原值；凭据类只显示长度。在某一行末尾加 `# coatcheck:ignore` 表示接受这一处。`--format json` 输出机器可读结果。目录会递归扫描，自动跳过 `.git`、`node_modules`、虚拟环境和构建元数据；二进制文件会被忽略。

如果某个文件是文本、但**不是 UTF-8**（比如 GBK 或 Latin-1 的日志），它不会被悄悄跳过：会被列在 stderr 上，并让退出码为 2。因为「一个文件都没打开却报未发现敏感信息」比直接失败更糟。若确定要接受这个缺口，加 `--skip-unreadable`；想让内容被检查，先用 `iconv` 转成 UTF-8。

### 排除路径

`--exclude GLOB` 跳过匹配的路径，可重复；只写名字也会跳过该目录下的所有内容。`--ignore-file FILE` 从文件读取排除规则，每行一个通配符，`#` 开头是注释。匹配区分大小写，所以同一个模式在 Windows 和 Linux 上含义一致。

```text
# .coatcheckignore
tests/          # 测试夹具里有故意的样例数据
corpus/
docs/*.md
```

两者都不会被自动加载，必须显式传 `--ignore-file`。这样扫别人的目录时，对方放一个忽略文件也关不掉检测——和 `mask` 不理会 `coatcheck:ignore` 是同一个理由。

### 只对新增的命中失败

在一个本来就有样例号码的代码库里，直接 `scan` 会永远失败。`--baseline FILE` 把你决定接受的命中记录下来：每条按「文件 + 类型 + 值的哈希」登记，**不写原值**，所以基线文件可以提交、也无法反推。只有不在基线里的命中会打印出来，也只有它们会让退出码为 1。

```bash
# 1. 接受当前已存在的命中
coatcheck scan -q --baseline .coatcheckbaseline.json --update-baseline .

# 2. 只对以后新增的命中失败
coatcheck scan -q --baseline .coatcheckbaseline.json .
```

基线文件不存在时按出错处理（退出码 2）而不是放行，避免路径写错就让门禁静默失效。id 里不含行号，所以在命中上方做无关改动不会让 CI 变红。本仓库自己跑的就是这条命令。

pre-commit，以本仓库作为 hook 来源：

```yaml
repos:
  - repo: https://github.com/momo1061/coatcheck
    rev: v0.2.0
    hooks:
      - id: coatcheck-scan
```

如果已经安装了本包，也可以用本地 hook：

```yaml
repos:
  - repo: local
    hooks:
      - id: coatcheck
        name: coatcheck
        entry: coatcheck scan
        language: system
        types: [text]
```

GitHub Actions：

```yaml
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: pip install git+https://github.com/momo1061/coatcheck
- run: coatcheck scan -q --ignore-file .coatcheckignore --baseline .coatcheckbaseline.json .
```

`mask` 不理会 `coatcheck:ignore`。要发给模型的文本可能来自他人，不能让它自己关掉脱敏。

## 安全说明与局限

使用前请读完这一节。

- **映射文件以明文保存原始数据。** `coatcheck` 通过临时文件加重命名来写入，权限为 0600，崩溃时不会留下写了一半的文件。0600 是 POSIX 的概念：在 Windows 上该调用不生效，文件会继承所在目录的 ACL，同一台机器上的其他账户可能读得到。另外，如果映射文件在读取之后被改动，保存会被拒绝——两个进程同时往同一个映射里脱敏，不会互相覆盖对方的占位符，重新运行命令即可读到最新状态。无论哪个平台，都请把它当作凭据对待。`.gitignore` 已排除 `vault.json`。对话结束后请删除。
- **它识别的是格式，不是语义。** 姓名、详细地址、公司名、病情等没有固定格式的内容不会被识别。已知的姓名请用 `--rule` 加进去，或在前面接一个命名实体识别步骤。即使所有数字都被遮住，自由文本仍可能指向某个具体的人。
- **占位符会暴露类型和数量。** 模型能看出有两个手机号、一个邮箱，以及哪几处指的是同一个。
- **证件与卡号只支持已知格式。** 身份证只校验 18 位（不含旧版 15 位）。Visa、Mastercard、Amex、JCB 和 6 开头号段之外的银行卡不会被识别。区号后没有分隔符的固话（`01062345678`）不识别，以免误匹配任意数字串。
- **还原依赖模型保留占位符。** 大小写和空格的变化可以处理；如果模型把 `<PHONE_1>` 翻译、改写或删掉，就无法还原。请在提示里要求它原样抄写占位符。
- **这不是合规认证。** 它减少的是离开你机器的数据量。是否满足《个人信息保护法》、GDPR 或你们自己的制度，需要另行判断。
- **输入里自带的占位符。** 如果待脱敏文本里本来就有形如 `<PHONE_1>` 的内容，该编号会被预留，或被当作字面量包起来，不会被误认为是本工具生成的，也就不会被展开成真实数据。

性能：约 1.5 MB 日志文本脱敏耗时约 0.5 秒（在共享的 Linux 沙箱里测得，仅供参考）。一批对抗性输入（超长数字串、`a.a.a.…`、没有结尾的 PEM 头、重复的 `password=`）都在线性时间内完成，测试里包含对应的计时检查。

## 开发

```bash
pip install -e ".[test]"
python -m pytest
```

测试里的校验位样例全部由算法生成而不是手写，既覆盖命中也覆盖误报，并对脱敏与还原的往返做模糊测试。

## 作者

[momo1061](https://github.com/momo1061) 与 Claude（Anthropic）。代码、测试和文档由 Claude 在与 momo1061 的一次协作中完成，项目方向由 momo1061 选定并负责发布。

## 许可证

MIT
