from io import BytesIO
from zipfile import ZipFile

import pytest

from app.excel_leads import parse_excel, parse_upload, sample_excel


@pytest.mark.parametrize("delimiter,encoding", [(",", "utf-8-sig"), (";", "utf-8"), ("\t", "utf-16")])
def test_csv_exports_support_common_delimiters_and_encodings(delimiter, encoding):
    import csv
    from io import StringIO
    output = StringIO()
    writer = csv.writer(output, delimiter=delimiter)
    writer.writerows([["Name", "Mobile Number", "Notes"],
                     ["Riya", "+91 98105 12345", "Hello, world\nCall tomorrow"],
                     ["Duplicate", "9810512345", ""], ["Bad", "123", ""]])
    leads, rejected = parse_upload(output.getvalue().encode(encoding), "leads.CSV")
    assert len(leads) == 1
    assert leads[0]["phone"] == "+919810512345"
    assert leads[0]["note"] == "Hello, world\nCall tomorrow"
    assert len(rejected) == 2


def test_csv_limits_and_invalid_formats():
    with pytest.raises(ValueError, match="Maximum"):
        parse_upload(b"name,phone\nA,9810512345\nB,9876543210", "leads.csv", max_rows=1)
    with pytest.raises(ValueError, match="columns zaroori hain"):
        parse_upload(b"person,address\nA,Delhi", "leads.csv")
    with pytest.raises(ValueError, match="UTF-8"):
        parse_upload(b"\xffbad", "leads.csv")
    with pytest.raises(ValueError, match="xlsx or .csv"):
        parse_upload(b"data", "leads.numbers")
from app.main import _transcript_text


def workbook(rows):
    cells = []
    for row_number, row in enumerate(rows, 1):
        content = []
        for column, value in enumerate(row, 1):
            letters, n = "", column
            while n:
                n, rem = divmod(n - 1, 26)
                letters = chr(65 + rem) + letters
            content.append(f'<c r="{letters}{row_number}" t="inlineStr"><is><t>{value}</t></is></c>')
        cells.append(f'<row r="{row_number}">{"".join(content)}</row>')
    out = BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Leads" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{"".join(cells)}</sheetData></worksheet>')
    return out.getvalue()


def test_excel_parser_accepts_aliases_and_rejects_bad_or_duplicate_numbers():
    leads, rejected = parse_excel(workbook([
        ["Naam", "Mobile Number", "Course"],
        ["Riya", "9810512345", "MBA"],
        ["Bad", "123", "MBA"],
        ["Again", "+91 98105 12345", "MBA"],
    ]))
    assert leads == [{"name": "Riya", "phone": "+919810512345", "course": "MBA", "call": "YES"}]
    assert [x["reason"] for x in rejected] == ["Invalid Indian phone number", "Duplicate phone number"]


def test_excel_parser_requires_name_and_phone_headers():
    with pytest.raises(ValueError, match="columns zaroori hain"):
        parse_excel(workbook([["Person", "Address"], ["Riya", "Delhi"]]))


def test_transcript_normalizes_provider_turns():
    payload = {"interaction_transcript": [{"role": "agent", "en_text": "Hello"},
                                           {"role": "user", "text": "Hi"}]}
    assert _transcript_text(payload) == "agent: Hello\nuser: Hi"


def test_downloadable_sample_is_valid_and_uses_sarvam_lead_name_header():
    leads, rejected = parse_excel(sample_excel())
    assert rejected == []
    assert leads[0]["name"] == "Riya Sharma"
    assert leads[0]["phone"] == "+919810512345"


def test_numeric_phone_cells_in_scientific_notation_and_blank_rows_are_read():
    from io import BytesIO
    from zipfile import ZipFile
    from app.excel_leads import parse_excel, sample_excel
    src = ZipFile(BytesIO(sample_excel()))
    rows = ('<row r="1"><c r="A1" t="inlineStr"><is><t>lead_name</t></is></c><c r="B1" t="inlineStr"><is><t>phone</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>Himanshi</t></is></c><c r="B2" s="3"><v>8.796703296E9</v></c></row>'
            '<row r="3"><c r="A3" t="inlineStr"><is><t>Radhika</t></is></c><c r="B3"><v>9355179996.0</v></c></row>'
            + "".join(f'<row r="{i}"><c r="A{i}" s="2"/></row>' for i in range(4, 40)))
    sheet = ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{rows}</sheetData></worksheet>')
    out = BytesIO()
    with ZipFile(out, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, sheet if item.filename == "xl/worksheets/sheet1.xml" else src.read(item))
    leads, rejected = parse_excel(out.getvalue(), max_rows=5)
    assert [l["phone"] for l in leads] == ["+918796703296", "+919355179996"] and rejected == []
