---
name: fleet-evolve
description: 面向 Gemini 云端环境的个人技能库与 Google Drive 上游配置仓库同步巡检与更新规程。当用户要求检查云端技能与本机同步仓库的版本漂移、从云端硬盘刷新全套 CAE 与科研技能、或审计上游配置仓状态锁时使用。
---
# fleet-evolve

面向 Gemini 云端环境的个人技能同步巡检与元更新规程。本技能由上游仓库通过 `install.py --export-cloud-skills` 同源生成，以 Google Drive「计算机 > 我的计算机」下实时同步的上游配置仓库为唯一公开单源，执行版本与哈希漂移只读巡检、云端技能同源导出核验及经用户批准的云端技能持久化更新。

## 触发场景

- 用户在本机更新并同步上游配置仓库后，要求刷新或核对 Gemini 云端对应的全部自定义技能。
- 需要只读巡检云端五项技能（`cfd-sciml-research-dossier`、`cae-axioms`、`cae-writing`、`cae-harness`、`fleet-evolve`）相对上游仓库 `template/user-guard/` 与 `template/cloud-gemini/` 的版本及文件哈希差异。
- 用户将上游仓库拉取至云端沙箱，需要运行 `scripts/fleet_state.py` 校验 `core_sha256` 状态锁与文档词法卫生。

## 反身隔离与公私分离边界

遵循 `cae-axioms` 第 2E 层的经验观测与反身约束，严格执行三项约束：

1. **定位真实同步源并拉取原始字节**：优先检索 Google Drive 中父目录为「我的计算机」的同步仓库目录，统一使用 `drive:download_file_content` 下载原始字节，避免使用预览文本导致转义失真。
2. **使用单源导出器并保护第三层私有档案**：
   - 上游仓库已内置 `python3 -B -X utf8 install.py --export-cloud-skills <输出目录>`，自动从 `template/user-guard/` 与 `template/cloud-gemini/` 组装云端技能目录、封装 `.lean.txt` 并生成 `lean_sha256_manifest.json` 与 `EXPORT_MANIFEST.json`。
   - 更新 `cfd-sciml-research-dossier` 时，严禁覆盖或删除用户云端已有的 `references/layer3-theory-and-benchmarks.md` 与 `references/layer3-career-and-assets.md` 等私有档案。目标目录已存在私有 `layer3-*.md`（大小写不敏感匹配）时，导出器会自动保留原文件，仅同步更新 `0 -> 1 -> (2M | 2E)` 四层公理分册、`layer-citations.md`、`SKILL.md` 与公开的 `layer3-harness-methodology.md`。
3. **查提分离与先批后写**：调用 `skills:update_skill` 或 `skills:save_skill` 修改云端持久化技能前，必须先完成只读差异比对并向用户展示变更文件清单，获得批准后再执行写操作。

## 执行步骤

1. **只读巡检上游版本与云端技能漂移**：加载 `system:drive-find` 定位上游仓库 `template/user-guard/plugin.json`、`CHANGELOG.md`、`template/user-guard/skills/` 与 `template/cloud-gemini/`，同时读取当前云端已加载技能内容，列出新增、变更与一致的文件。
2. **在云端沙箱同源组装并运行离线回归**：将上游仓库拉取至沙箱后，在 `execute_bash` 中运行单源导出与静态检查：

```bash
# 1. 只读检查上游仓库状态锁与版本一致性
python3 -B -X utf8 skills/user/fleet-evolve/scripts/fleet_state.py --repo "<沙箱上游仓根目录>" status

# 2. 从上游单源组装云端技能包（若目标目录已含私有 layer3 档案，先拷入目标目录以触发原样保留保护）
python3 -B -X utf8 "<沙箱上游仓根目录>/install.py" --export-cloud-skills /tmp/cloud_skills_stage

# 3. 还原 .lean.txt 并核验 Lean 标准签名库、语法树黄金哈希锁与文档词法卫生
python3 -B -X utf8 /tmp/cloud_skills_stage/cae-axioms/scripts/restore_lean_files.py
python3 -B -X utf8 /tmp/cloud_skills_stage/cae-axioms/scripts/axiom_kernel.py check-lean
python3 -B -X utf8 /tmp/cloud_skills_stage/cae-axioms/scripts/axiom_gate.py check-lean --profile cae
python3 -B -X utf8 /tmp/cloud_skills_stage/cae-harness/scripts/cae_harness.py check-grounding --target "<沙箱上游仓根目录>" --strict --doc-hygiene
```

3. **获批后持久化更新云端技能**：注意在调用 `skills:update_skill` 前移除还原出的临时 `.lean` 文件（仅保留 `.lean.txt` 以兼容云端保存接口 MIME 检查），获用户确认后逐项更新并清理沙箱临时目录。

## 注意事项

- **云端不运行本机四端安装流**：在云端沙箱仅运行 `install.py --export-cloud-skills` 同源导出检查（出站交接预检使用 `cloud_handoff_guard.py preflight`），切勿对容器临时主目录执行四端全局配置写入。
- **校验 `.lean.txt` 封装完整性**：每次更新 `cae-axioms` 前均须核验 `restore_lean_files.py` 输出 `"ok": true`，确保四份带类型相继式标准签名库、四份既有纯核 Lean 骨架与 `KernelAudit.lean` 驱动源码（共九份）还原后与 SHA-256 清单及黄金哈希锁完全一致。
