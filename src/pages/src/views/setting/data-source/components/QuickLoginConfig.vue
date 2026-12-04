<template>
  <!-- page：成功页，勾选区在表单外；dialog：弹窗，勾选区是表单里的「登录方式」项 -->
  <div class="quick-login-config" :class="{ 'is-page': layout === 'page' }">
    <template v-if="layout === 'page'">
      <bk-form ref="formRef" form-type="vertical" :model="formData">
        <bk-form-item class="match-label-item" :label="$t('登录方式')">
          <QuickLoginChecks
            v-if="detailsLoaded"
            v-model="checked"
            :plugins="idpPlugins"
            :is-local="props.isLocal"
            :local-enable-password="localEnablePassword"
            :exists-map="pluginExists"
          />
        </bk-form-item>
        <template v-if="matchPlugins.length">
          <bk-form-item class="!mt-[16px] !mb-[12px] match-label-item" :label="$t('登录认证匹配')" required />
          <DataSourceMatchCard
            v-for="(plugin, index) in matchPlugins"
            :key="plugin.id"
            :data-source-id="props.dataSourceId"
            :data-source-name="plugin.name"
            :rule-index="index"
            :field-compare-rules="formData.data_source_match_rules[index].field_compare_rules"
            :field-options="fieldOptions"
            show-header
            @remove="removeMatch(plugin.id)"
            @add="(i) => addItem(index, i)"
            @delete="(i) => deleteItem(index, i)"
            @change="handleChange"
          />
        </template>
      </bk-form>
    </template>
    <template v-else>
      <bk-form ref="formRef" form-type="vertical" :model="formData">
        <bk-form-item :label="$t('登录方式')">
          <QuickLoginChecks
            v-if="detailsLoaded"
            v-model="checked"
            :plugins="idpPlugins"
            :is-local="props.isLocal"
            :local-enable-password="localEnablePassword"
            :exists-map="pluginExists"
          />
        </bk-form-item>
        <template v-if="matchPlugins.length">
          <!-- 登录认证匹配标签与卡片保持平级：bkui 的 required 星号是后代选择器，嵌套会渗透给卡片内的字段标签 -->
          <bk-form-item class="!mt-[16px] !mb-[12px]" :label="$t('登录认证匹配')" required />
          <div class="login-match-list">
            <DataSourceMatchCard
              v-for="(plugin, index) in matchPlugins"
              :key="plugin.id"
              :data-source-id="props.dataSourceId"
              :data-source-name="plugin.name"
              :rule-index="index"
              :field-compare-rules="formData.data_source_match_rules[index].field_compare_rules"
              :field-options="fieldOptions"
              show-header
              @remove="removeMatch(plugin.id)"
              @add="(i) => addItem(index, i)"
              @delete="(i) => deleteItem(index, i)"
              @change="handleChange"
            />
          </div>
        </template>
      </bk-form>
    </template>
  </div>
</template>

<script setup lang="ts">
import { Message } from 'bkui-vue';
import { computed, onMounted, ref, watch } from 'vue';

import DataSourceMatchCard from '../../auth-config/DataSourceMatchCard.vue';

import QuickLoginChecks from './QuickLoginChecks.vue';

import { useCustomPlugin } from '@/hooks';
import { useIdpFields } from '@/hooks/useIdpFields';
import { getDataSourceDetails, getIdps, getIdpsDetails, getIdpsPlugins, postIdps, putIdps } from '@/http';
import type { LocalDataSourcePluginConfig } from '@/http/types/dataSourceFiles';
import { t } from '@/language/index';

interface IMatchRule {
  data_source_id: number;
  field_compare_rules: { source_field: string; target_field: string }[];
}

interface IIdpDetail {
  id: string;
  name: string;
  status: string;
  plugin_config: Record<string, unknown>;
  data_source_match_rules: IMatchRule[];
}

interface IProps {
  dataSourceId: number;
  /** 仅本地数据源可勾选账密登录 */
  isLocal: boolean;
  dataSourceName?: string;
  /** 成功页只加不减，不启用移除 */
  enableRemove?: boolean;
  /** page：挂载即加载；dialog：首次打开加载，之后每次打开仅重建勾选态 */
  layout?: 'page' | 'dialog';
  /** dialog 布局用于触发首次加载 */
  visible?: boolean;
}

