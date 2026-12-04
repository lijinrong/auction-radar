# 竞价雷达（auction-radar）

每个交易日 9:20–9:25 实时采集 A 股集合竞价数据，按四维标准（高开幅度 / 竞价金额 / 竞价量比 / 昨日涨停池）评分筛选"竞价强势"股票，网页自动刷新展示，9:25:30 定版存档，支持板块分组与历史回看。

- 设计文档：`docs/superpowers/specs/2026-12-02-auction-radar-design.md`
- 实施计划：`docs/superpowers/plans/2026-12-02-auction-radar.md`
- 数据可行性结论：`docs/m0-findings.md`

## 本地开发

```bash
python3.11 -m venv .venv && . .venv/bin/activate   # 3.11+ 均可（Docker 内为 3.12）
pip install -r backend/requirements.txt
uvicorn app.main:app --port 8000 --reload          # 在 backend/ 目录下
cd frontend && npm i && npm run dev                # 前端 dev，已代理 /api → :8000
```

测试：`cd backend && python -m pytest tests/ -q`（覆盖率：`--cov=app --cov-report=term`）

## NAS 部署（绿联 UGOS）

1. 把仓库放到 NAS 可访问目录（或 git clone），在 UGOS 的 Docker/Compose 界面导入 `docker-compose.yml`；
   命令行等价：`docker compose up -d --build`
2. `data/` 目录挂载为卷（SQLite 数据库与交易日历缓存都在里面），容器重启不丢数据；
3. 时区已固定 `Asia/Shanghai`（compose 环境变量 + 镜像 ENV 双保险）；
4. 外网分享：用已有的内网穿透（Oray 等）把 NAS 的 8000 端口映射出去即可，服务无鉴权，仅限自用与好友小范围访问；
5. 验证：`curl http://<NAS>:8000/api/status` 返回 JSON 即正常；交易日早上 9:14 后看日志出现 `preload done`。

## 运维要点

- **东财限流**：全市场发现层每轮约 56 个请求、内置串行 ≥1s 限流。若日志出现 `clist sweep 失败` 连续 3 次以上，
  前端东财健康灯变黄（核心层腾讯不受影响）。持续被封时把 `backend/app/scheduler.py` 的 `SWEEP_PERIOD` 调大到 120；
- **竞价字段口径**：见 `docs/m0-findings.md` 的实测记录与验收清单；
- **数据源健康**：页面右上角两个指示灯，绿=正常、黄=降级、红=失败；黄条"数据滞后"表示本轮采集失败、显示的是上一轮数据。

## 因子研究与回测（research/）

评分因子的依据来自历史回补 + 分桶研究，脚本都在 `scripts/`，产出在 `research/`（原始数据 `research/data/` 不入库）：

```bash
python3 scripts/backfill_history.py          # 回补全市场日K(腾讯/新浪轮换) + 同花顺涨停原因，可断点续跑
python3 scripts/fetch_sectors.py             # 新浪申万二级/概念成分（仅研究用）
python3 scripts/analyze_factors.py 22        # 单因子分桶 → research/factor_report.md
python3 scripts/analyze_gap_types.py 22      # 高开归因(大盘/板块/个股/趋势) → gap_types_report.md
python3 scripts/analyze_theme_ths.py 22      # 题材主线(同花顺口径) → theme_ths_report.md
.venv/bin/python scripts/backtest_scoring.py <旧版scoring.py> 22   # 生产评分代码回测 → backtest_report.md
```

三期评分：主线（所属同花顺题材昨日涨停家数+持续性）/ 昨涨停池（首板最优）/ 趋势（MA20+近5日）/
相对大盘高开（区间中段满分）/ 竞价金额 / 量比；硬过滤新增下降趋势、普涨日弱势、昨日成交额。
大盘基准 = 每轮约 300 只样本股的竞价高开中位；趋势/主线所需的 20 日历史按日缓存在 `daily_cache` 表，
盘后自动补齐，首次部署当天若补不齐则按中性处理。

## 已知边界（本期不做）

盘中跟踪、消息推送、历史回测、多用户/权限、付费数据源。
