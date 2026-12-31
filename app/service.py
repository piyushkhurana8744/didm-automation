"""The automation itself: dial batches, take call results, send WhatsApp, retry, alert, report."""
import logging
import threading
import uuid
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from .config import Settings
from .db import (Alert, Batch, CallAttempt, SessionLocal, Setting, WhatsAppClaim, WhatsAppMessage, get_flag, set_flag,
                 utcnow)
from .leads import BLOCK_OUTCOMES, Lead, digits_only, pick_next, to_e164
from .integrations import CallTarget
from .opening import call_opening

log = logging.getLogger("didm")



# Excel field -> the variable names different Sarvam agents use for it, in order of preference.
LEAD_FIELD_ALIASES = {
    "name": ("lead_name", "student_name", "customer_name", "name"),
    "course": ("course_name", "course_interest", "course"),
    "note": ("detail_note", "lead_note"),
    "source": ("lead_source", "source"),
    "city": ("lead_city", "city"),
}


def lead_variables(lead, extra: dict, declared: set[str]) -> dict:
    """agent_variables for one Excel lead.

    declared: the variable names the agent's registered schema lists. With it, every Excel field goes to
    each name the agent declares (MIDM: course_interest, lead_note, lead_source, lead_city). Without it
    (older registrations) we keep the established lead_name/course_name/detail_note contract; names the
    agent does not declare are removed on the 422 retry in _dial.
    """
    values = {"name": lead.name, "course": lead.course or "digital marketing course", "note": lead.note or "",
              "source": getattr(lead, "source", "") or "", "city": getattr(lead, "city", "") or ""}
    if not declared:
        return {**extra, "lead_name": lead.name, "course_name": values["course"], "detail_note": values["note"]}
    out = {k: v for k, v in extra.items() if k in declared}
    for field, names in LEAD_FIELD_ALIASES.items():
        for name in names:
            if name in declared:
                out[name] = values[field]
    out["lead_name"] = lead.name  # always sent: agents fall back to a test name when it is missing
    return out

