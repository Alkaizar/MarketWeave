"""回测事件循环。

负责：
1. 加载本地行情（不访问网络）
2. 按交易日驱动开仓/移仓
3. 记录权益曲线、逐笔交易、移仓日志
4. 计算绩效指标
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from optionlab.backtest.config import BacktestConfig, load_backtest_config
from optionlab.backtest.costs import calculate_cost
from optionlab.backtest.metrics import Performance, compute_performance
from optionlab.backtest.strategies.short_put import ShortPutStrategy
from optionlab.config import load_config
from optionlab.io.loaders import (
    load_option_contracts,
    load_option_daily,
    load_underlying,
)

from .contracts import available_contracts

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class BacktestResult:
    """回测结果。"""

    strategy: ShortPutStrategy
    equity_curve: pd.DataFrame
    performance: Performance
    config: BacktestConfig


@dataclass
class PreloadedData:
    """跨参数扫描复用的行情与派生数据（都不随策略参数变化）。

    由 prepare_data() 构造一次，传给多次 run_backtest(preloaded=...)。
    """

    symbol: str
    etf: pd.DataFrame
    contracts: pd.DataFrame
    daily: pd.DataFrame
    roll_map: dict
    dates: list
    first_option_date: pd.Timestamp | None
    put_by_date: dict | None = None  # 预处理按日字典：{date: 已过滤P腿DataFrame}
    settle_by_date: dict | None = None  # {date: {ts_code: settle}}，市值重估 O(1)
    spot_by_date: dict | None = None  # {date: close}，标的收盘价 O(1)


def _warn_cache_invalid(symbol: str, exc: Exception) -> None:
    """预处理缓存损坏/失效时显式告警（退回全表扫描会慢约 15 倍）。"""
    warnings.warn(
        f"[{symbol}] 期权预处理缓存无效（{type(exc).__name__}: {exc}），"
        f"退回全表扫描（慢约 15 倍）。"
        f"重建：python scripts/options/preprocess_option_data.py --symbols {symbol}",
        RuntimeWarning,
        stacklevel=2,
    )


def prepare_data(config: BacktestConfig | None = None) -> PreloadedData:
    """加载并预处理行情，供多次回测复用。

    优先读 derived/ 的预处理 parquet 缓存（按日字典），缓存无效时退回原始 CSV。
    """
    cfg = config or load_backtest_config()
    project_config = load_config()
    symbol = cfg.backtest.symbol
    etf = load_underlying(project_config, symbol)
    contracts = load_option_contracts(project_config, symbol)
    daily = load_option_daily(project_config, symbol)

    # 预处理缓存：按日字典直接取，跳过循环里的全表扫描/merge/过滤
    put_by_date: dict | None = None
    cache_path = PROJECT_ROOT / "derived" / f"put_prepared_{symbol}.parquet"
    manifest_path = PROJECT_ROOT / "derived" / "preprocess_manifest.json"
    if cache_path.exists() and manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            entry = manifest.get("symbols", {}).get(symbol, {})
            fp = entry.get("fingerprint", {})
            source_files = (
                ("daily", project_config.data.option_daily),
                ("contracts", project_config.data.option_contracts),
                ("etf", project_config.data.etf_daily),
            )
            valid = all(
                fp.get(k, {}).get("mtime_ns")
                == (project_config.data_root / symbol / name).stat().st_mtime_ns
                for k, name in source_files
            )
            if valid:
                prepared = pd.read_parquet(cache_path)
                prepared["trade_date"] = pd.to_datetime(prepared["trade_date"])
                put_by_date = {
                    pd.Timestamp(dt): g for dt, g in prepared.groupby("trade_date")
                }
        except Exception as exc:
            _warn_cache_invalid(symbol, exc)
            put_by_date = None

    if cfg.backtest.start:
        start = pd.to_datetime(cfg.backtest.start, format="%Y%m%d")
        etf = etf[etf["date"].ge(start)].copy()
    if cfg.backtest.end:
        end = pd.to_datetime(cfg.backtest.end, format="%Y%m%d")
        etf = etf[etf["date"].le(end)].copy()
    etf = etf.reset_index(drop=True)
    if etf.empty:
        raise ValueError("回测区间无 ETF 行情数据")
    daily = daily.loc[
        daily["trade_date"].ge(etf["date"].min())
        & daily["trade_date"].le(etf["date"].max())
    ].copy()

    roll_map = _roll_dates(etf, contracts, cfg.strategy.roll_days_before_expiry)
    dates = sorted(etf["date"].dropna().unique())
    # 首个有可用期权的交易日
    first_option_date = None
    for date in dates:
        probe = available_contracts(
            daily, contracts, pd.Timestamp(date), "P",
            cfg.filters.min_settle, cfg.filters.min_volume, cfg.filters.min_open_interest,
        )
        if not probe.empty:
            first_option_date = pd.Timestamp(date)
            break
    # 派生 O(1) 查询字典：市值重估与标的价每天各查一次，避免全表字符串比对
    settle_by_date: dict | None = None
    if put_by_date:
        settle_by_date = {
            dt: dict(zip(g["ts_code"], g["settle"], strict=False))
            for dt, g in put_by_date.items()
        }
    spot_by_date = dict(zip(etf["date"], etf["close"], strict=False))

    return PreloadedData(
        symbol=symbol, etf=etf, contracts=contracts, daily=daily,
        roll_map=roll_map, dates=dates, first_option_date=first_option_date,
        put_by_date=put_by_date, settle_by_date=settle_by_date,
        spot_by_date=spot_by_date,
    )


def _position_market_value(
    daily: pd.DataFrame,
    contracts: pd.DataFrame,
    position,
    date: pd.Timestamp,
    settle_by_date: dict | None = None,
) -> float:
    """当前持仓市值（卖方为负值）= −结算价 × 合约乘数 × 张数。

    期权空头是义务，市值记为负数；开仓时收到权利金（正现金流），
    与持仓市值（负）相抵，净资产只减手续费。持仓市值随每日结算价
    变动，构成权益曲线的波动来源。

    当日无有效结算价时用最近历史价兜底（只用过去数据，无前视偏差）。
    settle_by_date: {date: {ts_code: settle}}，提供时 O(1) 查价。
    """
    if position is None:
        return 0.0
    code = position.contract.ts_code
    if settle_by_date is not None:
        # O(1) 查当日结算价；兜底时按日期倒序找最近有该合约价的一天
        day_map = settle_by_date.get(date)
        settle = day_map.get(code) if day_map else None
        if settle is None or pd.isna(settle):
            for past_date in sorted(
                (d for d in settle_by_date if d <= date), reverse=True
            ):
                past_map = settle_by_date[past_date]
                if code in past_map and pd.notna(past_map[code]):
                    settle = past_map[code]
                    break
        if settle is None or pd.isna(settle):
            return 0.0
    else:
        # 原路径：全表扫描（无缓存时兼容）
        frame = daily.loc[daily["ts_code"].eq(code) & daily["trade_date"].eq(date)]
        if not frame.empty and pd.notna(frame["settle"].iloc[0]):
            settle = float(frame["settle"].iloc[0])
        else:
            past = daily.loc[daily["ts_code"].eq(code) & daily["trade_date"].le(date)]
            if past.empty:
                return 0.0
            settle = float(past["settle"].iloc[-1])
    return -settle * position.contract.multiplier * position.contracts_count


def _roll_dates(
    etf: pd.DataFrame, contracts: pd.DataFrame, days: int
) -> dict[pd.Timestamp, pd.Timestamp]:
    """计算移仓日映射：{移仓日: 对应到期日}。

    每个到期日前 N 个交易日为移仓日（Roll Out）。
    返回映射而非集合，便于精确判断"今天是否为当前持仓的移仓日"。
    """
    calendar = pd.Series(sorted(etf["date"].dropna().unique()))
    cal_set = set(calendar)
    result: dict[pd.Timestamp, pd.Timestamp] = {}
    for maturity in sorted(contracts["maturity_date"].dropna().unique()):
        target = pd.Timestamp(maturity)
        if target not in cal_set:
            continue
        pos = int(calendar[calendar == target].index[0])
        if pos >= days:
            result[pd.Timestamp(calendar.iloc[pos - days])] = target
    return result


def _spot_on(
    etf: pd.DataFrame, date: pd.Timestamp, spot_by_date: dict | None = None
) -> float | None:
    """取当日标的收盘价。spot_by_date 提供时 O(1) 查。"""
    ts = pd.Timestamp(date)
    if spot_by_date is not None:
        value = spot_by_date.get(ts)
        return None if value is None or pd.isna(value) else float(value)
    row = etf.loc[etf["date"].eq(ts), "close"]
    if row.empty or pd.isna(row.iloc[0]):
        return None
    return float(row.iloc[0])


def run_backtest(
    config: BacktestConfig | None = None,
    net_credit_enabled: bool | None = None,
    preloaded: PreloadedData | None = None,
) -> BacktestResult:
    """运行卖沽移仓回测。

    Args:
        config: 回测配置；为空时加载默认配置。
        net_credit_enabled: 覆盖净贷记滚仓开关；用于跑对照实验。
        preloaded: 预加载的行情与派生数据；参数扫描时复用，避免重复加载。

    Returns:
        回测结果。
    """
    cfg = config or load_backtest_config()
    if net_credit_enabled is not None:
        cfg.strategy.net_credit_roll.enabled = net_credit_enabled

    if preloaded is not None:
        symbol, etf, contracts, daily = (
            preloaded.symbol, preloaded.etf, preloaded.contracts, preloaded.daily
        )
        roll_map, dates = preloaded.roll_map, preloaded.dates
        first_option_date = preloaded.first_option_date
    else:
        project_config = load_config()
        symbol = cfg.backtest.symbol
        etf = load_underlying(project_config, symbol)
        contracts = load_option_contracts(project_config, symbol)
        daily = load_option_daily(project_config, symbol)

        if cfg.backtest.start:
            start = pd.to_datetime(cfg.backtest.start, format="%Y%m%d")
            etf = etf[etf["date"].ge(start)].copy()
        if cfg.backtest.end:
            end = pd.to_datetime(cfg.backtest.end, format="%Y%m%d")
            etf = etf[etf["date"].le(end)].copy()
        etf = etf.reset_index(drop=True)
        if etf.empty:
            raise ValueError("回测区间无 ETF 行情数据")
        daily = daily.loc[
            daily["trade_date"].ge(etf["date"].min())
            & daily["trade_date"].le(etf["date"].max())
        ].copy()
        roll_map = _roll_dates(etf, contracts, cfg.strategy.roll_days_before_expiry)
        dates = sorted(etf["date"].dropna().unique())
        first_option_date = None

    prepared = preloaded.put_by_date if preloaded is not None else None
    settle_by_date = preloaded.settle_by_date if preloaded is not None else None
    spot_by_date = preloaded.spot_by_date if preloaded is not None else None
    strategy = ShortPutStrategy(cfg)
    strategy.set_data(daily, contracts, etf, prepared=prepared)
    # 注入移仓日映射，供 open_position 排除"移仓日已过"的合约
    strategy.roll_dates = roll_map

    # 权益曲线起点 = 首个有可用期权的交易日（期权实际开始日），
    # 避免把 ETF 上市后、期权上市前的空仓期计入曲线（与 ETF 买入持有对比口径一致）。
    # preloaded 已算好则跳过这段逐日探测。
    if first_option_date is None:
        for date in dates:
            probe = available_contracts(
                daily,
                contracts,
                pd.Timestamp(date),
                "P",
                cfg.filters.min_settle,
                cfg.filters.min_volume,
                cfg.filters.min_open_interest,
                prepared=prepared,
            )
            if not probe.empty:
                first_option_date = pd.Timestamp(date)
                break

    # 波动率开关：用 ETF 收盘价算滚动已实现波动率的历史分位（检索到的 IV 状态机思路）
    vol_filter = cfg.strategy.vol_filter
    rv_percentile: dict[pd.Timestamp, float] = {}
    if vol_filter.enabled:
        closes = etf.set_index("date")["close"].sort_index()
        ret = closes.pct_change()
        rv = ret.rolling(vol_filter.window).std() * (252 ** 0.5)
        for d, val in rv.items():
            hist = rv.loc[:d].dropna()
            if len(hist) >= 60 and pd.notna(val):
                rv_percentile[pd.Timestamp(d)] = float((hist <= val).mean())

    equity_rows: list[dict] = []
    for date in dates:
        current = pd.Timestamp(date)
        if first_option_date is not None and current < first_option_date:
            continue
        spot = _spot_on(etf, current, spot_by_date)
        if spot is None:
            continue

        # 到期强制平仓：中途出场后重开的仓位可能错过移仓日，
        # 到期日已过仍未平仓时强制离场，避免一直持有到数据末端。
        if (
            strategy.position is not None
            and current >= strategy.position.contract.maturity_date
        ):
            frame_exp = available_contracts(
                daily, contracts, current, "P",
                cfg.filters.min_settle, cfg.filters.min_volume,
                cfg.filters.min_open_interest, etf=etf, prepared=prepared,
            )
            row = frame_exp[frame_exp["ts_code"].eq(strategy.position.contract.ts_code)]
            pos = strategy.position
            if not row.empty:
                settle = float(row["settle"].iloc[0])
            else:
                # 到期日合约被流动性过滤：按最近已知结算价兜底，不可放任持仓过期
                settle = strategy._settle_fallback(pos.contract.ts_code, current)
            if settle is not None:
                close_cost = settle * pos.contract.multiplier * pos.contracts_count
                tx = calculate_cost(close_cost, pos.contracts_count, cfg.costs)
                # 到期强平：_finalize_no_roll 不释放担保，此处补释放
                strategy.cash += pos.collateral - close_cost - tx.total
                strategy._finalize_no_roll(pos, current, close_cost, tx)

        # 移仓优先（Roll Out）：仅当今天是当前持仓到期日对应的移仓日
        should_roll = (
            strategy.position is not None
            and current in roll_map
            and roll_map[current] == strategy.position.contract.maturity_date
        )
        if should_roll:
            strategy.roll_position(current, spot)
        elif strategy.position is None:
            # 波动率开关：RV 分位低于阈值时不开新仓（低波动权利金薄）
            if (
                vol_filter.enabled
                and current in rv_percentile
                and rv_percentile[current] < vol_filter.min_percentile
            ):
                equity_rows.append(
                    {
                        "date": current, "equity": strategy.equity,
                        "cash": strategy.cash, "position": "", "spot": spot,
                        "market_value": 0.0,
                        "equity_mtm": strategy.equity,
                    }
                )
                continue
            # 空仓时：若当日有可用合约则开仓
            frame = available_contracts(
                daily,
                contracts,
                current,
                "P",
                cfg.filters.min_settle,
                cfg.filters.min_volume,
                cfg.filters.min_open_interest,
                etf=etf,
                prepared=prepared,
            )
            if not frame.empty:
                strategy.open_position(current, spot)

        # 持仓市值（卖方为负）+ 市值口径权益
        mv = _position_market_value(
            daily, contracts, strategy.position, current, settle_by_date
        )
        equity_mtm = strategy.equity + mv
        equity_rows.append(
            {
                "date": current,
                "equity": strategy.equity,
                "cash": strategy.cash,
                "position": strategy.position.contract.ts_code
                if strategy.position
                else "",
                "spot": spot,
                "market_value": mv,
                "equity_mtm": equity_mtm,
            }
        )

    # 期末平仓
    if strategy.position is not None and dates:
        strategy.close_final_position(pd.Timestamp(dates[-1]))
        if equity_rows:
            equity_rows[-1]["equity"] = strategy.equity
            equity_rows[-1]["cash"] = strategy.cash
            equity_rows[-1]["position"] = ""
            equity_rows[-1]["market_value"] = 0.0
            equity_rows[-1]["equity_mtm"] = strategy.equity

    equity_curve = pd.DataFrame(equity_rows)
    trades = strategy.trades_frame()
    performance = compute_performance(
        equity_curve, trades, cfg.backtest.capital
    )

    return BacktestResult(
        strategy=strategy,
        equity_curve=equity_curve,
        performance=performance,
        config=cfg,
    )


def export_result(result: BacktestResult, path_config: BacktestConfig | None = None) -> dict:
    """导出回测结果到配置指定路径。

    Returns:
        输出文件路径字典。
    """
    cfg = path_config or result.config
    paths = {name: cfg.resolve(getattr(cfg.output, name)) for name in cfg.output.model_fields}
    for key in ("trades", "equity", "rolls"):
        path = paths[key]
        path.parent.mkdir(parents=True, exist_ok=True)
        frame = (
            result.strategy.trades_frame()
            if key == "trades"
            else result.equity_curve
            if key == "equity"
            else result.strategy.roll_log_frame()
        )
        if not frame.empty:
            frame.to_csv(path, index=False, encoding="utf-8-sig")

    fig, ax = plt.subplots(figsize=(8, 4.5))
    if not result.equity_curve.empty:
        ax.plot(
            result.equity_curve["date"],
            result.equity_curve["equity"] / cfg.backtest.capital,
            linewidth=1.2,
            color="#185FA5",
        )
        ax.axhline(1.0, color="#888780", linewidth=0.8, linestyle="--")
    ax.set_title(f"{cfg.backtest.symbol} Short Put Rolling - Equity Curve")
    ax.set_xlabel("Date")
    ax.set_ylabel("Equity / Initial Capital")
    fig.tight_layout()
    fig.savefig(paths["figure"], format="pdf")
    plt.close(fig)
    return {key: str(path) for key, path in paths.items()}
