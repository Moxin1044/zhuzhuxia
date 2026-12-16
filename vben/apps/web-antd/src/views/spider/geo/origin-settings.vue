<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue';
import { Button, Input, InputNumber, message } from 'ant-design-vue';
import { geoApi } from './api';
const emit = defineEmits(['saved']);
const origin = reactive({ name: '北京', latitude: 39.9041666667, longitude: 116.4075 });
const loading = ref(false);
const ready = ref(false);
onMounted(async () => {
  try { Object.assign(origin, await geoApi.origin()); ready.value = true; }
  catch { message.error('起点读取失败，请刷新后再试'); }
});
async function save() {
  if (!origin.name.trim() || !Number.isFinite(origin.latitude) || !Number.isFinite(origin.longitude) ||
      Math.abs(origin.latitude) > 90 || Math.abs(origin.longitude) > 180) {
    message.warning('请填写名称和有效的十进制度经纬度'); return;
  }
  loading.value = true;
  try { await geoApi.saveOrigin(origin); message.success('地理起点已保存到当前账号'); emit('saved'); }
  finally { loading.value = false; }
}
</script>
<template>
  <div class="origin-form">
    <label>位置名称<Input v-model:value="origin.name" :maxlength="80" placeholder="北京" /></label>
    <label>纬度（北纬为正）<InputNumber v-model:value="origin.latitude" :min="-90" :max="90" :precision="6" style="width: 100%" /></label>
    <label>经度（东经为正）<InputNumber v-model:value="origin.longitude" :min="-180" :max="180" :precision="6" style="width: 100%" /></label>
    <p>默认北京 39°54′15″N，116°24′27″E。起点仅用于可视化，不改变实际出口 IP；仅影响当前用户。</p>
    <Button type="primary" :loading="loading" :disabled="!ready" @click="save">保存地理起点</Button>
  </div>
</template>
<style scoped>
.origin-form { display: grid; gap: 14px; }
label { display: grid; gap: 6px; }
p { color: var(--sp-muted); font-size: 12px; line-height: 1.8; }
</style>
