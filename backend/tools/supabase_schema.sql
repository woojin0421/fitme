-- Run once in Supabase SQL Editor before importing the existing public data.
CREATE TABLE IF NOT EXISTS public.codes (email text PRIMARY KEY, digest text, issued bigint, attempts integer);
CREATE TABLE IF NOT EXISTS public.mail_budget (issued bigint);
CREATE TABLE IF NOT EXISTS public.profiles (email text PRIMARY KEY, styles text);
CREATE TABLE IF NOT EXISTS public.profile_names (email text PRIMARY KEY, name text NOT NULL);
CREATE TABLE IF NOT EXISTS public.tokens (digest text PRIMARY KEY, email text, expires bigint);
CREATE TABLE IF NOT EXISTS public.passwords (email text PRIMARY KEY, salt text NOT NULL, digest text NOT NULL);
CREATE TABLE IF NOT EXISTS public.login_attempts (email text PRIMARY KEY, started bigint, attempts integer);
CREATE TABLE IF NOT EXISTS public.snaps (result_id text PRIMARY KEY, email text, created bigint);
CREATE TABLE IF NOT EXISTS public.snap_clothes (result_id text PRIMARY KEY, clothes_json text NOT NULL);
CREATE TABLE IF NOT EXISTS public.fittings (result_id text PRIMARY KEY, email text, created bigint);
CREATE TABLE IF NOT EXISTS public.snap_ratings (result_id text NOT NULL, user_key text NOT NULL, rating integer NOT NULL, PRIMARY KEY(result_id,user_key));
CREATE TABLE IF NOT EXISTS public.clothes (id text PRIMARY KEY, public integer NOT NULL, metadata text NOT NULL, mime text NOT NULL, image bytea NOT NULL DEFAULT '\x'::bytea);
CREATE TABLE IF NOT EXISTS public.clothes_comments (id text PRIMARY KEY, item_id text NOT NULL, author text NOT NULL, text text NOT NULL, created bigint NOT NULL);

-- The mobile app authenticates through FitMe's server. No client may access these tables directly.
DO $$
DECLARE table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['codes','mail_budget','profiles','profile_names','tokens',
      'passwords','login_attempts','snaps','snap_clothes','fittings','snap_ratings',
      'clothes','clothes_comments'] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon, authenticated', table_name);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.%I TO service_role', table_name);
    END LOOP;
END $$;
