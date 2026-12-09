# 从 2.5.x 升级到 3.x

本模块提供 `upgrade_from_v2` 管理命令，把 2.5.x 用户管理的数据迁移到 v3（单租户模式）。

迁移方式：v2 的每个目录都迁移为默认租户 `default` 下的一个实名数据源。迁移后，下游系统通过 ESB 调用的旧版本 API（由 `apis/open_v1`、`apis/open_v2` 兼容）可以继续使用，看到的对外标识与 v2 保持一致。

## 迁移保证

| 对外标识 | v3 中的位置 | 迁移后 |
|---|---|---|
| 目录 ID（兼容 API 中的 `category_id`） | `DataSource.id` | 不变 |
| 用户 ID（兼容 API 中的 profile `id` / `profile_id`） | `DataSourceUser.id` | 不变 |
| 部门 ID（权限中心按部门授权依赖） | `DataSourceDepartment.id`、`TenantDepartment.id` | 不变 |
| bk_username | `TenantUser.id` | 默认目录为 `username`，其他目录为 `username@domain` |
| 登录域 `domain` | `TenantUserIDGenerateConfig.domain` | 不变 |

v2 不同目录间允许同名用户，而 v3 要求同一租户内实名数据源的用户名唯一。因此**非默认目录的数据源用户名会加上后缀**（见下文「非默认目录的用户名后缀」），例如 `zhangsan` 迁移后为 `zhangsan_ldap.corp`，但 bk_username 仍为 `zhangsan@ldap.corp`。

除此之外：

- **切换后的同步 / 导入可以接管迁移数据**：本地数据源的用户 code 为 `username`，部门 code 为完整组织路径的 sha256，与 Excel 导入的生成规则一致；同时写入了 `TenantDepartmentIDRecord`。因此切换后全量导入 Excel 只会更新数据，不会删除重建，ID 也不会变化。
- **不发送任何通知**：迁移期间屏蔽了数据源保存后的信号。每个本地用户都会写入账密记录（没有密码的写空值），否则之后修改数据源时，v3 会为这些用户初始化密码并发送通知。
- **可重复执行**：`apply` 按保留的 ID 做 upsert，可以在并行期反复执行，追平 v2 的变更（包括删除）。

## 前置条件

1. 使用**全新的 v3 数据库**部署，并设置 Helm 参数 `skipInitDefaultTenant=true`。
   默认租户由 `apply` 负责初始化：先把自增 ID 调整到 v2 最大 ID + `--reserve-id-gap` 之上，再执行 `init_default_tenant`，这样 v3 的内置数据不会占用 v2 的 ID。
   初始化只会创建内置管理员和 `bk_admin` 虚拟用户，不再内置 bk_username 为 `admin` 的虚拟用户，因此不会和从 v2 迁移过来的 `admin` 冲突。
2. 环境变量：
   - `ENABLE_MULTI_TENANT_MODE=false`
   - `ENABLE_ESB=true`（bk-user 与 bk-login 都需要设置，否则旧版本 API 不可用）
   - v2 数据库连接（建议使用只读账号；读取时也会以只读会话执行）：

     ```shell
     export BK_USER_V2_MYSQL_HOST="127.0.0.1"
     export BK_USER_V2_MYSQL_PORT="3306"
     export BK_USER_V2_MYSQL_NAME="bk_user_api"
     export BK_USER_V2_MYSQL_USER="readonly"
     export BK_USER_V2_MYSQL_PASSWORD=""
     ```

3. 在 bk-user 容器内执行命令。执行前请先按下一节评估资源。

## 资源评估

迁移时，v2 的全量数据和迁移计划都会加载到内存中，内存占用大致与用户数成正比。

### 1. 评估数据规模

执行前，先在 v2 数据库中统计数据规模：

```sql
SELECT COUNT(*), SUM(LENGTH(logo)), MAX(LENGTH(logo)), SUM(LENGTH(extras)) FROM profiles_profile;
SELECT COUNT(*) FROM departments_department;
SELECT COUNT(*) FROM departments_department_profiles;
SELECT COUNT(*) FROM profiles_profile_leader;
```

按下面的公式估算内存峰值：

```
内存峰值 ≈ 150MB（进程基线） + 用户数 × 4KB + SUM(LENGTH(logo))
```

其中 4KB 已经包含每个用户平均一个部门关系和一个上级关系的开销。部门数通常远少于用户数，影响可以忽略。

