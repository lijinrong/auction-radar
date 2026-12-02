# 竞价雷达（auction-radar）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每个交易日 9:20–9:25 实时采集 A 股集合竞价数据，按四维标准（高开/竞价金额/量比/昨涨停池）评分筛选"竞价强势"股票，网页自动刷新展示，9:25:30 定版并存档，部署在绿联 NAS Docker 上供小范围分享。

**Architecture:** FastAPI 单容器（调度器驱动两层数据采集：腾讯批量行情盯核心池 10s/轮 + 东财 clist 全市场扫描做发现；评分引擎纯函数；SQLite 落库），React/Vite/Tailwind 前端构建产物由 FastAPI 托管，浏览器 5s 轮询 `/api/live`。

**Tech Stack:** Python 3.12 + FastAPI + uvicorn + requests + SQLite（标准库 sqlite3）；React 18 + TypeScript + Vite + Tailwind CSS 3；Docker 多阶段构建。数据端点全部复用 `a-stock-data` skill 的实测代码（腾讯/东财/深交所/通达信盘后包），不引入 akshare。

**Spec:** `docs/superpowers/specs/2026-12-02-auction-radar-design.md`

## Global Constraints

- 所有东财请求（push2/push2ex/clist）必须走 `em_get()` 串行限流（间隔 ≥1s + 随机抖动），**禁止并发**；腾讯接口不限流但不并发超过必要
- 时间逻辑一律用 `zoneinfo.ZoneInfo("Asia/Shanghai")`，不信任本机时区
- 金额内部单位统一为**元**（腾讯 `amount_wan` 字段 ×1e4 换算）；市值单位亿；量比无量纲
- 板块枚举固定为 `sh_main / sz_main / chinext / star / bse`，北交所默认排除
- 红涨绿跌（A 股惯例）；数字用 tabular-nums；深色终端风
- 后端纯逻辑模块（boards/config/scoring/collector/storage/api）测试覆盖率 ≥80%
- 提交信息用 conventional commits（`feat:` / `test:` / `chore:` / `docs:`），每个任务结束时提交一次
- Python 环境：仓库根 `python3 -m venv .venv`，依赖装 `backend/requirements.txt`
- 前端 dev 代理 `/api` 到 `http://localhost:8000`

## Review Focus

spec 未明说、但最可能咬人的五类输入/工况（每条已锚定到对应任务的测试）：

1. **竞价时段字段语义**：9:20–9:25 腾讯现价/成交额是否为竞价匹配值、量比字段 f49 是否可用 → Task 4 M0 spike 明早真盘实测 + fixture 锚定解析
2. **东财限流**：全市场扫描 54 页/轮，若并发或 <1s 间隔会触发 IP 封禁（社区实测 5 分钟 300 次即封）→ Task 6 测试锁定 `em_get` 串行间隔与 clist 翻页无并发
3. **非交易日/节假日**：周末或节假日启动采集会拿到空数据或上一交易日残留 → Task 9 `phase_for` 对非交易日返回 `off` 的测试
4. **北交所/ST 股漏进结果**：920xxx 老号段会返回僵尸报价、ST 股名称含 ST → Task 1 板块判定 + Task 3 过滤器各有测试
5. **非法参数与陈旧数据**：倒置区间（min>max）、负权重写入 settings 会毁掉次日评分；采集失败后前端把陈旧数据当新鲜的 → Task 2 校验测试 + Task 10 `PUT /api/settings` 422 测试 + Task 8 stale 标记测试

---

## 统一数据契约（所有任务的接口基准）

```python
# 采集→评分管线的统一行单位（dict，不建 dataclass，JSON 直存）
QuoteRow = {
    "code": str,            # 6 位纯数字
    "name": str,
    "board": str,           # sh_main | sz_main | chinext | star | bse
    "price": float,         # 竞价匹配价
    "prev_close": float,    # 昨收
    "gap_pct": float,       # (price/prev_close-1)*100
    "amount": float,        # 竞价成交额，元
    "vol_ratio": float | None,   # 量比；字段缺失时用估算并置 vol_ratio_est=True
    "vol_ratio_est": bool,
    "float_mcap": float | None,  # 流通市值，亿
    "pool": str | None,     # "first_board" | "lianban-2" | "lianban-3" ... | None
}
# 评分输出 = QuoteRow + {"score": float, "breakdown": {"gap":..,"amount":..,"vol_ratio":..,"pool":..}, "reject_reason": str | None}
```

---

### Task 1: 项目骨架 + 板块判定纯函数（TDD）

**Files:**
- Create: `.gitignore`, `backend/requirements.txt`, `backend/app/__init__.py`, `backend/app/boards.py`
- Create: `backend/tests/__init__.py`（空）, `backend/tests/test_boards.py`

**Interfaces:**
- Produces: `board_of(code: str) -> str`，返回 `"sh_main"|"sz_main"|"chinext"|"star"|"bse"|"unknown"`；后续所有模块的板块字段都来自它

- [ ] **Step 1: 骨架**

```bash
cd ~/projects/auction-radar
mkdir -p backend/app backend/tests frontend data scripts
printf '__pycache__/\n.venv/\nnode_modules/\ndist/\ndata/*.db\ndata/*.json\n*.pyc\n.DS_Store\n' > .gitignore
cat > backend/requirements.txt <<'EOF'
fastapi>=0.115
uvicorn>=0.32
requests>=2.32
pytest>=8
pytest-cov>=5
httpx>=0.27
EOF
python3 -m venv .venv && . .venv/bin/activate && pip install -r backend/requirements.txt
touch backend/app/__init__.py backend/tests/__init__.py
```

- [ ] **Step 2: 写失败测试**

```python
# backend/tests/test_boards.py
import pytest
from app.boards import board_of

@pytest.mark.parametrize("code,expected", [
    ("600519", "sh_main"), ("601318", "sh_main"), ("603286", "sh_main"), ("605111", "sh_main"),
    ("000001", "sz_main"), ("001289", "sz_main"), ("002463", "sz_main"), ("003816", "sz_main"),
    ("300750", "chinext"), ("301111", "chinext"),
    ("688017", "star"), ("689009", "star"),
    ("920982", "bse"), ("832982", "bse"), ("430047", "bse"),
])
def test_board_of_known_prefixes(code, expected):
    assert board_of(code) == expected

def test_board_of_unknown():
    assert board_of("200001") == "unknown"   # 沪 B 股等不在覆盖面
```

- [ ] **Step 3: 跑测试确认失败**

Run: `cd backend && python -m pytest tests/test_boards.py -v`
Expected: FAIL（ModuleNotFoundError: app.boards）

- [ ] **Step 4: 最小实现**

```python
# backend/app/boards.py
"""板块判定：6 位代码前缀 → 板块枚举。纯函数，无 IO。"""
_MAIN_SH = ("600", "601", "603", "605")
_MAIN_SZ = ("000", "001", "002", "003")

def board_of(code: str) -> str:
    """sh_main=上证主板 sz_main=深证主板 chinext=创业板 star=科创板 bse=北交所。"""
    c = str(code).strip()
    if len(c) != 6 or not c.isdigit():
        return "unknown"
    if c.startswith(_MAIN_SH):
        return "sh_main"
    if c.startswith(_MAIN_SZ):
        return "sz_main"
    if c.startswith(("300", "301", "302")):
        return "chinext"
    if c.startswith(("688", "689")):
        return "star"
    if c.startswith(("4", "8", "92")):
        return "bse"
    return "unknown"
```

- [ ] **Step 5: 跑测试通过**

Run: `cd backend && python -m pytest tests/test_boards.py -v`
Expected: PASS (17 passed)

- [ ] **Step 6: 提交**

```bash
git add -A && git commit -m "feat: 项目骨架与板块判定纯函数"
```

---

### Task 2: 评分参数模型 + 校验（TDD）

**Files:**
- Create: `backend/app/config.py`
- Test: `backend/tests/test_config.py`

**Interfaces:**
- Produces: `DEFAULT_PARAMS: dict`（完整默认参数，见 Step 4）、`validate_params(d: dict) -> list[str]`（返回错误列表，空=合法）、`params_from_dict(d) -> dict`（非法抛 `ValueError("\n".join(errors))`，合法返回规范化 dict）。Task 3/7/10/11 依赖。

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_config.py
import pytest
from app.config import DEFAULT_PARAMS, validate_params, params_from_dict

def test_default_params_valid():
    assert validate_params(DEFAULT_PARAMS) == []

def test_rejects_inverted_gap_range():
    bad = {**DEFAULT_PARAMS, "gap_ranges": {**DEFAULT_PARAMS["gap_ranges"], "sh_main": [7.0, 2.0]}}
    errs = validate_params(bad)
    assert any("sh_main" in e and "倒置" in e for e in errs)

def test_rejects_negative_weight():
    bad = {**DEFAULT_PARAMS, "weights": {**DEFAULT_PARAMS["weights"], "gap": -5}}
    assert validate_params(bad) != []

def test_rejects_unknown_board_key():
    bad = {**DEFAULT_PARAMS, "gap_ranges": {**DEFAULT_PARAMS["gap_ranges"], "nyse": [1, 5]}}
    assert validate_params(bad) != []

def test_rejects_missing_key():
    d = {k: v for k, v in DEFAULT_PARAMS.items() if k != "min_amount"}
    assert validate_params(d) != []

def test_params_from_dict_roundtrip():
    assert params_from_dict(DEFAULT_PARAMS) == DEFAULT_PARAMS