const props = withDefaults(defineProps<IProps>(), {
  dataSourceName: '',
  enableRemove: false,
  layout: 'page',
  visible: false,
});
const emit = defineEmits<{
  loading: [];
  ready: [];
}>();

const formRef = ref();
const detailsLoaded = ref(false);

// 接口数据不对外暴露
const idpPlugins = ref<{ id: string; name: string }[]>([]);
/** 已创建认证源详情，按插件 id 索引；保存时原样透传 plugin_config（后端回填脱敏凭证） */
const idpDetails = ref<Record<string, IIdpDetail>>({});
/** 本地数据源是否开启密码功能，未开启时账密登录勾选禁用 */
const localEnablePassword = ref(false);

const { fieldOptions, loadFields } = useIdpFields();

const checkedState = ref<Record<string, boolean>>({});
const isChecked = (pluginId: string) => !!checkedState.value[pluginId];
/** 标签下拉与 QuickLoginChecks 双向绑定；移除的登录方式同步清掉匹配规则副本，未保存也不缓存 */
const checked = computed<string[], string[]>({
  get: () => idpPlugins.value.filter(plugin => isChecked(plugin.id)).map(plugin => plugin.id),
  set: (ids) => {
    window.changeInput = true;
    const selected = new Set(ids);
    idpPlugins.value.forEach((plugin) => {
      checkedState.value[plugin.id] = selected.has(plugin.id);
      if (!selected.has(plugin.id)) {
        delete ruleStore.value[plugin.id];
      }
    });
    syncFormData();
  },
});
/** 需配置登录认证匹配的插件：账密规则后端写死，不展示卡片 */
const matchPlugins = computed(() => idpPlugins.value.filter(plugin => plugin.id !== 'local' && isChecked(plugin.id)));
/** 各插件认证源是否已创建，未创建时勾选禁用 */
const pluginExists = computed(() => Object.fromEntries(
  idpPlugins.value.map(plugin => [plugin.id, !!idpDetails.value[plugin.id]]),
) as Record<string, boolean>);
/** 每个插件的匹配规则副本，勾选期间保留编辑内容 */
const ruleStore = ref<Record<string, IMatchRule>>({});
const formData = ref({ data_source_match_rules: [] as IMatchRule[] });

/** 当前数据源是否已在某个认证源生效范围内 */
const isConfigured = (pluginId: string) => !!idpDetails.value[pluginId]?.data_source_match_rules
  ?.some(rule => rule.data_source_id === props.dataSourceId);

/** 同步匹配表单规则数组：每个勾选的非账密插件对应一条规则，顺序与 matchPlugins 一致 */
const syncFormData = () => {
  formData.value.data_source_match_rules = matchPlugins.value.map((plugin) => {
    if (!ruleStore.value[plugin.id]) {
      const existing = idpDetails.value[plugin.id]?.data_source_match_rules
        ?.find(rule => rule.data_source_id === props.dataSourceId);
      // 已在生效范围的复制详情规则为副本，卡片编辑只落在副本上，取消/关闭天然不污染缓存
      ruleStore.value[plugin.id] = existing
        ? JSON.parse(JSON.stringify(existing))
        : {
          data_source_id: props.dataSourceId,
          field_compare_rules: [{ target_field: '', source_field: '' }],
        };
    }
    return ruleStore.value[plugin.id];
  });
};

const dataSourceList = ref([]);
const { handleChange, handleAddItem, handleDeleteItem } = useCustomPlugin(formData, dataSourceList);

// 卡片关闭等同于移除该登录方式，同时丢掉未保存的匹配规则副本
function removeMatch(pluginId: string) {
  window.changeInput = true;
  checkedState.value[pluginId] = false;
  delete ruleStore.value[pluginId];
  syncFormData();
}

function addItem(ruleIndex: number, itemIndex: number) {
  handleAddItem(formData.value.data_source_match_rules[ruleIndex].field_compare_rules, itemIndex);
}

function deleteItem(ruleIndex: number, itemIndex: number) {
  handleDeleteItem(ruleIndex, formData.value.data_source_match_rules[ruleIndex].field_compare_rules, itemIndex);
}

/** 按当前生效范围重建勾选态：展示态与保存态同源 */
const resetCheckedState = () => {
  checkedState.value = Object.fromEntries(
    idpPlugins.value.map(plugin => [plugin.id, isConfigured(plugin.id)]),
  ) as Record<string, boolean>;
  ruleStore.value = {};
  // 勾选值未变时 watch 不触发，这里显式重建，避免重开面板沿用上次编辑副本
  syncFormData();
};

