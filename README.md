# 珠海科技学院抢宿舍工具

用于向珠海科技学院迎新系统的宿舍接口发送已登录账号的请求，并根据接口返回的业务码判断结果。

> 仅限在学校允许的范围内，使用本人已授权的账号。请勿绕过登录、验证码、排队、访问控制或学校的其他使用规则。

## 特性

- 使用 HTTP/2 发送表单请求。
- 仅当响应为 HTTP 2xx 且 JSON 中 `resultCode` 为 `0` 时判定成功。
- 首次确认成功后自动停止创建新请求。
- 可查询当前账号可见床位，并直接显示每张床位的 SID。
- Cookie 默认以无回显方式输入，不写入代码或配置文件。
- 可设置并发、请求周期、超时和最大请求次数。

## 环境

- Python 3.9 或更新版本
- 能正常登录珠海科技学院迎新系统的账号

安装依赖：

```powershell
python -m pip install -r requirements.txt
```

## 使用方法

最小运行方式会先提示输入 Cookie，然后询问是否查询床位 SID。直接按回车默认查询；查询完成后会提示输入目标 SID 并继续选宿。输入 `n` 可跳过查询，直接输入 SID：

```powershell
python dorm_request.py
```

Cookie 可在浏览器已登录状态下，从相应请求的 `Cookie` 请求头复制。格式示例：

```text
JSESSIONID=...; token=...
```

不要将 Cookie 提交到 GitHub、截图或发给他人。也不建议通过 `--cookie` 传入，因为命令可能留在终端历史记录中。

### 获取 SID

`SID` 是目标床位对应的 UUID，不是学号、房间号或床位显示名称。推荐直接使用床位查询模式：

```powershell
# 查询当前账号可见的床位，并显示每张床位对应的 SID
python dorm_request.py --list-beds

# 按楼栋和宿舍号筛选，便于定位目标床位
python dorm_request.py --list-beds --building "梅1" --dormitory "413"
```

查询会调用学校的 `dorms.rst` 接口并自动翻页读取完整列表，输出校区、楼栋、宿舍、床位、SID 和状态，例如：

```text
[已选中] 梅园 梅1 413 室 1 号床 | SID: c493c8fe-fdae-4ff8-b6e7-addc9146af15
[可选] 梅园 梅1 413 室 2 号床 | SID: bc9d5083-ca98-400b-964f-55aabcb7a683
```

接口中 `status: true` 表示床位已经被选择，`status: false` 表示可选。列表仅展示当前登录账号有权查看的记录。也可以在浏览器登录迎新系统后按 `F12` 打开开发者工具，在“网络”（Network）中找到宿舍相关请求，查看请求参数（Payload/Form Data）中的 `sid` 字段。

请只查看和使用本人账号有权访问的请求，不要在截图、Issue 或提交记录中暴露 SID、Cookie 或其他账号信息。

常用示例：

```powershell
# 限制为最多 60 次请求
python dorm_request.py --sid "你的 SID" --workers 2 --interval 0.4 --attempts 60

# 持续请求，直到成功或手动按 Ctrl+C 停止
python dorm_request.py --sid "你的 SID" --workers 2 --interval 0.4
```

`--interval` 表示整体启动周期；多线程时请求会均匀错开。例如 `--interval 0.4 --workers 2` 时，相邻任务约间隔 0.2 秒启动。`--workers` 的有效范围为 1 到 10，`--interval` 最小为 0.1 秒。

## 成功判断与停止行为

接口即使返回 HTTP 200，也可能表示业务失败。以下响应不会被当作成功：

```json
{"errorMsg":"选宿还未开始","result":null,"resultCode":1}
```

只有以下形式才会输出 `[成功判定]`，并打印“确认选宿成功，停止提交新的请求”：

```json
{"errorMsg":"","result":null,"resultCode":0}
```

并发模式下，成功响应到达前已经发出的少量请求无法撤回；脚本会停止后续调度，不会继续创建新的请求。可通过 `--workers 1` 将在途请求数控制为一个。

使用 `--success-text "文本"` 可以增加一层校验：响应必须同时满足 `resultCode=0`，且包含指定文本。

## 常见响应说明

`{"errorMsg":"当前床铺已经被其他同学锁定，请稍后再试。","result":null,"resultCode":1}` 是选宿高并发时的正常响应，不表示脚本故障、登录失效或 Cookie 错误。

这是后端的并发保护设计：当某位同学正在提交同一床位的选宿操作时，系统会先对该床位施加临时锁，其他同时到达的请求会收到该提示。锁会在前一个操作完成、超时或被释放后解除；若前一个操作最终成功，该床位随后会返回“下手慢了，该床铺已经被其他同学选中了”。

该响应的 `resultCode` 为 `1`，脚本会将其视为未成功并按当前参数继续请求。请保持合理的 `--workers` 和 `--interval`，不要将其误判为需要重新登录或修改 SID。

## 参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--url` | 学校宿舍接口 | 请求地址 |
| `--list-beds` | 关闭 | 查询床位并输出 SID，然后继续选宿 |
| `--beds-url` | 学校床位列表接口 | 查询床位的接口地址 |
| `--campus` | 空 | 按校区查询床位 |
| `--building` | 空 | 按楼栋查询床位 |
| `--dormitory` | 空 | 按宿舍号查询床位 |
| `--bed` | 空 | 按床位号查询床位 |
| `--choose-dorm-status` | 空 | 床位列表接口的 `chooseDormStatus` 参数 |
| `--sid` | 交互输入 | 床位或宿舍记录对应的 SID |
| `--cookie` | 交互输入 | 浏览器 Cookie，不建议作为命令行参数传入 |
| `--workers` | `2` | 并发数，范围 1-10 |
| `--interval` | `0.4` | 请求启动周期（秒），最小 `0.1` |
| `--timeout` | `15` | 单次请求超时（秒） |
| `--attempts` | 不限制 | 最大请求次数；达到上限后退出 |
| `--success-text` | 无 | 成功响应中额外必须出现的文本 |

## 测试

```powershell
python -m unittest -v
```

测试覆盖成功业务码、HTTP 200 的业务失败、非 JSON 响应、额外成功文本校验和床位列表响应解析。
