"""
PDF转图像模块
使用PyMuPDF将PDF文件转换为高质量图像
"""
import fitz  # PyMuPDF
from PIL import Image
from pathlib import Path
from typing import List, Tuple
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


class PDFConverter:
    """PDF到图像转换器"""

    def __init__(self, dpi: int = None, image_format: str = None):
        """
        初始化转换器

        Args:
            dpi: 图像分辨率(150/300/600)，默认从配置读取
            image_format: 输出格式，默认PNG
        """
        self.dpi = dpi if dpi is not None else settings.PDF_DPI
        self.image_format = image_format or settings.IMAGE_FORMAT
        self.output_dir = settings.OUTPUT_IMAGES_DIR

        logger.info(f"PDF转换器初始化: DPI={self.dpi}, 格式={self.image_format}")

        # 确保输出目录存在
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def convert_pdf_to_images(
        self,
        pdf_path: str | Path,
        output_dir: Path = None
    ) -> List[Path]:
        """
        转换单个PDF为图像

        Args:
            pdf_path: PDF文件路径
            output_dir: 输出目录，默认使用配置的目录

        Returns:
            生成的图像文件路径列表
        """
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF文件不存在: {pdf_path}")

        output_dir = output_dir or self.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"开始转换PDF: {pdf_path.name}")
        logger.info(f"  DPI: {self.dpi}")
        logger.info(f"  输出目录: {output_dir}")

        image_paths = []

        try:
            # 打开PDF文件
            pdf_document = fitz.open(pdf_path)
            total_pages = len(pdf_document)
            logger.info(f"  总页数: {total_pages}")

            # 计算缩放因子 (DPI基准是72)
            zoom = self.dpi / 72
            mat = fitz.Matrix(zoom, zoom)

            # 转换每一页
            for page_num in range(total_pages):
                page = pdf_document[page_num]

                # 渲染页面为像素图
                pix = page.get_pixmap(matrix=mat, alpha=False)

                # 生成输出文件名
                pdf_stem = pdf_path.stem
                image_name = f"{pdf_stem}_page_{page_num + 1}_dpi{self.dpi}.{self.image_format.lower()}"
                image_path = output_dir / image_name

                # 保存图像
                if self.image_format.upper() == 'PNG':
                    pix.save(image_path)
                else:
                    # 对于其他格式，先转换为PIL Image
                    img_data = pix.tobytes("png")
                    from io import BytesIO
                    img = Image.open(BytesIO(img_data))
                    img.save(image_path, format=self.image_format)

                image_paths.append(image_path)

                # 记录图像信息
                img_size_mb = image_path.stat().st_size / (1024 * 1024)
                logger.info(f"  ✓ 第{page_num + 1}页: {pix.width}x{pix.height}px, {img_size_mb:.2f}MB")

            pdf_document.close()
            logger.info(f"✅ PDF转换完成: 生成{len(image_paths)}张图像")

        except Exception as e:
            logger.error(f"❌ PDF转换失败: {e}")
            raise

        return image_paths

    def convert_samples(
        self,
        sample_paths: List[str | Path],
        dpi: int = None
    ) -> List[Path]:
        """
        批量转换测试样本

        Args:
            sample_paths: 样本PDF路径列表
            dpi: 可选的DPI覆盖值

        Returns:
            所有生成的图像路径列表
        """
        # 临时覆盖DPI
        original_dpi = self.dpi
        if dpi is not None:
            self.dpi = dpi
            logger.info(f"临时覆盖DPI: {original_dpi} -> {dpi}")

        all_image_paths = []
        successful = 0
        failed = 0

        logger.info(f"开始批量转换: {len(sample_paths)}个PDF")
        logger.info("=" * 80)

        for idx, pdf_path in enumerate(sample_paths, 1):
            logger.info(f"\n[{idx}/{len(sample_paths)}] 处理: {Path(pdf_path).name}")
            try:
                image_paths = self.convert_pdf_to_images(pdf_path)
                all_image_paths.extend(image_paths)
                successful += 1
            except Exception as e:
                logger.error(f"  失败: {e}")
                failed += 1

        logger.info("\n" + "=" * 80)
        logger.info(f"批量转换完成:")
        logger.info(f"  成功: {successful}/{len(sample_paths)}")
        logger.info(f"  失败: {failed}/{len(sample_paths)}")
        logger.info(f"  生成图像: {len(all_image_paths)}张")

        # 恢复原DPI
        if dpi is not None:
            self.dpi = original_dpi

        return all_image_paths

    def get_pdf_info(self, pdf_path: str | Path) -> dict:
        """
        获取PDF文件信息

        Args:
            pdf_path: PDF文件路径

        Returns:
            PDF信息字典
        """
        pdf_path = Path(pdf_path)

        try:
            pdf_document = fitz.open(pdf_path)
            info = {
                'filename': pdf_path.name,
                'path': str(pdf_path),
                'pages': len(pdf_document),
                'size_mb': pdf_path.stat().st_size / (1024 * 1024),
                'metadata': pdf_document.metadata
            }

            # 获取第一页尺寸
            if len(pdf_document) > 0:
                page = pdf_document[0]
                rect = page.rect
                info['page_size'] = {
                    'width': rect.width,
                    'height': rect.height,
                    'unit': 'points'
                }

            pdf_document.close()
            return info
        except Exception as e:
            logger.error(f"获取PDF信息失败: {e}")
            return None


def load_sample_paths(sample_file: str | Path = None) -> List[Path]:
    """
    从test_samples.txt加载样本路径

    Args:
        sample_file: 样本文件路径，默认从配置读取

    Returns:
        样本PDF路径列表
    """
    if sample_file is None:
        sample_file = settings.ROOT_DIR / "test_samples.txt"

    sample_file = Path(sample_file)

    if not sample_file.exists():
        raise FileNotFoundError(f"样本文件不存在: {sample_file}")

    sample_paths = []

    with open(sample_file, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            # 跳过注释和空行
            if not line or line.startswith('#'):
                continue

            pdf_path = Path(line)
            if pdf_path.exists():
                sample_paths.append(pdf_path)
            else:
                logger.warning(f"样本文件不存在，跳过: {pdf_path}")

    logger.info(f"从 {sample_file.name} 加载了 {len(sample_paths)} 个样本")
    return sample_paths


if __name__ == "__main__":
    # 测试代码
    print("PDF转换器测试")
    print("=" * 80)

    # 加载样本路径
    try:
        samples = load_sample_paths()
        print(f"\n找到 {len(samples)} 个测试样本:")
        for i, path in enumerate(samples, 1):
            print(f"  {i}. {path.name}")

        # 创建转换器
        converter = PDFConverter(dpi=300)

        # 转换第一个样本作为测试
        if samples:
            print(f"\n测试转换第一个样本...")
            image_paths = converter.convert_pdf_to_images(samples[0])
            print(f"\n生成的图像:")
            for img_path in image_paths:
                print(f"  - {img_path}")

    except Exception as e:
        logger.error(f"测试失败: {e}")
        import traceback
        traceback.print_exc()
