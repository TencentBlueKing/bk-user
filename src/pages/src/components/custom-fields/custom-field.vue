<template>
  <bk-form-item
    :label="label"
    :property="property"
    :required="field.required"
    :rules="requiredRules">
    <bk-input
      v-if="field.data_type === CUSTOM_FIELD_DATA_TYPE.STRING"
      v-model.trim="field.value"
      :maxlength="64"
      :disabled="disabled"
      @focus="handleChange"
    />
    <bk-input
      v-else-if="field.data_type === CUSTOM_FIELD_DATA_TYPE.NUMBER"
      v-model.trim="field.value"
      type="number"
      :disabled="disabled"
      :max="4294967296"
      :min="0"
      @focus="handleChange"
    />
    <bk-select
      v-else
      v-model="field.value"
      :clearable="!field.required"
      :multiple="field.data_type === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM"
      :disabled="disabled"
      @change="handleChange">
      <bk-option
        v-for="(option, index) in field.options"
        :key="index"
        :id="option.id"
        :name="option.value">
      </bk-option>
    </bk-select>
  </bk-form-item>
</template>

<script setup lang="ts">
import { computed, toRef } from 'vue';

import { CUSTOM_FIELD_DATA_TYPE } from '@/common/constant';
import type { CustomFieldDomainField } from '@/types/customFieldDomain';

interface Props {
  item: CustomFieldDomainField
  label: string
  property: string
  disabled: boolean
  requiredMessage?: string
  enableLeaveConfirm?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  enableLeaveConfirm: true,
});
const field = toRef(props, 'item');
const requiredRules = computed(() => (field.value.required && props.requiredMessage
  ? [{ required: true, message: props.requiredMessage }]
  : undefined));

const handleChange = () => {
  if (props.enableLeaveConfirm) window.changeInput = true;
};
</script>
