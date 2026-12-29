<template>
  <div class="operation-wrapper">
    <bk-form
      class="operation-content user-scroll-y"
      ref="formRef"
      form-type="vertical"
      :model="formData"
      :rules="rules">
      <div class="flex justify-between">
        <div class="w-[424px]">
          <bk-form-item v-if="formData.id" :label="$t('用户ID')" :min-width="280">
            <bk-input
              v-model="formData.id"
              disabled
            />
          </bk-form-item>
          <bk-form-item :label="$t('用户名')" property="username" required>
            <bk-input
              v-model="formData.username"
              :placeholder="validate.userName.message"
              :disabled="formData.id"
              @focus="handleChange"
            />
          </bk-form-item>
        </div>
        <UploadImg
          v-model:value="formData.logo"
          class="mt-[26px]"
          @success="handleChange"
          @delete="handleChange"
        />
      </div>
      <bk-form-item :label="$t('姓名')" property="full_name" required>
        <bk-input
          v-model="formData.full_name"
          :placeholder="validate.name.message"
          @focus="handleChange"
        />
      </bk-form-item>
      <bk-form-item :label="$t('邮箱')" property="email" required>
        <bk-input
          v-model="formData.email"
          @focus="handleChange"
        />
      </bk-form-item>
      <bk-form-item :label="$t('手机号')">
        <PhoneInput
          :form-data="formData"
          :tel-error="telError"
          :required="false"
          @change-country-code="changeCountryCode"
          @change-tel-error="changeTelError" />
      </bk-form-item>
      <div class="form-item-flex">
        <bk-form-item :label="$t('所属组织')">
          <bk-select
            v-model="formData.department_ids"
            filterable
            multiple
            :input-search="false"
            multiple-mode="tag"
            collapse-tags
            :list="departmentsList"
            id-key="id"
            display-key="organization_path"
            :remote-method="searchDepartments"
            @change="handleChange">
          </bk-select>
        </bk-form-item>
        <bk-form-item :label="$t('直属上级')">
          <bk-select
            v-model="formData.leader_ids"
            filterable
            multiple
            :input-search="false"
            multiple-mode="tag"
            collapse-tags
            id-key="id"
            :remote-method="searchLeaders"
            @change="handleChange">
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
      </div>
      <div class="form-item-flex">
        <bk-form-item :label="$t('账号过期时间')">
          <LocalDatePicker
            v-model="formData.account_expired_at"
            :placeholder="$t('选择日期时间')"
            type="datetime"
            format="yyyy-MM-dd HH:mm:ss"
            :disabled-date="disabledDate"
          />
        </bk-form-item>
        <bk-form-item :label="$t('密码过期时间')" v-if="formData.password_expired_at">
          <bk-date-picker
            v-model="formData.password_expired_at"
            :placeholder="$t('选择日期时间')"
            type="datetime"
            format="yyyy-MM-dd HH:mm:ss"
            :disabled="true">
          </bk-date-picker>
        </bk-form-item>
      </div>
      <CustomField
        v-for="item in formData.extras"
        :key="item.name"
        :item="item"
        :label="item.display_name"
        :property="item.name"
        :disabled="!item.manager_editable"
      />
    </bk-form>
    <div class="footer">
      <bk-button theme="primary" @click="handleSubmit" :loading="isLoading" :disabled="isDisabled">
        {{ $t('保存') }}
      </bk-button>
      <bk-button @click="emit('handleCancelEdit')">
        {{ $t('取消') }}
      </bk-button>
    </div>
  </div>
</template>

<script setup lang="tsx">
import { onMounted, reactive, ref, watch } from 'vue';

import CustomField from '@/components/custom-fields/custom-field.vue';
import DisplayName from '@/components/display-name.vue';
import LocalDatePicker from '@/components/LocalDatePicker.vue';
import PhoneInput from '@/components/phoneInput.vue';
import UploadImg from '@/components/upload-img.vue';
import { useCustomFields, useValidate } from '@/hooks';
import {
  getOptionalUsers,
  optionalDepartmentsList,
  updateTenantsUserDetail,
} from '@/http/organizationFiles';
import { t } from '@/language/index';
const props = defineProps({
  detailsInfo: {
    type: Object,
    default: {},
  },
  dataSourceId: {
    type: Number,
    default: undefined,
  },
});

