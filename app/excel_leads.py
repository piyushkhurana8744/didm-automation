"""Small, durable Excel inbox for the legacy lead dialler."""
import re
import uuid
import csv
from io import BytesIO, StringIO
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from sqlalchemy import delete, select

from .db import Batch, CallAttempt, ImportedLead, Setting, SessionLocal, get_flag, utcnow
from .leads import COL, to_e164

HEADER_ALIASES = {
    "lead_name": "name", "lead name": "name", "name": "name", "naam": "name", "student name": "name",
    "student_name": "name", "student": "name", "full name": "name", "customer name": "name", "candidate name": "name",
    "phone": "phone", "mobile": "phone", "phone number": "phone", "mobile number": "phone", "number": "phone",
    "mobile no": "phone", "mobile no.": "phone", "phone no": "phone", "phone no.": "phone", "contact": "phone",
    "contact number": "phone", "contact no": "phone", "whatsapp": "phone", "whatsapp number": "phone", "mobileno": "phone",
    "course": "course", "course interest": "course", "course name": "course", "course_name": "course", "program": "course",
    "source": "source", "city": "city", "email": "email", "email id": "email", "emailid": "email",
    "note": "note", "notes": "note", "detail_note": "note", "detail note": "note", "details": "note", "detail": "note",
    "lead_note": "note", "remarks": "note", "remark": "note", "instructions": "note", "message": "note",
}
_VAR_SLUG = re.compile(r"[^a-z0-9]+")


def variable_name(header: str) -> str:
    """Excel header -> Sarvam variable name: 'Allocation Date' -> 'allocation_date'."""
    name = _VAR_SLUG.sub("_", str(header or "").strip().lower()).strip("_")
    return name if name and not name[0].isdigit() else ""

SAMPLE_ROWS = [
    ["lead_name", "phone", "course", "source", "city", "note"],
    ["Riya Sharma", "9810512345", "Digital Marketing", "Website", "Delhi", "Interested in weekend batch"],
    ["Aman Verma", "+91 98765 43210", "MBA", "Facebook", "Noida", "Call after 4 PM"],
]


def parse_excel(content: bytes, max_rows: int = 5000) -> tuple[list[dict], list[dict]]:
    """Return valid lead dictionaries and rejected-row explanations."""
    try:
        raw_rows = _xlsx_rows(content, max_rows + 1)
    except (BadZipFile, KeyError, ET.ParseError, ValueError) as exc:
        raise ValueError("File valid .xlsx workbook nahi hai.") from exc
    return _validate_rows(raw_rows, max_rows)


def parse_upload(content: bytes, filename: str, max_rows: int = 5000):
    if filename.lower().endswith(".xlsx"):
        return parse_excel(content, max_rows)
    if not filename.lower().endswith(".csv"):
        raise ValueError("Upload an .xlsx or .csv file.")
    try:
        text = content.decode("utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
        if "\x00" in text:
            raise ValueError("CSV contains binary data")
        if text.lower().startswith("sep=") and text[4:5] in (",", ";", "\t"):
            delimiter, text = text[4], text.split("\n", 1)[1]
        else:
            try:
                delimiter = csv.Sniffer().sniff(next((line for line in text.splitlines() if line.strip()), ""), delimiters=",;\t").delimiter
            except csv.Error:
                delimiter = ","
        rows = []
        for row in csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True):
            if not any(value.strip() for value in row):
                continue
            rows.append(row)
            if len(rows) > max_rows + 1:
                raise ValueError(f"Maximum {max_rows} leads allowed per upload.")
    except (UnicodeError, csv.Error, IndexError) as exc:
        raise ValueError("CSV could not be read. Export as CSV UTF-8 and try again.") from exc
    return _validate_rows(rows, max_rows)


