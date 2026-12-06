# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.case - 审查单读写、前驱链校验、双哈希精准失活、双正交轴判定与重构幂等事务。"""

from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import errno
import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .contract import (
    ALL_STAGES,
    FEEDBACK_LAYERS,
    ISSUE_KIND_PRIORITY,
    LOCKED_HISTORY_STATES,
    PROFILE_HOLD_STAGE,
    PROFILE_HOLD_STATE,
    PROFILE_ROOT_HALT_STAGES,
    PROFILE_STAGES,
    PROFILES,
    SCHEMA_VERSION,
    TERMINAL_ADVANCE_BLOCK_STATES,
    VERIFIED_STATES,
    GateError,
    _atomic_write_text,
    _normalize_claim_text,
    _now_utc_iso,
    _read_json,
    _reject_links,
    canonical_json_sha256,
    case_file_lock,
    compute_gate_code_sha256,
)
from .evidence import _verify_witness_list, recompute_witness_drift, rerun_live_probe
from .lean_gate import audit_lean_suite
from .rules import _STAGE_EVALUATORS, _validate_non_formalized_zones


_CONFLICT_DERIVED_LINEAGE_KINDS = frozenset({"rebase_ontology", "downgrade_claim"})
_ORIGINAL_CONFLICT_LOCKED_STATUS = "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED"
_ROOT_NOT_CONFLICTED_ORIGIN = "ROOT_NOT_CONFLICTED"
_HALT_FAILURE_STATUSES = frozenset({
    "ILL_FORMED_ROOT",
    "UNSAT_ROOT_CONFLICT",
    "UNSAT_CLOSURE_CONFLICT",
    "OVERREACH_CLOSURE_HOLD",
    "UNDETERMINED_CLOSURE_HOLD",
    "VV_FAILED",
})


def _is_non_conflict_generalization_lineage(case_doc: Dict[str, Any]) -> bool:
    """判断案卷是否已脱离原始 root_claim 且仅经历非冲突推广谱系（尚未经过任何冲突出边）。"""
    if _is_conflict_derived_child_case(case_doc):
        return False
    chain = case_doc.get("effective_claim_chain")
    if isinstance(chain, list) and len(chain) > 1:
        non_root_kinds = [
            str(e.get("kind") or "").strip()
            for e in chain[1:]
            if isinstance(e, dict)
        ]
        if non_root_kinds and all(bool(k) and k not in _CONFLICT_DERIVED_LINEAGE_KINDS for k in non_root_kinds):
            return True
    root_claim = str(case_doc.get("root_claim") or case_doc.get("original_claim") or "")
    eff_claim = str(case_doc.get("effective_claim") or root_claim)
    ev_kind = str(case_doc.get("lineage_event_kind") or "").strip()
    if ev_kind and ev_kind not in _CONFLICT_DERIVED_LINEAGE_KINDS and root_claim and eff_claim != root_claim:
        return True
    return False


def _is_conflict_derived_child_case(case_doc: Dict[str, Any]) -> bool:
    """严格按显式冲突派生谱系证据判断是否为冲突派生子单，绝不因链长、普通 parent_case 或旧版遗留锁状态误锁非冲突链。"""
    chain = case_doc.get("effective_claim_chain")
    has_typed_non_root = False
    if isinstance(chain, list) and len(chain) > 1:
        non_root_entries = [e for e in chain[1:] if isinstance(e, dict)]
        non_root_kinds = [str(e.get("kind") or "").strip() for e in non_root_entries]
        if any(k in _CONFLICT_DERIVED_LINEAGE_KINDS for k in non_root_kinds):
            return True
        if non_root_kinds and all(bool(k) for k in non_root_kinds):
            has_typed_non_root = True
            # 全部非根谱系节点均明确标注为非冲突事件，严禁被旧版锁字段或 parent_case 续锁
            if (
                case_doc.get("derived_from_conflict") is not True
                and str(case_doc.get("lineage_event_kind") or "").strip() not in _CONFLICT_DERIVED_LINEAGE_KINDS
            ):
                return False

    if case_doc.get("derived_from_conflict") is True:
        return True
    if str(case_doc.get("lineage_event_kind") or "").strip() in _CONFLICT_DERIVED_LINEAGE_KINDS:
        return True

    # 兼容旧版冲突派生子单（仅当无明确非冲突类型链、且同时具备冲突出边来源路径与非空祖先冲突历史）
    if not has_typed_non_root:
        has_conflict_parent_link = bool(
            str(case_doc.get("rebased_from_case") or "").strip()
            or str(case_doc.get("downgraded_from_case") or "").strip()
        )
        if has_conflict_parent_link and bool(case_doc.get("immutable_conflict_history")):
            return True
    return False


def _infer_failure_status_from_conflict_entry(entry: Dict[str, Any], profile: str) -> Optional[str]:
    """根据冲突历史条目中的 stage 与 structured_issues 精确还原终止失败类型。"""
    if not isinstance(entry, dict) or profile not in PROFILE_STAGES:
        return None
    stage = str(entry.get("stage") or "").strip()
    if not stage:
        return None
    s_issues = entry.get("structured_issues") or []
    kinds = [
        str(it.get("kind") or "").strip()
        for it in s_issues
        if isinstance(it, dict) and str(it.get("kind") or "").strip()
    ]
    primary_kind = max(kinds, key=lambda k: ISSUE_KIND_PRIORITY.get(k, 0)) if kinds else ""
    if stage in PROFILE_ROOT_HALT_STAGES[profile]:
        return "ILL_FORMED_ROOT" if primary_kind == "ILL_FORMED" else "UNSAT_ROOT_CONFLICT"
    if stage == PROFILE_HOLD_STAGE[profile]:
        return "UNSAT_CLOSURE_CONFLICT" if primary_kind in ("ILL_FORMED", "UNSAT") else "UNDETERMINED_OR_OVERREACH_HOLD"
    if stage in PROFILE_STAGES[profile]:
        return "VV_FAILED"
    return None


def _recover_current_halt_failure_status(case_doc: Dict[str, Any]) -> str:
    """从当前案卷的 HALT_* 状态、stage_records 与本代冲突历史恢复真实失败类型，免疫旧版子单残留 effective_claim_status=PENDING。"""
    profile = _case_profile(case_doc)
    cur_state = str(case_doc.get("current_state") or "")
    records = case_doc.get("stage_records") or {}

    if cur_state == "HALT_VV_CONFLICT":
        return "VV_FAILED"
    if cur_state == "HALT_CLOSURE_CONFLICT":
        return "UNSAT_CLOSURE_CONFLICT"
    if cur_state in {"HOLD_S3", "HOLD_L2"}:
        hold_rec = records.get(PROFILE_HOLD_STAGE[profile])
        if isinstance(hold_rec, dict):
            h_pkind = str(hold_rec.get("primary_issue_kind") or "").strip()
            h_issues = hold_rec.get("structured_issues") or []
            if h_pkind == "UNDETERMINED" and h_issues and all(
                isinstance(it, dict) and str(it.get("kind") or "") == "UNDETERMINED"
                for it in h_issues
            ):
                return "UNDETERMINED_CLOSURE_HOLD"
        return "OVERREACH_CLOSURE_HOLD"
    if cur_state == "HALT_ROOT_CONFLICT":
        rc_stage = str(case_doc.get("root_conflict_stage") or "").strip()
        cand_stages = ([rc_stage] if rc_stage else []) + [
            st for st in PROFILE_ROOT_HALT_STAGES[profile] if st != rc_stage
        ]
        for st in cand_stages:
            rec = records.get(st)
            if isinstance(rec, dict) and rec.get("verdict") == "conflict":
                pkind = str(rec.get("primary_issue_kind") or "").strip()
                if not pkind:
                    inferred = _infer_failure_status_from_conflict_entry(
                        {"stage": st, "structured_issues": rec.get("structured_issues") or []},
                        profile,
                    )
                    if inferred in _HALT_FAILURE_STATUSES:
                        return inferred
                return "ILL_FORMED_ROOT" if pkind == "ILL_FORMED" else "UNSAT_ROOT_CONFLICT"

    eff_claim = str(case_doc.get("effective_claim") or case_doc.get("root_claim") or "")
    for entry in reversed(case_doc.get("immutable_conflict_history") or []):
        if not isinstance(entry, dict):
            continue
        if eff_claim and str(entry.get("effective_claim") or "") != eff_claim:
            continue
        inferred = _infer_failure_status_from_conflict_entry(entry, profile)
        if inferred in _HALT_FAILURE_STATUSES:
            return inferred

    eff_status = str(case_doc.get("effective_claim_status") or "").strip()
    if eff_status in _HALT_FAILURE_STATUSES:
        return eff_status
    orig_status = str(case_doc.get("original_claim_status") or "").strip()
    if orig_status in _HALT_FAILURE_STATUSES:
        return orig_status
    return "UNSAT_ROOT_CONFLICT"


def _resolve_root_failure_origin(case_doc: Dict[str, Any]) -> str:
    """精确还原原始 root_claim 的真实终止失败类型；若原根命题经非冲突推广后才在子代失败，严禁将子代失败归给根命题。"""
    recorded = str(case_doc.get("root_conflict_origin_status") or "").strip()
    if recorded in _HALT_FAILURE_STATUSES or recorded == _ROOT_NOT_CONFLICTED_ORIGIN:
        return recorded

    chain = case_doc.get("effective_claim_chain") or []
    root_claim = str(case_doc.get("root_claim") or case_doc.get("original_claim") or "")
    eff_claim = str(case_doc.get("effective_claim") or root_claim)
    is_direct_root = (
        not _is_conflict_derived_child_case(case_doc)
        and not _is_non_conflict_generalization_lineage(case_doc)
        and (not isinstance(chain, list) or len(chain) <= 1)
        and (not root_claim or eff_claim == root_claim)
    )

    if is_direct_root:
        cur_state = str(case_doc.get("current_state") or "")
        if cur_state in {"HALT_ROOT_CONFLICT", "HALT_CLOSURE_CONFLICT", "HALT_VV_CONFLICT", "HOLD_S3", "HOLD_L2"}:
            return _recover_current_halt_failure_status(case_doc)
        orig = str(case_doc.get("original_claim_status") or "").strip()
        if orig in _HALT_FAILURE_STATUSES:
            return orig
        if orig.startswith("ILL_FORMED"):
            return "ILL_FORMED_ROOT"
        if orig.startswith("VV_FAILED"):
            return "VV_FAILED"
        if orig.startswith("OVERREACH"):
            return "OVERREACH_CLOSURE_HOLD"
        if orig.startswith("UNDETERMINED"):
            return "UNDETERMINED_CLOSURE_HOLD"
        if orig.startswith("UNSAT"):
            return "UNSAT_ROOT_CONFLICT"
        return ""

    # 仅当有效命题链的第一步出边（chain[1]，直接离开 root_claim）属于冲突派生时，其 parent_failure_status 才代表 root_claim 的失败类型
    first_step_kind = ""
    if isinstance(chain, list) and len(chain) > 1 and isinstance(chain[1], dict):
        first_step_kind = str(chain[1].get("kind") or "").strip()
        if first_step_kind in _CONFLICT_DERIVED_LINEAGE_KINDS:
            pfs = str(chain[1].get("parent_failure_status") or "").strip()
            if pfs in _HALT_FAILURE_STATUSES:
                return pfs

    history = case_doc.get("immutable_conflict_history") or []
    if history:
        profile = _case_profile(case_doc)
        root_matches: List[str] = []
        for entry in history:
            if not isinstance(entry, dict):
                continue
            if root_claim and str(entry.get("effective_claim") or "") == root_claim:
                inferred = _infer_failure_status_from_conflict_entry(entry, profile)
                if inferred in _HALT_FAILURE_STATUSES:
                    root_matches.append(inferred)
        if root_matches:
            return root_matches[-1]

    # 若离开 root_claim 的第一步为显式非冲突推广事件且根命题无任何终止冲突记录，明确标为原根命题未冲突
    if (first_step_kind and first_step_kind not in _CONFLICT_DERIVED_LINEAGE_KINDS) or _is_non_conflict_generalization_lineage(case_doc):
        return _ROOT_NOT_CONFLICTED_ORIGIN
    return ""


