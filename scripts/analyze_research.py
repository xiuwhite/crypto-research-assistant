#!/usr/bin/env python3
"""Generate a plain-language, non-trading research opinion from price history."""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path

from research_core import DataValidationError, infer_periods_per_year, load_bars


def pct(value: float | None) -> str:
    return "未知" if value is None else f"{value:.2%}"


def sma(values: list[float], window: int) -> float | None:
    return statistics.fmean(values[-window:]) if len(values) >= window else None


def trailing_return(values: list[float], observations: int) -> float | None:
    if len(values) <= observations:
        return None
    return values[-1] / values[-1 - observations] - 1.0


def max_drawdown(values: list[float]) -> float:
    peak = values[0]
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1.0)
    return worst


def make_opinion(
    csv_path: str | Path,
    *,
    asset: str,
    short_window: int = 30,
    long_window: int = 90,
    return_window: int = 30,
) -> dict:
    bars = load_bars(csv_path)
    closes = [bar.close for bar in bars]
    if short_window < 2 or long_window <= short_window or return_window < 1:
        raise ValueError("require 2 <= short-window < long-window and positive return-window")
    periods_per_year = infer_periods_per_year(bars)
    short_ma = sma(closes, short_window)
    long_ma = sma(closes, long_window)
    short_return = trailing_return(closes, return_window)
    long_return = trailing_return(closes, long_window)
    current_drawdown = closes[-1] / max(closes) - 1.0
    usable_returns = [current / previous - 1.0 for previous, current in zip(closes, closes[1:])]
    annualized_volatility = (
        statistics.stdev(usable_returns) * math.sqrt(periods_per_year)
        if len(usable_returns) >= 2
        else None
    )
    enough = len(closes) >= max(long_window, return_window + 1, 90)
    score = 0
    evidence: list[str] = []
    contrary: list[str] = []
    if short_ma is not None and closes[-1] > short_ma:
        score += 1
        evidence.append(f"最新收盘价高于 {short_window} 周期均线")
    elif short_ma is not None:
        score -= 1
        contrary.append(f"最新收盘价低于 {short_window} 周期均线")
    if short_ma is not None and long_ma is not None and short_ma > long_ma:
        score += 1
        evidence.append(f"{short_window} 周期均线高于 {long_window} 周期均线")
    elif short_ma is not None and long_ma is not None:
        score -= 1
        contrary.append(f"{short_window} 周期均线低于 {long_window} 周期均线")
    if short_return is not None and short_return > 0:
        score += 1
        evidence.append(f"近 {return_window} 个观测周期收益为正")
    elif short_return is not None:
        score -= 1
        contrary.append(f"近 {return_window} 个观测周期收益为负")
    if long_return is not None and long_return > 0:
        score += 1
        evidence.append(f"近 {long_window} 个观测周期收益为正")
    elif long_return is not None:
        score -= 1
        contrary.append(f"近 {long_window} 个观测周期收益为负")

    if not enough:
        rating = "证据不足"
        confidence = "低"
        simulation = "暂不纳入模拟结论"
    elif score >= 3:
        rating = "继续观察（价格趋势偏积极）"
        confidence = "中"
        simulation = "可纳入模拟观察名单，不形成真实交易指令"
    elif score <= -3:
        rating = "谨慎观察（价格趋势偏弱）"
        confidence = "中"
        simulation = "可纳入风险观察，不形成真实交易指令"
    else:
        rating = "继续观察（信号混合）"
        confidence = "低"
        simulation = "暂不形成方向性模拟结论"

    return {
        "schema_version": "1.0",
        "asset": asset,
        "source_file": str(Path(csv_path)),
        "data": {
            "start": bars[0].timestamp,
            "end": bars[-1].timestamp,
            "rows": len(bars),
            "latest_close": closes[-1],
            "periods_per_year": periods_per_year,
        },
        "windows": {
            "short": short_window,
            "long": long_window,
            "return": return_window,
        },
        "metrics": {
            "short_ma": short_ma,
            "long_ma": long_ma,
            "short_return": short_return,
            "long_return": long_return,
            "current_drawdown": current_drawdown,
            "max_drawdown": max_drawdown(closes),
            "annualized_volatility": annualized_volatility,
        },
        "opinion": {
            "rating": rating,
            "confidence": confidence,
            "score": score,
            "supporting_evidence": evidence,
            "contrary_evidence": contrary,
            "simulation_status": simulation,
            "scope": "价格与历史统计维度，不包含基本面、链上、订单簿或监管判断",
        },
        "invalidation_conditions": [
            f"未来 {long_window} 个观测周期内趋势条件持续失效",
            "数据源出现缺失、异常或未经解释的价格跳变",
            "加入基本面、链上或流动性证据后与价格信号冲突",
        ],
    }


