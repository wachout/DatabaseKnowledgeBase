"""Milvus 向量数据库客户端封装"""

import logging
import re
from typing import Optional

from pymilvus import connections, Collection, CollectionSchema, FieldSchema, DataType, utility

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import config

logger = logging.getLogger(__name__)


class MilvusKBClient:
    """Milvus 向量数据库客户端，用于存储和检索表/列的 embedding 向量"""

    COLLECTION_PREFIX = "kb_"

    def __init__(self):
        """连接 Milvus (MILVUS_URL:MILVUS_PORT)
        - 仅在 MILVUS_FLAG=True 时真正连接
        - 连接失败记录日志但不抛异常
        """
        self.connected = False
        
        if not config.MILVUS_FLAG:
            logger.info("Milvus is disabled (MILVUS_FLAG=False)")
            return
        
        try:
            connections.connect(
                "default",
                host=config.MILVUS_URL,
                port=config.MILVUS_PORT
            )
            self.connected = True
            logger.info(f"Connected to Milvus at {config.MILVUS_URL}:{config.MILVUS_PORT}")
        except Exception as e:
            logger.error(f"Failed to connect to Milvus: {e}")
            self.connected = False

    def _collection_name(self, db_id: str) -> str:
        """生成集合名: kb_{db_id}（替换特殊字符为下划线，确保符合 Milvus 命名规则）"""
        # Milvus 集合名只允许字母、数字和下划线，且必须以字母或下划线开头
        safe_db_id = re.sub(r'[^a-zA-Z0-9_]', '_', db_id)
        return f"{self.COLLECTION_PREFIX}{safe_db_id}"

    def create_collection(self, db_id: str) -> bool:
        """创建向量集合
        Schema 字段:
        - id: VARCHAR(128), primary key
        - db_id: VARCHAR(128)
        - table_name: VARCHAR(256)
        - content_type: VARCHAR(64), 值为 "schema" 或 "table_column_desc"
        - text: VARCHAR(8192), 原始文本内容
        - embedding: FLOAT_VECTOR(dim=EMBEDDING_VECTOR_LENGTH)

        索引: IVF_FLAT, metric_type=COSINE, nlist=128
        如果集合已存在，先删除再重建。
        返回 True/False 表示是否成功。
        """
        if not config.MILVUS_FLAG or not self.connected:
            logger.debug("Milvus is disabled or not connected, skip create_collection")
            return False
        
        collection_name = self._collection_name(db_id)
        
        try:
            # 如果集合已存在，先删除
            if utility.has_collection(collection_name):
                utility.drop_collection(collection_name)
                logger.info(f"Dropped existing Milvus collection '{collection_name}'")
            
            # 定义 schema
            fields = [
                FieldSchema(name="id", dtype=DataType.VARCHAR, max_length=128, is_primary=True),
                FieldSchema(name="db_id", dtype=DataType.VARCHAR, max_length=128),
                FieldSchema(name="table_name", dtype=DataType.VARCHAR, max_length=256),
                FieldSchema(name="content_type", dtype=DataType.VARCHAR, max_length=64),
                FieldSchema(name="text", dtype=DataType.VARCHAR, max_length=8192),
                FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=config.EMBEDDING_VECTOR_LENGTH),
            ]
            schema = CollectionSchema(fields=fields, description=f"Knowledge base vectors for {db_id}")
            
            # 创建集合
            collection = Collection(name=collection_name, schema=schema)
            logger.info(f"Created Milvus collection '{collection_name}'")
            
            # 创建索引
            index_params = {
                "index_type": "IVF_FLAT",
                "metric_type": "COSINE",
                "params": {"nlist": 128}
            }
            collection.create_index(field_name="embedding", index_params=index_params)
            logger.info(f"Created IVF_FLAT index on collection '{collection_name}'")
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to create Milvus collection '{collection_name}': {e}")
            return False

    def insert_embeddings(self, db_id: str, records: list[dict]) -> bool:
        """批量插入向量数据
        records 格式: [{"id": str, "db_id": str, "table_name": str, "content_type": str, "text": str, "embedding": list[float]}]
        返回 True/False
        """
        if not config.MILVUS_FLAG or not self.connected:
            logger.debug("Milvus is disabled or not connected, skip insert_embeddings")
            return False
        
        if not records:
            logger.debug("No records to insert")
            return True
        
        collection_name = self._collection_name(db_id)
        
        try:
            # 确保集合存在
            if not utility.has_collection(collection_name):
                logger.warning(f"Collection '{collection_name}' does not exist, creating it first")
                if not self.create_collection(db_id):
                    return False
            
            collection = Collection(collection_name)
            
            # 准备数据
            ids = [r["id"] for r in records]
            db_ids = [r["db_id"] for r in records]
            table_names = [r["table_name"] for r in records]
            content_types = [r["content_type"] for r in records]
            texts = [r["text"] for r in records]
            embeddings = [r["embedding"] for r in records]
            
            # 插入数据
            data = [ids, db_ids, table_names, content_types, texts, embeddings]
            collection.insert(data)
            collection.flush()
            
            logger.info(f"Inserted {len(records)} records into Milvus collection '{collection_name}'")
            return True
            
        except Exception as e:
            logger.error(f"Failed to insert embeddings into Milvus: {e}")
            return False

    def search_similar(self, db_id: str, query_embedding: list[float], top_k: int = 10) -> list[dict]:
        """向量相似度搜索
        - 搜索参数: metric_type=COSINE, nprobe=16
        - 返回 top_k 个最相似结果
        - 返回格式: [{"id": str, "table_name": str, "content_type": str, "text": str, "score": float}]
        """
        if not config.MILVUS_FLAG or not self.connected:
            logger.debug("Milvus is disabled or not connected, skip search_similar")
            return []
        
        collection_name = self._collection_name(db_id)
        
        try:
            if not utility.has_collection(collection_name):
                logger.warning(f"Collection '{collection_name}' does not exist")
                return []
            
            collection = Collection(collection_name)
            
            # 加载集合到内存
            collection.load()
            
            try:
                # 搜索参数
                search_params = {
                    "metric_type": "COSINE",
                    "params": {"nprobe": 16}
                }
                
                # 执行搜索
                results = collection.search(
                    data=[query_embedding],
                    anns_field="embedding",
                    param=search_params,
                    limit=top_k,
                    output_fields=["id", "table_name", "content_type", "text"]
                )
                
                # 解析结果
                output = []
                for hits in results:
                    for hit in hits:
                        output.append({
                            "id": hit.entity.get("id"),
                            "table_name": hit.entity.get("table_name"),
                            "content_type": hit.entity.get("content_type"),
                            "text": hit.entity.get("text"),
                            "score": hit.score
                        })
                
                logger.info(f"Milvus search in '{collection_name}' returned {len(output)} results")
                return output
                
            finally:
                # 释放集合
                collection.release()
            
        except Exception as e:
            logger.error(f"Milvus search failed: {e}")
            return []

    def delete_collection(self, db_id: str) -> bool:
        """删除指定 db_id 的集合"""
        if not config.MILVUS_FLAG or not self.connected:
            logger.debug("Milvus is disabled or not connected, skip delete_collection")
            return False
        
        collection_name = self._collection_name(db_id)
        
        try:
            if utility.has_collection(collection_name):
                utility.drop_collection(collection_name)
                logger.info(f"Deleted Milvus collection '{collection_name}'")
            else:
                logger.debug(f"Milvus collection '{collection_name}' does not exist, nothing to delete")
            return True
            
        except Exception as e:
            logger.error(f"Failed to delete Milvus collection '{collection_name}': {e}")
            return False

    def ping(self) -> bool:
        """连接检测"""
        if not config.MILVUS_FLAG:
            logger.debug("Milvus is disabled (MILVUS_FLAG=False)")
            return False
        
        try:
            # 尝试列出集合来验证连接
            utility.list_collections()
            return True
        except Exception as e:
            logger.warning(f"Milvus ping failed: {e}")
            return False


# 模块级实例
milvus_client = MilvusKBClient()
