import io
import re
import zipfile
from pathlib import Path
from PIL import Image

MAX_FILE=25*1024*1024
ALLOWED={".xlsx",".docx",".pdf",".txt",".jpg",".jpeg",".png",".webp",".bmp",".tif",".tiff"}

def validate_upload(filename,payload):
    ext=Path(filename).suffix.lower()
    if not payload or len(payload)>MAX_FILE or ext not in ALLOWED:
        raise ValueError("文件类型或大小不符合上传范围")
    if ext in {".xlsx",".docx"}:
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                entries=archive.infolist()
                if len(entries)>2000 or sum(i.file_size for i in entries)>120*1024*1024:
                    raise ValueError("Office 文件解压体积过大")
                for entry in entries:
                    name=entry.filename.replace("\\","/")
                    if name.startswith("/") or ".." in name.split("/") or entry.flag_bits&1 or entry.file_size>50*1024*1024:
                        raise ValueError("Office 文件含异常或加密内容")
                    if entry.file_size>5*1024*1024 and entry.file_size/max(1,entry.compress_size)>200:
                        raise ValueError("Office 文件压缩比例异常")
                    if re.search(r"vbaProject\.bin|\.exe$|\.dll$|\.js$|\.vbs$",name,re.I):
                        raise ValueError("不支持包含宏或可执行内容的 Office 文件")
                    if name.lower().endswith((".xml",".rels")):
                        prefix=archive.read(entry).replace(b"\x00",b"").upper()
                        if b"<!DOCTYPE" in prefix or b"<!ENTITY" in prefix:
                            raise ValueError("Office 文件包含不允许的 XML 实体")
                names=archive.namelist()
                expected="xl/workbook.xml" if ext==".xlsx" else "word/document.xml"
                if "[Content_Types].xml" not in names or expected not in names:
                    raise ValueError("Office 文件实际格式与扩展名不符")
        except zipfile.BadZipFile as exc:
            raise ValueError("无效的 Office 文件") from exc
    elif ext==".pdf":
        if not payload[:1024].lstrip().startswith(b"%PDF-"):
            raise ValueError("无效的 PDF 文件")
        from pypdf import PdfReader
        try:
            reader=PdfReader(io.BytesIO(payload),strict=False)
            if reader.is_encrypted or len(reader.pages)>50:
                raise ValueError("不支持加密 PDF 或超过 50 页的文档")
            for page in reader.pages:
                if float(page.mediabox.width)*float(page.mediabox.height)>15_000_000:
                    raise ValueError("PDF 页面尺寸过大")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("PDF 文件无法解析") from exc
    elif ext==".txt":
        try:payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:raise ValueError("文本文件须为 UTF-8 编码") from exc
    else:
        formats={".jpg":"JPEG",".jpeg":"JPEG",".png":"PNG",".webp":"WEBP",".bmp":"BMP",".tif":"TIFF",".tiff":"TIFF"}
        try:
            with Image.open(io.BytesIO(payload)) as image:
                if image.format!=formats[ext] or image.width*image.height>30_000_000 or getattr(image,"n_frames",1)>20:
                    raise ValueError("图片类型、像素或页数超出限制")
                image.verify()
        except (OSError,Image.DecompressionBombError) as exc:
            raise ValueError("无法解析图片或图片尺寸过大") from exc
    return ext
