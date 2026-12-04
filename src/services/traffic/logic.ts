import type { TrafficLogic, TrafficVariable } from '@/domain/traffic';

export interface TrafficLogicRow extends TrafficLogic {
  key: string;
  variables: TrafficVariable[];
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** 把业务逻辑和变量合并成结果表行：逻辑在前，未匹配变量汇总在后。 */
export function buildLogicRows(
  variables: TrafficVariable[] | null,
  logic: TrafficLogic[] | null,
): TrafficLogicRow[] {
  const vars = variables ?? [];
  const logicRows = logic ?? [];
  const matched = new Set<string>();
  const varKey = (row: TrafficVariable) => `${row.unit}\u0000${row.name}`;
  const rows: TrafficLogicRow[] = logicRows.map((row, index) => {
    const unitVars = vars.filter((item) => item.unit === row.unit);
    const candidates = unitVars.length ? unitVars : vars;
    const text = `${row.condition} ${row.action} ${row.basis}`;
    const related = candidates.filter((item) => {
      if (!item.name) return false;
      try {
        return new RegExp(`\\b${escapeRegExp(item.name)}\\b`).test(text);
      } catch {
        return false;
      }
    });
    related.forEach((item) => matched.add(varKey(item)));
    return { ...row, key: `logic-${index}`, variables: related };
  });

  const unmatched = new Map<string, TrafficVariable[]>();
  for (const item of vars) {
    if (matched.has(varKey(item))) continue;
    const unit = item.unit || '未归属单元';
    const list = unmatched.get(unit) ?? [];
    list.push(item);
    unmatched.set(unit, list);
  }
  for (const [unit, items] of unmatched) {
    rows.push({
      key: `vars-${unit}`,
      unit,
      plc: logicRows.find((item) => item.unit === unit)?.plc,
      kind: logicRows.length ? '其他关键变量' : '关键变量',
      condition: '—',
      action: logicRows.length ? '未被具体业务规则直接引用' : '变量与值域',
      basis: '变量表',
      variables: items,
    });
  }
  return rows;
}