def _validate_rows(raw_rows, max_rows):
    if not raw_rows:
        raise ValueError("File khaali hai.")
    header, rows = raw_rows[0], raw_rows[1:]
    mapped, extras = {}, {}
    for i, value in enumerate(header):
        key = HEADER_ALIASES.get(str(value or "").strip().lower())
        if key and key not in mapped:
            mapped[key] = i
        elif not key:
            # Any other column (allocation_date, batch_time, ...) is sent to the agent under its own name.
            var = variable_name(value)
            if var and var not in extras and var not in ("lead_name", "course_name", "detail_note"):
                extras[var] = i
    if "name" not in mapped or "phone" not in mapped:
        raise ValueError("Header row mein naam (lead_name / name / student name) aur phone "
                         "(phone / mobile / contact) columns zaroori hain.")
    accepted, rejected, seen = [], [], set()
    filled = 0
    for excel_row, values in enumerate(rows, start=2):
        data = {key: str(values[pos] or "").strip() if pos < len(values) else "" for key, pos in mapped.items()}
        extra = {var: str(values[pos] or "").strip() for var, pos in extras.items()
                 if pos < len(values) and str(values[pos] or "").strip()}
        if not any(data.values()) and not extra:
            continue
        filled += 1
        if filled > max_rows:
            raise ValueError(f"Ek upload mein maximum {max_rows} leads allowed hain.")
        if extra:
            data["vars"] = extra
        phone = to_e164(data.get("phone", ""))
        if not phone:
            rejected.append({"row": excel_row, "reason": "Invalid Indian phone number"})
            continue
        if phone in seen:
            rejected.append({"row": excel_row, "reason": "Duplicate phone number"})
            continue
        seen.add(phone)
        data["phone"], data["call"] = phone, "YES"
        accepted.append(data)
    if not accepted:
        if rejected:
            first = rejected[0]
            raise ValueError(f"Koi valid lead nahi mili. {len(rejected)} row reject hui, "
                             f"jaise row {first['row']}: {first['reason']}.")
        raise ValueError("Koi valid lead nahi mili.")
    return accepted, rejected


def detected_columns(leads: list[dict]) -> dict:
    """What the upload will send to the agent, for the confirmation shown after upload."""
    extra = sorted({k for lead in leads for k in (lead.get("vars") or {})})
    return {"name": True, "phone": True, "course": any(l.get("course") for l in leads),
            "note": any(l.get("note") for l in leads), "extra": extra}


