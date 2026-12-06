# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.replay - 纯数据净室隔离复演协议（export-packet / verify-replay），100% 复用 cae_harness --clean-room。"""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .case import (
    _case_profile,
    _collect_all_stage_artifact_hashes,
    _compute_stage_digest,
    _describe_root_conflict_origin,
    _is_conflict_derived_child_case,
    _reconstruct_expected_next_stage,
    _resolve_case_project_root,
    _set_claim_statuses,
    _verify_case_schema_version,
    _verify_conflict_history_chain,
    _verify_replay_attempts_chain,
    reconcile_case_freshness,
)
from .contract import (
    ALL_STAGES,
    EXIT_KINDS,
    OBJECTIVE_ROLES,
    PROFILE_EXIT_KINDS,
    PROFILE_STAGES,
    REPLAY_STAGE_VERDICTS,
    REVIEW_EXIT_FIELD_VISIBILITY,
    SCHEMA_VERSION,
    STAGE_FIELD_SPECS,
    SUFFICIENT_CERTIFICATE_KINDS,
    VERIFIED_STATES,
    GateError,
    _atomic_write_text,
    _is_link_or_reparse,
    _now_utc_iso,
    _read_json,
    _reject_links,
    canonical_json_sha256,
    case_file_lock,
    compute_bytes_hashes,
    compute_file_hashes,
    compute_gate_code_sha256,
    loads_strict_json,
    strict_bool,
    strict_str,
)
from .evidence import rerun_live_probe, resolve_lean_source_path
from .lean_gate import audit_lean_suite
from .rules import _normalize_objective_role

REPLAY_PROTOCOL_VERSION = 1

_SAFE_LEDGER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,128}$")

_TREE_SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv",
    "node_modules", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})

_ARTIFACT_KIND_PRIORITY = {
    "probe_target": 50,
    "domain_spec": 40,
    "lean_source": 35,
    "lean_artifact": 30,
    "probe_receipt": 25,
    "source_file": 20,
    "extra_requested_context": 10,
}

# 防泄漏特征：覆盖 JSON/YAML/Markdown/脚本及无后缀文本的自评键值与官方审查报告特征，防止破坏净室盲审
_SENSITIVE_DIFF_MARKERS = (
    '"stage_records"',
    '"immutable_conflict_history"',
    '"replay_certificate"',
    '"effective_claim_chain"',
    '"actual_state_accepted"',
    '"objective_role"',
    '"root_premises_satisfiable"',
    '"decision_basis_explicit"',
    '"closure_assumptions_explicit"',
    '"sufficient_certificate_kind"',
    '"wellformed_guards"',
    '"positive_inference_audit"',
    '"target_exogenous"',
    '"exit_kind"',
    '"carrier_vs_proposition_checked"',
    '"carrier_propagation"',
    '"symptom_erasure_detected"',
    '"pseudo_moderation_detected"',
    '"online_complexity_decoupled"',
    '"subspace_coverage_verified"',
    '"portfolio_schema_version"',
    '"surviving_core_conflicts"',
    '"isolated_carrier_errata"',
)
_UNQUOTED_SELF_EVAL_MARKERS = (
    "# 硬公理状态机审查报告",
    "单向短路轨迹（profile=",
    "STRUCTURE_ONLY_UNVERIFIED",
    "VERIFIED_NO_T_ASSERTION",
    "immutable_conflict_history",
    "sufficient_certificate_kind",
    "positive_inference_audit",
    "root_premises_satisfiable",
    "closure_assumptions_explicit",
    "decision_basis_explicit",
    "blind_assertions",
    "# 多命题公理组合审查汇总",
    "surviving_core_conflicts",
    "isolated_carrier_errata",
)
_UNQUOTED_SELF_EVAL_KV_RE = re.compile(
    r"(?i)\b(?:objective_role|exit_kind|target_exogenous|actual_state_accepted|stage_records|replay_certificate|wellformed_guards|carrier_propagation|online_complexity_decoupled|subspace_coverage_verified|portfolio_schema_version)\s*[:=]"
)


def _contains_self_eval_leak_text(raw_text: str) -> bool:
    if any(mk in raw_text for mk in _SENSITIVE_DIFF_MARKERS):
        return True
    if any(mk in raw_text for mk in _UNQUOTED_SELF_EVAL_MARKERS):
        return True
    if _UNQUOTED_SELF_EVAL_KV_RE.search(raw_text):
        return True
    return False


def _contains_self_eval_leak_bytes(raw_bytes: bytes) -> bool:
    if b"\x00" in raw_bytes[:8192]:
        return False
    return _contains_self_eval_leak_text(raw_bytes.decode("utf-8", errors="replace"))


def _strip_blind_item(obj: Any, drop_keys: Set[str]) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_blind_item(v, drop_keys) for k, v in obj.items() if k not in drop_keys}
    if isinstance(obj, list):
        return [_strip_blind_item(x, drop_keys) for x in obj]
    return obj


def _build_blind_stage_view(stage: str, rec: Dict[str, Any]) -> Dict[str, Any]:
    """按单源 STAGE_FIELD_SPECS 与 REVIEW_EXIT_FIELD_VISIBILITY 机械剥离全部 strip 字段与原始见证注记。"""
    spec = STAGE_FIELD_SPECS.get(stage) or {}
    raw_payload = rec.get("payload") or {}
    carried: Dict[str, Any] = {}
    for k, v in raw_payload.items():
        if spec.get(k) != "carry":
            continue
        # 原始 payload.witnesses 不直透复演包，所有见证统一走严格清洗后的 witness_refs 白名单
        if k == "witnesses":
            continue
        if k == "review_exit" and isinstance(v, dict):
            cleaned_exit: Dict[str, Any] = {}
            for rk, rv in v.items():
                if REVIEW_EXIT_FIELD_VISIBILITY.get(rk) != "carry":
                    continue
                if rk.endswith("_witnesses"):
                    continue
                cleaned_exit[rk] = _strip_blind_item(rv, {"note", "verdict", "status"})
            carried[k] = cleaned_exit
        elif k in ("wellformed_guards", "domain_guards") and isinstance(v, list):
            carried[k] = _strip_blind_item(v, {"status", "note", "witnesses"})
        elif k == "modules" and isinstance(v, list):
            carried[k] = _strip_blind_item(v, {"status", "detail", "note", "witnesses"})
        elif k == "declared_constraints" and isinstance(v, list):
            carried[k] = _strip_blind_item(
                v,
                {"objective_role", "standard_claims", "claimed_as_axiom_standard", "note", "witnesses", "norm_equiv_witnesses"},
            )
        elif k == "definitions" and isinstance(v, list):
            carried[k] = _strip_blind_item(v, {"novel_and_noncircular", "existence_uniqueness_verified", "note", "witnesses"})
        elif k == "comparisons" and isinstance(v, list):
            carried[k] = _strip_blind_item(v, {"objects_fixed", "relation_fixed", "constraints_fixed", "note"})
        elif k == "constraint_pairs" and isinstance(v, list):
            carried[k] = _strip_blind_item(v, {"relation", "claimed_hierarchy", "explicit_preference_declared", "co_asserted", "note"})
        elif k == "quantifier_scopes" and isinstance(v, list):
            carried[k] = _strip_blind_item(
                v,
                {"supported_domain", "supported_conditions", "existential_witness_element", "note", "witnesses"},
            )
        elif k in ("internal_verification", "external_validation", "verification", "validation"):
            # 仅当原值确为非空字典时标记 declared_present=True
            carried[k] = {"declared_present": isinstance(v, dict) and bool(v)}
        elif k.endswith("_witnesses"):
            continue
        else:
            carried[k] = _strip_blind_item(v, {"note", "verdict", "status", "compatible", "checked"})

    witness_refs: List[Dict[str, Any]] = []
    for w in rec.get("witnesses") or []:
        wtype = w.get("type")
        if wtype == "source_anchor":
            witness_refs.append({
                "type": "source_anchor",
                "file": w.get("file"),
                "line_start": w.get("line_start"),
                "line_end": w.get("line_end"),
                "artifact_sha256": w.get("artifact_sha256"),
                "segment_sha256": w.get("segment_sha256"),
            })
        elif wtype == "probe_exec":
            witness_refs.append({
                "type": "probe_exec",
                "command": w.get("command"),
                "probe_role": w.get("probe_role"),
                "expected_exit_code": w.get("expected_exit_code"),
                "exit_code": w.get("exit_code"),
                "live_verified": w.get("live_verified"),
                "receipt_file": w.get("receipt_file"),
                "stdout_sha256": w.get("stdout_sha256"),
                "target_files": [tf.get("file") for tf in (w.get("target_files") or [])],
                "domain_spec": (w.get("domain_spec") or {}).get("file") if isinstance(w.get("domain_spec"), dict) else None,
                "domain_sha256": (w.get("domain_spec") or {}).get("domain_sha256") if isinstance(w.get("domain_spec"), dict) else None,
                "exhaustive_domain_size": w.get("exhaustive_domain_size"),
                "verified_domain_sha256": w.get("verified_domain_sha256"),
            })
        elif wtype == "lean_theorem":
            witness_refs.append({
                "type": "lean_theorem",
                "module": w.get("module"),
                "theorem": w.get("theorem"),
                "kernel_full_name": w.get("kernel_full_name"),
                "verification_level": w.get("verification_level"),
                "lean_source_sha256": w.get("lean_source_sha256"),
                "lean_local_imports": [
                    {
                        "module": d.get("module"),
                        "lean_source_sha256": d.get("lean_source_sha256"),
                    }
                    for d in (w.get("lean_local_imports") or [])
                    if isinstance(d, dict) and d.get("module")
                ],
                "kernel_type_sha256": w.get("kernel_type_sha256"),
                "artifact_binding": w.get("artifact_binding") or "",
                "artifact_files": [af.get("file") for af in (w.get("artifact_files") or [])],
            })

    return {
        "stage": stage,
        "stage_digest": rec.get("stage_digest"),
        "carried_facts": carried,
        "witness_refs": witness_refs,
    }


def _expected_blind_assertions_template(stage: str, rec: Dict[str, Any]) -> Dict[str, Any]:
    """生成分支无关的盲推比对契约模板（防按作者私有退出/证书分支增减字段泄密）。"""
    meta = rec.get("meta") or {}
    if stage in ("L2_CONSTRAINT_ROLE", "S3_CLOSURE_CONSTRAINT"):
        tpl: Dict[str, Any] = {}
        roles = meta.get("constraint_roles") or {}
        if isinstance(roles, dict) and roles:
            allowed_roles = " | ".join(sorted(OBJECTIVE_ROLES))
            tpl["objective_roles"] = {cname: f"<{allowed_roles}>" for cname in sorted(roles.keys())}
        prels = meta.get("pair_relations") or {}
        if isinstance(prels, dict) and prels:
            tpl["pair_relations"] = {pk: "<subordinate | mutually_exclusive | juxtaposed>" for pk in sorted(prels.keys())}
        if tpl:
            return tpl
    if stage in ("L3_EMPIRICAL_EXIT", "S4_LOCAL_SPECTRAL_VV"):
        stage_exits = PROFILE_EXIT_KINDS["core"] if stage == "L3_EMPIRICAL_EXIT" else PROFILE_EXIT_KINDS["cae"]
        allowed_exits = " | ".join(sorted(stage_exits))
        allowed_certs = " | ".join(sorted(SUFFICIENT_CERTIFICATE_KINDS))
        # 所有候选退出与证书分支共享完全相同的固定字段集，不读取作者私有 exit_kind / sufficient_certificate_kind
        return {
            "target_exogenous": "<true | false>",
            "exit_kind": f"<{allowed_exits}>",
            "sufficient_certificate_kind": f"<{allowed_certs} | null (仅 exit_kind=sufficient_certificate 时必填，否则填 null)>",
            "actual_state_in_reachable_domain": "<true | false | null (仅 exit_kind=sufficient_certificate 时必填，否则填 null)>",
            "claimed_domain_covers_effective_claim": "<true | false | null (仅 sufficient_certificate_kind=exhaustive_domain 时必填，否则填 null)>",
        }
    return {}


