"""从 ST 源码中归纳业务逻辑规则。

不做语法树级编译，只识别 IF / CASE / FOR / WHILE、赋值和功能块调用，
把同一分支下的多个动作合并成一条规则，避免逐行翻译源码。

输出规则是「触发条件 → 执行动作」的高层摘要，供页面展示和人工复核。
"""

from __future__ import annotations

import re

IF_RE = re.compile(r"^\s*IF\s+(.+?)\s+THEN\b", re.I)
ELSIF_RE = re.compile(r"^\s*ELSIF\s+(.+?)\s+THEN\b", re.I)
ELSE_RE = re.compile(r"^\s*ELSE\b", re.I)
END_IF_RE = re.compile(r"^\s*END_IF\b", re.I)
CASE_RE = re.compile(r"^\s*CASE\s+(.+?)\s+OF\b", re.I)
END_CASE_RE = re.compile(r"^\s*END_CASE\b", re.I)
LOOP_RE = re.compile(r"^\s*(FOR|WHILE)\s+(.+?)\s+DO\b", re.I)
END_LOOP_RE = re.compile(r"^\s*END_(FOR|WHILE)\b", re.I)
ASSIGN_RE = re.compile(r"^\s*([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*:=\s*(.+?);?\s*$")
CALL_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*\((.*)\)\s*;?\s*$")

TIMER_RE = re.compile(r"(?<![A-Za-z])(TON|TOF|TP|CTU|CTD|R_TRIG|F_TRIG)", re.I)
CONTROL_RE = re.compile(r"(PID|Controller|Regulator|Filter|Limiter|Valve|Pump|Motor|Loop)", re.I)
COMPARE_RE = re.compile(r"<=|>=|<>|(?<![<>=:])=(?!=)|(?<![<\w])<(?![=>])|(?<![>\w])>(?!=)")
LOGICAL_RE = re.compile(r"\b(AND|OR|NOT|TRUE|FALSE)\b", re.I)
ALARM_RE = re.compile(r"(Alarm|Warn|Fault|Trip|Limit)", re.I)
INIT_RE = re.compile(r"(Reset|Init|State|Start|Stop|Enable|Mode)", re.I)
OUTPUT_RE = re.compile(r"(Output|Cmd|Command|Rate|Setpoint|Feed|Speed|Flow|Pressure|Temp|Valve)", re.I)
CONFIG_NAMES = {"PV", "SP", "CP", "TI", "TD", "OC", "TS", "ALPHA"}

SKIP_RE = re.compile(
    r"^(VAR(?:_INPUT|_OUTPUT|_IN_OUT)?|END_VAR|FUNCTION_BLOCK|END_FUNCTION_BLOCK|"
    r"PROGRAM|END_PROGRAM|TYPE|END_TYPE)\b",
    re.I,
)


def _clean(line: str) -> str:
    line = re.sub(r"\(\*.*?\*\)", "", line)
    line = re.sub(r"//.*$", "", line)
    return line.strip()


def _short(value: str, limit: int = 90) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _assignment(line: str) -> tuple[str, str] | None:
    match = ASSIGN_RE.match(line)
    if not match:
        return None
    # 功能块参数列表里的 `Name := Value,` 不是独立业务动作。
    if line.rstrip().endswith(",") and ";" not in line:
        return None
    left = match.group(1)
    right = match.group(2).rstrip(";,").strip()
    target = left.split(".")[-1]
    upper = target.upper()

    if (COMPARE_RE.search(right) or LOGICAL_RE.search(right)) and not (
        "TRUE" in right.upper() or "FALSE" in right.upper()
    ):
        category = "alarm" if ALARM_RE.search(target) else "assign"
        return category, f"判断 {left}：{_short(right)}"
    if ALARM_RE.search(target):
        return "alarm", f"更新报警 {left} := {_short(right)}"
    if INIT_RE.search(target):
        return "init", f"初始化/复位 {left} := {_short(right)}"
    if OUTPUT_RE.search(target) and ("." in right or "(" in right):
        return "output", f"输出映射 {left} ← {_short(right)}"
    if upper in CONFIG_NAMES:
        return "config", f"配置 {left} := {_short(right)}"
    if OUTPUT_RE.search(target):
        return "output", f"更新输出 {left} := {_short(right)}"
    return "assign", f"{left} := {_short(right)}"


def _call(line: str) -> tuple[str, str] | None:
    match = CALL_RE.match(line)
    if not match:
        return None
    name, args = match.group(1), match.group(2)
    if SKIP_RE.match(name):
        return None
    if TIMER_RE.search(name) or TIMER_RE.search(args):
        category, label = "call_timer", "定时/计数"
    elif CONTROL_RE.search(name):
        category, label = "call_control", "控制器"
    else:
        category, label = "call", "功能块"
    suffix = f"（{_short(args, 60)}）" if args.strip() else ""
    return category, f"调用{label} {name}{suffix}"


def _summarize_actions(actions: list[dict]) -> tuple[str, list[str]]:
    summaries: list[str] = []
    for item in actions:
        if item["summary"] not in summaries:
            summaries.append(item["summary"])
    text = "；".join(summaries[:4])
    if len(summaries) > 4:
        text += f"；等 {len(summaries)} 项"
    return text, [item["basis"] for item in actions]