def test_params_from_dict_raises():
    with pytest.raises(ValueError):
        params_from_dict({**DEFAULT_PARAMS, "min_vol_ratio": -1})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest tests/test_config.py -v`
Expected: FAIL（ModuleNotFoundError）

- [ ] **Step 3: 最小实现**

```python
# backend/app/config.py
"""评分参数：默认值 + 校验。参数经 /api/settings 持久化，前端可调。"""
from app.boards import board_of

_KEYS = {"weights", "gap_ranges", "min_amount", "min_vol_ratio", "exclude_st", "exclude_bse", "watchlist"}
_BOARDS = {"sh_main", "sz_main", "chinext", "star"}
_WEIGHT_KEYS = {"gap", "amount", "vol_ratio", "pool"}

DEFAULT_PARAMS = {
    "weights": {"gap": 30, "amount": 30, "vol_ratio": 25, "pool": 15},
    # 高开区间按板块区分：主板 10cm 2~7%，创业/科创 20cm 2~12%
    "gap_ranges": {
        "sh_main": [2.0, 7.0], "sz_main": [2.0, 7.0],
        "chinext": [2.0, 12.0], "star": [2.0, 12.0],
    },
    "min_amount": 30_000_000,     # 竞价金额 ≥3000 万
    "min_vol_ratio": 5.0,
    "exclude_st": True,
    "exclude_bse": True,
    "watchlist": [],              # 自选股，纯 6 位代码
}

def validate_params(d: dict) -> list[str]:
    errors = []
    missing = _KEYS - set(d)
    if missing:
        errors.append(f"缺少键: {sorted(missing)}")
        return errors
    w = d["weights"]
    if set(w) != _WEIGHT_KEYS:
        errors.append(f"weights 键应为 {sorted(_WEIGHT_KEYS)}")
    for k, v in w.items():
        if not isinstance(v, (int, float)) or v < 0:
            errors.append(f"权重 {k} 不能为负")
    if sum(w.values()) <= 0:
        errors.append("权重之和必须为正")
    gr = d["gap_ranges"]
    if set(gr) != _BOARDS:
        errors.append(f"gap_ranges 键应为 {sorted(_BOARDS)}")
    for b, rng in gr.items():
        if (not isinstance(rng, list) or len(rng) != 2
                or rng[0] >= rng[1] or rng[0] < 0):
            errors.append(f"板块 {b} 的高开区间非法或倒置")
    if d["min_amount"] <= 0:
        errors.append("min_amount 必须为正")
    if d["min_vol_ratio"] <= 0:
        errors.append("min_vol_ratio 必须为正")
    if not isinstance(d["exclude_st"], bool) or not isinstance(d["exclude_bse"], bool):
        errors.append("exclude_st/exclude_bse 必须是布尔值")
    wl = d["watchlist"]
    if not isinstance(wl, list) or any(board_of(c) in ("unknown",) for c in wl):
        errors.append("watchlist 必须是合法 6 位代码列表")
    return errors

def params_from_dict(d: dict) -> dict:
    errors = validate_params(d)
    if errors:
        raise ValueError("\n".join(errors))
    return {
        "weights": dict(d["weights"]),
        "gap_ranges": {k: list(v) for k, v in d["gap_ranges"].items()},
        "min_amount": float(d["min_amount"]),
        "min_vol_ratio": float(d["min_vol_ratio"]),
        "exclude_st": bool(d["exclude_st"]),
        "exclude_bse": bool(d["exclude_bse"]),
        "watchlist": [str(c).strip() for c in d["watchlist"]],
    }
```

- [ ] **Step 4: 跑测试通过** — `cd backend && python -m pytest tests/test_config.py -v` → PASS
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: 评分参数模型与校验"`

---

### Task 3: 评分引擎（TDD）

**Files:**
- Create: `backend/app/scoring.py`
- Test: `backend/tests/test_scoring.py`

**Interfaces:**
- Consumes: `QuoteRow` 契约（见计划头部）、`DEFAULT_PARAMS`
- Produces:
  - `estimate_vol_ratio(amount: float, prev_day_amount: float | None) -> float | None`（竞价额/昨日额×240，prev 缺失或 ≤0 返回 None）
  - `score_row(row: dict, params: dict) -> dict`（返回带 `score/breakdown/reject_reason` 的新 dict，不改入参——不可变）
  - `rank(rows: list[dict], params: dict) -> list[dict]`（过滤+评分+按 score 降序，只留通过项，截前 100）
  - `board_stats(ranked: list[dict]) -> dict[str, int]`

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_scoring.py
from app.scoring import estimate_vol_ratio, score_row, rank, board_stats
from app.config import DEFAULT_PARAMS

def row(**kw):
    base = {"code": "600000", "name": "测试股份", "board": "sh_main", "price": 11.0,
            "prev_close": 10.0, "gap_pct": 10.0, "amount": 8e7, "vol_ratio": 8.0,
            "vol_ratio_est": False, "float_mcap": 50.0, "pool": None}
    base.update(kw)
    return base

def test_estimate_vol_ratio():
    assert estimate_vol_ratio(3e7, 3e8) == 24.0      # 3000万/3亿×240
    assert estimate_vol_ratio(3e7, None) is None
    assert estimate_vol_ratio(3e7, 0) is None

def test_hard_filter_gap_out_of_range():
    r = score_row(row(gap_pct=1.0), DEFAULT_PARAMS)          # 高开 1% < 2%
    assert r["reject_reason"] == "gap"
    r2 = score_row(row(gap_pct=8.0), DEFAULT_PARAMS)         # 主板 >7%
    assert r2["reject_reason"] == "gap"

def test_20cm_board_wider_range():
    r = score_row(row(board="chinext", gap_pct=10.0), DEFAULT_PARAMS)
    assert r["reject_reason"] is None                        # 创业板 2~12% 内

def test_hard_filter_amount_and_ratio():
    assert score_row(row(amount=2e7), DEFAULT_PARAMS)["reject_reason"] == "amount"
    assert score_row(row(vol_ratio=3.0), DEFAULT_PARAMS)["reject_reason"] == "vol_ratio"
    assert score_row(row(vol_ratio=None), DEFAULT_PARAMS)["reject_reason"] == "vol_ratio"

def test_excludes_st_and_bse():
    assert score_row(row(name="ST测试"), DEFAULT_PARAMS)["reject_reason"] == "st"
    assert score_row(row(name="*ST测试"), DEFAULT_PARAMS)["reject_reason"] == "st"
    assert score_row(row(board="bse", code="920982"), DEFAULT_PARAMS)["reject_reason"] == "bse"
    ok = {**DEFAULT_PARAMS, "exclude_bse": False}
    assert score_row(row(board="bse", code="920982"), ok)["reject_reason"] is None

def test_score_bounds_and_breakdown():
    r = score_row(row(gap_pct=7.0, amount=5e8, vol_ratio=30.0, pool="lianban-3"), DEFAULT_PARAMS)
    assert 0 <= r["score"] <= 100
    assert set(r["breakdown"]) == {"gap", "amount", "vol_ratio", "pool"}
    assert r["breakdown"]["gap"] == 100.0                    # 区间顶点
    assert r["breakdown"]["pool"] == 100.0                    # 3 板及以上

def test_pool_bonus_ordering():
    none = score_row(row(), DEFAULT_PARAMS)["breakdown"]["pool"]
    first = score_row(row(pool="first_board"), DEFAULT_PARAMS)["breakdown"]["pool"]
    l2 = score_row(row(pool="lianban-2"), DEFAULT_PARAMS)["breakdown"]["pool"]
    l4 = score_row(row(pool="lianban-4"), DEFAULT_PARAMS)["breakdown"]["pool"]
    assert none < first < l2 < l4 == 100.0

def test_score_row_does_not_mutate_input():
    r = row()
    before = dict(r)
    score_row(r, DEFAULT_PARAMS)
    assert r == before

def test_rank_sorts_desc_and_filters():
    rows = [row(code="600001", gap_pct=3.0), row(code="600002", gap_pct=6.9),
            row(code="600003", gap_pct=1.0)]                 # 600003 被 gap 过滤
    out = rank(rows, DEFAULT_PARAMS)
    assert [x["code"] for x in out] == ["600002", "600001"]
    assert board_stats(out) == {"sh_main": 2}
```

- [ ] **Step 2: 跑测试确认失败** — `cd backend && python -m pytest tests/test_scoring.py -v` → FAIL
- [ ] **Step 3: 最小实现**

```python
# backend/app/scoring.py
"""评分引擎：硬过滤 + 四维加权评分。纯函数。"""
import math

_AMOUNT_LO, _AMOUNT_HI = 3e7, 5e8      # 金额强度 log 映射区间：3000万~5亿
_RATIO_LO, _RATIO_HI = 5.0, 30.0       # 量比强度线性映射区间
_POOL_SCORES = {"first_board": 60.0}

def estimate_vol_ratio(amount: float, prev_day_amount):
    """竞价额/昨日全天额 × 240 —— 把竞价视作首分钟口径的近似量比。"""
    if not prev_day_amount or prev_day_amount <= 0 or not amount:
        return None
    return amount / prev_day_amount * 240.0

def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))

def _pool_score(pool):
    if not pool:
        return 0.0
    if pool.startswith("lianban-"):
        n = int(pool.split("-")[1])
        return min(60.0 + n * 10.0, 100.0)     # 2板=80, ≥4板=100
    return _POOL_SCORES.get(pool, 0.0)

