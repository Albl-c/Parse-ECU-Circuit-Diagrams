"""
Qwen Vision API客户端模块
支持图像编码、优化、API调用和重试机制
"""
import base64
import requests
import time
from PIL import Image
from io import BytesIO
from pathlib import Path
from typing import Dict, Any, Optional
import logging

# 导入配置
import sys
sys.path.append(str(Path(__file__).parent.parent))
from config import settings

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class QwenVisionAPI:
    """Qwen Vision API客户端"""

    def __init__(
        self,
        api_key: str = None,
        api_base: str = None,
        model: str = None,
        timeout: int = None
    ):
        """
        初始化API客户端

        Args:
            api_key: API密钥
            api_base: API基础URL
            model: 模型名称
            timeout: 请求超时时间（秒）
        """
        self.api_key = api_key or settings.QWEN_API_KEY
        self.api_base = api_base or settings.QWEN_API_BASE
        self.model = model or settings.QWEN_MODEL
        self.timeout = timeout or settings.TIMEOUT

        if not self.api_key:
            raise ValueError("API Key未配置，请在config/.env中设置QWEN_API_KEY")

        # 拼接完整的 endpoint URL（图像理解使用标准 chat/completions）
        self.endpoint = self.api_base.rstrip('/') + "/compatible-mode/v1/chat/completions"

        logger.info(f"API客户端初始化完成")
        logger.info(f"  Endpoint: {self.endpoint}")
        logger.info(f"  Model: {self.model}")
        logger.info(f"  Timeout: {self.timeout}s")

    def optimize_image(
        self,
        image_path: str | Path,
        max_size: int = None,
        quality: int = None
    ) -> bytes:
        """
        优化图像以减小传输大小

        Args:
            image_path: 图像文件路径
            max_size: 最大尺寸（像素）
            quality: JPEG压缩质量（1-100）

        Returns:
            优化后的图像字节数据
        """
        max_size = max_size or settings.OPTIMIZE_MAX_SIZE
        quality = quality or settings.OPTIMIZE_QUALITY

        try:
            # 打开图像
            img = Image.open(image_path)
            original_size = img.size

            # 如果图像过大，进行resize
            if max(img.size) > max_size:
                # 计算缩放比例（保持宽高比）
                ratio = max_size / max(img.size)
                new_size = tuple(int(dim * ratio) for dim in img.size)
                img = img.resize(new_size, Image.Resampling.LANCZOS)
                logger.info(f"  图像resize: {original_size} -> {img.size}")

            # 转换为RGB模式（JPEG不支持透明度）
            if img.mode in ('RGBA', 'LA', 'P'):
                # 创建白色背景
                background = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'P':
                    img = img.convert('RGBA')
                background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                img = background
            elif img.mode != 'RGB':
                img = img.convert('RGB')

            # 保存为JPEG格式到内存
            buffer = BytesIO()
            img.save(buffer, format='JPEG', quality=quality, optimize=True)
            optimized_data = buffer.getvalue()

            # 记录优化效果
            original_size_kb = Path(image_path).stat().st_size / 1024
            optimized_size_kb = len(optimized_data) / 1024
            ratio = optimized_size_kb / original_size_kb * 100

            logger.info(f"  图像优化: {original_size_kb:.1f}KB -> {optimized_size_kb:.1f}KB ({ratio:.1f}%)")

            return optimized_data

        except Exception as e:
            logger.error(f"图像优化失败: {e}")
            # 如果优化失败，返回原始文件内容
            with open(image_path, 'rb') as f:
                return f.read()

    def encode_image(
        self,
        image_path: str | Path,
        optimize: bool = None
    ) -> str:
        """
        将图像编码为base64

        Args:
            image_path: 图像文件路径
            optimize: 是否优化图像

        Returns:
            base64编码的图像字符串
        """
        optimize = optimize if optimize is not None else settings.OPTIMIZE_IMAGE

        try:
            if optimize:
                image_data = self.optimize_image(image_path)
            else:
                with open(image_path, 'rb') as f:
                    image_data = f.read()

            encoded = base64.b64encode(image_data).decode('utf-8')

            # 记录编码大小
            encoded_size_kb = len(encoded) / 1024
            logger.info(f"  Base64编码大小: {encoded_size_kb:.1f}KB")

            return encoded

        except Exception as e:
            logger.error(f"图像编码失败: {e}")
            raise

    def analyze_image(
        self,
        image_path: str | Path,
        prompt: str,
        optimize: bool = None,
        retry_times: int = None,
        stream: bool = False
    ) -> Dict[str, Any]:
        """
        调用API分析图像

        Args:
            image_path: 图像文件路径
            prompt: 分析提示词
            optimize: 是否优化图像
            retry_times: 重试次数

        Returns:
            API响应JSON
        """
        retry_times = retry_times if retry_times is not None else settings.RETRY_TIMES
        image_path = Path(image_path)

        logger.info(f"分析图像: {image_path.name}")

        # 编码图像
        optimize_resolved = optimize if optimize is not None else settings.OPTIMIZE_IMAGE
        try:
            image_base64 = self.encode_image(image_path, optimize=optimize_resolved)
        except Exception as e:
            return {
                'success': False,
                'error': f'图像编码失败: {e}',
                'response': None
            }
        # mime 必须随实际发送的数据走：optimize=True 一定是 JPEG，
        # optimize=False 直接送原图字节，按扩展名匹配
        if optimize_resolved:
            mime = 'image/jpeg'
        else:
            mime = {
                '.png': 'image/png',
                '.jpg': 'image/jpeg',
                '.jpeg': 'image/jpeg',
                '.webp': 'image/webp',
            }.get(image_path.suffix.lower(), 'image/jpeg')

        # 构建请求
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {self.api_key}'
        }

        payload = {
            'model': self.model,
            'messages': [
                {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'image_url',
                            'image_url': {
                                'url': f'data:{mime};base64,{image_base64}',
                                'max_pixels': settings.MAX_PIXELS,
                            }
                        },
                        {
                            'type': 'text',
                            'text': prompt
                        }
                    ]
                }
            ],
            'temperature': 0.1,  # 低温度提高稳定性
            'max_tokens': 8192   # reasoning模型推理链会吃掉大量token，避免内容截断
        }
        if stream:
            payload['stream'] = True

        # 重试机制
        for attempt in range(1, retry_times + 1):
            try:
                logger.info(f"  API调用 (尝试 {attempt}/{retry_times})...")

                start_time = time.time()
                response = requests.post(
                    self.endpoint,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout,
                    stream=stream
                )

                # 检查HTTP状态码
                if response.status_code == 200:
                    if stream:
                        result = self._consume_stream(response, start_time)
                    else:
                        result = response.json()
                    elapsed_time = time.time() - start_time
                    logger.info(f"  响应时间: {elapsed_time:.2f}s")
                    logger.info(f"  ✅ API调用成功")
                    return {
                        'success': True,
                        'error': None,
                        'response': result,
                        'elapsed_time': elapsed_time,
                        'attempt': attempt
                    }
                else:
                    elapsed_time = time.time() - start_time
                    logger.info(f"  响应时间: {elapsed_time:.2f}s")
                    error_msg = f'HTTP {response.status_code}: {response.text}'
                    logger.warning(f"  ⚠️ API调用失败: {error_msg}")

                    # 如果是最后一次尝试，返回错误
                    if attempt == retry_times:
                        return {
                            'success': False,
                            'error': error_msg,
                            'response': None
                        }

                    # 否则等待后重试
                    wait_time = 2 ** attempt  # 指数退避
                    logger.info(f"  等待 {wait_time}s 后重试...")
                    time.sleep(wait_time)

            except requests.Timeout:
                error_msg = f'请求超时 (>{self.timeout}s)'
                logger.warning(f"  ⚠️ {error_msg}")

                if attempt == retry_times:
                    return {
                        'success': False,
                        'error': error_msg,
                        'response': None
                    }

                wait_time = 2 ** attempt
                logger.info(f"  等待 {wait_time}s 后重试...")
                time.sleep(wait_time)

            except Exception as e:
                error_msg = f'请求异常: {e}'
                logger.error(f"  ❌ {error_msg}")

                if attempt == retry_times:
                    return {
                        'success': False,
                        'error': error_msg,
                        'response': None
                    }

                wait_time = 2 ** attempt
                logger.info(f"  等待 {wait_time}s 后重试...")
                time.sleep(wait_time)

        # 不应该到达这里
        return {
            'success': False,
            'error': '所有重试均失败',
            'response': None
        }

    def _consume_stream(self, response, start_time: float) -> Dict[str, Any]:
        """消费 SSE 流，累积 delta.content 成完整 content，组装成与非流式等价的响应结构。"""
        import json as _json
        content_parts = []
        reasoning_parts = []  # a3b 类 thinking 模型把内容塞在 delta.reasoning_content
        finish_reason = None
        usage = None
        model_name = None
        resp_id = None
        last_log = start_time
        chunks_seen = 0

        for raw in response.iter_lines(decode_unicode=True):
            if not raw:
                continue
            if raw.startswith('data: '):
                data_str = raw[6:]
            elif raw.startswith('data:'):
                data_str = raw[5:]
            else:
                continue
            if data_str.strip() == '[DONE]':
                break
            try:
                chunk = _json.loads(data_str)
            except _json.JSONDecodeError:
                continue
            chunks_seen += 1
            resp_id = resp_id or chunk.get('id')
            model_name = model_name or chunk.get('model')
            if chunk.get('usage'):
                usage = chunk['usage']
            for ch in chunk.get('choices', []) or []:
                delta = ch.get('delta') or {}
                if delta.get('content'):
                    content_parts.append(delta['content'])
                if delta.get('reasoning_content'):
                    reasoning_parts.append(delta['reasoning_content'])
                if ch.get('finish_reason'):
                    finish_reason = ch['finish_reason']
            now = time.time()
            if now - last_log >= 15:
                logger.info(f"  stream 进行中: {chunks_seen} chunks, "
                            f"content {sum(len(p) for p in content_parts)} 字符, "
                            f"reasoning {sum(len(p) for p in reasoning_parts)} 字符, "
                            f"已耗时 {now - start_time:.1f}s")
                last_log = now

        full_content = ''.join(content_parts)
        full_reasoning = ''.join(reasoning_parts)
        # content 为空但 reasoning 有内容(thinking 模型)→ 用 reasoning 兜底,下游再 extract JSON
        if not full_content and full_reasoning:
            logger.info(f"  stream 完成: content 为空, 用 reasoning_content 兜底 ({len(full_reasoning)} 字符)")
            full_content = full_reasoning
        else:
            logger.info(f"  stream 完成: {chunks_seen} chunks, content {len(full_content)} 字符, reasoning {len(full_reasoning)} 字符")
        return {
            'id': resp_id,
            'model': model_name,
            'choices': [{
                'index': 0,
                'message': {'role': 'assistant', 'content': full_content,
                            'reasoning_content': full_reasoning or None},
                'finish_reason': finish_reason
            }],
            'usage': usage
        }

    def extract_response_text(self, api_response: Dict[str, Any]) -> Optional[str]:
        """
        从响应中提取文本内容

        Args:
            api_response: API响应JSON

        Returns:
            提取的文本内容，失败返回None
        """
        try:
            if not api_response or 'response' not in api_response:
                return None

            response = api_response['response']

            # 标准OpenAI格式
            if 'choices' in response and len(response['choices']) > 0:
                choice = response['choices'][0]
                if 'message' in choice and 'content' in choice['message']:
                    return choice['message']['content']

            return None

        except Exception as e:
            logger.error(f"提取响应文本失败: {e}")
            return None


