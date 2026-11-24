# WebSocket Mock 客户端（PySide6）设计说明

对应 [task1.md](../task1.md)：参考 `example/cleanfloorclient/sender` 的报文，用 Python + Qt 实现 WebSocket mock 客户端；工作区包含 `sender` / `reply` / `timer` 三个目录，支持请求、自动应答、定时发送，并用 Postman 风格的报文面板展示连接与收发。

![客户端主界面](images/client-main.png)

## 1. 功能与需求映射

| task1 需求 | 实现 |
| --- | --- |
| 新建工作区，对应一个文件夹 | 「工作区 → 新建工作区…」选父目录并输入名称，自动创建三个子目录与 `workspace.json` |
| 三个子项 sender / reply / timer | 三个目录，UI 对应三个 Tab；兼容 `replay` / `time` 旧目录名 |
| 每个目录多个 JSON，支持多发多收 | 表格多选「发送所选」；接收任意条文本帧，数组帧逐元素展示 |
| 菜单栏：新建/打开工作区、设置 IP 端口 | 工作区菜单、最近打开、连接菜单、设置对话框（host/port/path/超时/心跳/自动重连） |
| 上部分三个 Tab，`+` 创建测试项 | 每 Tab 工具栏「+ 新建」，弹窗输入 type / data，可编辑完整 JSON 与额外顶层字段 |
| `reply` 作为回复 | **自动应答**：收到请求时按 `type`/`instruct` 匹配 reply JSON 并自动回包 |
| 下部分展示连接状态和通讯报文 | 状态点、URL、收发计数、最后错误、报文表格、完整 JSON 详情、过滤/清空/导出 JSONL |

`reply` 的语义按已确认方案实现为**自动应答**，不是“预期回复校验”。readme 的模板校验、服务端 mock 程序不在本期。

## 2. 技术栈

- Python 3.12（Windows 10/11）
- PySide6 6.8.3（Qt 6.8 LTS）+ `PySide6.QtWebSockets`
- pytest + pytest-qt（仅开发依赖）
- 存储：JSON 文件；应用级设置用 `QSettings`（`%APPDATA%\ws-mock-client`）

QtWebSockets 在 `PySide6-Essentials` 中**不存在**，必须安装完整 `PySide6`（会带 Addons）。`requirements.txt` 已固定为 `PySide6==6.8.3`。

## 3. 安装

### 3.1 pip 源（豆瓣）

用户级配置 `%USERPROFILE%\pip\pip.ini` 已改为：

```ini
[global]
timeout = 60
index-url = https://pypi.doubanio.com/simple
```

> 注意：旧的 `http://pypi.douban.com/simple` 已失效（502 / 连接被拒），同属豆瓣镜像的 `https://pypi.doubanio.com/simple` 可用，且能查到 PySide6 6.8.3 / 6.12.0。

手动设置命令：

```powershell
python -m pip config set global.index-url https://pypi.doubanio.com/simple
```

验证：

```powershell
python -m pip config debug
python -m pip index versions PySide6
```

### 3.2 一键初始化

```powershell
powershell -ExecutionPolicy Bypass -File scripts\bootstrap.ps1
```

脚本会：

1. 用当前 Python 创建 `.venv`（仓库内，避免占满 C 盘）；
2. 设置 `PIP_CONFIG_FILE` 指向仓库内 `pip.ini`（豆瓣源），`TEMP`/`PIP_CACHE_DIR` 指向 `.pip-tmp`；
3. 安装 `requirements.txt` + `dev-requirements.txt`；
4. 验证 `PySide6` 与 `QtWebSockets` 可导入。