def render(result: dict) -> str:
    data = result["data"]
    metrics = result["metrics"]
    opinion = result["opinion"]
    lines = [
        f"# {result['asset']} 简明研究意见",
        "",
        "> 这是基于公开历史价格数据的研究意见，不是买卖、仓位、入场或止损指令。",
        "",
        "## 结论先行",
        "",
        f"- 研究评级：**{opinion['rating']}**",
        f"- 可信度：{opinion['confidence']}",
        f"- 模拟处理：{opinion['simulation_status']}",
        f"- 研究分数：{opinion['score']}（仅价格趋势规则）",
        "",
        "## 数据范围",
        "",
        f"- 数据区间：`{data['start']}` 至 `{data['end']}`",
        f"- 数据行数：{data['rows']}",
        f"- 最新收盘价：`{data['latest_close']:.8g}`",
        f"- 年化周期数：`{data['periods_per_year']}`（根据时间戳间隔推断）",
        "",
        "## 量化摘要",
        "",
        "| 指标 | 结果 |",
        "|---|---:|",
        f"| 短周期均线 | {metrics['short_ma'] if metrics['short_ma'] is not None else '未知'} |",
        f"| 长周期均线 | {metrics['long_ma'] if metrics['long_ma'] is not None else '未知'} |",
        f"| 短周期收益 | {pct(metrics['short_return'])} |",
        f"| 长周期收益 | {pct(metrics['long_return'])} |",
        f"| 当前相对历史峰值回撤 | {pct(metrics['current_drawdown'])} |",
        f"| 历史最大回撤 | {pct(metrics['max_drawdown'])} |",
        f"| 年化波动率 | {pct(metrics['annualized_volatility'])} |",
        "",
        "## 支持证据",
        "",
    ]
    lines.extend(f"- {item}" for item in opinion["supporting_evidence"] or ["暂无"])
    lines.extend(["", "## 反面证据", ""])
    lines.extend(f"- {item}" for item in opinion["contrary_evidence"] or ["暂无"])
    lines.extend(
        [
            "",
            "## 逻辑失效条件",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in result["invalidation_conditions"])
    lines.extend(
        [
            "",
            "## 范围限制",
            "",
            f"- {opinion['scope']}",
            "- 该意见不考虑你的资金状况、风险承受能力、税务、法律身份或其他资产配置。",
            "- 不应根据这份报告直接进行真实交易；先进行独立验证和模拟记录。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    parser.add_argument("--asset", default="UNKNOWN")
    parser.add_argument("--short-window", type=int, default=30)
    parser.add_argument("--long-window", type=int, default=90)
    parser.add_argument("--return-window", type=int, default=30)
    parser.add_argument("--output", help="write JSON opinion")
    parser.add_argument("--report", help="write Markdown opinion")
    args = parser.parse_args()
    try:
        result = make_opinion(
            args.csv,
            asset=args.asset,
            short_window=args.short_window,
            long_window=args.long_window,
            return_window=args.return_window,
        )
    except (OSError, DataValidationError, ValueError) as exc:
        parser.error(str(exc))
    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.report:
        Path(args.report).write_text(render(result), encoding="utf-8")
    if not args.output and not args.report:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
