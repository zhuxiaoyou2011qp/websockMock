# cleanfloor 实例与模板的符合性分析

样本目录：[example/](../example/)（客户端 1 个请求、服务端 1 个回复 + 3 个定时推送）。

结论先说：**这组报文不符合 readme 推导出的 echo 模板的直接假设，但符合模板方法论，需要扩展协议绑定层。**

- 用 [ws-json-echo.template.json](../templates/ws-json-echo.template.json) 原样跑：5 个样本全部过不了（第一道关联就失败：没有 `reqId`；回复还是数组帧）。
- 用扩展后的 [cleanfloor.template.json](../templates/cleanfloor.template.json)：5 个样本全部通过，5 个反向用例全部被抓出。
- 差异的本质：readme 是"**回显型**请求/应答"（reqId 回传、source/dest 反转），cleanfloor 是"**命令-响应 + 周期推送**"（type 路由、无 reqId、无 source/dest 回显）。

## 1. 样本清单

| 文件 | 方向 | 形态 | 说明 |
| --- | --- | --- | --- |
| `cleanfloorclient/sender/getTaskList.json` | c2s | 对象 | 拉取任务列表请求 |
| `cleanfloorserver/reply/getTaskList.json` | s2c | **数组** `[{...}]` | 任务列表回复 |
| `cleanfloorserver/time/uploadTimelyData.json` | s2c | 对象 | 定时上传实时状态（主动推送） |
| `cleanfloorserver/time/uploadCurTaskInfo.json` | s2c | 对象 | 上传当前任务信息（主动推送） |
| `cleanfloorserver/time/uploadManualCleanData.json` | s2c | 对象 | 上传手动清洗数据（主动推送） |

用户说的"两种报文方式"，在这组实例里其实是**请求-应答**和**服务端主动推送**两种通信方式；readme 的两个案例则只是请求-应答里的两种字段风格。这两类差异要分开处理。

## 2. 逐项对照

| readme 模板假设 | cleanfloor 实例 | 是否符合 |
| --- | --- | --- |
| 必有 `reqId` 作为关联键 | 请求/回复都没有 `reqId` | ✗ 硬性不匹配 |
| `reqId` 为 string 或 number，回复原样回传 | 不存在 | — |
| `source`/`dest` 可选，回复**反转** | `ori`/`dest` 只在请求侧表示路由；回复没有这两个字段；推送是 `ori=robot,dest=ui` | ✗ 语义不同 |
| 结果字段 `result`，0 成功 / 非 0 失败 | 回复用 `status: 0` | △ 加别名可解决 |
| 错误信息在 `errorInfo` 或 `data.errorInfo` | 5 个样本里**没有任何错误样例** | ? 无法验证 |
| 一帧一个 JSON 对象 | 回复是 `[ {...} ]`，单元素数组 | ✗ 需帧解包 |
| `data` 回显请求 / 部分匹配 | 回复的 `data` 是任务列表，不是请求 `data: {}` 的回显 | ✗ 语义不同 |
| 请求与回复成对 | 3 个 `time/*.json` 是定时推送，没有对应请求 | ✗ 需推送场景 |
| 字段名是英文 | 混入中文文档注解键（`类型`、`数据段`、`任务类型`……） | △ 需忽略/清理 |
| 断言失败可定位 | 报文里同时存在"注解值"和"真实值"，容易断言错对象 | △ 需 ignoreKeys |

## 3. 不符合点与证据

### 3.1 没有关联键 `reqId`

