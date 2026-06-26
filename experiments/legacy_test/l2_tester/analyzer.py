"""L2 图像分析器：单张图 → 调用模型 → 解析 JSON → 字段校验。

L2 链路核心模块。本文件从 model_tester/image_analyzer.py 抽取 L2 路径迁入，
方法体未改动，只做了三件事：
1. 删除 L1/L3 分支（test_level1/test_level3/test_all_levels/batch_test）
2. 删除 _validate_json_structure 中的 level1/level3 分支
3. 把 test_level2 改名 test_image，prompt 由构造方传入
"""
import json
import time
import re
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional
import logging

import sys
sys.path.append(str(Path(__file__).parent.parent))
from config import settings
from l2_tester.api_client import QwenVisionAPI
from prompts.loader import load_meta

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def _required_fields_for(version: str) -> list[str]:
    """从 prompts/<version>/meta.yaml 的 output_schema 读必填字段名（取键）。

    新增 prompt 版本时只需建 prompts/v??/{prompt.md, meta.yaml}，不必改本文件。
    """
    meta = load_meta(version)  # 版本不存在直接抛 FileNotFoundError
    schema = (meta or {}).get("output_schema") or {}
    if not isinstance(schema, dict) or not schema:
        raise ValueError(
            f"prompts/{version}/meta.yaml 缺少 output_schema 或为空，无法决定必填字段"
        )
    return list(schema.keys())


