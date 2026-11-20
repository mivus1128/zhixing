"""账户解析纯函数回归测试。全部为虚构数据,不调用任何外部接口。"""

from decimal import Decimal
import unittest

from zhixing.collect import MODEL_CASH_NOTE, account_entry, model_account_summary
from zhixing.eastmoney import EastmoneyError, parse_asset_and_position


class AccountMappingTests(unittest.TestCase):
    def parse(self, fields=None, *, data_as_list=False):
        node = {"Zzc": "1000", "Kyzj": "800", "Zjye": "7", "Djzj": "0", "Zxsz": "1000"}
        node.update(fields or {})
        return parse_asset_and_position({"Status": 0, "Data": [node] if data_as_list else node})

    @staticmethod
    def position(symbol="510001", value="200"):
        row = {"Zqdm": symbol, "Zqmc": "虚构测试ETF", "Zqsl": "100", "Kysl": "100", "Zxjg": "2"}
        if value is not None:
            row["Zxsz"] = value
        return row

    def test_explicit_empty_positions(self):
        report = self.parse({"positions": []})
        self.assertEqual(report.securities_value, Decimal("0"))
        self.assertEqual(report.positions, ())
        self.assertTrue(any("明确返回空持仓" in note for note in report.notes))

    def test_uppercase_empty_positions(self):
        self.assertEqual(self.parse({"Positions": []}).securities_value, Decimal("0"))

    def test_positions_omitted_is_unknown(self):
        self.assertIsNone(self.parse().securities_value)

    def test_null_positions_is_unknown(self):
        self.assertIsNone(self.parse({"positions": None}).securities_value)

    def test_wrong_type_positions_is_unknown(self):
        self.assertIsNone(self.parse({"positions": {}}).securities_value)

    def test_invalid_position_rows_not_treated_as_empty(self):
        self.assertIsNone(self.parse({"positions": [None, {"Zqdm": "invalid"}]}).securities_value)

    def test_complete_position_values_are_summed(self):
        report = self.parse({"positions": [self.position(), self.position("510002", "300")]})
        self.assertEqual(report.securities_value, Decimal("500"))

    def test_all_missing_position_values_stay_unknown(self):
        self.assertIsNone(self.parse({"positions": [self.position(value=None)]}).securities_value)

    def test_partial_position_values_not_returned_as_total(self):
        report = self.parse({"positions": [self.position(), self.position("510002", None)]})
        self.assertIsNone(report.securities_value)

    def test_zero_position_value_is_valid(self):
        self.assertEqual(self.parse({"positions": [self.position(value="0")]}).securities_value, Decimal("0"))

    def test_list_data_shape(self):
        self.assertEqual(self.parse({"positions": []}, data_as_list=True).securities_value, Decimal("0"))

    def test_funds_are_preserved(self):
        report = self.parse({"positions": []})
        self.assertEqual(report.total_asset, Decimal("1000"))
        self.assertEqual(report.available_cash, Decimal("800"))
        self.assertEqual(report.cash_balance, Decimal("7"))
        self.assertEqual(report.frozen_cash, Decimal("0"))
        self.assertTrue(report.usable)

    def test_existing_summary_contract_preserved(self):
        summary = self.parse({"positions": []}).as_summary()
        self.assertEqual(summary["证券市值"], 0)
        self.assertEqual(summary["持仓数量"], 0)
        self.assertEqual(summary["持仓列表"], [])
        self.assertIn("说明", summary)
        self.assertIn("账户标识", summary)
        self.assertNotIn("账户ID", summary)

    def test_unknown_serializes_to_null_not_zero(self):
        self.assertIsNone(self.parse().as_summary()["证券市值"])

    def test_missing_account_data_is_still_rejected(self):
        with self.assertRaises(EastmoneyError):
            parse_asset_and_position({"Status": 0, "Data": []})


class ModelAccountSummaryTests(unittest.TestCase):
    """模型那份不给资金余额,界面那份照旧给。"""

    def report(self, positions=None):
        node = {"Zzc": "1000", "Kyzj": "1000", "Zjye": "0", "Djzj": "0"}
        if positions is not None:
            node["positions"] = positions
        return parse_asset_and_position({"Status": 0, "Data": node})

    def test_model_summary_hides_cash_balance(self):
        summary = model_account_summary(self.report([]))
        self.assertNotIn("资金余额", summary)
        self.assertEqual(summary["可用资金"], 1000)
        self.assertEqual(summary["总资产"], 1000)
        self.assertIn(MODEL_CASH_NOTE, summary["说明"])

    def test_existing_notes_are_kept(self):
        summary = model_account_summary(self.report([]))
        self.assertTrue(any("明确返回空持仓" in note for note in summary["说明"]))

    def test_note_added_when_parser_has_none(self):
        row = {"Zqdm": "510001", "Zqmc": "虚构测试ETF", "Zqsl": "100", "Kysl": "100", "Zxsz": "200"}
        report = self.report([row])
        self.assertNotIn("说明", report.as_summary())
        self.assertEqual(model_account_summary(report)["说明"], [MODEL_CASH_NOTE])

    def test_interface_summary_still_has_cash_balance(self):
        report = self.report([])
        model_account_summary(report)          # 不能顺手改掉原对象
        self.assertIn("资金余额", report.as_summary())

    def test_account_entry_uses_model_summary(self):
        entry = account_entry(self.report([]), None)
        self.assertNotIn("资金余额", entry["账户"])
        self.assertIn(MODEL_CASH_NOTE, entry["账户"]["说明"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
