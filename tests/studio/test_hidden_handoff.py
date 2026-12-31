from io import BytesIO
from zipfile import ZipFile

import pytest

from frametrace.intake86 import pair, scan
from frametrace.studio_ops.n017 import run


@pytest.mark.parametrize(
    "name,member,markup",
    [
        ("a.docx", "word/document.xml", "<root><vanish/><t>masked</t></root>"),
        ("b.docx", "word/styles.xml", "<root><webHidden/></root>"),
        ("c.pptx", "ppt/slides/slide3.xml", '<sld show="0"/>'),
        ("d.xlsx", "xl/workbook.xml", '<sheets><sheet state="veryHidden"/></sheets>'),
        ("e.xlsx", "xl/worksheets/sheet2.xml", '<sheet><row hidden="true"/></sheet>'),
    ],
)
def test_T039_stop_hidden_relink(tmp_path, fake_ctx, name, member, markup):
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr(member, markup)
        if member == "word/styles.xml":
            z.writestr("word/document.xml", "<root/>")
        if member == "xl/workbook.xml":
            z.writestr("xl/worksheets/sheet1.xml", "<sheet/>")
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / name).write_bytes(buf.getvalue())
    records = scan(folder, "A")
    assert records[0]["state"] == "隔离" and records[0]["meta"]["hidden_parts"] == [
        member
    ]
    assert not pair(records, records)["matches"][0]["target"]
    response = run(
        fake_ctx, {"source_name": name, "source": buf.getvalue(), "volume": "A"}
    )
    assert all(x["mode"] == "隔离" for x in response["data"]["records"])
    assert "masked" not in str(response)


def test_T039_explicit_off(tmp_path):
    with ZipFile(tmp_path / "clean.docx", "w") as z:
        z.writestr("word/document.xml", '<root><vanish val="0"/></root>')
    assert scan(tmp_path, "A")[0]["state"] == "已读取"
