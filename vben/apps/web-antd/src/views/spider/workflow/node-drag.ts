import type { Point } from './edge-router';

/** Window 捕获监听确保鼠标离开节点或画布后仍可完成拖动和释放。 */
export function beginNodeDrag(event: PointerEvent, options: {
  position: Point;
  toCanvas: (event: PointerEvent) => Point;
  onStart: () => void;
  onMove: (position: Point) => void;
  onFinish: (moved: boolean) => void;
}): () => void {
  const origin = options.toCanvas(event);
  const offset = { x: origin.x - options.position.x, y: origin.y - options.position.y };
  let active = true;
  let started = false;
  let moved = false;

  const finish = (e?: PointerEvent) => {
    if (!active || e && e.pointerId !== event.pointerId) return;
    active = false;
    window.removeEventListener('pointermove', move, true);
    window.removeEventListener('pointerup', finish, true);
    window.removeEventListener('pointercancel', finish, true);
    window.removeEventListener('blur', cancel);
    options.onFinish(moved);
  };
  const cancel = () => finish();
  const move = (e: PointerEvent) => {
    if (!active || e.pointerId !== event.pointerId) return;
    if ((e.buttons & 1) === 0) return finish(e);
    if (!started) {
      if (Math.hypot(e.clientX - event.clientX, e.clientY - event.clientY) < 4) return;
      started = true;
      options.onStart();
    }
    e.preventDefault();
    const point = options.toCanvas(e);
    options.onMove({
      x: Math.max(0, Math.round(point.x - offset.x)),
      y: Math.max(0, Math.round(point.y - offset.y)),
    });
    moved = true;
  };
  window.addEventListener('pointermove', move, true);
  window.addEventListener('pointerup', finish, true);
  window.addEventListener('pointercancel', finish, true);
  window.addEventListener('blur', cancel);
  return cancel;
}
