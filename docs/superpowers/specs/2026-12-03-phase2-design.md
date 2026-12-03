# 竞价雷达二期设计文档

日期：2026-12-03
状态：待用户审阅
前置：一期设计 `2026-12-02-auction-radar-design.md`（已实施并在 2026-12-03 完成首个真实交易日运行）

## 1. 背景与目标

一期上线后的首个真实交易日（2026-12-03）暴露三个短板：

1. 本机网络对东财 push2 连接级重置 → **发现层全程降级**，当日 8 只全部来自核心池（昨涨停+自选），错过池外竞价异动；
2. 腾讯竞价时段量比字段恒 0 → 量比全走估算口径；
3. 胜率需人工计算 → 系统无复盘与策略验证能力。

二期做三件事（用户已确认范围与默认口径）：

| 功能 | 内容 | 一句话价值 |
|---|---|---|
| F1 复盘基建 | 收盘自动结算 + 胜率统计 + 复盘页 | 让"调参是否更好"可被度量 |
| F2 小信号包 | 题材标签 + 昨板质量加权 + 打板情绪温度计 | 池内排序更聪明，环境风险可见 |
| F3 发现层备用源 | 同花顺强势池作为东财被封时的降级源 | 恢复全市场异动发现 |

**成功标准**：任意交易日 15:05 后复盘页可看当日逐股收益与累计胜率；竞价页每股带题材、顶部有情绪条；东财不可用时发现源灯切到同花顺且强势池股票能进榜。

## 2. 已确认口径（用户定稿，全按默认）

- 结算：买入=当日开盘价（≈竞价匹配价），卖出=收盘价，等权组合；**一字板（开盘即涨停且未开板）标记 unbuyable 单列，不计入胜率**
- 板质量：池加成乘以系数 `0.8 + board_quality × 0.4`（board_quality∈[0,1]，缺省 0.5 → 系数 1.0 与现状一致）；**不新增第五评分维度**
- 题材：**只展示不进评分**
- 复盘页本期只做数字卡片，不做收益曲线图表
- 同花顺为发现层备源（东财主）；明早竞价窗口验证实时性后可调整主备

## 3. 功能设计

### F1 收盘结算 + 胜率统计

**调度**：`phase_for` 增加 `settle` 相位——交易日且 15:05:00 ≤ t 且当日未结算 → `settle`；执行失败每 5s 重试至 15:30 后放弃（当日无结算则次日 stats 缺该日，日志留痕）。

**结算逻辑 `_do_settle()`**：
1. `store.get_final(today)` 无记录 → 跳过并标记完成；
2. `fetch_batch(榜单 codes)` 取收盘快照（15:05 行情已定版）；
3. 逐股：`open`(买入)、`close`(卖出)、`high`；`ret_pct = (close/open-1)*100`；
   - `unbuyable`：`open == limit_up 且 low >= limit_up`（用腾讯字段 limit_up/low 判定一字）；
   - `limit_touch`：`close >= limit_up × 0.998`（收盘触板）；
4. 组合统计：剔除 unbuyable 后等权平均 `ret_pct`、胜率（`ret_pct > 0` 占比）；
5. 存 `settle` 表。

**存储**：`settle(date TEXT PRIMARY KEY, ts TEXT NOT NULL, payload TEXT NOT NULL)`——payload 含 `rows`（逐股）与 `summary`（当日组合统计）。

**`Store.get_stats()` 聚合**（跨全部 settle 记录）：`days`（结算天数）、`total`/`win`/`win_rate`（剔除一字板）、`avg_ret`、`cum_ret`（各日等权收益简单累加）、`limit_touch_rate`、`best`/`worst`（单日）、`unbuyable_count`。

**API**：`GET /api/settle?date=`（缺省当日，404 语义同 final）、`GET /api/stats`。

**前端**：顶部分组 tab 增加"复盘"（与全部强势/涨停池/板块并列不合适——复盘是独立视图，改为页面级切换：标题行加「实时 / 复盘」segment）。复盘视图 = 日期下拉（settle_dates）+ 当日明细表（股票/买入/卖出/收益/触板/一字板标记/池）+ 累计统计卡片行（胜率、平均收益、累计、触板率、样本天数）。

### F2 题材 + 板质量 + 温度计

**数据源扩展**（全部复用 a-stock-data skill 现成端点）：
- `zt_pool` 升级为 `zt_pool_detail(date) -> {code: {...原始行}}`，原始行含 `fund`(封板资金,元)、`zbc`(炸板次数)、`fbt`(首次封板时间 HHMMSS)、`lbc`(连板数)；旧 `zt_pool` 保留为其上的薄映射（现调用方 scheduler 用新接口）。
- 新增 `em_zb_pool(date)`（炸板池，skill §8.1 getTopicZBPool）→ 计算情绪：`break_rate = zb/(zt+zb)*100`、`max_height = max(lbc)`、`ladder {板数:家数}`。
- 新增 `sources/ths.py::ths_limit_reason(date) -> {code: {"reason", "board_type", "seal_rate"}}`（skill §8.2 同花顺涨停揭秘）。

