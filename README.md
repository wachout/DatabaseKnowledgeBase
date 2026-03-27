# DatabaseKnowledgeBase - 数据库智能查询系统

基于多智能体协同的自然语言数据库查询系统，支持通过自然语言自动生成并执行 SQL 查询。

## 功能特性

- **智能体协同引擎**：多智能体协作处理查询请求
  - 需求分解：将复杂查询拆解为可执行步骤
  - 意图识别：理解用户查询意图
  - 元数据解析：自动提取数据库结构信息
  - 查询编排：协调各智能体执行流程
  - SQL 生成：自动生成可执行 SQL
  - 结果生成：格式化返回查询结果
  
- **知识图谱与向量库**：
  - Elasticsearch 全文检索
  - Milvus 向量相似度检索
  - Neo4j 知识图谱关系查询
  
- **多数据库支持**：SQLite、MySQL、PostgreSQL

- **大模型交互**：支持通义千问等主流大语言模型

## 项目架构

```
DatabaseKnowledgeBase/
├── src/
│   ├── agents/          # 智能体模块
│   │   ├── decompose_agent.py    # 需求分解智能体
│   │   ├── intent_agent.py       # 意图识别智能体
│   │   ├── metadata_agent.py     # 元数据解析智能体
│   │   ├── query_orchestrator.py # 查询编排器
│   │   ├── result_agent.py       # 结果生成智能体
│   │   ├── semantic_agent.py     # 语义理解智能体
│   │   └── sql_agent.py          # SQL生成智能体
│   ├── api/             # API接口层
│   │   ├── database_api.py       # 数据库管理接口
│   │   └── query_api.py          # 智能查询接口
│   ├── database/        # 数据库连接与模型
│   │   ├── connector.py          # 数据库连接器
│   │   ├── models.py             # 数据模型
│   │   └── schema_extractor.py   # Schema提取器
│   ├── knowledge/       # 知识库模块
│   │   ├── embedding_service.py  # 向量嵌入服务
│   │   ├── es_client.py          # Elasticsearch客户端
│   │   ├── knowledge_base.py     # 知识库核心
│   │   ├── milvus_client.py      # Milvus客户端
│   │   └── neo4j_client.py       # Neo4j客户端
│   ├── llm/             # 大模型交互层
│   │   ├── llm_client.py         # LLM客户端
│   │   └── prompts.py            # 提示词模板
│   ├── utils/           # 工具函数
│   ├── app_database.py  # Flask应用入口
│   ├── config.py        # 全局配置
│   ├── .env             # 环境变量（本地使用）
│   └── .example.env     # 环境变量示例
├── api.md               # API接口文档
└── requirements.txt     # 依赖列表
```

## 快速开始

### 1. 环境准备

确保已安装以下服务（按需启用）：
- Elasticsearch 8.x
- Neo4j 5.x
- Milvus 2.4+

### 2. 安装依赖

```bash
cd src
pip install -r requirements.txt
```

### 3. 配置环境变量

```bash
cp .example.env .env
# 编辑 .env 文件，填入你的配置
```

主要配置项：
- `QWEN_API_KEY`：通义千问 API Key
- `EMBEDDING_API_KEY`：向量模型 API Key
- `NEO4J_PASSWORD`：Neo4j 密码
- `ELASTICSEARCH_PASSWORD`：Elasticsearch 密码

### 4. 启动服务

```bash
python app_database.py
```

服务默认运行在 `http://localhost:5002`

## API 接口

### 数据库管理

#### 注册数据库
```bash
POST /api/database/register
```

请求示例：
```json
{
    "db_type": "mysql",
    "connection": {
        "host": "localhost",
        "port": 3306,
        "database": "mydb",
        "username": "root",
        "password": "xxx"
    }
}
```

#### 删除数据库
```bash
DELETE /api/database/<db_id>
```

### 智能查询

```bash
POST /api/query/
```

请求示例：
```json
{
    "id": "db_20250325_143052_a1b2c3d4",
    "query": "查询最近7天的订单数量"
}
```

响应示例：
```json
{
    "sql": "SELECT COUNT(*) as order_count FROM orders WHERE created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY)",
    "execution_result": {
        "columns": ["order_count"],
        "rows": [[150]]
    },
    "satisfaction_score": 0.95
}
```

更多接口详情参见 [api.md](api.md)

## 技术栈

- **Web 框架**：Flask 3.0+
- **数据库**：SQLAlchemy 2.0, PyMySQL, psycopg2
- **向量数据库**：Milvus 2.4+
- **图数据库**：Neo4j 5.0+
- **搜索引擎**：Elasticsearch 8.0+
- **大模型**：OpenAI SDK（兼容通义千问等）

## 许可证

MIT License
