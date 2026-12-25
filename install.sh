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
    if probe_out="$("${exe}" -I -B -c 'import sys; print("user-guard-py314-ok"); raise SystemExit(0 if sys.version_info >= (3, 14) else 1)' </dev/null 2>/dev/null)" &&
        [[ "${probe_out}" == "user-guard-py314-ok" ]]; then
        exec "${exe}" -B -X utf8 "${SCRIPT_DIR}/install.py" "$@"
    fi
    return 1
}

# 1. 优先检查用户态独立 Python 3.14（含 uv 安装目录，正式版优先于 rc/beta/alpha 预发布版，按补丁版本降序选择）
try_python "${HOME}/.local/bin/python3.14" "$@" || true
shopt -s nullglob
uv_py_candidates=( "${HOME}"/.local/share/uv/python/cpython-3.14*/bin/python3.14 )
shopt -u nullglob
if (( ${#uv_py_candidates[@]} > 0 )); then
    sorted_uv="$(
        printf '%s\n' "${uv_py_candidates[@]}" | awk '
        {
            p = $0
            maj = 0; min = 0; pat = 0; stg = 0; pre = 0
            if (match(p, /cpython-[0-9]+\.[0-9]+(\.[0-9]+)?((alpha|beta|rc|a|b)[0-9]+)?(-|\/)/)) {
                tok = substr(p, RSTART + 8, RLENGTH - 9)
                stg = 4
                if (match(tok, /(alpha|beta|rc|a|b)[0-9]+$/)) {
                    ptag = substr(tok, RSTART, RLENGTH)
                    tok = substr(tok, 1, RSTART - 1)
                    if (ptag ~ /^rc/) { stg = 3; sub(/^rc/, "", ptag) }
                    else if (ptag ~ /^beta/) { stg = 2; sub(/^beta/, "", ptag) }
                    else if (ptag ~ /^b/) { stg = 2; sub(/^b/, "", ptag) }
                    else if (ptag ~ /^alpha/) { stg = 1; sub(/^alpha/, "", ptag) }
                    else if (ptag ~ /^a/) { stg = 1; sub(/^a/, "", ptag) }
                    pre = ptag + 0
                }
                n = split(tok, v, ".")
                maj = v[1] + 0
                min = (n >= 2 ? v[2] + 0 : 0)
                pat = (n >= 3 ? v[3] + 0 : 0)
            }
            printf "%05d.%05d.%05d.%d.%05d\t%s\n", maj, min, pat, stg, pre, p
        }' | sort -r | cut -f2-
    )"
    if [[ -n "${sorted_uv}" ]]; then
        while IFS= read -r uv_exe; do
            try_python "${uv_exe}" "$@" || true
        done <<< "${sorted_uv}"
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