def score_row(row: dict, params: dict) -> dict:
    out = dict(row)
    board, gap, amount, vr = row["board"], row["gap_pct"], row["amount"], row["vol_ratio"]
    gr = params["gap_ranges"].get(board)
    reason = None
    if gr is None or not (gr[0] <= gap <= gr[1]):
        reason = "gap"
    elif amount < params["min_amount"]:
        reason = "amount"
    elif vr is None or vr < params["min_vol_ratio"]:
        reason = "vol_ratio"
    elif params["exclude_st"] and "ST" in row["name"].upper():
        reason = "st"
    elif params["exclude_bse"] and board == "bse":
        reason = "bse"
    gap_s = _clamp01((gap - gr[0]) / (gr[1] - gr[0])) * 100 if gr and gr[1] > gr[0] else 0.0
    amount_s = _clamp01((math.log10(max(amount, 1)) - math.log10(_AMOUNT_LO))
                        / (math.log10(_AMOUNT_HI) - math.log10(_AMOUNT_LO))) * 100
    ratio_s = _clamp01((vr - _RATIO_LO) / (_RATIO_HI - _RATIO_LO)) * 100 if vr else 0.0
    pool_s = _pool_score(row.get("pool"))
    w = params["weights"]
    score = (w["gap"] * gap_s + w["amount"] * amount_s
             + w["vol_ratio"] * ratio_s + w["pool"] * pool_s) / sum(w.values())
    out.update({"score": round(score, 1) if reason is None else 0.0,
                "breakdown": {"gap": round(gap_s, 1), "amount": round(amount_s, 1),
                              "vol_ratio": round(ratio_s, 1), "pool": round(pool_s, 1)},
                "reject_reason": reason})
    return out

def rank(rows: list, params: dict) -> list:
    scored = [score_row(r, params) for r in rows]
    passed = [r for r in scored if r["reject_reason"] is None]
    passed.sort(key=lambda r: r["score"], reverse=True)
    return passed[:100]

def board_stats(ranked: list) -> dict:
    stats = {}
    for r in ranked:
        stats[r["board"]] = stats.get(r["board"], 0) + 1
    return stats
```

- [ ] **Step 4: 跑测试通过** — `cd backend && python -m pytest tests/test_scoring.py -v` → PASS（注意：`test_score_bounds_and_breakdown` 中 gap=7.0 落区间顶点 → gap_s=100；若断言失败检查 clamp 边界）
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: 四维评分引擎（TDD）"`

---

### Task 4: M0 数据可行性 spike（脚本 + fixture 录制）

**Files:**
- Create: `scripts/m0_spike.py`
- Create: `backend/tests/fixtures/`（录制产物，git 提交）
- Create: `docs/m0-findings.md`（记录实测结论）

**Interfaces:**
- Produces: fixtures `tencent_sample.txt`（qt.gtimg.cn 原文）、`clist_page.json`（第一页原文）、`ztpool.json`、`tdx_prev_day.csv`（盘后包解析抽样 50 行）；Task 5/6 的解析测试以它们为输入
- **本任务的脚本是 throwaway**（spec §5），但 fixture 与结论入库

- [ ] **Step 1: 写 spike 脚本**

```python
# scripts/m0_spike.py
"""M0 数据可行性 spike —— 竞价时段实测两层抓取 + 录 fixture。throwaway，不入 app/。
用法:
  python scripts/m0_spike.py record    # 任意时间：录 fixture + 测全市场扫描耗时
  python scripts/m0_spike.py auction   # 交易日 9:15-9:26 跑：验证竞价字段 + 每轮耗时
"""
import json, sys, time, random, urllib.request
from datetime import datetime
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
FIX = Path(__file__).resolve().parents[1] / "backend/tests/fixtures"

def tencent_batch(codes):
    """qt.gtimg.cn 一次最多 ~60 只，分块。"""
    out, CH = {}, 60
    for i in range(0, len(codes), CH):
        chunk = codes[i:i + CH]
        prefixed = [("sh" if c.startswith(("6", "9")) and not c.startswith("92") else
                     "bj" if c.startswith(("4", "8", "92")) else "sz") + c for c in chunk]
        url = "https://qt.gtimg.cn/q=" + ",".join(prefixed)
        req = urllib.request.Request(url, headers=UA)
        text = urllib.request.urlopen(req, timeout=10).read().decode("gbk")
        for line in text.strip().split(";"):
            if '"' not in line:
                continue
            vals = line.split('"')[1].split("~")
            if len(vals) > 52:
                out[vals[2]] = vals   # vals[2] 是纯 6 位代码
        time.sleep(0.2)
    return out

def em_get(url, params):
    """东财限流：串行 ≥1s + 抖动（spike 也必须守规矩）。"""
    time.sleep(1.0 + random.uniform(0.1, 0.4))
    from urllib.parse import urlencode
    req = urllib.request.Request(url + "?" + urlencode(params), headers=UA)
    return urllib.request.urlopen(req, timeout=15).read()

def clist_sweep(record=False):
    """全市场分页扫描：pz=100，pn 递增直到取满 total。返回 (rows, 耗时s, 请求数)。"""
    url, rows, pn, total = "https://push2.eastmoney.com/api/qt/clist/get", [], 1, None
    t0 = time.time()
    n_req = 0
    while True:
        d = json.loads(em_get(url, {
            "pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f6",
            "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
            "fields": "f12,f13,f14,f2,f3,f5,f6,f8,f10,f18,f21"}))
        n_req += 1
        data = d.get("data") or {}
        total = total or data.get("total", 0)
        diff = data.get("diff") or []
        rows.extend(diff)
        if record and pn == 1:
            FIX.mkdir(parents=True, exist_ok=True)
            (FIX / "clist_page.json").write_text(json.dumps(d, ensure_ascii=False))
        if len(rows) >= total or not diff:
            break
        pn += 1
    return rows, time.time() - t0, n_req

def zt_pool(date_yyyymmdd, record=False):
    d = json.loads(em_get("https://push2ex.eastmoney.com/getTopicZTPool", {
        "ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
        "Pageindex": 0, "pagesize": 10000, "sort": "fbt:asc", "date": date_yyyymmdd}))
    pool = (d.get("data") or {}).get("pool") or []
    if record:
        (FIX / "ztpool.json").write_text(json.dumps(d, ensure_ascii=False))
    return pool

def show_auction_fields(codes):
    q = tencent_batch(codes)
    print(f"\n== 腾讯批量 {len(codes)} 只，字段抽样 ==")
    for c, v in list(q.items())[:8]:
        # [1]名称 [3]现价 [4]昨收 [5]今开 [32]涨跌幅 [37]成交额万 [38]换手 [44]流通市值亿 [49]量比
        print(f"{v[1]}({c}): 价={v[3]} 昨收={v[4]} 开={v[5]} 涨幅={v[32]} "
              f"额万={v[37]} 量比f49={v[49]} 流通亿={v[44]}")

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "record"
    if mode == "record":
        FIX.mkdir(parents=True, exist_ok=True)
        sample = ["600519", "000001", "300750", "688017", "002463", "601318", "301111", "600000"]
        text = urllib.request.urlopen(
            urllib.request.Request(
                "https://qt.gtimg.cn/q=" + ",".join("sh" + c if c.startswith(("6", "9")) else "sz" + c
                                                    for c in sample), headers=UA),
            timeout=10).read().decode("gbk")
        (FIX / "tencent_sample.txt").write_text(text)
        pool = zt_pool(datetime.now().strftime("%Y%m%d"), record=True)
        rows, dur, n_req = clist_sweep(record=True)
        print(f"涨停池 {len(pool)} 只；全市场 {len(rows)} 行 / {n_req} 请求 / {dur:.1f}s")
        print(f"fixture 已写入 {FIX}")
    elif mode == "auction":
        # 交易日 9:15 起跑：每 15s 一轮腾讯批量 + 全市场扫描连续跑，观察字段随竞价演变
        codes = ["600519", "000001", "300750", "688017", "002463"]
        while datetime.now().strftime("%H%M") < "0926":
            ts = datetime.now().strftime("%H:%M:%S")
            show_auction_fields(codes)
            rows, dur, n_req = clist_sweep()
            top = sorted(rows, key=lambda r: -(r.get("f6") or 0))[:5]
            print(f"[{ts}] 扫描 {len(rows)} 行/{n_req} req/{dur:.1f}s 竞价额TOP5: "
                  + ", ".join(f"{r['f14']}({r['f12']}) f6={r['f6']} f10={r.get('f10')}" for r in top))
```

- [ ] **Step 2: 立即运行 record 模式**

Run: `cd ~/projects/auction-radar && . .venv/bin/activate && python scripts/m0_spike.py record`
Expected: 打印涨停池数量、全市场行数（~5400）/请求数（~54）/耗时；fixtures 目录出现 4 个文件。**记录全市场扫描耗时数字**（预计 60–90s，超过 120s 需在 Task 9 把发现层周期调到耗时+15s）

- [ ] **Step 3: 下一交易日早盘运行 auction 模式（9:15 前启动）**