如果本机 Python 不在 PATH，可指定：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\bootstrap.ps1 -PythonExe "C:\Path\To\python.exe"
```

## 4. 启动

```powershell
run_client.bat
# 或
.venv\Scripts\python.exe -m ws_mock_client
```

首次启动没有工作区，使用「工作区 → 新建工作区…」。

## 5. 工作区约定

```text
<workspace>/
  workspace.json
  sender/*.json
  reply/*.json
  timer/*.json
```

`workspace.json`：

```json
{
  "schemaVersion": 1,
  "connection": {
    "host": "127.0.0.1",
    "port": 9001,
    "path": "/",
    "autoReconnect": true,
    "connectTimeoutMs": 5000,
    "heartbeatMs": 30000
  },
  "ui": { "lastTab": "sender", "autoScroll": true, "autoReplyEnabled": true, "logLimit": 5000 },
  "items": {
    "reply": { "getTaskList.json": { "enabled": true, "delayMs": 0, "echo": ["reqId", "id"] } },
    "timer": { "uploadTimelyData.json": { "intervalMs": 1000, "enabled": false } }
  }
}
```

- 连接参数按工作区保存；最近工作区、窗口大小存在应用级 `QSettings`。
- `items` 只存 UI 元数据，不污染报文内容。
- 条目 JSON 原样发送，客户端不会自动补 `reqId` / `id`。
- 新建条目默认生成 `{"type": "...", "data": ...}`；「额外字段」可加 `ori`/`dest`/`id`/`status` 等。
- 文件名默认 `{sanitize(type)}.json`，重名追加 `_2`。
- 新建工作区默认从「文档」目录开始；如果所选目录不可写，会提示改用文档目录。只读工作区可以打开查看，但新建/修改条目前会给出只读提示。

## 6. 使用流程

1. **新建/打开工作区**：菜单或最近打开；目录缺失会自动补建。
2. **设置目标地址**：连接 → 设置目标地址，或工具栏「设置」按钮，弹出独立对话框填写 IP、端口、路径、超时、心跳。未打开工作区时也可以先设置，会保存为默认地址，新建工作区时自动套用；打开工作区后修改会写入 `workspace.json`，连接中修改会立即重连。
3. **连接**：工具栏或菜单「连接」；不需要先打开工作区。若还没有目标地址，点击后会先弹出设置对话框，保存后立即连接。状态点灰→黄→绿 / 橙（重连中）。切换工作区时，如果目标地址相同会保持连接，地址不同才断开。
4. **Sender**：`+` 新建请求（type 必填、data 可留空并自动保存为 `{}`、输入时实时校验 JSON，可选额外字段）；多选后「发送所选」；双击编辑。新建文件会写入当前 Tab 对应的 `sender` / `reply` / `timer` 目录。
5. **Reply**：`+` 新建应答模板；勾选「启用自动应答」；设置延迟与回显字段；工具条上有总开关。
6. **Timer**：`+` 新建定时报文；设置间隔；右键或工具栏启动/停止；「全部启动/全部停止」。
7. **观察报文**：下部分表格按时间倒序展示 ↑/↓/●，选中查看 pretty JSON；可按发送/接收/错误过滤，导出 JSONL。

## 7. 自动应答规则

触发条件（全部满足）：

1. 收到文本 JSON（数组则逐元素处理）；
2. 含 `type` 或 `instruct`；
3. 不是回复：不含 `result`/`status`，且关联键（`reqId`/`id`）不在本客户端待回复表中；
4. reply 目录中存在启用条目，其 `type` 与入站一致（多个匹配取文件名排序第一个，并记告警）。

生成回包：

1. 深拷贝 reply JSON；
2. 占位符替换：
   - `${reqId}`、`${id}`、`${type}`、`${instruct}`、`${data.xxx}`；
   - 整个字符串是单个占位符时保留原类型（数字仍是数字），嵌入文本时转字符串；
   - 解析失败放弃发送并记错误，不发送字面量。
3. 回显：条目 `echo` 列表（默认 `["reqId", "id"]`）中的键，若 reply 里存在且值为 `""`/`null`，用入站值填充；**不新增键**。
4. 延迟：`delayMs`（0–5000）经 `QTimer.singleShot` 发送；发送时若已断开则丢弃并记录。
5. 保护：同一规则 + 同一关联值 1 秒内只发一次；全局 5 秒最多 10 条；超出丢弃并告警。

例子（readme 案例 1 风格）：

```json
// sender/getTaskList.json
{ "reqId": "dfee111", "source": "a", "dest": "b", "type": "getTaskList", "data": {} }

// reply/getTaskList.json（echo: ["reqId"]）
{ "reqId": "", "source": "b", "dest": "a", "type": "getTaskList", "result": 0, "data": {} }
```

收到 `{"reqId":"dfee111","type":"getTaskList",...}` 时，回包里的 `reqId` 自动填成 `dfee111`。

## 8. 定时器

- 间隔优先级：`workspace.json` 的 `items.timer.<name>.intervalMs` → 报文顶层 `duration` → 1000 ms；
- 最小 50 ms；
- 每条独立 QTimer，互不影响；
- 断线自动暂停（保留运行标记），重连恢复；
- 启动状态持久化，重开工作区后按上次状态恢复；
- 触发时重新读文件，JSON 解析失败会停止该条目并提示。

## 9. 报文面板

- 状态：连接状态、URL、在线计数、最后错误；
- 列表列：时间、方向、来源（手动/定时/自动应答/系统）、type、关联键、结果、摘要；
- 详情：完整 pretty JSON；二进制帧显示 base64 与长度；
- 关联：发送时登记 `reqId`/`id`（类型严格，`12` ≠ `"12"`）；收到回复标注「对应发送 #N」；
- 数组帧记一条，标注元素数量；
- 日志上限 5000 条，支持清空、过滤、导出 JSONL。

## 10. 测试

```powershell
.venv\Scripts\python.exe -m pytest -q
```

覆盖：

- `tests/test_jsonutil.py`：类型严格相等、路径、占位符、文件名清洗；
- `tests/test_workspace.py`：工作区结构、设置、条目 CRUD、别名目录、非法 JSON；
- `tests/test_ws_service.py`：本地 QWebSocketServer 收发、二进制、断线重连状态；
- `tests/test_autoreply.py`：type 匹配、占位符/回显、禁用、响应跳过、去重/频率；
- `tests/test_timers.py`：周期、启停、暂停恢复、最小间隔；
- `tests/test_controller_integration.py`：连接 → 发送 → 自动应答 → 定时发送全链路；
- `tests/test_ui_smoke.py`：主窗口/三 Tab/条目/离线发送报错。

在 DSH 等受限环境里，pytest 可能需要把临时目录放到工作区：

```powershell
$env:TEMP="$PWD\.pytest-tmp"; $env:TMP=$env:TEMP
.venv\Scripts\python.exe -m pytest -q --basetemp .pytest-tmp\run -p no:cacheprovider
```

## 11. 手工联调

### 11.1 快速起 WebSocket 服务端

只测连接/收发，用 `ping/pong` 服务端：

```powershell
# 收到 "ping" 回 "pong"；收到 {"type":"ping","id":...} 回 {"type":"pong","id":...}
.venv\Scripts\python.exe tools\ping_pong_server.py --port 9001

# 同时每 5 秒发一次 WebSocket 协议层 ping
.venv\Scripts\python.exe tools\ping_pong_server.py --port 9001 --ws-ping-ms 5000
```

也可以用模块方式启动：

```powershell
.venv\Scripts\python.exe -m tools.ping_pong_server --port 9001
```

需要回显 + 定时推送 + 连接后主动发请求时，用：

```powershell
.venv\Scripts\python.exe tools\fake_ws_server.py --port 9001 --push-ms 2000 `
  --request '{"type":"getTaskList","id":"srv-1","data":{}}'
```

`--duration` 可以让服务端到时自动退出（`300`、`300s`、`5m`、`1h` 都支持）：

```powershell
# 持续运行 5 分钟后自动停止
.venv\Scripts\python.exe tools\fake_ws_server.py --port 9001 --push-ms 2000 --duration 5m
```

### 11.2 完整演示

终端 1（服务端，任选上面一个）：

```powershell
.venv\Scripts\python.exe tools\ping_pong_server.py --port 9001
```

终端 2：生成演示工作区并启动客户端：

```powershell
.venv\Scripts\python.exe tools\make_demo_workspace.py .pip-tmp\demo-ws --port 9001
run_client.bat
```

在客户端打开 `.pip-tmp\demo-ws`，设置端口 9001，连接后：
- Sender 发送 `getTaskList`，服务端回显；
- 服务端主动发 `getTaskList`，客户端自动回包（`id` 回显）；
- Timer 启动后每 1 秒发 `uploadTimelyData`；
- 下部分面板可看到 ↑/↓ 和关联关系。

## 12. 模块结构

```text
ws_mock_client/
  app.py / __main__.py       # QApplication 入口
  controller.py              # 工作区、连接、发送、定时、自动应答编排
  config.py                  # 常量、QSettings 包装
  jsonutil.py                # 类型严格相等、路径、占位符
  services/
    workspace.py             # 目录/条目/设置、QFileSystemWatcher
    ws.py                    # QWebSocket 单实例状态机、重连、心跳
    timers.py                # 每项 QTimer
    autoreply.py             # 自动应答匹配与生成
    log.py                   # LogModel + 过滤代理
  models/
    item_model.py            # 条目表模型
  ui/
    main_window.py           # 菜单、工具栏、三 Tab、状态栏
    item_tab.py              # 条目表格/预览/右键菜单
    item_dialog.py           # 新建/编辑弹窗
    settings_dialog.py       # 目标地址
    message_panel.py         # 报文面板
    widgets.py               # 状态点
  resources/app.qss          # 主题
```

## 13. 已知限制与后续

- 只支持 `ws://`，没有认证头/代理设置；`wss` 可在 `SettingsDialog` 增加开关后由 QUrl 直接支持。
- 自动应答只按 type 匹配，没有规则优先级/正则；多匹配只看第一个并告警。
- 暂不支持“预期回复校验”（readme 模板）和服务端 mock 程序。
- 编辑条目不支持改文件名（新建时可改）；改名可用资源管理器后刷新。
- 日志只在内存，退出不保留；需要留档用「导出 JSONL」。
- 未做 PyInstaller 打包，依赖 `.venv` 启动。

## 14. 故障排查

| 现象 | 处理 |
| --- | --- |
| `pip install` 找不到 PySide6 | 确认 `pip config debug` 里 index-url 是 `https://pypi.doubanio.com/simple`；旧 `pypi.douban.com` 已失效 |
| 豆瓣源不可达 | 临时用 `-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| `ModuleNotFoundError: PySide6.QtWebSockets` | 安装完整 `PySide6==6.8.3`，不是仅 Essentials |
| 连接一直“重连中” | 检查 host/port/path、服务端是否监听、防火墙；看“最后错误”与日志 |
| 创建/写入工作区提示拒绝访问 | 不要选 `C:\Program Files`、`C:\Windows` 等受保护目录；新建时会提示改用「文档」。也可检查文件夹/JSON 文件的只读属性，或从普通 cmd 运行 `run_client.bat`（避免沙箱/管理员权限混用） |
| 中文显示异常 | 系统需有 Microsoft YaHei；Qt 6 会自动使用系统字体 |
| 定时器不发送 | 未连接时会暂停；确认已连接且条目状态为“运行中” |
| 自动应答不回包 | 确认 reply 条目启用、type 一致、报文不含 `result`/`status`、占位符可解析；日志会给出原因 |