def _describe_root_conflict_origin(case_doc: Dict[str, Any]) -> Tuple[str, str]:
    """返回 (origin_code, 中文原命题失败类型描述)，在报告与净室复演包间保持四类来源精确一致。"""
    origin = _resolve_root_failure_origin(case_doc)
    if origin == _ROOT_NOT_CONFLICTED_ORIGIN:
        return origin, "未曾于本案冲突态失败（本次降格或重构源于非冲突推广后的下级父命题失败，详见 effective_claim_chain）"
    if origin.startswith("ILL_FORMED"):
        return origin, "在原语义下不良构（ILL_FORMED）"
    if origin == "VV_FAILED":
        return origin, "在原语义下实证确认失败（VV_FAILED）"
    if origin == "OVERREACH_CLOSURE_HOLD":
        return origin, "在原语义下超出前提封闭边界越权（OVERREACH）"
    if origin == "UNDETERMINED_CLOSURE_HOLD":
        return origin, "在原语义下因封闭判据缺失语义未定（UNDETERMINED）"
    if origin in ("UNSAT_ROOT_CONFLICT", "UNSAT_CLOSURE_CONFLICT"):
        return origin, "在原语义下不可满足（UNSAT）"
    return origin, "在原语义下已于冲突态锁定（具体失败类别见谱系与冲突历史）"


def _set_claim_statuses(case_doc: Dict[str, Any], effective_status: str) -> None:
    """更新现行有效命题状态：保护冲突派生原判，同时绝不将非冲突推广子代的失败归给未冲突的原根命题。"""
    case_doc["effective_claim_status"] = effective_status
    if _is_conflict_derived_child_case(case_doc):
        if _resolve_root_failure_origin(case_doc) == _ROOT_NOT_CONFLICTED_ORIGIN:
            case_doc["original_claim_status"] = _ROOT_NOT_CONFLICTED_ORIGIN
        else:
            case_doc["original_claim_status"] = _ORIGINAL_CONFLICT_LOCKED_STATUS
    elif _is_non_conflict_generalization_lineage(case_doc):
        case_doc["original_claim_status"] = _ROOT_NOT_CONFLICTED_ORIGIN
    else:
        case_doc["original_claim_status"] = effective_status


def _detect_neutral_caller(explicit: str = "") -> str:
    """中性识别发起客户端，绝不在未知宿主下默认偏向任一单端。"""
    import os
    raw = str(explicit or "").strip().lower()
    raw = {"cc": "claude", "agy": "antigravity"}.get(raw, raw)
    if raw in ("antigravity", "codex", "claude", "dsh"):
        return raw
    env_caller = os.environ.get("CAE_HARNESS_CALLER", "").strip().lower()
    env_caller = {"cc": "claude", "agy": "antigravity"}.get(env_caller, env_caller)
    if env_caller in ("antigravity", "codex", "claude", "dsh"):
        return env_caller
    if any(os.environ.get(k, "").strip() for k in ("CODEX_THREAD_ID", "CODEX_CI")):
        return "codex"
    if any(os.environ.get(k, "").strip() for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_SESSION_ID")):
        return "claude"
    if any(os.environ.get(k, "").strip() for k in ("DSH_SESSION_ID", "DSH_PROFILE")):
        return "dsh"
    if any(os.environ.get(k, "").strip() for k in ("ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID", "AGY_CONVERSATION_ID", "ANTIGRAVITY_APP_DATA_DIR")):
        return "antigravity"
    return ""


def _capture_git_baseline(project_root: Path) -> Dict[str, Any]:
    """记录 init 时的基线 Git HEAD、树哈希及本地标签同步态（非 Git 目录优雅留空）。"""
    try:
        head = subprocess.check_output(
            ["git", "--no-optional-locks", "rev-parse", "HEAD"],
            cwd=str(project_root),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        tree = subprocess.check_output(
            ["git", "--no-optional-locks", "rev-parse", "HEAD^{tree}"],
            cwd=str(project_root),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        head_tags: List[str] = []
        latest_tag: Optional[str] = None
        commits_since_latest_tag: Optional[int] = None
        try:
            ht_out = subprocess.check_output(
                ["git", "--no-optional-locks", "tag", "--points-at", "HEAD"],
                cwd=str(project_root), stderr=subprocess.DEVNULL, text=True, timeout=5,
            )
            head_tags = [ln.strip() for ln in ht_out.splitlines() if ln.strip()]
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            lt_out = subprocess.check_output(
                ["git", "--no-optional-locks", "describe", "--tags", "--abbrev=0"],
                cwd=str(project_root), stderr=subprocess.DEVNULL, text=True, timeout=5,
            ).strip()
            if lt_out:
                latest_tag = lt_out
                cnt_out = subprocess.check_output(
                    ["git", "--no-optional-locks", "rev-list", "--count", f"{latest_tag}..HEAD"],
                    cwd=str(project_root), stderr=subprocess.DEVNULL, text=True, timeout=5,
                ).strip()
                if cnt_out.isdigit():
                    commits_since_latest_tag = int(cnt_out)
        except (OSError, subprocess.SubprocessError):
            pass
        return {
            "is_git_repo": True,
            "head_commit": head,
            "tree_sha": tree,
            "head_tags": head_tags,
            "latest_tag": latest_tag,
            "commits_since_latest_tag": commits_since_latest_tag,
        }
    except (OSError, subprocess.SubprocessError):
        return {
            "is_git_repo": False,
            "head_commit": None,
            "tree_sha": None,
            "head_tags": [],
            "latest_tag": None,
            "commits_since_latest_tag": None,
        }


def _append_conflict_history(case_doc: Dict[str, Any], stage: str, structured_issues: List[Dict[str, str]]) -> None:
    history = case_doc.setdefault("immutable_conflict_history", [])
    prev_hash = str(history[-1].get("entry_hash", "")) if history else "GENESIS"
    entry: Dict[str, Any] = {
        "recorded_at": _now_utc_iso(),
        "stage": stage,
        "original_claim": case_doc.get("root_claim") or case_doc.get("original_claim"),
        "effective_claim": case_doc.get("effective_claim") or case_doc.get("original_claim"),
        "issues": [it["message"] for it in structured_issues],
        "structured_issues": list(structured_issues),
        "prev_hash": prev_hash,
    }
    digest_payload = json.dumps(entry, ensure_ascii=False, sort_keys=True).encode("utf-8")
    entry["entry_hash"] = hashlib.sha256(digest_payload).hexdigest()[:24]
    history.append(entry)
    case_doc["conflict_history_count"] = len(history)


def _verify_conflict_history_chain(case_doc: Dict[str, Any]) -> None:
    history = case_doc.get("immutable_conflict_history")
    if history is None:
        if case_doc.get("root_conflict_stage") or case_doc.get("first_conflict_stage") or int(case_doc.get("conflict_history_count") or 0) > 0:
            raise GateError("CONFLICT_HISTORY_TAMPERED", "审查单记录过冲突但 immutable_conflict_history 被删除")
        return
    if not isinstance(history, list):
        raise GateError("CONFLICT_HISTORY_TAMPERED", "immutable_conflict_history 必须为列表")
    recorded_count = case_doc.get("conflict_history_count")
    if recorded_count is not None and (type(recorded_count) is not int or len(history) < recorded_count):
        raise GateError(
            "CONFLICT_HISTORY_TAMPERED",
            f"immutable_conflict_history 长度（{len(history)}）少于登记计数（{recorded_count}），疑似截断末条",
        )
    records = case_doc.get("stage_records") or {}
    conflict_rec_count = sum(1 for r in records.values() if isinstance(r, dict) and r.get("verdict") == "conflict")
    if (case_doc.get("root_conflict_stage") or case_doc.get("first_conflict_stage") or conflict_rec_count > 0) and len(history) < max(1, conflict_rec_count):
        raise GateError("CONFLICT_HISTORY_TAMPERED", "审查单存在冲突标记或冲突关口但冲突历史条数不足，疑似被删改")
    expected_prev = "GENESIS"
    for idx, entry in enumerate(history, 1):
        if not isinstance(entry, dict):
            raise GateError("CONFLICT_HISTORY_TAMPERED", f"冲突历史第 {idx} 条非对象")
        if entry.get("prev_hash") != expected_prev:
            raise GateError("CONFLICT_HISTORY_TAMPERED", f"冲突历史第 {idx} 条 prev_hash 断裂")
        recorded_hash = str(entry.get("entry_hash") or "")
        body = {k: v for k, v in entry.items() if k != "entry_hash"}
        recomputed = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        if recorded_hash != recomputed:
            raise GateError("CONFLICT_HISTORY_TAMPERED", f"冲突历史第 {idx} 条 entry_hash 校验失败，疑似被篡改")
        expected_prev = recorded_hash


def _verify_replay_attempts_chain(case_doc: Dict[str, Any]) -> None:
    """校验只追加 replay_attempts 账本哈希链防删除、清空或篡改，并强绑定已升格复演证书尾项。"""
    attempts = case_doc.get("replay_attempts")
    cert = case_doc.get("replay_certificate")
    has_active_cert = isinstance(cert, dict) and cert.get("status") == "REPLAY_VERIFIED"
    if attempts is None:
        if has_active_cert:
            raise GateError("REPLAY_ATTEMPTS_TAMPERED", "审查单持有生效复演证书但 replay_attempts 缺失，疑似被删改")
        return
    if not isinstance(attempts, list):
        raise GateError("REPLAY_ATTEMPTS_TAMPERED", "replay_attempts 必须为列表")
    expected_prev = "GENESIS"
    for idx, entry in enumerate(attempts, 1):
        if not isinstance(entry, dict):
            raise GateError("REPLAY_ATTEMPTS_TAMPERED", f"replay_attempts 第 {idx} 条非对象")
        seq = entry.get("attempt_seq")
        if type(seq) is not int or seq != idx:
            raise GateError("REPLAY_ATTEMPTS_TAMPERED", f"replay_attempts 序号非法或断裂：期望整数 {idx}，实际 {seq!r}")
        entry_hash = entry.get("entry_hash")
        if not isinstance(entry_hash, str) or not entry_hash:
            raise GateError("REPLAY_ATTEMPTS_TAMPERED", f"replay_attempts 第 {idx} 条缺少有效 entry_hash")
        if entry.get("prev_hash") != expected_prev:
            raise GateError("REPLAY_ATTEMPTS_TAMPERED", f"replay_attempts 第 {idx} 条 prev_hash 断裂")
        body = {k: v for k, v in entry.items() if k != "entry_hash"}
        if canonical_json_sha256(body)[:24] != entry_hash:
            raise GateError("REPLAY_ATTEMPTS_TAMPERED", f"replay_attempts 第 {idx} 条哈希校验失败")
        expected_prev = entry_hash
    if has_active_cert:
        if not attempts:
            raise GateError("REPLAY_ATTEMPTS_TAMPERED", "审查单持有生效复演证书但 replay_attempts 为空，疑似被清空")
        tail = attempts[-1]
        cert_seq = cert.get("attempt_seq")
        cert_ehash = cert.get("attempt_entry_hash")
        if type(cert_seq) is not int or cert_seq != tail.get("attempt_seq"):
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                f"生效复演证书 attempt_seq({cert_seq!r}) 与 replay_attempts 尾项({tail.get('attempt_seq')!r}) 不匹配，疑似截断或篡改",
            )
        if not isinstance(cert_ehash, str) or not cert_ehash or cert_ehash != tail.get("entry_hash"):
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                "生效复演证书 attempt_entry_hash 与 replay_attempts 尾项 entry_hash 不匹配，疑似篡改",
            )
        if cert.get("packet_sha256") != tail.get("packet_sha256") or tail.get("outcome") != "consistent":
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                "生效复演证书与 replay_attempts 尾项包摘要或判决结果不一致",
            )
        if tail.get("mode") != "full_case":
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                f"生效复演证书对应的 replay_attempts 尾项模式必须为 full_case，实际为 {tail.get('mode')!r}",
            )
        if bool(cert.get("packet_fitting_suspected")) != bool(tail.get("packet_fitting_suspected")):
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                "生效复演证书 packet_fitting_suspected 与 replay_attempts 尾项封存标记不一致，疑似篡改降级保护",
            )
        if cert.get("artifacts_union_sha256") != tail.get("artifacts_union_sha256"):
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                "生效复演证书 artifacts_union_sha256 与 replay_attempts 尾项不一致",
            )
        cert_rsid = cert.get("replayer_session_id")
        if not isinstance(cert_rsid, str) or not cert_rsid.strip() or cert_rsid != tail.get("replayer_session_id"):
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                "生效复演证书 replayer_session_id 缺失或与 replay_attempts 尾项不一致",
            )
        tail_ledger = tail.get("ledger_check")
        if (
            not isinstance(tail_ledger, dict)
            or tail_ledger.get("ticket_verified") is not True
            or tail_ledger.get("reconcile_verified") is not True
        ):
            raise GateError(
                "REPLAY_ATTEMPTS_TAMPERED",
                "生效复演证书对应的 replay_attempts 尾项缺少已核验的票据与机械对账账本记录",
            )


