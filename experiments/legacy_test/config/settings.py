"""
配置管理模块
支持从环境变量加载配置，允许灵活覆盖默认值
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 加载环境变量（从config/.env文件）
config_dir = Path(__file__).parent
env_file = config_dir / ".env"
if env_file.exists():
    load_dotenv(env_file)

# 项目根目录
ROOT_DIR = Path(__file__).parent.parent
PDFS_DIR = ROOT_DIR.parent / "pdfs"

# ==================== API配置 ====================
QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")
QWEN_API_BASE = os.getenv("QWEN_API_BASE", "https://llm-api001.bshg.com.cn/llm-gde-aiteam")
QWEN_MODEL = os.getenv("QWEN_MODEL", "qwen3.6-plus")

# Claude（loop 主链路用，输入 PDF）
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-4-7")

# ==================== PDF处理配置 ====================
# 图像分辨率（DPI）- 影响识别成功率的关键参数
# 150: 低精度，文件小，处理快，可能丢失细节
# 300: 标准精度，平衡质量和性能（推荐）
# 600: 高精度，文件大，细节丰富，API传输慢
PDF_DPI = int(os.getenv("PDF_DPI", "300"))

# 图像格式
IMAGE_FORMAT = os.getenv("IMAGE_FORMAT", "PNG")

# 最大图像尺寸（用于resize大图）
MAX_IMAGE_SIZE = int(os.getenv("MAX_IMAGE_SIZE", "4096"))

# ==================== API调用配置 ====================
# 批处理大小
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "5"))

# 请求超时时间（秒）- 处理大图可能需要较长时间
TIMEOUT = int(os.getenv("TIMEOUT", "180"))

# 重试次数
RETRY_TIMES = int(os.getenv("RETRY_TIMES", "3"))

# 请求间隔（秒）- 避免触发API限流
REQUEST_INTERVAL = float(os.getenv("REQUEST_INTERVAL", "2.0"))

# ==================== 图像优化配置 ====================
# API传输时的图像优化参数
OPTIMIZE_IMAGE = os.getenv("OPTIMIZE_IMAGE", "true").lower() == "true"
OPTIMIZE_MAX_SIZE = int(os.getenv("OPTIMIZE_MAX_SIZE", "2048"))  # resize到此尺寸
OPTIMIZE_QUALITY = int(os.getenv("OPTIMIZE_QUALITY", "85"))  # JPEG压缩质量
MAX_PIXELS = int(os.getenv("MAX_PIXELS", "8388608"))  # 服务端 max_pixels，控制 vision token 上限

# ==================== 目录配置 ====================
PDF_PROCESSOR_DIR = ROOT_DIR / "pdf_processor"
OUTPUT_IMAGES_DIR = PDF_PROCESSOR_DIR / "output_images"
TEMP_DIR = PDF_PROCESSOR_DIR / "temp"
ARCHIVED_IMAGES_DIR = PDF_PROCESSOR_DIR / "archived"

L2_TESTER_DIR = ROOT_DIR / "l2_tester"
TEST_RESULTS_DIR = ROOT_DIR / "result"
LOGS_DIR = ROOT_DIR / "logs"

PROMPTS_DIR = ROOT_DIR / "prompts"
GROUND_TRUTH_DIR = ROOT_DIR / "ground_truth"
EVALUATOR_DIR = ROOT_DIR / "evaluator"

ANALYSIS_DIR = ROOT_DIR / "analysis"
CHARTS_DIR = ANALYSIS_DIR / "charts"
REPORTS_DIR = ANALYSIS_DIR / "reports"
DATA_DIR = ANALYSIS_DIR / "data"

# 确保所有目录存在
for dir_path in [OUTPUT_IMAGES_DIR, TEMP_DIR, TEST_RESULTS_DIR,
                 LOGS_DIR, CHARTS_DIR, REPORTS_DIR, DATA_DIR]:
    dir_path.mkdir(parents=True, exist_ok=True)


# ==================== 配置验证 ====================
def validate_config():
    """验证配置有效性"""
    errors = []

    if not QWEN_API_KEY:
        errors.append("QWEN_API_KEY未配置，请在config/.env文件中设置")

    if PDF_DPI not in [150, 200, 300, 400, 600]:
        errors.append(f"PDF_DPI值({PDF_DPI})不推荐，建议使用150/300/600")

    if TIMEOUT < 60:
        errors.append(f"TIMEOUT({TIMEOUT}s)可能太短，大图处理可能超时")

    if errors:
        print("⚠️  配置警告：")
        for error in errors:
            print(f"  - {error}")

    return len(errors) == 0


def print_config():
    """打印当前配置"""
    print("=" * 80)
    print("当前配置")
    print("=" * 80)
    print(f"API配置:")
    print(f"  API Base: {QWEN_API_BASE}")
    print(f"  Model: {QWEN_MODEL}")
    print(f"  API Key: {'已配置' if QWEN_API_KEY else '未配置'}")
    print(f"\nPDF处理:")
    print(f"  DPI: {PDF_DPI}")
    print(f"  格式: {IMAGE_FORMAT}")
    print(f"  最大尺寸: {MAX_IMAGE_SIZE}px")
    print(f"\nAPI调用:")
    print(f"  超时: {TIMEOUT}s")
    print(f"  重试: {RETRY_TIMES}次")
    print(f"  请求间隔: {REQUEST_INTERVAL}s")
    print(f"\n图像优化:")
    print(f"  启用优化: {OPTIMIZE_IMAGE}")
    print(f"  优化尺寸: {OPTIMIZE_MAX_SIZE}px")
    print(f"  压缩质量: {OPTIMIZE_QUALITY}")
    print("=" * 80)


if __name__ == "__main__":
    print_config()
    validate_config()
