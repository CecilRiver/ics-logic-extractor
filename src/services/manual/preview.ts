/**
 * 把分段原文渲染成便于阅读的 HTML。
 *
 * 分段文本可能来自 PDF（纯文本、每行一个视觉行）或 Markdown（带标题/表格语法），
 * 这里做一个安全的轻量渲染：只输出我们自己生成的标签，所有原文先转义，
 * 不执行文档里的任何 HTML。
 */

const ESCAPE: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

export function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => ESCAPE[char] ?? char);
}

function inline(value: string): string {
  let out = escapeHtml(value.trim());
  const codes: string[] = [];
  out = out.replace(/`([^`]+)`/g, (_match, code: string) => {
    codes.push(code);
    return `\u0000${codes.length - 1}\u0000`;
  });
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/\u0000(\d+)\u0000/g, (_match, index: string) => `<code>${codes[Number(index)] ?? ''}</code>`);
  return out;
}

function joinChunk(left: string, right: string): string {
  if (!left) return right;
  if (!right) return left;
  const prev = left[left.length - 1] ?? '';
  const next = right[0] ?? '';
  if (/[A-Za-z0-9]/.test(prev) && /[A-Za-z0-9]/.test(next)) return `${left} ${right}`;
  return `${left}${right}`;
}

const MARKDOWN_HEADING = /^(#{1,6})\s+(.*)$/;
const NUMBERED_HEADING = /^(\d+(?:\.\d+){0,3})\s+(\S.*)$/;
const LIST_ITEM = /^\s*(?:(\d+)[.、]|[-*+•·])\s+(.+)$/;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_SEPARATOR = /^\s*\|?[\s:|-]+\|?\s*$/;
const FENCE = /^\s*```/;
const BLOCKQUOTE = /^\s*>\s?/;
const DOUBLE_SPACE = /\S {2,}\S/;
const FORMULA = /(?:d\([A-Za-z_]\w*\)\/dt|trip_any|trip_type|Q_in|Q_out|η_b|R_wc|feedwater_target|main_steam_target|load_target|dx\/dt)/;

function numberedHeading(line: string): { level: number; title: string } | null {
  const match = line.match(NUMBERED_HEADING);
  if (!match) return null;
  const title = `${match[1]} ${match[2].trim()}`;
  if (!/[一-龥]/.test(title)) return null;
  if (title.length > 60 || /[。；：，]$/.test(title)) return null;
  const level = Math.min(5, match[1].split('.').length + 1);
  return { level, title };
}

function isSpecial(line: string): boolean {
  return (
    FENCE.test(line)
    || MARKDOWN_HEADING.test(line)
    || TABLE_ROW.test(line)
    || LIST_ITEM.test(line)
    || BLOCKQUOTE.test(line)
    || DOUBLE_SPACE.test(line)
    || FORMULA.test(line)
    || numberedHeading(line) !== null
  );
}

function parseTableRow(line: string): string[] {
  const prepared = line.trim().replace(/\\\|/g, '\u0001').replace(/^\|/, '').replace(/\|$/, '');
  return prepared.split('|').map((cell) => cell.replace(/\u0001/g, '|').trim());
}

function renderTable(lines: string[]): string {
  if (lines.length < 2 || !TABLE_SEPARATOR.test(lines[1]) || !lines[1].includes('-')) {
    return `<p>${inline(lines.join(' '))}</p>`;
  }
  const header = parseTableRow(lines[0]);
  const rows = lines.slice(2).map(parseTableRow);
  const head = header.map((cell) => `<th>${inline(cell)}</th>`).join('');
  const body = rows
    .map((row) => `<tr>${row.map((cell) => `<td>${inline(cell)}</td>`).join('')}</tr>`)
    .join('');
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

export function renderSegmentPreview(text: string): string {
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  const html: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }

    if (FENCE.test(line)) {
      i += 1;
      const code: string[] = [];
      while (i < lines.length && !FENCE.test(lines[i])) {
        code.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      html.push(`<pre><code>${escapeHtml(code.join('\n'))}</code></pre>`);
      continue;
    }

    const mdHeading = line.match(MARKDOWN_HEADING);
    if (mdHeading) {
      const level = Math.min(5, mdHeading[1].length + 1);
      html.push(`<h${level}>${inline(mdHeading[2])}</h${level}>`);
      i += 1;
      continue;
    }

    if (TABLE_ROW.test(line)) {
      const table: string[] = [];
      while (i < lines.length && TABLE_ROW.test(lines[i])) {
        table.push(lines[i]);
        i += 1;
      }
      html.push(renderTable(table));
      continue;
    }

    const heading = numberedHeading(line);
    if (heading) {
      html.push(`<h${heading.level}>${inline(heading.title)}</h${heading.level}>`);
      i += 1;
      continue;
    }

    if (LIST_ITEM.test(line)) {
      const ordered = /^\s*\d+[.、]/.test(line);
      const items: string[] = [];
      while (i < lines.length) {
        const match = lines[i].match(LIST_ITEM);
        if (!match) break;
        const item = match[2];
        items.push(
          FORMULA.test(item)
            ? `<li><span class="mp-preview-formula">${inline(item)}</span></li>`
            : `<li>${inline(item)}</li>`,
        );
        i += 1;
      }
      const tag = ordered ? 'ol' : 'ul';
      html.push(`<${tag}>${items.join('')}</${tag}>`);
      continue;
    }

    if (BLOCKQUOTE.test(line)) {
      const quote: string[] = [];
      while (i < lines.length && BLOCKQUOTE.test(lines[i])) {
        quote.push(lines[i].replace(BLOCKQUOTE, ''));
        i += 1;
      }
      const text = quote.reduce((left, right) => joinChunk(left, right), '');
      html.push(`<blockquote><p>${inline(text)}</p></blockquote>`);
      continue;
    }

    if (DOUBLE_SPACE.test(line)) {
      const block: string[] = [];
      while (i < lines.length && lines[i].trim() && (DOUBLE_SPACE.test(lines[i]) || /^\s{2,}/.test(lines[i]))) {
        block.push(lines[i]);
        i += 1;
      }
      html.push(`<pre class="mp-preview-table">${escapeHtml(block.join('\n'))}</pre>`);
      continue;
    }

    if (FORMULA.test(line)) {
      if (line.trim().startsWith('-') || line.trim().startsWith('•')) {
        html.push(`<div class="mp-preview-formula">${inline(line.replace(/^\s*[-•]\s*/, ''))}</div>`);
      } else {
        html.push(`<div class="mp-preview-formula">${inline(line)}</div>`);
      }
      i += 1;
      continue;
    }

    const paragraph: string[] = [];
    while (i < lines.length && lines[i].trim() && !isSpecial(lines[i])) {
      paragraph.push(lines[i].trim());
      i += 1;
    }
    if (paragraph.length) {
      html.push(`<p>${inline(paragraph.reduce((left, right) => joinChunk(left, right), ''))}</p>`);
    } else {
      // 防御性兜底：始终推进，避免死循环。
      html.push(`<p>${inline(line)}</p>`);
      i += 1;
    }
  }

  return html.join('\n');
}
