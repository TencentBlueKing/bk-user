<template>
  <div v-clickoutside="handleClickOutside">
    <bk-dropdown
      class="mr-[16px]"
      trigger="manual"
      :is-show="dropdownVisible"
      @hide="() => (state.logoutDropdown = false)"
      @show="() => (state.logoutDropdown = true)">
      <bk-button @click="dropdownVisible = !dropdownVisible" :disabled="selectList.length === 0">
        <div :class="['help-info', { 'active-username': state.logoutDropdown }]">
          <span class="help-info-name"> {{ $t('批量操作') }}</span>
          <AngleDown class="angle-down-icon" />
        </div>
      </bk-button>
      <template #content>
        <div class="batch-operate-menu">
          <bk-button
            v-if="!organizationStore.isTenantLevel"
            text
            class="batch-operate-item"
            :disabled="moveOrgDisabledConfig.disabled"
            v-bk-tooltips="moveOrgDisabledConfig.tooltips"
            @click="handleMoveOrg"
          >
            {{ $t('移动至组织') }}
          </bk-button>
          <bk-button
            v-if="!organizationStore.isTenantLevel"
            text
            class="batch-operate-item"
            :disabled="resetPasswordDisabledConfig.disabled"
            v-bk-tooltips="resetPasswordDisabledConfig.tooltips"
            @click="handleResetPassword"
          >
            {{ $t('重置密码') }}
          </bk-button>
          <bk-button
            v-if="!organizationStore.isTenantLevel"
            text
            class="batch-operate-item"
            :disabled="batchInfoDisabledConfig.disabled"
            v-bk-tooltips="batchInfoDisabledConfig.tooltips"
            @click="handleBatchInfo"
          >
            {{ $t('修改用户信息') }}
          </bk-button>
          <bk-button
            text
            class="batch-operate-item"
            @click="handleBatchEnable"
          >
            {{ $t('启用') }}
          </bk-button>
          <bk-button
            text
            class="batch-operate-item"
            @click="handleBatchDisable"
          >
            {{ $t('停用') }}
          </bk-button>
          <bk-button
            v-if="!organizationStore.isTenantLevel"
            text
            class="batch-operate-item"
            :disabled="deleteDisabledConfig.disabled"
            v-bk-tooltips="deleteDisabledConfig.tooltips"
            @click="handleBatchDelete"
          >
            {{ $t('删除') }}
          </bk-button>
          <!-- 批量操作如果有外部数据源的用户，只能启用停用和续期，续期对所有数据源开放，不再 disabled -->
          <bk-button
            text
            class="batch-operate-item"
            @click="handleBatchRenewal"
          >
            {{ $t('续期') }}
          </bk-button>
        </div>
      </template>
    </bk-dropdown>
    <!-- 批量重置密码弹框 -->
    <ResetPasswordDialog
      v-model:is-show="batchPasswordDialogShow"
      :loading="isResetPasswordLoading"
      :password-tips="passwordTips"
      :data-source-id="dataSourceId"
      @confirm="handleBatchResetPasswordConfirm"
    />
    <!-- 批量修改信息弹窗 -->
    <bk-dialog
      :width="500"
      :is-show="batchInfo"
      :title="$t('批量修改用户信息')"
      :theme="'primary'"
      :size="'normal'"
      :height="200"
      @closed="cancelBatchInfo"
      @confirm="confirmBatchInfo"
    >
      <bk-dropdown
        class="info-dropdown"
        :is-show="userInfoVisible"
        trigger="manual"
        :popover-options="{ width: '452' }">
        <bk-button class="mr-[24px] info-button" @click="userInfoVisible = !userInfoVisible">
          <i class="user-icon icon-add-2 mr8 text-[#3A84FF]" />
          <span class="text-[#3A84FF]"> {{ $t('新增批量修改字段') }}</span>
        </bk-button>
        <template #content>
          <bk-dropdown-menu>
            <bk-dropdown-item
              v-for="(item, index) in userInfoOptions"
              :key="index"
              :class="{ 'is-selected': item.selected, 'is-disabled': getOptionDisabled(item) }"
              @click="selectOption(item)"
            >
              {{ item.text }}
              <i v-if="item.selected" class="user-icon icon-check-line" />

            </bk-dropdown-item>
          </bk-dropdown-menu>
        </template>
      </bk-dropdown>
      <bk-form
        form-type="vertical"
        ref="infoFormRef"
        :model="infoFormData"
        :rules="rules">
        <bk-form-item v-if="selectedOption === 'date'" :label="$t('账号过期时间')">
          <LocalDatePicker
            v-model="infoFormData.dateTime"
            type="date"
            :placeholder="$t('选择日期')"
            format="yyyy-MM-dd HH:mm:ss"
            append-to-body
          />
        </bk-form-item>
        <bk-form-item v-if="selectedOption === 'leader'" :label="$t('直属上级')">
          <bk-select
            v-model="infoFormData.leader"
            filterable
            multiple
            :loading="leaderLoading"
            :input-search="false"
            multiple-mode="tag"
            collapse-tags
            id-key="id">
            <template #tagRender="{ value }">
              <DisplayName :user-id="value" />
            </template>
            <bk-option
              v-for="item in leaderList"
              :key="item.id"
              :value="item.id">
              <DisplayName :user-id="item.id" />
            </bk-option>
          </bk-select>
        </bk-form-item>
        <CustomField
          v-if="selectedOption === 'custom' && infoFormData.customField?.[0]"
          :item="infoFormData.customField[0]"
          :label="infoFormData.customField[0].display_name"
          :property="infoFormData.customField[0].name"
          :disabled="!infoFormData.customField[0].manager_editable"
          :enable-leave-confirm="false"
        />
      </bk-form>
    </bk-dialog>
    <!-- 批量续期弹窗 -->
    <BatchRenewal
      v-model:is-show-renewal="isShowRenewal"
      @batch-renewal="handleRenewal"
      :user-ids="userIds"
      :data-source-id="dataSourceId" />
  </div>
