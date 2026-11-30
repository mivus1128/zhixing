"""针对 2026-10~11 AI 长期空仓死锁修复的单元测试。

覆盖四项改动:
1. quotes.reconcile_today_bar: 盘中用 3 位快照对齐当日日线,消除低价 ETF 2 位舍入分歧;
2. MarketData.as_entry: 带出显式行情口径说明;
3. prompts: 明确数据边界、盘中决策定位、精度容差与废止旧改判条件,且不破坏解析契约;
4. tradingdays: 覆盖 2027 年国务院官方节假日并满足年底 45 天启动校验。
"""

from __future__ import annotations

import re
import unittest
from datetime import date
from decimal import Decimal

from zhixing import indicators, model, prompts, quotes, tradingdays


class QuoteReconcileTests(unittest.TestCase):
    def _sample_bars(self) -> tuple[quotes.Bar, ...]:
        return (
            quotes.Bar(
                day="2026-11-19",
                open=Decimal("0.33"),
                close=Decimal("0.34"),
                high=Decimal("0.34"),
                low=Decimal("0.33"),
                volume=Decimal("100000"),
                change_pct=Decimal("0.50"),
            ),
            quotes.Bar(
                day="2026-11-20",
                open=Decimal("0.33"),
                close=Decimal("0.35"),
                high=Decimal("0.35"),
                low=Decimal("0.33"),
                volume=Decimal("250000"),
                change_pct=Decimal("2.94"),
            ),
        )

    def _sample_quote(self) -> quotes.Quote:
        return quotes.Quote(
            symbol="512170",
            name="医疗ETF华宝",
            last_price=Decimal("0.345"),
            prev_close=Decimal("0.335"),
            open=Decimal("0.334"),
            high=Decimal("0.347"),
            low=Decimal("0.332"),
            change_pct=Decimal("2.99"),
            volume=Decimal("250000"),
            quote_time="2026-11-20 14:46:00",
            source="腾讯",
        )

    def test_reconcile_aligns_today_bar_ohlc_with_3_decimal_snapshot(self) -> None:
        bars = self._sample_bars()
        quote = self._sample_quote()
        aligned = quotes.reconcile_today_bar(quote, bars, date(2026, 11, 20))

        # 历史日线原样保留
        self.assertEqual(aligned[0], bars[0])
        # 当日日线开/高/低/收/涨跌幅与快照逐位对齐,成交量保留原值
        today_bar = aligned[-1]
        self.assertEqual(today_bar.day, "2026-11-20")
        self.assertEqual(today_bar.open, Decimal("0.334"))
        self.assertEqual(today_bar.close, Decimal("0.345"))
        self.assertEqual(today_bar.high, Decimal("0.347"))
        self.assertEqual(today_bar.low, Decimal("0.332"))
        self.assertEqual(today_bar.change_pct, Decimal("2.99"))
        self.assertEqual(today_bar.volume, Decimal("250000"))

    def test_reconcile_leaves_non_today_bars_untouched(self) -> None:
        bars = self._sample_bars()
        quote = self._sample_quote()
        aligned = quotes.reconcile_today_bar(quote, bars, date(2026, 11, 21))
        self.assertEqual(aligned, bars)

    def test_reconcile_handles_missing_quote_last_price(self) -> None:
        bars = self._sample_bars()
        quote = quotes.Quote(symbol="512170", name="医疗ETF华宝", last_price=None, prev_close=None)
        aligned = quotes.reconcile_today_bar(quote, bars, date(2026, 11, 20))
        self.assertEqual(aligned, bars)

    def test_market_data_as_entry_includes_precision_note(self) -> None:
        bars = quotes.reconcile_today_bar(self._sample_quote(), self._sample_bars(), date(2026, 11, 20))
        md = quotes.MarketData(quote=self._sample_quote(), bars=bars, quote_is_today=True)
        entry = md.as_entry()
        self.assertEqual(entry["口径说明"], quotes.MARKET_DATA_NOTE)
        self.assertEqual(entry["近期日线"][-1]["收"], 0.345)
        self.assertEqual(entry["快照"]["最新价"], 0.345)

    def test_indicators_use_reconciled_today_bar(self) -> None:
        base = [
            quotes.Bar(
                day=f"2026-09-{i:02d}",
                open=Decimal("0.33"),
                close=Decimal("0.33"),
                high=Decimal("0.34"),
                low=Decimal("0.32"),
                volume=Decimal("100000"),
            )
            for i in range(1, 21)
        ]
        bars = (*base, quotes.Bar(
            day="2026-11-20",
            open=Decimal("0.33"),
            close=Decimal("0.35"),
            high=Decimal("0.35"),
            low=Decimal("0.33"),
            volume=Decimal("250000"),
        ))
        aligned = quotes.reconcile_today_bar(self._sample_quote(), bars, date(2026, 11, 20))
        ind_raw = indicators.compute(bars)
        ind_aligned = indicators.compute(aligned)
        self.assertNotEqual(ind_raw.ma5, ind_aligned.ma5)
        self.assertAlmostEqual(ind_aligned.ma5 or 0.0, (0.33 * 4 + 0.345) / 5, places=6)


