<template>
  <div>
    <bk-form-item
      v-for="(item, index) in extras"
      :key="index"
      :label="item.display_name"
      :property="item.name"
      :required="item.required"
      :rules="rules.default">
      <!-- :property="`extras.${index}.default`" -->
      <bk-input
        v-if="item.data_type === CUSTOM_FIELD_DATA_TYPE.STRING"
        v-model.trim="item.value"
        :maxlength="64"
        :disabled="!item.manager_editable"
        @focus="handleChange"
      />
      <bk-input
        v-else-if="item.data_type === CUSTOM_FIELD_DATA_TYPE.NUMBER"
        type="number"
        v-model.trim="item.value"
        :disabled="!item.manager_editable"
        :max="4294967296"
        :min="0"
        @focus="handleChange"
      />
      <bk-select
        v-else
        v-model="item.value"
        :clearable="!item.required"
        :multiple="item.data_type === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM"
        :disabled="!item.manager_editable"
        @change="handleChange">
        <bk-option
          v-for="(option, i) in item.options"
          :key="i"
          :id="option.id"
          :name="option.value">
        </bk-option>
      </bk-select>
    </bk-form-item>
  </div>
</template>

<script setup lang="ts">
import { CUSTOM_FIELD_DATA_TYPE } from '@/common/constant';
import type { CustomFieldDataType } from '@/http/types/personalCenterFiles';

interface CustomFieldItem {
  name: string
  display_name: string
  data_type: CustomFieldDataType
  required?: boolean
  manager_editable?: boolean
  value?: string | number | string[] | null
  options?: {
    id: string
    value: string
  }[]
}

interface Props {
  extras?: CustomFieldItem[]
  rules?: Record<string, any>
}

withDefaults(defineProps<Props>(), {
  extras: () => [],
  rules: () => ({}),
});

const handleChange = () => {
  window.changeInput = true;
};
</script>

<style>

</style>
