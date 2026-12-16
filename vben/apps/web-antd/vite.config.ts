import { defineConfig } from '@vben/vite-config';

export default defineConfig(async () => {
  return {
    application: {},
    vite: {
      server: {
        // Windows 上编辑器/脚本的临时目录会导致 watcher EBUSY 崩溃，直接忽略
        watch: {
          ignored: ['**/.*.tmpdir/**', '**/*.tmp', '**/node_modules/**', '**/dist/**'],
        },
        proxy: {
          // Python 后端（FastAPI），保留 /api 前缀
          '/api': {
            changeOrigin: true,
            target: 'http://127.0.0.1:8000',
            ws: true,
          },
          '/ws': {
            changeOrigin: true,
            target: 'ws://127.0.0.1:8000',
            ws: true,
          },
        },
      },
    },
  };
});
