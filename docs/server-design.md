# WebSocket Mock 服务端（PySide6）设计说明

与 [ws_mock_client](../ws_mock_client) 对应：监听端口、等待多个客户端连接，支持**主动发送**、**按 type 自定义回复**、**定时发送**，界面布局与客户端一致（菜单栏 / 三个 Tab / Postman 式报文面板）。

![服务端主界面](images/server-main.png)

## 1. 功能

| 功能 | 说明 |
| --- | --- |
| 监听 | 菜单「服务 → 开始/停止监听」或工具栏按钮；可设置监听 IP 与端口（默认 `0.0.0.0:9001`） |
| 多客户端 | 每个连接分配 `c1`、`c2`…，工具栏「发送目标」可选择「全部客户端」或某个客户端 |
| 主动发送 | Sender Tab 新建报文，多选后「发送所选」，发送到当前选中的目标（全部或单个客户端） |
| 自动回复 | Reply Tab 新建应答模板，按入站报文的 `type`/`instruct` 匹配，自动回复给**发起请求的客户端** |
| 定时发送 | Timer Tab 每条独立间隔，到点按当前目标发送；未监听时暂停，恢复监听后继续 |
| 报文面板 | 方向、来源、type、关联键、结果、摘要；摘要带客户端标签；选中看完整 JSON；过滤/清空/导出 JSONL |

## 2. 启动

```powershell
run_server.bat
# 或
.venv\Scripts\python.exe -m ws_mock_server
```

没有工作区也可以直接监听和收发；新建/打开工作区后即可管理 `sender` / `reply` / `timer` 条目。

## 3. 工作区

与客户端完全相同的目录约定，可共用工作区或各自独立：

```text
<workspace>/
  workspace.json
  sender/*.json    # 主动发送（广播或选定客户端）
  reply/*.json     # 自动回复模板
  timer/*.json     # 定时发送
```

`workspace.json` 里的 `connection.host` / `connection.port` 在服务端用作**监听地址**：

```json
{
  "connection": { "host": "0.0.0.0", "port": 9001, "path": "/" },
  "ui": { "autoReplyEnabled": true, "lastTab": "sender" },
  "items": {
    "reply": { "getTaskList.json": { "enabled": true, "delayMs": 0, "echo": ["id"] } },
    "timer": { "uploadTimelyData.json": { "intervalMs": 1000, "enabled": false } }
  }
}
```

- 新建工作区默认监听 `0.0.0.0:9001`（`%APPDATA%` 下保存的默认监听地址优先）。
- 设置监听地址会同时写入当前工作区并作为下次新建工作区的默认值。
- 程序级设置（最近工作区、窗口大小、默认监听地址）存放在 `QSettings` 的 `ws-mock-server` 配置中。

## 4. 自动回复规则

与客户端自动应答规则一致，但回复目标固定为**触发它的那个客户端**：

1. 收到文本 JSON（数组逐元素处理），含 `type` 或 `instruct`；
2. 不含 `result`/`status`（回复报文不再触发回复），避免循环；
3. `reply` 目录存在启用条目且 `type` 匹配（多个匹配取文件名排序第一个并告警）；
4. 支持 `${reqId}`、`${id}`、`${type}`、`${data.xxx}` 占位符，整串占位符保留类型；
5. `echo` 列表中的键若在模板里存在且为空值，用入站值回填；
6. 支持 `delayMs`（0–5000ms）延迟；
7. 同一客户端 + 同一规则 + 同一关联值 1 秒内去重，全局 5 秒内最多 100 次。

示例：

```json
// reply/getTaskList.json，echo: ["id"]
{ "type": "getTaskList", "status": 0, "id": "", "data": {} }
```

客户端发来 `{"type":"getTaskList","id":"srv-1","data":{}}` 时，服务端自动向该客户端回复 `id` 为 `srv-1` 的 JSON。

## 5. 定时发送

- 间隔优先级：`workspace.json` 的 `items.timer.<name>.intervalMs` → 报文顶层 `duration` → 1000 ms；最小 50 ms；
- 每条 timer 独立 QTimer，可单独启动/停止，也支持「全部启动/全部停止」；
- 发送目标取工具栏当前选择（全部客户端或指定客户端）；没有可用客户端时本次跳过；
- 未监听时定时器暂停，开始监听后恢复；
- 启动状态持久化到 `workspace.json`。

## 6. 主动发送

- Sender Tab 中的条目即主动推送报文，内容为 JSON 文件原文；
- 多选「发送所选」按列表顺序发送；
- 工具栏「发送目标」下拉框列出全部已连接客户端，可切换为单个客户端定向发送；
- 新客户端连接/断开时自动刷新下拉框，若目标客户端断开则回退为「全部客户端」；
- 日志摘要前缀 `[客户端标签]`，便于区分多客户端流量。

## 7. 测试

```powershell
.venv\Scripts\python.exe -m pytest -q
```

服务端相关用例：

- `tests/test_ws_server.py`：监听、接收、定向/广播发送、停止关闭客户端、无客户端发送失败；
- `tests/test_server_autoreply.py`：按客户端回复、去重按客户端隔离、回复报文跳过、占位符类型保持；
- `tests/test_server_controller.py`：监听 → 客户端连接 → 主动发送 → 自动回复 → 定时发送全链路；
- `tests/test_server_ui_smoke.py`：服务端主窗口/三 Tab/条目加载。

## 8. 与客户端联调

终端 1（服务端）：

```powershell
run_server.bat
```

或 `.venv\Scripts\python.exe -m ws_mock_server`，在界面中点击「开始监听」（默认 `0.0.0.0:9001`）。

终端 2（客户端）：

```powershell
run_client.bat
```

客户端设置目标 `127.0.0.1:9001` 并连接；服务端工具栏「发送目标」会出现该客户端，可测试：
- 客户端发 `getTaskList` → 服务端自动回复；
- 服务端 Sender 主动发 `notify` → 客户端收到；
- 服务端启动 Timer → 客户端按间隔收到定时消息。

## 9. 模块结构

```text
ws_mock_server/
  app.py / __main__.py       # QApplication 入口
  config.py                  # 服务端 QSettings、默认监听地址
  controller.py              # 监听、客户端、条目、自动回复、定时、日志编排
  services/
    ws_server.py             # QWebSocketServer 封装：监听/多客户端/定向与广播
    autoreply.py             # 按客户端自动回复
  ui/
    main_window.py           # 菜单、工具栏、发送目标、三个 Tab、状态栏
    settings_dialog.py       # 监听 IP/端口
```

复用的客户端模块：`ws_mock_client.services.workspace`（工作区读写与文件监听）、`ws_mock_client.services.timers`、`ws_mock_client.services.log`、`ws_mock_client.services.workspace.ItemRef`、`ws_mock_client.models.item_model`、`ws_mock_client.jsonutil`，以及界面组件 `ws_mock_client.ui.item_dialog` / `item_tab` / `message_panel` / `widgets` 和样式表 `ws_mock_client/resources/app.qss`。
