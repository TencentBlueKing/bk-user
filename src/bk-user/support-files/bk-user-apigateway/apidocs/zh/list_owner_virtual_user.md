### 描述

查询用户负责的虚拟用户列表

### 输入参数

| 参数名称        | 参数类型   | 必选 | 描述       |
|-------------|--------|----|----------|
| bk_username | string | 是  | 蓝鲸用户唯一标识 |

### 请求示例

```
// URL Path 参数
/api/v3/open/tenant/users/7idwx3b7nzk6xigs/virtual-users/
```

### 状态码 200 的响应示例

```json5
{
    "data": [
        {
            "bk_username": "klzwge6k69ly0rjt",
            "login_name": "virtual_user_1",
            "full_name": "虚拟用户1",
            "display_name": "virtual_user_1(虚拟用户1)",
            "status": "enabled"
        },
        {
            "bk_username": "soxteugr5ymfi3w1",
            "login_name": "virtual_user_2",
            "full_name": "虚拟用户2",
            "display_name": "virtual_user_2(虚拟用户2)",
            "status": "disabled"
        }
    ]
}
```

### 响应参数说明

| 参数名称         | 参数类型   | 描述                                                                      |
|--------------|--------|-------------------------------------------------------------------------|
| bk_username  | string | 蓝鲸用户唯一标识                                                                |
| login_name   | string | 企业内用户唯一标识                                                               |
| full_name    | string | 用户姓名                                                                    |
| display_name | string | 用户展示名称                                                                  |
| status       | string | 用户状态，其中 `enabled` 表示**启用**状态；`disabled` 表示**禁用**状态；`expired` 表示**过期**状态 |

### 说明

- `bk_username` 需为当前租户下的实名用户（包括协同租户同步过来的实名用户），否则返回 404
- 返回结果不分页，包含所有状态的虚拟用户；用户未负责任何虚拟用户时，返回空列表
