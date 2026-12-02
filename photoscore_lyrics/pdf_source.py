from pathlib import Path

from PIL import Image


def read_pdf_page(path: Path, number: int) -> tuple[Image.Image, int]:
    try:
        import pymupdf
    except ImportError as error:
        raise ValueError("打开 PDF 需要安装 PyMuPDF。") from error

    try:
        with pymupdf.open(path) as document:
            if not document.is_pdf:
                raise ValueError("文件格式不是 PDF。")
            if document.needs_pass:
                raise ValueError("请先在 PDF 阅读器中解锁文件。")
            if not 1 <= number <= document.page_count:
                raise ValueError(f"PDF 页码须在 1 到 {document.page_count} 之间。")
            pixels = document[number - 1].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
            image = Image.frombytes("L", (pixels.width, pixels.height), pixels.samples)
            return image, document.page_count
    except RuntimeError as error:
        raise ValueError(f"无法渲染 PDF 页面：{error}") from error
