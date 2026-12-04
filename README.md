# Cloudflare-IP-Auto V4.0（中国大陆运营商分组双栈订阅）

项目面向中国大陆用户。IPv4 与 IPv6 分别检测、分别验证，最终按运营商合并为四份双栈订阅。主扫描保持每 4 小时一次；另设每小时运行的 Watchdog 检查结果是否超时，主扫描漏触发时自动补跑。

## 自动更新

- 主扫描：UTC 03:17、07:17、11:17、15:17、19:17、23:17；对应北京时间 11:17、15:17、19:17、23:17、次日 03:17、07:17，每 4 小时一次。
- 自动补偿：Watchdog 每小时 UTC 第 47 分钟运行，检查 `output/summary.json` 最近一次发布；若结果已超过 3 小时 45 分钟且主工作流没有正在运行，就通过 `workflow_dispatch` 自动补跑。主扫描正常完成时，Watchdog 只做检查，不重复扫描。
- GitHub Watchdog 使用仓库自带的 `GITHUB_TOKEN` 和 `actions: write` 权限，负责 GitHub 内部补偿。
- 独立 Cloudflare Watchdog：仓库根目录的 `cloudflare-worker.js` 可部署为 Cloudflare Worker，每小时 UTC 第 57 分钟检查 GitHub Actions。若没有正在运行的任务，且最近 4 小时没有成功扫描，则通过 GitHub `workflow_dispatch` 补跑；最近 1 小时刚失败时暂缓重试。
- Cloudflare Worker 需要配置 Secret `GH_TOKEN`（Fine-grained PAT，授予本仓库 Actions: Read and write）。它与 GitHub Actions 定时器相互独立；部署步骤见下方“Cloudflare 外部补偿”。
- CF-IP 主扫描与 EPG 的北京时间 02:17、08:17、14:17、20:17 错开，至少间隔 1 小时。
- 可在仓库 **Actions → Update Cloudflare IPs (IPv4 + IPv6 China verified) → Run workflow** 手动运行，输入项默认保持 `manual`。
- 工作流先运行测试，测试通过后执行扫描并更新订阅。
- 定时任务在默认分支 `main` 上运行；GitHub Actions 可能因排队略有延迟。

## Cloudflare 外部补偿

GitHub Actions 的 schedule 事件可能延迟或漏触发，因此增加独立于 GitHub 定时器的 Cloudflare Worker：

1. 在 Cloudflare **Workers & Pages** 创建 Worker，名称建议为 `cf-ip-external-watchdog`。
2. 将仓库根目录 `cloudflare-worker.js` 的完整内容粘贴到 Worker 编辑器并部署。
3. 在 Worker **Settings → Variables and Secrets** 中添加 Secret：名称 `GH_TOKEN`，值使用有权访问本仓库 Actions 的 Fine-grained Personal Access Token（Repository access 选择 `rsmfcs/cf-IP`，Repository permissions 中 Actions 设为 **Read and write**）。
4. 在 **Settings → Triggers → Cron Triggers** 添加 `57 * * * *`（UTC）。
5. 访问 Worker 默认地址，确认返回 JSON 中 `token_configured` 为 `true`，`cron` 为 `57 * * * * UTC`。

Worker 每小时检查一次；最近 4 小时内有成功扫描或已有扫描正在运行时不触发。若最近 1 小时刚失败，则等下一轮检查，避免连续重试。API 无法读取运行记录时会停止并报错，不会盲目重复触发。

## 国内运营商验证规则

- 电信（CT）、联通（CU）、移动（CM）分别独立判断是否合格。
- 某运营商至少需要 2 个不同的中国大陆探针 HTTPS 验证成功，且该运营商 TCP RTT 中位数不超过 300 ms。
- IPv4 和 IPv6 分别进行国内探测，不能用 IPv4 的测试结果替代 IPv6，反之亦然。
- 某个运营商的订阅只收录通过该运营商验证的地址；联通+移动综合订阅只收录同时通过 CU 和 CM 的地址，不要求电信也通过。
- 同一 IP 可以同时出现在多份订阅中。订阅不按固定 20/50/100/200 数量截断，实际有多少合格地址就发布多少。
- 探针不足、数据过期或测试失败的 IP 不进入相应订阅。某轮没有合格地址时，对应订阅清空，不沿用未经本轮有效验证的旧地址。