v2 的 `logo` 字段可能存的是 base64 头像，每人几 KB 到几十 KB，会让内存成倍增加，需要单独计入。

下面是使用合成数据实测的峰值（写入阶段不会超过读取和生成计划阶段的峰值）：

| 规模 | 内存峰值 | `apply` 耗时 |
|---|---|---|
| 1 万用户、1000 部门 | 约 170MB | - |
| 10 万用户、1 万部门 | 约 655MB | 首次 91 秒，重复执行 47 秒 |
| 10 万用户，且每人有 5KB 头像 | 约 1.14GB | - |
| 30 万用户、3 万部门 | 约 1.7GB | - |

### 2. 调整 Pod 内存

迁移命令在 bk-user 的 Pod 中执行，和 Pod 内的服务进程共用内存上限，超过上限会触发 OOM，导致 Pod 重启。

执行前，按估算结果调大该 Pod 的内存上限（`resources.limits.memory`）：

```
内存上限 ≥ Pod 当前的内存使用量 + 迁移的内存峰值 × 1.5
```

例如 10 万用户、没有头像时，迁移峰值约 655MB，需要在当前用量的基础上再增加约 1GB。迁移完成后，可以把内存上限恢复为原值。

## 升级步骤

```shell
# 1. 预检查（只读）：输出风险报告。存在 error 时，apply 会拒绝执行
python manage.py upgrade_from_v2 precheck --report-file /tmp/precheck.json

# 2. 写入 v3：首次执行会初始化默认租户；并行期可以定时重复执行，以追平 v2 的变更
python manage.py upgrade_from_v2 apply

# 3. 对账（只读）：逐项核对 ID、code、bk_username、账密记录、部门 ID 复用记录、部门树、关系、本地登录
python manage.py upgrade_from_v2 verify
```

4. **切换**：冻结 v2 写入，最后执行一次 `apply` 和 `verify`，然后把 ESB 配置中 bk_user 的 host 以及 `/login` 指向 v3。
5. **LDAP / MAD 数据源**：先在页面上配置连接和字段映射，并把同步周期设为“从不”，然后执行接管预演：

   ```shell
   python manage.py upgrade_from_v2 takeover_check --data-source-id <v2 目录 ID>
   ```

   预演通过（首次同步不会删除任何已迁移的数据）之后，再开启定时同步。

注意：

- 每次执行时，影响迁移计划的参数（`--exclude-category-id`、`--username-suffix`、`--password-expire-fallback`）必须保持一致。
- 切换后**不要再执行 `apply`**。数据源一旦被 v3 同步 / 导入过（存在同步任务记录），`apply` 会拒绝执行，除非显式指定 `--force`。
- 回滚：迁移全程不会修改 v2 的数据，把 ESB host 与 `/login` 切回 v2 即可。但切换后在 v3 中产生的变更不会同步回 v2。

## 命令参数

| 参数 | 说明 |
|---|---|
| `--exclude-category-id` | 不迁移的 v2 目录，可重复指定（默认目录不能被排除） |
| `--username-suffix` | 指定非默认目录的用户名后缀，格式为 `<目录 ID>=<后缀>`，可重复指定；不指定时使用 precheck 给出的建议后缀 |
| `--password-expire-fallback` | v2 缺少密码更新时间或有效天数时的处理方式：`immediately`（默认，立即过期）或 `permanent`（永不过期） |
| `--reserve-id-gap` | 在 v2 最大 ID 之上额外预留的自增 ID 数量（默认 100000），供并行期 v2 新增的数据使用 |
| `--force` | precheck 存在 error，或数据源已被接管时，仍然执行 |
| `--report-file` | 将问题清单输出为 JSON 文件 |

## precheck 常见 error 及处理方式

