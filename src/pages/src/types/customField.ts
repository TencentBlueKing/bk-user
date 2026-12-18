import type { CustomFieldDataType } from '@/common/constant';

/** 自定义字段值，注意 0 是有效值 */
export type CustomFieldValue = string | number | string[] | null | undefined;

/** 自定义字段值集合 */
export type CustomFieldExtras = Record<string, CustomFieldValue>;

/** 自定义字段选项 */
export interface CustomFieldOption {
  id: string;
  value: string;
}

/** 描述自定义字段值语义的最小字段结构 */
export interface CustomFieldValueItem {
  data_type: CustomFieldDataType
  value?: CustomFieldValue
  options?: CustomFieldOption[]
}

/** 自定义字段定义公共结构（个人中心、字段设置接口通用） */
export interface CustomFieldDefinition extends CustomFieldValueItem {
  id?: number
  name: string
  display_name: string
  required?: boolean
}

/** 可生成提交 payload 的自定义字段项 */
export interface CustomFieldPayloadItem extends CustomFieldValueItem {
  name: string
}

/** 编辑用户表单使用的自定义字段项 */
export interface CustomFieldFormItem extends CustomFieldDefinition {
  manager_editable?: boolean
}
