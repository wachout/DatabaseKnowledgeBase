"""统一 LLM 调用层 - 兼容 OpenAI 协议"""

import logging
import json
from typing import Optional
from openai import OpenAI
from config import config
from utils.helpers import safe_json_parse

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(self):
        self.client = OpenAI(
            base_url=config.LLM_BASE_URL,
            api_key=config.LLM_API_KEY,
            timeout=config.LLM_TIMEOUT,
            max_retries=config.LLM_MAX_RETRIES,
        )
        self.default_model = config.LLM_MODEL
        self.default_temperature = config.LLM_TEMPERATURE
        self.default_max_tokens = config.LLM_MAX_TOKENS
        
        # 长文本模型客户端（配置缺失时回退到主模型）
        self._init_long_client()

    def _init_long_client(self):
        """初始化长文本模型客户端，配置缺失时回退到主模型"""
        try:
            long_base_url = config.LLM_LONG_BASE_URL or config.LLM_BASE_URL
            long_api_key = config.LLM_LONG_API_KEY or config.LLM_API_KEY
            
            if not long_api_key:
                logger.warning("Long context model API key not configured, falling back to main model")
                self.long_client = self.client
                self.long_model = self.default_model
                self.long_max_tokens = self.default_max_tokens
                return
            
            self.long_client = OpenAI(
                base_url=long_base_url,
                api_key=long_api_key,
                timeout=config.LLM_TIMEOUT,
                max_retries=config.LLM_MAX_RETRIES,
            )
            self.long_model = config.LLM_LONG_MODEL or self.default_model
            self.long_max_tokens = config.LLM_LONG_MAX_TOKENS or self.default_max_tokens
            logger.info(f"Long context model initialized: {self.long_model}")
        except Exception as e:
            logger.warning(f"Failed to initialize long context model client: {e}, falling back to main model")
            self.long_client = self.client
            self.long_model = self.default_model
            self.long_max_tokens = self.default_max_tokens

    def chat(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        """发送聊天请求，返回文本响应"""
        if system_prompt:
            messages = [{"role": "system", "content": system_prompt}] + messages
        
        try:
            response = self.client.chat.completions.create(
                model=model or self.default_model,
                messages=messages,
                temperature=temperature if temperature is not None else self.default_temperature,
                max_tokens=max_tokens or self.default_max_tokens,
            )
            content = response.choices[0].message.content or ""
            logger.debug(f"LLM response length: {len(content)}")
            return content
        except Exception as e:
            logger.error(f"LLM chat failed: {e}")
            raise

    def chat_json(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> Optional[dict]:
        """发送聊天请求，解析并返回 JSON dict"""
        # 在 system prompt 中追加 JSON 格式要求
        json_instruction = "\n请严格以 JSON 格式输出结果，不要包含其他内容。"
        if system_prompt:
            system_prompt += json_instruction
        else:
            system_prompt = "你是一个专业的数据分析助手。" + json_instruction
        
        text = self.chat(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
        )
        
        result = safe_json_parse(text)
        if result is None:
            logger.warning(f"Failed to parse LLM response as JSON: {text[:200]}")
        return result

    def chat_long(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        """发送长文本聊天请求，适用于超长上下文场景"""
        if system_prompt:
            messages = [{"role": "system", "content": system_prompt}] + messages
        
        try:
            response = self.long_client.chat.completions.create(
                model=model or self.long_model,
                messages=messages,
                temperature=temperature if temperature is not None else self.default_temperature,
                max_tokens=max_tokens or self.long_max_tokens,
            )
            content = response.choices[0].message.content or ""
            logger.debug(f"LLM long response length: {len(content)}")
            return content
        except Exception as e:
            logger.error(f"LLM chat_long failed: {e}")
            raise

    def chat_json_long(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> Optional[dict]:
        """发送长文本聊天请求，解析并返回 JSON dict，适用于超长上下文场景"""
        # 在 system prompt 中追加 JSON 格式要求
        json_instruction = "\n请严格以 JSON 格式输出结果，不要包含其他内容。"
        if system_prompt:
            system_prompt += json_instruction
        else:
            system_prompt = "你是一个专业的数据分析助手。" + json_instruction
        
        text = self.chat_long(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
        )
        
        result = safe_json_parse(text)
        if result is None:
            logger.warning(f"Failed to parse LLM long response as JSON: {text[:200]}")
        return result


# 模块级实例
llm_client = LLMClient()