**板质量分 `board_quality(row) ∈ [0,1]`**（纯函数）：
- 封板时间：`fbt ≤ 09:35 → 1.0`，线性衰减至 `14:30 后 → 0.2`；
- 炸板次数：`zbc == 0 → 1.0`，每炸一次 -0.25（下限 0）；
- 封板资金：`fund ≥ 5e8 → 1.0`，`< 5e7 → 0.2`，之间对数线性；
- 三项加权 `0.4×时间 + 0.35×炸板 + 0.25×资金`。缺字段的涨停池行（如昨日数据不全）→ 0.5。

**评分接入**：`score_row` 的池加成 `pool_s` 乘以 `0.8 + board_quality×0.4`（preload 组装时算好存 `preload[code]["board_quality"]`，经 QuoteRow 的 `board_quality` 字段透传到评分；缺省 0.5 时行为与一期完全一致——回归保障）。

**QuoteRow 契约扩展**（向后兼容，均为可选字段）：`reason: str|None`（题材）、`board_quality: float`（缺省 0.5）。

**预载 `_do_preload` 增加**：`zt_pool_detail` + 板质量计算 + `ths_limit_reason`（题材；接口失败不阻塞预载，reason 置 None）+ 情绪（`em_zt_pool`+`em_zb_pool` 聚合；失败置 None）。preload 顶层新增 `"sentiment"` 与 `"_meta"`（不参与股票遍历，键名加下划线前缀区分）。

**前端**：RankTable 股票名称下方灰色小字 `reason`（无则不显示）；StatusBar 下方情绪条：`昨日炸板率 X% · 最高 N 板`，颜色 `>40% 红 / >25% 黄 / 其余绿`；数据经 `/api/live` 的 `sentiment` 字段下发（LiveState 增加 `sentiment`，preload 时写入）。

### F3 发现层备用源（同花顺强势池）

**`sources/ths.py::ths_hot(date=None) -> list[sweep行]`**（skill §3.1 同花顺热点端点）：
- 原始行含 `code/name/zhangfu(涨幅%)/chengjiaoe(成交额)`；转换为 sweep 兼容行：`{code, name, gap_pct: zhangfu, amount: chengjiaoe, price: None→0, prev_close: 0, vol_ratio: None, float_mcap: None}`；
- `prev_close=0`/`vol_ratio=None` 均走 collector 现有回退链（preload 昨收 + 竞价额估算量比）——**注意**：ths_hot 的 chengjiaoe 在竞价时段若为竞价匹配额则估算链可用，若为 0 则量比缺失会被过滤，此行为明早实测确认。

**降级逻辑（`_sweep_loop` 重构）**：
- 东财连续失败 ≥2 次 → 当轮改拉 `ths_hot()` 成功则作为发现层数据（`health.discovery="ths"`）；东财下一轮仍会先尝试（每轮先东财后同花顺的顺序固定，东财成功即 `discovery="eastmoney"`）；两者皆败 → 沿用旧 sweep（若有）+ `discovery="fail"`。
- `_em_fail` 语义调整为"东财连续失败次数"，同花顺失败计数独立。

**Spike（今天，盘中即可）**：真跑 `ths_hot()`/`ths_limit_reason()`/`em_zb_pool()` 验证可用性并录 fixture 到 `tests/fixtures/`；**明早 9:20–9:25 验证**同花顺强势池在竞价时段的字段实时性（涨幅/成交额是否变动），结论追加到 `docs/m0-findings.md` 并决定主备顺序。

## 4. 接口变更汇总

| 端点/契约 | 变更 |
|---|---|
| `GET /api/live` | 新增 `sentiment` 字段；rows 内新增 `reason`（`board_quality` 不下发前端，仅评分内部） |
| `GET /api/settle?date=` | 新增 |
| `GET /api/stats` | 新增 |
| `/api/final`、`/api/settings` 等 | 不变 |
| QuoteRow | 新增可选 `reason`、`board_quality` |

## 5. 错误处理

- 结算取数失败：重试至 15:30；失败当日无 settle 记录，`/api/stats` 自动跳过该日；
- 题材/情绪接口失败：不阻塞预载（reason=None / sentiment=None，前端不渲染对应元素，日志 warning）；
- 同花顺失败：`discovery="fail"`，沿用旧 sweep 数据 + stale 语义不变（沿用现有 sweep 陈旧判定）；
- 一字板判定依赖腾讯 `limit_up` 字段，缺失时 `unbuyable=False` 并记 `limit_missing` 标记。

## 6. 测试与验证

- 单测（TDD，注入式/fixture）：结算口径（一字板/触板/等权/胜率）、`get_stats` 聚合、`board_quality` 边界（早封零炸大单=高分、尾封多炸=低分）、评分乘数回归（board_quality=0.5 时与一期分数完全一致）、ths 解析（fixture）、降级切换（东财连续败→ths、恢复切回）、`phase_for` 的 settle 相位边界（15:04:59/15:05:00/已结算）
- 联调：`/api/settle` `/api/stats` TestClient；复盘页渲染
- 真盘：今天 15:05 后结算真实跑一次；明早 9:20 验证题材/情绪条/发现源切换
- 全量后端 suite + 前端 build/vitest 绿

## 7. 范围外

微信推送（通道未决，另行设计）、NAS 部署验收、收益曲线图表、题材进评分、盘中跟踪、历史回测。