| 问题码 | 原因 | 处理方式 |
|---|---|---|
| `username_suffix_unavailable` | 无法根据登录域生成可用的用户名后缀（加上后缀后过长或冲突） | 通过 `--username-suffix` 指定后缀 |
| `username_suffix_invalid` | 指定的用户名后缀不可用 | 按提示的原因调整 `--username-suffix` |
| `username_suffix_locked_invalid` | 数据源已在 v3 中创建，后缀不可修改，但 v2 中新增的用户加上后缀后过长或冲突 | 在 v2 中处理这些用户 |
| `username_duplicated_across_categories` | 加上后缀后，不同目录的用户名仍然冲突（v3 要求同一租户内实名数据源的用户名唯一） | 调整 `--username-suffix` |
| `username_invalid_sync` / `email_invalid_sync` | 不符合 v3 规则，非本地数据源同步时会导致整个同步任务失败 | 在 LDAP 侧或 v2 中修正 |
| `department_code_duplicated` | 本地目录的同一父部门下存在同名部门（组织路径相同） | 在 v2 中改名；否则重复项使用兜底 code，后续 Excel 导入时无法被接管 |
| `user_code_missing` / `department_code_missing` | 非本地目录的数据缺少 code，同步时无法被接管 | 核对 v2 数据，切换前务必执行 `takeover_check` |
| `password_algorithm_unsupported` | 密码哈希算法不在 v3 `PASSWORD_HASHERS` 的支持范围内 | 这些用户迁移后需要重置密码 |
| `category_plugin_unsupported` | 目录类型在 v3 中没有对应的数据源插件 | 先实现插件，或排除该目录 |
| `v3_id_conflict` | v3 中已有数据占用了 v2 的 ID（通常是初始化租户时没有预留 ID） | 使用全新数据库并设置 `skipInitDefaultTenant=true` 重新部署 |

## 不迁移或需要人工处理的内容

- **`admin` 用户**：不做特殊处理，v2 中存在就和其他用户一样平移（默认目录下的 bk_username 为 `admin`），不存在则不迁移。它在 v3 中只是普通用户，不是租户管理员；v3 的租户管理员是 `init_default_tenant` 创建的内置管理员（`INITIAL_ADMIN_USERNAME`）。
- **虚拟账号**：2.5.x 没有虚拟账号，不做迁移。
- **LDAP / MAD 数据源的配置**：连接、同步配置、字段映射都不迁移，需要在页面上重新配置。
- **LDAP / MAD 认证源与数据源的关联**：不会自动创建。本地数据源会自动加入“账密登录”认证源的生效范围。
- **目录级设置**：本地目录的密码设置会迁移（见下文「本地目录密码设置的映射」）。以下内容不迁移：
  - 账号有效期设置（`expired_after_days` 等）。v3 中这是租户级配置，需要人工调整；已有用户的账号过期时间会逐个迁移。
  - v2 的长期未登录自动冻结（`enable_auto_freeze` / `freeze_after_days`）。v3 没有对应功能。
- **其他不迁移的数据**：部门排序、timer 类型的自定义字段、extras 中未定义的 key、已软删除的用户和部门。precheck 会列出这些数据。
- **用户状态**：v2 中被锁定（LOCKED）的用户会迁移为禁用状态。
- **唯一性自定义字段**：v2 并未在所有入口都校验唯一性，如果同一目录内存在重复值（包括多个用户为空值），该字段会按**非唯一**字段迁移，precheck 中会给出 `custom_field_unique_downgraded` 提示。否则 v3 的同步 / 导入会因唯一性校验失败（v3 只忽略 `None`，空字符串也参与比较）。
- **登录态**：迁移后旧的登录态全部失效，所有用户需要重新登录。

## 非默认目录的用户名后缀

所有非默认目录都会配置用户名后缀（`DataSourceUsernameGenerateConfig`），默认目录不加后缀。后缀只能在创建数据源时设置，之后不可修改，因此即使当前没有同名用户也会加上，避免切换后再出现同名时无法处理。

| 项 | 默认目录 | 非默认目录（以 `ldap.corp` 为例） |
|---|---|---|
| 数据源用户名 / 登录名 / 展示名 | `zhangsan` | `zhangsan_ldap.corp` |
| bk_username（兼容 API、登录态、权限中心等） | `zhangsan` | `zhangsan@ldap.corp`（规则为 `raw_username@domain`） |
| 本地账密登录时可输入 | `zhangsan` | `zhangsan_ldap.corp` 或 `zhangsan@ldap.corp` |
| 切换后新增用户（导入 / 同步 / 页面新建） | 原始用户名 | 自动加上后缀，bk_username 为 `原始用户名@ldap.corp` |

后缀的确定规则：

1. 数据源已在 v3 中创建：沿用已有后缀（不可修改）。
2. 通过 `--username-suffix` 指定：使用指定的后缀。
3. 自动建议：依次尝试 `_` + 完整登录域、`_` + 登录域第一段、第一段逐步截断，选择第一个满足以下条件的后缀：
   - 只包含字母、数字及 `._-`，且以字母或数字结尾；
   - 与其他目录的后缀不重复；
   - 该目录所有用户加上后缀后都符合 v3 用户名规则（最长 32 位）；
   - 加上后缀后不与其他目录的用户名冲突。