class PromptsContractTests(unittest.TestCase):
    def test_prompts_have_no_six_digit_codes(self) -> None:
        self.assertIsNone(re.search(r"\b\d{6}\b", prompts.SYSTEM_PROMPT + prompts.OUTPUT_SPEC))

    def test_output_spec_preserves_all_contract_keys_and_actions(self) -> None:
        for key in ("object_id", "操作", "理由", "风险", "置信度", "改判条件", "指令"):
            self.assertIn(key, prompts.OUTPUT_SPEC)
        for action in model.ACTIONS:
            self.assertIn(action, prompts.OUTPUT_SPEC)

    def test_prompts_explicitly_unblock_deadlocks(self) -> None:
        self.assertIn("不提供", prompts.SYSTEM_PROMPT)
        self.assertIn("溢折价", prompts.SYSTEM_PROMPT)
        self.assertIn("盘中交易时段", prompts.SYSTEM_PROMPT)
        self.assertIn("尚未收盘", prompts.SYSTEM_PROMPT)
        self.assertIn("±0.005", prompts.SYSTEM_PROMPT)
        self.assertIn("已废止", prompts.HISTORY_NOTE)
        # 确认系统提示词保持纯客观中性,不含具体方向或策略引导
        for nudging in ("踏空风险", "不逆势抄底", "小仓位分批建仓", "MACD 动能为正"):
            self.assertNotIn(nudging, prompts.SYSTEM_PROMPT)


class TradingDays2027Tests(unittest.TestCase):
    def test_2027_calendar_is_covered_and_verified(self) -> None:
        self.assertTrue(tradingdays.covers(2027))
        cal = tradingdays.calendar_for(2027)
        self.assertTrue(cal.verified)
        self.assertIn("国办发明电〔2026〕10号", cal.source)
        self.assertIsNone(tradingdays.assert_covers(*tradingdays.required_years(date(2026, 11, 20))))
        self.assertIsNone(tradingdays.assert_ready_for_live(2026, 2027))

    def test_2027_holidays_and_makeup_workdays(self) -> None:
        # 2027 春节除夕 2/5 至初七 2/12 休市
        for d in (
            date(2027, 1, 1),
            date(2027, 2, 5), date(2027, 2, 8), date(2027, 2, 12),
            date(2027, 4, 5),
            date(2027, 5, 3), date(2027, 5, 5),
            date(2027, 6, 9),
            date(2027, 9, 15),
            date(2027, 10, 1), date(2027, 10, 7),
        ):
            self.assertFalse(tradingdays.is_trading_day(d), f"{d} 应休市")

        # 调休补班的周末 A 股照样休市
        for d in (
            date(2027, 1, 31),
            date(2027, 2, 14),
            date(2027, 5, 8),
            date(2027, 9, 26),
            date(2027, 10, 9),
        ):
            self.assertFalse(tradingdays.is_trading_day(d), f"调休周末 {d} 应休市")

        # 节后首个正常工作日开市
        for d in (date(2027, 1, 4), date(2027, 2, 15), date(2027, 10, 8)):
            self.assertTrue(tradingdays.is_trading_day(d), f"{d} 应开市")


if __name__ == "__main__":
    unittest.main()
