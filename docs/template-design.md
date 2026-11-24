# 模板设计：一份模板兼容两种报文格式

> 目标：自动化测试工具不把字段名、字段类型、错误信息位置写死，用**一份业务模板**同时校验 readme 里的案例 1 和案例 2，并能在 mock 侧按对应格式回包。
>
> 相关文件：[模板](../templates/ws-json-echo.template.json) · [参考实现](../poc/matcher.py)

## 1. 从 readme 拆出的差异矩阵

| 维度 | 案例 1（envelope） | 案例 2（compact） | 对模板的要求 |
| --- | --- | --- | --- |
| `reqId` 类型 | 字符串（uuid） | 数字 | 关联键**保留原始类型**，`12` ≠ `"12"` |
| `reqId` 字段名 | 可能叫 `id` / `requestId` | 同左 | 角色 → 物理路径的**别名表** |
| `source` / `dest` | 存在、可选、回复要反转 | 不存在 | 字段**可选** + 回复 `swap` 策略 |
| `result` | 回复有，0 成功 / 非 0 失败 | 同左 | 统一成角色 `result` |
| `errorInfo` 位置 | 外层 `errorInfo` | `data.errorInfo` | **候选路径列表** + 按 `result` 门控 |
| `data` | 业务负载，结构不定 | 同左 | 模板只描述断言粒度，不描述全部字段 |
| 传输方式 | 文本帧 JSON | 同左 | 编解码层解耦 |

可以看到：**协议差异只有 3 处**——字段名/别名、可选字段、错误信息位置（外加 reqId 类型，但它由"原样回显"自然解决）。业务语义完全相同：`reqId` 回显、`source`/`dest` 反转、成功 `result=0`、失败 `result!=0` 且带 `errorInfo`。

## 2. 核心结论

把"报文长什么样"和"业务期望什么"分开：

1. **语义层（scenario）只有一份**：用角色（`reqId`/`source`/`dest`/`result`/`data`/`errorInfo`）写期望，不写物理字段名。
2. **协议层（protocol.variants）是小的适配器**：每个报文形态声明字段别名、可选性、回包布局。
3. **关联键用原始 JSON 值**：回显和匹配都不做 `str()` / `int()` 转换，类型不匹配直接失败。
4. **错误信息用候选路径 + 门控**：只有 `result != 0` 时才去 `errorInfo` / `data.errorInfo` 里找，避免和业务同名字段冲突。

这样案例 1 的三种写法（`reqId/source/dest`、`id/src/dst`、数字紧凑）都落在同一份 scenario 上。

## 3. 三层模型

```
WS 帧（文本/二进制）
   │  codec：解码 JSON、解压、分帧，产出逻辑报文
   ▼
协议绑定层 protocol
   │  - fields: 角色 → 候选路径（别名）
   │  - optional / reply: swap
   │  - errorGate + errorInfo 候选路径
   │  - variants: 每个报文形态的物理字段名、回包布局、检测指纹
   ▼
语义模板层 scenario
   │  - vars: 生成请求（可按变体给不同样例）
   │  - branches: 按 result 分支的成功/失败期望
   │  - 指令: $echo / $swap / $exists / $absent / $any / $type / $match ...
   ▼
执行器：normalize → correlate → branch → assert → report
```

关键点：**校验时不一定需要知道变体**。别名表 + `$echo` + 可选字段 + 错误候选路径已经让 scenario 与具体形态无关；`variants` 主要服务于 mock 回包和"回包布局必须严格"的校验。

## 4. 模板结构

完整文件见 [templates/ws-json-echo.template.json](../templates/ws-json-echo.template.json)，骨架如下：

