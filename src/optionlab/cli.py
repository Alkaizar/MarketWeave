"""命令行入口。

用法：
    optionlab validate
    optionlab chain --symbol 159915 --date 20260924
    optionlab run --symbol 159915 --date 20260924
    optionlab backtest [--config config/options/backtest.yaml] [--no-net-credit]
"""

from __future__ import annotations

import argparse

from optionlab.analytics.chain import build_chain
from optionlab.config import load_config
from optionlab.io.loaders import load_option_contracts, load_option_daily
from optionlab.pipeline import run_analysis, run_validation


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="optionlab", description="ETF 期权分析")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="校验原始数据")
    validate.add_argument("--config", default=None, help="配置文件路径")

    chain = subparsers.add_parser("chain", help="构建横截面期权链")
    chain.add_argument("--symbol", required=True, help="六位 ETF 代码")
    chain.add_argument("--date", required=True, help="交易日 YYYYMMDD")
    chain.add_argument("--config", default=None, help="配置文件路径")
    chain.add_argument("--output", default=None, help="输出 CSV 路径")

    run = subparsers.add_parser("run", help="跑通分析并登记发现")
    run.add_argument("--symbol", required=True, help="六位 ETF 代码")
    run.add_argument("--date", required=True, help="交易日 YYYYMMDD")
    run.add_argument("--config", default=None, help="配置文件路径")

    backtest = subparsers.add_parser("backtest", help="卖沽移仓回测")
    backtest.add_argument("--config", default=None, help="回测配置文件路径")
    backtest.add_argument(
        "--no-net-credit",
        action="store_true",
        help="关闭净贷记滚仓，跑基线对照",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 主入口，返回退出码。"""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "backtest":
        from optionlab.backtest import load_backtest_config, run_backtest
        from optionlab.backtest.engine import export_result

        bt_config = load_backtest_config(args.config)
        result = run_backtest(bt_config, net_credit_enabled=not args.no_net_credit)
        paths = export_result(result, bt_config)
        perf = result.performance
        mode = "净贷记滚仓" if bt_config.strategy.net_credit_roll.enabled else "基线"
        print(
            f"回测完成（{mode}）：{result.equity_curve.shape[0]} 个交易日，"
            f"{perf.total_trades} 笔交易"
        )
        print(
            f"累计收益 {perf.total_return:.2%}，年化 {perf.annualized_return:.2%}，"
            f"最大回撤 {perf.max_drawdown:.2%}，胜率 {perf.win_rate:.2%}"
        )
        print(f"已实现损益 {perf.realized_pnl:.2f}，滚仓净现金流 {perf.net_roll_cash_flow:.2f}")
        print(f"输出目录：{paths['trades']}")
        return 0

    config = load_config(args.config)

    if args.command == "validate":
        report = run_validation(config)
        for issue in report.issues:
            print(f"[{issue.code}] {issue.dataset}: {issue.message}")
        print(
            f"校验完成：{len(report.issues)} 个问题，"
            f"行数统计 {report.row_counts}"
        )
        return 0 if report.ok else 1

    if args.command == "chain":
        contracts = load_option_contracts(config, args.symbol)
        daily = load_option_daily(config, args.symbol)
        frame = build_chain(
            contracts,
            daily,
            args.date,
            price_field=config.analysis.price_field,
            min_volume=config.analysis.min_volume,
            min_open_interest=config.analysis.min_open_interest,
        )
        if args.output:
            from pathlib import Path

            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            frame.to_csv(output, index=False, encoding="utf-8-sig")
            print(f"已写入 {output}（{len(frame)} 行）")
        else:
            print(frame.to_string(index=False))
        return 0

    if args.command == "run":
        # 只记录可移植的子命令与参数，不写入本机解释器路径
        command = f"optionlab run --symbol {args.symbol} --date {args.date}"
        result = run_analysis(
            symbol=args.symbol,
            trade_date=args.date,
            config=config,
            command=command,
        )
        print(
            f"发现 {result.finding_id}：链 {len(result.chain)} 行，"
            f"IV 点 {len(result.iv_points)}，校验问题 {len(result.validation.issues)}"
        )
        print(f"登记文件：{result.finding_path}")
        return 0

    parser.error("未知命令")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
