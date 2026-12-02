# backend/app/sources/tdx_pkg.py
"""通达信官网每日盘后包 —— 某交易日沪深北全市场日线（含成交额）。

二进制解析与 a-stock-data skill §1.3 完全一致（布局参考 jing2uo/tdx2db，MIT，
已与腾讯收盘价对拍）。盘后包 ~2.7MB，收盘后数小时发布；竞价日 9:14 预载取
上一交易日数据用。
"""
import io
import math
import re
import struct
import urllib.request
import zipfile
import zlib
from typing import Optional

from app.boards import board_of

TDX_PACKAGE_URL = "https://www.tdx.com.cn/products/data/data/g4day/{ymd}.zip"
TDX_BJ_FIRST_DAY = "20220506"
TDX_MIN_PRICED = {"sh": 10000, "sz": 3000, "bj": 50}
_UA = {"User-Agent": "Mozilla/5.0"}


def _download(date_iso: str) -> bytes:
    ymd = date_iso.replace("-", "")
    req = urllib.request.Request(TDX_PACKAGE_URL.format(ymd=ymd), headers=_UA)
    return urllib.request.urlopen(req, timeout=90).read()


def _tdx_parse_package(content: bytes, ymd: str) -> list:
    """解析通达信每日增量包：每市场一对 .cod（150B/条）+ .md1（512B/块）。"""
    archive = zipfile.ZipFile(io.BytesIO(content))
    names = set(archive.namelist())
    rows: list = []
    for market in ("sh", "sz", "bj"):
        cod_name, md1_name = f"{market}{ymd[2:]}.cod", f"{market}{ymd[2:]}.md1"
        if (market == "bj" and ymd < TDX_BJ_FIRST_DAY
                and cod_name not in names and md1_name not in names):
            continue
        if cod_name not in names or md1_name not in names:
            raise RuntimeError(f"通达信盘后包缺少 {cod_name}/{md1_name}，格式可能已变")
        cod, md1 = archive.read(cod_name), archive.read(md1_name)
        if len(cod) % 150 or len(md1) % 512:
            raise RuntimeError(f"{market} 代码表或行情块长度不是整块，文件可能被截断")
        if len(cod) // 150 != len(md1) // 512:
            raise RuntimeError(f"{market} 代码表 {len(cod) // 150} 条、行情块 {len(md1) // 512} 块，对不上")
        before = len(rows)
        codes, seqs = set(), set()
        for offset in range(0, len(cod), 150):
            record = cod[offset:offset + 150]
            code = record[0:6].rstrip(b"\x00 ").decode("ascii", "replace")
            seq = struct.unpack("<H", record[32:34])[0]
            if not re.fullmatch(r"[0-9]{6}", code):
                raise RuntimeError(f"通达信盘后包 {market} 出现非 6 位代码 {code!r}")
            if code in codes or seq in seqs:
                raise RuntimeError(f"通达信盘后包 {market} 代码/序号重复（{code!r}）")
            codes.add(code)
            seqs.add(seq)
            block = md1[seq * 512:(seq + 1) * 512]
            if len(block) != 512:
                raise RuntimeError(f"{market}{code} 行情块越界（seq={seq}）")
            prev_close = struct.unpack("<d", block[4:12])[0]
            open_, high, low, close = struct.unpack("<4d", block[12:44])
            amount = struct.unpack("<d", block[72:80])[0]
            if not all(math.isfinite(v) for v in (prev_close, open_, high, low, close, amount)):
                raise RuntimeError(f"{market}{code} 行情块出现非有限数值")
            if close <= 0:
                continue        # 880/881 等通达信自编板块指数当日无价
            volume = struct.unpack("<Q", block[56:64])[0]
            raw_name = record[40:72].split(b"\x00")[0]
            try:
                name = raw_name.decode("gbk").strip()
            except UnicodeDecodeError as exc:
                raise RuntimeError(f"{market}{code} 名称不是 GBK") from exc
            if not name:
                raise RuntimeError(f"{market}{code} 有价格却没有名称")
            rows.append({"date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}", "market": market,
                         "code": code, "name": name,
                         "prev_close": round(prev_close, 4), "open": round(open_, 4),
                         "high": round(high, 4), "low": round(low, 4),
                         "close": round(close, 4), "volume": volume,
                         "amount": round(amount, 2)})
        if len(rows) - before < TDX_MIN_PRICED[market]:
            raise RuntimeError(f"通达信盘后包 {market} 只有 {len(rows) - before} 条有价记录"
                               f"（下限 {TDX_MIN_PRICED[market]}），文件可能残缺")
    return rows


def load_prev_day(date_iso: str) -> dict:
    """盘后包 → {code: {"name","prev_close","prev_amount"}}，只留沪深四板块个股。"""
    content = _download(date_iso)
    if not content.startswith(b"PK"):
        raise RuntimeError("通达信盘后包不是 zip 文件（非交易日或当日包未发布）")
    try:
        rows = _tdx_parse_package(content, date_iso.replace("-", ""))
    except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise RuntimeError(f"盘后包无法解压: {type(exc).__name__}: {exc}") from exc
    return {r["code"]: {"name": r["name"], "prev_close": r["close"], "prev_amount": r["amount"]}
            for r in rows if board_of(r["code"]) in ("sh_main", "sz_main", "chinext", "star")}


def fetch_sample(date_iso: str) -> Optional[list]:
    """M0/调试用：返回盘后包原始行样本。"""
    return _tdx_parse_package(_download(date_iso), date_iso.replace("-", ""))