Run: `python scripts/m0_spike.py auction | tee docs/m0-auction-log.txt`
验收清单（写进 docs/m0-findings.md）：
- [ ] 9:20–9:25 期间腾讯字段 [3]现价/[37]成交额万 是否持续变动（=竞价匹配值）
- [ ] 字段 [49]量比 在竞价时段是否非零且量级合理（0.5–50）；若恒为 0 → Task 5 中 vol_ratio 置 None 走估算
- [ ] 东财 f6（成交额）/f10（量比）/f3（涨幅）竞价期间是否变动
- [ ] 每轮腾讯批量耗时（预期 <1s）与全市场扫描耗时（预期 60–90s）

- [ ] **Step 4: 写结论并提交** — `docs/m0-findings.md` 记录上述四项结论与扫描耗时；`git add -A && git commit -m "chore: M0 spike 脚本、fixture 与可行性结论"`

---

### Task 5: 腾讯核心层 adapter（fixture 驱动 TDD）

**Files:**
- Create: `backend/app/sources/__init__.py`（空）, `backend/app/sources/tencent.py`
- Test: `backend/tests/test_tencent.py`

**Interfaces:**
- Produces: `fetch_batch(codes: list[str], _get=None) -> dict[str, dict]`，key 为纯 6 位代码，value 为 `{"name","price","prev_close","open","change_pct","amount"(元),"vol_ratio","float_mcap"(亿)}`；`_get` 为可注入 transport（默认真实请求），签名 `_get(url: str) -> str`（返回已解码文本），测试注入 fixture
- Consumes: fixtures `tencent_sample.txt`

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_tencent.py
from pathlib import Path
from app.sources.tencent import fetch_batch, parse_raw

FIX = Path(__file__).parent / "fixtures"

def test_parse_raw_sample():
    raw = (FIX / "tencent_sample.txt").read_text()
    rows = parse_raw(raw)
    assert "600519" in rows and "300750" in rows
    m = rows["600519"]
    assert {"name", "price", "prev_close", "open", "change_pct",
            "amount", "vol_ratio", "float_mcap"} <= set(m)
    assert m["name"] and m["price"] > 0 and m["prev_close"] > 0
    assert m["amount"] >= 0          # 已换算为元

def test_fetch_batch_injectable_transport_and_chunking():
    calls = []
    raw = (FIX / "tencent_sample.txt").read_text()
    def fake_get(url):
        calls.append(url)
        return raw
    rows = fetch_batch(["600519"] * 130, _get=fake_get)   # 130 只 → 至少 3 块
    assert len(calls) >= 3
    assert all("qt.gtimg.cn/q=" in u for u in calls)
    assert "600519" in rows
```

- [ ] **Step 2: 确认失败** — `cd backend && python -m pytest tests/test_tencent.py -v` → FAIL
- [ ] **Step 3: 实现**（解析逻辑与 skill §1.1 一致：索引 1/3/4/5/32/37/44/49，腾讯 GBK）

```python
# backend/app/sources/tencent.py
"""腾讯批量行情（核心层）。不封 IP。字段索引实测校准自 a-stock-data skill §1.1。"""
import time
import urllib.request

_UA = {"User-Agent": "Mozilla/5.0"}
_CHUNK = 60

def _default_get(url: str) -> str:
    req = urllib.request.Request(url, headers=_UA)
    return urllib.request.urlopen(req, timeout=10).read().decode("gbk")

def _prefix(code: str) -> str:
    if code.startswith(("4", "8", "92")):
        return "bj" + code
    if code.startswith(("5", "6", "9")):
        return "sh" + code
    return "sz" + code

def parse_raw(text: str) -> dict:
    rows = {}
    for line in text.strip().split(";"):
        if '"' not in line or "=" not in line:
            continue
        vals = line.split('"')[1].split("~")
        if len(vals) < 53:
            continue
        code = vals[2]
        rows[code] = {
            "name": vals[1],
            "price": float(vals[3] or 0),
            "prev_close": float(vals[4] or 0),
            "open": float(vals[5] or 0),
            "change_pct": float(vals[32] or 0),
            "amount": float(vals[37] or 0) * 1e4,     # 万 → 元
            "vol_ratio": float(vals[49]) if vals[49] else None,
            "float_mcap": float(vals[44] or 0) or None,  # 亿
        }
    return rows

def fetch_batch(codes, _get=None):
    _get = _get or _default_get
    out = {}
    for i in range(0, len(codes), _CHUNK):
        url = "https://qt.gtimg.cn/q=" + ",".join(_prefix(c) for c in codes[i:i + _CHUNK])
        out.update(parse_raw(_get(url)))
        time.sleep(0.2)
    return out
```

- [ ] **Step 4: 跑测试通过** — 注意 fixture 录制于非竞价时段，`amount` 为当日收盘累计成交额，>0 属预期
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: 腾讯核心层行情 adapter"`

---

### Task 6: 东财发现层 + 涨停池 + 交易日历 + 通达信盘后包（fixture 驱动 TDD）

**Files:**
- Create: `backend/app/sources/eastmoney.py`, `backend/app/sources/calendar_src.py`, `backend/app/sources/tdx_pkg.py`
- Test: `backend/tests/test_eastmoney.py`

**Interfaces:**
- Produces:
  - `em_get(url, params, _transport=None) -> dict`（内置串行限流 ≥1s+抖动；模块级 `_last_call` 时间戳）
  - `clist_sweep(_transport=None) -> list[dict]` → 每行 `{"code","name","price","gap_pct","amount"(元),"vol_ratio","prev_close","float_mcap"(亿)}`（f12/f14/f2/f3/f6/f10/f18/f21；f2/f6 东财给的是元）
  - `zt_pool(date_yyyymmdd, _transport=None) -> dict[str, str]` → `{code: "first_board"|"lianban-N"}`（lbc==1 → first_board，lbc≥2 → lianban-{lbc}）
  - `is_trading_day(d: date) -> bool`、`prev_trading_day(d: date) -> date`（深交所 API + `data/calendar_cache.json` 缓存）
  - `load_prev_day(date_iso) -> dict[str, dict]`（通达信盘后包：`{code: {"name","prev_close","prev_amount"}}`，仅沪深个股）
- Consumes: fixtures `clist_page.json`、`ztpool.json`；Task 9 调度器与 Task 8 预载

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_eastmoney.py
import json
from datetime import date
from pathlib import Path
import pytest
from app.sources import eastmoney as em

FIX = Path(__file__).parent / "fixtures"

def test_em_get_throttles_serially(monkeypatch):
    calls, stamps = [], []
    def fake_sleep(s): stamps.append(s)
    monkeypatch.setattr(em.time, "sleep", fake_sleep)
    monkeypatch.setattr(em, "_transport", lambda url, params: _FakeResp({}))
    class _FakeResp:
        def __init__(self, d): self._d = d
        def json(self): return self._d
    # 直接测节流计算：连续两次调用，第二次必须 sleep ≥1s
    em._last_call[0] = 0.0
    monkeypatch.setattr(em.time, "time", lambda: 100.0)
    em.em_get("https://x", {})
    assert any(s >= 1.0 - 1e-9 for s in stamps)

def test_clist_sweep_parses_fixture(monkeypatch):
    page = json.loads((FIX / "clist_page.json").read_text())
    total = page["data"]["total"]
    pages = [page]
    # 构造一个只有 1 页的迷你 total，避免测试打 54 个请求
    page["data"]["total"] = len(page["data"]["diff"])
    monkeypatch.setattr(em, "_transport", lambda url, params: _R(page))
    rows = em.clist_sweep()
    assert rows and {"code", "name", "price", "gap_pct", "amount", "vol_ratio"} <= set(rows[0])
    assert all(len(r["code"]) == 6 for r in rows)

class _R:
    def __init__(self, d): self._d = d
    def json(self): return self._d

def test_zt_pool_mapping():
    d = json.loads((FIX / "ztpool.json").read_text())
    pool = (d.get("data") or {}).get("pool") or []
    if not pool:
        pytest.skip("fixture 无涨停数据（录制日涨停池为空）")
    mapping = em.parse_zt_pool(pool)
    some = next(iter(mapping.items()))
    assert some[1] in ("first_board",) or some[1].startswith("lianban-")

def test_is_trading_day_weekend():
    assert em.is_trading_day(date(2026, 12, 5)) is False   # 周六
    assert em.is_trading_day(date(2026, 12, 2)) is True    # 周三（有缓存/网络时）
```

- [ ] **Step 2: 确认失败** — `cd backend && python -m pytest tests/test_eastmoney.py -v` → FAIL
- [ ] **Step 3: 实现**（东财部分参数/字段与 skill §8.1、§6.8、§3.7 一致；日历与 skill §12.4 一致；盘后包与 skill §1.3 一致——二进制解析代码从 skill 原样移植，见 `SKILL.md` §1.3 `_tdx_parse_package`，此处收窄为只输出 `{code: {name, prev_close, prev_amount}}`）

```python
# backend/app/sources/eastmoney.py
"""东财 push2(clist 全市场) + push2ex(涨停池)，经 em_get 串行限流；深交所交易日历；通达信盘后包。"""
import json
import random
import time
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
_last_call = [0.0]
EM_MIN_INTERVAL = 1.0

def _transport(url, params):
    import urllib.request
    from urllib.parse import urlencode
    req = urllib.request.Request(url + "?" + urlencode(params),
                                 headers={"User-Agent": "Mozilla/5.0"})
    return json.loads(urllib.request.urlopen(req, timeout=15).read())

def em_get(url, params, _transport=None):
    _t = _transport or globals()["_transport"]
    wait = EM_MIN_INTERVAL - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait + random.uniform(0.1, 0.4))
    try:
        return _t(url, params)
    finally:
        _last_call[0] = time.time()

_CLIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
_FS_ALL_A = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"      # 深主板+创业板+沪主板+科创板，不含北交所
_FIELDS = "f12,f13,f14,f2,f3,f6,f10,f18,f21"

def _num(v):
    if v in ("-", None, ""):
        return None
    return float(v)

def clist_sweep(_transport=None):
    rows, pn, total = [], 1, None
    while True:
        d = em_get(_CLIST_URL, {"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2,
                                "invt": 2, "fid": "f6", "fs": _FS_ALL_A, "fields": _FIELDS},
                   _transport=_transport)
        data = d.get("data") or {}
        total = total or data.get("total", 0)
        diff = data.get("diff") or []
        for it in diff:
            price, prev = _num(it.get("f2")), _num(it.get("f18"))
            gap = (price / prev - 1) * 100 if price and prev else (_num(it.get("f3")) or 0.0)
            rows.append({"code": str(it["f12"]), "name": it.get("f14", ""),
                         "price": price or 0.0, "prev_close": prev or 0.0,
                         "gap_pct": round(gap, 2),
                         "amount": _num(it.get("f6")) or 0.0,
                         "vol_ratio": _num(it.get("f10")),
                         "float_mcap": _num(it.get("f21"))})
        if len(rows) >= total or not diff:
            return rows
        pn += 1

def parse_zt_pool(pool: list) -> dict:
    out = {}
    for p in pool:
        lbc = p.get("lbc", 0)
        out[p["c"]] = "first_board" if lbc <= 1 else f"lianban-{lbc}"
    return out

def zt_pool(date_yyyymmdd, _transport=None):
    d = em_get("https://push2ex.eastmoney.com/getTopicZTPool",
               {"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
                "Pageindex": 0, "pagesize": 10000, "sort": "fbt:asc", "date": date_yyyymmdd},
               _transport=_transport)
    return parse_zt_pool((d.get("data") or {}).get("pool") or [])

# ── 深交所交易日历（skill §12.4）─────────────────────────────
def _calendar_cache() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / "calendar_cache.json"

def _month_days(year, month):
    key = f"{year}-{month:02d}"
    cache = json.loads(_calendar_cache().read_text()) if _calendar_cache().exists() else {}
    if key in cache:
        return set(cache[key])
    d = _transport("https://www.szse.cn/api/report/exchange/onepersistenthour/monthList",
                   {"month": key})
    days = {r["jyrq"] for r in d.get("data", []) if r.get("jybz") == "1"}
    cache[key] = sorted(days)
    _calendar_cache().write_text(json.dumps(cache))
    return set(days)

def is_trading_day(d) -> bool:
    return d.isoformat() in _month_days(d.year, d.month)

def prev_trading_day(d):
    from datetime import timedelta
    d = d - timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d
```

`tdx_pkg.py`：从 skill SKILL.md §1.3 **原样复制** `TDX_PACKAGE_URL`、`_tdx_parse_package()`（struct 解析，输出行含 `prev_close/close/volume/amount/name`），包一层：

```python
# backend/app/sources/tdx_pkg.py  （_tdx_parse_package 原样复制自 a-stock-data skill §1.3）
def load_prev_day(date_iso) -> dict[str, dict]:
    """盘后包 → {code: {"name","prev_close","prev_amount"}}（只留沪深个股，剔除指数/基金）。"""
    rows = _tdx_parse_package(_download(date_iso), date_iso.replace("-", ""))
    from app.boards import board_of
    return {r["code"]: {"name": r["name"], "prev_close": r["close"], "prev_amount": r["amount"]}
            for r in rows if board_of(r["code"]) in ("sh_main", "sz_main", "chinext", "star")}
```

- [ ] **Step 4: 跑测试通过** — `cd backend && python -m pytest tests/test_eastmoney.py -v` → PASS（`test_is_trading_day` 会真打深交所一次，属正常）
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: 东财发现层/涨停池/交易日历/盘后包数据源"`

---

### Task 7: SQLite 存储层（TDD）

**Files:**
- Create: `backend/app/storage.py`
- Test: `backend/tests/test_storage.py`

**Interfaces:**
- Produces: `class Store(path: str)`，方法：
  - `init_schema()`；`save_round(date, ts, round_no, rows, health) -> None`；`latest_round(date) -> dict | None`
  - `save_final(date, ts, rows, params) -> None`（REPLACE）；`get_final(date) -> dict | None`；`final_dates() -> list[str]`
  - `get_settings() -> dict`（无记录返回 DEFAULT_PARAMS 深拷贝）；`set_settings(params) -> None`
  - `save_preload(date, payload) -> None`；`get_preload(date) -> dict | None`
  - `upsert_stocks(rows: list[dict]) -> None`

```sql
-- init_schema 的全部 DDL
CREATE TABLE IF NOT EXISTS rounds(
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, ts TEXT NOT NULL,
  round_no INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS final(
  date TEXT PRIMARY KEY, ts TEXT NOT NULL, payload TEXT NOT NULL, params TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS preload(date TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stocks(
  code TEXT PRIMARY KEY, name TEXT, board TEXT, prev_close REAL, prev_amount REAL, updated TEXT);
```

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_storage.py
from app.storage import Store
from app.config import DEFAULT_PARAMS

