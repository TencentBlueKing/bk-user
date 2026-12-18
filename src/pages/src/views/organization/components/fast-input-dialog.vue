<template>
  <bk-dialog
    :width="640"
    :height="485"
    :is-show="isShow"
    :title="$t('快速录入')"
    :theme="'primary'"
    :size="'medium'"
    :dialog-type="'process'"
    :current="currentId"
    :total-step="objectSteps.length"
    @closed="closed"
  >
    <div class="fast-input-dialog">
      <bk-steps
        class="fast-input-step"
        :cur-step="currentId"
        :steps="objectSteps"
      />
      <div
        v-if="currentId === 1"
        style="margin-top: 18px"
      >
        <div class="info-content theme">
          <i class="user-icon icon-info-i theme-icon" />
          <p>{{$t('快速将用户录入到')}}「{{ selectedOrgName }}」，{{$t('如需添加到其他组织，请使用')}}
            <label
              class="text-[#3A84FF] cursor-pointer"
              @click="importClick">{{$t('「导入」')}}</label>
            {{$t(' 功能。')}}
          </p>
          <p>{{$t('录入字段为 ')}}
            <label
              class="text-[#3A84FF] cursor-pointer"
              @click="() => goToSetting('field')">{{$t('设置 > 字段设置')}}</label>
            {{$t(' 中配置。')}}
          </p>
        </div>
        <div class="info-content">
          <p>{{$t('录入格式：')}}<label class="info-txt">
            <label v-for="(item, ind) in tipsInfo" :key="ind">
              <label
                v-bk-tooltips="{ content: item.tips, disabled: !item.tips }"
                :class="{ tips: item.tips }">
                {{item.display_name}}
              </label><label v-if="ind !== tipsInfo.length - 1"> + </label>
            </label>
          </label></p>
          <p>{{$t('信息之间使用逗号区隔，换行可输入多个用户，最多支持输入100个用户')}}</p>
        </div>
        <bk-form
          ref="formRef"
          form-type="vertical"
          :model="formData"
          :rules="rules"
        >
          <bk-form-item
            label=""
            property="val"
          >
            <bk-input
              v-model="formData.val"
              type="textarea"
              :rows="6"
              :resize="false"
              :placeholder="$t('输入案例：zhangsan, 张三, 10000@qq.com')"
            />
          </bk-form-item>
        </bk-form>
      </div>
      <Table
        v-else
        v-bkloading="{ loading: isLoading }"
        style="margin-top: 18px"
        :min-height="290"
        :columns="showColumns"
        :data="tableData"
        show-overflow-tooltip
        stripe
      >
      </Table>
    </div>
    <template #footer>
      <div class="flex justify-between" v-if="currentId > 1">
        <bk-button @click="handlePrev">
          {{ t('上一步') }}
        </bk-button>
        <div class="flex">
          <bk-button
            theme="primary"
            class="mr-[8px]"
            @click="confirm"
            :loading="isConfirmLoading">
            {{ t('确定录入') }}
          </bk-button>
          <bk-button @click="closed">
            {{ t('取消') }}
          </bk-button>
        </div>
      </div>
      <div class="flex justify-end" v-else>
        <bk-button theme="primary" class="mr-[8px]" @click="handleNext">
          {{ t('下一步') }}
        </bk-button>
        <bk-button @click="closed">
          {{ t('取消') }}
        </bk-button>
      </div>
    </template>
  </bk-dialog>
</template>

<script setup lang="tsx">
import { bkTooltips as vBkTooltips, Message } from 'bkui-vue';
import { computed, nextTick, ref, watch } from 'vue';

import { Table } from '@blueking/table';

import { CUSTOM_FIELD_DATA_TYPE } from '@/common/constant';
import { useValidate } from '@/hooks';
import { getFields } from '@/http';
import { batchCreatePreview, getFieldsTips, operationsCreate } from '@/http/organizationFiles';
import { t } from '@/language/index';
import router from '@/router';
import useOrganizationStore from '@/store/organization';
const props = defineProps({
  isShow: {
    type: Boolean,
    default: false,
  },
});
const emit = defineEmits(['update:isShow', 'success', 'click-import']);
const organizationStore = useOrganizationStore();
const tipsInfo = ref('');
const validate = useValidate();
const rules = {
  val: [validate.required],
};
const formRef = ref();
const tableData = ref([]);
const formData = ref({
  val: '',
});
const objectSteps = ref([
  { title: t('录入用户'), icon: 1 },
  { title: t('预览确认'), icon: 2 },
]);
const isLoading = ref(false);
const currentId = ref(1);
const selectedOrgName = computed(() => organizationStore.selectedOrg.deptName);
watch(() => props.isShow, async (val) => {
  if (val) {
    currentId.value = 1;
    formData.value.val = '';
    nextTick(() => {
      formRef.value?.clearValidate();
    });
    const res = await getFieldsTips();
    tipsInfo.value = (res.data || []);
    tableData.value = [];
    initEnumFieldMap();
  }
});
const showColumns = computed(() => {
  const columns = [];
  tipsInfo.value.map(item => columns.push({ label: item.display_name, field: item.name }));
  return columns;
});
const handleNext = async () => {
  const valid = await formRef.value?.validate?.().catch(() => false);
  if (!valid) return;
  if (!!formData.value.val && (currentId.value < objectSteps.value.length)) {
    isLoading.value = true;
    const param = {
      user_infos: formData.value.val.split('\n'),
      department_id: organizationStore.selectedOrg.deptId,
    };
    try {
      const res = await batchCreatePreview(organizationStore.selectedOrg.dataSourceId, param);
      const sourceData = res.data.map(item => Object.assign({}, item, item.extras));
      const transformData = transformEnumFields(sourceData);
      tableData.value = transformData;
      currentId.value += 1;
    } catch (e) {
      console.error(e);
    } finally {
      isLoading.value = false;
    }
  }
};

