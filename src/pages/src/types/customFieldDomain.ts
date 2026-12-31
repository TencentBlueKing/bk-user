/**
 * 后端本次统一了枚举字段的空值：单选为 ''，多选为 []，并区分用户值与字段默认值的处理。
 * 前端原先使用通用值类型承接字段数据；这里按后端契约关联 data_type 与 value，供内部状态和提交前归一化使用。
 */
import type { CustomFieldDataType } from '@/common/constant';
import type { CustomFieldOption } from '@/types/customField';

type CustomFieldDomainValueMap = {
  string: string;
  number: number | '';
  enum: string;
  multi_enum: string[];
};

/** 按字段类型约束值，避免 enum 与 multi_enum 的值形态混用。 */
export type CustomFieldDomainValue<T extends CustomFieldDataType = CustomFieldDataType> =
  CustomFieldDomainValueMap[T];

/** 页面编辑和展示场景共同使用的字段元数据。 */
export interface CustomFieldDomainFieldBase {
  id?: number;
  name: string;
  display_name: string;
  required: boolean;
  options: CustomFieldOption[];
  manager_editable?: boolean;
  editable?: boolean;
}

type CustomFieldDomainFieldByType<T extends CustomFieldDataType> = CustomFieldDomainFieldBase & {
  data_type: T;
  value: CustomFieldDomainValue<T>;
};

/**
 * 字段类型和值的判别联合。
 * 新增字段类型时，必须同步补充 CustomFieldDomainValueMap，否则会在编译期暴露遗漏。
 */
export type CustomFieldDomainField = {
  [T in CustomFieldDataType]: CustomFieldDomainFieldByType<T>
}[CustomFieldDataType];

/**
 * 前端内部 extras 提交值。
 * 字段名由后端配置动态决定，因此这里只约束值的归一化形态。
 */
export type CustomFieldDomainExtras = Record<string, CustomFieldDomainValue>;
