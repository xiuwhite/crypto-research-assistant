#!/usr/bin/env python3
"""Convert a backtest result JSON into a versioned Markdown research report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def percent(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.2%}"


def render(result: dict) -> str:
    data = result["data"]
    strategy = result["strategy"]
    assumptions = result["assumptions"]
    metrics = result["metrics"]
    benchmark = result.get("benchmark")
    sharpe = metrics["sharpe_zero_rate"]
    lines = [
        "# 加密资产回测研究报告",
        "",
        "> 仅用于研究与模拟，不构成投资建议，也不代表未来表现。",
        "",
        "## 实验信息",
        "",
        f"- 结果格式版本：`{result['schema_version']}`",
        f"- 生成时间（UTC）：`{result['generated_at']}`",
        f"- 数据区间：`{data['start']}` 至 `{data['end']}`",
        f"- 样本行数：{data['rows']}",
        f"- 策略：`{strategy['name']}`",
        f"- 信号语义：{strategy['positioning']}",
        "",
        "## 成本与假设",
        "",
        f"- 手续费：{assumptions['fee_bps']:.2f} bps/换手",
        f"- 滑点：{assumptions['slippage_bps']:.2f} bps/换手",
        f"- 年化周期数：{assumptions['periods_per_year']}",
        f"- 年化周期来源：{assumptions.get('periods_per_year_source', 'unknown')}",
        f"- 杠杆：{assumptions['leverage']:.1f}×（无借贷）",
        "",
        "## 结果",
        "",
        "| 指标 | 数值 |",
        "|---|---:|",
        f"| 总收益 | {percent(metrics['total_return'])} |",
        f"| 年化收益 | {percent(metrics['annualized_return'])} |",
        f"| 年化波动率 | {percent(metrics['annualized_volatility'])} |",
        f"| 最大回撤 | {percent(metrics['max_drawdown'])} |",
        f"| Sharpe（无风险利率为 0） | {f'{sharpe:.3f}' if sharpe is not None else 'N/A'} |",
        f"| 交易次数 | {metrics['trades']} |",
        f"| 累计换手 | {metrics['turnover']:.2f} |",
        "",
    ]
    if benchmark:
        benchmark_metrics = benchmark["metrics"]
        lines.extend(
            [
                "## 同期基准",
                "",
                f"- 基准：`{benchmark['name']}`",
                f"- 总收益：{percent(benchmark_metrics['total_return'])}",
                f"- 最大回撤：{percent(benchmark_metrics['max_drawdown'])}",
                f"- 策略相对基准总收益差：{percent(metrics['total_return'] - benchmark_metrics['total_return'])}",
                "",
            ]
        )
    if data["rows"] < max(90, assumptions["periods_per_year"] // 4):
        lines.extend(
            [
                "> 警告：样本少于 90 个周期或约四分之一年的数据，年化指标极不稳定，不应据此作出结论。",
                "",
            ]
        )
    lines.extend(
        [
        "## 研究判断",
        "",
        "- 事实：以上数值来自指定数据和明确成本假设下的历史模拟。",
        "- 推断：单次回测不能证明策略具有持续优势，必须补充基准、样本外和参数敏感性测试。",
        "- 反面证据：待补充。",
        "- 逻辑失效条件：待补充。",
        "- 结论：证据不足，保留为研究实验。",
        "",
        "## 局限性",
        "",
        "该结果不包含实时成交队列、市场冲击、交易所故障、税务或监管变化；历史表现不能保证未来结果。",
        "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", help="backtest result JSON")
    parser.add_argument("--output", help="write Markdown to this path")
    args = parser.parse_args()
    try:
        result = json.loads(Path(args.result).read_text(encoding="utf-8"))
        report = render(result)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        parser.error(f"invalid result file: {exc}")
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
