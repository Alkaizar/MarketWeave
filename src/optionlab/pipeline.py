"""分析流水线：load → validate → analyze → export。

研究发现的登记与 paper_ready 素材导出在本模块完成；
每条记录都写入数据指纹、代码 commit、配置摘要与生成命令，供论文复现。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from optionlab.analytics.chain import build_chain
from optionlab.analytics.surface import build_iv_points
from optionlab.config import PROJECT_ROOT, ProjectConfig, load_config
from optionlab.io.loaders import (
    load_option_contracts,
    load_option_daily,
    load_underlying,
)
from optionlab.schema.validate import ValidationReport, validate_frames

DATA_FILES = ("etf_daily", "option_contracts", "option_daily")


@dataclass(frozen=True)
class AnalysisResult:
    """一次分析的全部产物。"""

    symbol: str
    trade_date: str
    chain: pd.DataFrame
    iv_points: pd.DataFrame
    validation: ValidationReport
    finding_id: str
    finding_path: Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _data_fingerprint(config: ProjectConfig, symbol: str) -> dict[str, str]:
    fingerprints: dict[str, str] = {}
    for name in DATA_FILES:
        filename = getattr(config.data, name)
        path = config.data_root / symbol / filename
        fingerprints[name] = _sha256(path) if path.is_file() else "MISSING"
    return fingerprints


def _next_finding_id(findings_dir: Path) -> str:
    findings_dir.mkdir(parents=True, exist_ok=True)
    used = {
        int(path.stem.split("_", 1)[1])
        for path in findings_dir.glob("F*.md")
        if path.stem.split("_", 1)[-1].isdigit()
    }
    number = max(used, default=0) + 1
    return f"F{number:03d}"


def _write_finding(
    config: ProjectConfig,
    symbol: str,
    trade_date: str,
    command: str,
    report: ValidationReport,
    chain_rows: int,
    iv_rows: int,
) -> tuple[str, Path]:
    finding_id = _next_finding_id(config.resolve(config.research.findings_dir))
    path = config.resolve(config.research.findings_dir) / f"{finding_id}_{symbol}_{trade_date}.md"
    created = datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [
        f"# {finding_id} — {symbol} {trade_date}",
        "",
        "## 假设与范围",
        "",
        "- 研究问题：待填写（本研究记录只固化证据链，结论由研究者填写）。",
        f"- 标的：{symbol}；交易日：{trade_date}。",
        f"- 定价字段：{config.analysis.price_field}；手续费与保证金假设：待填写。",
        "",
        "## 数据指纹",
        "",
        "| 数据集 | SHA256 |",
        "| --- | --- |",
    ]
    for name, digest in _data_fingerprint(config, symbol).items():
        lines.append(f"| {name} | `{digest}` |")
    lines += [
        "",
        "## 参数与代码版本",
        "",
        f"- 无风险利率：{config.analysis.risk_free_rate!r}；"
        f"分红率：{config.analysis.dividend_yield!r}。",
        f"- 最小成交量：{config.analysis.min_volume}；"
        f"最小持仓量：{config.analysis.min_open_interest}。",
        f"- 代码 commit：`{_git_commit() or '未提交'}`。",
        f"- 生成命令：`{command}`。",
        f"- 创建时间：{created}。",
        "",
        "## 结果",
        "",
        f"- 期权链行数：{chain_rows}；IV 数据点：{iv_rows}。",
        f"- 校验问题数：{len(report.issues)}。",
        "- 结论与图表引用：待填写。",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")

    registry_path = config.resolve(config.research.registry)
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    header = ["finding_id", "symbol", "trade_date", "commit", "command", "finding_file"]
    row = [
        finding_id,
        symbol,
        trade_date,
        _git_commit() or "",
        command,
        path.relative_to(PROJECT_ROOT).as_posix(),
    ]
    write_header = not registry_path.exists()
    with registry_path.open("a", encoding="utf-8", newline="") as handle:
        import csv

        writer = csv.writer(handle)
        if write_header:
            writer.writerow(header)
        writer.writerow(row)
    return finding_id, path


def _export_paper_assets(
    config: ProjectConfig,
    finding_id: str,
    symbol: str,
    chain: pd.DataFrame,
    iv_points: pd.DataFrame,
) -> None:
    target = config.paper_ready_dir / finding_id
    target.mkdir(parents=True, exist_ok=True)

    chain.to_csv(target / f"chain_{symbol}.csv", index=False, encoding="utf-8-sig")
    if not chain.empty:
        latex = chain.head(20).to_latex(index=False, escape=True)
        (target / f"chain_{symbol}.tex").write_text(str(latex), encoding="utf-8")
    iv_points.to_csv(target / f"iv_points_{symbol}.csv", index=False, encoding="utf-8-sig")

    if not iv_points.empty:
        fig, ax = plt.subplots(figsize=(7.0, 4.2))
        for side, marker in (("C", "o"), ("P", "x")):
            subset = iv_points.loc[iv_points["call_put"].eq(side)]
            if subset.empty:
                continue
            ax.scatter(
                subset["moneyness"],
                subset["iv"],
                marker=marker,
                s=18,
                label="认购" if side == "C" else "认沽",
            )
        ax.set_xlabel("log(S/K)")
        ax.set_ylabel("隐含波动率")
        ax.set_title(f"{symbol} IV 数据点")
        ax.legend()
        fig.tight_layout()
        fig.savefig(target / f"iv_{symbol}.pdf", format="pdf")
        fig.savefig(target / f"iv_{symbol}.svg", format="svg")
        plt.close(fig)


def run_analysis(
    symbol: str,
    trade_date: str,
    config: ProjectConfig | None = None,
    command: str = "optionlab run",
) -> AnalysisResult:
    """执行一次分析并登记研究发现。

    Args:
        symbol: 六位 ETF 代码。
        trade_date: YYYYMMDD 交易日。
        config: 配置；为空时加载默认配置。
        command: 写入登记的实际命令。

    Returns:
        分析结果与发现路径。
    """
    cfg = config or load_config()
    if symbol not in {item.symbol for item in cfg.underlyings}:
        raise ValueError(f"标的未在配置中登记: {symbol}")

    etf_daily = load_underlying(cfg, symbol)
    contracts = load_option_contracts(cfg, symbol)
    daily = load_option_daily(cfg, symbol)
    report = validate_frames(etf_daily, contracts, daily)

    chain = build_chain(
        contracts,
        daily,
        trade_date,
        price_field=cfg.analysis.price_field,
        min_volume=cfg.analysis.min_volume,
        min_open_interest=cfg.analysis.min_open_interest,
    )
    iv_points = build_iv_points(contracts, daily, etf_daily, trade_date, cfg.analysis)

    finding_id, finding_path = _write_finding(
        cfg, symbol, trade_date, command, report, len(chain), len(iv_points)
    )
    _export_paper_assets(cfg, finding_id, symbol, chain, iv_points)

    return AnalysisResult(
        symbol=symbol,
        trade_date=trade_date,
        chain=chain,
        iv_points=iv_points,
        validation=report,
        finding_id=finding_id,
        finding_path=finding_path,
    )


def run_validation(config: ProjectConfig | None = None) -> ValidationReport:
    """校验配置中全部标的的原始数据。"""
    cfg = config or load_config()
    combined = ValidationReport()
    for item in cfg.underlyings:
        report = validate_frames(
            load_underlying(cfg, item.symbol),
            load_option_contracts(cfg, item.symbol),
            load_option_daily(cfg, item.symbol),
        )
        combined.issues.extend(report.issues)
        combined.row_counts[item.symbol] = sum(report.row_counts.values())
    return combined


def config_digest(config: ProjectConfig) -> str:
    """生成配置摘要，供研究发现登记引用。"""
    payload = config.model_dump_json(sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def write_json(data: object, path: Path) -> None:
    """以 UTF-8 写 JSON，供统计产物落盘。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
