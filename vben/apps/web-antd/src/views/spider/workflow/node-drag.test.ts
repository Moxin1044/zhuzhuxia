import { afterEach, describe, expect, it, vi } from 'vitest';

import { beginNodeDrag } from './node-drag';

let cancel: (() => void) | undefined;
afterEach(() => cancel?.());

function pointer(type: string, x: number, y: number, buttons = 1, pointerId = 1) {
  return new PointerEvent(type, { clientX: x, clientY: y, buttons, pointerId, cancelable: true });
}

function setup(scale = 1) {
  const onStart = vi.fn();
  const onMove = vi.fn();
  const onFinish = vi.fn();
  cancel = beginNodeDrag(pointer('pointerdown', 100, 100), {
    position: { x: 20, y: 30 },
    toCanvas: (event) => ({ x: event.clientX / scale, y: event.clientY / scale }),
    onStart, onMove, onFinish,
  });
  return { onStart, onMove, onFinish };
}

describe('node mouse dragging', () => {
  it('starts on immediate movement without a hold delay', () => {
    const handlers = setup();
    window.dispatchEvent(pointer('pointermove', 140, 150));
    expect(handlers.onStart).toHaveBeenCalledOnce();
    expect(handlers.onMove).toHaveBeenCalledWith({ x: 60, y: 80 });
    window.dispatchEvent(pointer('pointerup', 140, 150, 0));
    expect(handlers.onFinish).toHaveBeenCalledWith(true);
  });

  it('keeps small click jitter from moving the node', () => {
    const handlers = setup();
    window.dispatchEvent(pointer('pointermove', 101, 102));
    window.dispatchEvent(pointer('pointerup', 101, 102, 0));
    expect(handlers.onStart).not.toHaveBeenCalled();
    expect(handlers.onMove).not.toHaveBeenCalled();
    expect(handlers.onFinish).toHaveBeenCalledWith(false);
  });

  it('converts movement at canvas zoom and preserves the grab offset', () => {
    const handlers = setup(0.5);
    window.dispatchEvent(pointer('pointermove', 120, 125));
    expect(handlers.onMove).toHaveBeenCalledWith({ x: 60, y: 80 });
  });

  it('ignores another pointer and cleans listeners after release outside the node', () => {
    const handlers = setup();
    window.dispatchEvent(pointer('pointermove', 140, 150, 1, 2));
    window.dispatchEvent(pointer('pointerup', 140, 150, 0, 2));
    expect(handlers.onFinish).not.toHaveBeenCalled();
    window.dispatchEvent(pointer('pointermove', 1000, 1000));
    window.dispatchEvent(pointer('pointerup', 1000, 1000, 0));
    window.dispatchEvent(pointer('pointermove', 1200, 1200));
    expect(handlers.onMove).toHaveBeenCalledTimes(1);
    expect(handlers.onFinish).toHaveBeenCalledOnce();
  });

  it.each(['pointercancel', 'blur', 'lost-buttons'])('cleans up after %s', (reason) => {
    const handlers = setup();
    window.dispatchEvent(pointer('pointermove', 140, 150));
    if (reason === 'blur') window.dispatchEvent(new Event('blur'));
    else if (reason === 'lost-buttons') window.dispatchEvent(pointer('pointermove', 150, 150, 0));
    else window.dispatchEvent(pointer('pointercancel', 140, 150, 0));
    window.dispatchEvent(pointer('pointermove', 200, 200));
    expect(handlers.onMove).toHaveBeenCalledTimes(1);
    expect(handlers.onFinish).toHaveBeenCalledOnce();
  });
});
