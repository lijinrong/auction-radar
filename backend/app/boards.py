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
