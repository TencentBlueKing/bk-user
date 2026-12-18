import type { CustomFieldDataType } from '@/common/constant';
import { CUSTOM_FIELD_DATA_TYPE } from '@/common/constant';
import type { PersonalCenterUsersData } from '@/http/types/personalCenterFiles';

/** 自定义字段为空时的统一展示占位 */
export const CUSTOM_FIELD_EMPTY_PLACEHOLDER = '--';

/** 带当前值的自定义字段项 */
export interface ExtrasCustomFields extends CustomFieldDefinition {
  value: string | number | string[]
  /** 个人中心是否可编辑 */
  editable?: boolean
}

/** 自定义字段值支持的类型，注意 0 是有效值 */
export type CustomFieldValue = string | number | string[] | null | undefined;

/** 描述自定义字段值语义的最小字段结构 */
export interface CustomFieldValueItem {
  /** 字段类型 */
  data_type: CustomFieldDataType
  /** 字段当前值 */
  value?: CustomFieldValue
  /** 枚举选项 */
  options?: {
    id: string
    value: string
  }[]
}

/** 可生成提交 payload 的自定义字段项 */
export interface CustomFieldPayloadItem extends CustomFieldValueItem {
  /** 字段英文标识 */
  name: string
}

/** 自定义字段定义公共结构（个人中心、字段设置接口通用） */
export interface CustomFieldDefinition extends CustomFieldValueItem {
  /** 字段 id */
  id?: number
  /** 字段英文标识 */
  name: string
  /** 字段展示名称 */
  display_name: string
  /** 是否必填 */
  required?: boolean
}

/** 编辑用户表单使用的自定义字段项 */
export interface CustomFieldFormItem extends CustomFieldDefinition {
  /** 租户管理员是否可编辑 */
  manager_editable?: boolean
}

/**
 * 自定义字段值统一处理 hook。
 * 集中管理各字段类型的取值、赋值、判空、展示和提交规则，避免调用方各自判断 data_type。
 *
 * @returns 自定义字段值的统一处理方法
 */
export const useCustomFields = () => {
  /**
   * 读取编辑态值：多选枚举统一为数组，空值统一为空串，保留数值 0。
   *
   * @param item 自定义字段项
   * @returns 规范化后的编辑态值
   */
  const getValue = (item: CustomFieldValueItem) => {
    const { data_type: dataType, value } = item;
    if (dataType === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      return Array.isArray(value) ? value : [];
    }
    return value ?? '';
  };

  /**
   * 写入编辑态值：按字段类型规范化后赋值。
   *
   * @param item 自定义字段项
   * @param value 待写入的值
   */
  const setValue = (item: CustomFieldValueItem, value: CustomFieldValue) => {
    if (item.data_type === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      item.value = Array.isArray(value) ? value : [];
      return;
    }
    item.value = value ?? '';
  };

  /**
   * 精确判空：数值 0 不算空，多选枚举空数组算空。
   *
   * @param item 自定义字段项
   * @returns 是否为空值
   */
  const isEmpty = (item: CustomFieldValueItem) => {
    const { data_type: dataType, value } = item;
    if (dataType === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      return !Array.isArray(value) || value.length === 0;
    }
    return value === '' || value === null || value === undefined;
  };

  /**
   * 获取提交值：枚举空值必须传 null，字符串/数值空值传空串，保留数值 0。
   * 后端暂未设计枚举的空值语义，沿用空值传 null 的约定，后续调整统一在这里处理。
   *
   * @param item 自定义字段项
   * @returns 可提交到后端的字段值
   */
  const getSubmitValue = (item: CustomFieldValueItem) => {
    const { data_type: dataType, value } = item;
    if (dataType === CUSTOM_FIELD_DATA_TYPE.ENUM || dataType === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      return isEmpty(item) ? null : value;
    }
    return value ?? '';
  };

  /**
   * 获取展示值：空值展示占位符，枚举映射选项值，多选枚举拼接展示。
   *
   * @param item 自定义字段项
   * @returns 页面展示值
   */
  const getDisplayValue = (item: CustomFieldValueItem) => {
    const { data_type: dataType, value } = item;
    if (isEmpty(item)) {
      return CUSTOM_FIELD_EMPTY_PLACEHOLDER;
    }
    if (dataType === CUSTOM_FIELD_DATA_TYPE.ENUM) {
      return item.options?.find(option => option.id === value)?.value ?? CUSTOM_FIELD_EMPTY_PLACEHOLDER;
    }
    if (dataType === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      return Array.isArray(value)
        ? value.map(key => item.options?.find(option => option.id === key)?.value).filter(Boolean)
          .join(', ') || CUSTOM_FIELD_EMPTY_PLACEHOLDER
        : CUSTOM_FIELD_EMPTY_PLACEHOLDER;
    }
    return value;
  };

  /**
   * 获取列表字段展示值：自定义字段值在 row[item.field] 中。
   *
   * @param row 表格行数据
   * @param item 表格列对应的自定义字段
   * @returns 页面展示值
   */
  const getTableDisplayValue = (row: Record<string, any>, item: CustomFieldValueItem & { field: string }) => {
    if (Object.keys(row).length === 0) {
      return '';
    }
    return getDisplayValue({ ...item, value: row[item.field] });
  };

  /**
   * 批量生成提交 extras。
   *
   * @param items 自定义字段项列表
   * @returns 可直接提交给接口的 extras
   */
  const buildExtrasPayload = (items: CustomFieldPayloadItem[]) => {
    const extraData: Record<string, string | number | string[] | null> = {};
    items.forEach((item) => {
      extraData[item.name] = getSubmitValue(item);
    });
    return extraData;
  };

  /**
   * 合并字段定义与用户值，供详情/编辑/个人中心初始化使用。
   *
   * @param extras 接口返回的用户自定义字段值
   * @param customFields 接口返回的字段定义
   * @returns 带当前值的自定义字段列表
   */
  const resolveFields = <T extends CustomFieldDefinition>(
    extras: PersonalCenterUsersData['extras'] = {},
    customFields: T[] = [],
  ): (T & { value: string | number | string[] })[] => {
    const entries = Object.entries(extras || {});
    return customFields?.map((item) => {
      const rawValue = entries.find(([key]) => key === item.name)?.[1];
      return {
        ...item,
        value: getValue({ data_type: item.data_type, value: rawValue }),
      };
    }) || [];
  };

  return {
    setValue,
    isEmpty,
    getSubmitValue,
    getDisplayValue,
    getTableDisplayValue,
    buildExtrasPayload,
    resolveFields,
  };
};
