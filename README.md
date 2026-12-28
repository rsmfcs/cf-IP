# CF-IP

面向中国大陆网络的 Cloudflare IPv4 / IPv6 候选筛选与运营商订阅项目。项目以中国移动线路为主验证方向，同时独立检测中国联通、中国电信；所有订阅均由本项目的检测结果生成，不把第三方来源的排名或标签直接当作可用证明。

## 订阅

以下文件均为 IPv4 + IPv6 双栈：

| 订阅 | 收录条件 | 地址 |
|---|---|---|
| 中国移动 | 移动独立合格 | [china-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cm.txt) |
| 中国联通 | 联通独立合格 | [china-cu.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu.txt) |
| 中国电信 | 电信独立合格 | [china-ct.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-ct.txt) |
| 联通 + 移动 | 联通、移动均独立合格 | [china-cu-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu-cm.txt) |

`all.txt` 是中国移动主订阅的兼容别名。IPv6 使用 `[IPv6]:443` 格式。订阅数量由实际合格结果决定，不按固定数量凑数。

## 检测原则

1. **来源只是候选。** IPv4 候选主要来自 Cloudflare 官方网段，并结合本地测速前缀及少量补充来源；IPv6 候选以用户提供的本地移动测速网段为重点，同时纳入历史合格地址、香港发现结果及其他公开候选源。候选先校验是否属于 Cloudflare 官方地址范围，再进入项目自己的检测流程。
2. **本地移动样本优先。** 用户提供的 IPv4、IPv6 本地测速数据来自中国移动网络。相关地址或前缀会获得更高的候选保留和移动复测优先级，但不会因此自动进入订阅，也不会被当作联通或电信的测试证据。
3. **地址族分开验证。** IPv4 与 IPv6 分别进行连接、稳定性和运营商验证；一种地址族的结果不能替代另一种。
4. **运营商证据不互借。** 移动（CM）、联通（CU）、电信（CT）分别统计。每家运营商至少需要两个不同的大陆探针成功，且该运营商 TCP RTT 中位数不超过 300 ms，才算该运营商合格。双运营商订阅必须同时满足 CM、CU 两套条件。
5. **来源标签不等于路由事实。** 上游提供的运营商、国家或 Cloudflare colo 标签只用于候选排序。地区归属以实际探针请求 Cloudflare 后返回的 colo 为准；GeoIP 仅作近似参考。
6. **宁缺毋滥。** 探针不足、证据过期或质量条件不满足时，不发布为相应运营商的合格节点；不会为了填满列表而放宽门槛。

## 香港节点说明

香港是重点观察地区，但“香港候选”不等于“中国大陆线路已到香港”。

- 多地区发现阶段可从香港探针发起请求，筛选实际返回 HTTP 200 且 Cloudflare colo 为 `HKG` 的地址。
- 该结果只证明该地址曾从香港探针到达 HKG，或其所在 BGP 前缀有相关发现线索；不能证明中国移动、联通或电信也会路由到 HKG。
- 正式香港列表必须由对应大陆运营商的探针独立观测到 HKG，并满足该运营商的质量门槛。移动命中 HKG，不能替联通提供香港证据；联通命中 SJC、LAX 等其他 POP，也不能被标记为联通香港。
- 香港移动、香港联通和香港双运营商列表分别独立生成。双运营商香港列表要求 CM、CU 两边都实际观测到 HKG。
- Cloudflare 使用 Anycast，同一个 IP 在不同运营商、不同探针或不同时间可能到达不同 POP。当前探针覆盖有限，结果不能代表全国所有省份和所有用户线路。

因此，香港 IPv6 是否可用必须看每轮实际运营商探测结果，不能仅凭候选数量、前缀历史或香港探针结果判断。若某运营商没有足够 HKG 证据，对应列表为空是预期的诚实结果，不应用其他 POP 的地址填充。

## 自动更新

