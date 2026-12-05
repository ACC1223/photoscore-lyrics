from pathlib import Path

from PIL import Image


def read_pdf_page(path: Path, number: int) -> tuple[Image.Image, int]:
    try:
        import pypdfium2
    except ImportError as error:
        raise ValueError("打开 PDF 需要安装桌面依赖 pypdfium2。") from error

    try:
        with pypdfium2.PdfDocument(path) as document:
            pages = len(document)
            if not 1 <= number <= pages:
                raise ValueError(f"PDF 页码须在 1 到 {pages} 之间。")
            page = document[number - 1]
            try:
                bitmap = page.render(scale=300 / 72, grayscale=True)
                try:
                    # Pillow may share the PDFium bitmap's buffer.
                    image = bitmap.to_pil().copy()
                finally:
                    bitmap.close()
            finally:
                page.close()
            return image, pages
    except (OSError, pypdfium2.PdfiumError) as error:
        raise ValueError(f"无法渲染 PDF 页面：{error}") from error