</template>


<script setup lang="ts">
import { clickoutside as vClickoutside, InfoBox, Message } from 'bkui-vue';
import { AngleDown } from 'bkui-vue/lib/icon';
import dayjs from 'dayjs';
import { computed, onMounted, reactive, ref, watch } from 'vue';

import BatchRenewal from './batch-renewal.vue';

import CustomField from '@/components/custom-fields/custom-field.vue';
import DisplayName from '@/components/display-name.vue';
import LocalDatePicker from '@/components/LocalDatePicker.vue';
import ResetPasswordDialog from '@/components/ResetPasswordDialog.vue';
import { type ExtrasCustomFields, useCustomFields } from '@/hooks';
import { batchAccountExpired, batchCustomField, batchDeleteUser, batchLeader, batchResetPassword, batchUpdateStatus, getOptionalUsers, passwordRule, putBatchUpdate } from '@/http/organizationFiles';
import { getFields } from '@/http/settingFiles';
import { TenantsUserItemData } from '@/http/types/organizationFiles';
import { t } from '@/language/index';
import useOrganizationStore from '@/store/organization';

interface IProps {
  selectList: TenantsUserItemData[];
  dataSourceId?: number;
}

const props = defineProps<IProps>();

const emits = defineEmits(['updateNode', 'addNode', 'deleteNode', 'moveOrg', 'reloadList']);

const organizationStore = useOrganizationStore();
const { getSubmitValue, resolveFields } = useCustomFields();

/** 当前选中的是否包含非本地数据源 */
const isSelectedNotLocalSource = computed(() => (
  props.selectList.some(item => !organizationStore.isEqualLocalSourceId(item.data_source_id))
));

const userIds = computed(() => props.selectList.map((item: any) => item.id as string));
const state = reactive({
  logoutDropdown: false,
  helpDropdown: false,
  languageDropdown: false,
});;

const batchPasswordDialogShow = ref(false); // 修改密码弹窗
const batchInfo = ref(false); // 修改用户信息弹窗
const userInfoVisible = ref(false);
const selectedOption = ref();
const passwordTips = ref([]);
const extrasList = ref<ExtrasCustomFields[]>([]);
interface InfoFormData {
  dateTime?: string
  leader?: string[]
  customField: ExtrasCustomFields[]
  [key: string]: unknown
}
const infoFormData = ref<InfoFormData>({ customField: [] });
const leaderList = ref([]);
const leaderLoading = ref(false);
/** 本轮弹窗内是否已拉取过 leader 列表（重新打开弹窗时重置） */
let leaderListFetched = false;
const rules = ref({});
const infoFormRef = ref();
const dropdownVisible = ref(false);
const isShowRenewal = ref(false);
const userInfoOptions = ref([
  { text: t('账号过期时间'), type: 'date', selected: false },
  { text: t('直属上级'), type: 'leader', selected: false },
]);

/**
 * @description 本地数据源是否启用了账密登录
 */
const isEnabledPassword = computed(() => (
  !!organizationStore.getDataSourceInfo(props.dataSourceId)?.enable_password
));

/**
 * 移动至组织按钮禁用配置
 * 规则：如果当前选中外部数据源，禁用按钮
 */
const moveOrgDisabledConfig = computed(() => {
  const disabled = isSelectedNotLocalSource.value;
  return {
    disabled,
    tooltips: {
      content: disabled ? t('非本地数据源，无法移动至组织') : '',
      disabled: !disabled,
    },
  };
});

