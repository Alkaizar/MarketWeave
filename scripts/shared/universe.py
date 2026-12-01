"""标的清单与路径的唯一真相源（参数化，消除硬编码）。

数据源：config/options/etf_universe.yaml —— 新增标的只改这一处。
所有脚本通过本模块查询标的、名称、数据路径；不在各自文件里硬编码列表。

字段 strategy 区分策略类型：
  options  仅期权（默认，兼容历史）
  spot     仅 ETF 现货网格/趋势
  both     两种都做
"""

from __future__ import annotations

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
UNIVERSE_PATH = PROJECT_ROOT / "config" / "options" / "etf_universe.yaml"

# 默认展示名：新增标的未配 name 时直接用代码，不编造中文名
DEFAULT_NAMES: dict[str, str] = {
    "510050": "上证50ETF",
    "510300": "沪深300ETF",
    "510500": "中证500ETF",
    "159915": "创业板ETF",
}


def load_universe(path: Path = UNIVERSE_PATH) -> list[dict]:
    """读全部标的条目。"""
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = payload.get("universe") or []
    if not entries:
        raise ValueError(f"{path} 缺少 universe 段")
    return entries


def symbols(strategy: str | None = None) -> list[str]:
    """标的列表。strategy 为 options/spot/both 时按 strategy 字段过滤。

    None 返回全部（兼容旧调用）。
    """
    out = []
    for e in load_universe():
        st = e.get("strategy", "options")  # 缺省兼容历史：视作期权标的
        if strategy is None or st == strategy or st == "both":
            out.append(e["symbol"])
    return out


def option_symbols() -> list[str]:
    """有期权数据的标的（options + both）。"""
    return symbols("options")


def name(symbol: str) -> str:
    """展示名：配置优先，其次内置常识名，最后代码本身。"""
    for e in load_universe():
        if e["symbol"] == symbol and e.get("name"):
            return e["name"]
    return DEFAULT_NAMES.get(symbol, symbol)


def entry(symbol: str) -> dict:
    """取单个标的完整配置，缺失则报错。"""
    for e in load_universe():
        if e["symbol"] == symbol:
            return e
    raise KeyError(f"标的不在 universe: {symbol}")


def data_root() -> Path:
    """原始数据根目录（走配置，可改）。"""
    cfg = yaml.safe_load(
        (PROJECT_ROOT / "config" / "options" / "default.yaml").read_text(encoding="utf-8")
    ) or {}
    return PROJECT_ROOT / cfg.get("data", {}).get("root", "data")


def symbol_dir(symbol: str) -> Path:
    """标的原始数据目录。"""
    return data_root() / symbol


def etf_daily_path(symbol: str) -> Path:
    return symbol_dir(symbol) / "etf_daily.csv"


def require_data(symbol: str) -> Path:
    """确认标的有 ETF 日线；缺失给明确提示，不静默降级。"""
    path = etf_daily_path(symbol)
    if not path.exists():
        raise FileNotFoundError(
            f"标的 {symbol} 缺 ETF 日线 {path}。\n"
            f"取数：python scripts/options/fetch_all_etf_options.py --symbols {symbol}"
        )
    return path


def derived_dir() -> Path:
    """期权预处理缓存目录（走配置）。"""
    cfg = yaml.safe_load(
        (PROJECT_ROOT / "config" / "options" / "default.yaml").read_text(encoding="utf-8")
    ) or {}
    return PROJECT_ROOT / cfg.get("data", {}).get("derived_dir", "derived")


def require_option_cache(symbol: str) -> Path:
    """确认期权预处理缓存存在；缺失给明确命令，避免静默降级导致 15 倍慢。"""
    path = derived_dir() / f"put_prepared_{symbol}.parquet"
    if not path.exists():
        raise FileNotFoundError(
            f"标的 {symbol} 缺期权预处理缓存 {path}。\n"
            f"先跑：python scripts/options/preprocess_option_data.py --symbols {symbol}"
        )
    return path


def ref_full_sample(symbol: str) -> float:
    """参考价：ETF 日线收盘价中位数（全样本），供历史扫描脚本复用。

    与 tune_function.ref_for 的无区间分支同源；集中在这里避免各脚本硬编码 REF 表。
    """
    import pandas as pd

    path = require_data(symbol)
    return round(float(pd.read_csv(path)["close"].median()), 4)


def etf_code(symbol: str) -> str:
    """Tushare ETF 代码（如 510300.SH），从 universe 读。"""
    return entry(symbol)["etf_code"]


def exchange(symbol: str) -> str:
    """期权交易所（SSE/SZSE），从 universe 读。"""
    return entry(symbol)["exchange"]


def opt_code(symbol: str) -> str:
    """期权标的代码（如 OP510300.SH），从 universe 读。"""
    return entry(symbol)["opt_code"]


def public_code(symbol: str) -> str:
    """公开行情源代码（新浪口径：sh/sz + 六位码），从 etf_code 推导。"""
    code = etf_code(symbol)  # 如 510300.SH
    num, ex = code.split(".")
    return ("sh" if ex == "SH" else "sz") + num


def quote_only_symbols() -> list[str]:
    """只有行情、没有回测方案的标的（配置 quote_only: true）。

    定时任务对它们只抓 ETF 日K、不抓期权合约；不进入 advice 建议链。
    """
    return [e["symbol"] for e in load_universe() if e.get("quote_only", False)]


def registry_symbols() -> list[str]:
    """有定稿回测方案的标的（注册表真相源），按展示顺序返回。

    公开源取数/建议链只用这些标的：universe 的 9 个是取数标的，
    但只有注册表里的才有 primary 方案可算建议张数。

    顺序来自 config/shared/display_order.yaml（波动率从低到高）；顺序只影响展示，
    不影响取数/建议链的集合语义。未列入清单的注册表标的排在末尾，避免遗漏。
    """
    cfg = yaml.safe_load(
        (PROJECT_ROOT / "config" / "options" / "strategy_registry.yaml").read_text(encoding="utf-8")
    ) or {}
    members = set((cfg.get("symbols") or {}).keys())
    order_path = PROJECT_ROOT / "config" / "shared" / "display_order.yaml"
    order = (yaml.safe_load(order_path.read_text(encoding="utf-8")) or {}).get("order") or []
    ranked = [s for s in order if s in members]
    return ranked + sorted(members - set(ranked))


def advice_symbols() -> list[str]:
    """有公开源快照的注册表标的（可算建议张数）。

    新标的入注册表但尚未建立 github_feed 时自动跳过，避免 advice 链读缺失数据。
    """
    feed = PROJECT_ROOT / "data" / "github_feed"
    return [s for s in registry_symbols() if (feed / s / "option_contracts.csv").exists()]


# 函数显示名（按引擎 formula_type 索引）：英文全称 / 中文译名 / 英文简称。
# 中文译名依据：维基中文（逻辑斯谛/龚珀兹）、概率单位（probit 标准译名）。
FUNCTION_NAMES = {
    "constant": ("Constant", "常数", "Const"),
    "reciprocal": ("Reciprocal", "反比例", "Recip"),
    "rational": ("Rational", "有理", "Rat"),
    "exponential": ("Exponential", "指数", "Exp"),
    "power": ("Power", "幂律", "Pow"),
    "logistic": ("Logistic", "逻辑斯谛", "Logi"),
    "gompertz": ("Gompertz", "龚珀兹", "Gomp"),
    "probit": ("Probit", "概率单位", "Prob"),
}
