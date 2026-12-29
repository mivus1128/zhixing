"""V2 优势融合与推理强度支持单元测试。

覆盖三项改动:
1. indicators: 半年线/年线、价格相对 MA20、MA20 5日斜率、量能均线/倍率、120/250日涨跌幅与 250日区间位置;
2. prompts: 保持纯客观无引导、吸收 V2 防重复挂单与无持仓客观定调纪律、剔除 V2 保守口头禅;
3. model / state / api: 可选 reasoning_effort 的校验、请求透传、落盘恢复与旧前端向后兼容。
"""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from zhixing import api, indicators, model, prompts, quotes, state


def _make_bars(count: int, *, base_price: float = 1.0, step: float = 0.01, base_vol: float = 100000.0) -> list[quotes.Bar]:
    bars: list[quotes.Bar] = []
    for i in range(count):
        close = round(base_price + i * step, 4)
        vol = base_vol * (2.0 if i >= count - 5 else 1.0)
        bars.append(
            quotes.Bar(
                day=f"2026-01-{(i % 28) + 1:02d}",
                open=Decimal(str(close)),
                close=Decimal(str(close)),
                high=Decimal(str(round(close + 0.02, 4))),
                low=Decimal(str(round(max(0.01, close - 0.02), 4))),
                volume=Decimal(str(int(vol))),
            )
        )
    return bars


class V2IndicatorsTests(unittest.TestCase):
    def test_long_horizon_and_volume_indicators_computed_from_260_bars(self) -> None:
        bars = _make_bars(260, base_price=1.0, step=0.01, base_vol=100000.0)
        ind = indicators.compute(bars)
        entry = ind.as_entry()

        self.assertIsNotNone(ind.ma120)
        self.assertIsNotNone(ind.ma250)
        self.assertIsNotNone(ind.dist_ma20_pct)
        self.assertIsNotNone(ind.ma20_slope_5d)
        self.assertGreater(ind.ma20_slope_5d or 0.0, 0.0)
        self.assertEqual(ind.vol_ma5, 200000.0)
        self.assertEqual(ind.vol_ma20, 125000.0)
        self.assertEqual(ind.vol_ratio_5_20, 1.6)
        self.assertIsNotNone(ind.change_120d)
        self.assertIsNotNone(ind.change_250d)
        self.assertIsNotNone(ind.pos_250d_pct)
        self.assertGreater(ind.pos_250d_pct or 0.0, 95.0)
        self.assertLessEqual(ind.pos_250d_pct or 0.0, 100.0)

        self.assertEqual(entry["均线"]["MA120"], ind.ma120)
        self.assertEqual(entry["均线"]["MA250"], ind.ma250)
        self.assertEqual(entry["均线"]["价格相对MA20%"], ind.dist_ma20_pct)
        self.assertEqual(entry["均线"]["MA20斜率5日%"], ind.ma20_slope_5d)
        self.assertEqual(entry["量能"]["VOL_MA5"], 200000.0)
        self.assertEqual(entry["量能"]["VOL_MA20"], 125000.0)
        self.assertEqual(entry["量能"]["量能倍率"], 1.6)
        self.assertEqual(entry["区间涨跌幅%"]["近120日"], ind.change_120d)
        self.assertEqual(entry["区间涨跌幅%"]["近250日"], ind.change_250d)
        self.assertEqual(entry["近250日区间位置%"], ind.pos_250d_pct)

    def test_insufficient_bars_return_none_never_zero(self) -> None:
        bars = _make_bars(60)
        ind = indicators.compute(bars)
        self.assertIsNotNone(ind.ma60)
        self.assertIsNone(ind.ma120)
        self.assertIsNone(ind.ma250)
        self.assertIsNone(ind.change_120d)
        self.assertIsNone(ind.change_250d)
        self.assertIsNone(ind.pos_250d_pct)


class V2FusionPromptTests(unittest.TestCase):
    def test_prompt_absorbs_v2_discipline_without_conservative_bias(self) -> None:
        text = prompts.SYSTEM_PROMPT
        self.assertIn("无持仓只表示不能卖出,不构成禁止买入理由", text)
        self.assertIn("优先输出 cancel", text)
        self.assertIn("交易成本(客观事实)", text)
        for forbidden in ("优先输出 hold", "不要为了交易而交易", "二次确认"):
            self.assertNotIn(forbidden, text)


class ReasoningEffortTests(unittest.TestCase):
    def test_build_request_includes_reasoning_effort_when_set(self) -> None:
        t_high = model.ModelTarget(
            name="gpt-6.2-sol",
            provider="relay",
            base_url="https://example.com/v1",
            reasoning_effort="high",
        )
        req = model.build_request(t_high, system_prompt="sys", user_text="usr")
        self.assertEqual(req["reasoning_effort"], "high")
        self.assertEqual(t_high.as_public()["reasoning_effort"], "high")

        t_default = model.ModelTarget(
            name="gpt-6.2-sol",
            provider="relay",
            base_url="https://example.com/v1",
        )
        req_default = model.build_request(t_default, system_prompt="sys", user_text="usr")
        self.assertNotIn("reasoning_effort", req_default)
        self.assertNotIn("reasoning_effort", t_default.as_public())

        for strong in ("xhigh", "max"):
            t_strong = model.ModelTarget(
                name="gpt-6.3-astra",
                provider="relay",
                base_url="https://example.com/v1",
                reasoning_effort=strong,
            )
            self.assertEqual(
                model.build_request(t_strong, system_prompt="sys", user_text="usr")["reasoning_effort"],
                strong,
            )

        with self.assertRaises(model.ModelError):
            model.ModelTarget(
                name="gpt-6.2-sol",
                provider="relay",
                base_url="https://example.com/v1",
                reasoning_effort="extreme",
            )

    def test_state_and_api_persist_and_preserve_reasoning_effort(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = state.Store(root / "runtime")
            app = api.App(store=store, archive_root=root / "archives")

            r1 = api.put_model(
                app,
                api.Request(
                    method="PUT",
                    path="/api/settings/model",
                    body={
                        "接口地址": "https://example.com/v1",
                        "模型": "gpt-6.2-sol",
                        "提供方": "relay",
                        "协议": "openai_chat",
                        "推理强度": "high",
                        "密钥": "sk-test-1234",
                    },
                ),
            )
            self.assertEqual(r1.status, 200)
            self.assertEqual(store.model().reasoning_effort, "high")
            self.assertEqual(store.model().to_target().reasoning_effort, "high")

            # 旧前端不传「推理强度」时应保留现值 high,不得意外清空
            r2 = api.put_model(
                app,
                api.Request(
                    method="PUT",
                    path="/api/settings/model",
                    body={
                        "接口地址": "https://example.com/v1",
                        "模型": "gpt-6.2-sol",
                        "提供方": "relay",
                        "协议": "openai_chat",
                        "密钥": "",
                    },
                ),
            )
            self.assertEqual(r2.status, 200)
            self.assertEqual(store.model().reasoning_effort, "high")

            # 非法推理强度被明确拒绝
            r3 = api.put_model(
                app,
                api.Request(
                    method="PUT",
                    path="/api/settings/model",
                    body={
                        "接口地址": "https://example.com/v1",
                        "模型": "gpt-6.2-sol",
                        "提供方": "relay",
                        "协议": "openai_chat",
                        "推理强度": "ultra",
                        "密钥": "",
                    },
                ),
            )
            self.assertEqual(r3.status, 400)


if __name__ == "__main__":
    unittest.main()
