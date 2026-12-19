"""Exercise offline handoff and the two-network evidence gate using synthetic results."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import check_direct as direct
import check_module
import standby


class StandbyTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "trial"
        self.enterContext(patch.object(standby, "OUTPUT", self.folder))
        self.enterContext(redirect_stdout(StringIO()))
        self.checked = self.enterContext(patch.object(direct, "check_routes", return_value=set()))
        self.main = (standby.ROOT / standby.MODULE).read_bytes()
        self.primary = direct.route(self.main)
        self.trial = self.folder / standby.TRIAL
        self.record = self.folder / standby.RECORD

    def write_success(self):
        standby.trial()
        record = self.read_form()
        for network in standby.NETWORKS:
            record[network].update(dict.fromkeys(standby.CHECKS, True))
        record[standby.CROSSOVER] = True
        self.record.write_text(json.dumps(record), encoding="utf-8")
        return record

    def read_form(self):
        page = (self.folder / standby.FORM).read_text(encoding="utf-8")
        self.assertNotIn("{{", page)
        self.assertIn(standby.TRIAL, page)
        self.assertIn(sha256(self.trial.read_bytes()).hexdigest(), page)
        return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page)[1])

    def test_isolated_trial_preserves_every_non_host_rule_and_primary(self):
        standby.trial()
        self.assertEqual(set(self.folder.iterdir()), {self.folder / standby.FORM, self.trial})
        raw = self.trial.read_bytes()
        self.assertEqual(direct.route(raw), direct.STANDBY)
        self.assertNotEqual(direct.STANDBY, self.primary)
        self.assertNotEqual(raw.splitlines()[0], self.main.splitlines()[0])
        self.assertEqual(check_module.rules(raw.replace(str(direct.STANDBY).encode(),
                                                       str(self.primary).encode())),
                         check_module.rules(self.main))
        self.assertEqual((standby.ROOT / standby.MODULE).read_bytes(), self.main)
        self.assertEqual([p.name for p in standby.ROOT.glob("*.module")], [standby.MODULE])
        blank = self.read_form()
        for row in standby.NETWORKS:
            data = blank[row]
            self.assertEqual(data["文件SHA256"], sha256(raw).hexdigest())
            self.assertEqual(data["地址"], str(direct.STANDBY))
            self.assertTrue(all(data[item] is None for item in standby.CHECKS))
        with self.assertRaisesRegex(ValueError, "尚无原机记录"):
            standby.verify()
        self.record.write_text(json.dumps(blank), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "缺少通过证据"):
            standby.verify()

    def test_never_export_on_unknown_ranges_or_bad_route(self):
        for problems in (None, {"主地址"}, {"备用候选"}, {"主地址", "备用候选"}):
            with self.subTest(problems=problems), self.assertRaises(ValueError):
                self.checked.return_value = problems
                standby.trial()
            self.assertFalse(self.folder.exists())

    def test_wrong_baseline_or_duplicate_ip_fails_before_probes(self):
        with patch.object(standby, "C_SHA256", "0" * 64), self.assertRaises(ValueError):
            standby.trial()
        with patch.object(direct, "STANDBY", self.primary), self.assertRaises(ValueError):
            standby.trial()
        self.checked.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_existing_results_are_never_replaced(self):
        self.write_success()
        old = self.record.read_bytes()
        with self.assertRaisesRegex(ValueError, "已存在"):
            standby.trial()
        self.assertEqual(old, self.record.read_bytes())

    def test_one_file_passes_only_with_both_networks_and_recheck(self):
        self.write_success()
        standby.verify()
        self.assertEqual(self.checked.call_count, 2)
        self.assertEqual(self.checked.call_args_list[0].args[0],
                         {"主地址": self.primary, "备用候选": direct.STANDBY})
        self.assertEqual(self.checked.call_args.args[0], {"通用备用": direct.STANDBY})
        self.checked.return_value = {"通用备用"}
        with self.assertRaisesRegex(ValueError, "暂停使用备用"):
            standby.verify()

    def test_mismatched_network_results_or_changed_file_are_rejected(self):
        record = self.write_success()
        for key in ("文件SHA256", "地址"):
            other = {**record, "手机流量": {**record["手机流量"], key: "mismatch"}}
            self.record.write_text(json.dumps(other), encoding="utf-8")
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "不符"):
                standby.verify()
        self.record.write_text(json.dumps(record), encoding="utf-8")
        self.trial.write_bytes(self.trial.read_bytes() + b"\n[Script]\n")
        with self.assertRaisesRegex(ValueError, "不一致"):
            standby.verify()
        self.checked.assert_called_once()

    def test_every_step_is_required_and_only_literal_true_counts(self):
        record = self.write_success()
        raw = self.trial.read_bytes()
        for network in standby.NETWORKS:
            for step in standby.CHECKS:
                for status in (False, None, 1, "true"):
                    changed = {**record, network: {**record[network], step: status}}
                    self.assertEqual(standby.validate_record(raw, changed), [f"{network} · {step}"])
        self.assertEqual(standby.validate_record(raw, {**record, standby.CROSSOVER: None}),
                         [standby.CROSSOVER])
        del record["手机流量"]
        with self.assertRaises(ValueError):
            standby.validate_record(raw, record)

    def test_comparison_cannot_select_a_route_or_write_files(self):
        candidate = str(direct.STANDBY)
        for rejected in ([], [candidate] * 2, [str(self.primary)], ["127.0.0.1"], ["not-an-ip"],
                         ["127.0.0.1/8"], [str(IPv4Address("8.8.8.1") + i) for i in range(5)]):
            with self.subTest(rejected=rejected), self.assertRaises(ValueError):
                standby.compare(rejected)
        self.checked.assert_not_called()
        self.assertTrue(standby.compare([candidate]))
        self.assertEqual(self.checked.call_args.kwargs["delays"], (0,))
        self.assertFalse(self.folder.exists())
