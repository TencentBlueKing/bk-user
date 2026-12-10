<template>
  <div class="quick-login-config">
    <bk-form ref="formRef" form-type="vertical" :model="formData">
      <bk-form-item class="match-label-item" :label="$t('登录方式')">
        <QuickLoginChecks
          v-if="detailsLoaded"
          v-model="checked"
          :plugins="idpPlugins"
          :is-local="props.isLocal"
          :local-enable-password="localEnablePassword"
          :exists-map="pluginExists"
          :locked-ids="lockedPluginIds"
        />
      </bk-form-item>
      <template v-if="matchPlugins.length">
        <bk-form-item
          class="match-label-item !mb-0"
          :label="$t('登录认证匹配')"
          required
        />
        <DataSourceMatchCard
          v-for="(plugin, index) in matchPlugins"
          :key="plugin.id"
          :data-source-id="props.dataSourceId"
          :data-source-name="plugin.name"
          :rule-index="index"
          :field-compare-rules="formData.data_source_match_rules[index].field_compare_rules"
          :field-options="fieldOptions"
          :removable="!lockedPluginIds.includes(plugin.id)"
          show-header
          @remove="removeMatch(plugin.id)"
          @add="(i) => addItem(index, i)"
          @delete="(i) => deleteItem(index, i)"
          @change="handleChange"
        />
      </template>
    </bk-form>
  </div>
</template>

<script setup lang="ts">
import { Message } from 'bkui-vue';
import { computed, onMounted, ref, watch } from 'vue';

import DataSourceMatchCard from '../../auth-config/DataSourceMatchCard.vue';

import QuickLoginChecks from './QuickLoginChecks.vue';

import { IDP_PLUGIN } from '@/common/constant';
import { useCustomPlugin } from '@/hooks';
import { useIdpFields } from '@/hooks/useIdpFields';
import { getDataSourceDetails, getIdps, getIdpsDetails, getIdpsPlugins, postIdps, putIdps } from '@/http';
import type { LocalDataSourcePluginConfig } from '@/http/types/dataSourceFiles';
import { t } from '@/language/index';

/** 待落库的变更：认证源变更 + 登录方式展示信息 */
interface IPendingChange {
  pluginId: string;
  name: string;
  detail: IIdpDetail;
  rules: IMatchRule[];
}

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
  /** 仅本地数据源可选择账密登录 */
  isLocal: boolean;
  /** 是否允许移除已落库项；成功页为 false：保存成功即离开页面，没有移除已保存项的场景 */
  enableRemove?: boolean;
  /** page：挂载即加载；dialog：首次打开加载，之后每次打开仅重建选中态 */
  layout?: 'page' | 'dialog';
  /** dialog 布局用于触发首次加载 */
  visible?: boolean;
}

