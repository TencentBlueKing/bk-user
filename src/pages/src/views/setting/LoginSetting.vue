<template>
  <div class="login-setting-wrapper user-scroll-y" v-bkloading="{ loading: isLoading, zIndex: 10 }">
    <ul v-if="dataSourceStore.dataSource.length > 0" class="login-setting-content">
      <li class="item-box">
        <div class="header">
          <p>{{ $t('基本登录方式') }}</p>
        </div>
        <div class="login-box">
          <div
            class="login-item"
            v-for="(item, index) in idpsPlugins"
            :key="index">
            <div
              :class="['login-content',
                       { 'login-content-disabled': !dataSourceStore.isConfiguredLocalPlugin && item.id === 'local' }]">
              <div
                :class="['box', { 'disabled-box': item.status === 'disabled' && !item.idp_id }]"
                v-bk-tooltips="{
                  content: item.text,
                  disabled: item.status !== 'disabled' || item.idp_id,
                }"
                @click="handleClickActive(item)">
                <img :src="item.logo" class="logo-style" />
                <span>
                  <bk-overflow-title> {{ item.name }}</bk-overflow-title>
                </span>
                <bk-tag
                  v-if="item.id === 'local'"
                  class="tag-info"
                  type="stroke"
                  theme="info"
                  @click="handleClickActive(item)"
                >
                  {{ $t('本地') }}
                </bk-tag>
              </div>
              <bk-tag
                v-if="item.status === 'enabled'"
                class="status-tag"
                type="filled"
                theme="success"
              >
                {{ $t('已启用') }}
              </bk-tag>
            </div>
          </div>
        </div>
      </li>
    </ul>
    <div v-else>
      <bk-exception
        class="exception-wrap-item mt-[30px]"
        type="building"
        :title="$t('暂未配置数据源')"
        :description="$t('需要先配置数据源后才可进行登录配置，当前支持使用以下方式进行登录')"
      >
        <div class="bg-white px-[24px] py-[16px] w-[508px] text-left">
          <p class="mb-[8px]">{{ $t('基本登录方式') }}</p>
          <bk-tag v-for="(item, index) in idpsPlugins" :key="index" class="mr-[8px] !important">
            <template #icon>
              <img :src="item.logo" class="w-[16px] h-[16px]">
            </template>
            {{ item.name }}
          </bk-tag>
        </div>
        <bk-button theme="primary" class="mt-[24px]" @click="handleDataSource">
          {{ $t('配置数据源') }}
        </bk-button>
      </bk-exception>
    </div>
    <!-- 认证源详情 -->
    <bk-sideslider
      :width="(activeItem?.id === 'local' && detailsConfig.isEdit) ? 960 : 640"
      :is-show="detailsConfig.show"
      :title="detailsConfig.title"
      :before-close="handleBeforeClose"
      quick-close
    >
      <template #header>
        <span>{{ detailsConfig.title }}</span>
        <div>
          <bk-button
            v-if="!detailsConfig.isEdit"
            outline
            theme="primary"
            :disabled="!editData"
            @click="handleEditDetails">
            {{ $t('编辑') }}
          </bk-button>
          <!-- <bk-button>删除</bk-button> -->
        </div>
      </template>
      <template #default>
        <template v-if="activeItem?.id === 'local'">
          <LocalView
            v-if="!detailsConfig.isEdit"
            :key="detailsKey"
            :idp-id="activeItem?.idp_id"
            @detail-loaded="handleDetailLoaded"
          />
          <Local
            v-else
            :data="editData"
            @success="localSuccess"
            @cancel="cancelEdit"
          />
        </template>
        <template v-else-if="activeItem?.id === IDP_PLUGIN.WECOM">
          <WeComView
            v-if="!detailsConfig.isEdit"
            :key="detailsKey"
            :idp-id="activeItem?.idp_id"
            @detail-loaded="handleDetailLoaded"
          />
          <WeCom
            v-else
            :data="editData"
            @success="weComSuccess"
            @cancel="cancelEdit"
          />
        </template>
        <template v-else>
          <CustomView
            v-if="!detailsConfig.isEdit"
            :key="detailsKey"
            :idp-id="activeItem?.idp_id"
            :plugin-id="activeItem?.id"
            @detail-loaded="handleDetailLoaded"
          />
          <Custom
            v-else
            :data="editData"
            :plugin-id="activeItem?.id"
            @success="customSuccess"
            @cancel="cancelEdit"
          />
        </template>
      </template>
    </bk-sideslider>
  </div>
</template>

