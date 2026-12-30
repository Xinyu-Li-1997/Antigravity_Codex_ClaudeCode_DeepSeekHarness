#!/usr/bin/env bash
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
# 在 Linux 或 WSL 中自动定位独立 Python 3.14+ 并将参数传递给同目录 install.py。
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
CALLER_PWD="$(pwd -P 2>/dev/null || pwd)"
CALLER_LOGICAL_PWD="${PWD:-}"
export PYTHONDONTWRITEBYTECODE=1

is_under_dir() {
    local target="${1%/}"
    local base="${2%/}"
    [[ -n "${2}" ]] || return 1
    if [[ -z "${base}" ]]; then
        [[ "${1}" == /* ]] && return 0
        return 1
    fi
    [[ -z "${target}" ]] && target="/"
    [[ "${target}" == "${base}" || "${target}" == "${base}"/* ]]
}

is_safe_path_candidate() {
    local exe="$1"
    [[ -n "${exe}" && "${exe}" == /* && "${exe}" != //* ]] || return 1
    if is_under_dir "${exe}" "${CALLER_PWD}"; then
        return 1
    fi
    if [[ "${CALLER_LOGICAL_PWD}" == /* ]] && is_under_dir "${exe}" "${CALLER_LOGICAL_PWD}"; then
        return 1
    fi
    local exe_dir exe_norm resolved
    exe_dir="$(CDPATH= cd -- "$(dirname -- "${exe}")" 2>/dev/null && pwd -P)" || return 1
    exe_norm="${exe_dir%/}/$(basename -- "${exe}")"
    if is_under_dir "${exe_dir}" "${CALLER_PWD}" || is_under_dir "${exe_norm}" "${CALLER_PWD}"; then
        return 1
    fi
    resolved="$(readlink -f -- "${exe}" 2>/dev/null || printf '%s' "${exe_norm}")"
    if is_under_dir "${resolved}" "${CALLER_PWD}"; then
        return 1
    fi
    if [[ "${CALLER_LOGICAL_PWD}" == /* ]] && is_under_dir "${resolved}" "${CALLER_LOGICAL_PWD}"; then
        return 1
    fi
    return 0
}

try_python() {
    local exe="$1"
    shift
    [[ -n "${exe}" && "${exe}" == /* && "${exe}" != //* && -x "${exe}" && ! -d "${exe}" ]] || return 1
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
        exec "${exe}" -B -X utf8 "${SCRIPT_DIR}/install.py" "$@" 3<&-
    fi
    return 1
}

# 1. 优先检查用户态独立 Python 3.14（含 uv 安装目录，先按补丁号降序，同补丁号下正式版高于 rc、beta 与 alpha 预发布版）
try_python "${HOME}/.local/bin/python3.14" "$@" || true
shopt -s nullglob
uv_py_candidates=( "${HOME}"/.local/share/uv/python/cpython-3.14*/bin/python3.14 )
shopt -u nullglob
if (( ${#uv_py_candidates[@]} > 0 )); then
    sorted_uv="$(
        printf '%s\n' "${uv_py_candidates[@]}" | awk -v home_prefix="${HOME%/}/" '
        {
            p = $0
            maj = 0; min = 0; pat = 0; stg = 0; pre = 0
            rel = (home_prefix != "/" && index(p, home_prefix) == 1) ? substr(p, length(home_prefix) + 1) : p
            na = split(p, asegs, "/")
            nr = split(rel, rsegs, "/")
            seg = asegs[na]
            if (nr >= 3 && rsegs[nr - 1] == "bin" && rsegs[nr - 2] ~ /^cpython-[0-9]+\.[0-9]+/) {
                cand_idx = na - 2
                if (!(cand_idx == 3 && (asegs[2] == "home" || asegs[2] == "Users"))) {
                    seg = rsegs[nr - 2]
                }
            } else if (nr >= 2 && rsegs[nr - 1] ~ /^cpython-[0-9]+\.[0-9]+/) {
                cand_idx = na - 1
                if (!(cand_idx == 3 && (asegs[2] == "home" || asegs[2] == "Users"))) {
                    seg = rsegs[nr - 1]
                }
            }
            if (match(seg, /^(cpython-|python-?)[0-9]+\.[0-9]+(\.[0-9]+)?(((alpha|beta|rc|a|b)[0-9]+)|(-(alpha|beta|rc)[0-9]+))?($|[-+._])/)) {
                tok = substr(seg, RSTART, RLENGTH)
                sub(/^(cpython-|python-?)/, "", tok)
                sub(/[-+._]$/, "", tok)
                stg = 4
                if (match(tok, /-?(alpha|beta|rc|a|b)[0-9]+$/)) {
                    ptag = substr(tok, RSTART, RLENGTH)
                    tok = substr(tok, 1, RSTART - 1)
                    sub(/^-/, "", ptag)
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
        while IFS= read -r -u 3 uv_exe; do
            try_python "${uv_exe}" "$@" 3<&- || true
        done 3<<< "${sorted_uv}"
    fi
fi

# 2. 检查 PATH 中的 python3.14、python3 与 python（显式剔除相对路径及当前工作目录与其子目录下的候选）
for candidate in python3.14 python3 python; do
    candidates_out="$(type -ap "${candidate}" 2>/dev/null || true)"
    [[ -n "${candidates_out}" ]] || continue
    while IFS= read -r -u 3 executable; do
        is_safe_path_candidate "${executable}" || continue
        try_python "${executable}" "$@" 3<&- || true
    done 3<<< "${candidates_out}"
done

printf '%s\n' "[!] 错误：未找到可执行的 Python 3.14+。请运行 'uv python install 3.14' 后重试。" >&2
exit 1