def _verify_case_schema_version(case_doc: Dict[str, Any]) -> None:
    ver = case_doc.get("schema_version")
    if type(ver) is not int or ver != SCHEMA_VERSION:
        raise GateError(
            "UNSUPPORTED_SCHEMA_VERSION",
            f"审查单 schema_version={ver!r} 与当前状态机要求（v{SCHEMA_VERSION}）不匹配，拒绝静默解析",
        )


def _assert_target_not_locked_case(path: Path, *, action_label: str) -> None:
    if path.is_dir():
        raise GateError("INVALID_TARGET_PATH", f"{action_label} 目标路径是目录而非文件: {path}")
    if not path.exists():
        return
    try:
        existing = _read_json(path, label=f"{action_label} 既有目标")
    except GateError as exc:
        raise GateError(
            "IMMUTABLE_HISTORY_LOCKED",
            f"{action_label} 拒绝覆写无法解析为合法 JSON 的既有文件（防破坏或绕过历史回锁）: {path} ({exc.code})",
        ) from exc
    existing_state = str(existing.get("current_state") or "")
    if (
        bool(existing.get("immutable_conflict_history"))
        or bool(existing.get("replay_attempts"))
        or bool(existing.get("packet_fitting_suspected"))
        or existing_state in LOCKED_HISTORY_STATES
        or existing_state in VERIFIED_STATES
    ):
        raise GateError(
            "IMMUTABLE_HISTORY_LOCKED",
            f"{action_label} 禁止覆写或清空已记录冲突历史、复演轨迹或已锁定的审查单（state={existing_state}）: {path}",
        )


def _case_profile(case_doc: Dict[str, Any]) -> str:
    prof = str(case_doc.get("profile") or "").strip()
    if prof not in PROFILE_STAGES:
        raise GateError("INVALID_PROFILE", f"审查单包含未知 profile: {prof!r}（允许值: {', '.join(PROFILES)}）")
    return prof


def _resolve_case_project_root(
    case_doc: Dict[str, Any], override_root: str = "", case_path: Optional[Path] = None
) -> Path:
    override_s = str(override_root or "").strip()
    raw = str(override_s or case_doc.get("project_root") or "").strip()
    if not raw:
        raise GateError("PROJECT_ROOT_MISSING", "审查单缺少有效的 project_root")
    cand = Path(raw)
    if not override_s and not cand.is_absolute() and case_path is not None:
        case_dir = Path(os.path.abspath(str(case_path))).parent
        if raw not in (".", "./"):
            rel_from_case = Path(os.path.normpath(str(case_dir / cand)))
            if rel_from_case.is_dir():
                cand = rel_from_case
        elif not (Path.cwd() / cand).is_dir() and (case_dir / cand).is_dir():
            cand = case_dir / cand
    resolved = _reject_links(cand, label="课题根目录").resolve()
    if not resolved.is_dir():
        raise GateError("PROJECT_ROOT_MISSING", f"课题根目录不存在: {resolved}")
    return resolved


def _verify_effective_claim_integrity(case_doc: Dict[str, Any]) -> Tuple[bool, str]:
    root_claim = str(case_doc.get("root_claim") or "")
    root_sha = str(case_doc.get("root_claim_sha256") or "")
    if hashlib.sha256(root_claim.encode("utf-8")).hexdigest() != root_sha:
        return False, "root_claim_sha256_mismatch"
    if str(case_doc.get("original_claim") or "") != root_claim:
        return False, "original_claim_diverged_from_root_claim"
    chain = case_doc.get("effective_claim_chain")
    if not isinstance(chain, list) or not chain:
        return False, "effective_claim_chain_missing"
    recomputed_hash = canonical_json_sha256(chain)
    if recomputed_hash != case_doc.get("effective_claim_hash"):
        return False, "effective_claim_hash_mismatch"
    if str(chain[-1].get("claim") or "") != str(case_doc.get("effective_claim") or ""):
        return False, "effective_claim_head_mismatch"
    return True, "ok"


def _compute_stage_digest(
    *,
    profile: str,
    stage: str,
    effective_claim_hash: str,
    prev_stage_digest: str,
    payload: Dict[str, Any],
    witnesses: List[Dict[str, Any]],
    verdict: str,
    meta: Optional[Dict[str, Any]] = None,
    structured_issues: Optional[List[Dict[str, Any]]] = None,
    primary_issue_kind: Optional[str] = None,
) -> str:
    return canonical_json_sha256({
        "schema_version": SCHEMA_VERSION,
        "profile": profile,
        "stage": stage,
        "effective_claim_hash": effective_claim_hash,
        "prev_stage_digest": prev_stage_digest,
        "payload": payload,
        "witnesses": witnesses,
        "verdict": verdict,
        "meta": meta or {},
        "structured_issues": structured_issues or [],
        "primary_issue_kind": primary_issue_kind,
    })


def _collect_all_stage_artifact_hashes(case_doc: Dict[str, Any]) -> Dict[str, str]:
    """汇总全部已通过关口锚定文件与依赖的生效哈希集合（供第 N+1 关复演证书绑定）。"""
    out: Dict[str, str] = {}
    profile = _case_profile(case_doc)
    records = case_doc.get("stage_records") or {}
    for stage in PROFILE_STAGES[profile]:
        rec = records.get(stage)
        if not isinstance(rec, dict) or rec.get("verdict") != "pass" or rec.get("freshness_status") == "STALE_INVALIDATED":
            continue
        for w in rec.get("witnesses") or []:
            wtype = w.get("type")
            if wtype == "source_anchor" and w.get("file"):
                out[f"src:{w['file']}"] = str(w.get("artifact_sha256") or "")
            elif wtype == "probe_exec":
                if w.get("receipt_file"):
                    out[f"receipt:{w['receipt_file']}"] = str(w.get("artifact_sha256") or "")
                for tf in w.get("target_files") or []:
                    if tf.get("file"):
                        out[f"probe_target:{tf['file']}"] = str(tf.get("raw_sha256") or "")
                dom = w.get("domain_spec")
                if isinstance(dom, dict) and dom.get("file"):
                    out[f"domain_spec:{dom['file']}"] = str(dom.get("artifact_sha256") or "")
            elif wtype == "lean_theorem":
                if w.get("module") and w.get("lean_source_sha256"):
                    out[f"lean:{w['module']}"] = str(w["lean_source_sha256"])
                for dep in w.get("lean_local_imports") or []:
                    if isinstance(dep, dict) and dep.get("module") and dep.get("lean_source_sha256"):
                        out[f"lean_dep:{dep['module']}"] = str(dep["lean_source_sha256"])
                for af in w.get("artifact_files") or []:
                    if af.get("file"):
                        out[f"lean_art:{af['file']}"] = str(af.get("artifact_sha256") or "")
    return dict(sorted(out.items()))


def _invalidate_from_stage(
    case_doc: Dict[str, Any],
    stages: Tuple[str, ...],
    start_idx: int,
    reason_code: str,
    details: Dict[str, Any],
) -> None:
    """精准失活第 start_idx 关及全部下游关口（含第 N+1 关复演证书与单关复演证书），完整保留 0..start_idx-1 有效前缀。"""
    records = case_doc.get("stage_records") or {}
    stage_certs = case_doc.get("stage_replay_certificates")
    for idx in range(start_idx, len(stages)):
        st = stages[idx]
        rec = records.get(st)
        if isinstance(rec, dict):
            rec["freshness_status"] = "STALE_INVALIDATED"
            rec["stale_reason"] = reason_code
            rec["stale_details"] = details
            rec["invalidated_at"] = _now_utc_iso()
        if isinstance(stage_certs, dict) and isinstance(stage_certs.get(st), dict):
            stage_certs[st]["status"] = "STALE_INVALIDATED"
            stage_certs[st]["stale_reason"] = reason_code
    cert = case_doc.get("replay_certificate")
    if isinstance(cert, dict):
        cert["status"] = "STALE_INVALIDATED"
        cert["stale_reason"] = reason_code
        cert["invalidated_at"] = _now_utc_iso()
    case_doc["verification_level"] = "STRUCTURE_ONLY"
    case_doc["t_assertion_level"] = "NO_T_ASSERTION"
    case_doc["current_state"] = "STALE_INVALIDATED"
    _set_claim_statuses(case_doc, "STALE_INVALIDATED")
    case_doc["next_stage"] = stages[start_idx]
    case_doc["updated_at"] = _now_utc_iso()


def _try_persist_invalidated_case(case_path: Optional[Path], case_doc: Dict[str, Any]) -> None:
    if case_path is None:
        return
    try:
        _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
    except OSError as exc:
        if not (isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM, getattr(errno, "EROFS", 30))):
            raise


