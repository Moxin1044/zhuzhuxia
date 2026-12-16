export interface LayoutNode {
  id: string;
  position?: { x: number; y: number };
  width?: number;
  height?: number;
}

export type AlignAction = 'left' | 'center-x' | 'right' | 'top' | 'center-y' | 'bottom' | 'distribute-x' | 'distribute-y';

/** 对齐以选区包围盒为基准；分布保持两端节点不动，均分节点间空隙。 */
export function selectionLayout(nodes: LayoutNode[], action: AlignAction, width = 208, height = 88) {
  const result = new Map<string, { x: number; y: number }>();
  if (nodes.length < (action.startsWith('distribute') ? 3 : 2)) return result;
  const horizontal = ['left', 'center-x', 'right', 'distribute-x'].includes(action);
  const axis = horizontal ? 'x' : 'y';
  const size = (n: LayoutNode) => horizontal ? n.width ?? width : n.height ?? height;
  const start = (n: LayoutNode) => n.position?.[axis] ?? 0;
  const min = Math.min(...nodes.map(start));
  const max = Math.max(...nodes.map(n => start(n) + size(n)));
  if (action.startsWith('distribute')) {
    const sorted = [...nodes].sort((a, b) => start(a) - start(b));
    const gap = (max - min - nodes.reduce((sum, n) => sum + size(n), 0)) / (nodes.length - 1);
    let cursor = min;
    sorted.forEach(n => {
      result.set(n.id, { x: n.position?.x ?? 0, y: n.position?.y ?? 0, [axis]: cursor });
      cursor += size(n) + gap;
    });
  } else {
    nodes.forEach(n => {
      const value = action === 'left' || action === 'top' ? min
        : action === 'right' || action === 'bottom' ? max - size(n)
        : (min + max - size(n)) / 2;
      result.set(n.id, { x: n.position?.x ?? 0, y: n.position?.y ?? 0, [axis]: value });
    });
  }
  return result;
}

export function nodesInBox(nodes: LayoutNode[], a: { x: number; y: number }, b: { x: number; y: number }, width = 208, height = 88) {
  const left = Math.min(a.x, b.x), right = Math.max(a.x, b.x);
  const top = Math.min(a.y, b.y), bottom = Math.max(a.y, b.y);
  return nodes.filter(n => {
    const x = n.position?.x ?? 0, y = n.position?.y ?? 0;
    return x <= right && x + (n.width ?? width) >= left && y <= bottom && y + (n.height ?? height) >= top;
  }).map(n => n.id);
}
