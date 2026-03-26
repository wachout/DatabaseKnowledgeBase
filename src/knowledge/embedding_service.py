"""向量 Embedding 生成服务，使用 OpenAI 兼容协议"""

import logging
from openai import OpenAI
from config import config

logger = logging.getLogger(__name__)


class EmbeddingService:
    """向量 Embedding 生成服务，使用 OpenAI 兼容协议"""

    # 批处理每批最大文本数量
    BATCH_SIZE = 20

    def __init__(self):
        """使用 config 中的 EMBEDDING_* 配置初始化 OpenAI 兼容客户端"""
        self.client = OpenAI(
            base_url=config.EMBEDDING_BASE_URL,
            api_key=config.EMBEDDING_API_KEY,
        )
        self.model_id = config.EMBEDDING_MODEL
        self.vector_length = config.EMBEDDING_VECTOR_LENGTH
        logger.info(f"EmbeddingService initialized with model: {self.model_id}, vector_length: {self.vector_length}")

    def embed_text(self, text: str) -> list[float]:
        """单文本向量化

        Args:
            text: 待向量化的文本

        Returns:
            embedding 向量 list[float]，异常时返回空列表
        """
        try:
            response = self.client.embeddings.create(
                model=self.model_id,
                input=text
            )
            return response.data[0].embedding
        except Exception as e:
            logger.error(f"Failed to embed text: {e}")
            return []

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """批量文本向量化

        Args:
            texts: 待向量化的文本列表

        Returns:
            与输入等长的向量列表，失败的位置填充空向量
        """
        if not texts:
            return []

        results: list[list[float]] = []

        # 分批处理，每批最多 BATCH_SIZE 条
        for batch_start in range(0, len(texts), self.BATCH_SIZE):
            batch_end = min(batch_start + self.BATCH_SIZE, len(texts))
            batch_texts = texts[batch_start:batch_end]

            try:
                response = self.client.embeddings.create(
                    model=self.model_id,
                    input=batch_texts
                )
                # 按 index 排序以保持顺序（API 返回可能乱序）
                sorted_data = sorted(response.data, key=lambda x: x.index)
                batch_results = [item.embedding for item in sorted_data]
                results.extend(batch_results)
            except Exception as e:
                logger.error(f"Failed to embed batch [{batch_start}:{batch_end}]: {e}")
                # 对应位置填充空向量
                results.extend([[] for _ in batch_texts])

        return results


# 模块级实例
embedding_service = EmbeddingService()