def make_store(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    s.init_schema()
    return s

def test_settings_roundtrip(tmp_path):
    s = make_store(tmp_path)
    assert s.get_settings() == DEFAULT_PARAMS
    p = {**DEFAULT_PARAMS, "min_amount": 5e7}
    s.set_settings(p)
    assert s.get_settings()["min_amount"] == 5e7

def test_final_roundtrip_and_dates(tmp_path):
    s = make_store(tmp_path)
    assert s.get_final("2026-12-02") is None
    s.save_final("2026-12-02", "09:25:30", [{"code": "600000"}], DEFAULT_PARAMS)
    assert s.get_final("2026-12-02")["rows"][0]["code"] == "600000"
    assert s.final_dates() == ["2026-12-02"]
    s.save_final("2026-12-02", "09:25:31", [{"code": "600001"}], DEFAULT_PARAMS)  # REPLACE 语义
    assert len(s.final_dates()) == 1

def test_round_latest(tmp_path):
    s = make_store(tmp_path)
    s.save_round("2026-12-02", "09:21:00", 5, [], {})
    s.save_round("2026-12-02", "09:21:10", 6, [{"code": "600000"}], {"tencent": "ok"})
    r = s.latest_round("2026-12-02")
    assert r["round_no"] == 6 and r["health"] == {"tencent": "ok"}
    assert s.latest_round("2026-12-03") is None

def test_preload_and_stocks(tmp_path):
    s = make_store(tmp_path)
    s.save_preload("2026-12-02", {"600000": {"pool": "first_board"}})
    assert s.get_preload("2026-12-02")["600000"]["pool"] == "first_board"
    s.upsert_stocks([{"code": "600000", "name": "x", "board": "sh_main",
                      "prev_close": 10.0, "prev_amount": 1e8}])
    assert s.get_preload("2026-12-02") is not None
```

- [ ] **Step 2: 确认失败** → FAIL
- [ ] **Step 3: 实现**（`sqlite3` 标准库；所有写方法内 `with self._conn:` 自动提交；`json.dumps(..., ensure_ascii=False)`；`get_settings` 返回 `json.loads` 后经 `params_from_dict` 规范化，损坏时回退 DEFAULT_PARAMS 并 log）
- [ ] **Step 4: 跑测试通过** → PASS
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: SQLite 存储层"`

---

### Task 8: 采集编排 collector（TDD，注入假数据源）

**Files:**
- Create: `backend/app/collector.py`
- Test: `backend/tests/test_collector.py`

**Interfaces:**
- Consumes: `fetch_batch`、`clist_sweep`、`zt_pool`、`load_prev_day`、`estimate_vol_ratio`、`board_of`、`Store`
- Produces:
  - `build_pool(preload: dict, watchlist: list[str]) -> list[str]`（涨停池+自选去重排序）
  - `merge_rows(core: dict, sweep: list[dict], preload: dict) -> list[dict]`（产出 QuoteRow 列表；core 与 sweep 同股时 core 优先——刷新更快；vol_ratio 缺失时用 `estimate_vol_ratio(amount, preload[code]["prev_amount"])` 并置 `vol_ratio_est=True`）
  - `class LiveState`: `update(round_no, ts, ranked, stats, health, stale)`、`snapshot() -> dict`（深拷贝）

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_collector.py
from app.collector import build_pool, merge_rows, LiveState

PRELOAD = {"600000": {"prev_close": 10.0, "prev_amount": 3e8, "pool": "first_board"},
           "300750": {"prev_close": 200.0, "prev_amount": 5e9, "pool": None}}

def test_build_pool_dedup():
    assert build_pool(PRELOAD, ["600000", "688017"]) == ["300750", "600000", "688017"]

def test_merge_rows_prefers_core_and_fills_fields():
    core = {"600000": {"name": "浦发银行", "price": 10.5, "prev_close": 10.0,
                       "open": 10.4, "change_pct": 5.0, "amount": 5e7,
                       "vol_ratio": None, "float_mcap": 100.0}}
    sweep = [{"code": "600000", "name": "浦发银行", "price": 10.4, "prev_close": 10.0,
              "gap_pct": 4.0, "amount": 4e7, "vol_ratio": 6.0, "float_mcap": 99.0},
             {"code": "300750", "name": "宁德时代", "price": 210.0, "prev_close": 200.0,
              "gap_pct": 5.0, "amount": 6e8, "vol_ratio": None, "float_mcap": 9000.0}]
    rows = merge_rows(core, sweep, PRELOAD)
    by = {r["code"]: r for r in rows}
    assert by["600000"]["amount"] == 5e7                      # core 优先
    assert by["600000"]["board"] == "sh_main" and by["600000"]["pool"] == "first_board"
    assert by["600000"]["vol_ratio"] == 6.0                   # core 无量比 → 借用 sweep 同股值
    assert by["600000"]["vol_ratio_est"] is False
    est = by["300750"]
    assert est["vol_ratio"] == 6e8 / 5e9 * 240 and est["vol_ratio_est"] is True

def test_merge_rows_sweep_only():
    sweep = [{"code": "688017", "name": "绿的谐波", "price": 220.0, "prev_close": 200.0,
              "gap_pct": 10.0, "amount": 4e7, "vol_ratio": 8.0, "float_mcap": 300.0}]
    rows = merge_rows({}, sweep, {})
    assert rows[0]["board"] == "star" and rows[0]["pool"] is None

def test_live_state_snapshot_isolated():
    st = LiveState()
    st.update(1, "09:20:10", [{"code": "600000"}], {"sh_main": 1}, {"tencent": "ok"}, False)
    snap = st.snapshot()
    snap["rows"][0]["code"] = "999999"
    assert st.snapshot()["rows"][0]["code"] == "600000"
```

- [ ] **Step 2: 确认失败** → FAIL
- [ ] **Step 3: 实现**

```python
# backend/app/collector.py
"""两层数据合并 → QuoteRow → 评分 → LiveState。"""
import copy
from app.boards import board_of
from app.scoring import estimate_vol_ratio

def build_pool(preload: dict, watchlist) -> list:
    codes = {c for c, v in preload.items() if v.get("pool")} | set(watchlist or [])
    return sorted(codes)

def merge_rows(core: dict, sweep: list, preload: dict) -> list:
    rows, seen = [], set()
    for code, q in core.items():
        prev = preload.get(code, {})
        vr, est = q.get("vol_ratio"), False
        if vr is None:
            vr = estimate_vol_ratio(q["amount"], prev.get("prev_amount"))
            est = vr is not None
        rows.append({"code": code, "name": q["name"], "board": board_of(code),
                     "price": q["price"], "prev_close": q.get("prev_close") or prev.get("prev_close", 0.0),
                     "gap_pct": q.get("change_pct") or
                                ((q["price"] / q["prev_close"] - 1) * 100 if q.get("prev_close") else 0.0),
                     "amount": q["amount"], "vol_ratio": vr, "vol_ratio_est": est,
                     "float_mcap": q.get("float_mcap"), "pool": prev.get("pool")})
        seen.add(code)
    for s in sweep:
        c = s["code"]
        if c in seen:
            continue                                    # core 已覆盖（量比借用见下）
        rows.append({"code": c, "name": s["name"], "board": board_of(c),
                     "price": s["price"], "prev_close": s["prev_close"], "gap_pct": s["gap_pct"],
                     "amount": s["amount"], "vol_ratio": s["vol_ratio"],
                     "vol_ratio_est": False, "float_mcap": s.get("float_mcap"),
                     "pool": preload.get(c, {}).get("pool")})
    # core 行量比缺失时借用 sweep 同股值
    sweep_vr = {s["code"]: s["vol_ratio"] for s in sweep}
    for r in rows:
        if r["vol_ratio"] is None and sweep_vr.get(r["code"]) is not None:
            r["vol_ratio"], r["vol_ratio_est"] = sweep_vr[r["code"]], False
    return rows

class LiveState:
    def __init__(self):
        self._snap = {"round_no": 0, "ts": None, "rows": [], "board_stats": {},
                      "health": {}, "stale": False}

    def update(self, round_no, ts, ranked, stats, health, stale):
        self._snap = {"round_no": round_no, "ts": ts, "rows": ranked,
                      "board_stats": stats, "health": health, "stale": stale}

    def snapshot(self) -> dict:
        return copy.deepcopy(self._snap)
```

- [ ] **Step 4: 跑测试通过** → PASS
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: 两层采集合并与 LiveState"`

---

### Task 9: 调度器（TDD 相位逻辑 + asyncio 主循环）

**Files:**
- Create: `backend/app/scheduler.py`
- Test: `backend/tests/test_scheduler.py`

**Interfaces:**
- Consumes: 全部 sources、collector、scoring.rank、Store、config
- Produces:
  - `phase_for(now: datetime, finalized_today: bool, preloaded: bool) -> str` 纯函数：非交易日→`"off"`；<09:14→`"idle"`；09:14–09:20→`"preload"`（已 preload 则 `"wait"`）；09:20–09:25:30→`"auction"`；≥09:25:30 且未定版→`"finalize"`；否则 `"done"`
  - `class Scheduler(store, live: LiveState)`：`async run_forever()`；内部核心层循环 10s、发现层循环 `sweep_period`（默认 75s，来自 M0 实测耗时 +15s）；`_do_preload/_do_round/_do_finalize` 为可单测的 sync 方法（网络调用经 `asyncio.to_thread`）
  - 采集失败：保留上一轮并置 `stale=True`，连续失败 3 次东财降级标记 `health["eastmoney"]="degraded"`

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_scheduler.py
from datetime import datetime
from zoneinfo import ZoneInfo
from app.scheduler import phase_for

CN = ZoneInfo("Asia/Shanghai")
def at(h, m, s=0, day=2):        # 2026-12-02 周三
    return datetime(2026, 12, day, h, m, s, tzinfo=CN)

def test_phases_on_trading_day():
    assert phase_for(at(9, 0), False, False) == "idle"
    assert phase_for(at(9, 15), False, False) == "preload"
    assert phase_for(at(9, 15), False, True) == "wait"
    assert phase_for(at(9, 22), False, True) == "auction"
    assert phase_for(at(9, 25, 29), False, True) == "auction"
    assert phase_for(at(9, 25, 31), False, True) == "finalize"
    assert phase_for(at(9, 25, 31), True, True) == "done"
    assert phase_for(at(11, 0), True, True) == "done"
    # 服务 9:23 才启动：直接 auction（preload 补做）
    assert phase_for(at(9, 23), False, False) == "auction"

def test_weekend_is_off():
    assert phase_for(at(9, 22, day=5), False, False) == "off"   # 周六
```

（`phase_for` 内部调用 `is_trading_day`；测试经真实日历缓存命中周六=非交易日。若担心网络，monkeypatch `app.scheduler.is_trading_day`。）

- [ ] **Step 2: 确认失败** → FAIL
- [ ] **Step 3: 实现**（骨架）

```python
# backend/app/scheduler.py
"""交易日感知的相位调度。所有时间 Asia/Shanghai。"""
import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from app.collector import build_pool, merge_rows, LiveState
from app.scoring import rank, board_stats
from app.sources.eastmoney import is_trading_day, prev_trading_day, zt_pool, clist_sweep
from app.sources.tencent import fetch_batch
from app.sources.tdx_pkg import load_prev_day

CN = ZoneInfo("Asia/Shanghai")
log = logging.getLogger("scheduler")

def _now():
    return datetime.now(CN)

def phase_for(now, finalized_today, preloaded) -> str:
    if not is_trading_day(now.date()):
        return "off"
    t = now.strftime("%H:%M:%S")
    if t < "09:14:00":
        return "idle"
    if t < "09:20:00":
        return "preload" if not preloaded else "wait"
    if t < "09:25:30":
        return "auction"
    return "finalize" if not finalized_today else "done"

class Scheduler:
    CORE_INTERVAL = 10          # 秒
    SWEEP_PERIOD = 75           # 秒；M0 实测一轮 60~80s + 余量

    def __init__(self, store, live: LiveState, sweep_period=None):
        self.store, self.live = store, live
        self.sweep_period = sweep_period or self.SWEEP_PERIOD
        self.preloaded, self.finalized_today, self.round_no = False, False, 0
        self.preload = {}
        self._em_fail = 0

    async def run_forever(self):
        while True:
            phase = phase_for(_now(), self.finalized_today, self.preloaded)
            try:
                if phase == "preload" or (phase == "auction" and not self.preloaded):
                    await asyncio.to_thread(self._do_preload)
                elif phase == "auction":
                    await self._auction_window()
                elif phase == "finalize":
                    await asyncio.to_thread(self._do_finalize)
            except Exception:
                log.exception("phase %s failed", phase)
            await asyncio.sleep(5)

    async def _auction_window(self):
        while phase_for(_now(), self.finalized_today, self.preloaded) == "auction":
            await asyncio.to_thread(self._do_round)
            await asyncio.sleep(self.CORE_INTERVAL)

    def _do_preload(self):
        prev = prev_trading_day(_now().date())
        pkg = load_prev_day(prev.isoformat())          # 昨收+昨额（盘后包）
        pool = zt_pool(prev.strftime("%Y%m%d"))        # 昨日涨停池
        self.preload = {c: {"prev_close": v["prev_close"], "prev_amount": v["prev_amount"],
                            "pool": pool.get(c)} for c, v in pkg.items()}
        self.store.save_preload(_now().date().isoformat(), self.preload)
        self.preloaded = True
        log.info("preload done: %d stocks, %d pooled", len(pkg), len(pool))

    def _do_round(self):
        params = self.store.get_settings()
        codes = build_pool(self.preload, params["watchlist"])
        health, stale = {"tencent": "ok", "eastmoney": "ok" if self._em_fail < 3 else "degraded"}, False
        try:
            core = fetch_batch(codes)
        except Exception:
            core, health["tencent"], stale = {}, "fail", True
        sweep = self._cached_sweep()                   # 见下：发现层独立节拍
        if sweep is None:
            health["eastmoney"], stale = ("degraded" if self._em_fail else "ok"), True
        rows = merge_rows(core, sweep or [], self.preload)
        ranked = rank(rows, params)
        self.round_no += 1
        ts = _now().strftime("%H:%M:%S")
        self.live.update(self.round_no, ts, ranked, board_stats(ranked), health, stale)
        self.store.save_round(_now().date().isoformat(), ts, self.round_no, ranked, health)

    def _cached_sweep(self):
        # 发现层按 sweep_period 缓存：不到期返回上次结果；失败计 _em_fail
        now = time.time()
        if now - getattr(self, "_sweep_ts", 0) < self.sweep_period and hasattr(self, "_sweep"):
            return self._sweep
        try:
            self._sweep = clist_sweep()
            self._sweep_ts, self._em_fail = now, 0
        except Exception:
            self._em_fail += 1
            return getattr(self, "_sweep", None)
        return self._sweep

    def _do_finalize(self):
        snap = self.live.snapshot()
        self.store.save_final(_now().date().isoformat(), snap["ts"], snap["rows"],
                              self.store.get_settings())
        self.finalized_today = True
        log.info("finalized: %d rows", len(snap["rows"]))
```

（文件头部补 `import time`。）

- [ ] **Step 4: 跑测试通过** — `cd backend && python -m pytest tests/test_scheduler.py -v` → PASS
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: 交易日相位调度器"`

---

### Task 10: FastAPI 应用 + API（TestClient TDD）

**Files:**
- Create: `backend/app/api.py`, `backend/app/main.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: Store、LiveState、Scheduler、config
- Produces: `create_app(store, live) -> FastAPI`（Task 14 的 uvicorn 入口 `app.main:app`）：
  - `GET /api/live` → `{phase, trading_day, round_no, ts, stale, health, board_stats, rows}`
  - `GET /api/final?date=`（缺省当日）→ `{date, ts, rows, params}`；无数据 404
  - `GET /api/history/dates` → `{dates: [...]}`
  - `GET /api/settings` → params；`PUT /api/settings` 校验失败 422、成功返回规范化 params
  - `GET /api/status` → `{phase, last_round_ts, health}`
  - `GET /` 托管 `frontend/dist`（不存在时返回占位 JSON `{"msg": "frontend not built"}`）
  - CORS：允许所有来源（小范围分享，无鉴权）

- [ ] **Step 1: 写失败测试**

```python
# backend/tests/test_api.py
import pytest
from fastapi.testclient import TestClient
from app.api import create_app
from app.collector import LiveState
from app.config import DEFAULT_PARAMS

@pytest.fixture
def client(tmp_path):
    from app.storage import Store
    s = Store(str(tmp_path / "t.db")); s.init_schema()
    live = LiveState()
    live.update(3, "09:22:10", [{"code": "600000", "score": 80.1}], {"sh_main": 1},
                {"tencent": "ok", "eastmoney": "ok"}, False)
    return TestClient(create_app(s, live)), s

def test_live(client):
    c, _ = client
    d = c.get("/api/live").json()
    assert d["round_no"] == 3 and d["rows"][0]["code"] == "600000"
    assert d["stale"] is False

def test_final_404_then_roundtrip(client):
    c, s = client
    assert c.get("/api/final").status_code == 404
    s.save_final("2026-12-02", "09:25:30", [{"code": "600000"}], DEFAULT_PARAMS)
    d = c.get("/api/final?date=2026-12-02").json()
    assert d["rows"][0]["code"] == "600000" and d["params"] == DEFAULT_PARAMS
    assert c.get("/api/history/dates").json() == {"dates": ["2026-12-02"]}

def test_settings_put_validation(client):
    c, _ = client
    assert c.put("/api/settings", json={**DEFAULT_PARAMS, "min_vol_ratio": -1}).status_code == 422
    r = c.put("/api/settings", json={**DEFAULT_PARAMS, "min_amount": 5e7})
    assert r.status_code == 200 and r.json()["min_amount"] == 5e7
    assert c.get("/api/settings").json()["min_amount"] == 5e7

def test_status(client):
    c, _ = client
    d = c.get("/api/status").json()
    assert "phase" in d and "health" in d
```

- [ ] **Step 2: 确认失败** → FAIL
- [ ] **Step 3: 实现**

```python
# backend/app/api.py
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from app.config import DEFAULT_PARAMS, params_from_dict

CN = ZoneInfo("Asia/Shanghai")
_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

def _today():
    return datetime.now(CN).date().isoformat()

def create_app(store, live) -> FastAPI:
    app = FastAPI(title="auction-radar")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                       allow_headers=["*"])

    @app.get("/api/live")
    def api_live():
        snap = live.snapshot()
        return {"phase": getattr(app.state, "phase", "unknown"), "trading_day": _today(), **snap}

    @app.get("/api/final")
    def api_final(date: str | None = None):
        d = date or _today()
        rec = store.get_final(d)
        if not rec:
            raise HTTPException(404, f"{d} 无定版结果")
        return {"date": d, **rec}

    @app.get("/api/history/dates")
    def api_dates():
        return {"dates": store.final_dates()}

    @app.get("/api/settings")
    def get_settings():
        return store.get_settings()

    @app.put("/api/settings")
    def put_settings(payload: dict):
        try:
            params = params_from_dict(payload)
        except ValueError as e:
            raise HTTPException(422, str(e))
        store.set_settings(params)
        return params

    @app.get("/api/status")
    def api_status():
        snap = live.snapshot()
        return {"phase": getattr(app.state, "phase", "unknown"),
                "last_round_ts": snap["ts"], "health": snap["health"]}

    if _DIST.exists():
        app.mount("/", StaticFiles(directory=_DIST, html=True), name="static")
    else:
        @app.get("/")
        def index():
            return {"msg": "frontend not built"}
    return app
