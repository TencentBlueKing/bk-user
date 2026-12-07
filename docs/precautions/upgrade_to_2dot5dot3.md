# 2.5.3 特性与升级说明

## V2 用户列表与部门成员接口

- `no_page=true` 只支持有限结果集。API 默认单次最多返回 10,000 名唯一用户，超过 `USER_LIST_NO_PAGE_LIMIT` 时返回参数错误。大结果集请省略 `no_page`，从 `page=1` 开始按 `page/page_size` 读取，并根据响应中的 `count` 计算总页数。
- 不分页响应仍为用户数组。返回部门、上级等多值关系时，关系作为用户对象中的嵌套数组，同一个用户只返回一次。
- 用户列表接口的不分页请求若显式指定 `fields`，只接受当前响应支持的字段。不支持的字段会报错。`for_sync` 仍使用同步专用字段，部门成员接口的 `fields` 保留参数不用于裁剪响应字段。

接口详情见 [V2 用户列表](../../src/api/resources/apigateway/docs/zh/v2_profiles_list.md)和 [V2 部门成员列表](../../src/api/resources/apigateway/docs/zh/v2_departments_profiles_read.md)。

## API 审计日志索引

迁移 `audit.0009_generallog_create_time_index` 会在 `audit_generallog.create_time` 上新增索引 `audit_generallog_ct_idx`。升级前请在 API 迁移任务实际连接的同一个数据库核对索引定义和 `django_migrations` 中的迁移记录。

- 尚无该索引且未登记迁移的环境，按正常升级流程执行迁移。审计日志量较大的环境应提前评估建索引耗时和锁影响，安排执行窗口。
- 已有同名索引但未登记迁移时，直接执行会尝试重复建索引。请先确认索引定义与目标一致，再与 DBA 对齐迁移记录后继续升级。
- 如果迁移已登记但索引缺失，普通升级会跳过这条迁移。请先确认连接的是同一个数据库，再单独处理缺失的索引。
