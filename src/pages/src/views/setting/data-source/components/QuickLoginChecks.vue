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
      :disabled="isDisabled(plugin.id) || isLocked(plugin.id)"
    />
    <template #tagRender="item">
      <span :class="{ 'is-locked-tag': isLocked(item.value) }">{{ nameOf(item.value) }}</span>
    </template>
  </bk-select>
</template>

<script setup lang="ts">
import { IDP_PLUGIN } from '@/common/constant';
import { t } from '@/language/index';

interface IPlugin {
  id: string;
  name: string;
}

interface IProps {
  plugins: IPlugin[];
  /** 仅本地数据源可选择账密登录 */
  isLocal: boolean;
  /** 本地数据源是否开启密码功能，未开启时账密登录不可选 */
  localEnablePassword: boolean;
  /** 各插件认证源是否已创建，未创建时不可选 */
  existsMap: Record<string, boolean>;
  /** 登录方式选中态，插件 id 数组 */
  modelValue: string[];
  /** 不可移除的插件：该认证源仅对当前数据源生效，移除后规则会为空 */
  lockedIds?: string[];
}

const props = defineProps<IProps>();
const emit = defineEmits<{
  'update:modelValue': [value: string[]];
}>();

const lockedTip = t('不允许移除：该认证源只剩当前数据源，移除后将没有可用的数据源');

const isLocked = (pluginId: string) => (props.lockedIds ?? []).includes(pluginId);

const isDisabled = (pluginId: string) => {
  if (pluginId === IDP_PLUGIN.LOCAL) return !props.isLocal || !props.localEnablePassword;
  return !props.existsMap[pluginId];
};

const nameOf = (pluginId: string) => props.plugins.find(plugin => plugin.id === pluginId)?.name ?? pluginId;

const tooltipOf = (pluginId: string) => {
  if (isLocked(pluginId)) return lockedTip;
  if (pluginId === IDP_PLUGIN.LOCAL) {
    if (!props.isLocal) return t('仅本地数据源支持账密登录');
    if (!props.localEnablePassword) return t('本地数据源未开启密码功能');
    return '';
  }
  return props.existsMap[pluginId] ? '' : t('尚未创建该认证源，请前往登录设置创建');
};
</script>

<style lang="less" scoped>
// bk-select 的 tag 固定 closable，锁定项靠内容上的标记隐藏外层关闭图标（关闭图标带内联 display，需 !important）
:deep(.bk-tag-closable:has(.is-locked-tag)) .bk-tag-close {
  display: none !important;
}

.is-locked-tag {
  cursor: not-allowed;
}
</style>
