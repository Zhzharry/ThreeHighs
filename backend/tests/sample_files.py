"""Small synthetic, valid input files. No personal data or network needed."""
from io import BytesIO

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def sample_png():
    buf = BytesIO()
    Image.new("RGB", (48, 48), "#118574").save(buf, "PNG")
    buf.seek(0)
    return buf


def sample_pdf():
    buf = BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(595, 842)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 14 Tf 60 760 Td (FBG 6.7 mmol/L 3.9-6.1) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(buf)
    buf.seek(0)
    return buf
