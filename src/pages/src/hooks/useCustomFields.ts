import { CUSTOM_FIELD_DATA_TYPE } from '@/common/constant';
import type {
  CustomFieldDefinition,
  CustomFieldExtras,
  CustomFieldValue,
  CustomFieldValueItem,
} from '@/types/customField';
import type {
  CustomFieldDomainExtras,
  CustomFieldDomainField,
  CustomFieldDomainValue,
} from '@/types/customFieldDomain';

/** 自定义字段为空时的统一展示占位 */
export const CUSTOM_FIELD_EMPTY_PLACEHOLDER = '--';

/** 带当前值的自定义字段项 */
export type ExtrasCustomFields = CustomFieldDomainField;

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
  const getValue = (item: CustomFieldValueItem): CustomFieldDomainValue => {
    const { data_type: dataType, value } = item;
    if (dataType === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      return Array.isArray(value) ? value : [];
    }
    if (dataType === CUSTOM_FIELD_DATA_TYPE.NUMBER) {
      if (value === '' || value === null || value === undefined) {
        return '';
      }
      const numberValue = typeof value === 'number' ? value : Number(value);
      return Number.isFinite(numberValue) ? numberValue : '';
    }
    return typeof value === 'string' ? value : '';
  };

  /**
   * 写入编辑态值：按字段类型规范化后赋值。
   *
   * @param item 自定义字段项
   * @param value 待写入的值
   */
  const setValue = (item: CustomFieldDomainField, value: CustomFieldValue) => {
    if (item.data_type === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      item.value = Array.isArray(value) ? value : [];
      return;
    }
    if (item.data_type === CUSTOM_FIELD_DATA_TYPE.NUMBER) {
      item.value = typeof value === 'number' ? value : '';
      return;
    }
    item.value = typeof value === 'string' ? value : '';
  };

  /**
   * 精确判空：数值 0 不算空，多选枚举空数组算空。
   *
   * @param item 自定义字段项
   * @returns 是否为空值
   */
  const isEmpty = (item: CustomFieldDomainField) => {
    const { data_type: dataType, value } = item;
    if (dataType === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      return !Array.isArray(value) || value.length === 0;
    }
    return value === '' || value === null || value === undefined;
  };

  /**
   * 获取提交值：按字段类型归一化空值，保留数值 0。
   *
   * @param item 自定义字段项
   * @returns 可提交到后端的字段值
   */
  const getSubmitValue = (item: CustomFieldDomainField): CustomFieldDomainValue => {
    const { data_type: dataType, value } = item;
    if (dataType === CUSTOM_FIELD_DATA_TYPE.MULTI_ENUM) {
      return isEmpty(item) ? [] : value;
    }
    if (dataType === CUSTOM_FIELD_DATA_TYPE.ENUM) {
      return isEmpty(item) ? '' : value;
    }
    return value ?? '';
  };

  /**
   * 获取展示值：空值展示占位符，枚举映射选项值，多选枚举拼接展示。
   *
   * @param item 自定义字段项
   * @returns 页面展示值
   */
  const getDisplayValue = (item: CustomFieldDomainField) => {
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
  const getTableDisplayValue = (row: Record<string, any>, item: CustomFieldDomainField & { field: string }) => {
    if (Object.keys(row).length === 0) {
      return '';
    }
    const field = {
      ...item,
      value: getValue({ data_type: item.data_type, value: row[item.field] }),
    } as CustomFieldDomainField;
    return getDisplayValue(field);
  };

  /**
   * 批量生成提交 extras。
   *
   * @param items 自定义字段项列表
   * @returns 可直接提交给接口的 extras
   */
  const buildExtrasPayload = (items: CustomFieldDomainField[]): CustomFieldDomainExtras => {
    const extraData: CustomFieldDomainExtras = {};
    items.forEach((item) => {
      extraData[item.name] = getSubmitValue(item);
    });
    return extraData;
  };

  type ResolvedCustomField<T extends CustomFieldDefinition> =
    Omit<T, 'data_type' | 'options' | 'required' | 'value'> & CustomFieldDomainField;

  /**
   * 合并字段定义与用户值，供详情/编辑/个人中心初始化使用。
   *
   * @param extras 接口返回的用户自定义字段值
   * @param customFields 接口返回的字段定义
   * @returns 带当前值的自定义字段列表
   */
  const resolveFields = <T extends CustomFieldDefinition>(
    extras: CustomFieldExtras = {},
    customFields: T[] = [],
  ): ResolvedCustomField<T>[] => {
    const entries = Object.entries(extras || {});
    return customFields?.map((item) => {
      const rawValue = entries.find(([key]) => key === item.name)?.[1];
      return {
        ...item,
        required: Boolean(item.required),
        options: item.options ?? [],
        value: getValue({ data_type: item.data_type, value: rawValue }),
      } as ResolvedCustomField<T>;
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