def _add_rule(rows: list[dict], *, unit: str, plc: str, kind: str, condition: str,
              actions: list[dict], basis: str, line_no: int, confidence: int) -> None:
    if not actions:
        return
    action, action_basis = _summarize_actions(actions)
    basis_parts = [basis]
    if action_basis and action_basis[0] not in basis:
        basis_parts.append(action_basis[0])
    row = {
        "unit": unit,
        "plc": plc,
        "kind": kind,
        "condition": _short(condition, 120),
        "action": _short(action, 240),
        "basis": _short("；".join(basis_parts), 240),
        "confidence": confidence,
        "_line": line_no,
    }
    if not any(
        existing["kind"] == kind
        and existing["condition"] == row["condition"]
        and existing["action"] == row["action"]
        for existing in rows
    ):
        rows.append(row)


def _finalize(rows: list[dict], unit: str, plc: str, stack: list[dict]) -> None:
    if not stack:
        return
    frame = stack[-1]
    condition = " AND ".join(str(item["condition"]) for item in stack)
    if frame["kind"] == "CASE":
        kind = "多分支控制"
    elif frame["kind"] == "LOOP":
        kind = "循环控制"
    elif frame.get("branch_else"):
        kind = "分支控制"
    else:
        kind = "条件控制"
    _add_rule(
        rows, unit=unit, plc=plc, kind=kind, condition=condition,
        actions=frame["actions"], basis=frame["basis"],
        line_no=frame["start"], confidence=90,
    )


GROUP_META = {
    "init": ("初始化与复位", 84),
    "alarm": ("报警与联锁", 86),
    "output": ("控制输出映射", 84),
    "config": ("控制器参数配置", 82),
    "call_timer": ("定时与计数", 80),
    "call_control": ("控制器调用", 80),
    "call": ("功能块调用", 76),
    "assign": ("周期赋值", 78),
}


def extract(text: str, unit: str = "", plc: str = "", limit: int = 40) -> list[dict]:
    rows: list[dict] = []
    stack: list[dict] = []
    top_actions: list[dict] = []
    line_no = 0

    for raw in text.splitlines():
        line_no += 1
        line = _clean(raw)
        if not line or SKIP_RE.match(line):
            continue

        match = IF_RE.match(line)
        if match:
            stack.append({
                "kind": "IF", "condition": match.group(1), "actions": [],
                "start": line_no, "basis": line, "branch_else": False,
            })
            continue

        match = ELSIF_RE.match(line)
        if match:
            _finalize(rows, unit, plc, stack)
            if stack and stack[-1]["kind"] == "IF":
                stack[-1].update(condition=match.group(1), actions=[], branch_else=False)
            continue

        if ELSE_RE.match(line):
            _finalize(rows, unit, plc, stack)
            if stack and stack[-1]["kind"] == "IF":
                previous = stack[-1]["condition"]
                stack[-1].update(
                    condition=f"否则（{previous} 不成立）", actions=[], branch_else=True,
                )
            continue

        if END_IF_RE.match(line):
            _finalize(rows, unit, plc, stack)
            if stack and stack[-1]["kind"] == "IF":
                stack.pop()
            continue

        match = CASE_RE.match(line)
        if match:
            stack.append({
                "kind": "CASE", "condition": f"CASE {match.group(1)}", "actions": [],
                "start": line_no, "basis": line, "branch_else": False,
            })
            continue

        if END_CASE_RE.match(line):
            _finalize(rows, unit, plc, stack)
            if stack and stack[-1]["kind"] == "CASE":
                stack.pop()
            continue

        match = LOOP_RE.match(line)
        if match:
            stack.append({
                "kind": "LOOP", "condition": f"{match.group(1).upper()} {match.group(2)}",
                "actions": [], "start": line_no, "basis": line, "branch_else": False,
            })
            continue

        if END_LOOP_RE.match(line):
            _finalize(rows, unit, plc, stack)
            if stack and stack[-1]["kind"] == "LOOP":
                stack.pop()
            continue

        assignment = _assignment(line)
        call = _call(line) if assignment is None else None
        if assignment or call:
            category, summary = assignment or call  # type: ignore[misc]
            item = {"category": category, "summary": summary, "basis": line, "line": line_no}
            if stack:
                stack[-1]["actions"].append(item)
            else:
                top_actions.append(item)
            continue

    while stack:
        _finalize(rows, unit, plc, stack)
        stack.pop()

    groups: dict[str, list[dict]] = {}
    for item in top_actions:
        groups.setdefault(item["category"], []).append(item)
    for category, items in groups.items():
        kind, confidence = GROUP_META.get(category, ("周期赋值", 78))
        _add_rule(
            rows, unit=unit, plc=plc, kind=kind, condition="每个扫描周期",
            actions=items, basis=items[0]["basis"],
            line_no=items[0]["line"], confidence=confidence,
        )

    rows.sort(key=lambda item: item["_line"])
    for item in rows:
        item.pop("_line", None)
    return rows[:limit]
