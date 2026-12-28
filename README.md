# Cloudflare-IP-Auto V4.0（中国大陆运营商分组双栈订阅）

项目面向中国大陆用户。IPv4 与 IPv6 分别检测、分别验证，最终按运营商合并为四份双栈订阅。主扫描每 4 小时运行一次；多地区发现作为主扫描的前置阶段运行，发现结果与正式运营商订阅分开保存。另有一个仅手动触发的多地区诊断工作流，不参与定时扫描。Watchdog 每 15 分钟检查正式扫描结果是否超时，必要时补跑。

## 自动更新

- 主扫描：UTC 03:17、07:17、11:17、15:17、19:17、23:17；对应北京时间 11:17、15:17、19:17、23:17、次日 03:17、07:17，每 4 小时一次。
- 自动补偿：Watchdog 每 15 分钟运行一次，以 `output/scan-state.json` 中正式扫描成功完成时间为准；若结果已超过 4 小时 15 分钟、主工作流没有排队或运行中的任务，且最近一次失败不在 1 小时冷却期内，才通过 `workflow_dispatch` 补跑。主扫描完成后，Watchdog 只检查新鲜度，不会因结果发布本身再次启动扫描。
- Watchdog 仅使用仓库自带的 `GITHUB_TOKEN` 和 `actions: write` 权限，不需要 Cloudflare、额外账号或额外密钥。
- Cloudflare IP 网段优先从官方公开 API `https://api.cloudflare.com/client/v4/ips` 获取，并分别解析 `ipv4_cidrs`、`ipv6_cidrs`；API 暂时不可用时回退到官方 IPv4/IPv6 文本列表。之前扫描失败的直接原因是旧文本接口返回 HTTP 403，已改为官方 JSON API 优先。
- CF-IP 主扫描与 EPG 的北京时间 02:17、08:17、14:17、20:17 错开；当前主扫描时间与 EPG 任务至少间隔 1 小时。
- 可在仓库 **Actions → Update Cloudflare IPs (IPv4 + IPv6 China verified) → Run workflow** 手动运行，输入项默认保持 `manual`。
- 工作流先运行测试，测试通过后执行扫描并更新订阅。
- 定时任务在默认分支 `main` 上运行；GitHub Actions 可能因排队略有延迟。

## IPv4 候选来源补充

- IPv4 在 Cloudflare 官方网段采样之外，增加 WeTest 微测网优选 IPv4 页面作为补充候选来源。
- WeTest 页面地址：`https://www.wetest.vip/page/cloudflare/address_v4.html`。抓取失败、页面结构变化或返回空列表时，只记录来源错误，不影响官方网段扫描。
- WeTest 地址必须先通过 Cloudflare 官方 IPv4 CIDR 成员校验；不属于官方网段的地址直接丢弃。通过后仍只是候选种子，必须经过现有 TCP、TLS、HTTP、稳定性复测、下载测速及中国大陆运营商验证。
- WeTest 与官方网段候选去重；补充地址占用现有候选总上限，不额外放大每轮扫描规模。候选来源统计写入 `output/summary.json`，包括候选数、HTTP 初筛通过数、进入稳定性复测数、稳定性通过数及 CU+CM 合格数。
- WeTest 页面显示的运营商、延迟、速度和数据中心信息仅作为来源参考，不作为本项目的合格证明；地区订阅标签继续以中国大陆探针观测到的 Cloudflare colo 结果为准。

## IPv4 候选来源补充（CFnew）

- 增加 byJoey/cfnew-panel 的 preferred-catalog IPv4 地址作为候选种子，并保留上游 colo 提示用于探测排队。
- 来源：`https://raw.githubusercontent.com/byJoey/cfnew-panel/preferred-data/preferred-catalog.json` 的 `defaultIpv4` 字段。
- 上游地址先经过 Cloudflare 官方 IPv4 CIDR 校验；不在官方网段内的地址直接拒绝。colo/运营商信息只用于候选排序，不代表本项目实测合格。
- CFnew 来源失败时仅记录错误，不影响官方网段扫描和 WeTest 来源。

## IPv6 候选来源补充

