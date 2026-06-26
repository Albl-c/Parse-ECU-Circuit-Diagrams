class L0EmptyError(Exception):
    """L0 probe 阶段未抽到任何 connector pin，整张 PDF 无法处理."""


class RenderError(Exception):
    """PDF 渲染失败（PyMuPDF 抛错或 PNG 路径不可读）."""
