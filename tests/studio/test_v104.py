import pytest
from frametrace.studio_ops.v104 import *


def test_v104(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, DecodedStreamObject

    w = PdfWriter()
    page = w.add_blank_page(200, 200)
    s = DecodedStreamObject()
    s.set_data(b"BT /F1 12 Tf 20 90 Td (FLOW) Tj ET")
    page[NameObject("/Contents")] = w._add_object(s)
    w.add_blank_page(200, 200)
    from pypdf.generic import DictionaryObject

    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {NameObject("/F1"): w._add_object(font)}
            )
        }
    )
    buf = io.BytesIO()
    w.write(buf)
    assert locate(buf.getvalue(), "FLOW")[1] == [2]
    with pytest.raises(ValueError):
        locate(buf.getvalue(), "MISSING")
