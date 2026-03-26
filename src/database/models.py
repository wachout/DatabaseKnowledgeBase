"""数据库元数据模型"""

from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class ColumnMeta:
    """列元数据"""
    name: str
    type: str
    comment: Optional[str] = None
    is_pk: bool = False
    fk_ref: Optional[str] = None  # 格式: "table.column"
    
    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TableMeta:
    """表元数据"""
    table_name: str
    comment: Optional[str] = None
    columns: list[ColumnMeta] = field(default_factory=list)
    
    def to_dict(self) -> dict:
        return {
            "table_name": self.table_name,
            "comment": self.comment,
            "columns": [col.to_dict() for col in self.columns]
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "TableMeta":
        columns = [ColumnMeta(**col) for col in data.get("columns", [])]
        return cls(
            table_name=data["table_name"],
            comment=data.get("comment"),
            columns=columns
        )
