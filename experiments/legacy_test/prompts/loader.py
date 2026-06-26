"""提示词加载器：按版本目录加载 prompt.md 与 meta.yaml。"""
from pathlib import Path
import yaml

PROMPTS_DIR = Path(__file__).parent


def load_prompt(version: str) -> str:
    """读取 prompts/<version>/prompt.md 内容并返回纯文本。"""
    p = PROMPTS_DIR / version / "prompt.md"
    if not p.exists():
        raise FileNotFoundError(f"prompt 版本不存在: {p}")
    return p.read_text(encoding="utf-8")


def load_meta(version: str) -> dict:
    """读取 prompts/<version>/meta.yaml 并返回 dict。"""
    p = PROMPTS_DIR / version / "meta.yaml"
    if not p.exists():
        raise FileNotFoundError(f"meta 文件不存在: {p}")
    with p.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def list_versions() -> list[str]:
    """返回所有版本目录名，按字典序排序。"""
    return sorted(
        d.name for d in PROMPTS_DIR.iterdir()
        if d.is_dir() and (d / "prompt.md").exists()
    )
