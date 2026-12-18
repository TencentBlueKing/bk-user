/**
 * 用户角色类型
 * - super_manager: 租户管理员
 * - tenant_manager: 内置管理员
 * - natural_user: 普通用户
 */
export type RoleType = 'super_manager' | 'tenant_manager' | 'natural_user';

/**
 * @description 用户角色类型
 * - super_manager: 租户管理员 - 此处语义虽为超级管理员，但本项目对应的是"租户管理员"
 * - tenant_manager: 内置管理员 - 此处语义虽为租户管理员，但本项目对应的是"内置管理员"
 * - natural_user: 普通用户
 */
export const ROLE: Record<string, RoleType> = {
  /** 租户管理员 */
  SUPER_MANAGER: 'super_manager',
  /** 内置管理员 */
  TENANT_MANAGER: 'tenant_manager',
  /** 普通用户 */
  NATURAL_USER: 'natural_user',
};

/** 认证源插件 id */
export const IDP_PLUGIN = {
  /** 账密认证源 */
  LOCAL: 'local',
  /** 企业微信 */
  WECOM: 'wecom',
} as const;

/** 自定义字段数据类型 */
export const CUSTOM_FIELD_DATA_TYPE = {
  STRING: 'string',
  NUMBER: 'number',
  ENUM: 'enum',
  MULTI_ENUM: 'multi_enum',
} as const;

/** 自定义字段支持的数据类型 */
export type CustomFieldDataType = typeof CUSTOM_FIELD_DATA_TYPE[keyof typeof CUSTOM_FIELD_DATA_TYPE];
