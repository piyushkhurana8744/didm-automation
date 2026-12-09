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
DO $preflight$
BEGIN
 IF current_database()<>'didm_automation_db' OR current_user='didm_automation_user'
    OR current_setting('server_version_num')::int/10000<>18 THEN
   RAISE EXCEPTION 'Wrong target/operator/version';
 END IF;
 IF EXISTS(SELECT FROM pg_roles WHERE rolname='didm_automation_owner') THEN
   RAISE EXCEPTION 'Owner role collision';
 END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='didm_automation_user'
   AND rolconnlimit=15 AND rolcanlogin AND NOT rolsuper AND NOT rolcreatedb
   AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls) THEN
   RAISE EXCEPTION 'Runtime flags changed';
 END IF;
 IF EXISTS(SELECT FROM pg_namespace WHERE nspname !~ '^pg_'
    AND nspname NOT IN ('public','information_schema'))
 OR EXISTS(SELECT FROM pg_extension WHERE extname<>'plpgsql')
 OR EXISTS(SELECT FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname='didm_automation_user'))
 OR EXISTS(SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public')
 OR EXISTS(SELECT FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal)
 OR EXISTS(SELECT FROM pg_policies WHERE schemaname='public')
 OR EXISTS(SELECT FROM pg_default_acl) THEN
   RAISE EXCEPTION 'Inventory drift: schema/extension/membership/routine/trigger/RLS/default ACL';
 END IF;
 IF (SELECT array_agg(c.relname::text ORDER BY c.relname) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f'))
    IS DISTINCT FROM ARRAY['agent_assignments','agent_validation_runs','agent_version_knowledge_items','agent_versions','agents','alembic_version','alerts','audit_events','auth_sessions','batches','browser_session_tokens','call_attempts','evaluation_jobs','evaluation_rubric_versions','evaluation_rubrics','evaluation_usage','imported_leads','invitations','knowledge_chunks','knowledge_document_revisions','knowledge_documents','knowledge_embeddings','knowledge_faq_entries','knowledge_faq_revisions','knowledge_jobs','knowledge_libraries','knowledge_retrieval_events','knowledge_snapshot_items','knowledge_snapshots','knowledge_text_blocks','memberships','organizations','outbound_calls','outbound_sync_states','password_reset_tokens','phone_verification_challenges','provider_connections','provider_syncs','retention_runs','retrieval_credentials','settings','team_members','teams','trainee_agent_training_profiles','training_evaluations','training_org_limits','training_org_settings','training_recordings','training_scenarios','training_session_events','training_sessions','training_transcript_turns','training_transcripts','training_usage_adjustments','training_usage_events','training_usage_reservations','users','webhook_events','whatsapp_claims','whatsapp_messages']::text[] THEN
   RAISE EXCEPTION 'Relation inventory drift';
 END IF;
 IF EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S')
      AND (c.relowner<>(SELECT oid FROM pg_roles WHERE rolname='didm_automation_user')
      OR c.relrowsecurity OR c.relforcerowsecurity OR c.relispartition)) THEN
   RAISE EXCEPTION 'Object ownership/kind/RLS drift';
 END IF;
 -- Full index/constraint/sequence dependency/column ACL and shared-dependency
 -- equality guards MUST be generated from the privileged snapshot before unblocking.
END $preflight$;
-- Cluster-visible owner creation requires specific approval. Runtime flags,
-- password, LOGIN, INHERIT and connection limit are deliberately untouched.
CREATE ROLE didm_automation_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER DATABASE didm_automation_db OWNER TO didm_automation_owner;
REVOKE ALL ON DATABASE didm_automation_db FROM PUBLIC, didm_automation_user;
GRANT CONNECT ON DATABASE didm_automation_db TO didm_automation_user;
-- Retain the observed pg_database_owner schema owner: the new database owner
-- now inherits it implicitly; the runtime no longer does.
REVOKE ALL ON SCHEMA public FROM PUBLIC, didm_automation_user;
GRANT USAGE ON SCHEMA public TO didm_automation_user;
ALTER TABLE public."agent_assignments" OWNER TO didm_automation_owner;
ALTER TABLE public."agent_validation_runs" OWNER TO didm_automation_owner;
ALTER TABLE public."agent_version_knowledge_items" OWNER TO didm_automation_owner;
ALTER TABLE public."agent_versions" OWNER TO didm_automation_owner;
ALTER TABLE public."agents" OWNER TO didm_automation_owner;
ALTER TABLE public."alembic_version" OWNER TO didm_automation_owner;
ALTER TABLE public."alerts" OWNER TO didm_automation_owner;
ALTER TABLE public."audit_events" OWNER TO didm_automation_owner;
ALTER TABLE public."auth_sessions" OWNER TO didm_automation_owner;
ALTER TABLE public."batches" OWNER TO didm_automation_owner;
ALTER TABLE public."browser_session_tokens" OWNER TO didm_automation_owner;
ALTER TABLE public."call_attempts" OWNER TO didm_automation_owner;
ALTER TABLE public."evaluation_jobs" OWNER TO didm_automation_owner;
ALTER TABLE public."evaluation_rubric_versions" OWNER TO didm_automation_owner;
ALTER TABLE public."evaluation_rubrics" OWNER TO didm_automation_owner;
ALTER TABLE public."evaluation_usage" OWNER TO didm_automation_owner;
ALTER TABLE public."imported_leads" OWNER TO didm_automation_owner;
ALTER TABLE public."invitations" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_chunks" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_document_revisions" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_documents" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_embeddings" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_faq_entries" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_faq_revisions" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_jobs" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_libraries" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_retrieval_events" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_snapshot_items" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_snapshots" OWNER TO didm_automation_owner;
ALTER TABLE public."knowledge_text_blocks" OWNER TO didm_automation_owner;
ALTER TABLE public."memberships" OWNER TO didm_automation_owner;
ALTER TABLE public."organizations" OWNER TO didm_automation_owner;
ALTER TABLE public."outbound_calls" OWNER TO didm_automation_owner;
ALTER TABLE public."outbound_sync_states" OWNER TO didm_automation_owner;
ALTER TABLE public."password_reset_tokens" OWNER TO didm_automation_owner;
ALTER TABLE public."phone_verification_challenges" OWNER TO didm_automation_owner;
ALTER TABLE public."provider_connections" OWNER TO didm_automation_owner;
ALTER TABLE public."provider_syncs" OWNER TO didm_automation_owner;
ALTER TABLE public."retention_runs" OWNER TO didm_automation_owner;
ALTER TABLE public."retrieval_credentials" OWNER TO didm_automation_owner;
ALTER TABLE public."settings" OWNER TO didm_automation_owner;
ALTER TABLE public."team_members" OWNER TO didm_automation_owner;
ALTER TABLE public."teams" OWNER TO didm_automation_owner;
ALTER TABLE public."trainee_agent_training_profiles" OWNER TO didm_automation_owner;
ALTER TABLE public."training_evaluations" OWNER TO didm_automation_owner;
ALTER TABLE public."training_org_limits" OWNER TO didm_automation_owner;
ALTER TABLE public."training_org_settings" OWNER TO didm_automation_owner;
ALTER TABLE public."training_recordings" OWNER TO didm_automation_owner;
ALTER TABLE public."training_scenarios" OWNER TO didm_automation_owner;
ALTER TABLE public."training_session_events" OWNER TO didm_automation_owner;
ALTER TABLE public."training_sessions" OWNER TO didm_automation_owner;
ALTER TABLE public."training_transcript_turns" OWNER TO didm_automation_owner;
ALTER TABLE public."training_transcripts" OWNER TO didm_automation_owner;
ALTER TABLE public."training_usage_adjustments" OWNER TO didm_automation_owner;
ALTER TABLE public."training_usage_events" OWNER TO didm_automation_owner;
ALTER TABLE public."training_usage_reservations" OWNER TO didm_automation_owner;
ALTER TABLE public."users" OWNER TO didm_automation_owner;
ALTER TABLE public."webhook_events" OWNER TO didm_automation_owner;
ALTER TABLE public."whatsapp_claims" OWNER TO didm_automation_owner;
ALTER TABLE public."whatsapp_messages" OWNER TO didm_automation_owner;
-- Owned sequence public."alerts_id_seq" follows parent ownership; verify, do not detach.
-- Owned sequence public."audit_events_id_seq" follows parent ownership; verify, do not detach.
-- Owned sequence public."batches_id_seq" follows parent ownership; verify, do not detach.
-- Owned sequence public."call_attempts_id_seq" follows parent ownership; verify, do not detach.
-- Owned sequence public."imported_leads_id_seq" follows parent ownership; verify, do not detach.
-- Owned sequence public."outbound_calls_id_seq" follows parent ownership; verify, do not detach.
-- Owned sequence public."whatsapp_claims_id_seq" follows parent ownership; verify, do not detach.
-- Owned sequence public."whatsapp_messages_id_seq" follows parent ownership; verify, do not detach.
REVOKE ALL ON TABLE public."agent_assignments" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."agent_assignments" TO didm_automation_user;
REVOKE ALL ON TABLE public."agent_validation_runs" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."agent_validation_runs" TO didm_automation_user;
REVOKE ALL ON TABLE public."agent_version_knowledge_items" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."agent_version_knowledge_items" TO didm_automation_user;
REVOKE ALL ON TABLE public."agent_versions" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."agent_versions" TO didm_automation_user;
REVOKE ALL ON TABLE public."agents" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."agents" TO didm_automation_user;
REVOKE ALL ON TABLE public."alembic_version" FROM PUBLIC, didm_automation_user;
GRANT SELECT ON TABLE public."alembic_version" TO didm_automation_user;
REVOKE ALL ON TABLE public."alerts" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."alerts" TO didm_automation_user;
REVOKE ALL ON TABLE public."audit_events" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."audit_events" TO didm_automation_user;
REVOKE ALL ON TABLE public."auth_sessions" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."auth_sessions" TO didm_automation_user;
REVOKE ALL ON TABLE public."batches" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."batches" TO didm_automation_user;
REVOKE ALL ON TABLE public."browser_session_tokens" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."browser_session_tokens" TO didm_automation_user;
REVOKE ALL ON TABLE public."call_attempts" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."call_attempts" TO didm_automation_user;
REVOKE ALL ON TABLE public."evaluation_jobs" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."evaluation_jobs" TO didm_automation_user;
REVOKE ALL ON TABLE public."evaluation_rubric_versions" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."evaluation_rubric_versions" TO didm_automation_user;
REVOKE ALL ON TABLE public."evaluation_rubrics" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."evaluation_rubrics" TO didm_automation_user;
REVOKE ALL ON TABLE public."evaluation_usage" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."evaluation_usage" TO didm_automation_user;
REVOKE ALL ON TABLE public."imported_leads" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."imported_leads" TO didm_automation_user;
REVOKE ALL ON TABLE public."invitations" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."invitations" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_chunks" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_chunks" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_document_revisions" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_document_revisions" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_documents" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_documents" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_embeddings" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_embeddings" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_faq_entries" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_faq_entries" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_faq_revisions" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_faq_revisions" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_jobs" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_jobs" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_libraries" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_libraries" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_retrieval_events" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_retrieval_events" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_snapshot_items" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_snapshot_items" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_snapshots" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_snapshots" TO didm_automation_user;
REVOKE ALL ON TABLE public."knowledge_text_blocks" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."knowledge_text_blocks" TO didm_automation_user;
REVOKE ALL ON TABLE public."memberships" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."memberships" TO didm_automation_user;
REVOKE ALL ON TABLE public."organizations" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."organizations" TO didm_automation_user;
REVOKE ALL ON TABLE public."outbound_calls" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."outbound_calls" TO didm_automation_user;
REVOKE ALL ON TABLE public."outbound_sync_states" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."outbound_sync_states" TO didm_automation_user;
REVOKE ALL ON TABLE public."password_reset_tokens" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."password_reset_tokens" TO didm_automation_user;
REVOKE ALL ON TABLE public."phone_verification_challenges" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."phone_verification_challenges" TO didm_automation_user;
REVOKE ALL ON TABLE public."provider_connections" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."provider_connections" TO didm_automation_user;
REVOKE ALL ON TABLE public."provider_syncs" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."provider_syncs" TO didm_automation_user;
REVOKE ALL ON TABLE public."retention_runs" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."retention_runs" TO didm_automation_user;
REVOKE ALL ON TABLE public."retrieval_credentials" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."retrieval_credentials" TO didm_automation_user;
REVOKE ALL ON TABLE public."settings" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."settings" TO didm_automation_user;
REVOKE ALL ON TABLE public."team_members" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."team_members" TO didm_automation_user;
REVOKE ALL ON TABLE public."teams" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."teams" TO didm_automation_user;
REVOKE ALL ON TABLE public."trainee_agent_training_profiles" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."trainee_agent_training_profiles" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_evaluations" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_evaluations" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_org_limits" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_org_limits" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_org_settings" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_org_settings" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_recordings" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_recordings" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_scenarios" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_scenarios" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_session_events" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_session_events" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_sessions" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_sessions" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_transcript_turns" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_transcript_turns" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_transcripts" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_transcripts" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_usage_adjustments" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_usage_adjustments" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_usage_events" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_usage_events" TO didm_automation_user;
REVOKE ALL ON TABLE public."training_usage_reservations" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."training_usage_reservations" TO didm_automation_user;
REVOKE ALL ON TABLE public."users" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."users" TO didm_automation_user;
REVOKE ALL ON TABLE public."webhook_events" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."webhook_events" TO didm_automation_user;
REVOKE ALL ON TABLE public."whatsapp_claims" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."whatsapp_claims" TO didm_automation_user;
REVOKE ALL ON TABLE public."whatsapp_messages" FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."whatsapp_messages" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."alerts_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."alerts_id_seq" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."audit_events_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."audit_events_id_seq" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."batches_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."batches_id_seq" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."call_attempts_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."call_attempts_id_seq" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."imported_leads_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."imported_leads_id_seq" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."outbound_calls_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."outbound_calls_id_seq" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."whatsapp_claims_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."whatsapp_claims_id_seq" TO didm_automation_user;
REVOKE ALL ON SEQUENCE public."whatsapp_messages_id_seq" FROM PUBLIC, didm_automation_user;
GRANT USAGE, SELECT ON SEQUENCE public."whatsapp_messages_id_seq" TO didm_automation_user;
-- No application routines exist in reviewed inventory: EXECUTE allowlist is empty.
-- No blanket grant or application-routine creation here.
-- Proposed defaults are owner-specific, conservative: migrations explicitly grant
-- DML on each NEW application table, so recreated alembic_version stays SELECT-only.
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner REVOKE ALL ON SEQUENCES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner REVOKE EXECUTE ON ROUTINES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner IN SCHEMA public
 GRANT SELECT ON TABLES TO didm_automation_user;
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner IN SCHEMA public
 GRANT USAGE,SELECT ON SEQUENCES TO didm_automation_user;
-- Pending: explicit reviewed migration login membership WITH SET TRUE,
-- owner grant/default ACL reversal, exact column ACL revokes and grantor handling.
-- Never grant owner membership to runtime; never use REASSIGN OWNED / DROP OWNED.
-- Pending: final assertions for exact owners/ACLs/defaults/limits and zero runtime
-- CREATE/TEMP/TRUNCATE/TRIGGER/REFERENCES/MAINTAIN/setval/owner-assumption rights.
-- No unrelated database ACL operation belongs in this file.
ROLLBACK;
