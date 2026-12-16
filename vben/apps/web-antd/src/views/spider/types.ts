/** 蛛网节点类型（组件与页面共用，避免在 <script setup> 内使用 export） */
export interface WebNode {
  id: string;
  label: string;
  status?: 'error' | 'idle' | 'pending' | 'running' | 'success';
  value?: number | string;
}
