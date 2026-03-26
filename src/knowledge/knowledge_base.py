"""知识库管理 - 组合 ES 和本地 SQLite 元数据存储"""

import json
import logging
import sqlite3
from datetime import datetime
from typing import Optional

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import config
from database.models import TableMeta, ColumnMeta
from database.connector import db_connector
from database.schema_extractor import extract_schema
from knowledge.es_client import es_client
from knowledge.embedding_service import EmbeddingService
from knowledge.milvus_client import MilvusKBClient
from knowledge.neo4j_client import Neo4jClient
from llm.llm_client import LLMClient
from utils.helpers import build_table_info_text

logger = logging.getLogger(__name__)


class KnowledgeBase:
    def __init__(self):
        self.db_path = config.METADATA_DB_PATH
        self._init_local_db()
        
        # 新增知识库组件（根据 FLAG 条件初始化）
        self.embedding_service = None
        self.milvus_client = None
        self.neo4j_client = None
        self.semantic_agent = None

        try:
            self.embedding_service = EmbeddingService()
            logger.info("EmbeddingService 初始化成功")
        except Exception as e:
            logger.warning(f"EmbeddingService 初始化失败: {e}")

        if config.MILVUS_FLAG:
            try:
                self.milvus_client = MilvusKBClient()
                logger.info("MilvusKBClient 初始化成功")
            except Exception as e:
                logger.warning(f"MilvusKBClient 初始化失败: {e}")

        if config.NEO4J_FLAG:
            try:
                self.neo4j_client = Neo4jClient()
                logger.info("Neo4jClient 初始化成功")
            except Exception as e:
                logger.warning(f"Neo4jClient 初始化失败: {e}")

        try:
            llm_client = LLMClient()
            # 延迟导入避免循环导入
            from agents.semantic_agent import SemanticAgent
            self.semantic_agent = SemanticAgent(llm_client)
            logger.info("SemanticAgent 初始化成功")
        except Exception as e:
            logger.warning(f"SemanticAgent 初始化失败: {e}")
    
    def _init_local_db(self):
        """初始化本地 SQLite 元数据库"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS db_registry (
                    id TEXT PRIMARY KEY,
                    db_type TEXT NOT NULL,
                    connection_json TEXT NOT NULL,
                    description_text TEXT,
                    registered_at TEXT NOT NULL
                )
            """)
            
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS table_metadata (
                    id TEXT NOT NULL,
                    table_name TEXT NOT NULL,
                    schema_json TEXT NOT NULL,
                    PRIMARY KEY (id, table_name)
                )
            """)
            
            conn.commit()
            conn.close()
            logger.info(f"Local metadata DB initialized at {self.db_path}")
        except sqlite3.Error as e:
            logger.error(f"Failed to initialize local metadata DB: {e}")
            raise
    
    def register_database(
        self,
        id: str,
        db_type: str,
        connection_config: dict,
        description_text: Optional[str] = None
    ) -> list[TableMeta]:
        """注册数据库: 连接 -> 抽取schema -> 写ES -> 存本地
        
        Args:
            id: 数据库唯一标识
            db_type: 数据库类型 (sqlite/mysql/postgresql)
            connection_config: 连接配置字典
            description_text: 数据库描述文本（可选）
        
        Returns:
            抽取到的 TableMeta 列表
            
        Raises:
            ValueError: 配置无效
            SQLAlchemyError: 数据库连接失败
        """
        # 1. 注册数据库连接
        engine = db_connector.register(id, db_type, connection_config)
        logger.info(f"Database '{id}' connected successfully")
        
        # 2. 抽取 schema
        table_meta_list = extract_schema(engine)
        logger.info(f"Extracted {len(table_meta_list)} tables from database '{id}'")
        
        # 2.1 打印详细的表和列信息到日志
        logger.info("=" * 60)
        logger.info(f"数据库 '{id}' 结构详情:")
        logger.info("=" * 60)
        for idx, table_meta in enumerate(table_meta_list, 1):
            table_comment = table_meta.comment or "无注释"
            logger.info(f"\n[{idx}] 表名: {table_meta.table_name}")
            logger.info(f"    描述: {table_comment}")
            logger.info(f"    列数: {len(table_meta.columns)}")
            
            if table_meta.columns:
                logger.info("    列详情:")
                for col in table_meta.columns:
                    col_comment = col.comment or "无描述"
                    pk_flag = " [PK]" if col.is_pk else ""
                    fk_flag = f" [FK->{col.fk_ref}]" if col.fk_ref else ""
                    logger.info(f"      - {col.name}: {col.type}{pk_flag}{fk_flag} | {col_comment}")
        logger.info("=" * 60)
        
        # 3. 写入 ES 知识库（失败不阻断流程）
        try:
            es_client.index_table_info(id, table_meta_list)
        except Exception as e:
            logger.warning(f"Failed to index to ES (non-blocking): {e}")
            # ES 写入失败不阻断流程，本地存储仍然可用
        
        # 4. 存入本地 SQLite
        try:
            self._save_to_local_db(id, db_type, connection_config, description_text, table_meta_list)
        except sqlite3.Error as e:
            logger.error(f"Failed to save to local DB: {e}")
            raise
        
        logger.info(f"Database '{id}' registered successfully with {len(table_meta_list)} tables")
        
        # === 新增：构建知识库索引 ===
        try:
            self.build_knowledge_index(id, table_meta_list)
            logger.info(f"数据库 '{id}' 知识库构建完成")
        except Exception as e:
            logger.warning(f"数据库 '{id}' 知识库构建失败（不影响基本功能）: {e}")
        
        return table_meta_list
    
    def _save_to_local_db(
        self,
        id: str,
        db_type: str,
        connection_config: dict,
        description_text: Optional[str],
        table_meta_list: list[TableMeta]
    ) -> None:
        """将注册信息和表元数据保存到本地 SQLite"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            # 更新注册信息（使用 REPLACE 实现 upsert）
            cursor.execute(
                "REPLACE INTO db_registry (id, db_type, connection_json, description_text, registered_at) VALUES (?, ?, ?, ?, ?)",
                (id, db_type, json.dumps(connection_config), description_text, datetime.now().isoformat())
            )
            
            # 删除旧的表元数据
            cursor.execute("DELETE FROM table_metadata WHERE id = ?", (id,))
            
            # 写入新的表元数据
            for table_meta in table_meta_list:
                cursor.execute(
                    "INSERT INTO table_metadata (id, table_name, schema_json) VALUES (?, ?, ?)",
                    (id, table_meta.table_name, json.dumps(table_meta.to_dict()))
                )
            
            conn.commit()
            logger.debug(f"Saved {len(table_meta_list)} tables to local DB for '{id}'")
        except sqlite3.Error as e:
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def get_schema(self, id: str) -> list[TableMeta]:
        """从本地 SQLite 快速加载数据库 schema
        
        Args:
            id: 数据库唯一标识
        
        Returns:
            TableMeta 列表
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("SELECT schema_json FROM table_metadata WHERE id = ?", (id,))
            rows = cursor.fetchall()
            conn.close()
            
            if not rows:
                logger.warning(f"No schema found for database '{id}'")
                return []
            
            tables = []
            for (schema_json,) in rows:
                table_dict = json.loads(schema_json)
                tables.append(TableMeta.from_dict(table_dict))
            
            logger.info(f"Loaded {len(tables)} tables for database '{id}'")
            return tables
            
        except sqlite3.Error as e:
            logger.error(f"Failed to load schema from local DB: {e}")
            return []
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse schema JSON: {e}")
            return []
    
    def get_db_info(self, id: str) -> Optional[dict]:
        """获取数据库注册信息
        
        Args:
            id: 数据库唯一标识
        
        Returns:
            数据库注册信息字典，不存在则返回 None
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute(
                "SELECT id, db_type, connection_json, description_text, registered_at FROM db_registry WHERE id = ?",
                (id,)
            )
            row = cursor.fetchone()
            conn.close()
            
            if not row:
                return None
            
            return {
                "id": row[0],
                "db_type": row[1],
                "connection_config": json.loads(row[2]),
                "description_text": row[3],
                "registered_at": row[4]
            }
        except sqlite3.Error as e:
            logger.error(f"Failed to get db info from local DB: {e}")
            return None
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse connection JSON: {e}")
            return None
    
    def list_databases(self) -> list[dict]:
        """列出所有已注册的数据库
        
        Returns:
            数据库注册信息列表
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute(
                "SELECT id, db_type, description_text, registered_at FROM db_registry ORDER BY registered_at DESC"
            )
            rows = cursor.fetchall()
            conn.close()
            
            return [
                {
                    "id": row[0],
                    "db_type": row[1],
                    "description_text": row[2],
                    "registered_at": row[3]
                }
                for row in rows
            ]
        except sqlite3.Error as e:
            logger.error(f"Failed to list databases: {e}")
            return []
    
    def recall_tables(self, id: str, query: str, top_k: int = 10) -> list[dict]:
        """从 ES 召回与查询相关的表
        
        优先使用 ES 搜索，ES 不可用时回退到本地全量返回。
        
        Args:
            id: 数据库唯一标识
            query: 搜索查询文本
            top_k: 返回最相关的前 k 个表
        
        Returns:
            list[dict]，每个 dict 是 TableMeta.to_dict() 格式
        """
        try:
            results = es_client.search_tables(id, query, top_k)
            if results:
                return results
            logger.debug(f"ES returned no results for query '{query}', falling back to local")
        except Exception as e:
            logger.warning(f"ES recall failed, falling back to local: {e}")
        
        # ES 失败或无结果时回退到本地全量返回
        tables = self.get_schema(id)
        return [t.to_dict() for t in tables]
    
    def build_knowledge_index(self, db_id: str, tables: list):
        """编排构建 Milvus + 增强 ES + Neo4j 知识索引
        
        流程:
        1. 语义分析: 调用 semantic_agent.analyze_database(tables) 获取维度分类结果
        2. 生成文本: 
           - 每个表的 schema 文本（用 build_table_info_text 生成）
           - 每个表的组合描述文本（表注释 + 所有列的名称/类型/注释拼接）
        3. 向量化: 调用 embedding_service.embed_texts() 批量生成 embedding
        4. 存入 Milvus: 
           - 每个表两条记录: schema 向量 + 组合描述向量
           - content_type 分别为 "schema" 和 "table_column_desc"
        5. 存入增强 ES: 调用 es_client.index_combined_text() 索引组合文本和维度信息
        6. 构建 Neo4j 图谱:
           - 获取外键关系（从 TableMeta.fk_ref 提取）
           - 调用 neo4j_client.build_knowledge_graph()
        
        每个步骤失败不影响其他步骤，分别 try-except 记录日志。
        """
        # 1. 语义分析
        semantic_results = {}
        column_dimensions = {}  # {table_name: [{column_name, dimension, dimension_reason}]}
        
        if self.semantic_agent:
            try:
                semantic_results = self.semantic_agent.analyze_database(tables)
                # 提取列维度信息
                for table_name, table_result in semantic_results.get("tables", {}).items():
                    column_dimensions[table_name] = table_result.get("columns", [])
                logger.info(f"语义分析完成，分析了 {len(semantic_results.get('tables', {}))} 个表")
            except Exception as e:
                logger.warning(f"语义分析失败: {e}")
        
        # 2. 生成文本
        schema_texts = []  # 用于 Milvus
        combined_texts = []  # 用于 Milvus
        table_names_list = []  # 记录表名顺序
        es_records = []  # 用于 ES
        
        for table in tables:
            # 获取 table_dict
            if hasattr(table, 'to_dict'):
                table_dict = table.to_dict()
                table_name = table.table_name
                table_comment = table.comment or ""
                columns = table.columns
            else:
                table_dict = table
                table_name = table.get("table_name", "")
                table_comment = table.get("comment", "") or ""
                columns = table.get("columns", [])
            
            table_names_list.append(table_name)
            
            # 2a. 生成 schema 文本
            schema_text = build_table_info_text([table_dict])
            schema_texts.append(schema_text)
            
            # 2b. 生成组合描述文本
            table_dims = {d["column_name"]: d.get("dimension", "other") 
                          for d in column_dimensions.get(table_name, [])}
            
            combined_lines = [f"表名: {table_name}"]
            if table_comment:
                combined_lines[0] += f" ({table_comment})"
            combined_lines.append("列信息:")
            
            col_texts = []
            col_names = []
            col_dim_list = []
            
            for col in columns:
                if hasattr(col, 'name'):
                    col_name = col.name
                    col_type = col.type
                    col_comment = col.comment or ""
                    is_pk = col.is_pk
                    fk_ref = col.fk_ref
                else:
                    col_name = col.get("name", "")
                    col_type = col.get("type", "")
                    col_comment = col.get("comment", "") or ""
                    is_pk = col.get("is_pk", False)
                    fk_ref = col.get("fk_ref")
                
                col_names.append(col_name)
                dimension = table_dims.get(col_name, "other")
                col_dim_list.append(dimension)
                
                # 构建列描述行
                col_line_parts = [f"- {col_name} ({col_type}"]
                if is_pk:
                    col_line_parts.append(", 主键")
                if fk_ref:
                    col_line_parts.append(f", 外键->{fk_ref}")
                col_line_parts.append(f") [{dimension}]")
                if col_comment:
                    col_line_parts.append(f": {col_comment}")
                combined_lines.append("".join(col_line_parts))
                col_texts.append(f"{col_name} {col_comment}")
            
            combined_text = "\n".join(combined_lines)
            combined_texts.append(combined_text)
            
            # 准备 ES 记录
            table_subject = ""
            if table_name in semantic_results.get("tables", {}):
                table_subject = semantic_results["tables"][table_name].get("table_subject", "")
            
            es_records.append({
                "table_name": table_name,
                "comment": table_comment,
                "table_subject": table_subject,
                "column_dimensions": col_dim_list,
                "table_column_combined_text": combined_text,
                "columns_text": " ".join(col_texts),
                "column_names": col_names,
                "full_schema": table_dict
            })
        
        # 3. 向量化
        all_texts = schema_texts + combined_texts
        all_embeddings = []
        
        if self.embedding_service:
            try:
                all_embeddings = self.embedding_service.embed_texts(all_texts)
                logger.info(f"向量化完成，生成了 {len(all_embeddings)} 个向量")
            except Exception as e:
                logger.warning(f"向量化失败: {e}")
        
        # 4. 存入 Milvus
        if self.milvus_client and all_embeddings:
            try:
                # 创建集合
                self.milvus_client.create_collection(db_id)
                
                # 准备记录
                milvus_records = []
                num_tables = len(table_names_list)
                
                for i, table_name in enumerate(table_names_list):
                    schema_embedding = all_embeddings[i] if i < len(all_embeddings) else []
                    combined_embedding = all_embeddings[num_tables + i] if (num_tables + i) < len(all_embeddings) else []
                    
                    if schema_embedding:
                        milvus_records.append({
                            "id": f"{db_id}_{table_name}_schema",
                            "db_id": db_id,
                            "table_name": table_name,
                            "content_type": "schema",
                            "text": schema_texts[i][:8000],  # 截断以符合 Milvus 字段限制
                            "embedding": schema_embedding
                        })
                    
                    if combined_embedding:
                        milvus_records.append({
                            "id": f"{db_id}_{table_name}_combined",
                            "db_id": db_id,
                            "table_name": table_name,
                            "content_type": "table_column_desc",
                            "text": combined_texts[i][:8000],
                            "embedding": combined_embedding
                        })
                
                if milvus_records:
                    self.milvus_client.insert_embeddings(db_id, milvus_records)
                    logger.info(f"Milvus 写入完成，插入了 {len(milvus_records)} 条记录")
            except Exception as e:
                logger.warning(f"Milvus 写入失败: {e}")
        
        # 5. 存入增强 ES
        if es_records:
            try:
                es_client.index_combined_text(db_id, es_records)
                logger.info(f"ES 增强索引完成，索引了 {len(es_records)} 个表")
            except Exception as e:
                logger.warning(f"ES 增强索引失败: {e}")
        
        # 6. 构建 Neo4j 图谱
        if self.neo4j_client:
            try:
                # 从 TableMeta 提取外键关系
                foreign_keys = {}  # {table_name: [{from_col, to_table, to_col}]}
                
                for table in tables:
                    if hasattr(table, 'table_name'):
                        table_name = table.table_name
                        columns = table.columns
                    else:
                        table_name = table.get("table_name", "")
                        columns = table.get("columns", [])
                    
                    fk_list = []
                    for col in columns:
                        if hasattr(col, 'fk_ref'):
                            fk_ref = col.fk_ref
                            col_name = col.name
                        else:
                            fk_ref = col.get("fk_ref")
                            col_name = col.get("name", "")
                        
                        if fk_ref:
                            # fk_ref 格式为 "table.column"
                            parts = fk_ref.split(".")
                            if len(parts) == 2:
                                fk_list.append({
                                    "from_col": col_name,
                                    "to_table": parts[0],
                                    "to_col": parts[1]
                                })
                    
                    if fk_list:
                        foreign_keys[table_name] = fk_list
                
                self.neo4j_client.build_knowledge_graph(
                    db_id=db_id,
                    tables=tables,
                    column_dimensions=column_dimensions,
                    foreign_keys=foreign_keys
                )
                logger.info(f"Neo4j 图谱构建完成")
            except Exception as e:
                logger.warning(f"Neo4j 图谱构建失败: {e}")
    
    def hybrid_recall_tables(self, db_id: str, query: str, top_k: int = 10) -> list:
        """混合召回相关表 - ES全文搜索 + Milvus向量搜索 + Neo4j实体关联
        
        流程:
        1. ES 召回: 调用 es_client.search_tables(db_id, query, top_k)
        2. Milvus 召回（如果可用）:
           a. 调用 embedding_service.embed_text(query) 获取查询向量
           b. 调用 milvus_client.search_similar(db_id, query_embedding, top_k)
        3. 结果融合:
           a. 将 ES 和 Milvus 的结果合并
           b. 按 table_name 去重（同一个表取最高分）
           c. 按分数降序排序
           d. 取 top_k 个结果
        4. 降级策略: ES 或 Milvus 任一失败不影响另一个的结果
        5. 如果都失败，降级到 self.get_schema(db_id) 返回全量
        
        返回格式与现有 recall_tables 保持一致: list[dict] (TableMeta.to_dict 格式)
        """
        es_results = []
        milvus_results = []
        
        # 1. ES 召回
        try:
            es_results = es_client.search_tables(db_id, query, top_k)
            logger.debug(f"ES 召回了 {len(es_results)} 个表")
        except Exception as e:
            logger.warning(f"ES 召回失败: {e}")
        
        # 2. Milvus 召回
        if self.milvus_client and self.embedding_service:
            try:
                # 获取查询向量
                query_embedding = self.embedding_service.embed_text(query)
                if query_embedding:
                    milvus_hits = self.milvus_client.search_similar(db_id, query_embedding, top_k)
                    
                    # 将 Milvus 结果转换为 TableMeta.to_dict 格式
                    # Milvus 返回的是 [{id, table_name, content_type, text, score}]
                    # 需要根据 table_name 从本地存储获取完整的 schema
                    milvus_table_names = set()
                    for hit in milvus_hits:
                        table_name = hit.get("table_name")
                        if table_name:
                            milvus_table_names.add(table_name)
                    
                    # 从本地获取完整 schema
                    if milvus_table_names:
                        all_tables = self.get_schema(db_id)
                        for table in all_tables:
                            if table.table_name in milvus_table_names:
                                milvus_results.append(table.to_dict())
                    
                    logger.debug(f"Milvus 召回了 {len(milvus_results)} 个表")
            except Exception as e:
                logger.warning(f"Milvus 召回失败: {e}")
        
        # 3. 结果融合
        table_map = {}  # {table_name: table_dict}
        
        # 先加入 ES 结果
        for table_dict in es_results:
            table_name = table_dict.get("table_name", "")
            if table_name and table_name not in table_map:
                table_map[table_name] = table_dict
        
        # 再加入 Milvus 结果（如果表已存在则跳过）
        for table_dict in milvus_results:
            table_name = table_dict.get("table_name", "")
            if table_name and table_name not in table_map:
                table_map[table_name] = table_dict
        
        # 4. 如果没有结果，降级到全量返回
        if not table_map:
            logger.info("混合召回无结果，降级到全量返回")
            tables = self.get_schema(db_id)
            return [t.to_dict() for t in tables]
        
        # 返回 top_k 个结果
        results = list(table_map.values())[:top_k]
        logger.info(f"混合召回返回 {len(results)} 个表")
        return results
    
    def get_related_tables_by_entity(self, db_id: str, entity: str) -> list:
        """通过 Neo4j 查找同主体关联的所有表
        
        - 如果 neo4j_client 不可用，返回空列表
        - 调用 neo4j_client.find_related_tables(db_id, entity)
        - 返回格式: [{"table_name": str, "comment": str, "column_name": str}]
        """
        if not self.neo4j_client:
            logger.debug("Neo4j 不可用，返回空列表")
            return []
        
        try:
            results = self.neo4j_client.find_related_tables(db_id, entity)
            logger.debug(f"通过实体 '{entity}' 找到 {len(results)} 个关联表")
            return results
        except Exception as e:
            logger.warning(f"Neo4j 查找关联表失败: {e}")
            return []
    
    def get_dimension_statistics(self, db_id: str) -> dict:
        """获取数据库维度分布统计（委托给 Neo4j）
        
        Returns:
            {
                "entity": {"count": 10, "tables": ["users", "orders"]},
                "attribute": {"count": 15, "tables": ["users", "products"]},
                ...
            }
        """
        if self.neo4j_client:
            try:
                return self.neo4j_client.get_dimension_statistics(db_id)
            except Exception as e:
                logger.warning(f"获取维度统计失败: {e}")
        return {}
    
    def search_metadata_like(self, id: str, keywords: list[str]) -> list[dict]:
        """在本地 SQLite 元数据中做 LIKE 匹配，用于缩小上下文
        
        搜索表名、列名、注释中包含任一关键词的表。
        
        Args:
            id: 数据库唯一标识
            keywords: 关键词列表
        
        Returns:
            匹配的表元数据列表
        """
        if not keywords:
            logger.warning("Empty keywords list provided for LIKE search")
            return []
        
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("SELECT table_name, schema_json FROM table_metadata WHERE id = ?", (id,))
            all_rows = cursor.fetchall()
            conn.close()
            
            matched_tables = []
            for table_name, schema_json in all_rows:
                table_dict = json.loads(schema_json)
                # 将整个表结构序列化为文本进行匹配
                table_text = json.dumps(table_dict, ensure_ascii=False).lower()
                
                for kw in keywords:
                    if kw.lower() in table_text:
                        matched_tables.append(table_dict)
                        break
            
            logger.info(f"LIKE search with keywords {keywords} matched {len(matched_tables)} tables")
            return matched_tables
            
        except sqlite3.Error as e:
            logger.error(f"Failed to search metadata: {e}")
            return []
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse schema JSON: {e}")
            return []
    
    def unregister_database(self, id: str) -> bool:
        """注销数据库，删除本地元数据和 ES 索引
        
        Args:
            id: 数据库唯一标识
        
        Returns:
            是否成功注销
        """
        success = True
        
        # 删除 ES 索引（失败不阻断）
        try:
            es_client.delete_index(id)
        except Exception as e:
            logger.warning(f"Failed to delete ES index for '{id}': {e}")
            # 继续删除本地数据
        
        # 从连接池移除
        try:
            db_connector.remove(id)
        except Exception as e:
            logger.warning(f"Failed to remove db connection for '{id}': {e}")
        
        # 清理外键关系缓存
        try:
            db_connector.delete_relation(id)
        except Exception as e:
            logger.warning(f"清理外键关系缓存失败: {e}")
        
        # 删除本地元数据
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("DELETE FROM table_metadata WHERE id = ?", (id,))
            cursor.execute("DELETE FROM db_registry WHERE id = ?", (id,))
            
            conn.commit()
            conn.close()
            logger.info(f"Database '{id}' unregistered successfully")
        except sqlite3.Error as e:
            logger.error(f"Failed to delete local metadata for '{id}': {e}")
            success = False
        
        # 清理 Milvus
        if self.milvus_client:
            try:
                self.milvus_client.delete_collection(id)
            except Exception as e:
                logger.warning(f"Milvus 清理失败: {e}")

        # 清理 Neo4j
        if self.neo4j_client:
            try:
                self.neo4j_client.clear_database_graph(id)
            except Exception as e:
                logger.warning(f"Neo4j 清理失败: {e}")
        
        return success
    
    def refresh_schema(self, id: str) -> list[TableMeta]:
        """刷新数据库 schema，重新抽取并更新 ES 和本地存储
        
        Args:
            id: 数据库唯一标识
        
        Returns:
            更新后的 TableMeta 列表
            
        Raises:
            KeyError: 数据库未注册
        """
        # 获取已注册的数据库信息
        db_info = self.get_db_info(id)
        if not db_info:
            raise KeyError(f"Database '{id}' not found in registry")
        
        # 获取 engine（可能需要重新连接）
        try:
            engine = db_connector.get_engine(id)
        except KeyError:
            # 重新注册连接
            engine = db_connector.register(id, db_info["db_type"], db_info["connection_config"])
        
        # 重新抽取 schema
        table_meta_list = extract_schema(engine)
        logger.info(f"Re-extracted {len(table_meta_list)} tables from database '{id}'")
        
        # 更新 ES
        try:
            es_client.index_table_info(id, table_meta_list)
        except Exception as e:
            logger.warning(f"Failed to update ES index for '{id}': {e}")
        
        # 更新本地存储
        try:
            self._save_to_local_db(
                id,
                db_info["db_type"],
                db_info["connection_config"],
                db_info.get("description_text"),
                table_meta_list
            )
        except sqlite3.Error as e:
            logger.error(f"Failed to update local DB for '{id}': {e}")
            raise
        
        logger.info(f"Schema refreshed for database '{id}'")
        
        # 重建知识库索引
        try:
            self.build_knowledge_index(id, table_meta_list)
        except Exception as e:
            logger.warning(f"知识库索引重建失败: {e}")
        
        return table_meta_list


# 模块级实例
knowledge_base = KnowledgeBase()