precheck 会列出每个目录的后缀（`username_suffix_assigned`），确认无误后再执行 `apply`。

说明：Excel 导入、导出时填写的仍是原始用户名，v3 会自动加上 / 去掉后缀。

## 本地目录密码设置的映射

v2 本地目录的密码设置（`user_settings_setting`）会映射为 v3 本地数据源的插件配置。在 v3 新建本地数据源的默认配置（启用账密）基础上，覆盖能够映射的部分：

| v2 设置项 | v3 插件配置 | 说明 |
|---|---|---|
| `password_min_length` | `password_rule.min_length` | 小于 v3 的下限（`MIN_PASSWORD_LENGTH`，默认 10）时，调整为下限值 |
| `password_must_includes` | `password_rule.contain_*` | `upper` / `lower` / `int` / `special` 分别对应大写字母 / 小写字母 / 数字 / 特殊字符 |
| `exclude_elements_config` | `password_rule.not_*` 与 `not_continuous_count` | v2 可以为每一项单独设置长度，v3 只有一个统一的 N，取其中最小（即最严格）的值；`special_seq` 在 v3 中没有对应项，会被忽略 |
| `password_valid_days` | `password_expire.valid_time` | `-1` 表示永久 |
| `password_expiration_notice_interval` / `_methods` | `password_expire.remind_before_expire` / `notification.enabled_methods` | 通知方式被禁用时，不发送通知 |
| `init_password_method` + `init_password` | `password_initial.generate_method` + `fixed_password` | 固定密码不满足 v3 密码规则时，改为随机生成 |
| `max_password_history` | `password_initial.cannot_use_previous_password` / `reserved_previous_password_count` | v3 最多保留 5 条；v2 的历史密码记录不迁移 |
| `max_trail_times` / `auto_unlock_seconds` | `login_limit.max_retries` / `lock_time` | 时间单位均为秒 |
| `force_reset_first_login` | `login_limit.force_change_at_first_login` | 设置项被禁用时，视为关闭 |

说明：

- 规则类设置项无论是否启用都直接取值，开关类设置项被禁用时视为关闭。这和 v2 读取设置的方式一致。
- 通知模板不迁移，使用 v3 的默认模板，因为两边模板的占位符语法不同。
- 插件配置只在**首次创建**数据源时写入。重复执行 `apply` 时不会覆盖，避免冲掉在 v3 页面上做的修改。
- 这些设置只影响迁移之后的行为，例如修改密码、新用户的初始密码、过期提醒、登录锁定。已有用户的密码哈希原样迁移，不受影响。

## 已知限制

- `verify` 只做数据库层面的对账，不会调用接口做比对。切换前建议人工抽样比对 v2 接口与 v3 兼容接口的返回结果（用户 / 部门列表、edges 等）。
- 外部认证源（LDAP / MAD、联邦登录等）返回的是原始用户名，目前无法匹配带后缀的数据源用户名，已另行跟进（TAPD：外部认证源用户匹配支持原始用户名，兼容数据源用户名前后缀）。
- v2 数据库中的时间按 UTC 读取。如果 v2 部署时设置了 `USE_TZ=False`，需要先确认时区。

## 代码结构

```
upgrade/
├── management/commands/upgrade_from_v2.py  # 命令入口
└── v2/
    ├── constants.py   # 类型 / 状态映射、问题级别等常量
    ├── models.py      # v2 源数据模型（与 v2 表字段一一对应）
    ├── readers.py     # 以只读方式从 v2 数据库读取全量数据
    ├── plans.py       # 迁移计划（按 v3 语义映射后的数据）与问题收集
    ├── planner.py     # v2 -> v3 映射：保留 ID、对齐 code、转换字段 / 状态 / 密码过期时间
    ├── password_settings.py  # v2 本地目录密码设置 -> v3 本地数据源插件配置
    ├── username_suffix.py    # 非默认目录的用户名后缀分配
    ├── prechecks.py   # 按 v3 的约束（同步 / 导入 / 登录）校验迁移计划
    ├── writer.py      # 幂等写入；关系与部门树复用 v3 同步器
    └── verifier.py    # DB 对账、接管预演（takeover_check）
```

修改 v3 的数据模型、同步器或 code 生成规则时，需要同步检查本模块，并运行 `tests/upgrade` 下的测试。其中 `TestTakeover` 用于保证迁移后的数据可以被 v3 的同步 / 导入接管。
