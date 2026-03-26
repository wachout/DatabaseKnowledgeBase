"""统一配置管理，通过环境变量或 .env 文件管理配置"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 显式指定 .env 文件路径（与 config.py 同目录）
load_dotenv(Path(__file__).parent / ".env")


class Config:
    # Flask
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    HOST = os.getenv("FLASK_HOST", "0.0.0.0")
    PORT = int(os.getenv("FLASK_PORT", 5000))

    # ========== LLM 推理模型（主模型）==========
    LLM_API_KEY = os.getenv("QWEN_API_KEY", "")
    LLM_BASE_URL = os.getenv("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    LLM_MODEL = os.getenv("QWEN_MODEL_ID", "deepseek-v3.2")
    LLM_MODEL_NAME = os.getenv("QWEN_MODEL_NAME", "deepseek-v3.2")
    LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.1"))
    LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "4096"))
    LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "60"))
    LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
    
    # ========== LLM 长文本模型 ==========
    LLM_LONG_MODEL = os.getenv("QWEN_MODEL_LONG", "qwen3.5-plus")
    LLM_LONG_BASE_URL = os.getenv("QWEN_BASE_URL_LONG", os.getenv("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"))
    LLM_LONG_API_KEY = os.getenv("QWEN_API_KEY_LONG", os.getenv("QWEN_API_KEY", ""))
    LLM_LONG_MAX_TOKENS = int(os.getenv("LLM_LONG_MAX_TOKENS", "16384"))
    
    # ========== 向量模型 ==========
    EMBEDDING_API_KEY = os.getenv("EMBEDDING_API_KEY", "")
    EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL_ID", "text-embedding-v4")
    EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL_NAME", "text-embedding-v4")
    EMBEDDING_VECTOR_LENGTH = int(os.getenv("EMBEDDING_VECTOR_LENGTH", "2048"))
    
    # ========== 多模态模型 ==========
    MULTIMODAL_API_KEY = os.getenv("MULTIMODAL_API_KEY", "")
    MULTIMODAL_BASE_URL = os.getenv("MULTIMODAL_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    MULTIMODAL_MODEL = os.getenv("MULTIMODAL_MODEL_ID", "qwen3-vl-plus")
    MULTIMODAL_MODEL_NAME = os.getenv("MULTIMODAL_MODEL_NAME", "qwen3-vl-plus")

    # Elasticsearch
    ES_HOST = os.getenv("ES_HOST", "localhost")
    ES_PORT = int(os.getenv("ES_PORT", 9200))
    ES_SCHEME = os.getenv("ES_SCHEME", "http")
    ES_USERNAME = os.getenv("ES_USERNAME", "")
    ES_PASSWORD = os.getenv("ES_PASSWORD", "")
    ES_INDEX_PREFIX = os.getenv("ES_INDEX_PREFIX", "smartquery")
    
    # Elasticsearch (新增，与现有 ES_* 配置共存)
    ELASTICSEARCH_URL = os.getenv("ELASTICSEARCH_URL", "https://localhost:9200")
    ELASTICSEARCH_NAME = os.getenv("ELASTICSEARCH_NAME", "elastic")
    ELASTICSEARCH_PASSWORD = os.getenv("ELASTICSEARCH_PASSWORD", "")
    ELASTICSEARCH_INDEX = os.getenv("ELASTICSEARCH_INDEX", "knowledge_base")
    
    # ========== Neo4j ==========
    NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
    NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")
    NEO4J_FLAG = os.getenv("NEO4J_FLAG", "False").lower() in ("true", "1", "yes")
    
    # ========== Milvus ==========
    MILVUS_URL = os.getenv("MILVUS_URL", "localhost")
    MILVUS_PORT = int(os.getenv("MILVUS_PORT", "19530"))
    MILVUS_FLAG = os.getenv("MILVUS_FLAG", "False").lower() in ("true", "1", "yes")

    # 本地 SQLite 元数据存储路径
    METADATA_DB_PATH = os.getenv("METADATA_DB_PATH", "metadata.db")

    # SQL 执行安全
    SQL_EXECUTE_TIMEOUT = int(os.getenv("SQL_EXECUTE_TIMEOUT", "30"))
    SQL_MAX_ROWS = int(os.getenv("SQL_MAX_ROWS", "1000"))

    # 知识库服务配置
    KB_SERVICE_HOST = os.getenv("KB_SERVICE_HOST", "0.0.0.0")
    KB_SERVICE_PORT = int(os.getenv("KB_SERVICE_PORT", "5001"))
    KB_SERVICE_BASE_URL = os.getenv("KB_SERVICE_BASE_URL", f"http://{KB_SERVICE_HOST}:{KB_SERVICE_PORT}")


config = Config()