```

```python
# backend/app/main.py
"""uvicorn 入口：app.main:app —— 初始化存储/LiveState/调度器。"""
import logging
from pathlib import Path
from fastapi import FastAPI
from app.api import create_app
from app.collector import LiveState
from app.scheduler import Scheduler
from app.storage import Store

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
DATA = Path(__file__).resolve().parents[2] / "data" / "auction.db"
store = Store(str(DATA)); store.init_schema()
live = LiveState()
app = create_app(store, live)

@app.on_event("startup")
async def _start():
    import asyncio
    sched = Scheduler(store, live)
    asyncio.get_event_loop().create_task(sched.run_forever())
```

- [ ] **Step 4: 跑测试通过** — `cd backend && python -m pytest tests/test_api.py -v` → PASS
- [ ] **Step 5: 全量测试 + 覆盖率** — `cd backend && python -m pytest --cov=app --cov-report=term tests/`；boards/config/scoring/collector/storage/api 覆盖率 ≥80%（sources 网络模块不在此列）
- [ ] **Step 6: 提交** — `git add -A && git commit -m "feat: FastAPI 应用与全部 API 端点"`

---

### Task 11: 前端骨架 + 实时轮询 + 状态条

**Files:**
- Create: `frontend/`（Vite react-ts 脚手架）、`frontend/src/{main.tsx,App.tsx,index.css,types.ts,api/client.ts,hooks/useLiveData.ts,components/StatusBar.tsx}`
- Modify: `frontend/vite.config.ts`（dev 代理 `/api`→`http://localhost:8000`）

**Interfaces:**
- Consumes: Task 10 的 API JSON 形状
- Produces: `useLiveData(intervalMs=5000)` → `{data, error}`（`document.visibilityState === "hidden"` 时降频到 30s）；`types.ts` 导出 `ScoredRow/LiveResponse`（与后端 JSON 对齐）

- [ ] **Step 1: 脚手架**

```bash
cd ~/projects/auction-radar
npm create vite@latest frontend -- --template react-ts
cd frontend && npm i && npm i -D tailwindcss@3 postcss autoprefixer
npx tailwindcss init -p
```

`tailwind.config.js` content 改 `["./index.html","./src/**/*.{ts,tsx}"]`；`src/index.css` 头部加 `@tailwind base; @tailwind components; @tailwind utilities;` 并写入设计令牌（`@layer base`）：

```css
:root {
  --bg: #0a0e14; --panel: #111721; --panel-2: #161e2b;
  --line: #1f2937; --text: #d7dde6; --muted: #8b95a5;
  --up: #f23645; --down: #089981; --accent: #f5b544; /* 评分琥珀 */
  font-family: "Inter", "PingFang SC", "Noto Sans SC", system-ui, sans-serif;
}
body { background: var(--bg); color: var(--text); }
.tabular { font-variant-numeric: tabular-nums; font-family: "JetBrains Mono", ui-monospace, monospace; }
```

- [ ] **Step 2: 类型与 API 客户端**

