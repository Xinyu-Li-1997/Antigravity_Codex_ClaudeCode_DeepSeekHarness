#!/usr/bin/env bash
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
# ==============================================================================
# WSL2 <-> Windows Google Drive 同步目录双向桥接工具 (tools/cloud-relay/wsl_drive_sync.sh)
#
# 职责：
#   解决桌面版 Google Drive 将 \\wsl.localhost 识别为网络存储而不支持直接挂载同步的问题，
#   同时避免将编译工作区直接放在 /mnt/c 或 /mnt/d 引发跨文件系统 I/O 退化。
#
# 用法一（交互 Shell 加载函数）：
#   source tools/cloud-relay/wsl_drive_sync.sh
#   push-wsl [--dry-run]
#   pull-handoff
#   list-handoff
#
# 用法二（命令行直接调用）：
#   bash tools/cloud-relay/wsl_drive_sync.sh push [--dry-run]
#   bash tools/cloud-relay/wsl_drive_sync.sh pull
#   bash tools/cloud-relay/wsl_drive_sync.sh list
# ==============================================================================

export WSL_PROJ_ROOT="${WSL_PROJ_ROOT:-$HOME/proj}"
export WIN_DRIVE_SYNC_ROOT="${WIN_DRIVE_SYNC_ROOT:-/mnt/d/DriveSync/wsl_workspace}"
export SYNC_DOTFILES="${SYNC_DOTFILES:-0}"

