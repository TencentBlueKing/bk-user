<template>
  <div v-bkloading="{ loading: isLoading, zIndex: 10 }">
    <MainBreadcrumbsDetails>
      <template #right v-if="dataSource.length > 0">
        <bk-button
          class="mr-[12px]"
          hover-theme="primary"
          @click="changeLog"
        >
          {{ $t('数据变更记录') }}
        </bk-button>
      </template>
    </MainBreadcrumbsDetails>
    <div
      :class="[
        'data-source-card user-scroll-y',
        { 'has-alert': userStore.showAlert },
      ]"
    >
      <div class="flex items-center mb-[16px]">
        <bk-dropdown
          trigger="click"
          :popover-options="{ width: '420' }"
          placement="bottom-start"
        >
          <bk-button
            theme="primary"
          >
            <i class="user-icon icon-add-2 mr-[6px]" />
            {{ $t('添加') }}
          </bk-button>
          <template #content>
            <div class="flex flex-col w-[420px] py-[8px]">
              <button
                v-for="plugin in sortedDataSourcePlugins"
                :key="plugin.id"
                type="button"
                class="flex w-full items-center px-[16px] py-[12px] text-left
                  cursor-pointer bg-white border-0 hover:bg-[#F5F7FA]"
                @click="handleAddDataSource(plugin.id)"
              >
                <span
                  class="flex flex-none w-[24px] h-[24px] mr-[12px]
                    items-center justify-center text-[20px] text-[#979BA5]"
                >
                  <img
                    v-if="plugin.logo && !addMenuLogoErrors[plugin.id]"
                    :src="plugin.logo"
                    :alt="plugin.name"
                    class="w-[24px] h-[24px] object-contain"
                    @error="handlePluginLogoError(plugin.id)"
                  />
                  <i v-else :class="['user-icon', getDataSourceIcon(plugin.id)]" />
                </span>
                <span class="flex flex-col min-w-0">
                  <span class="text-[14px] leading-[22px] text-[#313238]">{{ plugin.name }}</span>
                  <span class="mt-[2px] text-[12px] leading-[18px] text-[#979BA5]">{{ plugin.description }}</span>
                </span>
              </button>
            </div>
          </template>
        </bk-dropdown>
        <span class="ml-[12px] text-[14px] text-[#63656E]">
          {{ $t('共 {count} 个数据源', { count: dataSource.length }) }}
        </span>
      </div>

      <div v-if="dataSource.length === 0" class="data-source-empty">
        <bk-exception
          type="empty"
          scene="page"
          :title="$t('当前暂无数据源')"
          :description="$t('请点击添加按钮添加数据源')"
        />
      </div>
      <template v-else>
        <DataSourceItem
          v-for="source in dataSource"
          :key="source.id"
          :data="getInstanceCardData(source)"
          class="data-source-instance"
          @click="handleClickDataSource(source)"
        >
          <template #name-suffix>
            <bk-loading
              v-for="tag in dataSourceLoginTags[source.id]"
              :key="`${source.id}-${tag.pluginId}`"
              :loading="!!tag.pending"
              size="small"
            >
              <bk-tag class="ml-[8px] login-tag" :theme="tag.theme">
                {{ tag.text }}
              </bk-tag>
            </bk-loading>
          </template>
          <template #right>
            <div class="flex items-center" @click.stop>
              <div
                v-if="getDataSourceSyncStatus(source.id)"
                class="mr-[40px]"
              >
                <span
                  v-if="!isDataSourceRunning(source.id)"
                  :class="['tag-style', dataRecordStatus[getDataSourceSyncStatus(source.id)?.status]?.theme]">
                  {{ dataRecordStatus[getDataSourceSyncStatus(source.id)?.status]?.text }}
                </span>
                <span v-else class="flex">
                  <img
                    class="h-[19.25px] w-[19.25px] mr-[9.37px]"
                    :src="dataRecordStatus[getDataSourceSyncStatus(source.id)?.status]?.icon"
                  />
                  <span>{{ dataRecordStatus[getDataSourceSyncStatus(source.id)?.status]?.text }}</span>
                </span>
                <span v-if="!isDataSourceRunning(source.id)">
                  {{ getDataSourceSyncStatus(source.id)?.start_at }}
                </span>
              </div>
              <div class="flex items-center">
                <bk-button
                  v-if="source.plugin_id === 'local'"
                  class="min-w-[64px]"
                  theme="primary"
                  :disabled="isDataSourceRunning(source.id) || removeLoading.instances[source.id]"
                  @click="handleImport(source)"
                >
                  <Upload class="mr-[8px] text-[16px]" />
                  {{ $t('导入') }}
                </bk-button>
                <bk-pop-confirm
                  v-else
                  :content="$t('确认同步？')"
                  trigger="click"
                  @confirm="handleOperationsSync(source)"
                >
                  <bk-button
                    class="min-w-[64px]"
                    theme="primary"
                    :disabled="isDataSourceRunning(source.id) || removeLoading.instances[source.id]"
                    @click.stop
                  >
                    {{ $t('同步') }}
                  </bk-button>
                </bk-pop-confirm>
                <bk-button
                  class="min-w-[64px] ml-[8px]"
                  outline
                  theme="primary"
                  :disabled="removeLoading.instances[source.id]"
                  @click.stop="handleEdit(source)"
                >
                  {{ $t('编辑') }}
                </bk-button>
                <PopMenu
                  :list="getMoreMenuList(source)"
                  :click-hide="true"
                  :popover-props="{ offset: 15, arrow: false }"
                >
                  <bk-button class="w-[32px] ml-[8px]">
                    <i class="user-icon icon-more"></i>
                  </bk-button>
                </PopMenu>
              </div>
            </div>
          </template>
          <HttpDetails
            v-if="expandedDetailsMap[source.id] && source.plugin_id !== 'local'"
            :data-source-id="source.id"
          />
          <LocalDetails
            v-if="expandedDetailsMap[source.id] && source.plugin_id === 'local'"
            :data-source-id="source.id"
          />
        </DataSourceItem>
      </template>
    </div>
    <!-- 导入 -->
    <ImportDialog
      v-model:is-show="isShowImportDialog"
      :data-source-id="currentImportSourceId"
      @success="handleImportSuccess"
    />
    <!-- 登录配置：把当前数据源加入对应认证源的生效范围 -->
    <LoginConfigDialog
      v-model:is-show="isShowLoginConfig"
      :data-source-id="loginConfigSource?.id"
      :data-source-name="loginConfigSource?.name"
      :is-local="loginConfigSource?.plugin_id === 'local'"
      @success="handleLoginConfigSuccess"
    />
    <!-- 数据更新记录 -->
    <bk-sideslider
      v-model:is-show="updateConfig.isShow"
      :title="updateConfig.title"
      quick-close
      width="960"
      render-directive="if"
      transfer
    >
      <SyncRecords
        :data-source="dataSource"
      />
    </bk-sideslider>
  </div>
</template>

<script setup lang="tsx">
import { InfoBox, Message } from 'bkui-vue';
import { Upload } from 'bkui-vue/lib/icon';
import { storeToRefs } from 'pinia';
import { computed, onMounted, reactive, ref } from 'vue';

import LoginConfigDialog from './components/LoginConfigDialog.vue';
import HttpDetails from './HttpDetails.vue';
import LocalDetails from './LocalDetails.vue';

import { IDP_PLUGIN } from '@/common/constant';
import DataSourceItem from '@/components/DataSourceItem.vue';
import ImportDialog from '@/components/import-dialog/import-dialog.vue';
import MainBreadcrumbsDetails from '@/components/layouts/MainBreadcrumbsDetails.vue';
import PopMenu from '@/components/PopMenu.vue';
import SyncRecords from '@/components/SyncRecords.vue';
import { useInfoBoxContent } from '@/hooks';
import useDataSourceSetting from '@/hooks/useDataSourceSetting';
import { deleteDataSource, getIdps, getIdpsDetails, getRelatedResource, postOperationsSync } from '@/http';
import type { DataSourceItemData } from '@/http/types/dataSourceFiles';
import { t } from '@/language/index';
import router from '@/router';
import { useDataSourceStore, useUser } from '@/store';
import { dataRecordStatus } from '@/utils';

const userStore = useUser();
const dataSourceStore = useDataSourceStore();

const { dataSource, dataSourcePlugins } = storeToRefs(dataSourceStore);

const { startDataSourceSync: otherDataSourceSync } = useDataSourceSetting();
const { startDataSourceSync: localDataSourceSync } = useDataSourceSetting();

const isShowImportDialog = ref(false);
const currentImportSourceId = ref<number>();
const isShowLoginConfig = ref(false);
const loginConfigSource = ref<DataSourceItemData | null>(null);
const isLoading = ref(false);
const removeLoading = reactive<{
  instances: Record<number, boolean>;
}>({
  instances: {},
});
const expandedDetailsMap = ref<Record<number, boolean>>({});
const addMenuLogoErrors = ref<Record<string, boolean>>({});

const updateConfig = reactive({
  isShow: false,
  title: t('数据更新记录'),
});

/** 排序后的数据源插件列表 */
const sortedDataSourcePlugins = computed(() => {
  const configuredPluginIds = new Set(dataSource.value.map(item => item.plugin_id));
  return [...dataSourcePlugins.value].sort((a, b) => {
    if (a.id === 'local' && b.id !== 'local') return -1;
    if (a.id !== 'local' && b.id === 'local') return 1;
    if (configuredPluginIds.has(a.id) && !configuredPluginIds.has(b.id)) return -1;
    if (!configuredPluginIds.has(a.id) && configuredPluginIds.has(b.id)) return 1;
    return 0;
  });
});

const getInstanceCardData = (source: DataSourceItemData) => {
  const plugin = dataSourcePlugins.value.find(item => item.id === source.plugin_id);
  return {
    ...source,
    logo: plugin?.logo,
    icon: getDataSourceIcon(source.plugin_id),
    name: source.name,
    description: t('类型：{type}', { type: plugin?.name }),
  };
};

const isDataSourceRunning = (dataSourceId: number) => {
  const syncStatus = dataSourceStore.dataSourceSyncStatusMap.get(dataSourceId);
  return syncStatus && dataSourceStore.isDataSourceSyncing(syncStatus.status);
};

const getDataSourceSyncStatus = (dataSourceId: number) => (
  dataSourceStore.dataSourceSyncStatusMap.get(dataSourceId)
);

const getMoreMenuList = (source: DataSourceItemData) => [
  {
    value: 'loginConfig',
    label: t('登录配置'),
    onClick: () => {
      loginConfigSource.value = source;
      isShowLoginConfig.value = true;
    },
  },
  {
    value: 'remove',
    label: t('移除'),
    disabled: isDataSourceRunning(source.id) || removeLoading.instances[source.id],
    onClick: () => handleRemoveSingle(source),
  },
];

const handlePluginLogoError = (pluginId: string) => {
  addMenuLogoErrors.value[pluginId] = true;
};

const getDataSourceIcon = (pluginId: string) => ({
  general: 'icon-http',
  ldap: 'icon-user-directory',
  local: 'icon-shujuku',
}[pluginId] || 'icon-shujuyuanshu');

/**
 * @description 移除单个数据源
 */
const handleRemoveSingle = async (source: DataSourceItemData) => {
  const relatedResources = (await getRelatedResource(source.id))?.data;
  const { subContent } = useInfoBoxContent(relatedResources, '');

  InfoBox({
    width: 600,
    infoType: 'warning',
    title: t('是否移除数据源「{0}」？', [source.name]),
    subTitle: subContent,
    confirmText: t('移除'),
    cancelText: t('取消'),
    theme: 'danger',
    onConfirm: async () => {
      try {
        removeLoading.instances[source.id] = true;
        await deleteDataSource({ id: source.id });
        await dataSourceStore.handleFetchCurrentDataSource();
        Message({ theme: 'success', message: t('数据源移除成功') });
      } finally {
        removeLoading.instances[source.id] = false;
      }
    },
  });
};

/** 点击同步 发起同步，并开启syncRecords轮询*/
const handleOperationsSync = async (source: DataSourceItemData) => {
  const res = await postOperationsSync(source.id);
  Message({ theme: res.data.status, message: res.data.summary });
  otherDataSourceSync(source.id, source.plugin_id);
};

// 点击数据源卡片
const handleClickDataSource = (source: DataSourceItemData) => {
  expandedDetailsMap.value[source.id] = !expandedDetailsMap.value[source.id];
};

const handleAddDataSource = (pluginId: string) => {
  router.push({
    name: 'newDataSource',
    query: {
      type: pluginId,
    },
  });
};


const handleEdit = (source: DataSourceItemData) => {
  router.push({
    name: 'newDataSource',
    query: {
      type: source.plugin_id,
      id: source.id,
      name: source.name,
    },
  });
};

const handleImport = (source?: DataSourceItemData) => {
  currentImportSourceId.value = source?.id;
  isShowImportDialog.value = true;
};

const handleImportSuccess = () => {
  router.push({ name: 'organization' });
};

const changeLog = () => {
  updateConfig.isShow = true;
};

/** 登录方式标签文案：账密/企微沿用既有译法，其余插件取认证源插件名 */
const LOGIN_TAG_TEXT: Record<string, string> = {
  [IDP_PLUGIN.LOCAL]: t('账密登录'),
  [IDP_PLUGIN.WECOM]: t('企微登录'),
};
const getLoginTag = (plugin: { id: string; name: string }): { text: string; theme: 'success' | 'info' } => ({
  text: LOGIN_TAG_TEXT[plugin.id] || plugin.name,
  theme: plugin.id === IDP_PLUGIN.LOCAL ? 'success' : 'info',
});

/** 各数据源被哪些登录方式的认证源覆盖（key 为数据源 id） */
interface LoginTag {
  pluginId: string;
  text: string;
  theme: 'success' | 'info';
  /** 乐观展示的标签：重拉校验期间显示 loading，重拉失败只清 loading 保留标签 */
  pending?: boolean;
}
const dataSourceLoginTags = ref<Record<number, LoginTag[]>>({});

// 认证源列表接口不返回生效范围，需逐个取详情后反查数据源 id（认证源数量少，可接受）
const loadDataSourceLoginTags = async () => {
  const idpsRes = await getIdps('');
  // 只看绑定关系不看认证源 status：数据源与认证源解耦，是否启用由认证源自己决定
  const targets = idpsRes.data || [];
  // 单项详情失败只跳过该认证源，与快捷配置弹窗口径一致
  const results = await Promise.allSettled(targets.map(item => getIdpsDetails(item.id, { globalError: false })));
  const details = results.flatMap(result => (
    result.status === 'fulfilled' && result.value?.data ? [result.value.data] : []
  ));
  // 请求失败包含 rejected 与未登录等被拦截器吞掉（resolve 成 undefined）的情况
  const failedPluginIds = results.flatMap((result, index) => (
    result.status === 'fulfilled' && result.value?.data ? [] : [targets[index].plugin.id]
  ));

  const tagMap: Record<number, LoginTag[]> = {};
  details.forEach((detail) => {
    const config = getLoginTag(detail.plugin);
    (detail.data_source_match_rules ?? []).forEach(({ data_source_id }) => {
      const tags = tagMap[data_source_id] || [];
      tagMap[data_source_id] = tags;
      // 同一认证源可能有多条匹配规则；认证源按插件唯一（后端保证），故按 pluginId 去重
      if (!tags.some(tag => tag.pluginId === detail.plugin.id)) {
        tags.push({ pluginId: detail.plugin.id, ...config });
      }
    });
  });
  // 详情请求失败的认证源沿用旧标签，避免一次抖动把已展示的登录方式清空；
  // 刚编辑的数据源除外，否则纯移除时旧标签会被回填，移除结果看不到
  const editingSourceId = loginConfigSource.value?.id;
  Object.entries(dataSourceLoginTags.value).forEach(([dataSourceId, tags]) => {
    const id = Number(dataSourceId);
    if (id === editingSourceId) return;
    tags.forEach((tag) => {
      if (!failedPluginIds.includes(tag.pluginId)) return;
      const current = tagMap[id] ?? [];
      tagMap[id] = current;
      if (!current.some(item => item.pluginId === tag.pluginId)) current.push({ ...tag, pending: false });
    });
  });
  dataSourceLoginTags.value = tagMap;
};

/** 弹窗保存成功后先乐观挂上标签，再重拉校验；纯移除时 plugins 为空，仍需重拉去掉旧标签 */
const handleLoginConfigSuccess = async (plugins: { id: string; name: string }[]) => {
  const source = loginConfigSource.value;
  if (!source) return;
  const existing = dataSourceLoginTags.value[source.id] ?? [];
  const added = plugins
    .filter(plugin => !existing.some(tag => tag.pluginId === plugin.id))
    .map(plugin => ({ pluginId: plugin.id, pending: true, ...getLoginTag(plugin) }));
  if (added.length) {
    dataSourceLoginTags.value = {
      ...dataSourceLoginTags.value,
      [source.id]: [...existing, ...added],
    };
  }
  try {
    await loadDataSourceLoginTags();
  } catch (error) {
    console.error(error);
    // 保存已成功，重拉失败只清掉 loading，保留乐观标签（下次进入/刷新会校正）
    dataSourceLoginTags.value = {
      ...dataSourceLoginTags.value,
      [source.id]: (dataSourceLoginTags.value[source.id] ?? []).map(tag => ({ ...tag, pending: false })),
    };
  }
};

const handleInit = async () => {
  try {
    isLoading.value = true;
    await Promise.all([
      dataSourceStore.handleFetchAllDataSourcePlugins(),
      dataSourceStore.handleFetchCurrentDataSource(),
      // 标签属于附加信息，加载失败不影响列表主体
      loadDataSourceLoginTags().catch((error) => {
        console.error(error);
      }),
    ]);
    await dataSourceStore.handleInitSyncStatus();

    // 初始化完成后，对状态为 pending/running 的数据源启动对应的轮询
    dataSourceStore.dataSource.forEach((item) => {
      const syncStatus = dataSourceStore.dataSourceSyncStatusMap.get(item.id);
      if (syncStatus && dataSourceStore.isDataSourceSyncing(syncStatus.status)) {
        if (item.plugin_id === 'local') {
          // 初始化时 handleInitSyncStatus 已查询过状态，跳过立即查询直接开启轮询，避免重复请求
          localDataSourceSync(item.id, item.plugin_id, false);
        } else {
          otherDataSourceSync(item.id, item.plugin_id, false);
        }
      }
    });
  } finally {
    isLoading.value = false;
  }
};

onMounted(async () => {
  await handleInit();
  /** 是否从快速导入跳转过来，是的话则默认打开对应数据源的导入弹框 */
  if (router.currentRoute.value.query?.id) {
    const dataSourceId = Number(router.currentRoute.value.query.id);
    const dataSource = dataSourceStore.getDataSourceById(dataSourceId);
    if (dataSource) {
      handleImport(dataSource);
    } else {
      // 数据源不存在（无效 id 或已被删除），不打开导入弹窗
      Message({ theme: 'warning', message: t('未找到对应的数据源') });
    }
  }
});
</script>

<style lang="less" scoped>
.has-alert {
  height: calc(100vh - var(--header-height) - var(--breadcrumbs-height) - var(--alert-height)) !important;
}

.data-source-card {
  height: calc(100vh - var(--header-height) - var(--breadcrumbs-height));
  padding: 16px 24px;

  .tag-style {
    .tag-style();
  }
  .success {
    .success();
  }
  .danger {
    .danger();
  }
  .warning {
    .warning();
  }
}

.data-source-instance {
  margin-bottom: 12px;

  .login-tag {
    font-size: 12px;
    line-height: 20px;
  }
}

/* 空态在剩余高度内水平垂直居中（减去添加按钮行及其下间距） */
.data-source-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: calc(100% - 48px);
}

::v-deep .card-header {
  &:hover {
    border: 1px solid #A3C5FD;
  }
}

.import-status-dialog {
  ::v-deep .bk-modal-header {
    height: 0px;
  }
  ::v-deep .bk-dialog-header {
    padding: 0px;
    height: 0px;
  }
  ::v-deep .bk-dialog-footer {
    border: none;
    background-color: #fff;
  }
  ::v-deep .bk-modal-footer {
    padding-top: 4px;
    padding-bottom: 24px;
  }
}

.tag-style() {
  display: inline-block;
  height: 22px;
  padding: 0 10px;
  margin-right: 4px;
  font-size: 12px;
  line-height: 22px;
  border-radius: 2px;
}

.success() {
  color: #14a568;
  background-color: #e4faf0;
  border-color: #14a5684d;
}

.danger() {
  color: #ea3636;
  background-color: #feebea;
  border-color: #ea35364d;
}

.warning() {
  color: #fe9c00;
  background-color: #fff1db;
  border-color: #fea5004d;
}

</style>