/**
 * 拉取插件、认证源及其详情并填充内部缓存，完成后按生效范围重建勾选态。
 * needDataSourceDetail 为 false 时跳过数据源详情查询（非本地数据源不需要账密开关）
 */
const loadConfig = async ({ needDataSourceDetail = true } = {}) => {
  const dsDetailTask = needDataSourceDetail ? getDataSourceDetails(props.dataSourceId) : null;
  const [pluginsRes, idpsRes] = await Promise.all([getIdpsPlugins(), getIdps(''), loadFields()]);
  const dsDetailRes = dsDetailTask ? await dsDetailTask : null;
  idpPlugins.value = pluginsRes.data || [];
  const pluginConfig = dsDetailRes?.data?.plugin_config as LocalDataSourcePluginConfig | undefined;
  localEnablePassword.value = !!pluginConfig?.enable_password;

  // 取全部已创建认证源的详情：保存时原样透传脱敏凭证（后端回填），并判断当前数据源是否已在其生效范围
  idpDetails.value = {};
  await Promise.all((idpsRes.data || []).map(async (item) => {
    const detailRes = await getIdpsDetails(item.id);
    if (detailRes?.data) {
      idpDetails.value[item.plugin.id] = detailRes.data;
    }
  }));
  resetCheckedState();
};

const putIdpRules = async (detail: IIdpDetail, rules: IMatchRule[]) => {
  await putIdps({
    id: detail.id,
    name: detail.name,
    status: detail.status,
    plugin_config: detail.plugin_config,
    data_source_match_rules: rules,
  });
};

/** 回查 local 认证源详情并同步本地缓存 */
const syncLocalDetail = async () => {
  const listRes = await getIdps('');
  const localItem = (listRes.data || []).find(item => item.plugin.id === 'local');
  if (localItem) {
    const detailRes = await getIdpsDetails(localItem.id);
    idpDetails.value.local = detailRes.data;
  }
};

/** 追加当前数据源到指定认证源生效范围 */
const appendBinding = async (detail: IIdpDetail, fieldCompareRules: IMatchRule['field_compare_rules']) => {
  const rule = { data_source_id: props.dataSourceId, field_compare_rules: fieldCompareRules };
  const rules = [...(detail.data_source_match_rules ?? []), rule];
  await putIdpRules(detail, rules);
  detail.data_source_match_rules = rules;
  return true;
};

/** 以卡片副本覆盖当前数据源在指定认证源中的匹配规则；内容未变化时跳过请求 */
const writeBackBinding = async (detail: IIdpDetail, fieldCompareRules: IMatchRule['field_compare_rules']) => {
  const target = (detail.data_source_match_rules ?? [])
    .find(rule => rule.data_source_id === props.dataSourceId);
  // target 缺失说明详情已与后端不一致（正常链路不可达），此时不写不报，避免空跑误报保存成功
  if (!target) return false;
  if (JSON.stringify(target.field_compare_rules) === JSON.stringify(fieldCompareRules)) {
    return false;
  }
  Object.assign(target, {
    data_source_id: props.dataSourceId,
    field_compare_rules: fieldCompareRules,
  });
  await putIdpRules(detail, detail.data_source_match_rules);
  return true;
};

/** 把当前数据源移出指定认证源生效范围，重开弹窗与后续保存不再携带已删关联 */
const removeBinding = async (detail: IIdpDetail) => {
  const rest = (detail.data_source_match_rules ?? [])
    .filter(rule => rule.data_source_id !== props.dataSourceId);
  await putIdpRules(detail, rest);
  detail.data_source_match_rules = rest;
  return true;
};