def reconcile_case_freshness(
    case_doc: Dict[str, Any],
    project_root: Path,
    *,
    case_path: Optional[Path] = None,
    persist_on_invalidation: bool = False,
    stop_before_stage: Optional[str] = None,
    lean_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """现场重算前提哈希、各关双哈希与第 N+1 关复演证书绑定；检测到漂移即执行精准失活（绝不解除已锁定冲突吸收态）。"""
    profile = _case_profile(case_doc)
    stages = PROFILE_STAGES[profile]
    cur_state = str(case_doc.get("current_state") or "")
    is_locked_history = cur_state in LOCKED_HISTORY_STATES

    claim_ok, claim_reason = _verify_effective_claim_integrity(case_doc)
    if not claim_ok:
        if not is_locked_history:
            _invalidate_from_stage(case_doc, stages, 0, "PREMISE_DRIFT_INVALIDATED", {"reason": claim_reason})
            if persist_on_invalidation:
                _try_persist_invalidated_case(case_path, case_doc)
        return {
            "fresh": False,
            "error_code": "PREMISE_DRIFT_INVALIDATED",
            "invalidated_from_stage": stages[0],
            "reason": claim_reason,
            "drifts": [{"type": "premise", "reason": claim_reason}],
        }

    # 已锁入 HALT_ROOT_CONFLICT / HALT_CLOSURE_CONFLICT / HALT_VV_CONFLICT / REBASED / DOWNGRADED_NEW_CLAIM 的历史冲突案卷，
    # 磁盘源码变更绝不解除吸收态锁定或重设 next_stage
    if is_locked_history:
        return {"fresh": True, "error_code": None, "invalidated_from_stage": None, "reason": "locked_history_preserved", "drifts": []}

    stop_idx = stages.index(stop_before_stage) if (stop_before_stage in stages) else len(stages)
    records = case_doc.get("stage_records") or {}
    for idx, st in enumerate(stages):
        if idx >= stop_idx:
            break
        rec = records.get(st)
        if not isinstance(rec, dict):
            continue
        if rec.get("freshness_status") == "STALE_INVALIDATED":
            return {
                "fresh": False,
                "error_code": str(rec.get("stale_reason") or "STALE_WITNESS_HASH"),
                "invalidated_from_stage": st,
                "reason": "stage_already_stale_invalidated",
                "drifts": [{"type": "stage", "stage": st, "reason": "already_stale_invalidated"}],
            }
        drifts = recompute_witness_drift(rec.get("witnesses") or [], project_root, lean_dir=lean_dir)
        if drifts:
            _invalidate_from_stage(case_doc, stages, idx, "STALE_WITNESS_HASH", {"stage": st, "drifts": drifts})
            if persist_on_invalidation:
                _try_persist_invalidated_case(case_path, case_doc)
            return {
                "fresh": False,
                "error_code": "STALE_WITNESS_HASH",
                "invalidated_from_stage": st,
                "reason": "witness_artifact_drift",
                "drifts": drifts,
            }

    if stop_before_stage is not None:
        return {"fresh": True, "error_code": None, "invalidated_from_stage": None, "reason": "ok", "drifts": []}

    # 第 N+1 关：检查已签发复演证书是否因 artifact 并集、有效命题、末关摘要或状态机/驱动代码变化而失活
    cert = case_doc.get("replay_certificate")
    if isinstance(cert, dict) and cert.get("status") == "REPLAY_VERIFIED":
        cur_code_shas = compute_gate_code_sha256()
        cur_artifacts_hash = canonical_json_sha256(_collect_all_stage_artifact_hashes(case_doc))
        cert_drifts: List[str] = []
        if cert.get("effective_claim_hash") != case_doc.get("effective_claim_hash"):
            cert_drifts.append("effective_claim_hash_mismatch")
        if cert.get("artifacts_union_sha256") != cur_artifacts_hash:
            cert_drifts.append("artifacts_union_sha256_mismatch")
        if cert.get("gate_sha256") != cur_code_shas["gate_sha256"]:
            cert_drifts.append("gate_sha256_mismatch")
        if cert.get("lean_driver_sha256") != cur_code_shas["lean_driver_sha256"]:
            cert_drifts.append("lean_driver_sha256_mismatch")
        cur_last_digest = str((records.get(stages[-1]) or {}).get("stage_digest") or "")
        cert_head_digest = cert.get("case_head_digest")
        if not isinstance(cert_head_digest, str) or not cert_head_digest or cert_head_digest != cur_last_digest:
            cert_drifts.append("case_head_digest_mismatch")
        if cert_drifts:
            cert["status"] = "STALE_INVALIDATED"
            cert["stale_reason"] = "REPLAY_CERT_STALE"
            cert["stale_details"] = cert_drifts
            cert["invalidated_at"] = _now_utc_iso()
            case_doc["verification_level"] = "STRUCTURE_ONLY"
            case_doc["t_assertion_level"] = "NO_T_ASSERTION"
            # 仅第 N+1 关证书失活而前 N 关均 CURRENT+pass 时，精准回落 STRUCTURE_PASSED 以便重导包复演
            all_n_pass = all(
                isinstance(records.get(s), dict)
                and records[s].get("verdict") == "pass"
                and records[s].get("freshness_status") != "STALE_INVALIDATED"
                for s in stages
            )
            case_doc["current_state"] = "STRUCTURE_PASSED" if all_n_pass else "STALE_INVALIDATED"
            _set_claim_statuses(case_doc, "STRUCTURE_ONLY_UNVERIFIED" if all_n_pass else "STALE_INVALIDATED")
            case_doc["updated_at"] = _now_utc_iso()
            if persist_on_invalidation:
                _try_persist_invalidated_case(case_path, case_doc)
            return {
                "fresh": False,
                "error_code": "STALE_WITNESS_HASH",
                "invalidated_from_stage": "REPLAY_CERTIFICATE",
                "reason": ",".join(cert_drifts),
                "drifts": [{"type": "replay_certificate", "reason": r} for r in cert_drifts],
            }

    return {"fresh": True, "error_code": None, "invalidated_from_stage": None, "reason": "ok", "drifts": []}


def _reconstruct_expected_next_stage(case_doc: Dict[str, Any]) -> Tuple[Optional[str], str]:
    """不盲信磁盘字段，从 stage_records 逐关现场重算 stage_digest 重建合法前驱链并返回 (expected_next, prev_digest)。"""
    profile = _case_profile(case_doc)
    stages = PROFILE_STAGES[profile]
    hold_stage = PROFILE_HOLD_STAGE[profile]
    records = case_doc.get("stage_records") or {}
    eff_claim_hash = str(case_doc.get("effective_claim_hash") or "")
    prev_digest = "GENESIS"
    for idx, st in enumerate(stages):
        rec = records.get(st)
        if not isinstance(rec, dict):
            for later in stages[idx + 1 :]:
                later_rec = records.get(later)
                if isinstance(later_rec, dict) and later_rec.get("freshness_status") != "STALE_INVALIDATED":
                    raise GateError("BROKEN_STAGE_CHAIN", f"前驱关口 {st} 缺失但下游关口 {later} 已有记录，拒绝跳步状态")
            return st, prev_digest
        if rec.get("freshness_status") == "STALE_INVALIDATED":
            return st, prev_digest
        verdict = str(rec.get("verdict") or "")
        if verdict not in ("pass", "conflict"):
            raise GateError("BROKEN_STAGE_CHAIN", f"关口 {st} 含非法判定值: {verdict!r}")
        if rec.get("prev_stage_digest") != prev_digest:
            raise GateError("BROKEN_STAGE_CHAIN", f"关口 {st} 前驱摘要断裂，疑似篡改或跳步写入")
        recorded_digest = str(rec.get("stage_digest") or "")
        if not recorded_digest:
            raise GateError("BROKEN_STAGE_CHAIN", f"关口 {st} 缺少 stage_digest")
        recomputed = _compute_stage_digest(
            profile=profile,
            stage=st,
            effective_claim_hash=eff_claim_hash,
            prev_stage_digest=prev_digest,
            payload=rec.get("payload") if isinstance(rec.get("payload"), dict) else {},
            witnesses=rec.get("witnesses") if isinstance(rec.get("witnesses"), list) else [],
            verdict=verdict,
            meta=rec.get("meta") if isinstance(rec.get("meta"), dict) else {},
            structured_issues=rec.get("structured_issues") if isinstance(rec.get("structured_issues"), list) else [],
            primary_issue_kind=rec.get("primary_issue_kind"),
        )
        if recorded_digest != recomputed:
            raise GateError("BROKEN_STAGE_CHAIN", f"关口 {st} 内容摘要校验失败（疑似磁盘篡改 payload/witnesses/meta）")
        if verdict == "conflict":
            if st == hold_stage and case_doc.get("current_state") == PROFILE_HOLD_STATE[profile]:
                return st, prev_digest
            return None, recorded_digest
        prev_digest = recorded_digest
    return None, prev_digest


def cmd_check_lean(args: argparse.Namespace) -> int:
    lean_dir = Path(args.lean_dir) if args.lean_dir else None
    profile = str(getattr(args, "profile", "cae") or "cae").strip()
    result = audit_lean_suite(
        lean_dir,
        run_lean=bool(args.run_lean),
        lean_cmd=args.lean_cmd or "",
        wsl_lean=bool(args.wsl_lean),
        profile=profile,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


def cmd_init(args: argparse.Namespace) -> int:
    case_path = _reject_links(Path(args.case), label="审查单路径")
    with case_file_lock(case_path):
        if case_path.exists():
            if not args.force:
                raise GateError("CASE_EXISTS", f"审查单已存在（如需覆盖请显式传 --force）: {case_path}")
            _assert_target_not_locked_case(case_path, action_label="init --force")
        project_root = _reject_links(Path(args.project_root), label="课题根目录").resolve()
        if not project_root.is_dir():
            raise GateError("PROJECT_ROOT_MISSING", f"课题根目录不存在: {project_root}")
        subject = str(args.subject or "").strip()
        if not subject:
            raise GateError("INVALID_ARG", "--subject 不能为空")
        profile = str(getattr(args, "profile", "cae") or "cae").strip()
        if profile not in PROFILE_STAGES:
            raise GateError("INVALID_PROFILE", f"--profile 须属于 {list(PROFILES)}，收到: {profile!r}")
        stages = PROFILE_STAGES[profile]
        root_claim = str(args.claim or subject).strip()
        now = _now_utc_iso()
        root_claim_sha = hashlib.sha256(root_claim.encode("utf-8")).hexdigest()
        claim_chain = [{"seq": 0, "kind": "root", "claim": root_claim, "claim_sha256": root_claim_sha, "recorded_at": now}]
        eff_claim_hash = canonical_json_sha256(claim_chain)
        code_shas = compute_gate_code_sha256()

        lean_audit = audit_lean_suite(Path(args.lean_dir) if args.lean_dir else None, run_lean=False, profile=profile)
        case_doc: Dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "profile": profile,
            "created_at": now,
            "updated_at": now,
            "project_root": str(project_root),
            "initiator_caller": _detect_neutral_caller(getattr(args, "caller", "") or ""),
            "init_baseline": _capture_git_baseline(project_root),
            "gate_sha256": code_shas["gate_sha256"],
            "lean_driver_sha256": code_shas["lean_driver_sha256"],
            "subject": subject,
            "root_claim": root_claim,
            "root_claim_sha256": root_claim_sha,
            "original_claim": root_claim,
            "effective_claim": root_claim,
            "effective_claim_chain": claim_chain,
            "effective_claim_hash": eff_claim_hash,
            "original_claim_status": "PENDING",
            "effective_claim_status": "PENDING",
            "verification_level": "STRUCTURE_ONLY",
            "t_assertion_level": "NO_T_ASSERTION",
            "current_state": "INIT",
            "next_stage": stages[0],
            "root_conflict_stage": None,
            "first_conflict_stage": None,
            "lean_ast_gate_at_init": {
                "ast_gate_ok": lean_audit["ast_gate_ok"],
                "checked_files": lean_audit["checked_files"],
                "violation_count": lean_audit["violation_count"],
            },
            "stage_records": {},
            "replay_certificate": None,
            "replay_attempts": [],
            "immutable_conflict_history": [],
            "resolutions": [],
            "pending_child_tx": None,
            "evolution_feedback": [],
        }
        _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "profile": profile,
        "case_file": str(case_path),
        "current_state": "INIT",
        "verification_level": "STRUCTURE_ONLY",
        "t_assertion_level": "NO_T_ASSERTION",
        "next_stage": stages[0],
        "root_claim_sha256": root_claim_sha,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_advance(args: argparse.Namespace) -> int:
    case_path = _reject_links(Path(args.case), label="审查单路径")
    with case_file_lock(case_path):
        case_doc = _read_json(case_path, label="审查单")
        _verify_case_schema_version(case_doc)
        _verify_conflict_history_chain(case_doc)
        _verify_replay_attempts_chain(case_doc)
        profile = _case_profile(case_doc)
        stages = PROFILE_STAGES[profile]
        root_halt_stages = PROFILE_ROOT_HALT_STAGES[profile]
        hold_stage = PROFILE_HOLD_STAGE[profile]
        hold_state = PROFILE_HOLD_STATE[profile]

        stage = str(args.stage or "").strip()
        if stage not in ALL_STAGES:
            raise GateError("UNKNOWN_STAGE", f"未知状态关口: {stage}（允许值: {', '.join(stages)}）")
        if stage not in stages:
            raise GateError(
                "STAGE_PROFILE_MISMATCH",
                f"当前审查单 profile={profile} 仅允许关口 {', '.join(stages)}，拒绝跨档提交 {stage}",
            )

        cur_state = str(case_doc.get("current_state") or "")
        if cur_state == "HALT_ROOT_CONFLICT":
            raise GateError(
                "ROOT_CONFLICT_LOCKED",
                f"状态机已于根层 {case_doc.get('root_conflict_stage')} 锁入吸收态 HALT_ROOT_CONFLICT，"
                f"硬拒绝推进至 {stage}；仅允许通过 resolve 执行 rebase_ontology 或 downgrade_claim",
            )
        is_structure_passed_final_refresh = (cur_state == "STRUCTURE_PASSED" and stage == stages[-1])
        if cur_state in TERMINAL_ADVANCE_BLOCK_STATES and not is_structure_passed_final_refresh:
            raise GateError("CASE_TERMINATED", f"当前审查单已处于终态 {cur_state}，不能继续 advance")

        project_root = _resolve_case_project_root(case_doc, getattr(args, "project_root", ""), case_path=case_path)
        lean_dir_opt = Path(args.lean_dir) if args.lean_dir else None
        # 现场双哈希重算与精准级联失活：仅核验严格前驱 0..stage-1，允许重提交当前已失活关口以恢复推进
        fresh_rep = reconcile_case_freshness(
            case_doc,
            project_root,
            case_path=case_path,
            persist_on_invalidation=True,
            stop_before_stage=stage,
            lean_dir=lean_dir_opt,
        )
        if not fresh_rep["fresh"]:
            raise GateError(
                str(fresh_rep["error_code"]),
                f"检测到上游前提或锚定见证漂移，已精准失活自 {fresh_rep['invalidated_from_stage']} 起的关口（原因: {fresh_rep['reason']}）",
                {"invalidated_from_stage": fresh_rep["invalidated_from_stage"], "drifts": fresh_rep["drifts"]},
            )

        # 不盲信磁盘 next_stage，从前驱记录严格重建合法下一关（STRUCTURE_PASSED 仅允许重提交末关升级实证探针）
        if is_structure_passed_final_refresh:
            _reconstruct_expected_next_stage(case_doc)
            trimmed_records = {k: v for k, v in (case_doc.get("stage_records") or {}).items() if k != stages[-1]}
            reconstructed_next, prev_digest = _reconstruct_expected_next_stage({**case_doc, "stage_records": trimmed_records})
            if case_doc.get("next_stage") is not None or reconstructed_next != stages[-1]:
                raise GateError(
                    "BROKEN_STAGE_CHAIN",
                    f"STRUCTURE_PASSED 审查单前驱链异常（next_stage={case_doc.get('next_stage')!r}, reconstructed={reconstructed_next!r}）",
                )
        else:
            reconstructed_next, prev_digest = _reconstruct_expected_next_stage(case_doc)
            disk_next = case_doc.get("next_stage")
            if reconstructed_next is None:
                raise GateError("CASE_TERMINATED", f"前驱链已终结（当前态 {cur_state}），无法继续 advance")
            if disk_next != reconstructed_next:
                raise GateError(
                    "BROKEN_STAGE_CHAIN",
                    f"审查单磁盘 next_stage={disk_next!r} 与前驱记录重建结果 {reconstructed_next!r} 冲突，拒绝跳步推进",
                )
            if stage != reconstructed_next:
                raise GateError(
                    "OUT_OF_ORDER_STAGE",
                    f"禁止跳步或逆序审查：当前唯一允许推进的关口为 {reconstructed_next}，拒绝 {stage}",
                )

        payload = _read_json(Path(args.payload), label="关口见证文件")
        lean_audit = audit_lean_suite(
            lean_dir_opt,
            run_lean=bool(args.run_lean),
            lean_cmd=args.lean_cmd or "",
            wsl_lean=bool(args.wsl_lean),
            profile=profile,
        )
        if args.run_lean and not lean_audit["ok"]:
            raise GateError(
                "LEAN_GATE_FAILED",
                f"已显式启用 --run-lean，但 Lean 反空真或内核编译门禁未通过（status={lean_audit['lean_compiler']['status']}, violations={lean_audit['violation_count']}）",
                {"lean_compiler": lean_audit["lean_compiler"], "violations": lean_audit["violations"]},
            )
        stage_witnesses = _verify_witness_list(
            payload.get("witnesses"),
            project_root,
            lean_audit,
            allow_probe_exec=bool(args.allow_probe_exec),
            context_label="witnesses",
        )
        zones = _validate_non_formalized_zones(payload, profile=profile)
        verdict, structured_issues, item_witnesses, eval_meta = _STAGE_EVALUATORS[stage](
            payload,
            project_root,
            lean_audit,
            allow_probe_exec=bool(args.allow_probe_exec),
        )
        if stage == "S2_SYMMETRY_JUMP":
            s1_rec = (case_doc.get("stage_records") or {}).get("S1_ROOT_MEASURE") or {}
            s1_mode = str((s1_rec.get("meta") or {}).get("ontology_mode") or "continuum_thermo")
            s2_mode = str(eval_meta.get("ontology_mode") or "continuum_thermo")
            if s2_mode != s1_mode:
                raise GateError(
                    "ONTOLOGY_MODE_MISMATCH",
                    f"禁止跨关口切换本体模态：S1 为 {s1_mode!r} 而 S2 为 {s2_mode!r}",
                )
        all_witnesses: List[Dict[str, Any]] = []
        seen_probe_keys: set[str] = set()
        for w in (*stage_witnesses, *item_witnesses):
            if isinstance(w, dict) and w.get("type") == "probe_exec":
                probe_id_key = canonical_json_sha256({
                    "command": w.get("command"),
                    "cwd": w.get("cwd"),
                    "execute": w.get("execute"),
                    "probe_role": w.get("probe_role"),
                    "expected_exit_code": w.get("expected_exit_code"),
                    "expected_output_substring": w.get("expected_output_substring"),
                    "receipt_file": w.get("receipt_file"),
                    "target_files": w.get("target_files"),
                    "domain_spec": w.get("domain_spec"),
                    "exhaustive_domain_size": w.get("exhaustive_domain_size"),
                })
                if probe_id_key in seen_probe_keys:
                    continue
                seen_probe_keys.add(probe_id_key)
            all_witnesses.append(w)
        true_verified_count = sum(1 for w in all_witnesses if w.get("verified") is True)
        issues_text = [it["message"] for it in structured_issues]
        primary_kind = (
            max((it["kind"] for it in structured_issues), key=lambda k: ISSUE_KIND_PRIORITY.get(k, 0))
            if structured_issues
            else None
        )
        stage_digest = _compute_stage_digest(
            profile=profile,
            stage=stage,
            effective_claim_hash=str(case_doc.get("effective_claim_hash") or ""),
            prev_stage_digest=prev_digest,
            payload=payload,
            witnesses=all_witnesses,
            verdict=verdict,
            meta=eval_meta,
            structured_issues=structured_issues,
            primary_issue_kind=primary_kind,
        )

        record = {
            "stage": stage,
            "evaluated_at": _now_utc_iso(),
            "verdict": verdict,
            "freshness_status": "CURRENT",
            "prev_stage_digest": prev_digest,
            "stage_digest": stage_digest,
            "primary_issue_kind": primary_kind,
            "issues": issues_text,
            "structured_issues": structured_issues,
            "payload": payload,
            "witnesses": all_witnesses,
            "non_formalized_zones": zones,
            "meta": eval_meta,
            "notes": str(payload.get("notes") or "").strip(),
        }
        case_doc["stage_records"][stage] = record
        case_doc["updated_at"] = _now_utc_iso()
        # 推进任何关口均清除未消费旧失活下游、单关复演证书与整单复演证书
        stage_idx = stages.index(stage)
        stage_certs = case_doc.get("stage_replay_certificates")
        if isinstance(stage_certs, dict):
            for later_st in stages[stage_idx:]:
                stage_certs.pop(later_st, None)
        for later_st in stages[stage_idx + 1 :]:
            case_doc["stage_records"].pop(later_st, None)
        case_doc["replay_certificate"] = None

        if verdict == "conflict":
            _append_conflict_history(case_doc, stage, structured_issues)
            if not case_doc.get("first_conflict_stage"):
                case_doc["first_conflict_stage"] = stage
            case_doc["verification_level"] = "STRUCTURE_ONLY"
            case_doc["t_assertion_level"] = "NO_T_ASSERTION"
            if stage in root_halt_stages:
                case_doc["current_state"] = "HALT_ROOT_CONFLICT"
                case_doc["root_conflict_stage"] = stage
                case_doc["next_stage"] = None
                _set_claim_statuses(case_doc, "ILL_FORMED_ROOT" if primary_kind == "ILL_FORMED" else "UNSAT_ROOT_CONFLICT")
            elif stage == hold_stage:
                if primary_kind in ("ILL_FORMED", "UNSAT"):
                    case_doc["current_state"] = "HALT_CLOSURE_CONFLICT"
                    case_doc["next_stage"] = None
                    _set_claim_statuses(case_doc, "UNSAT_CLOSURE_CONFLICT")
                else:
                    case_doc["current_state"] = hold_state
                    case_doc["next_stage"] = hold_stage
                    _set_claim_statuses(case_doc, "UNDETERMINED_OR_OVERREACH_HOLD")
            else:
                case_doc["current_state"] = "HALT_VV_CONFLICT"
                case_doc["next_stage"] = None
                _set_claim_statuses(case_doc, "VV_FAILED")
        else:
            if stage_idx + 1 < len(stages):
                case_doc["current_state"] = f"PASSED_{stage}"
                case_doc["next_stage"] = stages[stage_idx + 1]
                _set_claim_statuses(case_doc, "PENDING")
            else:
                # 双正交轴：末关 advance 未经净室 packet_replay 封顶在 STRUCTURE_PASSED
                case_doc["verification_level"] = "STRUCTURE_ONLY"
                case_doc["t_assertion_level"] = "NO_T_ASSERTION"
                case_doc["current_state"] = "STRUCTURE_PASSED"
                _set_claim_statuses(case_doc, "STRUCTURE_ONLY_UNVERIFIED")
                case_doc["next_stage"] = None

        _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")

    out = {
        "ok": verdict == "pass",
        "schema_version": SCHEMA_VERSION,
        "profile": profile,
        "stage": stage,
        "verdict": verdict,
        "primary_issue_kind": primary_kind,
        "current_state": case_doc["current_state"],
        "verification_level": case_doc["verification_level"],
        "t_assertion_level": case_doc["t_assertion_level"],
        "original_claim_status": case_doc["original_claim_status"],
        "effective_claim_status": case_doc.get("effective_claim_status", case_doc["original_claim_status"]),
        "next_stage": case_doc["next_stage"],
        "first_conflict_stage": case_doc.get("first_conflict_stage"),
        "stage_digest": stage_digest,
        "issues": issues_text,
        "structured_issues": structured_issues,
        "verified_witness_count": true_verified_count,
        "total_witness_count": len(all_witnesses),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if verdict == "pass" else 2


def _build_child_case_doc(
    parent_doc: Dict[str, Any],
    parent_path: Path,
    *,
    action: str,
    new_claim_text: str,
    lean_dir: Optional[Path],
) -> Dict[str, Any]:
    profile = _case_profile(parent_doc)
    stages = PROFILE_STAGES[profile]
    now = _now_utc_iso()
    lean_audit = audit_lean_suite(lean_dir, run_lean=False, profile=profile)
    code_shas = compute_gate_code_sha256()

    parent_chain = list(parent_doc.get("effective_claim_chain") or [])
    new_sha = hashlib.sha256(new_claim_text.encode("utf-8")).hexdigest()
    parent_failure_status = _recover_current_halt_failure_status(parent_doc)
    root_origin_status = _resolve_root_failure_origin(parent_doc)
    parent_resolved = str(parent_path.resolve())
    child_chain = parent_chain + [{
        "seq": len(parent_chain),
        "kind": action,
        "claim": new_claim_text,
        "claim_sha256": new_sha,
        "recorded_at": now,
        "parent_case": parent_resolved,
        "parent_failure_status": parent_failure_status,
    }]
    eff_hash = canonical_json_sha256(child_chain)
    tag = "rebased" if action == "rebase_ontology" else "downgraded"
    return {
        "schema_version": SCHEMA_VERSION,
        "profile": profile,
        "created_at": now,
        "updated_at": now,
        "project_root": parent_doc["project_root"],
        "init_baseline": parent_doc.get("init_baseline") or {},
        "gate_sha256": code_shas["gate_sha256"],
        "lean_driver_sha256": code_shas["lean_driver_sha256"],
        "subject": f"{parent_doc['subject']} [{tag}: {new_claim_text}]",
        "root_claim": parent_doc["root_claim"],
        "root_claim_sha256": parent_doc["root_claim_sha256"],
        "original_claim": parent_doc["root_claim"],
        "effective_claim": new_claim_text,
        "effective_claim_chain": child_chain,
        "effective_claim_hash": eff_hash,
        "original_claim_status": (
            _ROOT_NOT_CONFLICTED_ORIGIN
            if root_origin_status == _ROOT_NOT_CONFLICTED_ORIGIN
            else _ORIGINAL_CONFLICT_LOCKED_STATUS
        ),
        "effective_claim_status": "PENDING",
        "derived_from_conflict": True,
        "lineage_event_kind": action,
        "parent_conflict_failure_status": parent_failure_status,
        "root_conflict_origin_status": root_origin_status,
        "verification_level": "STRUCTURE_ONLY",
        "t_assertion_level": "NO_T_ASSERTION",
        "parent_case": parent_resolved,
        "rebased_from_case": parent_resolved if action == "rebase_ontology" else None,
        "downgraded_from_case": parent_resolved if action == "downgrade_claim" else None,
        "current_state": "INIT",
        "next_stage": stages[0],
        "root_conflict_stage": None,
        "first_conflict_stage": None,
        "lean_ast_gate_at_init": {
            "ast_gate_ok": lean_audit["ast_gate_ok"],
            "checked_files": lean_audit["checked_files"],
            "violation_count": lean_audit["violation_count"],
        },
        "stage_records": {},
        "replay_certificate": None,
        "replay_attempts": [],
        "immutable_conflict_history": list(parent_doc.get("immutable_conflict_history", [])),
        "conflict_history_count": len(parent_doc.get("immutable_conflict_history", [])),
        "resolutions": [],
        "pending_child_tx": None,
        "evolution_feedback": [],
    }


def _resume_pending_child_tx_if_matching(
    case_doc: Dict[str, Any],
    case_path: Path,
    *,
    action: str,
    target_path_raw: str,
    requested_new_claim: str,
    force: bool,
) -> Optional[Dict[str, Any]]:
    """重构或降格双写中断后的完整幂等续交：支持前半段中断与后半段（子单已写但母单未清 tx）续交，并核对请求命题一致。"""
    tx = case_doc.get("pending_child_tx")
    if not isinstance(tx, dict) or tx.get("action") != action or not target_path_raw:
        return None
    child_path = _reject_links(Path(target_path_raw), label="子审查单")
    if str(child_path.resolve()) != str(tx.get("target_path") or ""):
        return None
    tx_child_doc = tx.get("child_doc")
    if not isinstance(tx_child_doc, dict):
        return None
    expected_claim = str(tx_child_doc.get("effective_claim") or "")
    if requested_new_claim and _normalize_claim_text(requested_new_claim) != _normalize_claim_text(expected_claim):
        raise GateError(
            "PENDING_TX_CLAIM_MISMATCH",
            f"存在未完成事务 pending_child_tx，但本次请求命题 {requested_new_claim!r} 与事务记录 {expected_claim!r} 不一致，拒绝错写子单",
        )

    tx_child_sha = canonical_json_sha256(tx_child_doc)
    already_materialized = False
    if child_path.exists():
        try:
            existing_doc = _read_json(child_path, label="已落盘子审查单")
            if canonical_json_sha256(existing_doc) == tx_child_sha:
                already_materialized = True
        except GateError:
            already_materialized = False
        if not already_materialized:
            if not force:
                raise GateError("REBASED_CASE_EXISTS", f"子审查单路径已存在且内容与未完成事务不一致（如需覆盖请显式传 --force）: {child_path}")
            _assert_target_not_locked_case(child_path, action_label=f"{action} 幂等续交")

    if not already_materialized:
        _atomic_write_text(child_path, json.dumps(tx_child_doc, ensure_ascii=False, indent=2) + "\n")
    case_doc["pending_child_tx"] = None
    case_doc["updated_at"] = _now_utc_iso()
    _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
    return {
        "ok": True,
        "action": action,
        "resumed_transaction": True,
        "child_already_materialized": already_materialized,
        "tx_id": tx.get("tx_id"),
        "current_state": case_doc["current_state"],
        "original_claim_status": case_doc["original_claim_status"],
        "effective_claim_status": case_doc.get("effective_claim_status", case_doc["original_claim_status"]),
        "rebased_case_file": str(child_path) if action == "rebase_ontology" else None,
        "downgraded_case_file": str(child_path) if action == "downgrade_claim" else None,
    }


@contextmanager
def _ordered_case_locks(*paths: Path):
    """按规范化绝对路径全局排序获取多份审查单内核锁，彻底杜绝母子单并发互锁死锁。"""
    unique_by_key: Dict[Tuple[str, str], Path] = {}
    for p in paths:
        res_str = str(p.resolve())
        key = (res_str.casefold(), res_str)
        if key not in unique_by_key:
            unique_by_key[key] = p
    ordered = [unique_by_key[k] for k in sorted(unique_by_key.keys())]
    with ExitStack() as stack:
        for lp in ordered:
            stack.enter_context(case_file_lock(lp))
        yield


def _commit_conflict_resolution_with_child(
    case_doc: Dict[str, Any],
    case_path: Path,
    *,
    action: str,
    new_claim_text: str,
    child_path: Optional[Path],
    force: bool,
    lean_dir: Optional[Path],
    target_state: str,
    status_suffix: str,
    entry_fields: Dict[str, Any],
) -> Optional[str]:
    """统一执行 rebase_ontology / downgrade_claim 的子单预校验、永久状态锁定与 pending_child_tx 原子双写事务。"""
    child_doc: Optional[Dict[str, Any]] = None
    if child_path is not None:
        if child_path.exists():
            if not force:
                label = "新建重构审查单" if action == "rebase_ontology" else "新建降格审查单"
                raise GateError("REBASED_CASE_EXISTS", f"{label}路径已存在（如需覆盖请显式传 --force）: {child_path}")
            flag = "--emit-rebased-case" if action == "rebase_ontology" else "--emit-downgraded-case"
            _assert_target_not_locked_case(child_path, action_label=f"{action} {flag}")
        child_doc = _build_child_case_doc(
            case_doc,
            case_path,
            action=action,
            new_claim_text=new_claim_text,
            lean_dir=lean_dir,
        )

    prior_status = _recover_current_halt_failure_status(case_doc)
    if prior_status.startswith("ILL_FORMED"):
        perm_status = f"ILL_FORMED_PERMANENT_{status_suffix}"
    elif prior_status == "VV_FAILED":
        perm_status = f"VV_FAILED_PERMANENT_{status_suffix}"
    elif prior_status == "OVERREACH_CLOSURE_HOLD":
        perm_status = f"OVERREACH_PERMANENT_{status_suffix}"
    elif prior_status == "UNDETERMINED_CLOSURE_HOLD":
        perm_status = f"UNDETERMINED_PERMANENT_{status_suffix}"
    else:
        perm_status = f"UNSAT_PERMANENT_{status_suffix}"

    tx_id = uuid.uuid4().hex if child_path is not None else None
    entry = {
        "resolved_at": _now_utc_iso(),
        "action": action,
        **entry_fields,
        "tx_id": tx_id,
    }
    case_doc["resolutions"].append(entry)
    case_doc["current_state"] = target_state
    case_doc["next_stage"] = None
    _set_claim_statuses(case_doc, perm_status)
    case_doc["updated_at"] = _now_utc_iso()
    if child_path is not None and child_doc is not None:
        case_doc["pending_child_tx"] = {
            "tx_id": tx_id,
            "action": action,
            "target_path": str(child_path.resolve()),
            "child_doc": child_doc,
        }
    _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")

    child_path_str: Optional[str] = None
    if child_path is not None and child_doc is not None:
        _atomic_write_text(child_path, json.dumps(child_doc, ensure_ascii=False, indent=2) + "\n")
        child_path_str = str(child_path)
        case_doc["pending_child_tx"] = None
        _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
    return child_path_str


def cmd_resolve(args: argparse.Namespace) -> int:
    case_path = _reject_links(Path(args.case), label="审查单路径")
    action = str(args.action or "").strip()
    target_child_path: Optional[Path] = None
    if action in {"rebase_ontology", "downgrade_claim"}:
        raw_child = (
            str(args.emit_rebased_case or "").strip()
            if action == "rebase_ontology"
            else str(getattr(args, "emit_downgraded_case", "") or "").strip()
        )
        if raw_child:
            child_label = "新建重构审查单" if action == "rebase_ontology" else "新建降格审查单"
            child_flag = "--emit-rebased-case" if action == "rebase_ontology" else "--emit-downgraded-case"
            target_child_path = _reject_links(Path(raw_child), label=child_label)
            if target_child_path.resolve() == case_path.resolve():
                raise GateError("SAME_CASE_PATH", f"{child_flag} 严禁与当前母审查单 --case 指向同一路径")
            if target_child_path.is_dir():
                raise GateError("INVALID_TARGET_PATH", f"{child_flag} 目标路径是目录而非文件: {target_child_path}")
            if target_child_path.parent.exists() and not target_child_path.parent.is_dir():
                raise GateError("INVALID_TARGET_PATH", f"{child_flag} 父路径不是目录: {target_child_path.parent}")

    lock_targets = [case_path, target_child_path] if target_child_path is not None else [case_path]
    with _ordered_case_locks(*lock_targets):
        case_doc = _read_json(case_path, label="审查单")
        _verify_case_schema_version(case_doc)
        _verify_conflict_history_chain(case_doc)
        _verify_replay_attempts_chain(case_doc)
        profile = _case_profile(case_doc)
        hold_stage = PROFILE_HOLD_STAGE[profile]
        hold_state = PROFILE_HOLD_STATE[profile]
        cur_state = str(case_doc.get("current_state") or "")
        rationale = str(args.rationale or "").strip()
        if not rationale:
            raise GateError("INVALID_ARG", "resolve 必须提供非空 --rationale")

        # 若上次双写子单前半段或后半段中断导致母单仍留 pending_child_tx，允许同事务幂等续交
        if cur_state in {"REBASED", "DOWNGRADED_NEW_CLAIM"} and action in {"rebase_ontology", "downgrade_claim"}:
            target_arg = str(args.emit_rebased_case or "") if action == "rebase_ontology" else str(getattr(args, "emit_downgraded_case", "") or "")
            req_claim = str(args.new_ontology or "").strip() if action == "rebase_ontology" else str(args.new_claim or "").strip()
            resumed = _resume_pending_child_tx_if_matching(
                case_doc,
                case_path,
                action=action,
                target_path_raw=target_arg,
                requested_new_claim=req_claim,
                force=bool(args.force),
            )
            if resumed is not None:
                print(json.dumps(resumed, ensure_ascii=False, indent=2))
                return 0

        if action == "declare_undetermined":
            if cur_state != hold_state:
                raise GateError("INVALID_RESOLVE_STATE", f"declare_undetermined 仅允许在非吸收态 {hold_state} 调用，当前为 {cur_state}")
            # 强制核验 0..hold_stage 整条前驱摘要链（含 structured_issues）完整性，防止篡改冲突记录伪装为未定
            reconstructed_next, _ = _reconstruct_expected_next_stage(case_doc)
            if reconstructed_next != hold_stage:
                raise GateError(
                    "BROKEN_STAGE_CHAIN",
                    f"declare_undetermined 前驱摘要链不指向合法挂起关口 {hold_stage}（实际重构为 {reconstructed_next!r}）",
                )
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
                    f"declare_undetermined 前现场重算发现上游前提或锚定见证漂移（起始关口: {fresh_rep['invalidated_from_stage']}，原因: {fresh_rep['reason']}）",
                    {"invalidated_from_stage": fresh_rep["invalidated_from_stage"], "drifts": fresh_rep["drifts"]},
                )
            hold_rec = (case_doc.get("stage_records") or {}).get(hold_stage) or {}
            hold_issues = hold_rec.get("structured_issues") or []
            hold_codes = {str(it.get("code") or "") for it in hold_issues}
            if hold_codes != {"MISSING_CLOSURE_BASIS"} or any(it.get("kind") != "UNDETERMINED" for it in hold_issues):
                raise GateError(
                    "INVALID_UNDETERMINED_EXIT",
                    f"declare_undetermined 仅允许在 {hold_stage} 仅含纯封闭依据缺失未定（MISSING_CLOSURE_BASIS）时调用；当前问题码 {sorted(hold_codes)} 含越权或未判定认知态 unclassified，严禁伪装为一.4 语义未定",
                )
            entry = {
                "resolved_at": _now_utc_iso(),
                "action": "declare_undetermined",
                "rationale": rationale,
                "note": "依第一层一.4 诚实声明在当前前提集下语义未定，不冒充通过亦不误判为不可满足",
            }
            case_doc["resolutions"].append(entry)
            case_doc["current_state"] = "DECLARED_UNDETERMINED"
            _set_claim_statuses(case_doc, "UNDETERMINED_EXPLICIT")
            case_doc["next_stage"] = None
            case_doc["updated_at"] = _now_utc_iso()
            _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
            print(json.dumps({
                "ok": True,
                "action": action,
                "current_state": case_doc["current_state"],
                "original_claim_status": case_doc["original_claim_status"],
                "effective_claim_status": case_doc["effective_claim_status"],
            }, ensure_ascii=False, indent=2))
            return 0

        if cur_state not in {"HALT_ROOT_CONFLICT", "HALT_CLOSURE_CONFLICT", "HALT_VV_CONFLICT", hold_state}:
            raise GateError(
                "INVALID_RESOLVE_STATE",
                f"rebase_ontology/downgrade_claim 仅允许在 HALT_ROOT_CONFLICT、HALT_CLOSURE_CONFLICT、HALT_VV_CONFLICT 或 {hold_state} 调用，当前为 {cur_state}",
            )
        if cur_state == hold_state:
            reconstructed_hold, _ = _reconstruct_expected_next_stage(case_doc)
            if reconstructed_hold != hold_stage:
                raise GateError(
                    "BROKEN_STAGE_CHAIN",
                    f"{hold_state} 前驱摘要链不指向合法挂起关口 {hold_stage}（实际重构为 {reconstructed_hold!r}）",
                )

        existing_claims_norm = {
            _normalize_claim_text(str(case_doc.get("root_claim") or "")),
            _normalize_claim_text(str(case_doc.get("effective_claim") or "")),
        }
        lean_dir_opt = Path(args.lean_dir) if args.lean_dir else None

        if action == "rebase_ontology":
            new_ontology = str(args.new_ontology or "").strip()
            if not new_ontology:
                raise GateError("INVALID_ARG", "rebase_ontology 必须提供非空 --new-ontology")
            if _normalize_claim_text(new_ontology) in existing_claims_norm:
                raise GateError("IDENTICAL_CLAIM_REJECTED", "rebase_ontology 的 --new-ontology 规范化后与原/现行宣称完全相同，拒绝原地复述")

            rebased_path_str = _commit_conflict_resolution_with_child(
                case_doc,
                case_path,
                action="rebase_ontology",
                new_claim_text=new_ontology,
                child_path=target_child_path,
                force=bool(args.force),
                lean_dir=lean_dir_opt,
                target_state="REBASED",
                status_suffix="REBASED",
                entry_fields={
                    "new_ontology": new_ontology,
                    "rationale": rationale,
                    "original_claim_preserved_invalid": True,
                },
            )
            print(json.dumps({
                "ok": True,
                "action": action,
                "current_state": case_doc["current_state"],
                "original_claim_status": case_doc["original_claim_status"],
                "effective_claim_status": case_doc["effective_claim_status"],
                "rebased_case_file": rebased_path_str,
            }, ensure_ascii=False, indent=2))
            return 0

        if action == "downgrade_claim":
            new_claim = str(args.new_claim or "").strip()
            if not new_claim:
                raise GateError("INVALID_ARG", "downgrade_claim 必须提供非空 --new-claim（新概念与新命题声明）")
            if _normalize_claim_text(new_claim) in existing_claims_norm:
                raise GateError("IDENTICAL_CLAIM_REJECTED", "downgrade_claim 的 --new-claim 规范化后与原/现行宣称完全相同，违背一.4 同一律回锁")
            stripped = [s.strip() for s in (args.stripped_claims or []) if s.strip()]
            nonconv = str(args.nonconvergence_tag or "").strip()
            if not stripped and not nonconv:
                raise GateError("MISSING_DOWNGRADE_SCOPE", "downgrade_claim 至少须提供 --stripped-claims 或 --nonconvergence-tag 之一以明示剥离范围")

            dg_path_str = _commit_conflict_resolution_with_child(
                case_doc,
                case_path,
                action="downgrade_claim",
                new_claim_text=new_claim,
                child_path=target_child_path,
                force=bool(args.force),
                lean_dir=lean_dir_opt,
                target_state="DOWNGRADED_NEW_CLAIM",
                status_suffix="DOWNGRADED",
                entry_fields={
                    "new_claim": new_claim,
                    "stripped_claims": stripped,
                    "nonconvergence_tag": nonconv,
                    "rationale": rationale,
                    "identity_relock_note": "依第一层一.4 同一律回锁，新概念与新命题不改变原语义下原命题不成立的既定事实",
                },
            )
            print(json.dumps({
                "ok": True,
                "action": action,
                "current_state": case_doc["current_state"],
                "original_claim_status": case_doc["original_claim_status"],
                "effective_claim_status": case_doc["effective_claim_status"],
                "new_claim": new_claim,
                "downgraded_case_file": dg_path_str,
            }, ensure_ascii=False, indent=2))
            return 0

        raise GateError("UNKNOWN_ACTION", f"仅允许 rebase_ontology、downgrade_claim 或 declare_undetermined，收到: {action!r}")


_FEEDBACK_SENSITIVE_PATTERNS = (
    ("宿主机用户路径", re.compile(r"(?i)[A-Z]:[/\\]Users[/\\][^/\\\s]+")),
    ("WSL UNC 用户路径", re.compile(r"(?i)\\\\wsl(?:\.localhost|\$)\\[^\\\s]+\\(?:home|mnt\\[a-z]\\Users)\\[^\\\s]+")),
    ("POSIX用户路径", re.compile(r"(?i)/(?:Users|home)/[^/\s]+")),
    (
        "私网或回环IP",
        re.compile(
            r"(?i)(?:\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}"
            r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|127\.\d{1,3}\.\d{1,3}\.\d{1,3}"
            r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}"
            r"|169\.254\.\d{1,3}\.\d{1,3})\b"
            r"|(?<![0-9a-f:])(?:::1|(?:fc|fd)[0-9a-f]{2}:[0-9a-f:]+|fe80:[0-9a-f:]+)(?![0-9a-f:]))"
        ),
    ),
)