class L2Analyzer:
    """L2 图像分析器（原 ImageAnalyzer 的 L2 路径）。"""

    def __init__(self, api_client: QwenVisionAPI = None, prompt: str = None,
                 prompt_version: str = 'v1'):
        """
        Args:
            api_client: QwenVisionAPI 实例，缺省时新建一个默认 client
            prompt: 完整 prompt 文本（由调用方从 prompts.loader 加载传入）
            prompt_version: 'v1' 或 'v2'，决定字段集与 v2 行级软警告
        """
        if prompt is None:
            raise ValueError("prompt 不能为空，请通过 prompts.loader.load_prompt(version) 提供")
        try:
            self.required_fields = _required_fields_for(prompt_version)
        except FileNotFoundError as e:
            raise ValueError(f"未知 prompt_version: {prompt_version} ({e})") from e
        self.api_client = api_client or QwenVisionAPI()
        self.prompt = prompt
        self.prompt_version = prompt_version
        self.request_interval = settings.REQUEST_INTERVAL
        logger.info(f"L2Analyzer 初始化完成 (prompt_version={prompt_version})")

    # ---- 以下两个私有方法逐字保留自原 image_analyzer.py ----

    def _extract_json_from_response(self, response_text: str) -> Optional[Dict[str, Any]]:
        if not response_text:
            return None
        try:
            return json.loads(response_text)
        except json.JSONDecodeError:
            json_match = re.search(
                r'```json\s*(.*?)\s*```',
                response_text,
                re.DOTALL | re.IGNORECASE
            )
            if json_match:
                json_str = json_match.group(1)
                try:
                    return json.loads(json_str)
                except json.JSONDecodeError:
                    pass
            json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
            if json_match:
                json_str = json_match.group(0)
                try:
                    return json.loads(json_str)
                except json.JSONDecodeError:
                    pass
            return None

    def _validate_json_structure(self, data: Dict[str, Any]) -> tuple[bool, Optional[str]]:
        """按 self.required_fields（来自 meta.yaml output_schema）做硬校验。"""
        try:
            if 'interfaces' not in data:
                return False, "缺少'interfaces'字段"
            if not isinstance(data['interfaces'], list):
                return False, "'interfaces'必须是数组"
            for idx, item in enumerate(data['interfaces']):
                for field in self.required_fields:
                    if field not in item:
                        return False, f"第{idx + 1}条记录缺少'{field}'字段"
            return True, None
        except Exception as e:
            return False, f"验证异常: {e}"

    def _check_v2_row_warnings(self, item: Dict[str, Any]) -> List[str]:
        """对单行 v2 interface 做 4 项软检查，返回违反规则的描述列表（可能为空）。"""
        warnings: List[str] = []

        device_type = item.get('device_type')
        if device_type is None or device_type == '' or str(device_type).strip().upper() == 'N/A':
            warnings.append("v2 不允许 N/A 设备行")

        interface_name = str(item.get('interface') or '')
        if '*' in interface_name:
            warnings.append("Interface 不应带聚合后缀 (*n)")
        if re.search(r'\bALL\b', interface_name):
            warnings.append("Interface 不应使用 ALL 聚合")

        if device_type is not None and ';' in str(device_type):
            warnings.append("单 cell 不应拼多个设备 (出现 ';')")

        index_val = item.get('index')
        if not (isinstance(index_val, str) and index_val == ''):
            warnings.append("v2 阶段 index 应固定为空字符串")

        return warnings

    # ---- 单张图测试入口（原 test_level2 → test_image，方法体不变） ----

    def test_image(self, image_path: str | Path) -> Dict[str, Any]:
        """对单张图执行 L2 测试，返回结果字典（结构与原 test_level2 完全一致）。"""
        image_path = Path(image_path)
        logger.info(f"  [L2] 开始测试 {image_path.name}")

        # 调用 API（stream=True 绕开网关 180s 硬超时）—— 与原版一致
        api_result = self.api_client.analyze_image(image_path, self.prompt, stream=True)

        result = {
            'level': 'level2',
            'api_success': api_result['success'],
            'api_error': api_result.get('error'),
            'elapsed_time': api_result.get('elapsed_time'),
            'raw_response': None,
            'reasoning': None,
            'parsed_data': None,
            'json_valid': False,
            'structure_valid': False,
            'validation_error': None,
            'overall_success': False
        }

        if not api_result['success']:
            logger.warning(f"  [L2] API调用失败: {api_result['error']}")
            return result

        response_text = self.api_client.extract_response_text(api_result)
        result['raw_response'] = response_text
        result['reasoning'] = (
            ((api_result.get('response') or {}).get('choices') or [{}])[0]
            .get('message', {}).get('reasoning_content')
        )

        if not response_text:
            result['validation_error'] = "无法提取响应文本"
            logger.warning(f"  [L2] 无法提取响应文本")
            return result

        parsed_data = self._extract_json_from_response(response_text)
        result['parsed_data'] = parsed_data

        if parsed_data is None:
            result['validation_error'] = "JSON解析失败"
            logger.warning(f"  [L2] JSON解析失败")
            return result

        result['json_valid'] = True

        is_valid, error_msg = self._validate_json_structure(parsed_data)
        result['structure_valid'] = is_valid
        result['validation_error'] = error_msg

        if not is_valid:
            logger.warning(f"  [L2] JSON结构验证失败: {error_msg}")
            return result

        # v2 软警告：违反行规则的 row 注入 _violations，不影响 overall_success
        if self.prompt_version == 'v2':
            total_violations = 0
            for item in parsed_data.get('interfaces', []) or []:
                violations = self._check_v2_row_warnings(item)
                if violations:
                    item['_violations'] = violations
                    total_violations += 1
            if total_violations:
                logger.warning(
                    f"  [L2] v2 软警告：{total_violations} 行违反规则（详见 _violations）")

        result['overall_success'] = True
        logger.info(f"  [L2] ✅ 测试成功")
        return result

    def save_results(self, results: List[Dict[str, Any]], output_file: Path = None) -> Path:
        """保存结果到 JSON 文件（与原 save_results 一致）。"""
        if output_file is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_file = settings.TEST_RESULTS_DIR / f"results_{timestamp}.json"
        output_file = Path(output_file)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        logger.info(f"结果已保存: {output_file}")
        return output_file