/** 把当前数据源加入账密登录生效范围；认证源不存在时先创建 */
const appendLocalBinding = async () => {
  const rule = {
    data_source_id: props.dataSourceId,
    // 本地账密的字段匹配规则后端约定写死 id -> id
    field_compare_rules: [{ source_field: 'id', target_field: 'id' }],
  };
  // 本地详情缺失时先回查兜底，避免把已存在的认证源误判为未配置而重复创建
  if (!idpDetails.value.local) {
    await syncLocalDetail();
  }
  if (idpDetails.value.local) {
    const rules = [...(idpDetails.value.local.data_source_match_rules ?? []), rule];
    await putIdpRules(idpDetails.value.local, rules);
    idpDetails.value.local.data_source_match_rules = rules;
  } else {
    await postIdps({
      name: idpPlugins.value.find(plugin => plugin.id === 'local')?.name || 'local',
      status: 'enabled',
      plugin_id: 'local',
      // local 认证源后端忽略 plugin_config，按匹配规则自动生成
      plugin_config: {},
      data_source_match_rules: [rule],
    });
    // 新建后回查详情，保证本地缓存与后端一致
    await syncLocalDetail();
  }
  return true;
};

/** 把当前数据源移出账密登录生效范围并同步本地详情 */
const removeLocalBinding = async () => {
  const detail = idpDetails.value.local;
  if (!detail) return false;
  const rest = (detail.data_source_match_rules ?? [])
    .filter(rule => rule.data_source_id !== props.dataSourceId);
  await putIdpRules(detail, rest);
  detail.data_source_match_rules = rest;
  return true;
};

/**
 * 计算勾选态与生效范围的差异并落库，返回是否有实际保存。
 * 快照在进入时取：追加/写回/移除互斥，每个认证源只发一个最终请求
 */
const commitChanges = async () => {
  const configuredBefore = Object.fromEntries(
    idpPlugins.value.map(plugin => [plugin.id, isConfigured(plugin.id)]),
  ) as Record<string, boolean>;

  let savedAny = false;
  for (const plugin of matchPlugins.value) {
    const detail = idpDetails.value[plugin.id];
    const rule = ruleStore.value[plugin.id];
    if (!detail || !rule) continue;
    const { field_compare_rules: fieldCompareRules } = rule;
    savedAny = configuredBefore[plugin.id]
      ? (await writeBackBinding(detail, fieldCompareRules)) || savedAny
      : (await appendBinding(detail, fieldCompareRules)) || savedAny;
  }
  // 移除：此前已配置但被取消勾选；成功页只加不减，enableRemove=false 时整体跳过
  if (props.enableRemove) {
    for (const plugin of idpPlugins.value) {
      if (plugin.id === 'local') continue;
      if (configuredBefore[plugin.id] && !isChecked(plugin.id) && idpDetails.value[plugin.id]) {
        savedAny = (await removeBinding(idpDetails.value[plugin.id])) || savedAny;
      }
    }
    if (configuredBefore.local && !isChecked('local')) {
      savedAny = (await removeLocalBinding()) || savedAny;
    }
  }
  // 账密：勾选且此前未配置 → 加入生效范围
  if (props.isLocal && isChecked('local') && !configuredBefore.local) {
    savedAny = (await appendLocalBinding()) || savedAny;
  }
  return savedAny;
};

/** 保存勾选态与生效范围的差异并结束编辑态，有实际保存时提示成功 */
const save = async () => {
  await formRef.value?.validate();
  const savedAny = await commitChanges();
  window.changeInput = false;
  if (savedAny) {
    Message({ theme: 'success', message: t('保存成功') });
  }
  return savedAny;
};

const runLoad = async () => {
  emit('loading');
  try {
    await loadConfig({
      // 成功页需要数据源密码开关；弹窗场景非本地数据源不需要账密开关
      needDataSourceDetail: props.layout === 'page' || props.isLocal,
    });
    detailsLoaded.value = true;
  } catch (error) {
    console.error(error);
  } finally {
    emit('ready');
  }
};

watch(matchPlugins, syncFormData, { immediate: true });

// 弹窗内容随 isShow 渲染，visible 可能在挂载时已为 true，故用 immediate 兜住两种渲染时序
watch(() => props.visible, (val) => {
  if (props.layout !== 'dialog' || !val) return;
  if (detailsLoaded.value) {
    resetCheckedState();
    return;
  }
  runLoad();
}, { immediate: true });

onMounted(() => {
  if (props.layout === 'page') {
    runLoad();
  }
});

defineExpose({ save });
</script>

<style lang="less" scoped>
.quick-login-config {
  text-align: left;

  &.is-page {
    .login-match-form {
      margin-top: 16px;
    }
  }

  .match-label-item {
    :deep(.bk-form-label) {
      color: #4D4F56;
      font-size: 12px;
    }
  }

  .login-match-list {
    display: flex;
    flex-direction: column;
  }
}
</style>