/** data_type为enum的字段 */
const enumFieldMap = ref();
/** data_type为enum的字段，其对应的数据转换方法 */
const enumFieldLookUp: Record<string, <T extends Array<any>>(value: T) => string> = {};
/** 初始化enumFieldMap和enumFieldLookUp的数据 */
const initEnumFieldMap = async () => {
  const res = await getFields();
  const ENUM_FIELD = CUSTOM_FIELD_DATA_TYPE.ENUM;
  const { builtin_fields: builtinFields, custom_fields: customFields } = res.data || {};
  enumFieldMap.value = [...builtinFields, ...customFields].reduce((map, field) => {
    if (field.data_type === ENUM_FIELD) {
      map.set(field.name, field);
    }
    return map;
  }, new Map());

  // 挑选出column中所有的enum
  for (const column of showColumns.value) {
    if (enumFieldMap.value.has(column.field)) {
      enumFieldLookUp[column.field] = (value: Array<any> | number | string): string => {
        // 支持 enum 结果为多选的清空
        if (value instanceof Array) {
          return enumFieldMap.value.get(column.field).reduce((
            arr: string[],
            option: {
              id: any,
              value: string
            },
          ) => {
            if (value.includes(option.value)) {
              arr.push(option.value);
            }
            return arr;
          }, [])
            .join(', ');
        }
        // eslint-disable-next-line @typescript-eslint/no-unused-expressions
        return enumFieldMap.value.get(column.field).options.find((option: {
          id: any,
          value: string
        }) => option.id === value)?.value;
      };
    }
  }
};
/**
 * 把data_type为Enum的字段，根据其enum id转为enum value 用于预览展示
 */
const transformEnumFields = data => data.map((item) => {
  const curItem: Record<string, any> = {};
  for (const [key, value] of Object.entries(item)) {
    curItem[key] = enumFieldLookUp[key]?.(value) || value;
  }
  return curItem;
});

const handlePrev = () => {
  if (currentId.value > 1) {
    currentId.value -= 1;
  }
};
const isConfirmLoading = ref(false);
const confirm = async () => {
  isConfirmLoading.value = true;
  try {
    const param = {
      user_infos: formData.value.val.split('\n'),
      department_id: organizationStore.selectedOrg.deptId,
    };
    await operationsCreate(organizationStore.selectedOrg.dataSourceId, param);
    emit('success');
    Message({ theme: 'success', message: t('录入成功') });
  } catch (err) {
    console.error(err);
  } finally {
    isConfirmLoading.value = false;
  }
};
const closed = () => {
  emit('update:isShow', false);
};
const goToSetting = (name: string) => {
  router.push({
    name,
    query: {
      id: organizationStore.selectedOrg.dataSourceId,
    },
  });
};

const importClick = () => {
  closed();
  emit('click-import');
};
</script>
<style lang="less" scoped>
.fast-input-dialog {
  .fast-input-step {
    width: 60%;
    margin: 0 auto;
  }

  .info-content {
    padding: 12px;
    margin: 12px 0;
    font-size: 12px;
    color: #63656E;
    background: #F5F7FA;
    border-radius: 2px;

    .info-txt {
      color: #313238;

      .tips {
        border-bottom: 1px dashed #979BA5;
      }
    }

    p {
      line-height: 24px;
    }
  }

  .theme {
    position: relative;
    padding: 6px 12px 6px 30px;
    background: #F0F8FF;
    border: 1px solid #C5DAFF;
    border-radius: 2px;

    .theme-icon {
      position: absolute;
      top: 12px;
      left: 8px;
      font-size: 14px;
      color: #3A84FF;
    }
  }
}

:deep(.bk-dialog-next) {
  float: none;
  color: #fff;
  background-color: #3A84FF;
}
</style>