/**
 * 重置密码按钮禁用配置
 * 规则优先级：
 * 1. 如果当前选中外部数据源（isSelectedNotLocalSource），优先提示"非本地数据源，无法重置密码"
 * 2. 如果不满足规则 1，再判断本地数据源是否启用账密登录（isEnabledPassword），未启用则提示"当前数据源未启用账密登录，无法重置密码"
 */
const resetPasswordDisabledConfig = computed(() => {
  // 优先判断是否为外部数据源
  if (isSelectedNotLocalSource.value) {
    return {
      disabled: true,
      tooltips: {
        content: t('非本地数据源，无法重置密码'),
        disabled: false,
      },
    };
  }
  // 再判断是否启用账密登录
  const disabled = !isEnabledPassword.value;
  return {
    disabled,
    tooltips: {
      content: disabled ? t('当前数据源未启用账密登录，无法重置密码') : '',
      disabled: !disabled,
    },
  };
});

/**
 * 删除按钮禁用配置
 * 规则：如果当前选中外部数据源，禁用按钮
 */
const deleteDisabledConfig = computed(() => {
  const disabled = isSelectedNotLocalSource.value;
  return {
    disabled,
    tooltips: {
      content: disabled ? t('非本地数据源，无法删除') : '',
      disabled: !disabled,
    },
  };
});

/**
 * 修改用户信息按钮禁用配置
 * 规则：如果当前选中外部数据源，禁用按钮
 */
const batchInfoDisabledConfig = computed(() => {
  const disabled = isSelectedNotLocalSource.value;
  return {
    disabled,
    tooltips: {
      content: disabled ? t('非本地数据源，无法修改用户信息') : '',
      disabled: !disabled,
    },
  };
});

/**
 * 移动至组织
 */
const handleMoveOrg = () => {
  emits('moveOrg', { confirmFn: putBatchUpdate });
};

/**
 * 重置密码
 */
const handleResetPassword = () => {
  batchPasswordDialogShow.value = true;
  passwordRule(userIds.value[0]).then((res) => {
    passwordTips.value = res.data?.rule_tips;
  });
};

/**
 * 修改用户信息
 */
const handleBatchInfo = () => {
  // 重新打开弹窗后 leader 列表需重新拉取
  leaderListFetched = false;
  batchInfo.value = true;
};

/**
 * 批量启用
 */
const handleBatchEnable = () => {
  confirmBatchAction('enable');
};

/**
 * 批量停用
 */
const handleBatchDisable = () => {
  confirmBatchAction('disabled');
};

/**
 * 批量删除
 */
const handleBatchDelete = () => {
  confirmBatchAction('delete');
};

/**
 * 批量续期
 */
const handleBatchRenewal = () => {
  isShowRenewal.value = true;
};

onMounted(async () => {
  const fieldsRes = await getFields();
  // 批量修改不绑定具体用户，只根据字段定义初始化空编辑值
  extrasList.value = resolveFields({}, fieldsRes.data.custom_fields);
  extrasList.value.forEach((item) => {
    userInfoOptions.value.push({
      text: item.display_name,
      id: item.id,
      type: 'custom',
      selected: false,
    });
  });
});

/** 拉取可选 leader 列表；本轮弹窗内已拉取过则跳过（切换操作项不重复请求） */
const getOptionalLeaderList = async () => {
  if (leaderListFetched) return;
  leaderListFetched = true;
  leaderList.value = [];
  leaderLoading.value = true;
  try {
    const res = await getOptionalUsers(props.dataSourceId, {});
    leaderList.value = res.data;
  } catch (e) {
    console.error(e);
    // 拉取失败允许再次选中时重试
    leaderListFetched = false;
  } finally {
    leaderLoading.value = false;
  }
};

watch(infoFormData, (val) => {
  val?.customField?.forEach((item) => {
    val[item.name] = item.value;
  });
}, { deep: true, immediate: true });

const getOptionDisabled = item => isSelectedNotLocalSource.value && item.type === 'leader';

const selectOption = (selectedItem) => {
  if (getOptionDisabled(selectedItem)) {
    userInfoVisible.value = false;
    return;
  }
  userInfoOptions.value.forEach(item => item.selected = false);
  selectedItem.selected = true;
  userInfoVisible.value = false;
  selectedOption.value = selectedItem.type;
  if (selectedItem.type === 'custom') {
    const field = extrasList.value.find(option => option.display_name === selectedItem.text);
    infoFormData.value.customField = field ? [field] : [];
  }
  if (selectedItem.type === 'leader') {
    getOptionalLeaderList();
  }
};

