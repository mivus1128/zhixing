"""灵活每日调度轮次(1~12 轮)单元测试。"""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from zhixing import api, scheduler, state


class FlexibleScheduleTests(unittest.TestCase):
    def test_validate_allows_1_to_12_slots_and_rejects_out_of_range(self) -> None:
        cfg_3, p3 = scheduler.validate_config(["10:00", "13:45", "14:35"])
        self.assertIsNotNone(cfg_3)
        self.assertEqual(p3, [])
        self.assertEqual(cfg_3.as_text(), ("10:00", "13:45", "14:35"))

        cfg_4, p4 = scheduler.validate_config(["09:50", "11:15", "13:50", "14:35"])
        self.assertIsNotNone(cfg_4)
        self.assertEqual(p4, [])

        cfg_1, p1 = scheduler.validate_config(["14:35"])
        self.assertIsNotNone(cfg_1)
        self.assertEqual(p1, [])

        twelve = [f"{9 + i // 2:02d}:{(i % 2) * 30:02d}" for i in range(12)]
        cfg_12, p12 = scheduler.validate_config(twelve)
        self.assertIsNotNone(cfg_12)
        self.assertEqual(p12, [])

        cfg_0, p0 = scheduler.validate_config([])
        self.assertIsNone(cfg_0)
        self.assertTrue(any("1 到 12" in m for m in p0))

        thirteen = [f"{9 + i // 2:02d}:{(i % 2) * 30:02d}" for i in range(13)]
        cfg_13, p13 = scheduler.validate_config(thirteen)
        self.assertIsNone(cfg_13)
        self.assertTrue(any("1 到 12" in m for m in p13))

    def test_plan_day_and_api_roundtrip_with_4_slots(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = state.Store(root / "runtime")
            app = api.App(store=store, archive_root=root / "archives")

            resp = api.put_schedule(
                app,
                api.Request(
                    method="PUT",
                    path="/api/settings/schedule",
                    body={
                        "时点": ["09:50", "11:15", "13:50", "14:35"],
                        "原因": "合并下午空转轮次并避开开盘前 20 分钟噪音",
                    },
                ),
            )
            self.assertEqual(resp.status, 200)

            got = api.get_schedule(app, api.Request(method="GET", path="/api/settings/schedule"))
            self.assertEqual(got.status, 200)
            self.assertEqual(got.payload["data"]["时点"], ["09:50", "11:15", "13:50", "14:35"])

            plan = scheduler.plan_day(date(2026, 12, 29), config=store.schedule())
            self.assertEqual(len(plan.slots), 4)
            rep = scheduler.day_report(plan, now=datetime(2026, 12, 29, 12, 0, 0), fired=[0, 1])
            self.assertEqual(len(rep["时点"]), 4)
            self.assertEqual(rep["状态计数"].get(scheduler.FIRED), 2)
            self.assertEqual(rep["状态计数"].get(scheduler.PENDING), 2)


if __name__ == "__main__":
    unittest.main()
