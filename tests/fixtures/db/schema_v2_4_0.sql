-- Schema that v2.4.0 created with create_all (after scripts/init_postgres.sql).
-- pg_dump --schema-only of an empty installation: no data. Used by test_postgres_migrations.py.
SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp" WITH SCHEMA public;
SET default_tablespace = '';
SET default_table_access_method = heap;
CREATE TABLE public._schema_version (
    version character varying(20) NOT NULL,
    applied_at timestamp with time zone DEFAULT now(),
    description text
);
CREATE TABLE public.alerts (
    alert_id character varying(50) NOT NULL,
    fraud_type character varying(50) NOT NULL,
    severity character varying(20) NOT NULL,
    confidence double precision NOT NULL,
    transaction_id character varying(50) NOT NULL,
    sender_iban character varying(34) NOT NULL,
    sender_name character varying(200) NOT NULL,
    sender_city character varying(100) NOT NULL,
    receiver_iban character varying(34) NOT NULL,
    receiver_name character varying(200) NOT NULL,
    receiver_city character varying(100) NOT NULL,
    amount double precision NOT NULL,
    currency character varying(3) NOT NULL,
    title character varying(200) NOT NULL,
    description text NOT NULL,
    evidence jsonb NOT NULL,
    related_transactions character varying[] NOT NULL,
    related_accounts character varying[] NOT NULL,
    case_id character varying(50),
    detected_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    is_dismissed boolean NOT NULL,
    dismissed_by character varying(100),
    dismissed_at timestamp with time zone,
    dismissed_reason text,
    detector_versions jsonb NOT NULL,
    processing_time_ms double precision NOT NULL
);
CREATE TABLE public.case_events (
    event_id character varying(50) NOT NULL,
    case_id character varying(50) NOT NULL,
    event_type character varying(50) NOT NULL,
    actor character varying(100) NOT NULL,
    actor_type character varying(20) NOT NULL,
    description text NOT NULL,
    previous_value text,
    new_value text,
    extra_data jsonb NOT NULL,
    alert_id character varying(50),
    transaction_id character varying(50),
    created_at timestamp with time zone NOT NULL,
    ip_address character varying(45),
    user_agent text
);
CREATE TABLE public.cases (
    case_id character varying(50) NOT NULL,
    title character varying(300) NOT NULL,
    description text NOT NULL,
    status character varying(50) NOT NULL,
    priority character varying(10) NOT NULL,
    primary_fraud_type character varying(50),
    fraud_types character varying[] NOT NULL,
    alert_count integer NOT NULL,
    total_amount double precision NOT NULL,
    max_severity character varying(20) NOT NULL,
    avg_confidence double precision NOT NULL,
    involved_accounts character varying[] NOT NULL,
    involved_transactions character varying[] NOT NULL,
    assigned_to character varying(100),
    assigned_team character varying(100),
    tags character varying[] NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    first_alert_at timestamp with time zone,
    last_alert_at timestamp with time zone,
    sla_due_at timestamp with time zone,
    sla_breached boolean NOT NULL,
    resolution text,
    resolved_at timestamp with time zone,
    resolved_by character varying(100),
    str_required boolean NOT NULL,
    str_filed boolean NOT NULL,
    str_filed_at timestamp with time zone,
    str_reference character varying(100),
    notes_count integer NOT NULL,
    last_note text
);
CREATE TABLE public.model_versions (
    version_id character varying(50) NOT NULL,
    model_name character varying(100) NOT NULL,
    version character varying(20) NOT NULL,
    stage character varying(20) NOT NULL,
    is_active boolean NOT NULL,
    metrics jsonb NOT NULL,
    training_dataset character varying(200),
    training_samples integer NOT NULL,
    training_time_seconds double precision NOT NULL,
    hyperparameters jsonb NOT NULL,
    artifact_path character varying(500),
    artifact_hash character varying(64),
    created_at timestamp with time zone NOT NULL,
    deployed_at timestamp with time zone,
    description text NOT NULL,
    created_by character varying(100) NOT NULL
);
CREATE TABLE public.refresh_tokens (
    token_id character varying(50) NOT NULL,
    user_id character varying(50) NOT NULL,
    token_hash character varying(255) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone NOT NULL,
    user_agent text,
    ip_address character varying(45),
    is_revoked boolean NOT NULL
);
CREATE TABLE public.transactions_summary (
    transaction_id character varying(50) NOT NULL,
    sender_iban character varying(34) NOT NULL,
    sender_name character varying(200) NOT NULL,
    sender_city character varying(100) NOT NULL,
    receiver_iban character varying(34) NOT NULL,
    receiver_name character varying(200) NOT NULL,
    receiver_city character varying(100) NOT NULL,
    amount double precision NOT NULL,
    currency character varying(3) NOT NULL,
    description text NOT NULL,
    "timestamp" timestamp with time zone NOT NULL,
    channel character varying(20) NOT NULL,
    is_fraud boolean NOT NULL,
    fraud_score double precision NOT NULL,
    alert_ids character varying[] NOT NULL,
    case_id character varying(50),
    processed_at timestamp with time zone NOT NULL,
    processing_time_ms double precision NOT NULL,
    detector_versions jsonb NOT NULL
);
CREATE TABLE public.users (
    user_id character varying(50) NOT NULL,
    username character varying(50) NOT NULL,
    email character varying(255) NOT NULL,
    password_hash character varying(255) NOT NULL,
    full_name character varying(200) NOT NULL,
    role character varying(20) NOT NULL,
    status character varying(20) NOT NULL,
    team character varying(100),
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    last_login timestamp with time zone,
    preferences jsonb NOT NULL,
    failed_login_attempts integer NOT NULL,
    locked_until timestamp with time zone
);
ALTER TABLE ONLY public._schema_version
    ADD CONSTRAINT _schema_version_pkey PRIMARY KEY (version);
ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT alerts_pkey PRIMARY KEY (alert_id);
ALTER TABLE ONLY public.case_events
    ADD CONSTRAINT case_events_pkey PRIMARY KEY (event_id);