<script setup lang="ts">
import { bkTooltips as vBkTooltips, InfoBox } from 'bkui-vue';
import { h, inject, onMounted, reactive, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import Custom from './auth-config/CustomLogin.vue';
import CustomView from './auth-config/CustomView.vue';
import Local from './auth-config/LocalAccount.vue';
import LocalView from './auth-config/LocalView.vue';
import WeCom from './auth-config/WeCom.vue';
import WeComView from './auth-config/WeComView.vue';

import { IDP_PLUGIN } from '@/common/constant';
import {
  getIdps,
  getIdpsPlugins,
} from '@/http';
import type { IdpsPluginsDataItem } from '@/http/types/authSourceFiles';
import fallbackLogo from '@/images/source.png';
import wecomLogo from '@/images/wecom.svg';
import { t } from '@/language/index';
import { useMainViewStore } from '@/store';
import { useDataSourceStore } from '@/store/dataSource';
import { copy } from '@/utils';

const store = useMainViewStore();
store.customBreadcrumbs = false;
const editLeaveBefore = inject('editLeaveBefore');
const route = useRoute();
const router = useRouter();
const dataSourceStore = useDataSourceStore();

const isLoading = ref(false);
interface IdpPluginItem extends IdpsPluginsDataItem {
  idp_id?: string;
  status?: string;
  text?: string;
}
const idpsPlugins = ref<IdpPluginItem[]>([]);
onMounted(async () => {
  await initDataSources();
  await initIdpsPlugins();
  // 从数据源配置「去设置」跳回时，自动展开本地账密的详情侧栏（仅 local 入口）
  if (route.query.type === 'local') {
    const target = idpsPlugins.value.find(item => item.id === 'local');
    if (target) handleClickActive(target);
    // 展开属一次性动作，replace 静默清掉标记，避免刷新/返回再次触发；仅移除 type，保留其余 query
    router.replace({ query: { ...route.query, type: undefined } });
  }
});

// 初始化数据源
const initDataSources = async () => {
  await Promise.all([
    dataSourceStore.handleFetchCurrentDataSource(),
    dataSourceStore.handleFetchAllDataSourcePlugins(),
  ]);
};


const initIdpsPlugins = async () => {
  try {
    isLoading.value = true;
    const [pluginsRes, idpsRes] = await Promise.all([
      getIdpsPlugins(),
      getIdps(''),
    ]);

    const plugins = pluginsRes.data;

    idpsPlugins.value = plugins.map(plugin => ({
      ...plugin,
      logo: plugin.logo || (plugin.id === IDP_PLUGIN.WECOM ? wecomLogo : fallbackLogo),
    }));

    // 插件列表包含全部可配置的认证源，而已配置列表可能少于插件列表，
    // 因此以插件列表为基准遍历：已配置的标记 idp_id 和状态，未配置的置灰并给出提示
    const idpMap = new Map(idpsRes.data.map(idp => [idp.plugin.id, idp]));
    idpsPlugins.value.forEach((plugin) => {
      const idp = idpMap.get(plugin.id);
      if (idp) {
        plugin.idp_id = idp.id;
        plugin.status = idp.status;
      } else {
        plugin.status = 'disabled';
        plugin.text = !dataSourceStore.isConfiguredLocalPlugin && plugin.id === 'local'
          ? t('仅对本地数据源启用')
          : t('暂未配置');
      }
    });
  } catch (e) {
    console.warn(e);
  } finally {
    isLoading.value = false;
  }
};

const detailsConfig = reactive({
  show: false,
  title: t('认证源详情'),
  isEdit: false,
});


const activeItem = ref<IdpPluginItem | null>(null);
// 侧栏每次打开自增，作为 View 组件的 key：sideslider 内容常驻（关闭不卸载），
// 不重挂载则 detail-loaded 只在首次触发，handleClickActive 置空的 editData 将无人回填
const detailsKey = ref(0);

const handleClickActive = (item) => {
  // 本地数据源未配置时，不支持点击
  if (!dataSourceStore.isConfiguredLocalPlugin && item.id === 'local') return;
  detailsKey.value += 1;
  const isNewConfig = !item.idp_id;
  // 新增态构造默认对象传入 Edit，编辑态等 View emit 详情后再传入
  editData.value = isNewConfig
    ? { name: item.name }
    : null;
  if (isNewConfig) {
    detailsConfig.isEdit = true;
    detailsConfig.title = `${item.name}${t('登录配置')}`;
  } else {
    detailsConfig.isEdit = false;
    detailsConfig.title = `${item.name}${t('登录详情')}`;
  }
  activeItem.value = item;
  detailsConfig.show = true;
};

const editData = ref(null);
const handleDetailLoaded = (data) => {
  editData.value = data;
};

const handleEditDetails = () => {
  detailsConfig.isEdit = true;
};

const cancelEdit = () => {
  detailsConfig.show = false;
  window.changeInput = false;
};

const handleBeforeClose = async () => {
  let enableLeave = true;
  if (window.changeInput) {
    enableLeave = await editLeaveBefore();
    if (enableLeave) {
      detailsConfig.show = false;
      detailsConfig.isEdit = false;
    }
  } else {
    detailsConfig.show = false;
  }
  if (!enableLeave) {
    return Promise.resolve(enableLeave);
  }
};

// 本地认证源配置成功
const localSuccess = (status: boolean) => {
  window.changeInput = false;
  detailsConfig.show = false;
  InfoBox({
    title: t('配置成功'),
    infoType: 'success',
    confirmText: t('确定'),
    subTitle: h('div', {
      style: {
        background: '#F5F7FA',
        padding: '13px 0',
        display: status ? 'flex' : 'none',
        alignItems: 'center',
      },
    }, [
      h('i', {
        class: 'user-icon icon-info-i',
        style: {
          margin: '0 8px 0 12px',
        },
      }),
      h('span', {
        style: {
          fontSize: '12px',
        },
      }, t('账号陆续生效中，生效时间请以用户最终收到的邮件为准')),
    ]),
    footerAlign: 'center',
    closeIcon: false,
    quickClose: false,
    onConfirm: () => {
      initIdpsPlugins();
    },
  });
};

// 企业微信认证源配置成功
const weComSuccess = (url: string) => {
  window.changeInput = false;
  detailsConfig.show = false;
  if (url) {
    InfoBox({
      title: t('配置成功'),
      subTitle: h('div', {
        style: {
          display: url ? 'block' : 'none',
          textAlign: 'left',
        },
      }, [
        h('p', {
          style: {
            marginBottom: '12px',
          },
        }, t('请将以下回调地址填写到企业微信配置内：')),
        h('div', {
          style: {
            background: '#F5F7FA',
            padding: '8px 12px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
          },
        }, [
          h('p', {
            style: {
              width: '230px',
              wordBreak: 'break-all',
              wordWrap: 'break-word',
            },
          }, url),
          h('i', {
            class: 'user-icon icon-copy',
            style: {
              color: '#3A84FF',
              fontSize: '14px',
              cursor: 'pointer',
            },
            onClick: () => copy(url),
          }),
        ]),
      ]),
      confirmText: t('确定'),
      infoType: 'success',
      quickClose: false,
      closeIcon: false,
      onConfirm() {
        initIdpsPlugins();
      },
    });
  } else {
    initIdpsPlugins();
  }
};

// 自定义认证源配置成功
const customSuccess = (url: string) => {
  window.changeInput = false;
  detailsConfig.show = false;
  if (url) {
    InfoBox({
      title: t('配置成功'),
      subTitle: h('div', {
        style: {
          display: url ? 'block' : 'none',
          textAlign: 'left',
        },
      }, [
        h('p', {
          style: {
            marginBottom: '12px',
          },
        }, t('回调地址为：')),
        h('div', {
          style: {
            background: '#F5F7FA',
            padding: '8px 12px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
          },
        }, [
          h('p', {
            style: {
              width: '230px',
              wordBreak: 'break-all',
              wordWrap: 'break-word',
            },
          }, url),
          h('i', {
            class: 'user-icon icon-copy',
            style: {
              color: '#3A84FF',
              fontSize: '14px',
              cursor: 'pointer',
            },
            onClick: () => copy(url),
          }),
        ]),
      ]),
      confirmText: t('确定'),
      infoType: 'success',
      quickClose: false,
      closeIcon: false,
      onConfirm() {
        initIdpsPlugins();
      },
    });
  } else {
    initIdpsPlugins();
  }
};

const handleDataSource = () => {
  router.push({ name: 'dataSource' });
};
</script>

<style lang="less" scoped>
.login-setting-wrapper {
  padding: 24px;

  .login-setting-content {
    padding: 24px;
    background: #fff;

    .item-box {
      .header {
        display: flex;
        align-items: center;
        justify-content: space-between;

        p {
          font-size: 14px;
          font-weight: 700;
          color: #313238;
        }
      }

      .login-box {
        display: flex;
        margin: 24px 0;
        flex-wrap: wrap;

        .login-item {
          position: relative;
          display: inline-block;
          width: 200px;
          margin-bottom: 16px;
          margin-left: 16px;
          text-align: center;
          border-radius: 2px;

          .login-content-disabled {
            &:hover {
              background: #F5F7FA !important;
            }
          }

          .login-content {
            position: relative;
            height: 80px;
            line-height: 80px;
            cursor: pointer;
            background: #F5F7FA;

            &:hover {
              background: #E1ECFF;
            }

            .box {
              display: flex;
              align-items: center;
              height: 100%;

              .logo-style {
                width: 24px;
                height: 24px;
                margin-left: 24px;
              }

              span {
                display: block;
                height: 22px;
                max-width: 80px;
                margin: 0 6px 0 12px;
                font-size: 14px;
                line-height: 22px;
                color: #313238;
              }

              .tag-info {
                background: #F0F5FF;

                :deep(.bk-tag-text) {
                  background: #F0F5FF;
                }
              }
            }

            .disabled-box {
              span {
                color: #C4C6CC !important;
              }

              .tag-info {
                background: #FAFBFD;
                border: 1px solid #DCDEE5;

                :deep(.bk-tag-text) {
                  color: #C4C6CC;
                  background: #FAFBFD;
                }
              }
            }

            .status-tag {
              position: absolute;
              top: 0;
              right: 0;
              background: #2DCB9D;
            }
          }
        }
      }
    }
  }
}

:deep(.bk-sideslider-title) {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-right: 24px;

  .bk-button {
    padding: 5px 17px !important;
  }
}
</style>