const emit = defineEmits(['handleCancelEdit', 'updateUsers']);

const validate = useValidate();
const { buildExtrasPayload } = useCustomFields();
const formRef = ref();
const departmentsList = ref([]);
const leaderList = ref([]);

const formData = reactive({
  ...props.detailsInfo,
});
const originalData = { ...props.detailsInfo,  extras: JSON.parse(JSON.stringify(props.detailsInfo.extras)) };
const isDisabled = ref(true);
const rules = ref({
  username: [validate.required, validate.userName],
  full_name: [validate.required, validate.name],
  email: [validate.emailNotRequired],
});

const isLoading = ref(false);
const disabledDate = date => date.valueOf() < Date.now();

watch(formData, (val) => {
  val.extras.forEach((item) => {
    val[item.name] = item.value;
    if (item.required) {
      rules.value[item.name] = [validate.required];
    }
  });
  isDisabled.value = originalData.id ? JSON.stringify(originalData) === JSON.stringify(formData) : false;
  window.changeInput = !isDisabled.value;
}, { deep: true, immediate: true });

onMounted(() => {
  getOptionalDepartmentsList();
  getOptionalLeaderList();
});

const changeCountryCode = (code: string) => {
  formData.phone_country_code = code;
};

const telError = ref(false);

const changeTelError = (value: boolean) => {
  telError.value = value;
};
const getOptionalDepartmentsList = (value = '') => {
  optionalDepartmentsList(props.dataSourceId, {
    // 关键字为空时不传，避免后端非空校验失败
    keyword: value || undefined,
  }).then((res) => {
    const dataMap = new Map();
    res.data.forEach((item) => {
      dataMap.set(item.id, item);
    });
    // 补充departmentList没有的部门
    if (props.detailsInfo.departments && Array.isArray(props.detailsInfo.departments)) {
      props.detailsInfo.departments.forEach((item) => {
        if (!dataMap.has(item.id)) {
          dataMap.set(item.id, item);
        }
      });
    }
    departmentsList.value = Array.from(dataMap.values());
  })
    .catch((e) => {
      console.warn(e);
    });
};
const getOptionalLeaderList = (value = '') => {
  getOptionalUsers(props.dataSourceId, {
    keyword: value || undefined, excluded_user_id: formData.id,
  }).then((res) => {
    leaderList.value = res.data;
  })
    .catch((e) => {
      console.warn(e);
    });
};
const searchDepartments = (value: string) => {
  getOptionalDepartmentsList(value);
};
const searchLeaders = (value: string) => {
  getOptionalLeaderList(value);
};

const handleSubmit = async () => {
  try {
    const valid = await formRef.value?.validate?.().catch(() => false);
    if (!valid) return;
    if (telError.value) return;
    isLoading.value = true;
    const { id, status, extras, departments, leaders, ...param } = formData;
    // 按字段类型规范化空值，避免枚举提交 ''/[] 触发后端校验失败
    const extraData = buildExtrasPayload(extras);
    await updateTenantsUserDetail(id, { ...param, extras: extraData });
    emit('updateUsers', t('更新成功'));
  } catch (err) {
    console.error(err);
  } finally {
    isLoading.value = false;
  }
};

const handleChange = () => {
  window.changeInput = true;
};
</script>
  <style lang="less">
  .tag-item-tpl {
    height: 32px;
    padding: 0 8px;
    line-height: 32px;
    color: #63656e;
  }
  </style>
  <style lang="less" scoped>
.operation-content {
  max-height: calc(100vh - 125px);
  padding: 28px 40px;
}

.operation-wrapper {
  .footer {
    padding-left: 40px;
    margin-top: 32px;

    .bk-button {
      width: 88px;
      margin-right: 8px;
    }
  }
}

.form-item-flex {
  display: flex;
  justify-content: space-between;

  .bk-form-item {
    width: 268px;
  }
}

::v-deep .bk-upload__tip {
  width: 0;
  color: #999
}
  </style>
