import { describe, expect, it } from 'vitest';
import { renderSegmentPreview } from '@/services/manual/preview';

describe('segment preview renderer', () => {
  it('renders markdown headings, tables and inline formatting', () => {
    const html = renderSegmentPreview([
      '# 1 总则',
      '',
      '### 1.1 目标',
      '',
      '这是**重点**。',
      '',
      '| 项目 | 内容 |',
      '| --- | --- |',
      '| 压力 | 23.7 |',
    ].join('\n'));

    expect(html).toContain('<h2>1 总则</h2>');
    expect(html).toContain('<h4>1.1 目标</h4>');
    expect(html).toContain('<strong>重点</strong>');
    expect(html).toContain('<table>');
    expect(html).toContain('<td>23.7</td>');
  });

  it('formats plain PDF text into headings, joined paragraphs and formulas', () => {
    const html = renderSegmentPreview([
      '10 锅炉热力学、事故报警与跳闸',
      '本章把锅炉热力学',
      '与物理过程公式集中在一处。',
      '10.1 热力学与物理过程公式',
      'd(main_steam_pressure)/dt = −0.28 × (压力 − 23.7)',
      '事故报警：|压力设定−压力| > 1.5 MPa。',
    ].join('\n'));

    expect(html).toContain('<h2>10 锅炉热力学、事故报警与跳闸</h2>');
    expect(html).toContain('<h3>10.1 热力学与物理过程公式</h3>');
    expect(html).toContain('本章把锅炉热力学与物理过程公式集中在一处。');
    expect(html).toContain('mp-preview-formula');
    expect(html).toContain('1.5 MPa');
  });

  it('renders blockquotes and escapes HTML', () => {
    const html = renderSegmentPreview([
      '> **注意**：水冷壁>475 °C、压力>28.3 MPa；<script>alert(1)</script>',
      '',
      '普通 <b>文本</b>',
    ].join('\n'));

    expect(html).toContain('<blockquote>');
    expect(html).toContain('&lt;script&gt;');
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;b&gt;');
  });
});