const props = withDefaults(defineProps<IProps>(), {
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
/**
 * 已创建认证源详情，按插件 id 索引；保存时原样透传 plugin_config（后端回填脱敏凭证）。
 * 后端保证同插件认证源唯一（虚拟用户场景不涉及认证源），故按插件 id 索引不会互相覆盖。
 */
const idpDetails = ref<Record<string, IIdpDetail>>({});
/** 本地数据源是否开启密码功能，未开启时账密登录不可选 */
const localEnablePassword = ref(false);

const { fieldOptions, loadFields } = useIdpFields();

const checkedState = ref<Record<string, boolean>>({});
const isChecked = (pluginId: string) => !!checkedState.value[pluginId];
/** 标签下拉与 QuickLoginChecks 双向绑定；移除的登录方式同步清掉匹配规则副本，未保存也不缓存 */
const checked = computed<string[], string[]>({
  get: () => idpPlugins.value.filter(plugin => isChecked(plugin.id)).map(plugin => plugin.id),
  set: (ids) => {
    const selected = new Set(ids);
    // 锁定项兜底：不支持 :has() 的浏览器下 tag 的关闭图标仍可见，这里保证它不会被移除
    if (props.enableRemove) lockedPluginIds.value.forEach(pluginId => selected.add(pluginId));
    // 选中态实际变化才标记脏，避免被兜底拦下的无效操作触发离开确认
    const changed = idpPlugins.value.some(plugin => isChecked(plugin.id) !== selected.has(plugin.id));
    if (changed) {
      window.changeInput = true;
    }
    idpPlugins.value.forEach((plugin) => {
      checkedState.value[plugin.id] = selected.has(plugin.id);
      if (!selected.has(plugin.id)) {
        delete ruleStore.value[plugin.id];
      }
    });
  },
});
/** 需配置登录认证匹配的插件：账密规则后端写死，不展示卡片 */
const matchPlugins = computed(() => idpPlugins.value.filter(
  plugin => plugin.id !== IDP_PLUGIN.LOCAL && isChecked(plugin.id),
));
/** 各插件认证源是否已创建，未创建时不可选；不看 status：数据源快捷配置不替认证源决定是否启用 */
const pluginExists = computed(() => Object.fromEntries(
  idpPlugins.value.map(plugin => [plugin.id, !!idpDetails.value[plugin.id]]),
) as Record<string, boolean>);
/** 每个插件的匹配规则副本，选中期间保留编辑内容 */
const ruleStore = ref<Record<string, IMatchRule>>({});
const formData = ref({ data_source_match_rules: [] as IMatchRule[] });

/** 当前数据源是否已在某个认证源生效范围内 */
const isConfigured = (pluginId: string) => !!idpDetails.value[pluginId]?.data_source_match_rules
  ?.some(rule => rule.data_source_id === props.dataSourceId);

/** 登录方式展示名：账密登录的名称由前端固定，其余取插件名 */
const getLoginMethodName = (pluginId: string) => (pluginId === IDP_PLUGIN.LOCAL
  ? t('账密登录')
  : idpPlugins.value.find(plugin => plugin.id === pluginId)?.name ?? pluginId);

/** 不可移除的插件：生效范围只剩当前数据源，移除会令认证源规则为空（后端不允许） */
const lockedPluginIds = computed(() => idpPlugins.value
  .filter((plugin) => {
    if (!isConfigured(plugin.id)) return false;
    const rules = idpDetails.value[plugin.id]?.data_source_match_rules ?? [];
    return rules.length > 0 && rules.every(rule => rule.data_source_id === props.dataSourceId);
  })
  .map(plugin => plugin.id));

/** 同步匹配表单规则数组：每个选中的非账密插件对应一条规则，顺序与 matchPlugins 一致 */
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
}

function addItem(ruleIndex: number, itemIndex: number) {
  handleAddItem(formData.value.data_source_match_rules[ruleIndex].field_compare_rules, itemIndex);
}

function deleteItem(ruleIndex: number, itemIndex: number) {
  handleDeleteItem(ruleIndex, formData.value.data_source_match_rules[ruleIndex].field_compare_rules, itemIndex);
}

/** 按当前生效范围重建选中态：展示态与保存态同源 */
const resetCheckedState = () => {
  checkedState.value = Object.fromEntries(
    idpPlugins.value.map(plugin => [plugin.id, isConfigured(plugin.id)]),
  ) as Record<string, boolean>;
  ruleStore.value = {};
  // 选中值未变时 watch 不触发，这里显式重建，避免重开面板沿用上次编辑副本
  syncFormData();
};

/**
 * 拉取插件、认证源及其详情并填充内部缓存，完成后按生效范围重建选中态。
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
  // 单项失败只跳过该认证源，避免一个详情报错导致整个登录方式区域无法渲染
  idpDetails.value = {};
  const results = await Promise.allSettled(
    (idpsRes.data || []).map(item => getIdpsDetails(item.id, { globalError: false })),
  );
  (idpsRes.data || []).forEach((item, index) => {
    const result = results[index];
    if (result?.status === 'fulfilled' && result.value?.data) {
      idpDetails.value[item.plugin.id] = result.value.data;
    }
  });
  resetCheckedState();
};

/** 回查 local 认证源详情并同步本地缓存 */
const syncLocalDetail = async () => {
  const listRes = await getIdps('');
  const localItem = (listRes.data || []).find(item => item.plugin.id === IDP_PLUGIN.LOCAL);
  if (localItem) {
    const detailRes = await getIdpsDetails(localItem.id);
    idpDetails.value.local = detailRes.data;
  }
};

/**
 * 认证源保存后的生效数据源清单：fieldCompareRules 为 null 表示移除当前数据源，
 * 返回 null 表示与现状一致、无需请求。
 */
const getUpdatedMatchRules = (
  detail: IIdpDetail,
  fieldCompareRules: IMatchRule['field_compare_rules'] | null,
): IMatchRule[] | null => {
  // 当前数据源在清单中的位置，-1 表示不在生效范围
  const currentRules = detail.data_source_match_rules ?? [];
  const ruleIndex = currentRules.findIndex(rule => rule.data_source_id === props.dataSourceId);

  // 移除：本来就不在清单里，无需请求
  if (!fieldCompareRules) {
    return ruleIndex === -1 ? null : currentRules.filter(rule => rule.data_source_id !== props.dataSourceId);
  }

  // 写入：已有规则且内容一致，无需请求
  const unchanged = ruleIndex !== -1
    && JSON.stringify(currentRules[ruleIndex].field_compare_rules) === JSON.stringify(fieldCompareRules);
  if (unchanged) return null;

  const rule: IMatchRule = {
    data_source_id: props.dataSourceId,
    // 与表单副本断开引用：缓存与后续编辑互不影响
    field_compare_rules: JSON.parse(JSON.stringify(fieldCompareRules)),
  };
  // 不在清单里则追加
  if (ruleIndex === -1) return [...currentRules, rule];

  // 已有则原位覆盖，保持其他数据源的顺序
  const updatedRules = [...currentRules];
  updatedRules[ruleIndex] = rule;
  return updatedRules;
};

/** 账密登录的匹配规则：字段匹配后端约定写死 id -> id */
const buildLocalMatchRule = (): IMatchRule => ({
  data_source_id: props.dataSourceId,
  field_compare_rules: [{ source_field: 'id', target_field: 'id' }],
});

/** 账密认证源不存在时先创建，创建请求自带初始绑定规则（批量 PUT 无法创建资源） */
const createLocalIdp = async () => {
  await postIdps({
    name: idpPlugins.value.find(plugin => plugin.id === IDP_PLUGIN.LOCAL)?.name || IDP_PLUGIN.LOCAL,
    status: 'enabled',
    plugin_id: IDP_PLUGIN.LOCAL,
    // local 认证源后端忽略 plugin_config，按匹配规则自动生成
    plugin_config: {},
    data_source_match_rules: [buildLocalMatchRule()],
  });
  // 新建后回查详情，保证本地缓存与后端一致
  await syncLocalDetail();
};

/** 账密登录选中且认证源不存在时先创建，返回是否真的新建了（批量 PUT 只能更新） */
const createLocalIdpIfNeeded = async () => {
  if (!props.isLocal || !isChecked(IDP_PLUGIN.LOCAL) || isConfigured(IDP_PLUGIN.LOCAL)) return false;
  // 本地详情缺失时先回查，避免把已存在的认证源误判为未配置
  if (!idpDetails.value.local) await syncLocalDetail();
  if (idpDetails.value.local) return false;
  await createLocalIdp();
  return true;
};

/** 最近一次保存真正落库的登录方式，供调用方在重拉期间乐观展示 */
const savedPlugins = ref<{ id: string; name: string }[]>([]);

/** 计算本次保存的变更项：选中项写入匹配规则，取消项移出生效范围；纯计算，不发请求 */
const getSaveParams = (): IPendingChange[] => {
  const pending: IPendingChange[] = [];

  // 选中的认证源：以卡片副本写入匹配规则
  matchPlugins.value.forEach((plugin) => {
    const detail = idpDetails.value[plugin.id];
    const fieldCompareRules = ruleStore.value[plugin.id]?.field_compare_rules;
    if (!detail || !fieldCompareRules) return;
    const rules = getUpdatedMatchRules(detail, fieldCompareRules);
    if (rules) {
      pending.push({
        pluginId: plugin.id,
        name: getLoginMethodName(plugin.id),
        detail,
        rules,
      });
    }
  });

  // 账密登录没有匹配卡片，规则固定 id -> id
  const localDetail = idpDetails.value.local;
  if (props.isLocal && localDetail && isChecked(IDP_PLUGIN.LOCAL) && !isConfigured(IDP_PLUGIN.LOCAL)) {
    const rules = getUpdatedMatchRules(localDetail, buildLocalMatchRule().field_compare_rules);
    if (rules) {
      pending.push({
        pluginId: IDP_PLUGIN.LOCAL,
        name: getLoginMethodName(IDP_PLUGIN.LOCAL),
        detail: localDetail,
        rules,
      });
    }
  }

  // 取消选中的已配置项（含账密）统一移出当前数据源；成功页只加不减，跳过
  if (props.enableRemove) {
    idpPlugins.value.forEach((plugin) => {
      const detail = idpDetails.value[plugin.id];
      if (isChecked(plugin.id) || !isConfigured(plugin.id) || !detail) return;
      const rules = getUpdatedMatchRules(detail, null);
      if (rules) {
        pending.push({
          pluginId: plugin.id,
          name: getLoginMethodName(plugin.id),
          detail,
          rules,
        });
      }
    });
  }

  return pending;
};

/**
 * 提交变更：接口只支持单个认证源更新，并行发起；任一更新失败即抛错，不写回其余认证源的缓存。
 * 注意账密认证源在创建步骤已落库，失败时它不会回滚。
 */
const submitChanges = async () => {
  const localCreated = await createLocalIdpIfNeeded();
  const pending = getSaveParams();
  if (pending.length) {
    // 认证源其余字段原样透传，只替换生效范围规则
    const results = await Promise.allSettled(pending.map(({ detail, rules }) => putIdps({
      id: detail.id,
      name: detail.name,
      status: detail.status,
      plugin_config: detail.plugin_config,
      // 与表单副本断开引用：payload 发出后不因后续编辑被改动
      data_source_match_rules: JSON.parse(JSON.stringify(rules)),
    })));
    const failed = results.filter(result => result.status === 'rejected');
    // 接口失败由 http 拦截器统一提示，这里抛出以阻止关闭并保留脏标记
    if (failed.length) throw failed[0].reason;

    // 全部成功后才写回缓存
    pending.forEach(({ detail, rules }) => {
      detail.data_source_match_rules = rules;
    });
  }
  // 只有新增/写回的勾选项参与乐观加 Tag，移除项不算
  const savedMethods = pending
    .filter(({ pluginId }) => isChecked(pluginId))
    .map(({ pluginId, name }) => ({ id: pluginId, name }));
  savedPlugins.value = [
    ...(localCreated ? [{ id: IDP_PLUGIN.LOCAL, name: getLoginMethodName(IDP_PLUGIN.LOCAL) }] : []),
    ...savedMethods,
  ];
  return localCreated || pending.length > 0;
};

/** 保存：校验通过且提交成功返回 true，调用方据此决定是否关闭 */
const save = async (): Promise<boolean> => {
  // watch 填充 ruleStore 是异步的，快速勾选后立即保存时补一次，避免漏发请求
  syncFormData();
  try {
    // bk-form 校验失败走 reject，错误文案由对应表单项就地展示
    await formRef.value?.validate();
  } catch {
    return false;
  }
  let hasSaved = false;
  try {
    hasSaved = await submitChanges();
  } catch (error) {
    console.error(error);
    // 接口失败由 http 拦截器统一提示，这里只阻止关闭并保留脏标记
    return false;
  }
  window.changeInput = false;
  if (hasSaved) {
    Message({ theme: 'success', message: t('保存成功') });
  }
  return true;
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

defineExpose({ save, savedPlugins });
</script>

<style lang="less" scoped>
.quick-login-config {
  text-align: left;

  .match-label-item {
    :deep(.bk-form-label) {
      color: #4D4F56;
      font-size: 12px;
    }
  }
}
</style>
