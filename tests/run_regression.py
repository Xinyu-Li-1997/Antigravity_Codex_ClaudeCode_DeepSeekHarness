# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""离线回归统计。未登记的跳过及更换跳过原因均会阻断验收。"""
import collections
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def main():
    registry = json.loads((ROOT / "tests/skip_registry.json").read_text(encoding="utf-8"))
    account = {(test, item["reason"]):item["category"] for item in registry for test in item["tests"]}
    if len(account) != sum(len(item["tests"]) for item in registry):
        raise ValueError("跳过清单中存在重复条目")
    with tempfile.TemporaryDirectory(prefix="guard-unittest-") as td:
        for key in list(os.environ):
            if key.upper().startswith(("UGUARD_", "USER_GUARD_", "CAE_", "CODEX_", "CLAUDE_", "DSH_",
                                       "GEMINI_", "ANTHROPIC_", "CC_SWITCH_", "OPENAI_", "AGY_",
                                       "ZOTERO_", "XDG_")):
                del os.environ[key]
        os.environ.update(HOME=td, USERPROFILE=td, APPDATA=td, LOCALAPPDATA=td,
                          CAE_FLEET_PROFILE_LOCAL=str(Path(td)/"absent.json"),
                          PYTHONDONTWRITEBYTECODE="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
        sys.path.insert(0, str(ROOT))
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py")
        count = suite.countTestCases()
        def all_tests(group):
            for item in group:
                if isinstance(item, unittest.TestSuite):
                    yield from all_tests(item)
                else:
                    yield item
        per_class = collections.Counter(t.id().rsplit(".",1)[0] for t in all_tests(suite))
        result = unittest.TextTestRunner(verbosity=1).run(suite)
    categories = collections.Counter()
    reasons = collections.Counter()
    unaccounted = []
    skipped_methods = 0
    for test, reason in result.skipped:
        key = (test.id(), reason)
        category = account.get(key)
        if not category:
            unaccounted.append(test.id())
        weight = 1
        if test.id().startswith("setUpClass ("):
            weight = per_class[test.id().split("(",1)[1].rstrip(")")]
        skipped_methods += weight
        categories[category or "unknown"] += weight
        reasons[reason] += weight
    print(json.dumps(dict(discovered=count, executed=result.testsRun - sum(
        isinstance(test, unittest.TestCase) for test, _ in result.skipped),
        skipped=skipped_methods, skip_events=len(result.skipped), failures=len(result.failures), errors=len(result.errors),
        skip_categories=categories, skip_reasons=reasons, unexplained=unaccounted), ensure_ascii=False))
    return 0 if count and result.wasSuccessful() and not unaccounted else 1


if __name__ == "__main__":
    sys.exit(main())
