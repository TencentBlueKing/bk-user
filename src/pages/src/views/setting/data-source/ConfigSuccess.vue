<template>
  <div class="success-wrapper" v-bkloading="{ loading: isLoading }">
    <div class="content">
      <i class="user-icon icon-duihao-2" />
      <p class="title">{{ title }}</p>
      <QuickLoginConfig
        v-if="isCreate"
        ref="loginConfigRef"
        class="mt-[24px]"
        :data-source-id="props.dataSourceId"
        :is-local="props.isLocal"
        @loading="isLoading = true"
        @ready="isLoading = false"
      />
      <div class="mt-[24px]">
        <bk-button
          v-if="!isLocal"
          class="mr-[8px]"
          theme="primary"
          :disabled="operating"
          @click="handleOperate('dataSource', true)"
        >
          {{ $t('保存并同步') }}
        </bk-button>
        <bk-button
          v-if="isLocal && isCreate"
          class="mr-[8px]"
          theme="primary"
          :disabled="operating"
          @click="handleSaveOnly"
        >
          {{ $t('保存') }}
        </bk-button>
        <bk-button
          class="mr-[8px]"
          theme="primary"
          :disabled="operating"
          @click="handleOperate('login')"
        >
          {{ $t('登录配置') }}
        </bk-button>
        <bk-button :disabled="operating" @click="handleOperate('organization')">
          {{ $t('查看组织架构') }}
        </bk-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { Message } from 'bkui-vue';
import { onMounted, ref } from 'vue';

import QuickLoginConfig from './components/QuickLoginConfig.vue';

import { postOperationsSync } from '@/http/dataSourceFiles';
import { t } from '@/language/index';
import router from '@/router';

interface IProps {
  title: string;
  dataSourceId: number;
  /** 本地数据源不展示「保存并同步」，账密登录快捷勾选仅本地数据源可用，由父组件按数据源类型传入 */
  isLocal?: boolean;
  /** 是否为新建成功；更新成功沿用原有展示，不出现认证源快捷配置 */
  isCreate?: boolean;
}

const props = withDefaults(defineProps<IProps>(), {
  title: '',
  isLocal: false,
  isCreate: false,
});

const isLoading = ref(true);
const btnLoading = ref(false);
const loginConfigRef = ref<InstanceType<typeof QuickLoginConfig>>();
/** 三个操作按钮的执行中状态，执行中禁用入口 */
const operating = ref(false);

// 「保存并同步」离开本页前会先保存快捷认证源配置（见 saveBeforeLeave）
const handleSave = async () => {
  btnLoading.value = true;
  try {
    await loginConfigRef.value?.save();
  } catch (error) {
    console.error(error);
  } finally {
    btnLoading.value = false;
  }
};

// 有未保存编辑时先保存；保存失败（如校验不通过）返回 false 留在本页
const saveBeforeLeave = async () => {
  if (!window.changeInput) {
    return true;
  }
  await handleSave();
  return !window.changeInput;
};

// 本地数据源的「保存」：只落库快捷认证源配置，不同步也不离开
const handleSaveOnly = async () => {
  if (operating.value) return;
  operating.value = true;
  try {
    const savedAny = await loginConfigRef.value?.save();
    if (!savedAny) {
      Message({ theme: 'warning', message: t('没有需要保存的更改') });
    }
  } catch (error) {
    console.error(error);
  } finally {
    operating.value = false;
  }
};

// 三个操作按钮共用：仅「保存并同步」先落库快捷认证源配置再触发同步；另两个按钮等同于取消，不保存直接离开
const handleOperate = async (routeName: string, needSync = false) => {
  if (operating.value) return;
  operating.value = true;
  try {
    if (needSync) {
      if (!await saveBeforeLeave()) {
        return;
      }
      const res = await postOperationsSync(props.dataSourceId);
      Message({ theme: res.data.status, message: res.data.summary });
    }
    router.push({ name: routeName });
  } finally {
    operating.value = false;
  }
};

onMounted(() => {
  // 更新成功沿用原有展示，不挂载快捷配置，加载态在这里结束
  if (!props.isCreate) {
    isLoading.value = false;
  }
});
</script>

<style lang="less" scoped>
.success-wrapper {
  position: relative;
  width: 100%;
  height: calc(100vh - var(--header-height) - var(--breadcrumbs-height) - 32px);
  min-height: 400px;
  text-align: center;
  background: #fff;

  .content {
    position: absolute;
    top: 50%;
    left: 50%;
    // 固定为匹配卡片宽度：勾选/取消勾选时内容块宽度不变，避免水平居中位置跳动
    width: 560px;
    transform: translate(-50%, -50%);

    .icon-duihao-2 {
      font-size: 56px;
      color: #2DCB56;
    }

    .title {
      margin: 21px 0 6px;
      font-size: 16px;
      color: #000;
    }
  }
}
</style>
