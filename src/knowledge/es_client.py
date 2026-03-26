"""Elasticsearch 客户端封装"""

import logging
from typing import Optional

from elasticsearch import Elasticsearch
from elasticsearch.helpers import bulk

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import config

logger = logging.getLogger(__name__)


class ESClient:
    def __init__(self):
        # 优先使用新的 ELASTICSEARCH_* 配置
        if config.ELASTICSEARCH_URL and config.ELASTICSEARCH_PASSWORD:
            self.client = Elasticsearch(
                config.ELASTICSEARCH_URL,
                basic_auth=(config.ELASTICSEARCH_NAME, config.ELASTICSEARCH_PASSWORD),
                verify_certs=False  # 自签名证书
            )
            logger.info(f"Connected to ES using ELASTICSEARCH_URL: {config.ELASTICSEARCH_URL}")
        else:
            # 回退到旧的 ES_* 配置
            es_url = f"{config.ES_SCHEME}://{config.ES_HOST}:{config.ES_PORT}"
            kwargs = {}
            if config.ES_USERNAME and config.ES_PASSWORD:
                kwargs["basic_auth"] = (config.ES_USERNAME, config.ES_PASSWORD)
            
            self.client = Elasticsearch(es_url, **kwargs)
            logger.info(f"Connected to ES using ES_* config: {es_url}")
        
        self.index_prefix = config.ES_INDEX_PREFIX
    
    def _index_name(self, db_id: str) -> str:
        """生成索引名: {prefix}_{db_id}"""
        return f"{self.index_prefix}_{db_id}"
    
    def index_table_info(self, db_id: str, table_meta_list: list) -> None:
        """将表元数据写入 ES 索引
        
        每条记录对应一张表，包含表名、注释、所有列信息。
        索引 mapping 应包含:
        - table_name (keyword + text)
        - comment (text, analyzer: ik 或 standard)
        - columns_text (text) - 所有列名和注释拼接的文本，用于全文检索
        - column_names (keyword[]) - 列名数组
        - full_schema (object, enabled=false) - 完整的表结构 JSON，不索引但可存储
        """
        index = self._index_name(db_id)
        
        try:
            # 如果索引已存在则删除重建
            if self.client.indices.exists(index=index):
                self.client.indices.delete(index=index)
                logger.info(f"Deleted existing ES index '{index}'")
            
            # 创建索引 mapping
            mappings = {
                "mappings": {
                    "properties": {
                        "table_name": {
                            "type": "text",
                            "fields": {"keyword": {"type": "keyword"}}
                        },
                        "comment": {"type": "text"},
                        "columns_text": {"type": "text"},
                        "column_names": {"type": "keyword"},
                        "full_schema": {"type": "object", "enabled": False},
                        "column_dimensions": {"type": "keyword"},
                        "table_subject": {"type": "text", "analyzer": "standard"},
                        "table_column_combined_text": {"type": "text", "analyzer": "standard"}
                    }
                }
            }
            self.client.indices.create(index=index, body=mappings)
            logger.info(f"Created ES index '{index}' with mappings")
            
            # 批量写入
            indexed_count = 0
            for table_meta in table_meta_list:
                try:
                    # table_meta 可能是 TableMeta 对象或 dict
                    if hasattr(table_meta, 'to_dict'):
                        table_dict = table_meta.to_dict()
                    else:
                        table_dict = table_meta
                    
                    table_name = table_dict["table_name"]
                    comment = table_dict.get("comment", "") or ""
                    columns = table_dict.get("columns", [])
                    
                    # 拼接列信息文本
                    col_texts = []
                    col_names = []
                    for col in columns:
                        col_name = col["name"]
                        col_comment = col.get("comment", "") or ""
                        col_names.append(col_name)
                        col_texts.append(f"{col_name} {col_comment}")
                    
                    doc = {
                        "table_name": table_name,
                        "comment": comment,
                        "columns_text": " ".join(col_texts),
                        "column_names": col_names,
                        "full_schema": table_dict
                    }
                    
                    self.client.index(index=index, id=table_name, document=doc)
                    indexed_count += 1
                except Exception as e:
                    logger.warning(f"Failed to index table '{table_meta}': {e}")
                    continue
            
            # 刷新索引使文档可搜索
            self.client.indices.refresh(index=index)
            logger.info(f"Indexed {indexed_count}/{len(table_meta_list)} tables into ES index '{index}'")
            
        except Exception as e:
            logger.error(f"Failed to index tables to ES: {e}")
            raise
    
    def search_tables(self, db_id: str, query: str, top_k: int = 10) -> list[dict]:
        """从 ES 召回与 query 相关的表
        
        搜索策略: multi_match 搜索 table_name + comment + columns_text
        返回 list[dict]，每个 dict 是完整的 full_schema (即 TableMeta.to_dict() 格式)
        """
        index = self._index_name(db_id)
        
        try:
            if not self.client.indices.exists(index=index):
                logger.warning(f"ES index '{index}' does not exist")
                return []
            
            body = {
                "query": {
                    "multi_match": {
                        "query": query,
                        "fields": [
                            "table_name^3",
                            "comment^2",
                            "columns_text",
                            "table_subject^2",
                            "table_column_combined_text"
                        ],
                        "type": "best_fields"
                    }
                },
                "size": top_k
            }
            
            resp = self.client.search(index=index, body=body)
            results = []
            for hit in resp["hits"]["hits"]:
                full_schema = hit["_source"].get("full_schema", {})
                results.append(full_schema)
            
            logger.info(f"ES search for '{query}' in '{index}' returned {len(results)} tables")
            return results
            
        except Exception as e:
            logger.error(f"ES search failed: {e}")
            return []
    
    def index_combined_text(self, db_id: str, records: list[dict]) -> bool:
        """索引表+列组合描述文本和语义分析结果
        
        records 格式: [{
            "table_name": str,
            "comment": str,
            "table_subject": str,           # 语义分析的表主体
            "column_dimensions": [str],      # 列维度分类列表
            "table_column_combined_text": str,  # 表描述+列描述的组合文本
            "columns_text": str,            # 列信息文本
            "column_names": [str],          # 列名列表
            "full_schema": dict             # 完整 schema
        }]
        
        使用 bulk 操作更新已有文档（通过 table_name 匹配），或插入新文档。
        返回 True/False。
        """
        index = self._index_name(db_id)
        
        try:
            if not self.client.indices.exists(index=index):
                logger.warning(f"ES index '{index}' does not exist, cannot index combined text")
                return False
            
            actions = []
            for record in records:
                table_name = record.get("table_name")
                if not table_name:
                    logger.warning("Record missing table_name, skipping")
                    continue
                
                # 构建更新文档
                doc = {
                    "table_name": table_name,
                    "comment": record.get("comment", ""),
                    "table_subject": record.get("table_subject", ""),
                    "column_dimensions": record.get("column_dimensions", []),
                    "table_column_combined_text": record.get("table_column_combined_text", ""),
                    "columns_text": record.get("columns_text", ""),
                    "column_names": record.get("column_names", []),
                    "full_schema": record.get("full_schema", {})
                }
                
                # 使用 table_name 作为文档 ID 进行 upsert
                action = {
                    "_index": index,
                    "_id": table_name,
                    "_source": doc
                }
                actions.append(action)
            
            if not actions:
                logger.warning("No valid records to index")
                return False
            
            # 批量操作
            success, failed = bulk(self.client, actions, raise_on_error=False)
            
            # 刷新索引
            self.client.indices.refresh(index=index)
            
            if failed:
                logger.warning(f"Bulk index had {len(failed)} failures out of {len(actions)} records")
            
            logger.info(f"Successfully indexed {success} combined text records into '{index}'")
            return True
            
        except Exception as e:
            logger.error(f"Failed to index combined text to ES: {e}")
            return False
    
    def delete_index(self, db_id: str) -> None:
        """删除指定数据库的 ES 索引"""
        index = self._index_name(db_id)
        try:
            if self.client.indices.exists(index=index):
                self.client.indices.delete(index=index)
                logger.info(f"Deleted ES index '{index}'")
            else:
                logger.debug(f"ES index '{index}' does not exist, nothing to delete")
        except Exception as e:
            logger.error(f"Failed to delete ES index '{index}': {e}")
            raise
    
    def ping(self) -> bool:
        """检查 ES 连接是否可用"""
        try:
            return self.client.ping()
        except Exception as e:
            logger.warning(f"ES ping failed: {e}")
            return False


# 模块级实例
es_client = ESClient()
