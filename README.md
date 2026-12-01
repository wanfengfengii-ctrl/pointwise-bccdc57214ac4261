# 社区艺术中心易读讲义印房

这套工作台把展教馆务的原稿排成可复核、可投印、可按原纸交件的易读讲义。需要 Python 3.11，使用标准库和 SQLite。

## 开始办理

在项目目录运行 `python3 -B -m workbench.app --db printroom.sqlite3 --port 8000`，浏览器打开 `http://127.0.0.1:8000/`。数据库可以重复打开，已保存的稿次、印样、批次、点收和交件会保留。

1. 馆务从活动展教稿抄入有序栏目，设定每行码点数和每页显示行数。每个栏标题以 `# ` 开头。正文如果以 `# ` 或反斜杠开头，在行首加一个反斜杠。
2. 排版员生成校样，逐页查看正文和原栏目、原行。标题可以重复，稿内栏目标识如 `s1`、`s2` 按栏目顺序分配。
3. 复核员打开复核页，按批准冻结所见校样。另一窗口先改稿或纸型时，旧号返回 409，页面提供当前校样入口。
4. 值班员从冻结印样全页投印。工作台先登记原请求，再调用一台本机印机台架。
5. 查看投印批和正常回包的原纸清单。设备拒绝、失答或清单无效时，原请求仍可按批号查询，状态为未确认。
6. 在该批点收页逐张输入实读原纸号。实际浏览器试玩可以把台架已确认清单上的原纸号逐个录入。错批、未确认返回 409，同纸重提只算一次。
7. 对欠页继续点收。全部点齐后提交交件，记下交件号。
8. 领读员翌日在首页输入交件号，查看当时固定的原批、印样、页次、原纸、设备任务及原稿出处。

## 排版与持久规则

输入换行统一成 LF，空串行跳过，其后的源行号保留。行中空格照原样保存。每条源行按 Unicode 码点从左到右独立切分，跨栏目沿用当页剩余行数。栏目顺序、源行顺序和分页均确定。相同归一化原稿与同一纸型复用当前稿次。保存的新有效稿产生新稿次。批准和校样号核对在同一写事务内进行，已冻页及出处可按原号领用。

正常回包按声明页次核对，覆盖全部预期页且每张原纸号唯一，顺序可以与冻结页次不同。点收回执固定首次办理时的结果，当前网页会同时显示最新欠页。交件在写入时检查逐页齐备，固定按页次排序的快照。已交批再次办理会得到原交件号及原快照。

## 公开 HTTP 入口

网页路由返回服务端 HTML。加 `/api` 前缀可读 JSON，POST 使用 UTF-8 JSON 对象。表单和 JSON 使用同一套业务裁决。JSON 的 `width` 和 `height` 为正整数。稿件标识为 1 至 64 个 ASCII 字母、数字、下划线或连字符，印样、批次和交件号为整数。请求正文最大 2 MiB。

| 方法与路径 | 输入 | 成功结果 |
| --- | --- | --- |
| `POST /api/drafts` | `draft_id`, `width`, `height`, `sections`，其中栏目为 `{"title":"展签","text":"正文"}` | 200，有序逐页校样及出处 |
| `GET /api/drafts/{draft_id}/proof` | 稿件标识 | 200，当前校样 |
| `GET /api/drafts/{draft_id}/review` | 稿件标识 | 200，供审看的校样及其编号 |
| `POST /api/drafts/{draft_id}/approve` | `proof_id` | 201，冻结印样及页数 |
| `GET /api/editions/{edition_id}` | 印样号 | 200，冻结印样及有序页 |
| `POST /api/jobs` | `edition_id` | 201，已登记批次。`status` 说明是否已确认 |
| `GET /api/jobs/{batch_id}` | 投印批号 | 200，原请求、状态、正常清单 |
| `GET /api/jobs/{batch_id}/receiving` | 投印批号 | 200，当前实收、欠页和交件状态 |
| `POST /api/jobs/{batch_id}/sheets` | `sheet_id` | 200，首次点收回执 |
| `POST /api/jobs/{batch_id}/deliver` | `{}` | 200，固定交件快照 |
| `GET /api/deliveries/{delivery_id}` | 交件号 | 200，原交件快照 |

空稿与非法尺寸返回 422。未知稿件、印样、批次或交件返回 404。过期校样、错批点纸、未确认批点纸和欠页交件返回 409。欠页交件响应包含 `missing_pages`。

## 编号交件

冻结印样可开办一条编号序列，正式件从 1 连续签发。本工作台采用随册出签（`with_copy`）：首签随编号册投印，已印封签的号始终归原册，正式交件按号依次办理。封签纸面以带标签的十进制整数印有正式件号和原批号。完整约定见 `NUMBERED.md`。

| 方法与路径 | 输入 | 成功结果 |
| --- | --- | --- |
| `POST /api/editions/{edition_id}/numbered` | `{}` | 201 开办序列（已开办则 200 返回原序列），含 `mode` 与各册状态 |
| `GET /api/editions/{edition_id}/numbered` | 印样号 | 200，序列状态：各册 `batch_id`、`formal_number`、在用封签及点收状态、`missing_pages`、`ready`、挡办原因、待换原纸号 |
| `POST /api/jobs` | `edition_id` 加 `numbered: true`（表单为 `1`） | 201，投印编号册并随册印出首签；省略 `numbered` 时照常投普通批 |
| `POST /api/jobs/{batch_id}/numbered/seal` | `{}` | 点齐后出签方式的首次出签入口；随册出签下返回 409 |
| `POST /api/jobs/{batch_id}/numbered/spoil` | `sheet_id` | 200，按实纸号报废本册封签或正文 |
| `POST /api/jobs/{batch_id}/numbered/reprint` | `sheet_id` | 200，按原号原册（正文按原批原页）重出，返回新 `sheet_id`，替纸须重新点收 |
| `POST /api/jobs/{batch_id}/deliver` | `{}` | 200，编号册固定交件记录：`formal_number`、`edition_id`、`batch_id`、`seal_sheet_id` 及按页次排列的实交 `pages` |
| `GET /api/editions/{edition_id}/numbered/{formal_number}` | 印样号、正式件号 | 200，按正式号领取同一条固定交件记录 |

点收作废纸或串册纸、欠页、缺签、越号交件，以及已交后的换件均返回 409。已交册重复提交交件取回已固定记录。普通批与既往交件保持原入口和返回格式。

## 台架与回归

`press.device.DeviceRig` 是单机台架。正常发送有序 `DevicePage`，纸面可观察数据为 `sheet_id` 和 `text`。`load_supply` 可装入具名供纸包，指定包用尽时不会替供。样例可给定逐页事件和回包方式，通过 `advance` 推进任务，`observe_drain` 读取指定设备任务是否还会出纸。未指定原纸的默认供纸使用本次台架的唯一序列。

在平台物化的项目目录运行完整原回归。

```sh
python3 -B check_project.py
```

完整 unittest 发现也可以直接运行。

```sh
python3 -B -m unittest discover -s tests -t . -v
```

演示从 `samples/gallery.json` 读取讲义、纸型和供纸，通过环回 HTTP 办理正常投印、部分点收、欠页拒交、点齐交件及重开查阅。它使用独立临时库，断言失败时退出码非零。

```sh
python3 -B -m samples.demo
```

编号交件演示从 `samples/numbered.json` 读取两册供纸，办理开办序列、随册出签、点收、报废重出、按号交件及按正式号查回实交纸，同样使用独立临时库。

```sh
python3 -B -m samples.numbered_demo
```
