-- PREPARED ONLY. NOT EXECUTION-READY: exact ACL/grantor/column ACL evidence
-- and explicitly approved migration identity are missing. Mandatory abort below.
-- Based on evidence SHA256 79690af130eb2a08340a2258b5a4922335a1e07fa51eee725dfe94949e08d174.
-- Do not remove the abort or substitute COMMIT before a new reviewed revision.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL transaction_timeout = '120s';
SET LOCAL search_path = pg_catalog;
DO $gate$
BEGIN
  RAISE EXCEPTION 'BLOCKED: missing exact ACL snapshot/reversal and approved migration identity; review required';
END $gate$;
-- Exact owner reversals below are observed, but ACL reversal CANNOT be inferred
-- from effective privileges. The unconditional abort remains mandatory.
ALTER TABLE public."agent_assignments" OWNER TO didm_automation_user;
ALTER TABLE public."agent_validation_runs" OWNER TO didm_automation_user;
ALTER TABLE public."agent_version_knowledge_items" OWNER TO didm_automation_user;
ALTER TABLE public."agent_versions" OWNER TO didm_automation_user;
ALTER TABLE public."agents" OWNER TO didm_automation_user;
ALTER TABLE public."alembic_version" OWNER TO didm_automation_user;
ALTER TABLE public."alerts" OWNER TO didm_automation_user;
ALTER TABLE public."audit_events" OWNER TO didm_automation_user;
ALTER TABLE public."auth_sessions" OWNER TO didm_automation_user;
ALTER TABLE public."batches" OWNER TO didm_automation_user;
ALTER TABLE public."browser_session_tokens" OWNER TO didm_automation_user;
ALTER TABLE public."call_attempts" OWNER TO didm_automation_user;
ALTER TABLE public."evaluation_jobs" OWNER TO didm_automation_user;
ALTER TABLE public."evaluation_rubric_versions" OWNER TO didm_automation_user;
ALTER TABLE public."evaluation_rubrics" OWNER TO didm_automation_user;
ALTER TABLE public."evaluation_usage" OWNER TO didm_automation_user;
ALTER TABLE public."imported_leads" OWNER TO didm_automation_user;
ALTER TABLE public."invitations" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_chunks" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_document_revisions" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_documents" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_embeddings" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_faq_entries" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_faq_revisions" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_jobs" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_libraries" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_retrieval_events" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_snapshot_items" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_snapshots" OWNER TO didm_automation_user;
ALTER TABLE public."knowledge_text_blocks" OWNER TO didm_automation_user;
ALTER TABLE public."memberships" OWNER TO didm_automation_user;
ALTER TABLE public."organizations" OWNER TO didm_automation_user;
ALTER TABLE public."outbound_calls" OWNER TO didm_automation_user;
ALTER TABLE public."outbound_sync_states" OWNER TO didm_automation_user;
ALTER TABLE public."password_reset_tokens" OWNER TO didm_automation_user;
ALTER TABLE public."phone_verification_challenges" OWNER TO didm_automation_user;
ALTER TABLE public."provider_connections" OWNER TO didm_automation_user;
ALTER TABLE public."provider_syncs" OWNER TO didm_automation_user;
ALTER TABLE public."retention_runs" OWNER TO didm_automation_user;
ALTER TABLE public."retrieval_credentials" OWNER TO didm_automation_user;
ALTER TABLE public."settings" OWNER TO didm_automation_user;
ALTER TABLE public."team_members" OWNER TO didm_automation_user;
ALTER TABLE public."teams" OWNER TO didm_automation_user;
ALTER TABLE public."trainee_agent_training_profiles" OWNER TO didm_automation_user;
ALTER TABLE public."training_evaluations" OWNER TO didm_automation_user;
ALTER TABLE public."training_org_limits" OWNER TO didm_automation_user;
ALTER TABLE public."training_org_settings" OWNER TO didm_automation_user;
ALTER TABLE public."training_recordings" OWNER TO didm_automation_user;
ALTER TABLE public."training_scenarios" OWNER TO didm_automation_user;
ALTER TABLE public."training_session_events" OWNER TO didm_automation_user;
ALTER TABLE public."training_sessions" OWNER TO didm_automation_user;
ALTER TABLE public."training_transcript_turns" OWNER TO didm_automation_user;
ALTER TABLE public."training_transcripts" OWNER TO didm_automation_user;
ALTER TABLE public."training_usage_adjustments" OWNER TO didm_automation_user;
ALTER TABLE public."training_usage_events" OWNER TO didm_automation_user;
ALTER TABLE public."training_usage_reservations" OWNER TO didm_automation_user;
ALTER TABLE public."users" OWNER TO didm_automation_user;
ALTER TABLE public."webhook_events" OWNER TO didm_automation_user;
ALTER TABLE public."whatsapp_claims" OWNER TO didm_automation_user;
ALTER TABLE public."whatsapp_messages" OWNER TO didm_automation_user;
-- Parent ownership restores the eight serial sequence owners; verify all eight.
ALTER DATABASE didm_automation_db OWNER TO didm_automation_user;
ALTER SCHEMA public OWNER TO pg_database_owner;
-- Missing: restore exact database/schema/table/column/sequence ACL entries,
-- including grantors and grant options, and remove ONLY defaults introduced by
-- this change. Restore runtime rolinherit=true if any approved revision changes it.
-- Before role removal, reverse the exact approved migration membership and ensure
-- zero dependencies across the cluster. Do not DROP a role speculatively.
-- No fabricated GRANT ALL, no other databases, no password/limit changes.
ROLLBACK;