- 主扫描每 4 小时运行一次：UTC 03:17、07:17、11:17、15:17、19:17、23:17（北京时间 11:17、15:17、19:17、23:17、次日 03:17、07:17）。
- Watchdog 每 15 分钟检查一次正式扫描完成时间；结果超过 4 小时 15 分钟、没有其他扫描排队或运行、且不在失败冷却期时，才触发补跑。
- 主扫描工作流包含多地区发现阶段，避免另设定时发现任务与正式扫描重叠。多地区工作流仅供手动诊断。
- 工作流先运行单元测试，再执行候选发现、连接和稳定性筛选、运营商探测及订阅发布。重复触发保护会跳过近期已有正式结果的重复请求；被保护机制跳过的运行不代表执行了一轮新扫描。
- 手动运行：GitHub 仓库 → **Actions** → **Update Cloudflare IPs (IPv4 + IPv6 China verified)** → **Run workflow**。需要强制重新扫描时使用 `force` 输入；它不会绕过正在运行的扫描保护。

项目不依赖 Cloudflare Worker 或额外的 Cloudflare 账号来调度。Cloudflare 官方 IP 网段通过公开接口获取，接口异常时使用官方网段文本作为回退。

## 多地区发现

多地区发现与正式运营商订阅是两个不同阶段：

- 从 RouteViews 和 RIPE RIS 获取 Cloudflare AS13335 的 BGP 起源前缀，并由项目在前缀内部自行抽样生成候选 IP。
- 对候选执行本地可完成的连接检查，再使用 Globalping 在香港、台湾、日本、韩国、新加坡、美国等地区进行 HTTPS / Cloudflare colo 验证。
- 香港探针发现的 HKG 地址和前缀信息可以回流到主 IPv6 候选池，但仍须重新通过中国大陆运营商验证。
- WeTest、CFnew、HostMonit、4ce、Termux、BestCFip、IPDB、CMLiu 等公开来源只提供补充候选，不提供本项目的合格结论。
- RouteViews、RIPE RIS 是外部 BGP 路由观测来源；Globalping 是外部测量探针网络。项目自行生成部分候选地址，但目前并未自建全球 BGP Collector 或覆盖六个地区的探针网络。

## 结果文件

| 路径 | 内容 |
|---|---|
| `output/summary.json` | 最近一轮扫描时间、候选数、运营商合格数、失败和预算摘要 |
| `output/scan-state.json` | 正式扫描完成状态，供重复触发保护和 Watchdog 判断 |
| `output/ipv4/`、`output/ipv6/` | 分地址族的候选、检测结果和订阅数据 |
| `output/ipv4/regions/`、`output/ipv6/regions/` | 按大陆探针实际观察到的 Cloudflare colo 归类的地区列表 |
| `output/china-probe/` | 大陆运营商探测历史与资格证据 |
| `output/multiregion/` | BGP 候选池、地区探测明细和多地区发现摘要 |

`output/ipv4/regions/` 与 `output/ipv6/regions/` 中的地区文件是观察结果，不等同于四份正式运营商订阅。香港还提供 `hk-cm.txt`、`hk-cu.txt`、`hk-dual.txt` 等运营商细分文件。

## 使用与限制

1. 复制上方与你的运营商对应的 Raw 订阅地址，添加到支持 URL 订阅的客户端。
2. 客户端更新频率自行设置；仓库按计划生成新结果。
3. `output/summary.json` 是判断最近一轮扫描情况的首要入口。需要确认是否真正扫描，应同时检查 Actions 中的 scan job 是否执行、`scan-state.json` 的完成时间和结果提交；仅有绿色的保护检查或被跳过的 scan job，不代表产生了新结果。

检测结果受 Globalping 额度、在线探针、探针所在城市与 ASN、运营商路由及 Cloudflare Anycast 调度影响。两次不同探针的观测也不等于覆盖全国网络。订阅用于筛选参考，不保证所有地区、所有时段和所有接入网络都获得相同体验。


## 独立的全球志愿者出口实验

全球志愿者出口采集与 Cloudflare 优选扫描完全隔离，不会把 VPN Gate 节点混入 Cloudflare IP 订阅。当前实验模块只采集 VPN Gate 公开 API 的节点元数据，明确将结果标记为“未验证家宽”，不保存 OpenVPN 配置，也不自动建立隧道。

- 模块说明：[`residential/README.md`](residential/README.md)
- 数据采集：每日 UTC 04:23，亦可在 Actions 中手动运行。
- 输出：`residential/data/vpngate-candidates.json`，只包含候选元数据，不代表已验证可连接或已确认住宅属性。
- 后续阶段：ASN/网络类型交叉核验、实际连接与出口 IP 核对、连续可用性测试。完成这些验证前，不发布“已验证家宽”结论。
