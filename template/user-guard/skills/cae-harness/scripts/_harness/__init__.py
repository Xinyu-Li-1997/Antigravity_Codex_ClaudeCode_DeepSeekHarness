# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness - cae_harness.py 内部真 Python 子包（仅依赖 Python 3.11+ 标准库）。

安全加载与符号链接/重解析点校验由入口门面 cae_harness.py 在导入子模块前委托 uguard_core 完成。
"""

SUBMODULES = (
    'config',
    'catalog',
    'drivers',
    'worktree',
    'observability',
    'engines',
    'upstream_audit',
    'grounding',
    'reconcile',
    'read_plan',
    'dispatch',
)
