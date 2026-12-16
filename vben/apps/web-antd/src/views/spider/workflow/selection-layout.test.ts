import { describe, expect, it } from 'vitest';

import { nodesInBox, selectionLayout } from './selection-layout';
import type { AlignAction } from './selection-layout';

const nodes = [
  { id: 'a', position: { x: 10, y: 20 }, width: 100, height: 40 },
  { id: 'b', position: { x: 240, y: 180 }, width: 60, height: 80 },
  { id: 'c', position: { x: 600, y: 500 }, width: 80, height: 60 },
];

describe('selection alignment and distribution', () => {
  it.each(['left', 'right', 'top', 'bottom', 'center-x', 'center-y'] as AlignAction[])('aligns %s with different node sizes', action => {
    const result = selectionLayout(nodes, action);
    const values = nodes.map(n => {
      const p = result.get(n.id)!;
      if (action === 'left') return p.x;
      if (action === 'right') return p.x + n.width;
      if (action === 'top') return p.y;
      if (action === 'bottom') return p.y + n.height;
      if (action === 'center-x') return p.x + n.width / 2;
      return p.y + n.height / 2;
    });
    expect(new Set(values).size).toBe(1);
    expect(nodes[0]!.position).toEqual({ x: 10, y: 20 });
  });

  it.each(['distribute-x', 'distribute-y'] as AlignAction[])('distributes %s using equal edge gaps and preserves endpoints', action => {
    const result = selectionLayout([nodes[2]!, nodes[0]!, nodes[1]!], action);
    const axis = action === 'distribute-x' ? 'x' : 'y';
    const size = action === 'distribute-x' ? 'width' : 'height';
    const firstGap = result.get('b')![axis] - result.get('a')![axis] - nodes[0]![size];
    const secondGap = result.get('c')![axis] - result.get('b')![axis] - nodes[1]![size];
    expect(firstGap).toBeCloseTo(secondGap);
    expect(result.get('a')).toEqual(nodes[0]!.position);
    expect(result.get('c')).toEqual(nodes[2]!.position);
  });

  it('requires two nodes to align and three to distribute', () => {
    expect(selectionLayout(nodes.slice(0, 1), 'left').size).toBe(0);
    expect(selectionLayout(nodes.slice(0, 2), 'distribute-x').size).toBe(0);
  });

  it('selects intersecting nodes in either drag direction', () => {
    expect(nodesInBox(nodes, { x: 0, y: 0 }, { x: 260, y: 200 })).toEqual(['a', 'b']);
    expect(nodesInBox(nodes, { x: 260, y: 200 }, { x: 0, y: 0 })).toEqual(['a', 'b']);
    expect(nodesInBox(nodes, { x: 800, y: 800 }, { x: 900, y: 900 })).toEqual([]);
  });
});
