<template>
  <bk-select
    :model-value="modelValue"
    multiple
    multiple-mode="tag"
    :clearable="false"
    :placeholder="$t('登录方式')"
    @change="(value: string[]) => emit('update:modelValue', value)"
  >
    <bk-option
      v-for="plugin in plugins"
      :key="plugin.id"
      v-bk-tooltips="{ content: tooltipOf(plugin.id), disabled: !tooltipOf(plugin.id), placement: 'right' }"
      :id="plugin.id"
      :name="plugin.name"
      :disabled="isDisabled(plugin.id)"
    />
  </bk-select>
</template>

<script setup lang="ts">
import { t } from '@/language/index';

interface IPlugin {
  id: string;
  name: string;
}

interface IProps {
  plugins: IPlugin[];
  /** 仅本地数据源可勾选账密登录 */
  isLocal: boolean;
  /** 本地数据源是否开启密码功能，未开启时账密登录勾选禁用 */
  localEnablePassword: boolean;
  /** 各插件认证源是否已创建，未创建时不可选 */
  existsMap: Record<string, boolean>;
  /** 登录方式勾选态，插件 id 数组 */
  modelValue: string[];
}

const props = defineProps<IProps>();
const emit = defineEmits<{
  'update:modelValue': [value: string[]];
}>();

const isDisabled = (pluginId: string) => {
  if (pluginId === 'local') return !props.isLocal || !props.localEnablePassword;
  return !props.existsMap[pluginId];
};

const tooltipOf = (pluginId: string) => {
  if (pluginId === 'local') {
    if (!props.isLocal) return t('仅本地数据源支持账密登录');
    if (!props.localEnablePassword) return t('本地数据源未开启密码功能');
    return '';
  }
  return props.existsMap[pluginId] ? '' : t('尚未创建该认证源，请前往登录设置创建');
};
</script>