class ClaudeAPI:
    """Claude API 客户端（loop 主链路用，输入 PDF / 图像）。

    与 QwenVisionAPI 方法签名兼容：
      - analyze_image(file_path, prompt, stream=True) -> dict
      - extract_response_text(api_result) -> Optional[str]
    返回的 response 结构沿用 OpenAI 风格（choices[0].message.content + reasoning_content），
    让 l2_tester.analyzer.L2Analyzer 零改动接入。

    按扩展名分发：.pdf 走 document content block，.png/.jpg/.jpeg/.webp 走 image block。
    """

    PDF_MEDIA = "application/pdf"
    IMG_MIME = {
        '.png': 'image/png',
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.webp': 'image/webp',
        '.gif': 'image/gif',
    }

    def __init__(
        self,
        api_key: str = None,
        model: str = None,
        timeout: int = None,
    ):
        try:
            from anthropic import Anthropic  # 延迟导入，避免 Qwen 路径强依赖
        except ImportError as e:
            raise ImportError(
                "未安装 anthropic SDK，请先 pip install anthropic>=0.40"
            ) from e

        self.api_key = api_key or settings.ANTHROPIC_API_KEY
        self.model = model or settings.CLAUDE_MODEL
        self.timeout = timeout or settings.TIMEOUT

        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY 未配置，请在 config/.env 中设置")

        self.client = Anthropic(api_key=self.api_key, timeout=self.timeout)
        logger.info(f"Claude API 客户端初始化完成")
        logger.info(f"  Model: {self.model}")
        logger.info(f"  Timeout: {self.timeout}s")

    def _build_file_block(self, file_path: Path) -> Dict[str, Any]:
        """根据扩展名构造 document 或 image content block（base64 内联）。"""
        ext = file_path.suffix.lower()
        with open(file_path, 'rb') as f:
            data_b64 = base64.standard_b64encode(f.read()).decode('utf-8')

        if ext == '.pdf':
            return {
                'type': 'document',
                'source': {
                    'type': 'base64',
                    'media_type': self.PDF_MEDIA,
                    'data': data_b64,
                },
            }

        mime = self.IMG_MIME.get(ext)
        if not mime:
            raise ValueError(f"Claude API 不支持的文件类型: {ext} ({file_path.name})")
        return {
            'type': 'image',
            'source': {
                'type': 'base64',
                'media_type': mime,
                'data': data_b64,
            },
        }

    def _to_openai_shape(
        self,
        message,
        elapsed_time: float,
    ) -> Dict[str, Any]:
        """把 anthropic Message 转成 OpenAI 风格响应（analyzer 期望的形状）。"""
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        for blk in (message.content or []):
            btype = getattr(blk, 'type', None)
            if btype == 'text':
                text_parts.append(getattr(blk, 'text', '') or '')
            elif btype == 'thinking':
                thinking_parts.append(getattr(blk, 'thinking', '') or '')
        full_text = ''.join(text_parts)
        full_thinking = ''.join(thinking_parts)

        usage = getattr(message, 'usage', None)
        usage_dict = None
        if usage is not None:
            usage_dict = {
                'prompt_tokens': getattr(usage, 'input_tokens', None),
                'completion_tokens': getattr(usage, 'output_tokens', None),
                'cache_creation_input_tokens': getattr(usage, 'cache_creation_input_tokens', None),
                'cache_read_input_tokens': getattr(usage, 'cache_read_input_tokens', None),
            }

        return {
            'id': getattr(message, 'id', None),
            'model': getattr(message, 'model', self.model),
            'choices': [{
                'index': 0,
                'message': {
                    'role': 'assistant',
                    'content': full_text,
                    'reasoning_content': full_thinking or None,
                },
                'finish_reason': getattr(message, 'stop_reason', None),
            }],
            'usage': usage_dict,
        }

    def analyze_image(
        self,
        image_path: str | Path,
        prompt: str,
        optimize: bool = None,  # noqa: ARG002 (与 Qwen 接口对齐，PDF 路径不优化)
        retry_times: int = None,
        stream: bool = True,
    ) -> Dict[str, Any]:
        """对单个文件（PDF 或图像）调 Claude API，返回与 Qwen 兼容的结果字典。"""
        retry_times = retry_times if retry_times is not None else settings.RETRY_TIMES
        file_path = Path(image_path)
        logger.info(f"Claude 分析: {file_path.name}")

        try:
            file_block = self._build_file_block(file_path)
        except Exception as e:
            return {'success': False, 'error': f'文件编码失败: {e}', 'response': None}

        messages = [{
            'role': 'user',
            'content': [
                file_block,
                {'type': 'text', 'text': prompt},
            ],
        }]

        for attempt in range(1, retry_times + 1):
            logger.info(f"  Claude 调用 (尝试 {attempt}/{retry_times})...")
            start = time.time()
            try:
                if stream:
                    message = self._call_stream(messages, start)
                else:
                    # 注：claude-opus-4-7 不接受 temperature 参数（API 会 400）
                    message = self.client.messages.create(
                        model=self.model,
                        max_tokens=8192,
                        messages=messages,
                    )
                elapsed = time.time() - start
                logger.info(f"  响应时间: {elapsed:.2f}s")
                logger.info(f"  ✅ Claude 调用成功")
                return {
                    'success': True,
                    'error': None,
                    'response': self._to_openai_shape(message, elapsed),
                    'elapsed_time': elapsed,
                    'attempt': attempt,
                }
            except Exception as e:
                err_msg = f'{type(e).__name__}: {e}'
                logger.warning(f"  ⚠️ Claude 调用失败: {err_msg}")
                if attempt == retry_times:
                    return {'success': False, 'error': err_msg, 'response': None}
                wait = 2 ** attempt
                logger.info(f"  等待 {wait}s 后重试...")
                time.sleep(wait)

        return {'success': False, 'error': '所有重试均失败', 'response': None}

    def _call_stream(self, messages, start_time: float):
        """以 stream 方式调 messages.create，累计后返回最终 Message 对象。"""
        last_log = start_time
        text_chars = 0
        with self.client.messages.stream(
            model=self.model,
            max_tokens=8192,
            messages=messages,
        ) as stream:
            for text in stream.text_stream:
                text_chars += len(text)
                now = time.time()
                if now - last_log >= 15:
                    logger.info(
                        f"  stream 进行中: content {text_chars} 字符, "
                        f"已耗时 {now - start_time:.1f}s"
                    )
                    last_log = now
            final = stream.get_final_message()
        logger.info(f"  stream 完成: content {text_chars} 字符")
        return final

    def extract_response_text(self, api_response: Dict[str, Any]) -> Optional[str]:
        """与 QwenVisionAPI 一致：从 choices[0].message.content 取文本。"""
        try:
            if not api_response or 'response' not in api_response:
                return None
            response = api_response['response']
            if 'choices' in response and response['choices']:
                msg = response['choices'][0].get('message') or {}
                return msg.get('content')
            return None
        except Exception as e:
            logger.error(f"提取响应文本失败: {e}")
            return None