- 增加 byJoey/cfnew-panel 发布的 preferred-catalog IPv6 地址作为候选发现来源，并保留其运营商/colo 提示用于探测排序。来源项目：[byJoey/cfnew-panel](https://github.com/byJoey/cfnew-panel)。这些数据仅作候选，不代表本项目实测结果，也不绕过 Cloudflare 官方网段校验及对应运营商的独立准入规则。

## 国内运营商验证规则

- 电信（CT）、联通（CU）、移动（CM）分别独立判断是否合格。
- 某运营商至少需要 2 个不同的中国大陆探针 HTTPS 验证成功，且该运营商 TCP RTT 中位数不超过 300 ms。
- **中国移动（CM）是本仓库主订阅的首要准入网络**。主订阅 `all.txt`、`china-cm.txt` 及普通地区列表以 CM 独立合格为准，不要求 CU 同时通过。
- 中国联通（CU）订阅只收录 CU 独立合格的地址；联通+移动综合订阅只收录同时通过 CU 和 CM 的地址，不要求电信也通过。
- 你提供的本地 IPv4/IPv6 实测数据全部来自中国移动网络。本地种子/网段以 CM 来源记录并优先安排 CM 复测；本地实测记录不会伪装成 Globalping 多探针证明，也不会绕过正式复测门槛。
- IPv4 和 IPv6 分别进行国内探测，不能用 IPv4 的测试结果替代 IPv6，反之亦然。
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

- IPv4：从 Cloudflare 官方 IPv4 网段采样；`104.16.0.0/13`、`104.24.0.0/14`、`172.64.0.0/13` 三个优先网段每段抽样 300 个，其余网段继续常规抽样，全部受 `max_candidates_per_family` 总候选上限约束。通过 TCP/TLS/HTTP 初筛后，每个优先网段最多保留 30 个候选进入稳定性复测，并保留通过初筛的 8 个精确种子地址；`custom_ipv4` 中 8 个 CFData-WEB 地址仍须通过全部筛选。精确种子在国内探测队列中获得独立优先名额，本地测速前缀获得下一优先级，剩余名额用于地区候选和广泛探索。下载测速只参与评分，不替代国内线路验证。Globalping 每个 IP 每轮只选择一家运营商的 1 个探针（1 credit），按联通、移动优先补齐证据，随后补充电信；不同探针的证据跨轮累计。正式合格门槛不变：联通、移动各至少 2 个不同大陆探针成功，TCP RTT 中位数不超过 300 ms，电信仍是额外加分项。该调度将单个候选每轮的测量成本从 3 credits 降至 1 credit，使低余额时能验证更多不同候选，但单个 IP 需要跨多轮逐步补齐运营商证据。IPv4 优先使用额度，最多为 IPv6 预留 2 个单探针测量名额及 1 credit 安全余量；额度不足或额度查询失败时不绕过验证门槛，只使用 7 天内有效的历史探测记录。
- IPv6：以用户本地测速提供的 13 个 `/64` 邻域为主候选池，每轮最多保留 400 个本地网段候选；IPv6 总候选池上限现为 650，额外容量用于保留历史合格地址和更多香港候选，避免旧的 500 条上限过早截断 HKG 发现结果。本地网段来源标记为 CM，并优先安排移动复测。香港优先：主扫描会合并独立多地区引擎最近 36 小时内从香港探针实测 HTTP 200 且返回 `colo=HKG` 的 IPv6 地址；国内探测时优先给 HKG 候选安排验证名额。IPv6 国内探测预算在 HKG 候选充足时约 60% 用于本地测速网段，其他情况下约 75%；预算允许时至少覆盖用户提供的 13 个 `/64` 邻域，并保留 HKG 专项和至少两个广泛探索名额。HKG 专项最多占用 8 个名额，实际数量仍受本轮总预算、可用候选和 Globalping 额度约束。若两个不同的大陆探针均观察到非 HKG POP，则自动取消该地址的香港优先标记。来源标签和香港探针发现只影响候选排序，不代表中国大陆可用；每个地址仍须通过对应运营商独立准入。HostMonit、WeTest、4ce、Termux、BestCFip、CMLiu 等其他来源仅作补充，所有候选仍须通过 Cloudflare 官方 IPv6 CIDR 清单校验。移动、联通和电信各自独立验证；每家运营商至少需要两个不同大陆探针成功且 TCP RTT 中位数不超过 300 ms。历史资格和来源运营商标签均不绕过准入规则。
- GeoIP 仅用于订阅中的地区文字标注，不代表每位用户实际连接到的 Cloudflare 边缘机房。
- Globalping 每轮探针分配受公共额度、Token 额度和探针在线情况影响；不满足验证门槛时宁可不发布。

## 六个地区观察列表

项目按中国大陆探针实际观测到的 Cloudflare colo 输出六个地区文件：香港、台湾、日本、韩国、新加坡和美国。IPv4 与 IPv6 分开生成：

| 地区 | IPv4 文件 | IPv6 文件 |
|---|---|---|
| 香港 | `output/ipv4/regions/hk.txt` | `output/ipv6/regions/hk.txt` |
| 台湾 | `output/ipv4/regions/tw.txt` | `output/ipv6/regions/tw.txt` |
| 日本 | `output/ipv4/regions/jp.txt` | `output/ipv6/regions/jp.txt` |
| 韩国 | `output/ipv4/regions/kr.txt` | `output/ipv6/regions/kr.txt` |
| 新加坡 | `output/ipv4/regions/sg.txt` | `output/ipv6/regions/sg.txt` |
| 美国 | `output/ipv4/regions/us.txt` | `output/ipv6/regions/us.txt` |

- 地区证据必须来自至少两个不同的中国大陆探针观测到对应 Cloudflare colo；GeoIP 国家标签和上游地区标签不能代替实测。
- **香港按运营商分别标注实际路由**：至少 2 个不同大陆探针在对应运营商下实际返回 `colo=HKG`，才计入该运营商的香港列表。移动香港列表要求 CM 独立合格且 CM 观察到 HKG；联通香港列表要求 CU 独立合格且 CU 观察到 HKG；双运营商香港列表要求 CM、CU 均独立合格，并且两家运营商各自观察到 HKG。移动命中 HKG、联通命中 LAX/SJC 时，只归入移动香港列表，不会把移动的香港证据借给联通。
- 对带有 HKG 来源提示的 IPv6 候选，联通首次专项验证优先尝试已确认可用的南宁 AS4837 Globalping 探针；后续仍轮换全国联通探针。该定向尝试使用现有 IPv6 测量预算，不额外增加预算，也不降低独立探针数量要求。
- Cloudflare 使用 Anycast，同一 IP 可能被不同运营商路由到不同边缘机房。地区标签按对应运营商的独立观测计算，不把 CM 的 HKG 次数借给 CU，也不把 CU 的 SJC/LAX 次数用来否定 CM 的 HKG 路由；每份香港列表只要求其对应运营商通过独立准入，严格双运营商香港列表才要求 CM、CU 两边都通过。
- 普通地区文件要求中国移动独立合格，并由移动探针实测到对应 Cloudflare colo；`hk-cu.txt` 要求联通独立合格且联通探针实测 HKG；`hk-dual.txt` 要求移动、联通都合格且两边各自实测 HKG。当前没有足够观测的地区会保留空文件，不用其它国家节点填充冒充。

## 其他文件

- `all.txt`：中国移动主订阅的兼容别名，与 `china-cm.txt` 内容相同；严格双网订阅单独使用 `china-cu-cm.txt`。
- `fast.txt`、`stable.txt`：仅 IPv4 的辅助测速列表，不属于四份正式双栈订阅。
- `output/summary.json`：最近一次扫描时间、候选数量、各运营商合格数量和运行状态。
- `output/ipv4/all.json`、`all.csv`：完整 IPv4 检测数据。
- `output/ipv6/source.json`、`source.txt`：IPv6 候选来源诊断数据，未经验证，不是订阅。
- `output/ipv6/all.json`：完整 IPv6 国内探测结果。
- `output/china-probe/history.json`、`ipv6-history.json`：IPv4、IPv6 独立的国内探测历史。

## 使用方法

1. 选择上方与你的运营商对应的 Raw 订阅地址。
2. 在支持 URL 订阅的客户端中添加。
3. 客户端更新间隔自行设置；仓库每 4 小时生成新数据；若主任务漏触发，Watchdog 会每 15 分钟检查并自动补跑。

## 注意

Cloudflare Anycast 的路由会随时间和地区变化。测试结果是本轮探针环境下的实测结果，不保证所有省份、地区和网络线路的体验完全一致。

## 独立多区域发现引擎（实验阶段）

多地区发现引擎与正式订阅的输出和准入标准隔离。定时扫描由主工作流在每轮运营商扫描前调用 `src.multiregion`；`.github/workflows/multiregion.yml` 仅用于手动诊断，不设 schedule。发现结果写入 `output/multiregion/`，不会直接写入四份正式运营商订阅。候选 IP 不来自第三方优选 IP/订阅清单；香港发现结果只作为新鲜候选回流到主 IPv6 验证池。

### 候选 IP 如何产生

- 工作流：定时发现由 `.github/workflows/update.yml` 在正式扫描前执行；`.github/workflows/multiregion.yml` 仅支持手动触发，避免独立定时任务与正式扫描重复启动。
- `src/bgp_discovery.py` 从 RouteViews 与 RIPE RIS 的原始 BGP 路由观测中提取 Cloudflare AS13335 起源前缀；两套观测结果取并集，双来源都失败时停止发现，不回退到整理好的 IP 清单。
- IP 地址由本项目在 BGP 前缀内部自行生成。每个地址族每个候选池抽样 1,000 个地址，按前缀均匀抽样，避免少数大网段占据候选池；候选池按 6 小时发现周期刷新。IPv6 另有 20% 名额用于学习此前至少两个不同香港探针都返回 `colo=HKG` 的 BGP 前缀，并在这些前缀内部重新生成新地址；前缀证据只影响候选采样，不代表新地址已验证。
- 每个候选保留其 BGP 前缀，结果写入 `candidate-pool.json`、`prefix-stats.json`，可追踪哪些原始路由前缀真正产生了可用地址。
- `prefix-health.json` 记录前缀健康情况。同一前缀中两个不同 IP 多次返回 Cloudflare Error 1034 后，该前缀会被后续新候选池排除。1034 表示该地址受到 Edge IP 限制，不能把它当作普通公共边缘 IP。

### 六地区验证

- 目标地区：香港、台湾、日本、韩国、新加坡、美国。香港是 IPv6 发现的首要目标：此前已由两个不同香港探针确认 HKG 的前缀样本，每轮优先取最多 8 个 IPv6 预算名额中的一半（预算为 20 时通常为 6 个），并且只发往香港探针复核；其余候选继续按 5:1 权重分配地区，保持台湾、日本、韩国、新加坡和美国的探索。若某个 HKG 前缀样本仍在香港 14 天冷却期内，不会改派到其他地区。总体 IPv4/IPv6 比例和两探针复核要求保持不变。
- 本地 GitHub Runner 先做 TCP、证书校验 TLS 和 `/cdn-cgi/trace` HTTP 200 初筛；GitHub Runner 没有可用 IPv6 出站路由，因此不能用本地扫描失败来判定 IPv6 地址无效。
- 每轮区域候选预算优先分配约三分之二给 IPv6，其余给 IPv4；认证模式下最多选择 20 个候选，每个候选只分配一个目标地区，并由两个独立探针复核。匿名模式下每轮最多选择 8 个候选。Token 模式会保留 48 次测量额度给主订阅扫描（主扫描预算上限 36 次，另留 12 次余量），区域扫描只能使用超出预留额度的部分；额度不足时减少候选或跳过区域探测，不会抢占主扫描额度。
- Globalping 只提供六地区测量探针，不提供候选 IP。探针必须对候选地址取得 Cloudflare trace 的 HTTP 200，并解析出与探针地区对应的实际 `colo`，候选才进入该地区的 HTTP 验证列表。
- Cloudflare 使用 Anycast，同一 IP 可以在不同地区被路由到不同 POP。因此同一个 IPv6 地址出现在六个地区文件中并不代表数据重复；应结合每行对应的 `colo` 判断实际边缘位置。
- Globalping 的 IPv6 直连测量存在无有效 HTTP 状态的情况，因此增加可选 RIPE Atlas TLS 证书测量作为补充。它从六个国家中选择带有 `system-ipv6-works` 标签的 IPv6 探针，并用 `www.cloudflare.com` 作为 TLS SNI，验证返回证书的主机名。
- RIPE Atlas 结果只代表 TLS 证书握手通过，不等于 HTTP 200、WebSocket 成功或中国运营商线路合格。它单独写入 `ripe-atlas-ipv6-tls.json` 和 `*-ipv6-tls-only.txt`，绝不混入 HTTP 200 的正式地区列表。
- 若要启用 RIPE Atlas 补充探测，在仓库 **Settings → Secrets and variables → Actions** 添加名为 `RIPE_ATLAS_API_KEY` 的仓库 Secret；该 Key 需要有创建测量权限。未配置时功能会安全跳过，不影响 BGP/Globalping 主流程。API Key 不会写入日志或输出文件。
- Globalping API 按实际探针测量次数计量：Globalping 额度受账户认证状态、实时剩余额度和探针可用性影响；一次探针测量会消耗额度。程序会先查询实际剩余额度，再按保留额度动态计算本轮预算。当前工作流检测到 `GLOBALPING_API_TOKEN` 不可用或认证额度不足时会按安全策略回退匿名模式，并保留 48 次额度给主订阅扫描，因此独立引擎每轮最多只用剩余额度；如果要恢复较高发现速度，请在 Globalping Dashboard 重新生成 Token，并更新仓库 Secret `GLOBALPING_API_TOKEN`。Secret 可以填写原始 Token，也可以带 `Bearer ` 前缀，程序会自动规范化。不要把 Token 粘贴到聊天或提交到仓库。

### 输出文件

- `output/multiregion/hk.txt`、`tw.txt`、`jp.txt`、`kr.txt`、`sg.txt`、`us.txt`：通过 Globalping HTTP 200 与 Cloudflare colo 双重核验的 IP:port 列表。
- `*-ipv4-candidates.txt`、`*-ipv6-candidates.txt`：按地址族分开的 HTTP 验证结果。
- `regional-details.json`：候选 IP、BGP 前缀、探针国家、探针 ASN/网络、Cloudflare colo 和延迟明细；其中香港 HKG IPv6 实测结果会作为新鲜候选回流到主 IPv6 验证队列。
- `candidate-pool.json`：本地从 BGP 前缀生成的原始候选池。
- `prefix-stats.json`、`prefix-health.json`：前缀级成功率、限制错误和自动排除状态。
- `ripe-atlas-ipv6-tls.json`、`hk-ipv6-tls-only.txt` 等：可选 RIPE Atlas IPv6 TLS 证书验证结果，与 HTTP 200 列表严格分开。
- `summary.json`：BGP 来源数量、IPv4/IPv6 候选数、各地区验证数量、错误诊断及当前测量后端状态。

### 独立性的边界

- 当前已经不依赖任何第三方整理的优选 IP 列表；候选地址来自原始 BGP 起源前缀，IP 由本项目本地生成。
- RouteViews 和 RIPE RIS 目前仍是外部原始 BGP 路由观测系统；Globalping 与可选 RIPE Atlas 是外部测量探针网络。它们不是候选 IP 清单来源。
- 若要做到连路由观测和测量基础设施也完全自有，仍需自建 BGP Collector，并在六个地区部署自有 IPv4/IPv6 探针。当前尚未部署这些基础设施。
- 本模块属于发现和验证实验引擎。所有结果都不能绕过主项目现有的中国移动、联通、电信多探针准入门槛；正式订阅保持原有流程不变。


## 当前实现边界与验收口径

为避免把不同阶段的数据混为一谈，请按以下口径理解项目输出：

- **主订阅扫描**：负责 IPv4/IPv6 的候选筛选、TCP/TLS/HTTP、稳定性复测、有限下载测速，以及中国电信（CT）、联通（CU）、移动（CM）的独立探针验证。主订阅以 CM 独立合格为准，CU 订阅以 CU 独立合格为准；`china-cu-cm.txt` 只收录 CU、CM 同时通过的地址。
- **多地区发现阶段**：由主扫描工作流先运行，负责从 RouteViews 与 RIPE RIS 的 AS13335 BGP 起源前缀自行采样，再用本地 TLS/HTTP 与 Globalping 地区探针验证；另有仅手动触发的诊断工作流。发现结果不是正式运营商订阅的替代品。
- **候选数、HTTP 可达数、地区成功记录数、独立 IP 数和订阅文件累计条目数是不同指标**，不能互相替代。`reachable_by_region` 是本轮地区探测成功记录；`region_counts` 是缓存汇总；只有本轮 `verified_ips` 才表示本轮至少通过一个目标地区验证的独立 IP 数。
- **Cloudflare Anycast**：IP 的 GeoIP 国家不代表实际边缘 POP。地区归属以探针实际请求返回的 Cloudflare `colo` 为依据；同一 IP 在不同地区探针下可能被路由到不同 POP。
- **IPv6 证据等级**：本地 Runner 没有可用 IPv6 出站路由时，本地失败不能证明候选 IPv6 不可用。Globalping HTTP 200 与 RIPE Atlas TLS 证书匹配是不同等级的证据；Atlas TLS-only 结果不会进入 HTTP 200 列表或正式运营商订阅。
- **额度保护**：多地区引擎在 Token 模式下保留 48 次 Globalping 测量额度给主订阅扫描；每个地区候选使用两个探针。额度不足时减少候选或跳过探测，不降低主订阅准入门槛。
- **自动补跑**：Watchdog 的 4 小时 15 分钟是触发检查门槛，不代表每次检查都会启动扫描。只在结果过期、没有主扫描运行、且不处于失败冷却期时才派发补跑。
- **尚未实现的完全自有基础设施**：BGP 路由数据仍来自 RouteViews/RIPE RIS，地区测量仍依赖 Globalping（可选 RIPE Atlas）。项目自行生成候选 IP，但尚未自建全球 BGP Collector 和六地区测量探针。因此“独立发现”不等于完全脱离外部路由/测量基础设施。
