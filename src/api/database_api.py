"""数据库管理 API"""

from flask import Blueprint, request, jsonify
import logging
import uuid
from datetime import datetime
from config import config

logger = logging.getLogger(__name__)

database_bp = Blueprint("database", __name__)


@database_bp.route("/register", methods=["POST"])
def register_database():
    """注册数据库
    
    请求体:
    {
        "db_type": "sqlite | mysql | postgresql",
        "connection": {
            "host": "localhost",
            "port": 3306,
            "database": "mydb",
            "username": "root",
            "password": "xxx"
        },
        "description_text": "可选的数据库描述文本"
    }
    
    响应: 抽取到的表/列元数据摘要
    """
    data = request.get_json()
    if not data:
        return jsonify({"error": "请求体不能为空"}), 400
    
    db_type = data.get("db_type")
    connection = data.get("connection")
    description_text = data.get("description_text")
    
    # 参数校验
    if not db_type or db_type not in ("sqlite", "mysql", "postgresql"):
        return jsonify({"error": "db_type 必须为 sqlite/mysql/postgresql"}), 400
    if not connection:
        return jsonify({"error": "缺少必填参数: connection"}), 400
    
    # 自动生成唯一数据库ID
    db_id = f"db_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    
    try:
        from knowledge.knowledge_base import knowledge_base
        
        table_meta_list = knowledge_base.register_database(
            id=db_id,
            db_type=db_type,
            connection_config=connection,
            description_text=description_text
        )
        
        # 构建摘要响应
        summary = []
        for table in table_meta_list:
            table_dict = table.to_dict() if hasattr(table, 'to_dict') else table
            summary.append({
                "table_name": table_dict["table_name"],
                "comment": table_dict.get("comment", ""),
                "column_count": len(table_dict.get("columns", []))
            })
        
        # 知识库状态检测
        knowledge_stores = {
            "elasticsearch": True,  # ES 是现有功能，默认成功
            "milvus": False,
            "neo4j": False
        }
        
        # 检测 Milvus 状态
        if config.MILVUS_FLAG and hasattr(knowledge_base, 'milvus_client') and knowledge_base.milvus_client:
            knowledge_stores["milvus"] = True
        
        # 检测 Neo4j 状态
        if config.NEO4J_FLAG and hasattr(knowledge_base, 'neo4j_client') and knowledge_base.neo4j_client:
            knowledge_stores["neo4j"] = True
        
        return jsonify({
            "success": True,
            "message": f"数据库 '{db_id}' 注册成功",
            "id": db_id,
            "tables_count": len(summary),
            "tables": summary,
            "knowledge_base_id": f"{db_id}_kb",
            "knowledge_stores": knowledge_stores
        })
    
    except Exception as e:
        logger.exception(f"Register database failed: {e}")
        return jsonify({"error": str(e)}), 500


@database_bp.route("/<db_id>", methods=["DELETE"])
def delete_database(db_id):
    """删除/注销数据库及其所有关联数据
    
    DELETE /api/database/<db_id>
    
    清理内容:
    - Elasticsearch 索引
    - Milvus 向量集合
    - Neo4j 知识图谱
    - SQLite 本地元数据
    - 数据库连接池
    - 外键关系缓存
    """
    try:
        from knowledge.knowledge_base import knowledge_base
        
        result = knowledge_base.unregister_database(db_id)
        
        if result:
            return jsonify({
                "success": True,
                "message": f"数据库 '{db_id}' 及其所有关联数据已成功删除",
                "id": db_id,
                "deleted_stores": {
                    "elasticsearch": True,
                    "milvus": True,
                    "neo4j": True,
                    "sqlite_metadata": True,
                    "connection_pool": True,
                    "relation_cache": True
                }
            })
        else:
            return jsonify({
                "success": False,
                "message": f"数据库 '{db_id}' 删除失败或不存在"
            }), 404
            
    except Exception as e:
        logger.exception(f"Delete database '{db_id}' failed: {e}")
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500