def _xlsx_rows(content: bytes, limit: int) -> list[list[str]]:
    """Read the first XLSX worksheet with the standard library (values only)."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(BytesIO(content)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 32 * 1024 * 1024:
            raise ValueError("Workbook expands beyond the processing limit")
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(node.text or "" for node in item.iter(ns + "t"))
                      for item in root.iter(ns + "si")]
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rel_id = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        first = workbook.find(".//" + ns + "sheet")
        if first is None:
            return []
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        target = next(r.attrib["Target"] for r in relationships
                      if r.attrib.get("Id") == first.attrib.get(rel_id))
        path = target.lstrip("/") if target.startswith("/xl/") else "xl/" + target.lstrip("/")
        sheet = ET.fromstring(archive.read(path))
        result, filled = [], 0
        for row in sheet.iter(ns + "row"):
            values = {}
            for cell in row.iter(ns + "c"):
                ref = cell.attrib.get("r", "A1")
                letters = "".join(ch for ch in ref if ch.isalpha())
                index = 0
                for ch in letters.upper():
                    index = index * 26 + ord(ch) - 64
                value_node = cell.find(ns + "v")
                inline = cell.find(ns + "is")
                value = value_node.text if value_node is not None and value_node.text else ""
                if cell.attrib.get("t") == "s" and value:
                    value = shared[int(value)]
                elif cell.attrib.get("t") == "inlineStr" and inline is not None:
                    value = "".join(n.text or "" for n in inline.iter(ns + "t"))
                elif cell.attrib.get("t", "n") == "n" and value:
                    value = _plain_number(value)
                values[index - 1] = value
            width = max(values, default=-1) + 1
            result.append([values.get(i, "") for i in range(width)])
            # Formatted-but-empty rows (Google Sheets exports ~1000) don't count towards the limit.
            if any(str(v).strip() for v in values.values()):
                filled += 1
            if filled > limit:
                raise ValueError("row limit")
        return result


def _plain_number(value: str) -> str:
    """Numeric cells come as '8.796703296E9' or '9810512345.0'; phones need '8796703296'."""
    try:
        number = float(value)
    except ValueError:
        return value
    if number.is_integer() and abs(number) < 1e16:
        return str(int(number))
    return value


_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
_STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
           '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>'
           '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
           '<fill><patternFill patternType="solid"><fgColor rgb="FFDC2626"/><bgColor indexed="64"/></patternFill></fill></fills>'
           '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
           '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
           '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
           '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
           '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
           '<alignment wrapText="1" vertical="top"/></xf></cellXfs>'
           '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _column(n: int) -> str:
    letters = ""
    while n:
        n, remainder = divmod(n - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _sheet_xml(rows: list[list], widths: list[int] | None = None, wrap: set[int] = frozenset()) -> str:
    out = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row, 1):
            ref, style = f"{_column(c)}{r}", ' s="1"' if r == 1 else (' s="2"' if c in wrap else "")
            if value is None or value == "":
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{ref}"{style}><v>{value}</v></c>')
            else:
                # Text, phones included, stays text so Excel never turns it into 9.81E+09.
                text = _XML_BAD.sub("", str(value))[:32000]
                cells.append(f'<c r="{ref}"{style} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    cols = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths or [], 1))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            + (f"<cols>{cols}</cols>" if cols else "") + f'<sheetData>{"".join(out)}</sheetData></worksheet>')


def build_workbook(sheets: list[dict]) -> bytes:
    """sheets: [{"name", "rows", "widths"?, "wrap"?}] -> .xlsx bytes. First row of each sheet is the header."""
    output = BytesIO()
    n = len(sheets)
    with ZipFile(output, "w") as archive:
        overrides = "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, n + 1))
        archive.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' + overrides + '</Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        names = "".join(f'<sheet name="{escape(s["name"][:31])}" sheetId="{i}" r:id="rId{i}"/>' for i, s in enumerate(sheets, 1))
        archive.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + names + '</sheets></workbook>')
        rels = "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, n + 1))
        rels += f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        archive.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + rels + '</Relationships>')
        archive.writestr("xl/styles.xml", _STYLES)
        for i, s in enumerate(sheets, 1):
            archive.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(s["rows"], s.get("widths"), set(s.get("wrap", ()))))
    return output.getvalue()


def sample_excel() -> bytes:
    """Create a dependency-free Excel template users can fill and upload."""
    return build_workbook([{"name": "Leads", "rows": SAMPLE_ROWS, "widths": [22, 16, 22, 14, 14, 40]}])


class DatabaseLeadSheet:
    """Sheet-compatible adapter; an active Excel upload wins over Google Sheets."""
    def __init__(self, fallback=None):
        self.fallback = fallback

    def _upload_id(self, session):
        return get_flag(session, "active_excel_upload", "")

    def has_active_import(self) -> bool:
        with SessionLocal() as session:
            return bool(self._upload_id(session))

    def read_rows(self):
        with SessionLocal() as session:
            upload_id = self._upload_id(session)
            if upload_id:
                rows = session.scalars(select(ImportedLead).where(ImportedLead.upload_id == upload_id)
                                       .order_by(ImportedLead.sheet_row)).all()
                data = _effective_rows(session, rows)
                return [(r.sheet_row, [data[r.id].get(k, "") for k in COL]) for r in rows]
        return self.fallback.read_rows() if self.fallback else []

    def extra_variables(self, row) -> dict:
        """Extra Excel columns of one imported row, sent to Sarvam as agent variables."""
        with SessionLocal() as session:
            upload_id = self._upload_id(session)
            if not upload_id:
                return {}
            lead = session.scalars(select(ImportedLead).where(
                ImportedLead.upload_id == upload_id, ImportedLead.sheet_row == row)).first()
            return dict((lead.data or {}).get("vars") or {}) if lead else {}

    def update_row(self, row, updates):
        with SessionLocal() as session:
            upload_id = self._upload_id(session)
            if upload_id:
                lead = session.scalars(select(ImportedLead).where(
                    ImportedLead.upload_id == upload_id, ImportedLead.sheet_row == row)).first()
                if not lead:
                    raise LookupError(f"Imported row {row} not found")
                lead.data = {**lead.data, **{k: str(v) for k, v in updates.items()}}
                session.commit()
                return
        if not self.fallback:
            raise RuntimeError("No active Excel upload or Google Sheet")
        self.fallback.update_row(row, updates)


def _flag(session, key, value):
    row = session.get(Setting, key)
    if row:
        row.value = value
    else:
        session.add(Setting(key=key, value=value))


def _effective_rows(session, rows):
    """Old simulations must not consume a lead's real call or retry allowance."""
    ids = [r.data.get("attempt_id") for r in rows if r.data.get("attempt_id")]
    simulated = set(session.scalars(select(CallAttempt.attempt_id).where(
        CallAttempt.attempt_id.in_(ids), CallAttempt.dry_run.is_(True)))) if ids else set()
    return {r.id: ({**r.data, "status": "", "called_at": "", "attempts": "0", "outcome": ""}
                   if r.data.get("attempt_id") in simulated else r.data) for r in rows}