ALTER TABLE ONLY public.cases
    ADD CONSTRAINT cases_pkey PRIMARY KEY (case_id);
ALTER TABLE ONLY public.model_versions
    ADD CONSTRAINT model_versions_pkey PRIMARY KEY (version_id);
ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT refresh_tokens_pkey PRIMARY KEY (token_id);
ALTER TABLE ONLY public.transactions_summary
    ADD CONSTRAINT transactions_summary_pkey PRIMARY KEY (transaction_id);
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (user_id);
CREATE INDEX ix_alerts_case_id ON public.alerts USING btree (case_id);
CREATE INDEX ix_alerts_detected_at ON public.alerts USING btree (detected_at);
CREATE INDEX ix_alerts_detected_at_desc ON public.alerts USING btree (detected_at DESC);
CREATE INDEX ix_alerts_fraud_severity ON public.alerts USING btree (fraud_type, severity);
CREATE INDEX ix_alerts_fraud_type ON public.alerts USING btree (fraud_type);
CREATE INDEX ix_alerts_receiver_iban ON public.alerts USING btree (receiver_iban);
CREATE INDEX ix_alerts_sender_iban ON public.alerts USING btree (sender_iban);
CREATE INDEX ix_alerts_sender_receiver ON public.alerts USING btree (sender_iban, receiver_iban);
CREATE INDEX ix_alerts_severity ON public.alerts USING btree (severity);
CREATE INDEX ix_alerts_transaction_id ON public.alerts USING btree (transaction_id);
CREATE INDEX ix_case_events_case_created ON public.case_events USING btree (case_id, created_at DESC);
CREATE INDEX ix_case_events_case_id ON public.case_events USING btree (case_id);
CREATE INDEX ix_case_events_created_at ON public.case_events USING btree (created_at);
CREATE INDEX ix_case_events_event_type ON public.case_events USING btree (event_type);
CREATE INDEX ix_cases_assigned_to ON public.cases USING btree (assigned_to);
CREATE INDEX ix_cases_created_at ON public.cases USING btree (created_at);
CREATE INDEX ix_cases_created_at_desc ON public.cases USING btree (created_at DESC);
CREATE INDEX ix_cases_priority ON public.cases USING btree (priority);
CREATE INDEX ix_cases_status ON public.cases USING btree (status);
CREATE INDEX ix_cases_status_priority ON public.cases USING btree (status, priority);
CREATE INDEX ix_model_versions_is_active ON public.model_versions USING btree (is_active);
CREATE INDEX ix_model_versions_model_name ON public.model_versions USING btree (model_name);
CREATE INDEX ix_model_versions_stage ON public.model_versions USING btree (stage);
CREATE INDEX ix_refresh_tokens_user_id ON public.refresh_tokens USING btree (user_id);
CREATE INDEX ix_transactions_summary_is_fraud ON public.transactions_summary USING btree (is_fraud);
CREATE INDEX ix_transactions_summary_receiver_iban ON public.transactions_summary USING btree (receiver_iban);
CREATE INDEX ix_transactions_summary_sender_iban ON public.transactions_summary USING btree (sender_iban);
CREATE INDEX ix_transactions_summary_timestamp ON public.transactions_summary USING btree ("timestamp");
CREATE INDEX ix_txn_fraud ON public.transactions_summary USING btree (is_fraud, "timestamp" DESC);
CREATE INDEX ix_txn_timestamp_desc ON public.transactions_summary USING btree ("timestamp" DESC);
CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);
CREATE INDEX ix_users_role ON public.users USING btree (role);
CREATE INDEX ix_users_status ON public.users USING btree (status);
CREATE UNIQUE INDEX ix_users_username ON public.users USING btree (username);
ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT alerts_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.cases(case_id) ON DELETE SET NULL;
ALTER TABLE ONLY public.case_events
    ADD CONSTRAINT case_events_case_id_fkey FOREIGN KEY (case_id) REFERENCES public.cases(case_id) ON DELETE CASCADE;
ALTER TABLE ONLY public.refresh_tokens
    ADD CONSTRAINT refresh_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(user_id) ON DELETE CASCADE;
