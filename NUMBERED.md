# 编号交件办理约定

编号交件沿用 README 中的冻结印样、正文页次和单面台架。每条序列只用一种出签方式，实现任一种即可。随册出签时，首签随编号册投印，正文未点齐时也可点收封签，正式交件按签上的号码办理。点齐后出签时，值班员可为任一已点齐的编号册申请下一号。一旦为该册出签，待点收、报废待换、正文待换期间都保留该号的归属。普通交件号有独立口径，既往交件照常领取。

封签是可单独点收的一张纸。台架出纸盘可按实纸号读到纸面，正式件号和原批号分别以带标签的十进制整数呈现。已正常确认的实出纸才可作为点收依据。台架失答后的补印和清盘沿用现有工作范围，本次演练使用正常设备回包。

## 办理入口

网页沿用同路径的服务端表单，JSON 路径加 `/api`，输入约定沿用 README。冻结印样页可开办并进入编号序列，序列页可到各册办理，正式号可在序列下查阅。下表使用带前缀的路径。

| 方法和路径 | 输入和结果 |
| --- | --- |
| `POST /api/editions/{edition_id}/numbered` | `{}` 开办该印样的一条序列，返回序列状态。 |
| `GET /api/editions/{edition_id}/numbered` | 查看 `edition_id`、采用的 `mode`（`with_copy` 或 `after_count`）和 `copies`。各册列 `batch_id`、`formal_number`、在用封签的 `sheet_id` 及点收状态、`missing_pages`、`ready`、挡办原因和待换原纸号。未领号时 `formal_number` 为 `null`。 |
| `POST /api/jobs` | 沿用 `edition_id`。显式传 `numbered: true`（表单为 `1`）时投印编号册。省略时照常投印普通批。 |
| `GET /api/jobs/{batch_id}/receiving` | 编号册显示该册当前封签、正文实收、欠页与挡办状态。 |
| `POST /api/jobs/{batch_id}/numbered/seal` | `{}`。采用点齐后出签时，为这册申请首次出签，成功结果含 `formal_number`、`batch_id`、实出 `sheet_id`。该册已点齐且下一号可供该册时才可首次出签。 |
| `POST /api/jobs/{batch_id}/sheets` | 沿用 `sheet_id`，可点收本册正文、封签或重出的在用纸。 |
| `POST /api/jobs/{batch_id}/numbered/spoil` | `sheet_id` 为本册待交的实纸号。报废后该纸不能支持交件，已点收的纸也适用。 |
| `POST /api/jobs/{batch_id}/numbered/reprint` | `sheet_id` 为本册已报废、仍待替换的实纸号。成功时返回新 `sheet_id`。封签沿用原正式号和原批号，正文沿用原批号与原页次。 |
| `POST /api/jobs/{batch_id}/deliver` | 沿用 `{}`。编号册成功时返回固定记录，含 `formal_number`、`edition_id`、`batch_id`、`seal_sheet_id` 和按正文页次排列的 `pages`，每页含实交 `sheet_id`。 |
| `GET /api/editions/{edition_id}/numbered/{formal_number}` | 按正式号领取同一条固定交件记录。 |

`ready` 表示这册此刻可正式交出。拒绝办理时网页应说明挡办原因。点收作废纸或串册纸、封签或正文尚欠、号码尚轮不到本册，以及已交后的换件均返回 409。候补实纸用新纸号重新点收，已交册重复提交交件取回已固定记录。普通批保持原入口和返回格式。

## 现场样例

`samples/numbered.json` 给出同一份两页正文及两册的具名供纸。先办 A 再办 B，A 首轮只点 A01，B 点齐 B01、B02。随册出签时可随每册分别装入首签用纸，B 即使点齐也须等 A 交出。点齐后出签时可先为 B 办 1 号，A 后来点齐也须等 B 交出才能领下一号。

在应先交的册点齐正文和首签后，报废第 2 页和这张封签。交前查看欠页和缺签，尝试点回作废原纸及把另一册的纸拿来点收。用清单中的替纸重出并重新点收，先后交出 1、2 号。按正式号查回实交纸，首册的封签与第 2 页均为换后的纸。重开服务后可用原号核对记录，并从同一批重领。

`python3 -B -m samples.numbered_baseline` 用样例核对普通流程中欠页拒交、齐页签出和台架正文实纸。项目运行清单所登记的原回归和普通演示可继续使用。完成编号交件后，运行核验还应实际检查编号场景，演示从点收走到按正式号查回实交纸。