class Automation:
    def __init__(self, settings: Settings, sheet, sarvam, veblika, mailer, clock=None):
        self.s = settings
        self.sheet = sheet
        self.sarvam = sarvam
        self.veblika = veblika
        self.mailer = mailer
        self.tz = ZoneInfo(settings.timezone)
        self._clock = clock  # tests pass a fixed clock
        self._lock = threading.RLock()

    # ---------- time and limits ----------
    def now_local(self) -> datetime:
        if self._clock:
            return self._clock()
        return datetime.now(self.tz).replace(tzinfo=None)

    def within_calling_hours(self) -> bool:
        h = self.now_local().hour
        return self.s.calling_start_hour <= h < self.s.calling_end_hour

    def _today_start_utc(self) -> datetime:
        local_midnight = self.now_local().replace(hour=0, minute=0, second=0, microsecond=0)
        return local_midnight.replace(tzinfo=self.tz).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)

    def calls_today(self, session) -> int:
        return session.scalar(select(func.count(CallAttempt.id)).where(
            CallAttempt.started_at >= self._today_start_utc(), CallAttempt.dry_run.is_(False))) or 0

    def is_stopped(self, session) -> bool:
        return get_flag(session, "stopped", "0") == "1"

    # ---------- alerts ----------
    def alert(self, session, level: str, message: str):
        log.log(logging.ERROR if level == "error" else logging.WARNING if level == "warn" else logging.INFO, message)
        a = Alert(level=level, message=message)
        session.add(a)
        session.commit()
        if level == "error":
            a.emailed = self.mailer.send(f"[DIDM automation] {message[:80]}", message)
            session.commit()

    # ---------- reading leads ----------
    def load_leads(self) -> list[Lead]:
        return [Lead.from_row(r, vals) for r, vals in self.sheet.read_rows()]

    # ---------- batches ----------
    def start_batch(self, count: int, min_row: int | None = None, max_row: int | None = None,
                    agent: dict | None = None, dry_run: bool | None = None,
                    parallel_calls: int | None = None) -> dict:
        dry_run = self.s.dry_run if dry_run is None else dry_run
        if parallel_calls is not None and not 1 <= parallel_calls <= 10:
            return {"ok": False, "reason": "Choose between 1 and 10 simultaneous calls."}
        # Read this before opening our session: it opens a session of its own, and nesting the two
        # needs two pool connections at once.
        excel_queue = getattr(self.sheet, "has_active_import", lambda: False)()
        with self._lock, SessionLocal() as session:
            if self.is_stopped(session):
                return {"ok": False, "reason": "Stopped. Send resume first."}
            if not self.within_calling_hours():
                return {"ok": False, "reason": f"Outside calling hours ({self.s.calling_start_hour}:00 to {self.s.calling_end_hour}:00)."}
            if not dry_run:
                # Database-backed Excel campaigns do not need Google Sheets or WhatsApp. They only
                # need the Sarvam outbound + result-webhook configuration.
                if excel_queue:
                    required = {
                        "SARVAM_API_KEY": self.s.sarvam_api_key,
                        "SARVAM_ORG_ID": self.s.sarvam_org_id,
                        "SARVAM_WORKSPACE_ID": self.s.sarvam_workspace_id,
                        "PUBLIC_BASE_URL": self.s.public_base_url,
                        "WEBHOOK_SECRET": self.s.webhook_secret,
                    }
                    missing = [name for name, value in required.items() if not value]
                else:
                    missing = self.s.missing_for_live()
                if missing:
                    return {"ok": False, "reason": "Missing settings: " + ", ".join(missing)}
            if session.scalars(select(Batch).where(Batch.active.is_(True))).first():
                return {"ok": False, "reason": "A batch is already running. Stop it before starting another."}
            if self._in_flight(session):
                return {"ok": False, "reason": "Wait for the current call result before starting another batch."}
            batch = Batch(requested=max(1, int(count)), min_row=min_row, max_row=max_row,
                          agent_id=agent.get("id") if agent else None,
                          agent_name=agent.get("name") if agent else None,
                          provider_app_id=agent.get("app_id") if agent else None,
                          provider_app_version=agent.get("app_version") if agent else None,
                          connection_id=agent.get("connection_id") if agent else None,
                          agent_phone=agent.get("agent_phone") if agent else None, dry_run=dry_run)
            session.add(batch)
            session.commit()
            batch_id = batch.id
            if parallel_calls is not None:
                set_flag(session, f"batch_parallel_{batch_id}", str(parallel_calls))
            if agent and agent.get("variables"):
                # Names this agent declares at Sarvam, so each call fills exactly those (see lead_variables).
                set_flag(session, f"batch_vars_{batch_id}", ",".join(agent["variables"]))
            if excel_queue:
                set_flag(session, f"batch_file_{batch_id}", get_flag(session, "excel_filename", "Previously uploaded Excel"))
                set_flag(session, f"batch_upload_{batch_id}", get_flag(session, "active_excel_upload", ""))
        started = self.fill_slots()
        return {"ok": True, "batch_id": batch_id, "dialled_now": started, "dry_run": dry_run}

    def auto_dial(self) -> dict:
        """Timer job: keeps calling new leads on its own during calling hours, like Make's schedule."""
        with self._lock, SessionLocal() as session:
            if self.is_stopped(session) or not self.within_calling_hours():
                return {"ok": False, "reason": "stopped or outside calling hours"}
            if session.scalars(select(Batch).where(Batch.active.is_(True))).first():
                active = True
            else:
                active = False
                if self.calls_today(session) >= self.s.daily_call_cap:
                    return {"ok": False, "reason": "daily cap reached"}
                try:
                    leads = self.load_leads()
                except Exception as exc:
                    self.alert(session, "error", f"Could not read the Leads sheet: {exc}")
                    return {"ok": False, "reason": "sheet unreadable"}
                busy_rows, busy_phones = self._busy(session)
                if pick_next(leads, self.now_local(), self.s.max_attempts,
                             timedelta(minutes=self.s.retry_gap_minutes),
                             exclude_rows=busy_rows, exclude_phones=busy_phones) is None:
                    return {"ok": False, "reason": "no leads waiting"}
        if active:
            return {"ok": True, "dialled_now": self.fill_slots()}
        return self.start_batch(self.s.auto_dial_batch)

    def stop(self) -> dict:
        with self._lock, SessionLocal() as session:
            set_flag(session, "stopped", "1")
            for b in session.scalars(select(Batch).where(Batch.active.is_(True))):
                b.active, b.finished_at, b.note = False, utcnow(), "stopped"
            # Simulated calls never receive a provider webhook. Close them immediately so switching
            # from TEST to LIVE mode does not leave the single campaign slot blocked for 30 minutes.
            for call in session.scalars(select(CallAttempt).where(
                    CallAttempt.state == "calling", CallAttempt.dry_run.is_(True))):
                call.state, call.finished_at, call.error = "stopped", utcnow(), "test-mode call stopped"
            session.commit()
            self.alert(session, "info", "Calling stopped by admin.")
        return {"ok": True, "stopped": True}

    def resume(self) -> dict:
        with SessionLocal() as session:
            set_flag(session, "stopped", "0")
        return {"ok": True, "stopped": False}

    def fill_slots(self) -> int:
        """Dials leads from the active batch until parallel, daily and batch limits are reached."""
        started = 0
        excel_queue = getattr(self.sheet, "has_active_import", lambda: False)()
        with self._lock, SessionLocal() as session:
            batch = session.scalars(select(Batch).where(Batch.active.is_(True)).order_by(Batch.id.desc())).first()
            if not batch:
                return 0

            def close(note):
                batch.active, batch.finished_at, batch.note = False, utcnow(), note
                session.commit()

            if self.is_stopped(session):
                close("stopped")
                return 0
            leads = None
            failures_in_a_row = 0
            while True:
                if batch.dialled >= batch.requested:
                    if self._in_flight(session) == 0:
                        close("finished")
                    return started
                if not self.within_calling_hours():
                    close("calling hours ended")
                    self.alert(session, "info", f"Batch {batch.id} paused: calling hours ended.")
                    return started
                if self.calls_today(session) >= self.s.daily_call_cap:
                    close("daily cap reached")
                    self.alert(session, "warn", f"Daily call cap of {self.s.daily_call_cap} reached.")
                    return started
                # Existing campaigns keep their previous default; new campaigns pin the chosen
                # concurrency so it survives restarts and never changes an already running batch.
                slot_limit = int(get_flag(session, f"batch_parallel_{batch.id}",
                                          str(1 if excel_queue else self.s.max_parallel_calls)))
                if self._in_flight(session) >= slot_limit:
                    return started
                if leads is None:
                    try:
                        leads = self.load_leads()
                    except Exception as exc:
                        self.alert(session, "error", f"Could not read the Leads sheet: {exc}")
                        return started
                busy_rows, busy_phones = self._busy(session)
                lead = pick_next(leads, self.now_local(), self.s.max_attempts,
                                 timedelta(minutes=self.s.retry_gap_minutes),
                                 exclude_rows=busy_rows, exclude_phones=busy_phones,
                                 min_row=batch.min_row, max_row=batch.max_row)
                if lead is None:
                    if self._in_flight(session) == 0:
                        close("no more leads to call")
                    return started
                if self._dial(session, batch, lead):
                    failures_in_a_row = 0
                else:
                    failures_in_a_row += 1
                    if failures_in_a_row >= 3:
                        close("3 calls in a row failed to start")
                        self.alert(session, "error", f"Batch {batch.id} stopped: 3 calls in a row failed to start. Check Sarvam.")
                        return started
                # keep the local copy in step so the same lead is not picked twice
                lead.status, lead.attempts = "Calling", lead.attempts + 1
                started += 1

    def _in_flight(self, session) -> int:
        return session.scalar(select(func.count(CallAttempt.id)).where(CallAttempt.state.in_(("calling", "uncertain")))) or 0

    def _busy(self, session):
        rows = session.execute(select(CallAttempt.sheet_row, CallAttempt.phone)
                               .where(CallAttempt.state.in_(("calling", "uncertain")))).all()
        return {r for r, _ in rows}, {p for _, p in rows}

    def _dial(self, session, batch: Batch, lead: Lead) -> bool:
        phone = to_e164(lead.phone)
        stamp = self.now_local().strftime("%Y-%m-%d %H:%M")
        dry_run = self.s.dry_run if batch.dry_run is None else batch.dry_run
        call = CallAttempt(sheet_row=lead.row, phone=phone, name=lead.name, batch_id=batch.id,
                           dry_run=dry_run)
        session.add(call)
        batch.dialled += 1
        if dry_run and getattr(self.sheet, "has_active_import", lambda: False)():
            # Simulations have no provider webhook. Finish now and leave the real lead ready.
            call.attempt_id = f"dry-{uuid.uuid4()}"
            call.state, call.status, call.finished_at = "done", "simulated", utcnow()
            session.commit()
            return True
        session.commit()
        try:
            self.sheet.update_row(lead.row, {"status": "Calling", "called_at": stamp,
                                             "attempts": lead.attempts + 1})
        except Exception as exc:
            call.state, call.error, call.finished_at = "start_failed", f"sheet: {exc}", utcnow()
            session.commit()
            self.alert(session, "error", f"Row {lead.row}: could not mark Calling in the sheet, call not placed. {exc}")
            return False
        # The standard inputs our agents declare, plus any extra Excel columns under their own names
        # (e.g. allocation_date for LMS). Names an agent does not declare are removed on retry below.
        extra = getattr(self.sheet, "extra_variables", lambda _row: {})(lead.row)
        declared = {x for x in get_flag(session, f"batch_vars_{batch.id}", "").split(",") if x}
        variables = lead_variables(lead, extra, declared)
        metadata = {"src": "didm-app", "row": str(lead.row), "call_id": str(call.id)}
        if dry_run:
            result = {"ok": True, "status_code": 200, "attempt_id": f"dry-{uuid.uuid4()}", "error": None}
        else:
            target = (CallTarget(batch.provider_app_id, batch.provider_app_version, batch.connection_id,
                                 batch.agent_phone) if batch.provider_app_id else None)
            line = call_opening(session, batch.agent_id, variables)
            first_line = {"opening": line} if line else {}
            session.commit()
            from .worker_runtime import before_external
            before_external()
            try:
                def place(v):
                    return (self.sarvam.start_call(phone, v, metadata, target=target, **first_line) if target
                            else self.sarvam.start_call(phone, v, metadata, **first_line))
                result = place(variables)
                # Sarvam rejects the whole call (HTTP 422, nothing dialled) when a variable is not
                # declared by the agent, and names it. Drop it (or move the note to lead_note) and retry.
                from .saas.training import repair_variables, undeclared_variables
                tried = {"detail_note"}
                for _ in range(len(variables) + 1):
                    if result.get("ok") or result.get("status_code") != 422:
                        break
                    repaired = repair_variables(variables, undeclared_variables(result.get("error")), tried)
                    if repaired is None:
                        if not first_line:
                            break
                        first_line = {}  # not a variable problem: call with the agent's own opening
                        log.warning("call %s: Sarvam refused the exact opening line", call.id)
                        result = place(variables)
                        continue
                    variables, moved = repaired
                    if moved:
                        tried.add(moved)
                    result = place(variables)
            except Exception:
                result = {"ok": False, "status_code": None, "attempt_id": None,
                          "error": "acceptance unknown; reconciliation required"}
        call.attempt_id = result["attempt_id"]
        if not result["ok"]:
            ambiguous = result["status_code"] is None or result["status_code"] >= 500 or 200 <= result["status_code"] < 300
            call.state, call.error, call.finished_at = ("uncertain" if ambiguous else "start_failed"), result["error"], utcnow()
        session.commit()
        self._safe_sheet(session, lead.row, {
            "status": f"HTTP {result['status_code']}" if result["status_code"] else "HTTP error",
            "attempt_id": result["attempt_id"] or "",
            **({"status": "Quarantined: acceptance unknown" if call.state == "uncertain" else "Done: start_failed", "summary": result["error"] or ""} if not result["ok"] else {}),
        })
        if not result["ok"]:
            self.alert(session, "error", f"Row {lead.row} ({lead.name}): Sarvam did not start the call. {result['error']}")
        return result["ok"]

    def _safe_sheet(self, session, row: int, updates: dict) -> bool:
        try:
            self.sheet.update_row(row, updates)
            return True
        except Exception as exc:
            self.alert(session, "error", f"Row {row}: sheet update failed ({', '.join(updates)}): {exc}")
            return False

    # ---------- call results from Sarvam ----------
    def handle_result(self, payload: dict) -> dict:
        """Saves one call result. Safe to run twice for the same result, and safe to run in parallel.

        Only the database claim of the call row runs under the dialler lock. The sheet write and the
        WhatsApp message happen outside it, so one slow request no longer holds up every other result.
        """
        meta = ((payload.get("webhook_config") or {}).get("metadata") or {})
        attempt_id = payload.get("attempt_id")
        try:
            row = int(meta.get("row"))
        except (TypeError, ValueError):
            row = None
        fav = payload.get("final_agent_variables") or {}
        status = payload.get("status") or "unknown"
        outcome = fav.get("disposition") or ("hung_up_early" if status == "connected" else status)
        summary = fav.get("call_summary") or payload.get("failure_reason") or ""
        duration = round(payload.get("duration") or 0)
        with SessionLocal() as session:
            call = None
            if attempt_id:
                call = session.scalars(select(CallAttempt).where(CallAttempt.attempt_id == attempt_id)).first()
            if call is None and meta.get("call_id"):
                call = session.get(CallAttempt, int(meta["call_id"]))
            if call and call.state == "done":
                # Providers may deliver the transcript after the initial completion event.
                # Enrich history without repeating follow-ups or advancing the queue twice.
                if (payload.get("interaction_transcript") or payload.get("transcript")
                        or payload.get("interaction_id") or fav):
                    call.raw_result = {**(call.raw_result or {}),
                                       **{k: v for k, v in payload.items() if v is not None}}
                    if fav.get("call_summary"):
                        call.summary = fav["call_summary"]
                    if fav.get("disposition"):
                        call.outcome = fav["disposition"]
                    session.commit()
                return {"ok": True, "duplicate": True}
            if row is None:
                row = call.sheet_row if call else None
            if row is None:
                self.alert(session, "warn", f"Call result without a sheet row ignored (attempt {attempt_id}).")
                return {"ok": False, "reason": "no row"}
            if call is None:
                call = CallAttempt(attempt_id=attempt_id, sheet_row=row, phone="", name="", state="calling")
                session.add(call)
                try:
                    session.commit()
                except IntegrityError:  # another worker saved the same attempt a moment ago
                    session.rollback()
                    return {"ok": True, "duplicate": True}
            # The conditional update is the duplicate guard: only one delivery can move the call to done.
            claimed = session.execute(
                update(CallAttempt).where(CallAttempt.id == call.id, CallAttempt.state != "done").values(
                    state="done", status=status, outcome=outcome, duration=duration, summary=summary,
                    finished_at=utcnow(), raw_result=payload)).rowcount
            session.commit()
            if not claimed:
                return {"ok": True, "duplicate": True}
            name = call.name
            upload_id = get_flag(session, f"batch_upload_{call.batch_id}", "")
            if upload_id and upload_id != get_flag(session, "active_excel_upload", ""):
                return {"ok": True, "sheet_updated": False, "whatsapp": "skipped: previous Excel file"}
            updates = {
                "status": f"Done: {status}", "attempt_id": attempt_id or "", "outcome": outcome,
                "program": fav.get("interested_program", ""), "mode": fav.get("preferred_mode", ""),
                "centre": fav.get("preferred_centre", ""), "goal": fav.get("user_goal", ""),
                "callback": fav.get("callback_details", ""), "summary": summary, "duration": duration,
            }
            sheet_ok = self._safe_sheet(session, row, updates)
            if outcome == "callback_requested":
                self.alert(session, "info", f"Callback requested: row {row} {name} {fav.get('callback_details', '')}")
            wa = self._whatsapp_followup(session, row, outcome, dry_run=call.dry_run)
        self.fill_slots()
        return {"ok": True, "sheet_updated": sheet_ok, "whatsapp": wa}

    # ---------- WhatsApp send claims ----------
    def _claim_whatsapp(self, session, phone: str, kind: str) -> bool:
        """One durable operation per (phone, kind); never reclaim a possible send.

        Legacy failed rows are ambiguous: old code marked transport failures failed.
        Neither those rows nor expired sending rows authorize another request.
        """
        try:
            session.add(WhatsAppClaim(phone=phone, kind=kind, state="sending", updated_at=utcnow()))
            session.commit()
            return True
        except IntegrityError:
            session.rollback()
        existing = session.scalars(select(WhatsAppClaim).where(
            WhatsAppClaim.phone == phone, WhatsAppClaim.kind == kind)).one()
        if existing.state == "failed" and session.get(Setting, f"wa:{existing.id}:evidence"):
            return False  # Explicitly reconciled rejection remains terminal.
        session.execute(update(WhatsAppClaim).where(
            WhatsAppClaim.phone == phone, WhatsAppClaim.kind == kind,
            (WhatsAppClaim.state == "failed") | ((WhatsAppClaim.state == "sending") &
                (WhatsAppClaim.updated_at < utcnow() - timedelta(minutes=10)))
        ).values(state="uncertain", updated_at=utcnow()))
        session.commit()
        return False

    def _finish_claim(self, session, phone: str, kind: str, ok: bool):
        # Sending has no automatic successor. CAS prevents a late response from
        # overriding an explicit reconciliation or a quarantine decision.
        session.execute(update(WhatsAppClaim).where(
            WhatsAppClaim.phone == phone, WhatsAppClaim.kind == kind,
            WhatsAppClaim.state == "sending"
        ).values(state="sent" if ok else "uncertain", updated_at=utcnow()))
        session.commit()

    def dispatch_whatsapp(self, session, phone, kind, *, template, sheet_row=None, dry_run=False, **params):
        """Single provider invocation after a committed claim; no idempotency assumed."""
        if not self.s.whatsapp_enabled:
            return {"ok": False, "status_code": None, "error": "WhatsApp disabled",
                    "operation_id": None, "dispatch": "disabled"}
        if not kind or len(kind) > 100 or not template or len(template) > 100:
            raise ValueError("Invalid durable WhatsApp operation identity/template")
        if not self._claim_whatsapp(session, phone, kind):
            claim = session.scalars(select(WhatsAppClaim).where(
                WhatsAppClaim.phone == phone, WhatsAppClaim.kind == kind)).one()
            return {"ok": claim.state == "sent", "status_code": None, "error": None,
                    "operation_id": claim.id, "dispatch": "duplicate" if claim.state == "sent" else "quarantined"}
        claim = session.scalars(select(WhatsAppClaim).where(
            WhatsAppClaim.phone == phone, WhatsAppClaim.kind == kind)).one()
        operation_id = claim.id
        # Existing bounded durable settings retain recovery metadata, without new
        # columns. Never send an invented idempotency header to the provider.
        session.add(Setting(key=f"wa:{operation_id}:template", value=template[:200]))
        session.commit()
        try:
            from .worker_runtime import before_external
            before_external()
            res = ({"ok": True, "status_code": 200, "error": None} if dry_run else
                   self.veblika.send_template(digits_only(phone), template=template, **params))
        except Exception:
            # Unknown acceptance, including shutdown after the committed claim.
            # If this write fails, the original sending row still blocks dispatch.
            session.rollback()
            self._finish_claim(session, phone, kind, False)
            return {"ok": False, "status_code": None, "error": "acceptance unknown",
                    "operation_id": operation_id, "dispatch": "quarantined"}
        reference = res.get("provider_reference")
        if reference:
            # Adapters return bounded opaque correlations, not delivery proof.
            if len(str(reference)) > 200:
                raise ValueError("Provider correlation exceeds durable field bound; reconcile manually")
            session.add(Setting(key=f"wa:{operation_id}:provider", value=str(reference)))
        request_reference = res.get("provider_request_reference")
        if request_reference:
            session.add(Setting(key=f"wa:{operation_id}:request", value=request_reference))
        session.add(WhatsAppMessage(sheet_row=sheet_row, phone=phone, template=template,
            http_status=res["status_code"], error=res.get("error"), dry_run=dry_run))
        # Message and claim outcome are committed together. On DB failure the
        # previous sending row persists, so a callback/restart cannot resend.
        finalized = session.execute(update(WhatsAppClaim).where(WhatsAppClaim.id == operation_id,
            WhatsAppClaim.state == "sending").values(
                state="sent" if res["ok"] else "uncertain", updated_at=utcnow())).rowcount
        session.commit()
        return {**res, "operation_id": operation_id,
                "dispatch": "sent" if res["ok"] and finalized == 1 else "quarantined"}

    def reconcile_whatsapp(self, operation_id: int, *, outcome: str, evidence_reference: str,
                           provider_reference: str | None = None) -> bool:
        """Trusted operator-only reconciliation; no unauthenticated callback API.

        Evidence must independently identify this exact operation. A phone/time
        guess is insufficient. Confirmed rejection is terminal, never auto-retried.
        Veblika status/idempotency contracts are unverified, so no lookup invented.
        """
        if outcome not in {"accepted", "rejected", "unresolved"} or not evidence_reference or len(evidence_reference)>200:
            raise ValueError("Exact operation evidence and a supported outcome are required")
        if provider_reference is not None and (not provider_reference or len(provider_reference)>200):
            raise ValueError("Invalid provider correlation reference")
        target = {"accepted": "sent", "rejected": "failed", "unresolved": "uncertain"}[outcome]
        with SessionLocal() as session:
            claim = session.scalars(select(WhatsAppClaim).where(WhatsAppClaim.id == operation_id).with_for_update()).one()
            known = session.get(Setting, f"wa:{operation_id}:provider")
            if known and provider_reference != known.value:
                raise ValueError("Provider correlation does not match")
            evidence = session.get(Setting, f"wa:{operation_id}:evidence")
            if claim.state == "sent" or (claim.state == "failed" and evidence is not None):
                return claim.state == target  # duplicate evidence is idempotent; conflicts denied
            n = session.execute(update(WhatsAppClaim).where(WhatsAppClaim.id == operation_id,
                WhatsAppClaim.state == claim.state).values(state=target, updated_at=utcnow())).rowcount
            if n != 1:
                session.rollback()
                return False
            if provider_reference and known is None:
                session.add(Setting(key=f"wa:{operation_id}:provider", value=provider_reference))
            key = f"wa:{operation_id}:evidence"
            record = session.get(Setting, key)
            if record:
                record.value = evidence_reference
            else:
                session.add(Setting(key=key, value=evidence_reference))
            session.commit()
            return True

    def _whatsapp_followup(self, session, row: int, outcome: str, dry_run: bool | None = None) -> str:
        dry_run = self.s.dry_run if dry_run is None else dry_run
        if not self.s.whatsapp_enabled:
            return "disabled"
        if outcome.lower().startswith(BLOCK_OUTCOMES):
            return "skipped: do-not-call or wrong number"
        try:
            lead = next((l for l in self.load_leads() if l.row == row), None)
        except Exception as exc:
            self.alert(session, "error", f"Row {row}: could not read the sheet before WhatsApp: {exc}")
            return "error"
        if lead is None:
            return "skipped: row not found"
        if lead.followup:
            return "skipped: already sent"
        e164 = to_e164(lead.phone)
        if not e164:
            return "skipped: bad phone"
        already = session.scalar(select(func.count(WhatsAppMessage.id)).where(
            WhatsAppMessage.phone == e164, WhatsAppMessage.http_status == 200)) or 0
        if already:
            return "skipped: already sent to this number"
        res = self.dispatch_whatsapp(session, e164, "followup", template=self.s.veblika_template,
                                     sheet_row=row, dry_run=dry_run)
        if res["dispatch"] == "duplicate":
            return "skipped: already sent to this number"
        if res["dispatch"] == "quarantined":
            self._safe_sheet(session, row, {"followup": "WhatsApp quarantined: reconciliation required"})
            self.alert(session, "warn", "WhatsApp acceptance unresolved; operation quarantined")
            return "quarantined: reconciliation required"
        stamp = self.now_local().strftime("%Y-%m-%d %H:%M")
        note = f"WA {self.s.veblika_template} {stamp} HTTP {res['status_code']}" + ("" if res["ok"] else f" {res['error']}")
        self._safe_sheet(session, row, {"followup": note})
        if not res["ok"]:
            self.alert(session, "error", f"Row {row}: WhatsApp follow-up failed. {res['error']}")
            return "error"
        return "sent"

    # ---------- event invites (Sarvam campaign webhook) ----------
    def handle_event_call(self, payload: dict) -> dict:
        """After each finished campaign call, send the event's WhatsApp template once per number.

        Safe to run in parallel: the unique (phone, template) claim lets only one worker send.
        """
        s = self.s
        if not s.whatsapp_enabled:
            return {"ok": True, "whatsapp": "disabled"}
        if payload.get("next_action_status"):
            return {"ok": True, "whatsapp": "skipped: call will be retried"}
        e164 = to_e164(payload.get("user_phone_number") or "")
        if not e164:
            return {"ok": False, "whatsapp": "skipped: bad phone"}
        if not s.event_template:
            return {"ok": False, "whatsapp": "skipped: EVENT_TEMPLATE not set"}
        with SessionLocal() as session:
            already = session.scalar(select(func.count(WhatsAppMessage.id)).where(
                WhatsAppMessage.phone == e164, WhatsAppMessage.template == s.event_template,
                WhatsAppMessage.http_status == 200, WhatsAppMessage.dry_run.is_(False))) or 0
            if already:
                return {"ok": True, "whatsapp": "skipped: already sent to this number"}
            live = s.event_whatsapp_live
            if not live:
                session.add(WhatsAppMessage(sheet_row=None, phone=e164, template=s.event_template,
                                            http_status=200, error=None, dry_run=True))
                session.commit()
                return {"ok": True, "whatsapp": "test mode"}
            extra = None
            if s.event_name_param:
                agent_vars = payload.get("final_agent_variables") or {}
                name = str(agent_vars.get("lead_name") or "").strip() or "Trainee"
                extra = {s.event_name_param: name}
            res = self.dispatch_whatsapp(session, e164, s.event_template, template=s.event_template,
                                         language=s.event_language, header_image_url=s.event_header_image_url,
                                         extra_params=extra)
            if res["dispatch"] == "duplicate":
                return {"ok": True, "whatsapp": "skipped: already sent to this number"}
            if res["dispatch"] == "quarantined":
                return {"ok": False, "whatsapp": "quarantined: reconciliation required",
                        "operation_id": res["operation_id"], "retryable": False}
        return {"ok": True, "whatsapp": "sent"}

    # ---------- watchdog ----------
    def check_stuck_calls(self) -> int:
        """Missing results quarantine the operation; only provider evidence can resolve it."""
        cutoff = utcnow() - timedelta(minutes=self.s.stuck_call_minutes)
        n = 0
        with self._lock, SessionLocal() as session:
            for call in session.scalars(select(CallAttempt).where(
                    CallAttempt.state == "calling", CallAttempt.started_at < cutoff)):
                call.state, call.finished_at, call.error = "uncertain", utcnow(), "no result from Sarvam; reconciliation required"
                session.commit()
                self._safe_sheet(session, call.sheet_row, {"status": "Quarantined: missing provider result"})
                self.alert(session, "warn", f"Row {call.sheet_row}: no call result after {self.s.stuck_call_minutes} minutes.")
                n += 1
        if n:
            self.fill_slots()
        return n

    # ---------- reports ----------
    def daily_summary(self) -> dict:
        start = self._today_start_utc()
        with SessionLocal() as session:
            calls = session.scalars(select(CallAttempt).where(CallAttempt.started_at >= start)).all()
            wa = session.scalars(select(WhatsAppMessage).where(WhatsAppMessage.sent_at >= start)).all()
            alerts = session.scalars(select(Alert).where(Alert.created_at >= start, Alert.level == "error")).all()
            stopped = self.is_stopped(session)
        done = [c for c in calls if c.state == "done"]
        return {
            "date": self.now_local().strftime("%Y-%m-%d"),
            "calls_started": len(calls),
            "connected": sum(1 for c in done if c.status == "connected"),
            "by_status": dict(Counter(c.status for c in done)),
            "by_outcome": dict(Counter(c.outcome for c in done)),
            "talk_minutes": round(sum(c.duration or 0 for c in done) / 60, 1),
            "start_failures": sum(1 for c in calls if c.state == "start_failed"),
            "no_result": sum(1 for c in calls if c.state == "stuck"),
            "whatsapp_sent": sum(1 for w in wa if w.http_status == 200),
            "whatsapp_failed": sum(1 for w in wa if w.http_status != 200),
            "errors": [a.message for a in alerts][:20],
            "stopped": stopped,
            "dry_run": self.s.dry_run,
            "auto_dial_minutes": self.s.auto_dial_minutes,
        }

    def send_daily_report(self) -> bool:
        r = self.daily_summary()
        lines = [
            f"DIDM calling report for {r['date']}" + (" (TEST MODE)" if r["dry_run"] else ""),
            "",
            f"Calls started: {r['calls_started']}",
            f"Connected: {r['connected']}",
            f"Talk time: {r['talk_minutes']} minutes",
            f"Outcomes: " + (", ".join(f"{k} {v}" for k, v in r["by_outcome"].items()) or "none"),
            f"WhatsApp sent: {r['whatsapp_sent']} (failed {r['whatsapp_failed']})",
            f"Calls that failed to start: {r['start_failures']}",
            f"Calls with no result: {r['no_result']}",
        ]
        if r["errors"]:
            lines += ["", "Errors today:"] + [f"- {e}" for e in r["errors"]]
        return self.mailer.send(f"DIDM calling report {r['date']}", "\n".join(lines))