const handleClickOutside = () => {
  setTimeout(() => {
    dropdownVisible.value = false;
  });
};

const isResetPasswordLoading = ref(false);
/**
 * 批量重置密码确认
 */
const handleBatchResetPasswordConfirm = async (password: string) => {
  try {
    isResetPasswordLoading.value = true;
    const params = {
      user_ids: userIds.value,
      password,
    };
    await batchResetPassword(props.dataSourceId, params);
    batchPasswordDialogShow.value = false;
    Message({ theme: 'success', message: t('重置密码成功') });
    emits('reloadList');
  } catch (e) {
    console.warn(e);
  } finally {
    isResetPasswordLoading.value = false;
  }
};

const cancelBatchInfo = () => {
  userInfoVisible.value = false;
  batchInfo.value = false;
};

/**
 * 修改用户信息
 */
const confirmBatchInfo = () => {
  const params = { user_ids: userIds.value };

  const actions = {
    date: () => {
      params.account_expired_at = dayjs(infoFormData.value.dateTime).format('YYYY-MM-DD HH:mm:ss');
      return batchAccountExpired(params);
    },
    leader: () => batchLeader(props.dataSourceId, {
      user_ids: userIds.value,
      leader_ids: infoFormData.value.leader,
    }),
    custom: async () => {
      await infoFormRef.value.validate();
      const customField = infoFormData.value.customField[0];
      const { name = '' } = customField || {};
      params.field_name = name;
      params.value = { [name]: customField ? getSubmitValue(customField) : '' };
      return batchCustomField(props.dataSourceId, params);
    },
  };

  const action = actions[selectedOption.value];

  if (action) {
    action().then(() => {
      batchInfo.value = false;
      selectedOption.value = '';
      userInfoOptions.value.forEach(item => item.selected = false);
      Message({ theme: 'success', message: t('更新成功') });
      emits('reloadList');
    });
  }
};

/**
 * 批量启用/停用/删除
 */
const confirmBatchAction = (actionType: string) => {
  const actions = {
    enable: {
      title: t('确认批量启用所选用户？'),
      confirmText: t('启用'),
      params: {
        user_ids: userIds.value,
        status: 'enabled',
      },
    },
    disabled: {
      title: t('确认批量停用所选用户？'),
      confirmText: t('停用'),
      params: {
        user_ids: userIds.value,
        status: 'disabled',
      },
    },
    delete: {
      title: t('确认批量删除用户？'),
      confirmText: t('删除'),
      params: userIds.value?.join(','),
    },
  }[actionType];

  InfoBox({
    title: actions.title,
    theme: 'danger',
    confirmText: actions.confirmText,
    cancelText: t('取消'),
    onConfirm: () => {
      switch (actionType) {
        case 'delete':
          batchDeleteUser(props.dataSourceId, {
            user_ids: userIds.value?.join(','),
          })
            .then(() => {
              emits('reloadList');
            });
          return;
        case 'enable':
        case 'disabled':
          batchUpdateStatus(actions.params)
            .then(() => {
              emits('reloadList');
            });
          return;
      }
    },
  });
};

const handleRenewal = () => {
  selectedOption.value = '';
  userInfoOptions.value.forEach(item => item.selected = false);
  Message({ theme: 'success', message: t('更新成功') });
  emits('reloadList');
};

</script>

<style lang="less" scoped>
.is-error {
  border-color: #ea3636;
}
:deep(.copy-icon) {
  right: 25px !important;
}
.info-dropdown {
  width: 100%;
  margin-bottom: 24px;
  .info-button {
    width: 100%;
    background: #F0F5FF;
    border: 1px solid #fff;
    &:hover {
      background: #E1ECFF;
    }
  }
}
.help-info {
  display: flex;
  align-items: center;
  .angle-down-icon {
    font-size: 22px;
    color: #979BA5;
  }
}
.active-username {
  cursor: pointer;
  .angle-down-icon {
    transform: rotate(180deg);
    transition: all 0.2s;
  }
}
.is-selected {
  color: #3A84ff !important;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.is-disabled {
  color: #c4c6cc !important;
  cursor: not-allowed;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.icon-check-line {
  font-size: 14px
}

.batch-operate-menu {
  display: flex;
  flex-direction: column;
  gap: 0;
  /* 锁定最小宽度：不同层级可见项数量不同，避免面板宽度跳动 */
  min-width: 96px;

  .batch-operate-item {
    display: block;
    width: 100%;
    height: 32px;
    padding: 0 12px;
    line-height: 32px;
    color: #63656E;
    text-align: left;
    border-radius: 0;

    &:hover {
      background: #F5F7FA;
    }

    &.is-disabled {
      color: #c4c6cc;
    }
  }
}
</style>
