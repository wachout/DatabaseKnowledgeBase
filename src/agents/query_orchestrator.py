"""查询主编排器 - 串联所有智能体步骤"""

import logging
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.metadata_agent import metadata_agent
from agents.decompose_agent import decompose_agent
from agents.intent_agent import intent_agent
from agents.sql_agent import sql_agent
from agents.result_agent import result_agent
from knowledge.knowledge_base import knowledge_base

logger = logging.getLogger(__name__)


class QueryOrchestrator:
    """查询主编排器：串联所有智能体步骤，实现完整的智能问数管道"""
    
    def run(self, db_id: str, query: str) -> dict:
        """执行完整的智能问数管道
        
        步骤1:   加载数据库结构
        步骤1.2: 元数据查询快速通道
        步骤1.3: ES 召回相关表
        步骤1.5: 问题拆解与逻辑分析
        步骤2:   意图识别
        步骤3:   SQL 生成闭环
        步骤4:   结果增强
        
        Args:
            db_id: 数据库唯一标识
            query: 用户自然语言问题
            
        Returns:
            最终结果 dict，包含 SQL、执行结果、增强信息等
        """
        logger.info(f"Query orchestrator started: db_id={db_id}, query={query}")
        
        # ===== 步骤1: 加载数据库结构 =====
        schema = metadata_agent.load_schema(db_id)
        if not schema:
            logger.warning(f"No schema found for database '{db_id}'")
            return {
                "sql": None,
                "sql_type": None,
                "execution_result": None,
                "satisfaction_score": 0.0,
                "columns_with_description": [],
                "columns_with_table_prefix": [],
                "logical_calculations": [],
                "tables_used": [],
                "error": f"数据库 '{db_id}' 未注册或无表结构",
                "success": False
            }
        
        logger.info(f"Step 1: Loaded {len(schema)} tables")
        
        # ===== 步骤1.2: 元数据查询快速通道 =====
        meta_result = metadata_agent.is_metadata_query(query, schema)
        if meta_result and meta_result.get("is_metadata"):
            logger.info("Step 1.2: Metadata quick path triggered")
            return {
                "sql": None,
                "sql_type": "METADATA",
                "execution_result": {"answer": meta_result.get("answer", "")},
                "satisfaction_score": meta_result.get("confidence", 1.0),
                "columns_with_description": [],
                "columns_with_table_prefix": [],
                "logical_calculations": [],
                "tables_used": [],
                "is_metadata_query": True,
                "metadata_type": meta_result.get("metadata_type"),
                "success": True
            }
        
        # ===== 步骤1.3: 混合召回相关表 (ES + Milvus) =====
        recalled_tables = knowledge_base.hybrid_recall_tables(db_id, query, top_k=10)
        logger.info(f"Step 1.3: Hybrid recalled {len(recalled_tables)} tables")
        
        # 如果 ES 没有召回结果，使用全量 schema
        table_info_list = recalled_tables if recalled_tables else schema
        
        # ===== 步骤1.5: 问题拆解与逻辑分析 =====
        decomposition = decompose_agent.decompose(db_id, query, table_info_list)
        
        # 使用 LIKE 匹配缩小后的表列表
        filtered_tables = decomposition.get("filtered_tables", table_info_list)
        logger.info(f"Step 1.5: Decomposed, filtered to {len(filtered_tables)} tables")
        
        # === 新增：通过 Neo4j 查找同主体关联表 ===
        if hasattr(knowledge_base, 'get_related_tables_by_entity') and knowledge_base.neo4j_client:
            try:
                # 从拆解结果中获取实体列表
                entities = decomposition.get("entities", [])
                neo4j_tables = set()
                for entity in entities:
                    related = knowledge_base.get_related_tables_by_entity(db_id, entity)
                    for r in related:
                        neo4j_tables.add(r.get("table_name", ""))
                
                # 将 Neo4j 找到的关联表补充到候选表集合中
                if neo4j_tables:
                    existing_table_names = {t.get("table_name") or t.get("name", "") for t in filtered_tables}
                    for tn in neo4j_tables:
                        if tn and tn not in existing_table_names:
                            # 从完整 schema 中找到该表的信息
                            for full_t in schema:
                                full_t_dict = full_t.to_dict() if hasattr(full_t, 'to_dict') else full_t
                                if (full_t_dict.get("table_name") or full_t_dict.get("name", "")) == tn:
                                    filtered_tables.append(full_t_dict)
                                    logger.info(f"Neo4j 补充关联表: {tn}")
                                    break
            except Exception as e:
                logger.warning(f"Neo4j 关联表查找失败（不影响主流程）: {e}")
        
        # ===== 步骤2: 意图识别 =====
        intent_result = intent_agent.recognize(query, filtered_tables, decomposition)
        logger.info(f"Step 2: Intent recognized - type={intent_result.get('query_type')}")
        
        # ===== 步骤3: SQL 生成闭环 =====
        # 获取数据库类型
        db_info = knowledge_base.get_db_info(db_id)
        db_type = db_info.get("db_type", "sqlite") if db_info else "sqlite"
        
        sql_result = sql_agent.generate_and_execute(
            db_id=db_id,
            query=query,
            intent=intent_result,
            table_info_list=filtered_tables,
            db_type=db_type
        )
        logger.info(f"Step 3: SQL generated, success={sql_result.get('success')}")
        
        if not sql_result.get("success"):
            return {
                "sql": sql_result.get("generated_sql", ""),
                "sql_type": sql_result.get("sql_type", ""),
                "execution_result": None,
                "satisfaction_score": 0.0,
                "columns_with_description": [],
                "columns_with_table_prefix": [],
                "logical_calculations": [],
                "tables_used": intent_result.get("relevant_tables", []),
                "error": sql_result.get("error"),
                "success": False,
                "intent": intent_result,
                "decomposition": {
                    "entities": decomposition.get("entities", []),
                    "metrics": decomposition.get("metrics", []),
                    "analysis": decomposition.get("analysis", "")
                }
            }
        
        # ===== 步骤4: 结果增强 =====
        enhancement = result_agent.enhance(
            query=query,
            generated_sql=sql_result["generated_sql"],
            execution_result=sql_result["execution_result"],
            intent=intent_result,
            table_info_list=filtered_tables
        )
        logger.info("Step 4: Results enhanced")
        
        # ===== 返回最终结果 =====
        final_result = {
            "sql": sql_result["generated_sql"],
            "sql_type": sql_result["sql_type"],
            "execution_result": sql_result["execution_result"],
            "satisfaction_score": sql_result["satisfaction_score"],
            "columns_with_description": enhancement["columns_with_description"],
            "columns_with_table_prefix": enhancement["columns_with_table_prefix"],
            "logical_calculations": enhancement["logical_calculations"],
            "tables_used": enhancement["tables_used"],
            "success": True,
            "intent": intent_result,
            "decomposition": {
                "entities": decomposition.get("entities", []),
                "metrics": decomposition.get("metrics", []),
                "analysis": decomposition.get("analysis", "")
            }
        }
        
        logger.info(f"Query orchestrator completed successfully")
        return final_result


# 模块级实例
query_orchestrator = QueryOrchestrator()
