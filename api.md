# API 接口文档

## 基础信息

| 项目 | 值 |
|------|-----|
| 基础 URL | `http://localhost:5000` |
| 数据格式 | JSON |

---

## 1. 数据库管理接口

### 1.1 注册数据库

**接口地址：** `POST /api/database/register`

**功能说明：** 注册一个新的数据库到知识库系统，系统会自动抽取数据库的表结构和元数据。注册成功后自动生成唯一的数据库 ID。

**请求参数：**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| db_type | string | 是 | 数据库类型：`sqlite` \| `mysql` \| `postgresql` |
| connection | object | 是 | 数据库连接配置 |
| connection.host | string | 否 | 数据库主机地址 |
| connection.port | integer | 否 | 数据库端口 |
| connection.database | string | 否 | 数据库名称 |
| connection.username | string | 否 | 用户名 |
| connection.password | string | 否 | 密码 |
| description_text | string | 否 | 数据库描述文本 |

**请求示例：**

```json
{
    "db_type": "mysql",
    "connection": {
        "host": "localhost",
        "port": 3306,
        "database": "mydb",
        "username": "root",
        "password": "xxx"
    },
    "description_text": "可选的数据库描述文本"
}
```

**响应参数：**

| 参数名 | 类型 | 说明 |
|--------|------|------|
| success | boolean | 是否成功 |
| message | string | 提示信息 |
| id | string | 系统自动生成的数据库唯一标识 |
| knowledge_base_id | string | 知识库 ID |
| tables_count | integer | 表数量 |
| tables | array | 表信息列表 |
| tables[].table_name | string | 表名 |
| tables[].comment | string | 表注释 |
| tables[].column_count | integer | 列数量 |
| knowledge_stores | object | 知识库存储状态 |
| knowledge_stores.elasticsearch | boolean | Elasticsearch 存储状态 |
| knowledge_stores.milvus | boolean | Milvus 向量库状态 |
| knowledge_stores.neo4j | boolean | Neo4j 知识图谱状态 |

**成功响应示例：**

```json
{
    "success": true,
    "message": "数据库 'db_20250325_143052_a1b2c3d4' 注册成功",
    "id": "db_20250325_143052_a1b2c3d4",
    "knowledge_base_id": "db_20250325_143052_a1b2c3d4_kb",
    "tables_count": 5,
    "tables": [
        {
            "table_name": "users",
            "comment": "用户表",
            "column_count": 8
        }
    ],
    "knowledge_stores": {
        "elasticsearch": true,
        "milvus": false,
        "neo4j": false
    }
}
```

**错误响应示例：**

```json
{
    "error": "db_type 必须为 sqlite/mysql/postgresql"
}
```

---

### 1.2 删除数据库

**接口地址：** `DELETE /api/database/<db_id>`

**功能说明：** 删除数据库及其所有关联数据。该操作将清理以下存储系统中的数据：
- Elasticsearch 索引
- Milvus 向量集合
- Neo4j 知识图谱
- SQLite 本地元数据
- 数据库连接池
- 外键关系缓存

> ⚠️ **警告：** 该操作不可逆，请谨慎使用。

**URL 参数：**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| db_id | string | 是 | 路径参数，数据库唯一标识 |

**cURL 调用示例：**

```bash
curl -X DELETE http://localhost:5000/api/database/my_db
```

**响应参数：**

| 参数名 | 类型 | 说明 |
|--------|------|------|
| success | boolean | 是否成功 |
| message | string | 提示信息 |
| id | string | 被删除的数据库 ID |
| deleted_stores | object | 删除的存储详情 |
| deleted_stores.elasticsearch | boolean | Elasticsearch 索引删除状态 |
| deleted_stores.milvus | boolean | Milvus 集合删除状态 |
| deleted_stores.neo4j | boolean | Neo4j 数据删除状态 |
| deleted_stores.sqlite_metadata | boolean | SQLite 元数据删除状态 |
| deleted_stores.connection_pool | boolean | 连接池清理状态 |
| deleted_stores.relation_cache | boolean | 关系缓存清理状态 |

**成功响应示例：**

```json
{
    "success": true,
    "message": "数据库 'my_db' 及其所有关联数据已成功删除",
    "id": "my_db",
    "deleted_stores": {
        "elasticsearch": true,
        "milvus": true,
        "neo4j": true,
        "sqlite_metadata": true,
        "connection_pool": true,
        "relation_cache": true
    }
}
```

**错误响应示例（数据库不存在 - HTTP 404）：**

```json
{
    "success": false,
    "message": "数据库 'my_db' 删除失败或不存在"
}
```

**HTTP 状态码：**

| 状态码 | 说明 |
|--------|------|
| 200 | 删除成功 |
| 404 | 数据库不存在或删除失败 |
| 500 | 服务器内部错误 |

---

## 2. 智能查询接口

### 2.1 智能问数查询

**接口地址：** `POST /api/query/`

**功能说明：** 使用自然语言查询数据库，系统自动生成并执行 SQL 查询。

**请求参数：**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| id | string | 是 | 数据库唯一标识（注册时使用的 id） |
| query | string | 是 | 用户的自然语言问题 |

**请求示例：**

```json
{
    "id": "unique_db_id",
    "query": "查询最近7天的订单数量"
}
```

**响应参数：**

| 参数名 | 类型 | 说明 |
|--------|------|------|
| sql | string | 生成的 SQL 语句 |
| sql_type | string | SQL 类型（如 SELECT） |
| execution_result | object | 查询执行结果 |
| execution_result.columns | array | 结果列名列表 |
| execution_result.rows | array | 结果数据行 |
| satisfaction_score | float | 查询满意度评分（0-1） |
| columns_with_description | array | 带描述的列信息 |
| columns_with_table_prefix | array | 带表前缀的列信息 |
| logical_calculations | array | 逻辑计算信息 |
| tables_used | array | 使用的表列表 |

**成功响应示例：**

```json
{
    "sql": "SELECT COUNT(*) as order_count FROM orders WHERE created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)",
    "sql_type": "SELECT",
    "execution_result": {
        "columns": ["order_count"],
        "rows": [[150]]
    },
    "satisfaction_score": 0.95,
    "columns_with_description": [],
    "columns_with_table_prefix": [],
    "logical_calculations": [],
    "tables_used": ["orders"]
}
```

**错误响应示例：**

```json
{
    "error": "缺少必填参数: query",
    "success": false
}
```

---

## 3. 错误码说明

| 状态码 | 说明 |
|--------|------|
| 200 | 请求成功 |
| 400 | 请求参数错误 |
| 404 | 接口不存在 |
| 500 | 服务器内部错误 |

---

## 4. 调用示例

### cURL 示例

**注册数据库：**

```bash
curl -X POST http://localhost:5000/api/database/register \
  -H "Content-Type: application/json" \
  -d '{
    "db_type": "mysql",
    "connection": {
        "host": "localhost",
        "port": 3306,
        "database": "testdb",
        "username": "root",
        "password": "password"
    }
}'
```

**智能查询：**

```bash
curl -X POST http://localhost:5000/api/query/ \
  -H "Content-Type: application/json" \
  -d '{
    "id": "my_db",
    "query": "统计每个用户的订单总数"
}'
```
