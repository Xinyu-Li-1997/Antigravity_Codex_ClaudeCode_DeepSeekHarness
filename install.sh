#!/usr/bin/env bash
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
# 在 Linux 或 WSL 中自动定位独立 Python 3.14+ 并将参数传递给同目录 install.py。
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
export PYTHONDONTWRITEBYTECODE=1

try_python() {
    local exe="$1"
    shift
    [[ -n "${exe}" && -x "${exe}" ]] || return 1
    if [[ "${exe}" == /mnt/[a-zA-Z]/* || "${exe}" == *.[eE][xX][eE] || "${exe}" == *.[cC][mM][dD] ]]; then
        return 1
    fi
    local resolved
    resolved="$(readlink -f -- "${exe}" 2>/dev/null || printf '%s' "${exe}")"
    if [[ "${resolved}" == /mnt/[a-zA-Z]/* || "${resolved}" == *.[eE][xX][eE] || "${resolved}" == *.[cC][mM][dD] ]]; then
        return 1
    fi
    local probe_out
    if probe_out="$("${exe}" -I -B -c 'import sys; print("user-guard-py314-ok"); raise SystemExit(0 if sys.version_info >= (3, 14) else 1)' 2>/dev/null)" &&
        [[ "${probe_out}" == "user-guard-py314-ok" ]]; then
        exec "${exe}" -B -X utf8 "${SCRIPT_DIR}/install.py" "$@"
    fi
    return 1
}

# 1. 优先检查用户态独立 Python 3.14（含 uv 安装目录，按补丁版本降序优先选择新版本，不触碰系统 /usr/bin/python3）
try_python "${HOME}/.local/bin/python3.14" "$@" || true
shopt -s nullglob
uv_py_candidates=( "${HOME}"/.local/share/uv/python/cpython-3.14*/bin/python3.14 )
shopt -u nullglob
if (( ${#uv_py_candidates[@]} > 0 )); then
    if sorted_uv="$(printf '%s\n' "${uv_py_candidates[@]}" | sort -Vr 2>/dev/null)" && [[ -n "${sorted_uv}" ]]; then
        while IFS= read -r uv_exe; do
            try_python "${uv_exe}" "$@" || true
        done <<< "${sorted_uv}"
    else
        for (( idx=${#uv_py_candidates[@]}-1; idx>=0; idx-- )); do
            try_python "${uv_py_candidates[idx]}" "$@" || true
        done
    fi
fi

# 2. 检查 PATH 中的 python3.14 / python3 / python
for candidate in python3.14 python3 python; do
    candidates_out="$(type -ap "${candidate}" 2>/dev/null || true)"
    [[ -n "${candidates_out}" ]] || continue
    while IFS= read -r executable; do
        try_python "${executable}" "$@" || true
    done <<< "${candidates_out}"
done

printf '%s\n' "[!] 错误：未找到可执行的 Python 3.14+。请运行 'uv python install 3.14' 后重试。" >&2
exit 1