_LAYER1_PHYSICS_POLLUTION_RE = re.compile(
    r"(?i)\b(?:Rankine-Hugoniot|Onsager|Navier-Stokes|Galilean|Reynolds|Knudsen|Mach|Nusselt|Prandtl|Peclet|Riemann|CFD|Boltzmann)\b"
    r"|激波管|连续介质力学|雷诺数|马赫数|努塞尔数|普朗特数|克努森数|纳维-斯托克斯|欧拉方程|昂萨格|伽利略|兰金-雨果尼奥|耗散不等式|本构关系"
)

_PLACEHOLDER_COUNTEREXAMPLES = frozenset({"待补", "待填", "待定", "无", "占位", "todo", "tbd", "none", "n/a", "placeholder"})


def cmd_feedback(args: argparse.Namespace) -> int:
    """登记反例或演进反哺条目（防泄漏且报错脱敏、防封板层物理词倒灌、防评估集泄漏与封板层反例准入守卫）。"""
    case_path = _reject_links(Path(args.case), label="审查单路径")
    with case_file_lock(case_path):
        case_doc = _read_json(case_path, label="审查单")
        _verify_case_schema_version(case_doc)
        _verify_conflict_history_chain(case_doc)
        _verify_replay_attempts_chain(case_doc)
        layer = str(args.target_layer or "").strip()
        summary = str(args.summary or "").strip()
        rationale = str(args.rationale or "").strip()
        violated_axiom = str(getattr(args, "violated_axiom", "") or "").strip()
        proposed_artifact = str(args.proposed_artifact or "").strip()
        logic_ce = str(getattr(args, "logic_counterexample", "") or "").strip()
        preconditions = [s.strip() for s in (getattr(args, "preconditions", None) or []) if s.strip()]
        contraindications = [s.strip() for s in (getattr(args, "contraindications", None) or []) if s.strip()]

        if layer not in FEEDBACK_LAYERS:
            raise GateError("INVALID_FEEDBACK_SCHEMA", f"--target-layer 须属于 {sorted(FEEDBACK_LAYERS)}")
        if not summary or not rationale or not violated_axiom:
            raise GateError("INVALID_FEEDBACK_SCHEMA", "feedback 必须提供非空 --violated-axiom、--summary 与 --rationale")
        if layer in {"1", "1.5"}:
            compact_ce = re.sub(r"\s+", "", logic_ce).lower()
            if not logic_ce or compact_ce in _PLACEHOLDER_COUNTEREXAMPLES or len(compact_ce) < 8:
                raise GateError(
                    "INVALID_FEEDBACK_SCHEMA",
                    f"封板层（layer {layer}）处于冻结态，--target-layer {layer} 必须提供实质非占位的 --logic-counterexample（有限反模型或 Lean 逻辑/数学反例依据，长度不少于 8 字符）",
                )

        all_texts = [summary, rationale, violated_axiom, proposed_artifact, logic_ce, *preconditions, *contraindications]
        joined = "\n".join(all_texts)

        for kind_label, pat in _FEEDBACK_SENSITIVE_PATTERNS:
            if pat.search(joined):
                # 错误消息仅报违规类别，绝不回显捕获的真实宿主机路径或私网 IP
                raise GateError("FEEDBACK_SENSITIVE_PATH_LEAK", f"feedback 禁止写入敏感信息（已拦截类型：[已脱敏:{kind_label}]）")

        if layer in {"1", "1.5"}:
            m_phy = _LAYER1_PHYSICS_POLLUTION_RE.search(joined)
            if m_phy:
                raise GateError(
                    "LAYER_UPWARD_POLLUTION",
                    f"禁止向封板层（layer {layer}）倒灌下层经验物理或流体专有术语: {m_phy.group(0)!r}",
                )

        eval_names: set[str] = set()
        for rec in (case_doc.get("stage_records") or {}).values():
            if not isinstance(rec, dict):
                continue
            meta = rec.get("meta") or {}
            for k in ("validation_datasets", "evaluation_inputs"):
                for ds in meta.get(k) or []:
                    if isinstance(ds, str) and ds.strip():
                        eval_names.add(ds.strip())
        joined_folded = joined.casefold()
        for ds in sorted(eval_names):
            if ds.casefold() in joined_folded:
                # 不回显真实评估集标识
                raise GateError("FEEDBACK_EVAL_DATASET_LEAK", "feedback 禁止直接泄漏当前审查单的评估集标识（[已脱敏:评估集标识]）")

        item = {
            "recorded_at": _now_utc_iso(),
            "target_layer": layer,
            "violated_axiom_ref": violated_axiom,
            "summary": summary,
            "rationale": rationale,
            "preconditions": preconditions,
            "contraindications": contraindications,
            "logic_counterexample": logic_ce,
            "proposed_artifact": proposed_artifact,
            "reference_only": True,
            "evidence_ceiling": "veto_only",
        }
        case_doc.setdefault("evolution_feedback", []).append(item)
        case_doc["updated_at"] = _now_utc_iso()
        _atomic_write_text(case_path, json.dumps(case_doc, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"ok": True, "feedback_count": len(case_doc["evolution_feedback"]), "latest": item}, ensure_ascii=False, indent=2))
    return 0


