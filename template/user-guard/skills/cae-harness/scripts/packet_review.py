# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""独立复演的审批与证据采集。判决由独立会话给出，最终验签由 axiom_gate 负责。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

from _harness import _uguard
import peer_agent

_READONLY_REQUEST = True


def _unique(pairs):
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("JSON 含重复键")
    return doc


def _object(raw):
    doc = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(doc, dict):
        raise ValueError("期望 JSON 对象")
    json.dumps(doc, allow_nan=False)
    return doc


def _path(value):
    p = Path(value).absolute()
    if str(p).startswith(("//", "\\\\")) or ".." in p.parts or any(
            _uguard.is_reparse_or_link(x) for x in (*reversed(p.parents), p)):
        raise ValueError("拒绝链接或非本地路径")
    return p.resolve()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json_sha(value):
    return _sha(json.dumps(value, sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"), allow_nan=False).encode("utf-8"))


def _snapshot(root):
    """将相对路径映射到文件字节的 SHA-256，目录映射到 null。"""
    result = {}
    for p in root.rglob("*"):
        _path(p)
        name = p.relative_to(root).as_posix()
        if p.is_dir():
            result[name] = None
        elif p.is_file() and p.stat().st_nlink == 1:
            result[name] = _sha(p.read_bytes())
        else:
            raise ValueError("复演范围存在非独立文件")
    return result


def _packet(root):
    if {p.name for p in root.iterdir()} != {"manifest.json","blobs"}:
        raise ValueError("请选择独立的导出包目录")
    manifest_path = _path(root / "manifest.json")
    if not manifest_path.is_file() or manifest_path.stat().st_nlink != 1:
        raise ValueError("需要独立清单文件")
    raw = manifest_path.read_bytes()
    doc = _object(raw)
    body = {k:v for k,v in doc.items() if k != "packet_sha256"}
    digest = _json_sha(body)
    if doc.get("packet_version") != 1 or digest != doc.get("packet_sha256"):
        raise ValueError("复演包版本或摘要不匹配")
    blobs = [art["blob_sha256"] for art in doc["artifacts"]]
    blobs.extend(doc[k] for k in ("file_tree_blob_sha256","git_diff_blob_sha256") if doc.get(k))
    contents = {p.name for p in _path(root / "blobs").iterdir()}
    if any(not isinstance(v,str) or not re.fullmatch("[a-f0-9]{64}",v) for v in blobs) or contents != set(blobs):
        raise ValueError("数据块集合与声明不符")
    files = _snapshot(root)
    if files["manifest.json"] != _sha(raw):
        raise ValueError("清单在读取时变化")
    for sha in blobs:
        if not re.fullmatch("[a-f0-9]{64}", sha) or files.get("blobs/" + sha) != sha:
            raise ValueError("数据块缺失或字节摘要不匹配")
    return doc, files, set(blobs)


def _review_selection(engine):
    model, effort, source = peer_agent._resolve_request(engine, "latest", for_launch=True)
    if source not in {"catalog_cache","provider_card","client_config"} or not model:
        raise ValueError("没有本侧模型目录或当前供应商配置，无法批准独立复演")
    return {"model": model, "effort": effort, "source": source}


def _review_process(engine, stage, prompt, selected):
    cmd = peer_agent.build_command(engine, prompt, readonly=_READONLY_REQUEST, skills=False, cwd=str(stage),
                                   model=selected["model"], effort=selected["effort"])
    cmd[0] = peer_agent.resolve_target_binary(engine)
    return subprocess.run(cmd, cwd=stage, input=prompt, capture_output=True,
                          env={**os.environ, "UGUARD_PEER_DEPTH":"1", "CAE_HARNESS_DEPTH":"1"},
                          text=True, encoding="utf-8", check=True).stdout


def _result(engine, output):
    session = content = model = None
    completed = False
    for line in output.splitlines():
        if not line.strip():
            continue
        row = _object(line)
        if completed:
            raise ValueError("完成事件之后出现额外输出")
        kind = row.get("type")
        confirmed = peer_agent._confirmed_model(line)
        if confirmed:
            if model and model.casefold() != confirmed.casefold():
                raise ValueError("同一次复演报告了不同的执行型号")
            model = confirmed
        if session is None and not ((engine == "codex" and kind == "thread.started") or
                                    (engine == "claude" and kind == "system" and row.get("subtype") == "init")):
            raise ValueError("缺少初始会话事件")
        if session is not None and (row.get("session_id",session) != session
                                     or row.get("thread_id",session) != session):
            raise ValueError("响应混合了多个会话")
        if kind in ("error", "turn.failed") or row.get("is_error"):
            raise ValueError("独立会话失败")
        if engine == "codex":
            if kind == "thread.started":
                if session is not None:
                    raise ValueError("响应混合了多个会话")
                session = row["thread_id"]
            elif kind == "item.completed" and row["item"].get("type") == "agent_message":
                content = row["item"]["text"]
            elif kind == "turn.completed":
                completed = True
        elif engine == "claude":
            if kind == "system" and row.get("subtype") == "init":
                if session is not None:
                    raise ValueError("重复初始化")
                session = row["session_id"]
            elif kind == "result" and row.get("subtype") == "success" and row.get("session_id") == session:
                content, completed = row["result"], True
    if not completed or not isinstance(session, str) or not session.strip() or not isinstance(content, str):
        raise ValueError("缺少独立会话标识、完整判决或正常完成事件")
    return session, model, content


def _review(ticket, packet, ledger, manifest, before, blobs):
    run_id = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix="packet-review-") as tmp:
        stage = Path(tmp).resolve()
        (stage / "blobs").mkdir()
        for name in ["manifest.json", *("blobs/" + sha for sha in sorted(blobs))]:
            data = (packet / name).read_bytes()
            if _sha(data) != before[name]:
                raise ValueError("复演包在隔离前发生变化")
            (stage / name).write_bytes(data)
        original = _snapshot(stage)
        if original != before:
            raise ValueError("隔离副本与原包的文件树不一致")
        prompt = ("只读复演。仅查阅当前目录中的 manifest.json 和声明的 blobs。"
                  "依据 replay_instructions 逐关独立判断，证据不足时明确请求所需路径。"
                  "只输出符合 expected_replay_schema 的 JSON 对象。")
        text = _review_process(ticket["engine"], stage, prompt, ticket["selection"])
        stage_after, packet_after = _snapshot(stage), _snapshot(packet)
        snapshots_match = stage_after == original and packet_after == before
        if not snapshots_match:
            raise ValueError("复演期间文件树有变化")
    sid, model, content = _result(ticket["engine"], text)
    if model and model.casefold() != ticket["selection"]["model"].casefold():
        raise ValueError("客户端确认的型号与批准的复演型号不符")
    if sid.strip() == ticket["session_id"]:
        raise ValueError("禁止同会话自签")
    verdict = _object(content)
    sha = manifest["packet_sha256"]
    stages = verdict.get("stage_verdicts")
    if (verdict.get("packet_sha256") != sha or not isinstance(stages, dict)
            or set(stages) != set(manifest["covered_stages"])):
        raise ValueError("判决的包摘要或覆盖关口不匹配")
    for item in stages.values():
        if not isinstance(item,dict) or item.get("verdict") not in (
                "consistent","inconsistent","insufficient_context"):
            raise ValueError("关口判决无效")
        paths = item.get("requested_paths", [])
        if (not isinstance(item.get("rationale"),str) or not item["rationale"].strip()
                or not isinstance(paths,list) or any(not isinstance(p,str) or not p.strip() for p in paths)
                or (item["verdict"] == "insufficient_context" and not paths)):
            raise ValueError("关口缺少理由或请求材料")
    # 四份快照逐项相等才保留一份可复算的 snapshot。旧验签器继续读取原字段。
    scope = {
        "method": "before_after_tree_sha256",
        "readonly_requested": _READONLY_REQUEST,
        "snapshots_match": snapshots_match,
        "packet": {"before_sha256": _json_sha(before), "after_sha256": _json_sha(packet_after)},
        "stage": {"before_sha256": _json_sha(original), "after_sha256": _json_sha(stage_after)},
        "intermediate_writes_observed": None,
        "out_of_scope_reads_observed": None,
    }
    receipt = {"ticket_id":ticket["ticket_id"], "provider_session_id":sid.strip(),
               "engine":ticket["engine"], "model":model, "result":{"content":content},
               "submitted":ticket["selection"], "confirmed_model":model,
               "readonly":_READONLY_REQUEST, "scope_verified":snapshots_match, "changed_files":[], "target":str(packet),
               "scope_evidence":scope,
               "isolation":"clean_room", "reconciliation":{"run_id":run_id}, "exit_code":0,
               "status":"ok", "succeeded":True, "snapshot":original}
    path = ledger / "receipts" / (run_id + "_receipt.json")
    scope_json = json.dumps({"scope_evidence": scope}, ensure_ascii=False, indent=2, sort_keys=True)
    _uguard.atomic_write_text(ledger / "reconcile" / (run_id + "_reconcile.md"),
        f"# 独立复演 {run_id}\npacket_sha256={sha}\n\n"
        "退出码 0。已请求只读执行，隔离副本与原包在执行前后的文件树一致。"
        "未监测执行期间的中间写入或范围外读取，相关字段为 null。\n\n"
        "快照将相对路径映射到文件字节的 SHA-256，目录值为 null。"
        "摘要采用键排序、无额外空白、保留 Unicode 的 UTF-8 JSON，不含末尾换行。\n\n"
        f"~~~json\n{scope_json}\n~~~\n",
        reject_hardlink=True)
    _uguard.atomic_write_json(path, receipt, reject_hardlink=True)
    return {"receipt":str(path), "run_id":run_id, "ticket_id":ticket["ticket_id"]}


def run(args):
    packet, ledger = _path(args.target), _path(args.harness_plan_dir)
    if packet.is_relative_to(ledger) or ledger.is_relative_to(packet):
        raise ValueError("账本与复演包目录须独立")
    if any(os.getenv(k, "0") not in ("","0") for k in ("UGUARD_PEER_DEPTH","CAE_HARNESS_DEPTH")):
        raise ValueError("禁止嵌套调用")
    manifest, before, blobs = _packet(packet)
    sha = manifest["packet_sha256"]
    generator = args.generator_session_id.strip()
    if not generator or generator == "unknown_session":
        raise ValueError("缺少主会话标识")
    selection = _review_selection(args.engine)
    streams = [{"target":str(packet), "packet_sha256":sha, "isolation":"clean_room"}]
    if args.command == "plan":
        if not args.approve_sha256:
            return {"status":"pending", "packet_sha256":sha, "engine":args.engine, "selection":selection}
        if args.approve_sha256 != sha:
            raise ValueError("审批摘要与导出包不一致")
        tid = uuid.uuid4().hex
        ticket = {"status":"APPROVED", "ticket_id":tid, "session_id":generator,
                  "engine":args.engine, "selection":selection, "streams":streams}
        _uguard.atomic_write_json(ledger / (tid + ".json"), ticket, reject_hardlink=True)
        return ticket
    tid = args.ticket_id
    if not re.fullmatch(r"[a-f0-9]{32}", tid):
        raise ValueError("无效票据编号")
    path = _path(ledger / (tid + ".json"))
    with _uguard.advisory_file_lock(ledger / ("." + tid + ".lock")):
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("审批票据须为独立文件")
        ticket = _object(path.read_bytes())
        if ticket != {"status":"APPROVED", "ticket_id":tid, "session_id":generator,
                      "engine":args.engine, "selection":selection, "streams":streams}:
            raise ValueError("审批票据与本次复演不符")
        # 每张票据只允许一次尝试。执行失败或响应不完整时保留已尝试记录。
        with _path(ledger / (tid + ".used")).open("x", encoding="utf-8") as marker:
            marker.write(sha)
    return _review(ticket, packet, ledger, manifest, before, blobs)


def main(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("plan","task"):
        cmd = commands.add_parser(action, allow_abbrev=False)
        cmd.add_argument("--target", required=True)
        cmd.add_argument("--harness-plan-dir", required=True)
        cmd.add_argument("--generator-session-id", required=True)
        cmd.add_argument("--engine", required=True, choices=("codex","claude"))
        if action == "plan":
            cmd.add_argument("--approve-sha256")
        else:
            cmd.add_argument("--clean-room", action="store_true", required=True)
            cmd.add_argument("--kind", choices=("review",), required=True)
            cmd.add_argument("--ticket-id", required=True)
    try:
        result = run(parser.parse_args(argv))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError) as err:
        print(json.dumps({"ok":False,"error":type(err).__name__,
                          "reason":str(err) if isinstance(err,ValueError) else "没有可用的复演证据"},ensure_ascii=False))
        return 2
    print(json.dumps(result,ensure_ascii=False))
    return 0
