"""Neo4j 知识图谱客户端，用于构建和查询数据库元数据的知识图谱"""

import logging
from typing import Optional

from neo4j import GraphDatabase

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import config

logger = logging.getLogger(__name__)


class Neo4jClient:
    """Neo4j 知识图谱客户端，用于构建和查询数据库元数据的知识图谱"""

    def __init__(self):
        """连接 Neo4j
        - 仅在 NEO4J_FLAG=True 时真正连接
        - 使用 GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))
        - 连接失败记录日志但不抛异常
        """
        self.driver = None
        self.enabled = config.NEO4J_FLAG
        
        if not self.enabled:
            logger.info("Neo4j is disabled (NEO4J_FLAG=False)")
            return
        
        try:
            self.driver = GraphDatabase.driver(
                config.NEO4J_URI,
                auth=(config.NEO4J_USERNAME, config.NEO4J_PASSWORD)
            )
            # 验证连接
            self.driver.verify_connectivity()
            logger.info(f"Connected to Neo4j at {config.NEO4J_URI}")
        except Exception as e:
            logger.error(f"Failed to connect to Neo4j: {e}")
            self.driver = None

    def build_knowledge_graph(self, db_id: str, tables: list, column_dimensions: dict, foreign_keys: dict) -> bool:
        """构建知识图谱
        
        参数:
        - db_id: 数据库标识
        - tables: list[TableMeta] (有 table_name, comment, columns 属性；每个 column 有 name, type, comment, is_pk, fk_ref)
        - column_dimensions: dict 格式 {table_name: [{column_name, dimension, dimension_reason}]}
          dimension 取值: entity/attribute/metric/time_dim/spatial_dim/other
        - foreign_keys: dict 格式 {table_name: [{from_col, to_table, to_col}]}
        
        返回: bool 是否成功
        """
        if not self.enabled or not self.driver:
            logger.debug("Neo4j is disabled or not connected, skipping build_knowledge_graph")
            return False
        
        try:
            # 1. 先清除旧数据
            self.clear_database_graph(db_id)
            
            with self.driver.session() as session:
                # 2. 创建 Database 节点
                session.run(
                    "MERGE (db:Database {db_id: $db_id})",
                    db_id=db_id
                )
                logger.debug(f"Created Database node for db_id={db_id}")
                
                # 3. 对每个表创建节点和关系
                for table_meta in tables:
                    # table_meta 可能是 TableMeta 对象或 dict
                    if hasattr(table_meta, 'to_dict'):
                        table_dict = table_meta.to_dict()
                    else:
                        table_dict = table_meta
                    
                    table_name = table_dict["table_name"]
                    table_comment = table_dict.get("comment", "") or ""
                    columns = table_dict.get("columns", [])
                    
                    # 获取该表的列维度信息
                    table_dimensions = column_dimensions.get(table_name, [])
                    dim_map = {d["column_name"]: d.get("dimension", "other") for d in table_dimensions}
                    # 新增：构建 dimension_reason 映射
                    dim_reason_map = {d["column_name"]: d.get("dimension_reason", "") for d in table_dimensions}
                    
                    # 3a. 创建 Table 节点
                    session.run(
                        """
                        MERGE (t:Table {db_id: $db_id, table_name: $table_name})
                        SET t.comment = $comment
                        """,
                        db_id=db_id,
                        table_name=table_name,
                        comment=table_comment
                    )
                    
                    # 3b. 创建 Database -> Table 关系
                    session.run(
                        """
                        MATCH (db:Database {db_id: $db_id})
                        MATCH (t:Table {db_id: $db_id, table_name: $table_name})
                        MERGE (db)-[:CONTAINS]->(t)
                        """,
                        db_id=db_id,
                        table_name=table_name
                    )
                    
                    # 3c. 对每个列创建节点和关系
                    for col in columns:
                        col_name = col["name"]
                        col_type = col.get("type", "")
                        col_comment = col.get("comment", "") or ""
                        is_pk = col.get("is_pk", False)
                        dimension = dim_map.get(col_name, "other")
                        
                        # 获取 dimension_reason
                        dimension_reason = dim_reason_map.get(col_name, "")
                        
                        # 创建 Column 节点（新增 dimension_reason 属性）
                        session.run(
                            """
                            MERGE (c:Column {db_id: $db_id, table_name: $table_name, column_name: $column_name})
                            SET c.col_type = $col_type,
                                c.comment = $comment,
                                c.dimension = $dimension,
                                c.dimension_reason = $dimension_reason,
                                c.is_pk = $is_pk
                            """,
                            db_id=db_id,
                            table_name=table_name,
                            column_name=col_name,
                            col_type=col_type,
                            comment=col_comment,
                            dimension=dimension,
                            dimension_reason=dimension_reason,
                            is_pk=is_pk
                        )
                        
                        # 创建 Table -> Column 关系
                        session.run(
                            """
                            MATCH (t:Table {db_id: $db_id, table_name: $table_name})
                            MATCH (c:Column {db_id: $db_id, table_name: $table_name, column_name: $column_name})
                            MERGE (t)-[:HAS_COLUMN]->(c)
                            """,
                            db_id=db_id,
                            table_name=table_name,
                            column_name=col_name
                        )
                
                # 4. 创建外键关系
                for table_name, fk_list in foreign_keys.items():
                    for fk in fk_list:
                        from_col = fk.get("from_col", "")
                        to_table = fk.get("to_table", "")
                        to_col = fk.get("to_col", "")
                        
                        if from_col and to_table and to_col:
                            session.run(
                                """
                                MATCH (t1:Table {db_id: $db_id, table_name: $from_table})
                                MATCH (t2:Table {db_id: $db_id, table_name: $to_table})
                                MERGE (t1)-[:FOREIGN_KEY {from_col: $from_col, to_col: $to_col}]->(t2)
                                """,
                                db_id=db_id,
                                from_table=table_name,
                                to_table=to_table,
                                from_col=from_col,
                                to_col=to_col
                            )
                
                # 5. 创建 Dimension 维度分类节点
                DIMENSION_TYPES = {
                    "entity": "实体",
                    "attribute": "属性",
                    "metric": "指标",
                    "time_dim": "时间维度",
                    "spatial_dim": "空间维度",
                    "other": "其他"
                }
                
                try:
                    # 5a. 创建 Dimension 节点
                    for dim_type, dim_label in DIMENSION_TYPES.items():
                        session.run(
                            """
                            MERGE (d:Dimension {db_id: $db_id, dimension_type: $dim_type})
                            SET d.label = $label, d.description = $description
                            """,
                            db_id=db_id,
                            dim_type=dim_type,
                            label=dim_label,
                            description=f"{dim_label}类型的数据列"
                        )
                    
                    # 5b. 将每个 Column 连接到对应的 Dimension 节点
                    session.run(
                        """
                        MATCH (c:Column {db_id: $db_id})
                        MATCH (d:Dimension {db_id: $db_id, dimension_type: c.dimension})
                        MERGE (c)-[:BELONGS_TO_DIMENSION]->(d)
                        """,
                        db_id=db_id
                    )
                    
                    # 5c. 让 Dimension 节点关联到 Database 节点
                    session.run(
                        """
                        MATCH (db:Database {db_id: $db_id})
                        MATCH (d:Dimension {db_id: $db_id})
                        MERGE (db)-[:HAS_DIMENSION]->(d)
                        """,
                        db_id=db_id
                    )
                    logger.debug(f"Created Dimension nodes for db_id={db_id}")
                except Exception as e:
                    logger.warning(f"Failed to create Dimension nodes (non-blocking): {e}")
                
                # 6. 创建同实体跨表关联 (SAME_ENTITY)
                # 查找所有 dimension="entity" 的列，按列名分组
                result = session.run(
                    """
                    MATCH (c:Column {db_id: $db_id, dimension: 'entity'})
                    RETURN c.column_name AS column_name, c.table_name AS table_name
                    """,
                    db_id=db_id
                )
                
                # 按列名分组
                entity_columns = {}
                for record in result:
                    col_name = record["column_name"]
                    tbl_name = record["table_name"]
                    if col_name not in entity_columns:
                        entity_columns[col_name] = []
                    entity_columns[col_name].append(tbl_name)
                
                # 创建 SAME_ENTITY 关系（相同列名出现在不同表中）
                for col_name, table_list in entity_columns.items():
                    if len(table_list) > 1:
                        # 两两建立关系
                        for i in range(len(table_list)):
                            for j in range(i + 1, len(table_list)):
                                session.run(
                                    """
                                    MATCH (c1:Column {db_id: $db_id, table_name: $table1, column_name: $column_name})
                                    MATCH (c2:Column {db_id: $db_id, table_name: $table2, column_name: $column_name})
                                    MERGE (c1)-[:SAME_ENTITY]->(c2)
                                    MERGE (c2)-[:SAME_ENTITY]->(c1)
                                    """,
                                    db_id=db_id,
                                    table1=table_list[i],
                                    table2=table_list[j],
                                    column_name=col_name
                                )
            
            logger.info(f"Built knowledge graph for db_id={db_id} with {len(tables)} tables")
            return True
            
        except Exception as e:
            logger.error(f"Failed to build knowledge graph for db_id={db_id}: {e}")
            return False

    def find_related_tables(self, db_id: str, entity_name: str) -> list[dict]:
        """查找与指定实体相关的所有表
        
        Cypher 查询逻辑:
        - 查找 Column 节点中 dimension='entity' 且 column_name 包含 entity_name 的节点
        - 通过 HAS_COLUMN 反向找到对应的 Table 节点
        - 返回: [{table_name, comment, column_name, col_type}]
        """
        if not self.enabled or not self.driver:
            logger.debug("Neo4j is disabled or not connected, skipping find_related_tables")
            return []
        
        try:
            with self.driver.session() as session:
                result = session.run(
                    """
                    MATCH (t:Table {db_id: $db_id})-[:HAS_COLUMN]->(c:Column {db_id: $db_id, dimension: 'entity'})
                    WHERE toLower(c.column_name) CONTAINS toLower($entity_name)
                    RETURN t.table_name AS table_name, 
                           t.comment AS comment,
                           c.column_name AS column_name,
                           c.col_type AS col_type
                    """,
                    db_id=db_id,
                    entity_name=entity_name
                )
                
                tables = []
                for record in result:
                    tables.append({
                        "table_name": record["table_name"],
                        "comment": record["comment"],
                        "column_name": record["column_name"],
                        "col_type": record["col_type"]
                    })
                
                logger.debug(f"Found {len(tables)} related tables for entity '{entity_name}' in db_id={db_id}")
                return tables
                
        except Exception as e:
            logger.error(f"Failed to find related tables for entity '{entity_name}': {e}")
            return []

    def find_join_path(self, db_id: str, table1: str, table2: str) -> list[dict]:
        """查找两个表之间的关联路径
        
        Cypher 查询逻辑:
        - 使用 shortestPath 查找 table1 和 table2 之间通过 FOREIGN_KEY 关系的最短路径
        - 返回路径上的所有节点和关系信息
        - 返回: [{from_table, from_col, to_table, to_col}]
        """
        if not self.enabled or not self.driver:
            logger.debug("Neo4j is disabled or not connected, skipping find_join_path")
            return []
        
        try:
            with self.driver.session() as session:
                result = session.run(
                    """
                    MATCH (t1:Table {db_id: $db_id, table_name: $table1}),
                          (t2:Table {db_id: $db_id, table_name: $table2}),
                          path = shortestPath((t1)-[:FOREIGN_KEY*]-(t2))
                    UNWIND relationships(path) AS rel
                    RETURN startNode(rel).table_name AS from_table,
                           rel.from_col AS from_col,
                           endNode(rel).table_name AS to_table,
                           rel.to_col AS to_col
                    """,
                    db_id=db_id,
                    table1=table1,
                    table2=table2
                )
                
                join_path = []
                for record in result:
                    join_path.append({
                        "from_table": record["from_table"],
                        "from_col": record["from_col"],
                        "to_table": record["to_table"],
                        "to_col": record["to_col"]
                    })
                
                logger.debug(f"Found join path with {len(join_path)} steps between '{table1}' and '{table2}'")
                return join_path
                
        except Exception as e:
            logger.error(f"Failed to find join path between '{table1}' and '{table2}': {e}")
            return []

    def find_columns_by_dimension(self, db_id: str, dimension: str) -> list[dict]:
        """按维度类型查询所有列
        
        Args:
            db_id: 数据库ID
            dimension: 维度类型 ('entity'|'attribute'|'metric'|'time_dim'|'spatial_dim'|'other')
        
        Returns:
            [{"table_name": str, "column_name": str, "col_type": str, "comment": str, "dimension_reason": str}]
        """
        if not self.enabled or not self.driver:
            logger.debug("Neo4j is disabled or not connected, skipping find_columns_by_dimension")
            return []
        
        try:
            with self.driver.session() as session:
                result = session.run(
                    """
                    MATCH (t:Table {db_id: $db_id})-[:HAS_COLUMN]->(c:Column {db_id: $db_id, dimension: $dimension})
                    RETURN t.table_name AS table_name,
                           c.column_name AS column_name,
                           c.col_type AS col_type,
                           c.comment AS comment,
                           c.dimension_reason AS dimension_reason
                    """,
                    db_id=db_id,
                    dimension=dimension
                )
                
                columns = []
                for record in result:
                    columns.append({
                        "table_name": record["table_name"],
                        "column_name": record["column_name"],
                        "col_type": record["col_type"] or "",
                        "comment": record["comment"] or "",
                        "dimension_reason": record["dimension_reason"] or ""
                    })
                
                logger.debug(f"Found {len(columns)} columns with dimension '{dimension}' in db_id={db_id}")
                return columns
                
        except Exception as e:
            logger.error(f"Failed to find columns by dimension '{dimension}': {e}")
            return []

    def find_tables_with_dimensions(self, db_id: str, dimensions: list) -> list[dict]:
        """查找包含指定维度列的所有表（支持多维度组合查询）
        
        Args:
            db_id: 数据库ID
            dimensions: 维度类型列表，如 ['entity', 'metric']
        
        Returns:
            [{"table_name": str, "comment": str, "matched_columns": [{"column_name": str, "dimension": str}]}]
        """
        if not self.enabled or not self.driver:
            logger.debug("Neo4j is disabled or not connected, skipping find_tables_with_dimensions")
            return []
        
        if not dimensions:
            return []
        
        try:
            with self.driver.session() as session:
                result = session.run(
                    """
                    MATCH (t:Table {db_id: $db_id})-[:HAS_COLUMN]->(c:Column {db_id: $db_id})
                    WHERE c.dimension IN $dimensions
                    WITH t, collect({column_name: c.column_name, dimension: c.dimension}) as cols
                    RETURN t.table_name AS table_name, t.comment AS comment, cols
                    """,
                    db_id=db_id,
                    dimensions=dimensions
                )
                
                tables = []
                for record in result:
                    tables.append({
                        "table_name": record["table_name"],
                        "comment": record["comment"] or "",
                        "matched_columns": record["cols"]
                    })
                
                logger.debug(f"Found {len(tables)} tables with dimensions {dimensions} in db_id={db_id}")
                return tables
                
        except Exception as e:
            logger.error(f"Failed to find tables with dimensions {dimensions}: {e}")
            return []

    def get_dimension_statistics(self, db_id: str) -> dict:
        """获取数据库维度分布统计
        
        Returns:
            {
                "entity": {"count": 10, "tables": ["users", "orders"]},
                "attribute": {"count": 15, "tables": ["users", "products"]},
                "metric": {"count": 8, "tables": ["orders", "payments"]},
                "time_dim": {"count": 12, "tables": ["orders", "logs"]},
                "spatial_dim": {"count": 3, "tables": ["stores"]},
                "other": {"count": 5, "tables": ["config"]}
            }
        """
        if not self.enabled or not self.driver:
            logger.debug("Neo4j is disabled or not connected, skipping get_dimension_statistics")
            return {}
        
        try:
            with self.driver.session() as session:
                result = session.run(
                    """
                    MATCH (c:Column {db_id: $db_id})
                    WITH c.dimension as dim, c.table_name as tbl
                    WITH dim, collect(DISTINCT tbl) as tables, count(*) as cnt
                    RETURN dim, cnt, tables
                    """,
                    db_id=db_id
                )
                
                statistics = {}
                for record in result:
                    dim = record["dim"] or "other"
                    statistics[dim] = {
                        "count": record["cnt"],
                        "tables": record["tables"]
                    }
                
                logger.debug(f"Got dimension statistics for db_id={db_id}: {len(statistics)} dimensions")
                return statistics
                
        except Exception as e:
            logger.error(f"Failed to get dimension statistics: {e}")
            return {}

    def clear_database_graph(self, db_id: str) -> bool:
        """清除指定数据库的所有图数据
        
        Cypher: MATCH (n {db_id: $db_id}) DETACH DELETE n
        """
        if not self.enabled or not self.driver:
            logger.debug("Neo4j is disabled or not connected, skipping clear_database_graph")
            return False
        
        try:
            with self.driver.session() as session:
                session.run(
                    "MATCH (n {db_id: $db_id}) DETACH DELETE n",
                    db_id=db_id
                )
            logger.info(f"Cleared knowledge graph for db_id={db_id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to clear knowledge graph for db_id={db_id}: {e}")
            return False

    def close(self):
        """关闭 Neo4j 驱动连接"""
        if self.driver:
            try:
                self.driver.close()
                logger.info("Neo4j driver closed")
            except Exception as e:
                logger.error(f"Failed to close Neo4j driver: {e}")
            finally:
                self.driver = None

    def ping(self) -> bool:
        """连接检测，执行简单查询验证连接"""
        if not self.enabled or not self.driver:
            return False
        
        try:
            with self.driver.session() as session:
                result = session.run("RETURN 1 AS ping")
                record = result.single()
                return record is not None and record["ping"] == 1
        except Exception as e:
            logger.warning(f"Neo4j ping failed: {e}")
            return False


# 模块级实例
neo4j_client = Neo4jClient()