请求（[getTaskList.json:1-8](../example/cleanfloorclient/sender/getTaskList.json#L1-L8)）只有：

```json
{ "data": {}, "dest": "robot", "ori": "ui", "type": "getTaskList", "类型": "" }
```

回复（[getTaskList.json:1-13](../example/cleanfloorserver/reply/getTaskList.json#L1-L13)）靠 `type` 与请求同名来"对上"，没有独立 id。后果：

- 并发发两个 `getTaskList` 时无法区分哪条回复属于哪个请求；
- 只能按"同一时刻同 type 只允许一个在途"来约束，或者推动协议加 `reqId`；
- 模板的关联键必须可配置为 `type`，并显式标注"弱关联、不唯一"。

### 3.2 回复是数组帧

```json
[
  { "类型": "", "type": "getTaskList", "status": 0, "数据段": "", "data": { ... } }
]
```

模板需要 `frame.mayBeArray` + `unwrap`：单元素时取 `[0]`；多元素时要按 `type` 逐元素匹配，不能只取第一个（当前模板已把这条限制写进 `frame.note`）。

### 3.3 `ori`/`dest` 不是 `source`/`dest`，也不反转

- 请求：`"ori": "ui", "dest": "robot"` —— 表示消息方向 ui → robot。
- 回复：没有 `ori`/`dest`。
- 推送：`"ori": "robot", "dest": "ui"` —— 方向反过来，但这是**新消息的方向**，不是对请求字段的反转。

所以 readme 的 `$swap: dest` 规则在这里不成立；模板必须允许"路由字段只在请求侧存在、回复不回显"。

### 3.4 结果字段叫 `status`

回复 [getTaskList.json:5](../example/cleanfloorserver/reply/getTaskList.json#L5) 是 `"status": 0`。只需把 `status` 加进 `result` 的别名表，或像扩展模板那样直接建一个 `status` 角色。

### 3.5 没有错误样例，错误位置未知

`status != 0` 时错误信息放哪里？`数据段` 字段？`errorInfo`？样本里没有任何失败回复。模板不能凭空断言，只能：

- 保留 `errorGate: { "field": "status", "success": [0] }`；
- `errorInfo` 路径留空/候选，等真实错误样例补；
- 在用例里把"错误契约未定义"标成待确认项。

### 3.6 主动推送没有请求上下文

三个 `time/*.json` 都是服务端定时推送，带 `duration: 1000`（看语义是推送周期/毫秒），`ori: "robot"`、`dest: "ui"`，没有 `type` 之外的关联信息。模板需要：

- `direction: "s2c"` 的 `push` 场景，不参与请求关联；
- 用 `type` 路由到对应场景；
- mock 侧按 `duration` 调度周期推送（扩展模板暂未实现调度，只校验报文）。

### 3.7 文档注解与真实字段混排

样本里大量中文键其实是接口文档的字段说明，不是业务值：

```
"任务类型":"0-临时；1-定时", "type": 2,
"清洗模式":"0-重，1-中，2-轻", "cleanMode": 3,
"清洗面积":"单位平方米", "cleanArea": 812.3,
```

如果这些键真的在线上传输，严格校验必然误报；如果只是文档注解，样本应清理后再作为夹具。两种情况的处理不同，需要确认。扩展模板把常见注解键列进了 `protocol.annotations.ignoreKeys`。

更麻烦的是注解本身前后不一致：

- `清洗模式`：第 30 行写 `"0-重，1-中，2-轻"`，第 161 行写 `"1-重，2-中，3-轻"`，而 `cleanMode` 实际出现 3；
- `结束行为`：第 32 行写 `"1-原地停，2-充电…"`，第 58 行写 `"0-原地停，1-充电…"`，而 `endAction` 出现 0 以外的 1/2/3/4。

也就是说，**注解不能作为断言依据**，只能以 `cleanMode`/`endAction` 的真实数值 + 单独维护的枚举表为准。

### 3.8 样本字段不完整

- `uploadCurTaskInfo` 有 `任务状态`、`电量`、`清洁电池电量`、`当前信号` 等注解，但 `data` 里**没有** `taskStatus`/`power`/`cleanPower`/`signal`/`locationLoss` 等真实字段；
- `uploadManualCleanData` 有 `"任务名称"` 注解，但没有 `taskName` 字段；有 `"时长"` 注解，但没有对应数值字段。

所以模板只能断言"样本里确实存在的字段"，不能按文档把整套字段设成 required，否则会误报。反过来也说明这些 JSON 更像文档片段而非完整线上报文。

### 3.9 命令名 `type` 未建模

`type` 是命令路由键（`getTaskList` / `uploadTimelyData` / …），模板原来只有 fields、没有"命令表"。扩展模板把 `type` 设为必填角色，并用 `scenarios[].when.type` 做命令路由。

### 3.10 嵌套结构需要 `$each`

`data.tasks[].mapInfo[].cleanAreaIds[]` 三层嵌套，readme 模板只有 `$echo`/`$match`。扩展模板加了 `$each`，才能表达"每个任务、每个地图项都要满足某结构"。

## 4. 扩展后的模板

[cleanfloor.template.json](../templates/cleanfloor.template.json) 在原有方法论上加了 5 类能力：

| 能力 | 配置 | 解决什么 |
| --- | --- | --- |
| 命令名 | `fields.type` + `scenarios[].when.type` | 一个模板管多个接口 |
| 弱关联 | `correlation: { roles: ["type"], unique: false }` | 没有 reqId 时按 type 关联并标注风险 |
| 帧解包 | `frame: { mayBeArray: true, unwrap: "first" }` | `[{...}]` 回复 |
| 推送场景 | `scenarios[].kind = "push"` | 无请求的定时上报 |
| 忽略注解 | `annotations.ignoreKeys` | 文档注解混排 |

场景列表：

| 场景 | 方向 | 断言要点 |
| --- | --- | --- |
| `getTaskList.request` | c2s | `type=getTaskList`、`ori=ui`、`dest=robot`、`data={}`、无 `status` |
| `getTaskList.reply` | s2c（数组） | `status=0`、`data.tasks` 数组，每个任务含 name/mapInfo/type/timingTime/cleanMode/endAction/cleanArea/surplusTime |
| `uploadTimelyData` | s2c 推送 | taskStatus/power/cleanPower/signal/alarmNotice/curMapId/curPose/curSpeed/hardwarePause 等类型 |
| `uploadCurTaskInfo` | s2c 推送 | id/name/startTime/sumArea/mileage/schedule/pureWater/foulWater/surplusTime/curPose/curSpeed |
| `uploadManualCleanData` | s2c 推送 | times/areas/mileages |

## 5. 验证结果

```bash
python poc/cleanfloor_check.py
```

```text
fixture                                             kind     scenario                      frame    expect  actual  detail
--------------------------------------------------------------------------------------------------------------------------
cleanfloorclient/sender/getTaskList.json            request  getTaskList.request           object   PASS    PASS    ok
cleanfloorserver/reply/getTaskList.json             reply    getTaskList.reply             array    PASS    PASS    ok
cleanfloorserver/time/uploadTimelyData.json         push     uploadTimelyData              object   PASS    PASS    ok
cleanfloorserver/time/uploadCurTaskInfo.json        push     uploadCurTaskInfo             object   PASS    PASS    ok
cleanfloorserver/time/uploadManualCleanData.json    push     uploadManualCleanData         object   PASS    PASS    ok
pair: getTaskList request -> reply                  pair     correlation=type              -        PASS    PASS    ok (weak: no unique id)
cleanfloorserver/reply/getTaskList.json             reply    reply status becomes string   -        FAIL    FAIL    caught: no scenario matched (type='getTaskList')
cleanfloorserver/reply/getTaskList.json             reply    reply task missing name       -        FAIL    FAIL    caught: data: tasks: [0] name: missing, expected string
cleanfloorserver/reply/getTaskList.json             reply    reply tasks is not an array   -        FAIL    FAIL    caught: data: tasks: expected array, got object
cleanfloorclient/sender/getTaskList.json            request  request missing dest          -        FAIL    FAIL    caught: dest: missing
cleanfloorserver/time/uploadTimelyData.json         push     push missing curPose          -        FAIL    FAIL    caught: data: curPose: missing
--------------------------------------------------------------------------------------------------------------------------
positive: 11/11 passed or caught
```

注意：通过的是**扩展后的 cleanfloor 模板**。换成 readme 的 echo 模板，第一道 `correlate()` 就会因为请求里找不到 `reqId` 而失败，5 个样本全部不通过——这说明两个协议必须各自有协议绑定，但可以共用同一个执行引擎。

## 6. 需要协议方确认的问题

1. 失败回复的格式：`status != 0` 时错误信息在 `data`、`数据段` 还是新增的 `errorInfo`？`status` 的取值表是什么？
2. 是否可能并发多个同 `type` 请求？若可能，必须增加 `reqId` 或序号，否则无法正确关联。
3. 回复数组是否可能含多条消息？如果会，需要定义"一帧多消息"的匹配规则（按 `type` 分组？按顺序？）。
4. `ori`/`dest` 是否始终存在？回复是否必须回显？目前回复没有，推送有。
5. `duration` 是否推送周期？单位是毫秒还是秒？mock 是否需要按它定时发送？
6. 样本里的中文注解键是否会真的上线传输？如果是，模板必须忽略；如果不是，夹具应清理。
7. 任务字段的枚举值以哪份为准（`cleanMode` 0–2 还是 1–3）？`endAction` 0–5 还是 1–5？

## 7. 对统一模板的启示

这组实例验证了"角色 + 别名 + 分支"抽象是够用的，但需要把消息模型从"请求-回复 echo"扩展到"命令表 + 方向 + 帧"：

- **命令表**：`type` 是路由键，一个模板可以承载多个接口的场景（`scenarios[]`）；
- **关联可配置且可缺省**：有关联键时强关联，没有时按 type 弱关联并告警；
- **帧层解包**：数组/单对象与语义无关，属于协议绑定；
- **方向维度**：`c2s` / `s2c reply` / `s2c push`，推送不参与请求配对；
- **断言粒度**：`$match` 部分匹配 + `$each` 数组逐元素 + `ignoreKeys` 过滤注解。

这两套协议（readme 案例和 cleanfloor 实例）可以共用一个执行器，各自只维护一份 `protocol` 绑定和场景表。
