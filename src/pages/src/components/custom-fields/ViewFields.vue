<template>
  <div>
    <div
      class="details-content-item"
      v-for="(item, index) in extras"
      :key="index">
      <bk-overflow-title class="details-content-key" type="tips">{{ item.display_name }}：</bk-overflow-title>
      <bk-overflow-title class="details-content-value" type="tips">
        {{ getDisplayValue(item) }}
      </bk-overflow-title>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { ExtrasCustomFields } from '@/hooks';
import { useCustomFields } from '@/hooks';

interface Props {
  extras?: ExtrasCustomFields[]
}

withDefaults(defineProps<Props>(), {
  extras: () => [],
});

const { getDisplayValue } = useCustomFields();
</script>

<style lang="less" scoped>
@import url("@/css/viewUser.less");
</style>
<style  lang="less">
.details-content-key, .details-content-value {
  .text-ov {
    font-size: 14px;
  }
}
</style>