```jsonc
{
  "protocol": {
    "correlation": { "role": "reqId", "keepType": true },
    "strictLayout": true,          // 回包布局必须与变体声明一致
    "fields": {
      "reqId":   { "paths": ["reqId", "id", "requestId"], "types": ["string", "number"], "required": true },
      "source":  { "paths": ["source", "src", "from"], "optional": true, "reply": "swap" },
      "dest":    { "paths": ["dest", "dst", "to"], "optional": true, "reply": "swap" },
      "result":  { "paths": ["result", "code"], "optional": true },
      "data":    { "paths": ["data", "body"], "optional": true },
      "errorInfo": { "paths": ["errorInfo", "data.errorInfo"], "optional": true }
    },
    "errorGate": { "field": "result", "success": [0] },
    "variants": [
      {
        "id": "envelope",
        "detect": { "allPresent": ["source", "dest"] },
        "requestKeys": { "reqId": "reqId", "source": "source", "dest": "dest", "data": "data" },
        "replyLayout": { "reqId": "reqId", "source": "source", "dest": "dest",
                          "result": "result", "data": "data", "errorInfo": "errorInfo" }
      },
      {
        "id": "compact",
        "detect": { "physicalAbsent": ["source", "src", "dest", "dst"], "reqIdType": "number" },
        "requestKeys": { "reqId": "reqId", "data": "data" },
        "replyLayout": { "reqId": "reqId", "result": "result",
                          "data": "data", "errorInfo": "data.errorInfo" }
      }
    ]
  },

  "scenario": {
    "vars": {
      "reqId": { "$byVariant": { "compact": 12 }, "default": "dfe2222-..." },
      "source": "a", "dest": "b",
      "data": { "orderId": "ORD-1", "amount": 100 }
    },
    "branches": [
      {
        "id": "error",
        "when": { "result": { "$ne": 0 } },
        "expect": {
          "reqId": { "$echo": "reqId" },
          "result": { "$ne": 0 },
          "errorInfo": { "$exists": true, "match": { "code": { "$type": "number" }, "msg": { "$type": "string" } } }
        }
      },
      {
        "id": "success",
        "when": { "result": 0 },
        "expect": {
          "reqId": { "$echo": "reqId" },
          "source": { "$swap": "dest" },
          "dest": { "$swap": "source" },
          "result": 0,
          "data": { "$echo": "data" },
          "errorInfo": { "$absent": true }
        }
      }
    ]
  }
}
```

指令语义：

| 指令 | 含义 |
| --- | --- |
| `{"$echo": role}` | 值与类型必须等于请求中该角色；请求里没有该角色时，回复也必须没有 |
| `{"$swap": role}` | 值取请求中的对应角色（渲染回包时表示交换来源） |
| `{"$exists": true, "match": {...}}` | 必须存在；可选地用 `$match` 做部分匹配 |
| `{"$absent": true}` | 必须不存在 |
| `{"$any": true}` | 只要存在即可 |
| `{"$type": "number"}` | 类型断言（`boolean` 不算 `number`） |
| `{"$ne": 0}` / `$gt` / `$gte` / `$lt` / `$lte` | 比较断言 |
| 字面量 | 类型严格的 JSON 值相等（`12` ≠ `"12"`，`1` == `1.0`） |
| `{"$match": {...}}` | 对象部分匹配：只校验列出的键，允许多余键 |

`branches` 按顺序取第一个 `when` 命中的分支；都没有命中则报"无匹配分支"（比如回复漏了 `result`）。

## 5. 执行流程

```text
收到请求 req：
  m_req  = normalize(req)                  # 别名 → 角色，保留原始类型
  variant = detect(m_req, req)             # 结构指纹，优先级顺序；可被用例显式覆盖
  ctx = {req: m_req, variant}
  pending[key(m_req.reqId)] = ctx          # key 带类型，避免 12/"12" 冲突

收到回复 rep：
  if 不是响应（无 reqId/关联字段）：走推送消息分支，不参与关联
  m_rep  = normalize(rep)                  # 先取 result，再门控 errorInfo
  assert  correlate(m_req.reqId, m_rep.reqId)   # 类型 + 值，都严格
  assert  rep 布局 == variant.replyLayout       # strictLayout 时
  branch = first(b in branches where b.when matches m_rep)
  for role, op in branch.expect:
      assert evaluate(op, m_rep[role], ctx.req)
```

`normalize` 的顺序很重要：

1. 取 `reqId`、`source`、`dest`、`result`、`data`（按别名表，找到即用，记录实际路径）。
2. 判断错误模式：`result` 存在且不在 `success` 列表里。
3. 仅当错误模式成立时，才按 `["errorInfo", "data.errorInfo"]` 顺序取 `errorInfo`。

这样成功回复里即使 `data` 下恰好有个业务字段 `errorInfo`，也不会被误判成错误信息。

## 6. 关键设计决策与坑

