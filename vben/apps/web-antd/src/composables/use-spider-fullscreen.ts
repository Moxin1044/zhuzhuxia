/**
 * 全屏工具：对指定元素（或整页）进入/退出浏览器全屏，监听状态变化。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue';

export function useSpiderFullscreen() {
  const isFullscreen = ref(false);
  const activeElement = ref<Element | null>(null);

  function sync() {
    isFullscreen.value = Boolean(document.fullscreenElement);
    activeElement.value = document.fullscreenElement;
  }

  async function enter(el?: HTMLElement | null) {
    const node = el ?? document.documentElement;
    try {
      if (node.requestFullscreen) {
        await node.requestFullscreen();
      }
    } catch {
      /* 浏览器可能拒绝（非用户手势）或环境不支持 */
    }
    sync();
  }

  async function exit() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
    } catch {
      /* ignore */
    }
    sync();
  }

  async function toggle(el?: HTMLElement | null) {
    if (document.fullscreenElement) {
      await exit();
    } else {
      await enter(el);
    }
  }

  onMounted(() => document.addEventListener('fullscreenchange', sync));
  onBeforeUnmount(() => document.removeEventListener('fullscreenchange', sync));

  return { isFullscreen, activeElement, enter, exit, toggle };
}
