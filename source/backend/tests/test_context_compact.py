"""上下文与 K 线无损紧凑化改造单元测试。

覆盖三项改动:
1. context.build_shared / build_round: 紧凑 JSON 无缩进空格,合法 JSON 且保持共享前缀逐字节一致;
2. quotes.MarketData.as_entry(compact=True): 用列头+二维数组表达日线,自动省略整段全 None 列并无损保留非空列;
3. collect.object_entry: 可交易标的保留 CONTEXT_BARS(60) 根紧凑日线,背景指数仅带 MARKET_CONTEXT_BARS(10) 根紧凑日线。
"""

from __future__ import annotations

import json
import unittest
from datetime import date, datetime
from decimal import Decimal

from zhixing import catalog, collect, context, indicators, quotes


def _make_market_data(count: int = 80, *, with_change_on_last: bool = True) -> quotes.MarketData:
    bars = []
    for i in range(count):
        bars.append(
            quotes.Bar(
                day=f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                open=Decimal("3.950"),
                close=Decimal("3.990"),
                high=Decimal("4.010"),
                low=Decimal("3.940"),
                volume=Decimal("123456"),
                change_pct=Decimal("0.85") if (with_change_on_last and i == count - 1) else None,
            )
        )
    q = quotes.Quote(
        symbol="510300",
        name="沪深300ETF",
        last_price=Decimal("3.990"),
        prev_close=Decimal("3.956"),
        open=Decimal("3.950"),
        high=Decimal("4.010"),
        low=Decimal("3.940"),
        change_pct=Decimal("0.85"),
        volume=Decimal("123456"),
        volume_ratio=Decimal("1.20"),
        quote_time="2026-12-29 14:00:00",
        source="腾讯",
    )
    return quotes.MarketData(quote=q, bars=tuple(bars), quote_is_today=True)


class ContextCompactTests(unittest.TestCase):
    def test_context_renders_valid_compact_json_with_aligned_prefix(self) -> None:
        shared = context.build_shared(
            输出要求="只输出 JSON",
            读取范围={"标的总数": 12},
            市场数据列表=[{"object_id": "SH_000001", "值": [1, 2, 3]}],
            账户交易流水表={"取到了": True},
        )
        prompts = context.build_round(
            shared,
            {
                "SH_510300": {"名称": "沪深300ETF", "日线": [[1, 2], [3, 4]]},
                "SZ_159941": {"名称": "纳指ETF", "日线": [[5, 6]]},
            },
            generated_at=datetime(2026, 12, 29, 14, 0, 0),
        )
        self.assertEqual(len(prompts), 2)
        self.assertNotIn("\n  ", prompts[0].text)
        parsed = json.loads(prompts[0].text)
        self.assertEqual(
            list(parsed.keys()),
            ["输出要求", "读取范围", "市场数据列表", "账户交易流水表", "交易对象数据", "生成时间"],
        )
        rep = context.prefix_report(prompts)
        self.assertTrue(rep.digests_agree)
        self.assertGreaterEqual(rep.common_prefix_chars, len(shared.rendered))

    def test_market_data_compact_is_lossless_and_much_smaller(self) -> None:
        md = _make_market_data(80, with_change_on_last=True)
        verbose = md.as_entry(bars=60, compact=False)
        compact = md.as_entry(bars=60, compact=True)

        self.assertEqual(compact["日线列"], ["日期", "开", "收", "高", "低", "成交量", "涨跌幅"])
        self.assertEqual(len(compact["近期日线"]), 60)
        self.assertEqual(compact["近期日线"][-1][2], 3.99)
        self.assertEqual(compact["近期日线"][-1][6], 0.85)
        self.assertIsNone(compact["近期日线"][0][6])

        verbose_chars = len(json.dumps(verbose, ensure_ascii=False, indent=2))
        compact_chars = len(json.dumps(compact, ensure_ascii=False, separators=(",", ":")))
        # 至少压缩 70% 以上
        self.assertLess(compact_chars, verbose_chars * 0.30)

    def test_market_data_compact_drops_all_none_optional_columns(self) -> None:
        md = _make_market_data(30, with_change_on_last=False)
        compact = md.as_entry(bars=20, compact=True)
        self.assertEqual(compact["日线列"], ["日期", "开", "收", "高", "低", "成交量"])
        self.assertEqual(len(compact["近期日线"][0]), 6)

    def test_collect_object_entry_uses_shorter_bars_for_background_indices(self) -> None:
        md = _make_market_data(80)
        ind = indicators.compute(md.bars)

        etf_obj = catalog.TradeObject(
            object_id="SH_510300", market="SH", symbol="510300",
            name="沪深300ETF", kind="交易标的", asset_type="ETF", lot_size=100,
        )
        idx_obj = catalog.TradeObject(
            object_id="SH_000001", market="SH", symbol="000001",
            name="上证指数", kind="行情对象", asset_type="股票", lot_size=100,
        )

        etf_entry = collect.object_entry(
            collect.ObjectData(obj=etf_obj, market=md, indicators=ind),
            today=date(2026, 12, 29),
        )
        idx_entry = collect.object_entry(
            collect.ObjectData(obj=idx_obj, market=md, indicators=ind),
            today=date(2026, 12, 29),
        )

        self.assertEqual(len(etf_entry["行情"]["近期日线"]), collect.CONTEXT_BARS)
        self.assertEqual(len(idx_entry["行情"]["近期日线"]), collect.MARKET_CONTEXT_BARS)
        self.assertIn("日线列", etf_entry["行情"])
        self.assertIn("日线列", idx_entry["行情"])


if __name__ == "__main__":
    unittest.main()