## 四份正式订阅（IPv4 + IPv6）

| 订阅 | 准入条件 | Raw 地址 |
|---|---|---|
| 中国电信 | CT 单网合格 | [china-ct.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-ct.txt) |
| 中国联通 | CU 单网合格 | [china-cu.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu.txt) |
| 中国移动 | CM 单网合格 | [china-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cm.txt) |
| 联通 + 移动 | CU、CM 同时合格 | [china-cu-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu-cm.txt) |

四份文件均同时包含通过对应门槛的 IPv4 和 IPv6。IPv6 节点使用标准方括号格式，例如 `[2606:4700::1]:443#美国`。

## 检测与数据说明

- IPv4：从 Cloudflare 官方 IPv4 网段采样；`104.16.0.0/13`、`104.24.0.0/14`、`172.64.0.0/13` 三个优先网段每段抽样 300 个，其余网段继续常规抽样，全部受 `max_candidates_per_family` 总候选上限约束。通过 TCP/TLS/HTTP 初筛后，每个优先网段最多保留 30 个候选进入稳定性复测，并保留通过初筛的 8 个精确种子地址；这些候选不再被 GeoIP 地区筛选提前剔除。`custom_ipv4` 当前包含 8 个 CFData-WEB 导入地址（用户本机测速反馈每个地址下载速度均不低于 0.5 MB/s），精确种子和优先网段候选优先占用最多 50 个下载测速名额，其余通过稳定性复测的候选按初步评分补足名额；因此并非每个候选每轮都会执行下载测速。下载测速只参与评分，不替代国内线路验证。中国大陆探测队列按“8 个精确种子 → 三个优先网段 → 普通候选”排序，并优先轮测尚无近期记录或最久未测的地址。Globalping 额度动态分配：IPv4 预留至少一份 IPv6 测量额度和少量安全余量，IPv6 再使用剩余额度；额度不足或额度查询失败时不绕过验证门槛，只使用 7 天内有效的历史探测记录。所有候选仍须满足 TCP 443、TLS、HTTP、稳定性和中国大陆运营商准入标准；额外候选不会因本机测速、CFData-WEB 的地区或丢包标记直接进入订阅。
- IPv6：汇总 HostMonit、WeTest、CMLiu 等候选源，并通过 Cloudflare 官方 IPv6 CIDR 清单校验；候选源本身不代表可用，必须再通过 Globalping 国内 IPv6 实测。
- GeoIP 仅用于订阅中的地区文字标注，不代表每位用户实际连接到的 Cloudflare 边缘机房。
- Globalping 每轮探针分配受公共额度、Token 额度和探针在线情况影响；不满足验证门槛时宁可不发布。

## 其他文件

- `all.txt`：联通+移动双网订阅的兼容别名，与 `china-cu-cm.txt` 内容相同。
- `fast.txt`、`stable.txt`：仅 IPv4 的辅助测速列表，不属于四份正式双栈订阅。
- `output/summary.json`：最近一次扫描时间、候选数量、各运营商合格数量和运行状态。
- `output/ipv4/all.json`、`all.csv`：完整 IPv4 检测数据。
- `output/ipv6/source.json`、`source.txt`：IPv6 候选来源诊断数据，未经验证，不是订阅。
- `output/ipv6/all.json`：完整 IPv6 国内探测结果。
- `output/china-probe/history.json`、`ipv6-history.json`：IPv4、IPv6 独立的国内探测历史。

## 使用方法

1. 选择上方与你的运营商对应的 Raw 订阅地址。
2. 在支持 URL 订阅的客户端中添加。
3. 客户端更新间隔自行设置；仓库每 4 小时生成新数据；若主任务漏触发，Watchdog 会按小时检查并自动补跑。

## 注意

Cloudflare Anycast 的路由会随时间和地区变化。测试结果是本轮探针环境下的实测结果，不保证所有省份、地区和网络线路的体验完全一致。