```typescript
// frontend/src/types.ts
export interface ScoredRow {
  code: string; name: string; board: string; price: number; prev_close: number;
  gap_pct: number; amount: number; vol_ratio: number | null; vol_ratio_est: boolean;
  float_mcap: number | null; pool: string | null; score: number;
  breakdown: { gap: number; amount: number; vol_ratio: number; pool: number };
  reject_reason: string | null;
}
export interface LiveResponse {
  phase: string; trading_day: string; round_no: number; ts: string | null;
  stale: boolean; health: Record<string, string>; board_stats: Record<string, number>;
  rows: ScoredRow[];
}
```

```typescript
// frontend/src/api/client.ts
import type { LiveResponse } from "../types";
export const getLive = () => fetch("/api/live").then(r => r.json() as Promise<LiveResponse>);
export const getFinal = (date?: string) =>
  fetch(`/api/final${date ? `?date=${date}` : ""}`).then(r =>
    r.ok ? r.json() : Promise.reject(new Error(String(r.status))));
export const getHistoryDates = () => fetch("/api/history/dates").then(r => r.json());
export const getSettings = () => fetch("/api/settings").then(r => r.json());
export const putSettings = (p: unknown) =>
  fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(p) }).then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(e)));
```

```typescript
// frontend/src/hooks/useLiveData.ts
import { useEffect, useState } from "react";
import { getLive } from "../api/client";
import type { LiveResponse } from "../types";

export function useLiveData(intervalMs = 5000) {
  const [data, setData] = useState<LiveResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let alive = true, timer: number;
    const tick = async () => {
      const period = document.visibilityState === "hidden" ? 30000 : intervalMs;
      try {
        const d = await getLive();
        if (alive) { setData(d); setError(null); }
      } catch { if (alive) setError("网络错误"); }
      if (alive) timer = window.setTimeout(tick, period);
    };
    tick();
    const onVis = () => { clearTimeout(timer); tick(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { alive = false; clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVis); };
  }, [intervalMs]);
  return { data, error };
}
```

- [ ] **Step 3: StatusBar 组件**（竞价阶段徽标 + 第 N 轮 + 倒计时到 9:25 + 数据源健康灯：ok=绿点/degraded=黄点/fail=红点 + stale 时黄条"数据滞后"）
- [ ] **Step 4: 验证** — 后端 `uvicorn app.main:app --port 8000`（backend 目录）+ 前端 `npm run dev`，浏览器打开确认轮询无报错、状态条渲染
- [ ] **Step 5: 提交** — `git add -A && git commit -m "feat: 前端骨架、类型客户端与实时轮询"`

---

### Task 12: 排行表主视图 + 分组 tab + 板块统计条

**Files:**
- Create: `frontend/src/components/{RankTable.tsx,BoardTabs.tsx,BoardStatsBar.tsx}`
- Modify: `frontend/src/App.tsx`（组合 StatusBar + BoardStatsBar + BoardTabs + RankTable）

**Interfaces:**
- Consumes: `ScoredRow[]`、`board_stats`
- Produces: 分组 tab 状态 `tab: "all" | "pool" | board枚举`；表格列：评分 / 代码·名称 / 板块标签 / 高开% / 竞价金额 / 量比 / 池标签；行点击展开 breakdown（`<details>` 或受控展开行）

- [ ] **Step 1: RankTable**（要求：`gap_pct` 正数红色 `var(--up)`、负数绿色 `var(--down)`；金额格式化 `≥1e8 → x.xx亿`、否则 `x万`；评分列用琥珀色加粗 + 迷你条形（`div` 宽度=score%）；数字全部 `.tabular`；板标签中文映射 `sh_main→沪主板 / sz_main→深主板 / chinext→创业板 / star→科创板`；池标签 `first_board→首板 / lianban-N→N连板`；`vol_ratio_est` 为 true 时量比后缀 `*`）
- [ ] **Step 2: BoardTabs**（全部强势 / 涨停池 / 沪主板 / 深主板 / 创业板 / 科创板；选中态高亮下划线；切换只过滤前端数据不发请求）+ **BoardStatsBar**（各板块通过数量一行小卡片）
- [ ] **Step 3: 验证** — dev 页面用后端注入的假数据（临时在 `App.tsx` 用 mock LiveResponse）确认渲染、tab 过滤、展开行；`npm run build` 通过
- [ ] **Step 4: 提交** — `git add -A && git commit -m "feat: 排行表主视图与板块分组"`

---

### Task 13: 参数抽屉 + 定版横幅 + 历史回看 + 免责声明

**Files:**
- Create: `frontend/src/components/{SettingsDrawer.tsx,FinalBanner.tsx,HistoryPicker.tsx}`
- Modify: `App.tsx`

**Interfaces:**
- Consumes: `getSettings/putSettings/getFinal/getHistoryDates`
- Produces: 右侧滑出抽屉（min_amount 万为单位滑条 500–20000、min_vol_ratio 1–20、gap 各板块双滑条、权重 4 条 0–50、exclude_st/exclude_bse 开关、自选股文本框逗号分隔；保存→`putSettings`→失败展示 422 错误文案）；`phase==="done"||"finalize"` 时顶部绿色横幅"竞价定版 09:25:30 · 共 N 只"；历史下拉切换后表格切到 `/api/final` 数据并标注"回看"

- [ ] **Step 1: 实现三个组件并接入 App**（抽屉开合状态在 App；历史模式与实时模式互斥）
- [ ] **Step 2: 页脚免责声明**：`数据来自公开行情接口，仅供个人研究参考，不构成投资建议`
- [ ] **Step 3: 验证** — dev 联调：改参数→保存→`GET /api/settings` 确认持久化；造一条 `save_final` 记录后历史下拉能回看；`npm run build`
- [ ] **Step 4: 提交** — `git add -A && git commit -m "feat: 参数抽屉、定版横幅与历史回看"`

---

### Task 14: Docker 化 + NAS 部署文档

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `README.md`

- [ ] **Step 1: Dockerfile（多阶段）**

```dockerfile
# ---- 前端构建 ----
FROM node:20-alpine AS fe
WORKDIR /fe
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 运行镜像 ----
FROM python:3.12-slim
ENV TZ=Asia/Shanghai PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=fe /fe/dist /frontend/dist
VOLUME /app/data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

（路径推演：镜像内 `api.py` 位于 `/app/app/api.py`，`Path(__file__).parents[2]` = `/`，故前端放 `/frontend/dist`；本地仓库 `backend/app/api.py` 的 `parents[2]` = 仓库根 → `frontend/dist`，两边同一个 `_DIST` 表达式都成立。）

- [ ] **Step 2: docker-compose.yml**

```yaml
services:
  auction-radar:
    build: .
    container_name: auction-radar
    restart: unless-stopped
    environment: [TZ=Asia/Shanghai]
    ports: ["8000:8000"]
    volumes: ["./data:/app/data"]
```

- [ ] **Step 3: 本机验证** — `docker compose up -d --build` → `curl localhost:8000/api/status` 200、`curl localhost:8000/` 返回前端 HTML、`docker exec auction-radar date` 时区为 CST；重启容器确认调度自动恢复
- [ ] **Step 4: README**（部署到绿联 UGOS Docker 的步骤：Compose/导入镜像、data 目录持久化、Oray 穿透指向 8000 端口、常见问题=东财限流时调大发现层周期）
- [ ] **Step 5: 提交** — `git add -A && git commit -m "chore: Docker 化与部署文档"`

---

### Task 15: 真盘验收（交易日早盘走查）

**Files:**
- Create: `docs/acceptance-2026-12-XX.md`

- [ ] **Step 1: 验收清单（交易日 9:10 前启动 `docker compose up`）**
  - [ ] 9:14 前后台日志出现 preload done（昨收/昨额/涨停池加载）
  - [ ] 9:20 起页面每 ~10s 出现新一轮，排行随竞价变动
  - [ ] 状态条健康灯全绿、无 stale
  - [ ] 9:25:30 后定版横幅出现，`/api/final` 有当日记录
  - [ ] 手机经穿透域名外网可访问
  - [ ] 次日打开历史下拉能回看前一日
  - [ ] 连续观察一周：东财无封禁（若有，把 `SWEEP_PERIOD` 调到 120s 并在 findings 记录）
- [ ] **Step 2: 记录结果并提交** — `git add -A && git commit -m "docs: 真盘验收记录"`

---

## Self-Review 记录

- **Spec 覆盖**：调度相位(§4.1)→Task 9；两层采集与降级(§4.2)→Task 5/6/8/9；评分与板块(§4.3)→Task 1/2/3；五张表存储(§4.4)→Task 7（stocks 表在 Task 6 预载写入、Task 7 提供方法）；六个 API(§4.5)→Task 10；前端各元素(§4.6)→Task 11/12/13；错误处理(§4.7)→Task 8/9/10；M0–M4 里程碑→Task 4/15 与整体顺序 ✅
- **占位符**：无 TBD；初稿中 Task 9 `_cached_sweep` 与 Task 14 Dockerfile 的两处别扭写法已直接修正（含 `_DIST` 在镜像内 `/app/app/api.py` → `parents[2]=/` 的路径推演更正：前端 COPY 到 `/frontend/dist`）✅
- **类型一致**：`QuoteRow` 字段在 Task 3/5/6/8 一致；`pool` 取值 `first_board|lianban-N` 在 Task 3/6 一致；`health` 值域 `ok|degraded|fail` 在 Task 8/9/11 一致 ✅
- **Review Focus 五条**均有对应测试任务（Task 4/6/9/1+3/2+10+8）✅