1. **关联键绝不字符串化**。`Map` 的 key 用 `(type, value)` 二元组；`12` 和 `"12"` 是两个请求，两次回复不能互换。
2. **`$echo` 同时校验类型和值**，所以"数字 reqId 回复变成字符串"能被抓住，不需要为每个变体写断言。
3. **错误信息门控 + 布局严格校验**。候选路径让两种位置都能找到；`strictLayout` 再要求"紧凑报文必须把错误放在 `data` 里、envelope 必须放在外层"，否则服务器把错误位置放错也会被测过。
4. **变体检测用结构指纹**，不要只靠 `reqId` 类型（`number` 也可能是 URL 里的 id）。规则按优先级排列，命不中时回退到"宽松模式"或让用例显式指定。
5. **`source`/`dest` 只出现一个**时，`$swap` 需要降级策略：对方缺失则本端也不应出现（模板默认行为），或按业务配置"原样回显/忽略"。
6. **字段名镜像**（请求用 `id/src/dst`，回复是否必须用同样名字）默认关闭；需要严格时打开 `strictNames`，按请求实际解析到的路径校验。严格与否是策略，不是模板结构问题。
7. **未声明字段默认允许**（向前兼容），严格模式可禁止，否则服务端加字段就会大面积误报。
8. **并发与乱序**：在途请求用关联表 + 超时；同一 `reqId` 重复到达时按队列或覆盖策略处理，并在报告中标出歧义。
9. **批量/数组报文**：关联键在包层，`data` 内用 `$each` 之类的指令；模板不要把数组结构写死。
10. **`result` 的类型**：如果协议用字符串 `"0"` 表示成功，把 `errorGate.success` 写成 `[0, "0"]`，语义就统一了。
11. **传输编码解耦**：文本帧 / 二进制帧 / 压缩帧 / JSON 之外的消息体由 codec 层处理，模板只认逻辑报文；这样"两种传输方式"也不需要改模板。
12. **模板 lint**：必填角色至少一个路径、`branches` 必须有一个兜底分支、`errorGate.field` 必须存在、`replyLayout` 的 `errorInfo` 必须在该变体的候选路径里。
13. **失败报告**要带：角色、实际路径、期望值、实际值、请求中的对应值。只报"断言失败"对排查报文兼容问题没有意义。

## 7. 方案对比

| 方案 | 可维护性 | 表达力 | 问题 |
| --- | --- | --- | --- |
| A. 每种报文一份模板 | 差 | 高 | 业务期望复制多份，字段一改要同步改 N 处，容易漂移 |
| B. JSON Schema + 后处理脚本 | 中 | 中 | Schema 擅长结构和类型，不擅长"回显请求值""按 result 换错误位置""字段反转"，要写不少脚本 |
| C. 单模板 + 协议绑定（本方案） | 好 | 高 | 需要引入"角色/别名/变体"概念和一个小型解析器，代码量约 300 行 |

案例数量少、格式永远不变时 A 也可用；一旦同时存在两种以上格式且业务断言多，C 的收益随用例数线性放大。

## 8. 参考实现验证

`poc/matcher.py` 用同一份模板跑了 3 个变体（`envelope`、`envelope-alias`、`compact`）× 成功/失败，并注入 8 种错误：

```text
variant         reply    case                              expect  actual  detail
---------------------------------------------------------------------------------
envelope-alias  success  positive                          PASS    PASS    ok
envelope-alias  error    positive                          PASS    PASS    ok
envelope        success  positive                          PASS    PASS    ok
envelope        error    positive                          PASS    PASS    ok
compact         success  positive                          PASS    PASS    ok
compact         error    positive                          PASS    PASS    ok
compact         success  reply reqId becomes string        FAIL    FAIL    caught: correlation type mismatch: request number vs reply string
compact         success  reply reqId value changed         FAIL    FAIL    caught: correlation value mismatch
envelope        success  source/dest not swapped           FAIL    FAIL    caught: [success] source: value mismatch: got 'a', request.dest is 'b'
envelope        success  source field dropped              FAIL    FAIL    caught: [success] source: missing echo/swap of request.dest
envelope        success  business data mismatch            FAIL    FAIL    caught: [success] data: value mismatch
compact         success  result field missing              FAIL    FAIL    caught: no branch matched reply (result='absent')
compact         error    errorInfo at wrong place          FAIL    FAIL    caught: errorInfo found at 'errorInfo', layout requires 'data.errorInfo'
envelope        error    errorInfo at wrong place          FAIL    FAIL    caught: errorInfo found at 'data.errorInfo', layout requires 'errorInfo'
---------------------------------------------------------------------------------
positive: 6/6 passed
negative: 8/8 caught
```

运行：

```bash
python poc/matcher.py
```

## 9. 可扩展路线

- 断言指令扩展：`$regex`、`$each`、`$len`、`$between`、`$oneOf`。
- 步骤编排：从回复中提取变量（token、订单号）供后续请求使用。
- mock 服务复用同一模板：请求到达 → `detect` 变体 → 按 `replyLayout` 渲染成功/失败回复。
- 模板继承：`base` 模板 + 用例只覆盖差异字段。
- 报文录制与回放：保存原始请求/回复，失败用例一键回归。
- 模板 lint 与 IDE 补全：先跑一个 `validate_template`，把结构错误挡在运行期之前。

## 10. 真实实例对照

[example/](../example/) 下的 cleanfloor 客户端/服务端实例不属于本文的回显型协议：没有 `reqId`、回复是数组帧、`ori`/`dest` 只表示路由方向，另有 3 个服务端定时推送。它验证了"角色 + 别名 + 分支"的抽象仍然成立，但需要把协议绑定扩展为"命令表 + 方向 + 帧 + 弱关联"。

详细对照、证据和扩展后的 [cleanfloor.template.json](../templates/cleanfloor.template.json) 见 [cleanfloor 实例符合性分析](example-conformance.md)。