def _render_report_markdown(case_doc: Dict[str, Any], lean_audit: Dict[str, Any]) -> str:
    profile = _case_profile(case_doc)
    stages = PROFILE_STAGES[profile]
    cur_state = str(case_doc.get("current_state") or "")
    v_level = str(case_doc.get("verification_level") or "STRUCTURE_ONLY")
    t_level = str(case_doc.get("t_assertion_level") or "NO_T_ASSERTION")
    is_conflict_derived = _is_conflict_derived_child_case(case_doc)

    lines = [
        f"# 硬公理状态机审查报告：{case_doc.get('subject', '')}",
        "",
    ]
    if is_conflict_derived:
        _, origin_desc = _describe_root_conflict_origin(case_doc)
        lines += [
            f"> **一.4 同一律回锁提示**：原命题「{case_doc.get('root_claim', '')}」{origin_desc}（`{case_doc.get('original_claim_status', _ORIGINAL_CONFLICT_LOCKED_STATUS)}`）；本报告当前仅就有效命题「{case_doc.get('effective_claim', '')}」评定，绝不冒充原宣称成立。",
            "",
        ]
    if cur_state == "STRUCTURE_PASSED":
        lines += [
            "> **核验边界声明（仅结构门禁通过）**：本审查单当前处于 `STRUCTURE_PASSED`（`STRUCTURE_ONLY_UNVERIFIED`），尚未完成异源净室 `packet_replay` 复演与终态实证闭环，严禁当作终审通过。",
            "",
        ]
    elif cur_state == "VERIFIED_NO_T":
        lines += [
            "> **核验边界声明（独立复演通过 · 无全称 $T$ 断言）**：本审查单已通过独立净室复演与实测验签（`VERIFIED_NO_T_ASSERTION`），但因仅具有限样本否决存活证据、非充分退出支或内生目标，诚实不对目标 $T$ 下全称肯定断言。",
            "",
        ]
    elif cur_state == "VERIFIED_T_ASSERTED":
        lines += [
            "> **终审通过声明（`PASSED_ALL_GATES`）**：本审查单已完成全链实证、独立净室复演及充分证书核验（以下显式列出全部桥接前提 $B$）。",
            "",
        ]

    lines += [
        f"- **公理档位（profile）**：`{profile}`（Schema v{case_doc.get('schema_version')}）",
        f"- **原始不可变命题（root_claim）**：{case_doc.get('root_claim', case_doc.get('original_claim', ''))}",
        f"- **现行有效命题（effective_claim）**：{case_doc.get('effective_claim', case_doc.get('original_claim', ''))}",
        f"- **核验完备度轴**：`{v_level}`｜**目标断言轴**：`{t_level}`",
        f"- **原命题状态**：`{case_doc.get('original_claim_status', '')}`｜**现行有效命题状态**：`{case_doc.get('effective_claim_status', case_doc.get('original_claim_status', ''))}`",
        f"- **状态机当前态**：`{cur_state}`",
        f"- **根冲突锁定关口**：`{case_doc.get('root_conflict_stage') or '无'}`",
        f"- **首次冲突关口**：`{case_doc.get('first_conflict_stage') or '无'}`",
        f"- **Lean 4 门禁状态**：静态预检 `{'通过' if lean_audit.get('ast_gate_ok') else '未通过'}`｜真内核审计 `{lean_audit.get('lean_compiler', {}).get('status', 'not_requested')}`（版本：`{lean_audit.get('lean_compiler', {}).get('version') or '未运行'}`）",
        "",
        f"## 单向短路轨迹（profile=`{profile}`，目的 G 下根层优先调度）",
        "",
        "| 关口 | 判定 | 新鲜度 | 主问题类型 | 已核验/总见证 | 问题摘要 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    records = case_doc.get("stage_records") or {}
    bridge_premises: List[str] = []
    for stage in stages:
        rec = records.get(stage)
        if not rec:
            lines.append(f"| `{stage}` | `NOT_REACHED` | — | — | 0/0 | 未到达 |")
        else:
            wits = rec.get("witnesses") or []
            v_cnt = sum(1 for w in wits if w.get("verified") is True)
            issue_str = "；".join(rec.get("issues") or []) or "无冲突"
            pkind = rec.get("primary_issue_kind") or "—"
            fresh_tag = rec.get("freshness_status") or "CURRENT"
            lines.append(f"| `{stage}` | `{rec.get('verdict')}` | `{fresh_tag}` | `{pkind}` | {v_cnt}/{len(wits)} | {issue_str} |")
            meta = rec.get("meta") or {}
            for bp in meta.get("bridge_premises") or []:
                if bp not in bridge_premises:
                    bridge_premises.append(bp)

    cert = case_doc.get("replay_certificate")
    lines += ["", "## 独立净室复演证书（第 N+1 关）", ""]
    if isinstance(cert, dict):
        lines.append(f"- 状态：`{cert.get('status')}`｜包摘要：`{cert.get('packet_sha256')}`｜复演端：`{cert.get('replayer_engine')}`（会话 `{cert.get('replayer_session_id')}`）")
    else:
        lines.append("- 尚未登记独立净室 `packet_replay` 复演证书。")

    if bridge_premises or cur_state in VERIFIED_STATES:
        lines += ["", "## 显式桥接前提集 B（诚实边界披露）", ""]
        for bp in bridge_premises:
            lines.append(f"- 业务桥接前提：{bp}")
        lines.append("- 基础设施留痕前提：假设外部无头调度账本（`cae_harness` 票据与对账记录）及宿主机工具链未被特权进程事后篡改（防篡改留痕 / tamper-evident）。")

    if case_doc.get("resolutions"):
        lines += ["", "## 一.4 同一律回锁与未定处置记录", ""]
        for res in case_doc["resolutions"]:
            lines.append(f"- `{res.get('action')}`（{res.get('resolved_at')}）：{res.get('rationale')}")
    if case_doc.get("evolution_feedback"):
        lines += ["", "## 实战反哺状态机建议", ""]
        for fb in case_doc["evolution_feedback"]:
            lines.append(f"- 目标层 `{fb.get('target_layer')}`：{fb.get('summary')}（依据：{fb.get('rationale')}）")
    lines.append("")
    return "\n".join(lines)


def _is_readonly_case_lock_denial(exc: GateError) -> bool:
    if exc.code != "CASE_LOCK_FAILED":
        return False
    cause = exc.__cause__
    if isinstance(cause, PermissionError):
        return True
    if isinstance(cause, OSError) and cause.errno in (
        errno.EACCES,
        errno.EPERM,
        getattr(errno, "EROFS", 30),
    ):
        return True
    return False


def _load_and_reconcile_for_report(
    case_path: Path,
    args: argparse.Namespace,
    lean_dir_opt: Optional[Path],
    *,
    persist_on_invalidation: bool,
) -> Tuple[Dict[str, Any], str, Path, Dict[str, Any]]:
    case_doc = _read_json(case_path, label="审查单")
    _verify_case_schema_version(case_doc)
    _verify_conflict_history_chain(case_doc)
    _verify_replay_attempts_chain(case_doc)
    profile = _case_profile(case_doc)
    project_root = _resolve_case_project_root(case_doc, getattr(args, "project_root", ""), case_path=case_path)
    fresh_rep = reconcile_case_freshness(
        case_doc,
        project_root,
        case_path=case_path,
        persist_on_invalidation=persist_on_invalidation,
        lean_dir=lean_dir_opt,
    )
    return case_doc, profile, project_root, fresh_rep


def cmd_report(args: argparse.Namespace) -> int:
    case_path = _reject_links(Path(args.case), label="审查单路径")
    lean_dir_opt = Path(args.lean_dir) if args.lean_dir else None
    force_ro = (
        bool(getattr(args, "readonly", False))
        or os.environ.get("CAE_HARNESS_OS_SANDBOX", "").strip().lower() == "read-only"
        or os.environ.get("CAE_HARNESS_READONLY", "").strip() in ("1", "true", "yes")
    )
    if force_ro:
        case_doc, profile, project_root, fresh_rep = _load_and_reconcile_for_report(
            case_path, args, lean_dir_opt, persist_on_invalidation=False
        )
    else:
        try:
            with case_file_lock(case_path):
                case_doc, profile, project_root, fresh_rep = _load_and_reconcile_for_report(
                    case_path, args, lean_dir_opt, persist_on_invalidation=True
                )
        except GateError as exc:
            if not _is_readonly_case_lock_denial(exc):
                raise
            case_doc, profile, project_root, fresh_rep = _load_and_reconcile_for_report(
                case_path, args, lean_dir_opt, persist_on_invalidation=False
            )

    if not fresh_rep["fresh"]:
        raise GateError(
            str(fresh_rep["error_code"]),
            f"生成报告前现场重算发现锚定文件或前提漂移（起始关口: {fresh_rep['invalidated_from_stage']}，原因: {fresh_rep['reason']}）",
            {"invalidated_from_stage": fresh_rep["invalidated_from_stage"], "drifts": fresh_rep["drifts"]},
        )
    _reconstruct_expected_next_stage(case_doc)

    lean_audit = audit_lean_suite(
        lean_dir_opt,
        run_lean=bool(args.run_lean),
        lean_cmd=args.lean_cmd or "",
        wsl_lean=bool(args.wsl_lean),
        profile=profile,
    )
    if args.run_lean and not lean_audit["ok"]:
        raise GateError(
            "LEAN_GATE_FAILED",
            f"已显式启用 --run-lean，但 Lean 反空真或内核编译门禁未通过（status={lean_audit['lean_compiler']['status']}, violations={lean_audit['violation_count']}）",
            {"lean_compiler": lean_audit["lean_compiler"], "violations": lean_audit["violations"]},
        )

    cur_state = str(case_doc.get("current_state") or "")
    require_verified = bool(getattr(args, "require_verified", False))
    require_t_asserted = bool(getattr(args, "require_t_asserted", False))
    allow_probe_exec = bool(getattr(args, "allow_probe_exec", False))

    if require_verified or require_t_asserted:
        # 绝不轻信磁盘 current_state，强制重算整条前驱摘要链并核验双轴与复演证书完整性
        stages = PROFILE_STAGES[profile]
        reconstructed_next, _ = _reconstruct_expected_next_stage(case_doc)
        records = case_doc.get("stage_records") or {}
        all_stages_passed = (
            reconstructed_next is None
            and all(
                isinstance(records.get(s), dict)
                and records[s].get("verdict") == "pass"
                and records[s].get("freshness_status") == "CURRENT"
                for s in stages
            )
        )
        if not all_stages_passed:
            raise GateError("BROKEN_STAGE_CHAIN", "审查单前驱关口链未完整通过或存在篡改/失活，拒绝通过严格验收门禁")
        if cur_state == "STRUCTURE_PASSED":
            raise GateError(
                "UNVERIFIED_STRUCTURE_ONLY",
                "当前审查单仅通过结构门禁（STRUCTURE_PASSED / STRUCTURE_ONLY_UNVERIFIED），未通过独立净室复演与终态实证，拒绝通过 --require-verified 门禁",
            )
        if cur_state not in VERIFIED_STATES or case_doc.get("verification_level") != "VERIFIED":
            raise GateError(
                "CASE_NOT_VERIFIED",
                f"当前审查单处于 {cur_state}（verification_level={case_doc.get('verification_level')!r}），未达 VERIFIED 终态，拒绝通过严格验收门禁",
            )
        cert = case_doc.get("replay_certificate")
        cur_code_shas = compute_gate_code_sha256()
        cur_artifacts_hash = canonical_json_sha256(_collect_all_stage_artifact_hashes(case_doc))
        cur_head_digest = str((records.get(stages[-1]) or {}).get("stage_digest") or "")
        cert_head_digest = cert.get("case_head_digest") if isinstance(cert, dict) else None
        if (
            not isinstance(cert, dict)
            or cert.get("status") != "REPLAY_VERIFIED"
            or cert.get("effective_claim_hash") != case_doc.get("effective_claim_hash")
            or cert.get("artifacts_union_sha256") != cur_artifacts_hash
            or cert.get("gate_sha256") != cur_code_shas["gate_sha256"]
            or cert.get("lean_driver_sha256") != cur_code_shas["lean_driver_sha256"]
            or not isinstance(cert_head_digest, str)
            or not cert_head_digest
            or cert_head_digest != cur_head_digest
        ):
            raise GateError(
                "CASE_NOT_VERIFIED",
                "缺少有效且摘要匹配的独立净室复演证书（replay_certificate），禁止伪造 current_state 通过严格验收门禁",
            )
        if require_t_asserted:
            last_meta = (records[stages[-1]].get("meta") or {})
            attempts_list = case_doc.get("replay_attempts") or []
            tail_attempt = attempts_list[-1] if attempts_list and isinstance(attempts_list[-1], dict) else {}
            if (
                cur_state != "VERIFIED_T_ASSERTED"
                or case_doc.get("t_assertion_level") != "T_ASSERTED"
                or last_meta.get("allow_t_assertion") is not True
                or cert.get("packet_fitting_suspected") is True
                or tail_attempt.get("packet_fitting_suspected") is True
            ):
                raise GateError(
                    "T_ASSERTION_NOT_GRANTED",
                    f"当前审查单未满足 VERIFIED_T_ASSERTED 全部条件（state={cur_state}, t_level={case_doc.get('t_assertion_level')!r}）",
                )
        # 若显式传 --allow-probe-exec，在终态哈希下现场重跑本地已锁定的 execute:true 探针
        if allow_probe_exec:
            for st in stages:
                rec = records.get(st) or {}
                for w in rec.get("witnesses") or []:
                    if w.get("type") == "probe_exec" and w.get("execute") is True:
                        rerun_live_probe(w, project_root)

    md_text = _render_report_markdown(case_doc, lean_audit)
    md_path_str: Optional[str] = None
    if args.output_md:
        md_target = _reject_links(Path(args.output_md), label="报告输出路径")
        if md_target.resolve() == case_path.resolve():
            raise GateError("SAME_CASE_PATH", "report --output-md 严禁覆盖母审查单自身")
        if md_target.is_dir():
            raise GateError("INVALID_TARGET_PATH", f"report --output-md 目标路径是目录而非文件: {md_target}")
        if md_target.exists():
            try:
                maybe_case = _read_json(md_target, label="报告目标检测")
            except GateError:
                maybe_case = None
            if isinstance(maybe_case, dict) and ("current_state" in maybe_case and "immutable_conflict_history" in maybe_case):
                raise GateError("IMMUTABLE_HISTORY_LOCKED", f"report --output-md 严禁覆写既有审查单 JSON 文件: {md_target}")
        md_dest = _atomic_write_text(md_target, md_text)
        md_path_str = str(md_dest)

    report_payload: Dict[str, Any] = {
        "ok": lean_audit["ok"],
        "schema_version": SCHEMA_VERSION,
        "profile": profile,
        "case_file": str(case_path),
        "initiator_caller": case_doc.get("initiator_caller") or "",
        "current_state": cur_state,
        "verification_level": case_doc.get("verification_level"),
        "t_assertion_level": case_doc.get("t_assertion_level"),
        "original_claim_status": case_doc.get("original_claim_status"),
        "effective_claim_status": case_doc.get("effective_claim_status", case_doc.get("original_claim_status")),
        "root_claim": case_doc.get("root_claim"),
        "effective_claim": case_doc.get("effective_claim"),
        "root_conflict_stage": case_doc.get("root_conflict_stage"),
        "first_conflict_stage": case_doc.get("first_conflict_stage"),
        "freshness": "CURRENT",
        "lean_ast_gate_ok": lean_audit["ast_gate_ok"],
        "lean_compiler_status": lean_audit["lean_compiler"]["status"],
        "lean_compiler_version": lean_audit["lean_compiler"].get("version"),
        "output_md": md_path_str,
        "feedback_count": len(case_doc.get("evolution_feedback") or []),
    }
    if require_verified and cur_state == "VERIFIED_NO_T":
        report_payload["t_assertion_notice"] = (
            "当前处于 VERIFIED_NO_T（不含目标 T 正向断言；若需确认正向覆盖或发布完备性，请改用 --require-t-asserted）。"
        )
    print(json.dumps(report_payload, ensure_ascii=False, indent=2))
    return 0 if lean_audit["ok"] else 2