def queue_details(session, automation=None):
    from datetime import timedelta
    from .leads import Lead, blocked_numbers, is_eligible, parse_called_at

    upload_id = get_flag(session, "active_excel_upload", "")
    if not upload_id:
        return None
    rows = session.scalars(select(ImportedLead).where(ImportedLead.upload_id == upload_id)
                           .order_by(ImportedLead.sheet_row)).all()
    # Match the upload and row, even while the provider POST has not returned an
    # attempt_id yet. A filename or phone alone must never attach an older call.
    batch_ids = [int(key.removeprefix("batch_upload_")) for key in session.scalars(
        select(Setting.key).where(Setting.key.like("batch_upload_%"), Setting.value == upload_id))
        if key.removeprefix("batch_upload_").isdigit()]
    calls = {}
    if batch_ids:
        for call in session.scalars(select(CallAttempt).where(CallAttempt.batch_id.in_(batch_ids))
                                   .order_by(CallAttempt.id)):
            calls[(call.sheet_row, to_e164(call.phone))] = call
    data = _effective_rows(session, rows)
    leads = [Lead.from_row(r.sheet_row, [data[r.id].get(k, "") for k in COL]) for r in rows]
    blocked = blocked_numbers(leads)
    entries = []
    counts = {key: 0 for key in ("waiting", "calling", "completed", "failed", "test", "unavailable", "uncertain")}
    for row, lead in zip(rows, leads):
        call = calls.get((row.sheet_row, to_e164(lead.phone)))
        eligible = (is_eligible(lead, automation.now_local(), blocked, automation.s.max_attempts,
                               timedelta(minutes=automation.s.retry_gap_minutes)) if automation else not lead.status)
        state, label = "unavailable", "Status unavailable for this upload"
        detail = (call.error or call.summary or "") if call else ""
        if call:
            if call.dry_run:
                state, label = "test", "Test only · no real call placed"
            elif call.state == "calling":
                eligible = False
                state, label = "calling", ("Request accepted · waiting for provider result" if call.attempt_id
                                            else "Sending call request · ringing not confirmed")
            elif call.state == "uncertain":
                eligible = False
                state, label = "uncertain", "Quarantined · provider reconciliation required"
            elif call.state == "done":
                state, label = "completed", {"connected": "Connected · call ended", "no_answer": "Provider reported no answer", "busy": "Provider reported busy · not connected"}.get(call.status, "Call ended · " + (call.status or "unknown result"))
                if call.status == "busy":
                    detail = detail or "Sarvam returned busy for this attempt. This does not confirm that your phone rang; no detailed reason was received."
            elif call.state in ("start_failed", "stuck"):
                state, label = "failed", "Could not start" if call.state == "start_failed" else "Result not received"
            else:
                state, label = "failed", "Stopped"
        elif not lead.status:
            state, label = "waiting", "Waiting · not called yet"
        if eligible:
            label = "Ready to call" if not call else label + " · retry ready"
        elif call and call.state in ("done", "start_failed", "stuck") and automation:
            if lead.attempts >= automation.s.max_attempts:
                detail = (detail + " Maximum attempts reached for this upload.").strip()
            elif lead.status.startswith("Done:") and lead.status != "Done: connected":
                last = parse_called_at(lead.called_at)
                retry_at = last + timedelta(minutes=automation.s.retry_gap_minutes) if last else None
                if retry_at and retry_at > automation.now_local():
                    detail = (detail + f" Retry available at {retry_at:%d %b %H:%M} ({automation.s.timezone}).").strip()
        counts[state] += 1
        entries.append({"row": row.sheet_row, "name": lead.name, "phone": lead.phone,
                        "course": lead.course, "note": lead.note, "vars": (row.data or {}).get("vars") or {},
                        "state": state, "status": label, "eligible": bool(eligible),
                        "detail": detail, "call_id": call.id if call else None,
                        "transcript": bool(call and call.raw_result and (call.raw_result.get("transcript") or call.raw_result.get("interaction_transcript")))})
    ready = [entry for entry in entries if entry["eligible"]]
    return {"id": upload_id, "filename": get_flag(session, "excel_filename", "Earlier Excel · filename not recorded"),
            "uploaded_at": get_flag(session, "excel_uploaded_at", ""), "total": len(rows),
            "waiting": counts["waiting"], "counts": counts, "ready": len(ready),
            "next": ready[0] if ready else None, "leads": entries, "preview": entries[:10]}


def _require_idle(session):
    if session.scalars(select(Batch).where(Batch.active.is_(True))).first() or session.scalars(
            select(CallAttempt).where(CallAttempt.state.in_(("calling", "uncertain")))).first():
        raise ValueError("Pehle Stop karein aur current call finish hone dein, phir file replace/remove karein.")


def remove_upload():
    with SessionLocal() as session:
        _require_idle(session)
        session.execute(delete(ImportedLead))
        for key in ("active_excel_upload", "excel_filename", "excel_uploaded_at"):
            _flag(session, key, "")
        # Prevent automatic fallback to Google Sheets after removing the Excel queue.
        _flag(session, "stopped", "1")
        session.commit()


def save_upload(leads: list[dict], filename: str = "Uploaded Excel") -> str:
    upload_id = str(uuid.uuid4())
    with SessionLocal() as session:
        _require_idle(session)
        # Old imports are operational data, not call history; retain only the current set.
        session.execute(delete(ImportedLead))
        session.add_all([ImportedLead(upload_id=upload_id, sheet_row=i + 2, data=data)
                         for i, data in enumerate(leads)])
        _flag(session, "active_excel_upload", upload_id)
        _flag(session, "excel_filename", filename[:120])
        _flag(session, "excel_uploaded_at", utcnow().isoformat() + "Z")
        session.commit()
    return upload_id
