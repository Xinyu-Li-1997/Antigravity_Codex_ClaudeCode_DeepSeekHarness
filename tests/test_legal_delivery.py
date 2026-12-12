# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""公开许可、权属记录与科研工作底稿的交付约束。"""
import hashlib
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORMS = ("background-ip", "development-record", "collaboration", "improvements", "publication-rights")


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


class RightsDeliveryTests(unittest.TestCase):
    def test_five_worksheets_are_linked_and_covered(self):
        checklist = read("docs/research-ip-checklist.md")
        policy = json.loads(read("asset-licenses.json"))
        index = policy["project_files"]
        names = {f"docs/ip-templates/{name}.md" for name in FORMS}
        self.assertTrue(names <= set(index))
        self.assertEqual(len(re.findall(r"(?m)^### 表[一二三四]　", checklist)), 4)
        for path in sorted(names):
            with self.subTest(path=path):
                self.assertEqual(index.count(path), 1)
                self.assertIn("](" + path.removeprefix("docs/") + ")", checklist)
                doc = read(path)
                self.assertIn("](../research-ip-checklist.md)", doc)
                self.assertRegex(doc, r"(?m)^\|(?: *\|){2,5} *$")
                self.assertNotRegex(doc, r"[\w.+-]+@[\w.-]+[.][a-z]+|\b\d{12}\b")

    def test_project_terms_are_separate_from_the_license(self):
        # 基于官方 Apache License 2.0 纯文本的 Git 字节，项目特有说明不改写许可。
        self.assertEqual(hashlib.sha256(read("LICENSE").encode()).hexdigest(),
                         "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30")
        legal = read("LEGAL.md")
        for source in ("[NOTICE](NOTICE)", "(LICENSE)", "(asset-licenses.json)",
                       "(docs/research-ip-checklist.md)", "(CONTRIBUTING.md)", "(SECURITY.md)"):
            self.assertIn(source, legal)
        for topic in ("使用者成果", "后续改进", "合作开发", "委托开发", "公理", "技术秘密",
                      "专利申请", "人工智能", "反通知"):
            with self.subTest(topic=topic):
                self.assertIn(topic, legal)
        self.assertNotRegex(legal, r"留金选\[|\d{12}")
        self.assertNotRegex(read("NOTICE"), r"留金选\[|\d{12}|research-ip-checklist|LEGAL\.md")
        self.assertIn("docs/research-ip-checklist.md", read("README.md"))
        self.assertIn("第六节", read("SECURITY.md"))
        self.assertRegex(legal, r"(?m)^## 六、.*异议")

    def test_public_declaration_and_degree_authorship_are_distinct(self):
        legal = read("LEGAL.md")
        landing = read("README.md")
        record = read("CHANGELOG.md")
        declaration = legal.split("### 作者声明", 1)[1].split("### ", 1)[0]
        for fact in ("Xinyu Li", "本项目立项", "唯一自然人创作者", "非职务成果", "全部研发费用由本人承担",
                     "人工智能", "生活费用", "CHANGELOG.md#首次作者声明"):
            self.assertIn(fact, declaration)
        self.assertEqual(record.count("### 首次作者声明"), 1)
        self.assertIn("[作者声明](LEGAL.md#作者声明)", landing)
        self.assertIn("个人生活费用", landing)
        self.assertIn("living expenses", landing)
        self.assertNotRegex(declaration, "休学|课题组|已审阅全部协议")
        self.assertNotIn("课题组", read("template/user-guard/skills/cae-writing/SKILL.md"))
        for item in ("《中华人民共和国学位法》", "第三十七条", "教育部令第 40 号第二十七条第四项",
                     "《科研失信行为调查处理规则》", "学位授予单位", "主要完成人", "冒用"):
            self.assertIn(item, legal)
        self.assertIn("实践成果", read("docs/ip-templates/development-record.md"))
        self.assertIn("署名", read("template/user-guard/skills/cae-writing/SKILL.md"))
        self.assertIn("人工智能", read("template/user-guard/skills/cae-axioms/references/layer-citations.md"))
        self.assertIn("学位申请", read("CONTRIBUTING.md"))