if __name__ == "__main__":
    # 测试代码
    print("Qwen Vision API客户端测试")
    print("=" * 80)

    # 检查配置
    if not settings.QWEN_API_KEY:
        print("⚠️  警告: QWEN_API_KEY未配置")
        print("请在config/.env文件中设置API密钥")
        exit(1)

    # 创建客户端
    client = QwenVisionAPI()

    # 查找测试图像
    output_images_dir = settings.OUTPUT_IMAGES_DIR
    test_images = list(output_images_dir.glob("*.png"))

    if not test_images:
        print("⚠️  未找到测试图像")
        print(f"请先运行converter.py生成图像到: {output_images_dir}")
        exit(1)

    print(f"\n找到 {len(test_images)} 张测试图像")
    print(f"使用第一张进行测试: {test_images[0].name}")

    # 测试图像编码
    print("\n测试图像编码...")
    try:
        encoded = client.encode_image(test_images[0], optimize=True)
        print(f"✅ 编码成功: {len(encoded)} 字符")
    except Exception as e:
        print(f"❌ 编码失败: {e}")
        exit(1)

    # 测试API调用
    print("\n测试API调用...")
    test_prompt = "请描述这张图像的内容。"
    result = client.analyze_image(test_images[0], test_prompt)

    if result['success']:
        print(f"✅ API调用成功")
        text = client.extract_response_text(result)
        if text:
            print(f"\n响应内容:\n{text[:200]}...")
    else:
        print(f"❌ API调用失败: {result['error']}")
