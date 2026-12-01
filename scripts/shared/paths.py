"""全项目路径常量集中管理。

改目录结构只改这里；各脚本 from paths import PROJECT_ROOT, OUTPUTS, ...
避免每个文件散落 PROJECT_ROOT / "outputs" / "backtest" 的硬编码。
"""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 配置
CONFIG = PROJECT_ROOT / "config"
OPTIONS_CFG = CONFIG / "options"
SHARED_CFG = CONFIG / "shared"
ETF_CFG = CONFIG / "etf"
UNIVERSE_YAML = OPTIONS_CFG / "etf_universe.yaml"
DEFAULT_YAML = OPTIONS_CFG / "default.yaml"
BACKTEST_YAML = OPTIONS_CFG / "backtest.yaml"
REGISTRY_YAML = OPTIONS_CFG / "strategy_registry.yaml"
CATEGORIES_YAML = SHARED_CFG / "report_categories.yaml"
DISPLAY_ORDER_YAML = SHARED_CFG / "display_order.yaml"

# 产物
OUTPUTS = PROJECT_ROOT / "outputs"
BT = OUTPUTS / "backtest"          # 期权数据 + 报告 HTML（同源产物，不拆散）
ETF_OUT = OUTPUTS / "etf"          # ETF 现货策略产物（独立，不碰期权）

# 期权数据文件
REPORT_DATA = BT / "report_data.json"
ADVICE = BT / "advice.json"
LEDGER = BT / "trial_ledger.json"
WF = BT / "walk_forward.json"

# 报告 HTML
REPORT_HTML = BT / "report.html"
METHOD_HTML = BT / "report_method.html"
SHORTPUT_HTML = BT / "report_shortput.html"