def _verify_blind_assertions(
    covered_stages: List[str],
    records: Dict[str, Any],
    parsed_sv: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """机械比对复演方独立给出的 blind_assertions 与案卷原始自评结论。"""
    mismatches: List[Dict[str, Any]] = []
    for st in covered_stages:
        rec = records.get(st) or {}
        meta = rec.get("meta") or {}
        ba = parsed_sv[st].get("blind_assertions")
        if st in ("L2_CONSTRAINT_ROLE", "S3_CLOSURE_CONSTRAINT"):
            orig_roles = meta.get("constraint_roles") or {}
            if isinstance(orig_roles, dict) and orig_roles:
                if not isinstance(ba, dict) or not isinstance(ba.get("objective_roles"), dict):
                    mismatches.append({"stage": st, "field": "objective_roles", "reason": "missing_blind_assertions"})
                else:
                    rep_roles = ba["objective_roles"]
                    for cname, orig_role in sorted(orig_roles.items()):
                        raw_rep = rep_roles.get(cname)
                        norm_rep = _normalize_objective_role(str(raw_rep or "").strip()) if isinstance(raw_rep, str) else None
                        if norm_rep != orig_role:
                            mismatches.append({
                                "stage": st,
                                "field": f"objective_roles.{cname}",
                                "author_value": orig_role,
                                "replayer_value": norm_rep or raw_rep,
                            })
            orig_prels = meta.get("pair_relations") or {}
            if isinstance(orig_prels, dict) and orig_prels:
                if not isinstance(ba, dict) or not isinstance(ba.get("pair_relations"), dict):
                    mismatches.append({"stage": st, "field": "pair_relations", "reason": "missing_blind_assertions"})
                else:
                    rep_prels = ba["pair_relations"]
                    for pk, orig_rel in sorted(orig_prels.items()):
                        raw_val = rep_prels.get(pk)
                        raw_r = raw_val.strip() if isinstance(raw_val, str) else None
                        if raw_r != orig_rel:
                            mismatches.append({
                                "stage": st,
                                "field": f"pair_relations.{pk}",
                                "author_value": orig_rel,
                                "replayer_value": raw_r if raw_r is not None else raw_val,
                            })
        elif st in ("L3_EMPIRICAL_EXIT", "S4_LOCAL_SPECTRAL_VV"):
            if not isinstance(ba, dict):
                mismatches.append({"stage": st, "field": "review_exit", "reason": "missing_blind_assertions"})
                continue
            rep_exog = ba.get("target_exogenous")
            orig_exog = meta.get("target_exogenous")
            if type(rep_exog) is not bool or rep_exog != orig_exog:
                mismatches.append({
                    "stage": st,
                    "field": "target_exogenous",
                    "author_value": orig_exog,
                    "replayer_value": rep_exog,
                })
            stage_allowed_exits = PROFILE_EXIT_KINDS["core"] if st == "L3_EMPIRICAL_EXIT" else PROFILE_EXIT_KINDS["cae"]
            rep_exit = ba.get("exit_kind")
            orig_exit = meta.get("exit_kind")
            if not isinstance(rep_exit, str) or rep_exit not in stage_allowed_exits or rep_exit != orig_exit:
                mismatches.append({
                    "stage": st,
                    "field": "exit_kind",
                    "author_value": orig_exit,
                    "replayer_value": rep_exit,
                })
            if orig_exit == "sufficient_certificate":
                rep_kind = ba.get("sufficient_certificate_kind")
                orig_kind = meta.get("sufficient_certificate_kind")
                if not isinstance(rep_kind, str) or rep_kind not in SUFFICIENT_CERTIFICATE_KINDS or rep_kind != orig_kind:
                    mismatches.append({
                        "stage": st,
                        "field": "sufficient_certificate_kind",
                        "author_value": orig_kind,
                        "replayer_value": rep_kind,
                    })
                orig_in_reach = meta.get("actual_state_in_reachable_domain")
                if type(orig_in_reach) is not bool:
                    raw_exit = (rec.get("payload") or {}).get("review_exit")
                    orig_in_reach = bool(raw_exit.get("actual_state_in_reachable_domain", False)) if isinstance(raw_exit, dict) else False
                rep_in_reach = ba.get("actual_state_in_reachable_domain")
                if type(rep_in_reach) is not bool or rep_in_reach != orig_in_reach:
                    mismatches.append({
                        "stage": st,
                        "field": "actual_state_in_reachable_domain",
                        "author_value": orig_in_reach,
                        "replayer_value": rep_in_reach,
                    })
                if orig_kind == "exhaustive_domain":
                    rep_cov = ba.get("claimed_domain_covers_effective_claim")
                    if rep_cov is not True:
                        mismatches.append({
                            "stage": st,
                            "field": "claimed_domain_covers_effective_claim",
                            "author_value": True,
                            "replayer_value": rep_cov,
                        })
    return mismatches


def _strip_dot_slash(raw: str) -> str:
    """安全剥离路径前缀 './'，绝不误删点文件或点目录（如 .case.json.lock）的前导点号。"""
    norm = str(raw or "").replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def _is_under_excluded_prefix(norm_rel: str, excluded_prefixes: Set[str]) -> bool:
    return any(norm_rel == pfx or norm_rel.startswith(pfx + "/") for pfx in excluded_prefixes)


def _collect_project_file_tree_hashes(
    project_root: Path,
    *,
    excluded_rel_paths: Optional[Set[str]] = None,
    excluded_rel_prefixes: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """机械派生受跟踪文件树路径->哈希清单（使用 git ls-files -z 防非 ASCII 路径跳过，并排除案卷自身与复演包目录防导包回写自毁）。"""
    root_res = _reject_links(project_root, label="课题根目录").resolve()
    excluded = {_strip_dot_slash(p) for p in (excluded_rel_paths or set()) if p}
    excl_prefixes = {
        _strip_dot_slash(p).rstrip("/")
        for p in (excluded_rel_prefixes or set())
        if _strip_dot_slash(p).rstrip("/")
    }
    rel_paths: List[str] = []
    used_git = False
    try:
        out_bytes = subprocess.check_output(
            ["git", "--no-optional-locks", "ls-files", "-z"],
            cwd=str(root_res),
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        rel_paths = [
            chunk.decode("utf-8", errors="surrogateescape")
            for chunk in out_bytes.split(b"\x00")
            if chunk
        ]
        used_git = True
    except (OSError, subprocess.SubprocessError):
        pass

    if not used_git:
        for dirpath, dirnames, filenames in os.walk(root_res):
            dp = Path(dirpath)
            rel_dir = "" if dp == root_res else dp.relative_to(root_res).as_posix()
            kept_dirs: List[str] = []
            for d in sorted(dirnames):
                if d in _TREE_SKIP_DIRS:
                    continue
                sub_rel = f"{rel_dir}/{d}" if rel_dir else d
                if excl_prefixes and _is_under_excluded_prefix(sub_rel, excl_prefixes):
                    continue
                kept_dirs.append(d)
            dirnames[:] = kept_dirs
            for fn in sorted(filenames):
                fp = dp / fn
                if _is_link_or_reparse(fp):
                    continue
                rel_paths.append(fp.relative_to(root_res).as_posix())

    entries: List[Dict[str, Any]] = []
    for rel in sorted(set(rel_paths)):
        norm_rel = _strip_dot_slash(rel)
        if norm_rel in excluded or (excl_prefixes and _is_under_excluded_prefix(norm_rel, excl_prefixes)):
            continue
        fp = root_res / rel
        if not fp.is_file() or _is_link_or_reparse(fp):
            continue
        h = compute_file_hashes(fp)
        entry_item: Dict[str, Any] = {
            "rel_path": rel,
            "artifact_sha256": h["artifact_sha256"],
            "normalized_sha256": h["normalized_sha256"],
            "hash_mode": h["hash_mode"],
        }
        if h["hash_mode"] == "raw":
            entry_item["raw_sha256"] = h["raw_sha256"]
            entry_item["size_bytes"] = h["size_bytes"]
        entries.append(entry_item)
    return entries


def _capture_mechanical_git_diff(
    project_root: Path,
    base_head: Optional[str],
    *,
    excluded_rel_paths: Optional[Set[str]] = None,
    excluded_rel_prefixes: Optional[Set[str]] = None,
) -> Optional[str]:
    """机械捕获基线 diff，关闭 core.quotepath 防非 ASCII 路径逃逸，自动剥离案卷 JSON 与含公理自评载荷字段的 JSON diff 块。"""
    if not base_head:
        return None
    excl = excluded_rel_paths or set()
    excl_prefixes = {
        _strip_dot_slash(p).rstrip("/")
        for p in (excluded_rel_prefixes or set())
        if _strip_dot_slash(p).rstrip("/")
    }
    try:
        raw_diff = subprocess.check_output(
            ["git", "--no-optional-locks", "-c", "core.quotepath=false", "diff", base_head],
            cwd=str(project_root),
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        status_txt = subprocess.check_output(
            ["git", "--no-optional-locks", "-c", "core.quotepath=false", "status", "--short"],
            cwd=str(project_root),
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    # 逐文件块过滤掉案卷本身、复演包目录与含自评载荷特征的 JSON 文件块
    filtered_blocks: List[str] = []
    skipped_files: List[str] = []
    if raw_diff.strip():
        blocks = re.split(r"(?m)(?=^diff --git )", raw_diff)
        for blk in blocks:
            if not blk.strip():
                continue
            first_line = blk.splitlines()[0]
            m_hdr = (
                re.match(r'^diff --git "a/(.+?)" "b/(.+)"$', first_line)
                or re.match(r"^diff --git a/(.+?) b/(.+)$", first_line)
            )
            b_path = m_hdr.group(2).strip() if m_hdr else ""
            norm_b = _strip_dot_slash(b_path)
            is_excluded_path = (norm_b in excl) or (bool(excl_prefixes) and _is_under_excluded_prefix(norm_b, excl_prefixes))
            if is_excluded_path or _contains_self_eval_leak_text(blk):
                skipped_files.append(b_path or "<unknown>")
                continue
            filtered_blocks.append(blk)

    header = f"=== GIT STATUS ===\n{status_txt}"
    if skipped_files:
        header += f"=== REDACTED_SELF_EVAL_DIFF_PATHS ===\n" + "\n".join(sorted(set(skipped_files))) + "\n"
    return f"{header}=== GIT DIFF FROM {base_head} ===\n{''.join(filtered_blocks)}"


def _write_blob(blobs_dir: Path, raw_bytes: bytes) -> str:
    sha = hashlib.sha256(raw_bytes).hexdigest()
    target = _reject_links(blobs_dir / sha, label="复演包数据块")
    if os.path.lexists(target):
        st = target.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1 or target.read_bytes() != raw_bytes:
            raise GateError("PACKET_CORRUPT_BLOB", f"复演包数据块异常或内容冲突: {target}")
        return sha
    tmp_path = target.with_name(f".{sha}.tmp.{os.getpid()}.{uuid.uuid4().hex}")
    open_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp_path, open_flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw_bytes)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        if os.path.lexists(tmp_path):
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)
        raise
    return sha


def _extract_replay_verdict_object(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """严格仅从 cae_harness 回执 result.content 解析逐关三值判决对象，禁止顶层 replay_verdict 偷换覆盖。"""
    if "replay_verdict" in receipt:
        raise GateError("REPLAY_VERDICT_FORGED_TOPLEVEL", "拒绝顶层 replay_verdict 旁路字段，复演判决必须源自净室回执 result.content")
    res = receipt.get("result")
    if not isinstance(res, dict):
        raise GateError("REPLAY_VERDICT_UNPARSEABLE", "净室回执缺少 result 对象，无法解析复演判决")
    if "replay_verdict" in res:
        raise GateError("REPLAY_VERDICT_FORGED_TOPLEVEL", "拒绝 result.replay_verdict 旁路字段，复演判决必须位于 result.content")
    content = res.get("content")
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        text = content.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if len(lines) >= 3:
                text = "\n".join(lines[1:-1]).strip()
        try:
            parsed = loads_strict_json(text, label="净室复演判决 JSON")
            if isinstance(parsed, dict):
                return parsed
        except GateError as exc:
            if exc.code in ("SCHEMA_DUPLICATE_KEY", "SCHEMA_NONSTANDARD_NUMBER"):
                raise
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                parsed = loads_strict_json(text[start : end + 1], label="净室复演判决 JSON")
                if isinstance(parsed, dict):
                    return parsed
            except GateError as exc:
                if exc.code in ("SCHEMA_DUPLICATE_KEY", "SCHEMA_NONSTANDARD_NUMBER"):
                    raise
    raise GateError("REPLAY_VERDICT_UNPARSEABLE", "无法从净室回执 result.content 中解析结构化逐关三值判决对象（stage_verdicts）")


def _validate_safe_ledger_id(val: str, label: str) -> str:
    if not _SAFE_LEDGER_ID_RE.fullmatch(val):
        raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", f"非法 {label} 标识（防路径穿越）: {val!r}")
    return val


def _ticket_matches_packet(
    tdoc: Dict[str, Any],
    packet_dir: Path,
    packet_sha: str,
    *,
    generator_session_id: str = "",
) -> bool:
    """校验 APPROVED 票据内至少有一条流强绑定当前 packet_dir、clean_room 隔离、本次包精确 packet_sha256 及非空主会话 session_id。"""
    if tdoc.get("status") != "APPROVED":
        return False
    if not packet_sha:
        return False
    t_sid = str(tdoc.get("session_id") or "").strip()
    if not t_sid or t_sid.lower() == "unknown_session":
        return False
    if generator_session_id and t_sid != generator_session_id:
        return False
    pkt_res = packet_dir.resolve()
    for stream in tdoc.get("streams") or []:
        if not isinstance(stream, dict):
            continue
        iso = str(stream.get("isolation") or "").strip()
        is_cr = (iso == "clean_room") or (stream.get("clean_room") is True)
        if not is_cr:
            continue
        raw_tgt = str(stream.get("target") or "").strip()
        if not raw_tgt:
            continue
        try:
            if Path(raw_tgt).resolve() != pkt_res:
                continue
        except OSError:
            continue
        subtask = str(stream.get("subtask") or "")
        explicit_sha = str(stream.get("packet_sha256") or "").strip()
        if explicit_sha == packet_sha or packet_sha in subtask:
            return True
    return False


def _verify_harness_ledger_crosscheck(
    receipt: Dict[str, Any],
    harness_plan_dir: Path,
    *,
    packet_dir: Path,
    packet_sha: str,
    explicit_ticket_id: str = "",
    generator_session_id: str = "",
) -> Dict[str, Any]:
    """按只读文件契约强制交叉核验 cae_harness 票据（强绑定 packet_dir + clean_room + packet_sha256 + 非空 session_id）与对账账本。"""
    plan_dir = _reject_links(harness_plan_dir, label="harness 状态目录").resolve()
    if not plan_dir.is_dir():
        raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", f"harness 状态目录不存在: {plan_dir}")
    checked: Dict[str, Any] = {"plan_dir": str(plan_dir), "ticket_verified": False, "reconcile_verified": False}

    # 1. 强绑定核验 APPROVED 票据（显式 --ticket-id / 回执 ticket_id / 在 plan_dir 内精确反查绑定该包 packet_sha256 与净室的 APPROVED 票据）
    inv_obj = receipt.get("invocation") if isinstance(receipt.get("invocation"), dict) else {}
    ticket_id = str(explicit_ticket_id or receipt.get("ticket_id") or inv_obj.get("ticket_id") or "").strip()
    matched_tdoc: Optional[Dict[str, Any]] = None
    if ticket_id:
        _validate_safe_ledger_id(ticket_id, "ticket_id")
        tpath = _reject_links(plan_dir / f"{ticket_id}.json", label="harness 票据")
        if not tpath.is_file():
            raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", f"harness 账本缺少对应票据文件: {tpath.name}")
        tdoc = _read_json(tpath, label="harness 票据")
        if not _ticket_matches_packet(tdoc, packet_dir, packet_sha, generator_session_id=generator_session_id):
            raise GateError(
                "REPLAY_HARNESS_LEDGER_MISMATCH",
                f"harness 票据 {ticket_id} 非 APPROVED、缺少有效 session_id 或未强绑定当前复演包目录、clean_room 隔离与精确 packet_sha256",
            )
        matched_tdoc = tdoc
        checked["ticket_id"] = ticket_id
        checked["ticket_verified"] = True
    else:
        matched_rows: List[Tuple[str, Dict[str, Any]]] = []
        for cand in sorted(plan_dir.glob("*.json")):
            if _is_link_or_reparse(cand):
                continue
            try:
                tdoc = _read_json(cand, label="候选票据")
            except GateError:
                continue
            if _ticket_matches_packet(tdoc, packet_dir, packet_sha, generator_session_id=generator_session_id):
                matched_rows.append((str(tdoc.get("ticket_id") or cand.stem), tdoc))
        if not matched_rows:
            raise GateError(
                "REPLAY_HARNESS_LEDGER_MISMATCH",
                "未在 harness 状态目录找到同时满足 APPROVED、clean_room 且强绑定当前 packet_dir、非空主会话 session_id 与精确 packet_sha256 的派工票据",
            )
        checked["ticket_id"], matched_tdoc = matched_rows[-1]
        checked["ticket_verified"] = True
    if isinstance(matched_tdoc, dict):
        if matched_tdoc.get("caller"):
            checked["ticket_caller"] = str(matched_tdoc.get("caller"))
        if matched_tdoc.get("session_id"):
            checked["ticket_session_id"] = str(matched_tdoc.get("session_id"))

    # 2. 强核验机械对账文件（禁止仅凭短目录名或通用标题过关，必须匹配当前 run_id 且验证完整复演包路径或精确 packet_sha256）
    rec_info = receipt.get("reconciliation")
    if not isinstance(rec_info, dict) or not str(rec_info.get("run_id") or "").strip():
        raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", "净室回执缺少 reconciliation.run_id，无法完成机械对账交叉验签")
    run_id = _validate_safe_ledger_id(str(rec_info["run_id"]).strip(), "run_id")
    rec_md = _reject_links(plan_dir / "reconcile" / f"{run_id}_reconcile.md", label="harness 机械对账表")
    if not rec_md.is_file():
        raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", f"harness 对账账本缺少 {rec_md.name}")
    rec_text = rec_md.read_text(encoding="utf-8", errors="replace")
    pkt_res = packet_dir.resolve()
    pkt_res_str = str(pkt_res)
    has_full_run_id = run_id in rec_text
    has_legacy_reconcile_hdr = (
        f"# 机械对账表（`{run_id[:12]}`" in rec_text
        and pkt_res_str in rec_text
    )
    if not (has_full_run_id or has_legacy_reconcile_hdr):
        raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", f"对账文件 {rec_md.name} 未包含对应 run_id({run_id})，疑似空壳或错配文件")
    declared_rec_shas = re.findall(r"packet_sha256\s*[:=]\s*([0-9a-fA-F]{64})", rec_text)
    if declared_rec_shas and packet_sha not in declared_rec_shas:
        raise GateError(
            "REPLAY_HARNESS_LEDGER_MISMATCH",
            f"对账文件 {rec_md.name} 声明的 packet_sha256 与当前复演包({packet_sha})不匹配",
        )
    rec_text_norm = rec_text.replace("\\", "/")
    if re.search(r"失败流\s*[1-9]\d*\s*路", rec_text) or "scope_violation" in rec_text:
        raise GateError(
            "REPLAY_HARNESS_LEDGER_MISMATCH",
            f"对账文件 {rec_md.name} 记载了失败流或范围越界，拒绝采信",
        )
    persisted_run_receipt = plan_dir / "receipts" / f"{run_id}_receipt.json"
    if os.path.lexists(persisted_run_receipt):
        _reject_links(persisted_run_receipt, label="harness 持久化运行回执")
        run_rdoc = _read_json(persisted_run_receipt, label="harness 持久化运行回执")
        if run_rdoc.get("status") not in ("ok", None) or run_rdoc.get("scope_violations"):
            raise GateError(
                "REPLAY_HARNESS_LEDGER_MISMATCH",
                f"持久化运行回执 {persisted_run_receipt.name} 状态非 ok 或存在越界记录",
            )
    pkt_anchors: List[str] = [pkt_res_str.replace("\\", "/").rstrip("/")]
    for tag, base_path in (("<HOME>", Path.home().resolve()), ("<TEMP>", Path(tempfile.gettempdir()).resolve())):
        try:
            if pkt_res.is_relative_to(base_path):
                rel_p = pkt_res.relative_to(base_path).as_posix().strip("/")
                if rel_p and rel_p != ".":
                    pkt_anchors.append(f"{tag}/{rel_p}")
        except OSError:
            pass

    def _anchor_matches_with_boundary(text: str, anchor: str) -> bool:
        if not anchor or anchor in ("<HOME>", "<TEMP>", "/"):
            return False
        pat = re.compile(r"(?<![A-Za-z0-9_./\\-])" + re.escape(anchor) + r"(?=$|[\s`'\"）)\],;:])")
        return bool(pat.search(text))

    has_pkt_anchor = (
        (packet_sha in declared_rec_shas)
        or (packet_sha in rec_text)
        or any(_anchor_matches_with_boundary(rec_text_norm, anc) for anc in pkt_anchors)
    )
    if not has_pkt_anchor:
        raise GateError(
            "REPLAY_HARNESS_LEDGER_MISMATCH",
            f"对账文件 {rec_md.name} 未强绑定当前复演包完整路径或 packet_sha256，疑似复用无关任务的对账文件",
        )
    # 强制校验回执 target / invocation.target_dir 存在且与当前复演包目录一致（兼容 <HOME>/<TEMP> 脱敏前缀）
    rec_target = str(receipt.get("target") or inv_obj.get("target_dir") or "").strip()
    if not rec_target:
        raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", "净室回执缺少 target 或 invocation.target_dir，无法核验复演目标目录绑定")
    def _expand_redacted_target(raw_t: str) -> Path:
        norm_t = raw_t.replace("\\", "/")
        for tag, base_path in (("<HOME>", Path.home()), ("<TEMP>", Path(tempfile.gettempdir()))):
            if norm_t == tag:
                return base_path
            if norm_t.startswith(tag + "/"):
                return base_path / norm_t[len(tag) + 1:]
        return Path(raw_t).expanduser()

    try:
        if _expand_redacted_target(rec_target).resolve() != pkt_res:
            raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", f"净室回执 target({rec_target}) 与当前复演包目录({packet_dir})不匹配")
    except OSError as exc:
        raise GateError("REPLAY_HARNESS_LEDGER_MISMATCH", f"无法解析净室回执 target: {exc}") from exc
    checked["run_id"] = run_id
    checked["reconcile_verified"] = True
    return checked


def _safe_clear_existing_packet_dir(out_dir: Path, *, project_root: Path, case_path: Path) -> None:
    """--force 清理旧复演包前多重校验目录纯净性，杜绝误删自带 manifest.json 的真实项目。"""
    out_res = out_dir.resolve()
    proj_res = project_root.resolve()
    case_res = case_path.resolve()
    if out_res == proj_res or proj_res.is_relative_to(out_res) or case_res.is_relative_to(out_res):
        raise GateError("PACKET_DIR_PROTECTED", f"拒绝 --force 清空包含项目根目录或审查单的目录: {out_dir}")
    children = {p.name for p in out_dir.iterdir()}
    if not children.issubset({"manifest.json", "blobs"}) or "manifest.json" not in children:
        raise GateError("PACKET_DIR_PROTECTED", f"拒绝 --force 清空非纯净复演包目录（发现额外文件 {sorted(children - {'manifest.json', 'blobs'})}）: {out_dir}")
    old_manifest = _read_json(out_dir / "manifest.json", label="既有复演包 manifest.json")
    if old_manifest.get("packet_version") != REPLAY_PROTOCOL_VERSION or not old_manifest.get("packet_sha256"):
        raise GateError("PACKET_DIR_PROTECTED", f"既有 manifest.json 非 cae-axioms 复演包，拒绝清空: {out_dir}")
    body_no_sha = {k: v for k, v in old_manifest.items() if k != "packet_sha256"}
    if canonical_json_sha256(body_no_sha) != old_manifest.get("packet_sha256"):
        raise GateError("PACKET_DIR_PROTECTED", f"既有 manifest.json 校验和不匹配，拒绝 --force 清空: {out_dir}")
    shutil.rmtree(out_dir)


def cmd_export_packet(args: argparse.Namespace) -> int:
    """导出纯数据盲审复演包（manifest.json + blobs/<sha256>），机械派生全文件 blob 与文件树清单。"""
    case_path = _reject_links(Path(args.case), label="审查单路径")
    out_dir = _reject_links(Path(args.output_dir), label="复演包输出目录")
    with case_file_lock(case_path):
        case_doc = _read_json(case_path, label="审查单")
        _verify_case_schema_version(case_doc)
        _verify_conflict_history_chain(case_doc)
        _verify_replay_attempts_chain(case_doc)
        _reconstruct_expected_next_stage(case_doc)
        profile = _case_profile(case_doc)
        stages = PROFILE_STAGES[profile]
        project_root = _resolve_case_project_root(case_doc, getattr(args, "project_root", ""), case_path=case_path)
        lean_dir_opt = Path(args.lean_dir) if getattr(args, "lean_dir", "") else None
        fresh_rep = reconcile_case_freshness(
            case_doc,
            project_root,
            case_path=case_path,
            persist_on_invalidation=True,
            lean_dir=lean_dir_opt,
        )
        if not fresh_rep["fresh"]:
            raise GateError(
                str(fresh_rep["error_code"]),
                f"导包前现场重算发现漂移（起始关口: {fresh_rep['invalidated_from_stage']}），请先修复并重新推进",
                {"invalidated_from_stage": fresh_rep["invalidated_from_stage"], "drifts": fresh_rep["drifts"]},
            )

        records = case_doc.get("stage_records") or {}
        target_stage = str(getattr(args, "stage", "") or "").strip()
        if target_stage:
            if target_stage not in stages:
                raise GateError("STAGE_PROFILE_MISMATCH", f"--stage {target_stage} 不属于当前档位 {profile}")
            rec_t = records.get(target_stage)
            if not isinstance(rec_t, dict) or rec_t.get("verdict") != "pass" or rec_t.get("freshness_status") == "STALE_INVALIDATED":
                raise GateError("STAGE_NOT_PASSED", f"关口 {target_stage} 尚未有效通过（非 pass 或已失活），无法单独导包")
            covered_stages = [target_stage]
            mode = "single_stage"
        else:
            covered_stages = [
                st for st in stages
                if isinstance(records.get(st), dict)
                and records[st].get("verdict") == "pass"
                and records[st].get("freshness_status") != "STALE_INVALIDATED"
            ]
            if not covered_stages:
                raise GateError("NO_PASSED_STAGES", "审查单尚无有效已通过关口，无法导出整单复演包")
            mode = "full_case"

        if out_dir.exists():
            if not out_dir.is_dir():
                raise GateError("INVALID_TARGET_PATH", f"--output-dir 不是目录: {out_dir}")
            if any(out_dir.iterdir()):
                if not getattr(args, "force", False):
                    raise GateError("PACKET_DIR_NOT_EMPTY", f"复演包输出目录非空（如需覆写旧复演包请加 --force）: {out_dir}")
                _safe_clear_existing_packet_dir(out_dir, project_root=project_root, case_path=case_path)


        # 按优先级合并同一文件的 kind，确保 probe_target 始终保留 raw 哈希模式
        root_res = project_root.resolve()
        rel_files_to_pack: Dict[str, str] = {}
        external_lean_to_pack: Dict[str, Path] = {}

        def _add_pack_file(rpath: str, kind: str) -> None:
            prev = rel_files_to_pack.get(rpath)
            if prev is None or _ARTIFACT_KIND_PRIORITY.get(kind, 0) > _ARTIFACT_KIND_PRIORITY.get(prev, 0):
                rel_files_to_pack[rpath] = kind

        def _add_lean_source_file(entry: Dict[str, Any], mod_name: str) -> None:
            resolved_lp, scope_root = resolve_lean_source_path(entry, root_res, lean_dir=lean_dir_opt)
            if resolved_lp is None:
                return
            lp = _reject_links(resolved_lp, label="Lean 源码包内制品").resolve()
            if scope_root is not None and not lp.is_relative_to(scope_root):
                raise GateError("WITNESS_OUT_OF_SCOPE", f"导包时 Lean 源码路径越出允许根目录: {entry.get('lean_source_path') or lp}")
            if not lp.is_file():
                raise GateError("WITNESS_FILE_MISSING", f"导包时找不到 Lean 源码文件: {entry.get('lean_source_path') or lp}")
            if lp.is_relative_to(root_res):
                _add_pack_file(lp.relative_to(root_res).as_posix(), "lean_source")
            else:
                safe_mod = re.sub(r"[^A-Za-z0-9_'-]", "_", str(mod_name or lp.stem))
                logical_key = f"__lean__/{safe_mod}.lean"
                if logical_key in external_lean_to_pack and external_lean_to_pack[logical_key] != lp:
                    short_h = hashlib.sha256(str(lp).encode("utf-8")).hexdigest()[:8]
                    logical_key = f"__lean__/{safe_mod}_{short_h}.lean"
                external_lean_to_pack[logical_key] = lp

        for st in covered_stages:
            rec = records[st]
            for w in rec.get("witnesses") or []:
                wtype = w.get("type")
                if wtype == "source_anchor" and w.get("file"):
                    _add_pack_file(str(w["file"]), "source_file")
                elif wtype == "probe_exec":
                    if w.get("receipt_file"):
                        _add_pack_file(str(w["receipt_file"]), "probe_receipt")
                    for tf in w.get("target_files") or []:
                        if tf.get("file"):
                            _add_pack_file(str(tf["file"]), "probe_target")
                    dom = w.get("domain_spec")
                    if isinstance(dom, dict) and dom.get("file"):
                        _add_pack_file(str(dom["file"]), "domain_spec")
                elif wtype == "lean_theorem":
                    _add_lean_source_file(w, str(w.get("module") or ""))
                    for dep in w.get("lean_local_imports") or []:
                        if isinstance(dep, dict):
                            _add_lean_source_file(dep, str(dep.get("module") or ""))
                    for af in w.get("artifact_files") or []:
                        if af.get("file"):
                            _add_pack_file(str(af["file"]), "lean_artifact")

        extra_included_paths: List[str] = []
        case_res = case_path.resolve()
        case_lock_res = case_res.with_name(f".{case_res.name}.lock")
        out_res = out_dir.resolve()
        for extra_rel in (getattr(args, "include_path", None) or []):
            cand = _reject_links(root_res / extra_rel, label="include-path").resolve()
            if not cand.is_relative_to(root_res) or not cand.is_file():
                raise GateError("WITNESS_FILE_MISSING", f"--include-path 文件不存在或越出项目根目录: {extra_rel}")
            if cand == case_res or cand == case_lock_res or cand.is_relative_to(out_res):
                raise GateError(
                    "PACKET_SELF_EVAL_LEAK_FORBIDDEN",
                    f"--include-path 禁止打包审查单本体、锁文件或复演包输出目录内文件以防泄漏自评结论: {extra_rel}",
                )
            try:
                cand_bytes = cand.read_bytes()
            except OSError as exc:
                raise GateError("WITNESS_FILE_MISSING", f"无法读取 --include-path 文件: {extra_rel}: {exc}") from exc
            if _contains_self_eval_leak_bytes(cand_bytes):
                raise GateError(
                    "PACKET_SELF_EVAL_LEAK_FORBIDDEN",
                    f"--include-path 拒绝打包包含公理自评、审查报告或关口载荷特征的文件（防破坏净室盲审）: {extra_rel}",
                )
            rel_posix = cand.relative_to(root_res).as_posix()
            _add_pack_file(rel_posix, "extra_requested_context")
            extra_included_paths.append(rel_posix)

        # 先对全部待打包工作区文件做存在性、越界与防自评泄漏预校验，再创建输出目录（保证报错时零空目录残留）
        prechecked_bytes: Dict[str, Tuple[Path, bytes]] = {}
        for rel_path, kind in sorted(rel_files_to_pack.items()):
            fp = _reject_links(root_res / rel_path, label="包内制品").resolve()
            if not fp.is_relative_to(root_res) or not fp.is_file():
                raise GateError("WITNESS_FILE_MISSING", f"导包时找不到锚定文件: {rel_path}")
            if fp == case_res or fp == case_lock_res or fp.is_relative_to(out_res):
                raise GateError(
                    "PACKET_SELF_EVAL_LEAK_FORBIDDEN",
                    f"包内制品禁止引用审查单本体、锁文件或复演包目录内文件: {rel_path}",
                )
            raw_bytes = fp.read_bytes()
            if kind in ("source_file", "extra_requested_context") and _contains_self_eval_leak_bytes(raw_bytes):
                raise GateError(
                    "PACKET_SELF_EVAL_LEAK_FORBIDDEN",
                    f"包内制品 {rel_path}（{kind}）包含公理自评载荷或审查报告特征，禁止打入净室复演包",
                )
            prechecked_bytes[rel_path] = (fp, raw_bytes)

        blobs_dir = out_dir / "blobs"
        blobs_dir.mkdir(parents=True, exist_ok=True)

        artifacts: List[Dict[str, Any]] = []
        art_idx = 0
        for rel_path, kind in sorted(rel_files_to_pack.items()):
            art_idx += 1
            fp, raw_bytes = prechecked_bytes[rel_path]
            blob_sha = _write_blob(blobs_dir, raw_bytes)
            h = compute_bytes_hashes(raw_bytes, fp, force_raw=(kind == "probe_target"))
            artifacts.append({
                "id": f"art_{art_idx:03d}",
                "rel_path": rel_path,
                "kind": kind,
                "blob_sha256": blob_sha,
                **h,
            })
        for logical_rel, lp in sorted(external_lean_to_pack.items()):
            art_idx += 1
            raw_bytes = lp.read_bytes()
            blob_sha = _write_blob(blobs_dir, raw_bytes)
            h = compute_bytes_hashes(raw_bytes, lp)
            artifacts.append({
                "id": f"art_{art_idx:03d}",
                "rel_path": logical_rel,
                "kind": "lean_source",
                "blob_sha256": blob_sha,
                **h,
            })

        excl_case: Set[str] = set()
        excl_prefixes: Set[str] = set()
        excluded_case_rel: Optional[str] = None
        excluded_packet_dir_rel: Optional[str] = None
        case_res = case_path.resolve()
        if case_res.is_relative_to(root_res):
            excluded_case_rel = case_res.relative_to(root_res).as_posix()
            excl_case.add(excluded_case_rel)
            lock_rel = (case_res.parent / f".{case_res.name}.lock").relative_to(root_res).as_posix()
            excl_case.add(lock_rel)
        out_res = out_dir.resolve()
        if out_res.is_relative_to(root_res) and out_res != root_res:
            excluded_packet_dir_rel = out_res.relative_to(root_res).as_posix()
            excl_prefixes.add(excluded_packet_dir_rel)
        excluded_sibling_paths: List[str] = []
        sib_set: Set[str] = set()
        port_arg = str(getattr(args, "portfolio", "") or "").strip()
        if port_arg:
            from .portfolio import collect_portfolio_sibling_rel_paths
            for srel in collect_portfolio_sibling_rel_paths(Path(port_arg), project_root, case_path):
                sib_set.add(srel)
        for sib_raw in (getattr(args, "exclude_sibling_case", None) or []):
            scand = Path(sib_raw)
            if not scand.is_absolute():
                scand = root_res / scand
            sres = _reject_links(scand, label="exclude-sibling-case").resolve()
            sib_doc = _read_json(sres, label="exclude-sibling-case 案卷验真")
            _verify_case_schema_version(sib_doc)
            _verify_conflict_history_chain(sib_doc)
            if sres.is_relative_to(root_res) and sres != case_res:
                srel = sres.relative_to(root_res).as_posix()
                sib_set.add(srel)
                sib_set.add((sres.parent / f".{sres.name}.lock").relative_to(root_res).as_posix())
        if sib_set:
            anchored_rels = set(rel_files_to_pack.keys())
            overlap_sib = sorted(sib_set & anchored_rels)
            if overlap_sib:
                raise GateError("PACKET_SIBLING_CONFLICTS_WITH_WITNESS", f"兄弟案卷排除集与本案锚定见证文件重叠: {overlap_sib}")
            excluded_sibling_paths = sorted(sib_set)
            excl_case.update(excluded_sibling_paths)
        tree_entries = _collect_project_file_tree_hashes(
            project_root,
            excluded_rel_paths=excl_case,
            excluded_rel_prefixes=excl_prefixes,
        )
        tree_bytes = (json.dumps(tree_entries, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        tree_blob_sha = _write_blob(blobs_dir, tree_bytes)
        artifacts.append({
            "id": "meta_file_tree",
            "rel_path": "__meta__/file_tree_hashes.json",
            "kind": "file_tree_manifest",
            "blob_sha256": tree_blob_sha,
            "raw_sha256": tree_blob_sha,
            "normalized_sha256": tree_blob_sha,
            "hash_mode": "raw",
            "artifact_sha256": tree_blob_sha,
            "size_bytes": len(tree_bytes),
        })

        base_head = (case_doc.get("init_baseline") or {}).get("head_commit")
        diff_text = _capture_mechanical_git_diff(
            project_root,
            base_head,
            excluded_rel_paths=excl_case,
            excluded_rel_prefixes=excl_prefixes,
        )
        diff_blob_sha: Optional[str] = None
        if diff_text is not None:
            diff_bytes = diff_text.encode("utf-8")
            diff_blob_sha = _write_blob(blobs_dir, diff_bytes)
            artifacts.append({
                "id": "meta_git_diff",
                "rel_path": "__meta__/baseline_git_diff.txt",
                "kind": "baseline_git_diff",
                "blob_sha256": diff_blob_sha,
                "raw_sha256": diff_blob_sha,
                "normalized_sha256": diff_blob_sha,
                "hash_mode": "raw",
                "artifact_sha256": diff_blob_sha,
                "size_bytes": len(diff_bytes),
            })

        blind_stages = [_build_blind_stage_view(st, records[st]) for st in covered_stages]
        last_st = covered_stages[-1]
        case_head_digest = str(records[last_st].get("stage_digest") or "")
        artifacts_union_sha = canonical_json_sha256(_collect_all_stage_artifact_hashes(case_doc))
        code_shas = compute_gate_code_sha256()

        is_conflict_child = _is_conflict_derived_child_case(case_doc)
        if is_conflict_child:
            origin_code, origin_desc = _describe_root_conflict_origin(case_doc)
            lineage_instruction = (
                f"（本单系冲突派生子单，原命题 root_claim {origin_desc}，"
                "严禁将现行有效命题冒充原命题）。"
            )
        else:
            origin_code = ""
            lineage_instruction = (
                "（若发生过冲突派生，须按 effective_claim_chain 与冲突历史区分原命题系不良构、实证失败或不可满足，"
                "严禁将有效命题冒充原命题）。"
            )

        manifest_body: Dict[str, Any] = {
            "packet_version": REPLAY_PROTOCOL_VERSION,
            "schema_version": SCHEMA_VERSION,
            "profile": profile,
            "subject": case_doc.get("subject"),
            "mode": mode,
            "covered_stages": covered_stages,
            "extra_included_paths": sorted(set(extra_included_paths)),
            "root_claim": case_doc.get("root_claim"),
            "root_claim_sha256": case_doc.get("root_claim_sha256"),
            "root_conflict_origin_status": origin_code or None,
            "effective_claim": case_doc.get("effective_claim"),
            "effective_claim_chain": case_doc.get("effective_claim_chain"),
            "effective_claim_hash": case_doc.get("effective_claim_hash"),
            "init_baseline": case_doc.get("init_baseline") or {},
            "gate_sha256": code_shas["gate_sha256"],
            "lean_driver_sha256": code_shas["lean_driver_sha256"],
            "case_head_digest": case_head_digest,
            "artifacts_union_sha256": artifacts_union_sha,
            "excluded_case_rel_path": excluded_case_rel,
            "excluded_packet_dir_rel_path": excluded_packet_dir_rel,
            "excluded_sibling_paths": excluded_sibling_paths,
            "file_tree_blob_sha256": tree_blob_sha,
            "git_diff_blob_sha256": diff_blob_sha,
            "artifacts": artifacts,
            "blind_stages": blind_stages,
            "replay_instructions": (
                "请仅基于本包内 manifest.json 与 blobs/<sha256> 独立逐关复演有效命题 effective_claim"
                f"{lineage_instruction}"
                "对 covered_stages 中每一关输出三值判决 consistent / inconsistent / insufficient_context"
                "（缺上下文时在 requested_paths 中列出缺失文件路径，严禁无据推断），并在 blind_assertions 中独立给出关键被剥离判断供机械比对。"
            ),
            "expected_replay_schema": {
                "packet_sha256": "<manifest.packet_sha256>",
                "stage_verdicts": {
                    st: {
                        "verdict": "consistent | inconsistent | insufficient_context",
                        "requested_paths": [],
                        "rationale": "<逐关客观依据（非空）>",
                        **(
                            {"blind_assertions": _expected_blind_assertions_template(st, records[st])}
                            if _expected_blind_assertions_template(st, records[st])
                            else {}
                        ),
                    }
                    for st in covered_stages
                },
            },
        }
        packet_sha = canonical_json_sha256(manifest_body)
        manifest = {**manifest_body, "packet_sha256": packet_sha}
        manifest_path = _atomic_write_text(out_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

        case_doc["last_exported_packet"] = {
            "exported_at": _now_utc_iso(),
            "packet_sha256": packet_sha,
            "mode": mode,
            "covered_stages": covered_stages,
            "extra_included_paths": sorted(set(extra_included_paths)),
            "artifacts_union_sha256": artifacts_union_sha,
            "file_tree_blob_sha256": tree_blob_sha,
            "case_head_digest": case_head_digest,
            "gate_sha256": code_shas["gate_sha256"],
            "lean_driver_sha256": code_shas["lean_driver_sha256"],
        }
        case_doc["updated_at"] = _now_utc_iso()
        _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")

    print(json.dumps({
        "ok": True,
        "packet_version": REPLAY_PROTOCOL_VERSION,
        "mode": mode,
        "packet_dir": str(out_dir),
        "manifest_file": str(manifest_path),
        "packet_sha256": packet_sha,
        "covered_stages": covered_stages,
        "artifact_count": len(artifacts),
        "file_tree_count": len(tree_entries),
        "clean_room_note": "请经 cae_harness.py plan 审批后，对独立包目录执行 cae_harness.py task --clean-room --target <packet_dir> --kind review，再将回执交 verify-replay 验签。",
    }, ensure_ascii=False, indent=2))
    return 0


def _revoke_existing_verified_certificate(
    case_doc: Dict[str, Any],
    *,
    revoked_status: str,
    attempt_seq: int,
) -> None:
    """若案卷已有生效的 VERIFIED 复演证书，遇复演否决或现场探针实证失败立即撤销旧证书并降回 STRUCTURE_PASSED。"""
    old_cert = case_doc.get("replay_certificate")
    if isinstance(old_cert, dict) and old_cert.get("status") == "REPLAY_VERIFIED":
        old_cert["status"] = revoked_status
        old_cert["revoked_at"] = _now_utc_iso()
        old_cert["revoked_by_attempt_seq"] = attempt_seq
        case_doc["verification_level"] = "STRUCTURE_ONLY"
        case_doc["t_assertion_level"] = "NO_T_ASSERTION"
        case_doc["current_state"] = "STRUCTURE_PASSED"
        _set_claim_statuses(case_doc, "STRUCTURE_ONLY_UNVERIFIED")


def _append_replay_attempt(case_doc: Dict[str, Any], entry_body: Dict[str, Any]) -> Dict[str, Any]:
    attempts = case_doc.setdefault("replay_attempts", [])
    prev_hash = str(attempts[-1].get("entry_hash") or "GENESIS") if attempts else "GENESIS"
    entry = {
        "attempt_seq": len(attempts) + 1,
        "prev_hash": prev_hash,
        **entry_body,
    }
    entry["entry_hash"] = canonical_json_sha256(entry)[:24]
    attempts.append(entry)
    return entry


def _recompute_case_stage_chain(case_doc: Dict[str, Any], stages: Tuple[str, ...]) -> None:
    """在逐条核验升级 Lean 见证字段后重算全链 stage_digest，保证摘要链 100% 一致。"""
    profile = _case_profile(case_doc)
    eff_claim_hash = str(case_doc.get("effective_claim_hash") or "")
    records = case_doc.get("stage_records") or {}
    prev_digest = "GENESIS"
    for st in stages:
        rec = records.get(st)
        if not isinstance(rec, dict) or rec.get("freshness_status") == "STALE_INVALIDATED":
            break
        rec["prev_stage_digest"] = prev_digest
        rec["stage_digest"] = _compute_stage_digest(
            profile=profile,
            stage=st,
            effective_claim_hash=eff_claim_hash,
            prev_stage_digest=prev_digest,
            payload=rec.get("payload") if isinstance(rec.get("payload"), dict) else {},
            witnesses=rec.get("witnesses") if isinstance(rec.get("witnesses"), list) else [],
            verdict=str(rec.get("verdict") or "pass"),
            meta=rec.get("meta") if isinstance(rec.get("meta"), dict) else {},
            structured_issues=rec.get("structured_issues") if isinstance(rec.get("structured_issues"), list) else [],
            primary_issue_kind=rec.get("primary_issue_kind"),
        )
        prev_digest = rec["stage_digest"]


def cmd_verify_replay(args: argparse.Namespace) -> int:
    """验签净室复演回执（强制账本强绑定、盲推比对、防重复试探、逐条内核与实跑门槛及双轴终态升格）。"""
    case_path = _reject_links(Path(args.case), label="审查单路径")
    packet_dir = _reject_links(Path(args.packet), label="复演包目录").resolve()
    receipt_path = _reject_links(Path(args.receipt), label="净室复演回执").resolve()

    with case_file_lock(case_path):
        case_doc = _read_json(case_path, label="审查单")
        _verify_case_schema_version(case_doc)
        _verify_conflict_history_chain(case_doc)
        _verify_replay_attempts_chain(case_doc)
        _reconstruct_expected_next_stage(case_doc)
        profile = _case_profile(case_doc)
        stages = PROFILE_STAGES[profile]
        project_root = _resolve_case_project_root(case_doc, getattr(args, "project_root", ""), case_path=case_path)
        lean_dir_opt = Path(args.lean_dir) if getattr(args, "lean_dir", "") else None

        fresh_rep = reconcile_case_freshness(
            case_doc,
            project_root,
            case_path=case_path,
            persist_on_invalidation=True,
            lean_dir=lean_dir_opt,
        )
        if not fresh_rep["fresh"]:
            raise GateError(
                str(fresh_rep["error_code"]),
                f"验签前现场重算发现锚定文件或前提漂移（起始关口: {fresh_rep['invalidated_from_stage']}）",
                {"invalidated_from_stage": fresh_rep["invalidated_from_stage"], "drifts": fresh_rep["drifts"]},
            )

        # 1. 核验包完整性（manifest.json 与全部 blobs/<sha256> 逐字节验签）
        manifest = _read_json(packet_dir / "manifest.json", label="复演包 manifest.json")
        if manifest.get("packet_version") != REPLAY_PROTOCOL_VERSION:
            raise GateError("REPLAY_PACKET_INVALID", f"不支持的 packet_version: {manifest.get('packet_version')!r}")
        claimed_pkt_sha = str(manifest.get("packet_sha256") or "")
        body_no_sha = {k: v for k, v in manifest.items() if k != "packet_sha256"}
        recomputed_pkt_sha = canonical_json_sha256(body_no_sha)
        if not claimed_pkt_sha or claimed_pkt_sha != recomputed_pkt_sha:
            raise GateError("REPLAY_PACKET_HASH_MISMATCH", "复演包 manifest.json 自身 packet_sha256 校验失败，包疑似被篡改")

        blobs_dir = packet_dir / "blobs"
        for art in manifest.get("artifacts") or []:
            bsha = str(art.get("blob_sha256") or "")
            if not re.fullmatch(r"[0-9a-f]{64}", bsha):
                raise GateError("REPLAY_PACKET_INVALID", f"复演包声明了非法 blob_sha256 格式: {bsha!r}")
            bpath = _reject_links(blobs_dir / bsha, label="包内 blob")
            if not bpath.is_file():
                raise GateError("REPLAY_PACKET_INVALID", f"复演包缺少声明的 blob: {bsha}")
            actual_bsha = hashlib.sha256(bpath.read_bytes()).hexdigest()
            if actual_bsha != bsha:
                raise GateError("REPLAY_PACKET_HASH_MISMATCH", f"复演包 blob 字节摘要不匹配: {art.get('rel_path')}")

        # 2. 核验包与当前审查单、last_exported_packet、当前代码版本及受跟踪文件树完全一致
        cur_artifacts_union_sha = canonical_json_sha256(_collect_all_stage_artifact_hashes(case_doc))
        cur_code_shas = compute_gate_code_sha256()
        covered_stages = list(manifest.get("covered_stages") or [])
        if not covered_stages or any(st not in stages for st in covered_stages):
            raise GateError("REPLAY_PACKET_INVALID", f"复演包 covered_stages 非法: {covered_stages}")
        records = case_doc.get("stage_records") or {}
        last_st = covered_stages[-1]
        cur_head_digest = str((records.get(last_st) or {}).get("stage_digest") or "")
        last_exported = case_doc.get("last_exported_packet")
        if not isinstance(last_exported, dict) or last_exported.get("packet_sha256") != claimed_pkt_sha:
            raise GateError(
                "REPLAY_PACKET_HASH_MISMATCH",
                "复演包 packet_sha256 与审查单 last_exported_packet 不一致（拦截跨单重放、旧包或未登记包）",
            )
        if (
            manifest.get("profile") != profile
            or manifest.get("effective_claim_hash") != case_doc.get("effective_claim_hash")
            or manifest.get("artifacts_union_sha256") != cur_artifacts_union_sha
            or manifest.get("case_head_digest") != cur_head_digest
            or manifest.get("gate_sha256") != cur_code_shas["gate_sha256"]
            or manifest.get("lean_driver_sha256") != cur_code_shas["lean_driver_sha256"]
        ):
            raise GateError(
                "REPLAY_PACKET_HASH_MISMATCH",
                "复演包与当前审查单的有效命题、锚定哈希、关口摘要或状态机/驱动代码版本不匹配",
            )
        # 校验受跟踪文件树自导包后未发生未锚定依赖篡改（排除案卷自身、提交锁与包内复演目录防导包回写自毁）
        root_res_verify = project_root.resolve()
        verify_excl_case: Set[str] = set()
        verify_excl_prefixes: Set[str] = set()
        expected_excl_rel: Optional[str] = None
        expected_pkt_excl_rel: Optional[str] = None
        case_res_verify = case_path.resolve()
        if case_res_verify.is_relative_to(root_res_verify):
            expected_excl_rel = case_res_verify.relative_to(root_res_verify).as_posix()
            verify_excl_case.add(expected_excl_rel)
            verify_excl_case.add((case_res_verify.parent / f".{case_res_verify.name}.lock").relative_to(root_res_verify).as_posix())
        if packet_dir.is_relative_to(root_res_verify) and packet_dir != root_res_verify:
            expected_pkt_excl_rel = packet_dir.relative_to(root_res_verify).as_posix()
            verify_excl_prefixes.add(expected_pkt_excl_rel)
        if manifest.get("excluded_case_rel_path") != expected_excl_rel:
            raise GateError(
                "REPLAY_PACKET_HASH_MISMATCH",
                "复演包声明的 excluded_case_rel_path 与当前审查单路径不匹配",
            )
        if "excluded_packet_dir_rel_path" in manifest and manifest.get("excluded_packet_dir_rel_path") != expected_pkt_excl_rel:
            raise GateError(
                "REPLAY_PACKET_HASH_MISMATCH",
                "复演包声明的 excluded_packet_dir_rel_path 与当前复演包路径不匹配",
            )
        manifest_sibs = manifest.get("excluded_sibling_paths") or []
        if manifest_sibs:
            if not isinstance(manifest_sibs, list) or not all(isinstance(x, str) and x.strip() for x in manifest_sibs):
                raise GateError("REPLAY_PACKET_INVALID", "复演包 excluded_sibling_paths 必须为非空字符串数组")
            cur_art_rels = {str(a.get("rel_path") or "") for a in (manifest.get("artifacts") or []) if isinstance(a, dict)}
            if set(manifest_sibs) & cur_art_rels:
                raise GateError("REPLAY_PACKET_INVALID", "复演包 excluded_sibling_paths 不得排除本案锚定制品")
            for srel in manifest_sibs:
                if srel.endswith(".lock"):
                    continue
                s_disk = root_res_verify / srel
                if s_disk.is_file():
                    s_doc = _read_json(s_disk, label="verify-replay 兄弟排除项验真")
                    is_valid_case = s_doc.get("schema_version") == SCHEMA_VERSION and "current_state" in s_doc
                    is_valid_port = s_doc.get("portfolio_schema_version") == 1 and isinstance(s_doc.get("claims"), list)
                    if not (is_valid_case or is_valid_port):
                        raise GateError("REPLAY_PACKET_INVALID", f"excluded_sibling_paths 含非合法案卷/组合账本文件（防绕过文件树漂移）: {srel}")
            verify_excl_case.update(manifest_sibs)
        cur_tree_entries = _collect_project_file_tree_hashes(
            project_root,
            excluded_rel_paths=verify_excl_case,
            excluded_rel_prefixes=verify_excl_prefixes,
        )
        cur_tree_sha = hashlib.sha256(
            (json.dumps(cur_tree_entries, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        ).hexdigest()
        if manifest.get("file_tree_blob_sha256") != cur_tree_sha:
            raise GateError(
                "REPLAY_FILE_TREE_DRIFT",
                "检测到导包后项目受跟踪文件树发生变动，旧复演包已失效，请重新导包复演",
            )

        is_full_case_upgrade = (
            manifest.get("mode") == "full_case"
            and covered_stages == list(stages)
            and case_doc.get("current_state") in ("STRUCTURE_PASSED", *VERIFIED_STATES)
        )
        existing_cert = case_doc.get("replay_certificate")
        has_active_cert = isinstance(existing_cert, dict) and existing_cert.get("status") == "REPLAY_VERIFIED"
        if has_active_cert and not is_full_case_upgrade:
            raise GateError(
                "CASE_ALREADY_VERIFIED_STAGE_REPLAY_FORBIDDEN",
                "审查单已处于整单 VERIFIED 终态，禁止以单关复演追加尝试、覆盖或撤销终态证书；如需重新核验或撤销请导出整单复演包并完成完整账本验签",
            )

        # 3. 核验外部净室回执与强制账本绑定
        receipt = _read_json(receipt_path, label="净室复演回执")
        inv = receipt.get("invocation") if isinstance(receipt.get("invocation"), dict) else {}
        if receipt.get("timeout_salvage") or inv.get("timeout_salvage"):
            raise GateError("REPLAY_TIMEOUT_SALVAGE_REJECTED", "净室回执包含 timeout_salvage（超时半截产物），严禁用于验收升格")
        if receipt.get("status") != "ok" or receipt.get("succeeded") is not True:
            raise GateError("REPLAY_RECEIPT_FAILED", f"净室回执状态未成功（status={receipt.get('status')!r}, succeeded={receipt.get('succeeded')!r}）")
        if receipt.get("readonly") is not True or receipt.get("scope_verified") is not True or bool(receipt.get("changed_files")):
            raise GateError("REPLAY_SCOPE_VIOLATION", "净室回执未通过只读零改动核验（readonly/scope_verified/changed_files）")
        iso = str(receipt.get("isolation") or inv.get("isolation") or "").strip()
        is_clean_room = (iso == "clean_room") or (receipt.get("clean_room") is True) or (inv.get("clean_room") is True)
        if not is_clean_room:
            raise GateError("REPLAY_NOT_CLEAN_ROOM", f"复演回执隔离级别为 {iso or 'unknown'}，必须使用 --clean-room 净室回执")

        replayer_sid = str(receipt.get("provider_session_id") or inv.get("provider_session_id") or "").strip()
        if not replayer_sid:
            raise GateError("SAME_CONTEXT_REPLAY_FORBIDDEN", "净室回执缺少独立 provider_session_id，拒绝自签")
        # 严禁从回执自取 generator_session_id；整单升格强制传入 --generator-session-id
        gen_sid = str(getattr(args, "generator_session_id", "") or "").strip()
        if is_full_case_upgrade and not gen_sid:
            raise GateError("SAME_CONTEXT_REPLAY_FORBIDDEN", "整单升格 VERIFIED 必须显式传入 --generator-session-id 以核验异源会话")
        if gen_sid and replayer_sid == gen_sid:
            raise GateError("SAME_CONTEXT_REPLAY_FORBIDDEN", f"复演会话 ID（{replayer_sid}）与主会话 generator_session_id 相同，禁止同上下文自签")

        plan_dir_raw = str(getattr(args, "harness_plan_dir", "") or "").strip()
        if is_full_case_upgrade and not plan_dir_raw:
            raise GateError(
                "REPLAY_HARNESS_LEDGER_REQUIRED",
                "整单升格 VERIFIED 必须传入 --harness-plan-dir 完成 APPROVED 票据与机械对账账本交叉验签（禁止孤立本地手写回执）",
            )
        ledger_check: Optional[Dict[str, Any]] = None
        if plan_dir_raw:
            ledger_check = _verify_harness_ledger_crosscheck(
                receipt,
                Path(plan_dir_raw),
                packet_dir=packet_dir,
                packet_sha=claimed_pkt_sha,
                explicit_ticket_id=str(getattr(args, "ticket_id", "") or "").strip(),
                generator_session_id=gen_sid,
            )

        replayer_engine = str(receipt.get("engine") or inv.get("engine") or "").strip()
        replayer_model = str(receipt.get("model") or inv.get("actual_model") or "").strip()
        gen_family = str(getattr(args, "generator_model_family", "") or "").strip().lower()
        same_family_warn = bool(gen_family and gen_family in f"{replayer_engine} {replayer_model}".lower())

        # 4. 解析逐关三值判决，强制校验 packet_sha256、非空 rationale 与盲推比对
        verdict_obj = _extract_replay_verdict_object(receipt)
        v_pkt_sha = str(verdict_obj.get("packet_sha256") or "").strip()
        if not v_pkt_sha or v_pkt_sha != claimed_pkt_sha:
            raise GateError("REPLAY_PACKET_HASH_MISMATCH", f"复演判决必须显式声明并精确匹配 packet_sha256（收到 {v_pkt_sha[:16]!r}，期望 {claimed_pkt_sha[:16]!r}）")

        raw_sv = verdict_obj.get("stage_verdicts")
        if not isinstance(raw_sv, dict):
            raise GateError("REPLAY_INCOMPLETE_STAGES", "复演判决缺少逐关字典 stage_verdicts")

        missing_stages = [st for st in covered_stages if st not in raw_sv]
        if missing_stages:
            raise GateError("REPLAY_INCOMPLETE_STAGES", f"复演判决缺失以下关口判决: {missing_stages}")
        extra_stages = [st for st in raw_sv.keys() if st not in covered_stages]
        if extra_stages:
            raise GateError("REPLAY_UNEXPECTED_STAGES", f"复演判决包含未覆盖的额外关口键: {extra_stages}")

        parsed_sv: Dict[str, Dict[str, Any]] = {}
        inconsistent_stages: List[str] = []
        insufficient_stages: List[str] = []
        requested_paths: List[str] = []
        for st in covered_stages:
            item = raw_sv[st]
            if not isinstance(item, dict):
                raise GateError("REPLAY_VERDICT_UNPARSEABLE", f"stage_verdicts[{st}] 必须为对象")
            sv = strict_str(item.get("verdict"), f"stage_verdicts.{st}.verdict", allowed=REPLAY_STAGE_VERDICTS)
            raw_req_p = item.get("requested_paths")
            if raw_req_p is None:
                req_p: List[str] = []
            elif isinstance(raw_req_p, list) and all(isinstance(x, str) and x.strip() for x in raw_req_p):
                req_p = [x.strip() for x in raw_req_p]
            else:
                raise GateError("SCHEMA_TYPE_ERROR", f"stage_verdicts.{st}.requested_paths 必须为字符串数组（各元素须为非空字符串）")
            rat = strict_str(item.get("rationale"), f"stage_verdicts.{st}.rationale")
            ba = item.get("blind_assertions")
            parsed_sv[st] = {
                "verdict": sv,
                "requested_paths": req_p,
                "rationale": rat,
                **({"blind_assertions": ba} if ba is not None else {}),
            }
            if sv == "inconsistent":
                inconsistent_stages.append(st)
            elif sv == "insufficient_context":
                if not req_p:
                    raise GateError("REPLAY_INSUFFICIENT_MISSING_PATHS", f"stage_verdicts[{st}] 判为 insufficient_context 时必须提供非空 requested_paths")
                insufficient_stages.append(st)
                for p in req_p:
                    if p not in requested_paths:
                        requested_paths.append(p)

        blind_mismatches: List[Dict[str, Any]] = []
        if not inconsistent_stages and not insufficient_stages:
            blind_mismatches = _verify_blind_assertions(covered_stages, records, parsed_sv)

        # 区分正当补包（前次 insufficient_context 且本次新增了 extra_included_paths）与同资产重复试探
        prior_attempts = case_doc.get("replay_attempts") or []
        cur_extra_paths = set(manifest.get("extra_included_paths") or [])
        fitting_prior_hits = 0
        for prev in prior_attempts:
            if prev.get("artifacts_union_sha256") != cur_artifacts_union_sha:
                continue
            prev_out = prev.get("outcome")
            if prev_out in ("inconsistent", "blind_assertion_mismatch", "probe_rerun_failed"):
                fitting_prior_hits += 1
            elif prev_out == "insufficient_context":
                prev_extras = set(prev.get("extra_included_paths") or [])
                if not (cur_extra_paths - prev_extras):
                    # 未补入任何新上下文却用同资产重复重演，记为疑似重复试探
                    fitting_prior_hits += 1
        packet_fitting_suspected = fitting_prior_hits > 0

        outcome = (
            "inconsistent" if inconsistent_stages
            else ("insufficient_context" if insufficient_stages else ("blind_assertion_mismatch" if blind_mismatches else "consistent"))
        )
        rec_block = receipt.get("reconciliation") if isinstance(receipt.get("reconciliation"), dict) else {}
        attempt_entry = _append_replay_attempt(case_doc, {
            "recorded_at": _now_utc_iso(),
            "mode": manifest.get("mode"),
            "packet_sha256": claimed_pkt_sha,
            "artifacts_union_sha256": cur_artifacts_union_sha,
            "extra_included_paths": sorted(cur_extra_paths),
            "replayer_session_id": replayer_sid,
            "replayer_engine": replayer_engine,
            "replayer_model": replayer_model,
            "same_model_family_warning": same_family_warn,
            "outcome": outcome,
            "packet_fitting_suspected": packet_fitting_suspected,
            "stage_verdicts": parsed_sv,
            "blind_assertion_mismatches": blind_mismatches,
            "harness_run_id": rec_block.get("run_id"),
            "ledger_check": ledger_check,
        })
        case_doc["updated_at"] = _now_utc_iso()

        if inconsistent_stages or blind_mismatches:
            # 若该案卷此前已升格 VERIFIED_*，一旦被合法净室复演否决，立即撤销旧证书并降回 STRUCTURE_PASSED
            _revoke_existing_verified_certificate(
                case_doc,
                revoked_status="REVOKED_BY_REPLAY_CONFLICT",
                attempt_seq=attempt_entry["attempt_seq"],
            )
            _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
            if inconsistent_stages:
                raise GateError(
                    "REPLAY_VERDICT_CONFLICT",
                    f"净室复演在关口 {inconsistent_stages} 给出 inconsistent 冲突裁定，拒绝升格并撤销任何既有 VERIFIED 证书",
                    {"inconsistent_stages": inconsistent_stages, "attempt_seq": attempt_entry["attempt_seq"]},
                )
            raise GateError(
                "REPLAY_ASSERTION_MISMATCH",
                "净室复演独立盲推的 blind_assertions 与案卷原始结论不一致（一.8/四.4 盲推比对失败），拒绝升格 VERIFIED",
                {"mismatches": blind_mismatches, "attempt_seq": attempt_entry["attempt_seq"]},
            )
        if insufficient_stages:
            if has_active_cert:
                _revoke_existing_verified_certificate(
                    case_doc,
                    revoked_status="REVOKED_BY_REPLAY_INSUFFICIENT_CONTEXT",
                    attempt_seq=attempt_entry["attempt_seq"],
                )
            _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
            raise GateError(
                "REPLAY_INSUFFICIENT_CONTEXT",
                f"净室复演在关口 {insufficient_stages} 报告上下文不足，请按 requested_paths 经 --include-path 补包重演（严禁无据推断放行）",
                {"insufficient_stages": insufficient_stages, "requested_paths": requested_paths, "attempt_seq": attempt_entry["attempt_seq"]},
            )

        # 5. 全覆盖关口均为 consistent 且盲推比对通过：在独立工作副本上完成全部 Lean 升级与探针重跑后再原子落盘（杜绝半升格 BROKEN_STAGE_CHAIN）
        rerun_probes: List[Dict[str, Any]] = []
        if is_full_case_upgrade:
            def _persist_upgrade_rejection(
                *,
                failed_outcome: str,
                revoke_status: Optional[str] = None,
                skip_write_if_active_cert: bool = False,
            ) -> None:
                if skip_write_if_active_cert and has_active_cert:
                    return
                attempt_entry["outcome"] = failed_outcome
                body_no_h = {k: v for k, v in attempt_entry.items() if k != "entry_hash"}
                attempt_entry["entry_hash"] = canonical_json_sha256(body_no_h)[:24]
                if revoke_status and has_active_cert:
                    _revoke_existing_verified_certificate(
                        case_doc,
                        revoked_status=revoke_status,
                        attempt_seq=attempt_entry["attempt_seq"],
                    )
                _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")

            pre_lean_head_digest = cur_head_digest
            work_doc = copy.deepcopy(case_doc)
            work_records = work_doc.get("stage_records") or {}
            # 5a) 在工作副本上逐条精准核验每条 ast_only Lean 见证与传递本地导入，严禁半升格落盘
            lean_witnesses = [
                (st, w) for st in stages
                for w in (work_records[st].get("witnesses") or [])
                if w.get("type") == "lean_theorem"
            ]
            ast_only_leaks = [(st, w) for st, w in lean_witnesses if w.get("verification_level") != "kernel_compiled"]
            if ast_only_leaks:
                if not getattr(args, "run_lean", False):
                    _persist_upgrade_rejection(failed_outcome="upgrade_gate_rejected", skip_write_if_active_cert=True)
                    raise GateError(
                        "UNVERIFIED_AST_ONLY_LEAN",
                        "审查单包含未经 --run-lean 真内核编译的 ast_only lean_theorem 见证，禁止升格 VERIFIED（请在 advance 或 verify-replay 启用 --run-lean）",
                    )
                lean_audit = audit_lean_suite(
                    Path(args.lean_dir) if getattr(args, "lean_dir", "") else None,
                    run_lean=True,
                    lean_cmd=getattr(args, "lean_cmd", "") or "",
                    wsl_lean=bool(getattr(args, "wsl_lean", False)),
                    profile=profile,
                )
                if not lean_audit["ok"]:
                    _persist_upgrade_rejection(failed_outcome="lean_gate_failed", revoke_status="REVOKED_BY_LEAN_GATE_FAILURE")
                    raise GateError("LEAN_GATE_FAILED", "升格 VERIFIED 时现场 --run-lean 真内核校验未通过")
                k_thms_by_mod = lean_audit.get("kernel_theorems") or {}
                ambig_by_mod = lean_audit.get("ambiguous_short_names") or {}
                src_hashes_by_mod = lean_audit.get("source_hashes") or {}
                trans_by_mod = lean_audit.get("local_transitive_imports") or {}
                for st, w in ast_only_leaks:
                    mod = str(w.get("module") or "")
                    thm = str(w.get("theorem") or "")
                    if thm in (ambig_by_mod.get(mod) or []):
                        _persist_upgrade_rejection(failed_outcome="lean_gate_failed", revoke_status="REVOKED_BY_LEAN_GATE_FAILURE")
                        raise GateError("AMBIGUOUS_THEOREM_NAME", f"{st} 见证 {mod}.{thm} 存在短名歧义，禁止升格")
                    k_info = (k_thms_by_mod.get(mod) or {}).get(thm)
                    deps_ok = True
                    recorded_deps = [d for d in (w.get("lean_local_imports") or []) if isinstance(d, dict) and d.get("module")]
                    if mod in trans_by_mod:
                        rec_dep_mods = sorted(str(d["module"]) for d in recorded_deps)
                        if rec_dep_mods != sorted(str(x) for x in (trans_by_mod.get(mod) or [])):
                            deps_ok = False
                    for dep in recorded_deps:
                        dmod = str(dep["module"])
                        if dep.get("lean_source_sha256") and src_hashes_by_mod.get(dmod) != dep.get("lean_source_sha256"):
                            deps_ok = False
                            break
                    if not k_info or not deps_ok or (w.get("lean_source_sha256") and src_hashes_by_mod.get(mod) != w.get("lean_source_sha256")):
                        _persist_upgrade_rejection(failed_outcome="lean_gate_failed", revoke_status="REVOKED_BY_LEAN_GATE_FAILURE")
                        raise GateError(
                            "UNVERIFIED_AST_ONLY_LEAN",
                            f"{st} 的 Lean 见证 {mod}.{thm} 未在当前 --run-lean 审计套件中逐条命中或源码/传递导入哈希不匹配，禁止批量升格为 kernel_compiled",
                        )
                    w["verification_level"] = "kernel_compiled"
                    w["verified"] = True
                    w["lean_compiler_status"] = "passed"
                    w["kernel_full_name"] = k_info["full_name"]
                    w["kernel_type_sha256"] = k_info["type_sha256"]
                _recompute_case_stage_chain(work_doc, stages)
                cur_artifacts_union_sha = canonical_json_sha256(_collect_all_stage_artifact_hashes(work_doc))
            post_lean_head_digest = str((work_records.get(last_st) or {}).get("stage_digest") or "")

            # 5b) 禁止任何离线自报探针混入升格；含实跑探针强制当轮 --allow-probe-exec 重跑且先落盘尝试账本
            all_probes = [
                w for st in stages
                for w in (work_records[st].get("witnesses") or [])
                if w.get("type") == "probe_exec"
            ]
            offline_probes = [w for w in all_probes if not (w.get("live_verified") is True and w.get("execute") is True)]
            live_probes = [w for w in all_probes if w.get("live_verified") is True and w.get("execute") is True]
            if offline_probes:
                _persist_upgrade_rejection(failed_outcome="upgrade_gate_rejected", revoke_status="REVOKED_BY_OFFLINE_PROBE")
                raise GateError(
                    "OFFLINE_PROBE_CANNOT_GRANT_VERIFIED",
                    f"审查单包含 {len(offline_probes)} 条离线自报 probe_exec（execute=false），严禁借混入实跑探针不当升格 VERIFIED（离线回执最高封顶 STRUCTURE_PASSED）",
                )
            kernel_leaks_ok = [w for _, w in lean_witnesses if w.get("verification_level") == "kernel_compiled" and w.get("verified") is True]
            if not live_probes and not kernel_leaks_ok:
                _persist_upgrade_rejection(failed_outcome="upgrade_gate_rejected", revoke_status="REVOKED_BY_MISSING_LIVE_WITNESS")
                raise GateError(
                    "MISSING_LIVE_OR_KERNEL_WITNESS",
                    "审查单既无实跑 probe_exec 探针又无经真内核编译的 lean_theorem 见证，缺少外部确定性执行验签，最高封顶 STRUCTURE_PASSED",
                )
            if live_probes:
                if not getattr(args, "allow_probe_exec", False):
                    _persist_upgrade_rejection(failed_outcome="upgrade_gate_rejected", skip_write_if_active_cert=True)
                    raise GateError(
                        "PROBE_RERUN_REQUIRED_FOR_VERIFIED",
                        "升格 VERIFIED 时必须显式传入 --allow-probe-exec 以在终态哈希下现场重跑本地已锁定实跑探针",
                    )
                # 重跑探针失败须在未突变原案卷上保留失败账本并撤销既有 VERIFIED 证书，严禁写入半升格副本
                try:
                    for pw in live_probes:
                        rerun_probes.append(rerun_live_probe(pw, project_root))
                except GateError:
                    _persist_upgrade_rejection(failed_outcome="probe_rerun_failed", revoke_status="REVOKED_BY_PROBE_RERUN_FAILURE")
                    raise

            cert = {
                "status": "REPLAY_VERIFIED",
                "verified_at": _now_utc_iso(),
                "attempt_seq": attempt_entry["attempt_seq"],
                "attempt_entry_hash": attempt_entry["entry_hash"],
                "packet_sha256": claimed_pkt_sha,
                "manifest_case_head_digest": pre_lean_head_digest,
                "case_head_digest": post_lean_head_digest,
                "lean_upgraded_during_replay": bool(ast_only_leaks),
                "artifacts_union_sha256": cur_artifacts_union_sha,
                "file_tree_blob_sha256": cur_tree_sha,
                "effective_claim_hash": work_doc.get("effective_claim_hash"),
                "gate_sha256": cur_code_shas["gate_sha256"],
                "lean_driver_sha256": cur_code_shas["lean_driver_sha256"],
                "replayer_session_id": replayer_sid,
                "replayer_engine": replayer_engine,
                "replayer_client": replayer_engine.split(":", 1)[0] if replayer_engine else "",
                "replayer_model": replayer_model,
                "same_model_family_warning": same_family_warn,
                "packet_fitting_suspected": packet_fitting_suspected,
                "harness_run_id": rec_block.get("run_id"),
                "ledger_check": ledger_check,
                "rerun_live_probes_count": len(rerun_probes),
                "stage_verdicts": parsed_sv,
            }
            work_doc["replay_certificate"] = cert
            work_doc["verification_level"] = "VERIFIED"
            last_meta = (work_records[stages[-1]].get("meta") or {})
            can_assert_t = (last_meta.get("allow_t_assertion") is True) and (not packet_fitting_suspected)
            if can_assert_t:
                work_doc["t_assertion_level"] = "T_ASSERTED"
                work_doc["current_state"] = "VERIFIED_T_ASSERTED"
                eff_status = "PASSED_ALL_GATES"
            else:
                work_doc["t_assertion_level"] = "NO_T_ASSERTION"
                work_doc["current_state"] = "VERIFIED_NO_T"
                eff_status = "VERIFIED_NO_T_ASSERTION"
            # 按显式谱系事件保护冲突派生子单的 original_claim_status，不以链长隐式推断
            _set_claim_statuses(work_doc, eff_status)
            case_doc = work_doc
        else:
            stage_certs = case_doc.setdefault("stage_replay_certificates", {})
            for st in covered_stages:
                stage_certs[st] = {
                    "status": "REPLAY_VERIFIED",
                    "verified_at": _now_utc_iso(),
                    "packet_sha256": claimed_pkt_sha,
                    "replayer_session_id": replayer_sid,
                    "verdict": parsed_sv[st],
                }

        _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")

    print(json.dumps({
        "ok": True,
        "replay_status": "REPLAY_VERIFIED",
        "upgraded_case_terminal": is_full_case_upgrade,
        "current_state": case_doc["current_state"],
        "verification_level": case_doc["verification_level"],
        "t_assertion_level": case_doc["t_assertion_level"],
        "original_claim_status": case_doc["original_claim_status"],
        "effective_claim_status": case_doc.get("effective_claim_status"),
        "packet_sha256": claimed_pkt_sha,
        "attempt_seq": attempt_entry["attempt_seq"],
        "packet_fitting_suspected": packet_fitting_suspected,
        "same_model_family_warning": same_family_warn,
        "rerun_live_probes_count": len(rerun_probes),
    }, ensure_ascii=False, indent=2))
    return 0


__all__ = ["REPLAY_PROTOCOL_VERSION", "cmd_export_packet", "cmd_verify_replay"]