push-wsl() {
    local dry_run_flag=()
    if [[ "${1:-}" == "--dry-run" || "${1:-}" == "-n" ]]; then
        dry_run_flag=("--dry-run")
        echo "[push-wsl] 预演模式，不写入或删除磁盘文件。"
    fi

    if [[ -L "$WSL_PROJ_ROOT" || -L "$WIN_DRIVE_SYNC_ROOT" || -L "$WIN_DRIVE_SYNC_ROOT/proj" || -L "$WIN_DRIVE_SYNC_ROOT/dotfiles" ]]; then
        echo "[push-wsl] 错误：源工作区或云盘镜像目录存在符号链接，已拒绝执行。" >&2
        return 1
    fi

    local resolved_src
    resolved_src="$(realpath -m "$WSL_PROJ_ROOT")"
    if [[ "$resolved_src" == "/" || "$resolved_src" == "$(realpath -m "$HOME")" ]]; then
        echo "[push-wsl] 错误：禁止直接同步用户主目录 (~) 或系统根目录 (/)，以防私钥或凭据外泄。" >&2
        return 1
    fi

    if [[ ! -d "$WSL_PROJ_ROOT" ]]; then
        echo "[push-wsl] 错误：未找到 WSL 工作区目录 ($WSL_PROJ_ROOT)。" >&2
        return 1
    fi

    if [[ ! -d "/mnt/d" && "$WIN_DRIVE_SYNC_ROOT" == /mnt/d/* ]]; then
        echo "[push-wsl] 错误：未检测到 /mnt/d 挂载点，请通过 WIN_DRIVE_SYNC_ROOT 指定实际同步目录。" >&2
        return 1
    fi

    if [[ ${#dry_run_flag[@]} -eq 0 ]]; then
        mkdir -p "$WIN_DRIVE_SYNC_ROOT/proj"
    fi

    # 使用 -rtv --modify-window=1 兼容 DrvFs 时间戳精度且不跟随外部软链；
    # 完整排除 .git/（防凭据外泄与产生残缺仓库）及 _gemini_handoff/（不加 --delete-excluded 保护云端写回批次）。
    local rc=0
    rsync -rtv --no-links --delete --modify-window=1 "${dry_run_flag[@]}" \
        --exclude="_gemini_handoff/" \
        --exclude=".git/" \
        --exclude=".git" \
        --exclude=".git-credentials" \
        --exclude=".netrc" \
        --exclude=".npmrc" \
        --exclude=".pypirc" \
        --exclude="id_rsa" \
        --exclude="id_ed25519" \
        --exclude="id_ecdsa" \
        --exclude="id_dsa" \
        --exclude=".env" \
        --exclude=".env.*" \
        --exclude="*.pem" \
        --exclude="*.key" \
        --exclude="*.pfx" \
        --exclude="*.p12" \
        --exclude="*credentials*.json" \
        --exclude="*credentials*.yaml" \
        --exclude="*credentials*.yml" \
        --exclude="auth.json" \
        --exclude=".ssh/" \
        --exclude=".gnupg/" \
        --exclude=".codex/auth.json" \
        --exclude=".codex/*.sqlite*" \
        --exclude=".dsh/.credentials.yaml" \
        --exclude=".claude/settings.json" \
        --exclude=".claude/settings*.bak*" \
        --exclude="*.bak-before-live-switch-*" \
        --exclude="cc-switch.db*" \
        --exclude="settings.local.json" \
        --exclude="router.local.json" \
        --exclude="fleet_profile.local.json" \
        --exclude=".sandbox-secrets/" \
        --exclude=".cae_ref_inputs/" \
        --exclude=".tmp.driveupload/" \
        --exclude=".tmp.drivedownload/" \
        --exclude=".integration-evidence/" \
        --exclude="diag-lock-*/" \
        --exclude="build/" \
        --exclude="build-*/" \
        --exclude="cmake-build-*/" \
        --exclude="out/" \
        --exclude="dist/" \
        --exclude="target/" \
        --exclude=".venv/" \
        --exclude="venv/" \
        --exclude="__pycache__/" \
        --exclude=".pytest_cache/" \
        --exclude=".mypy_cache/" \
        --exclude=".ruff_cache/" \
        --exclude=".lake/" \
        --exclude="node_modules/" \
        --exclude="*.o" \
        --exclude="*.obj" \
        --exclude="*.a" \
        --exclude="*.so" \
        --exclude="*.dylib" \
        --exclude="*.dll" \
        --exclude="*.exe" \
        --exclude="*.olean" \
        --exclude="*.ilean" \
        --exclude="*.pyc" \
        --exclude="*.pyo" \
        --exclude="*.sock" \
        --exclude="*.pid" \
        --exclude="*.json.lock" \
        --exclude="*.jsonl.lock" \
        --exclude=".*.lock" \
        "$WSL_PROJ_ROOT/" "$WIN_DRIVE_SYNC_ROOT/proj/" || rc=$?

    if (( rc != 0 )); then
        echo "[push-wsl] 错误：rsync 传输失败（exit=$rc），未完成同步。" >&2
        return "$rc"
    fi

    if [[ ${#dry_run_flag[@]} -eq 0 && "$SYNC_DOTFILES" == "1" ]]; then
        mkdir -p "$WIN_DRIVE_SYNC_ROOT/dotfiles" || return 1
        for cfg in "$HOME/.gitconfig.public" "$HOME/.tmux.conf"; do
            if [[ -f "$cfg" && ! -L "$cfg" ]]; then
                if grep -qiE '(ghp_|github_pat_|api_key|secret|token|password|extraheader|://[^/@]+:[^/@]+@)' "$cfg"; then
                    echo "[push-wsl] 警告：检测到 $cfg 含疑似凭据字段，已跳过。" >&2
                    continue
                fi
                cp -f "$cfg" "$WIN_DRIVE_SYNC_ROOT/dotfiles/" || return 1
            fi
        done
    fi

    if [[ ${#dry_run_flag[@]} -gt 0 ]]; then
        echo "[push-wsl] 预演完成（未写入磁盘）：$WSL_PROJ_ROOT -> $WIN_DRIVE_SYNC_ROOT/proj"
    else
        echo "[push-wsl] 同步完成：$WSL_PROJ_ROOT -> $WIN_DRIVE_SYNC_ROOT/proj"
    fi
}

pull-handoff() {
    local dry_run_flag=()
    if [[ "${1:-}" == "--dry-run" || "${1:-}" == "-n" ]]; then
        dry_run_flag=("--dry-run")
        echo "[pull-handoff] 预演模式，不写入磁盘文件。"
    fi
    if [[ -L "$WSL_PROJ_ROOT" || -L "$WIN_DRIVE_SYNC_ROOT" || -L "$WIN_DRIVE_SYNC_ROOT/proj" ]]; then
        echo "[pull-handoff] 错误：工作区或镜像目录为符号链接，已拒绝执行。" >&2
        return 1
    fi
    if [[ ! -d "$WIN_DRIVE_SYNC_ROOT/proj" ]]; then
        echo "[pull-handoff] 错误：未找到云盘镜像目录 ($WIN_DRIVE_SYNC_ROOT/proj)。" >&2
        return 1
    fi

    local rc=0
    rsync -rtvm --no-links --modify-window=1 "${dry_run_flag[@]}" \
        --exclude="*/.git/***" \
        --exclude=".git-credentials" \
        --exclude=".netrc" \
        --exclude=".npmrc" \
        --exclude=".pypirc" \
        --exclude="id_rsa" \
        --exclude="id_ed25519" \
        --exclude="id_ecdsa" \
        --exclude="id_dsa" \
        --exclude="*.env" \
        --exclude="*.env.*" \
        --exclude="*.pem" \
        --exclude="*.key" \
        --exclude="*.pfx" \
        --exclude="*.p12" \
        --exclude="auth.json" \
        --exclude="cc-switch.db*" \
        --exclude="*/.claude/settings.json" \
        --exclude="*/*.local.json" \
        --exclude=".ssh/***" \
        --exclude=".gnupg/***" \
        --exclude="*credentials*.json" \
        --exclude="*credentials*.yaml" \
        --exclude="*credentials*.yml" \
        --exclude=".sandbox-secrets/***" \
        --exclude=".tmp.driveupload/***" \
        --exclude=".tmp.drivedownload/***" \
        --include="_gemini_handoff/***" \
        --include="*/" \
        --exclude="*" \
        "$WIN_DRIVE_SYNC_ROOT/proj/" "$WSL_PROJ_ROOT/" || rc=$?

    if (( rc != 0 )); then
        echo "[pull-handoff] 错误：rsync 拉取失败（exit=$rc）。" >&2
        return "$rc"
    fi

    if [[ ${#dry_run_flag[@]} -gt 0 ]]; then
        echo "[pull-handoff] 预演完成（未写入磁盘）。当前已有待核验的交接批次："
    else
        echo "[pull-handoff] 拉取完成。当前待核验的交接批次："
    fi
    list-handoff
}

list-handoff() {
    if [[ ! -d "$WSL_PROJ_ROOT" ]]; then
        return 0
    fi
    find "$WSL_PROJ_ROOT" -maxdepth 4 -type d -name "_gemini_handoff" -print | while read -r dir; do
        echo "  -> $dir"
        find "$dir" -mindepth 1 -maxdepth 1 -type d -printf "       批次: %f\n"
    done
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    set -euo pipefail
    subcmd="${1:-}"
    shift || true
    case "$subcmd" in
        push|push-wsl)
            push-wsl "$@"
            ;;
        pull|pull-handoff)
            pull-handoff "$@"
            ;;
        list|list-handoff)
            list-handoff "$@"
            ;;
        *)
            echo "用法: bash tools/cloud-relay/wsl_drive_sync.sh {push [--dry-run]|pull [--dry-run]|list}" >&2
            exit 2
            ;;
    esac
fi
