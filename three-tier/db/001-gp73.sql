-- The official postgres image runs this script once, on an empty volume.
\set ON_ERROR_STOP on
BEGIN;

DO $bootstrap$
DECLARE
    secret_text text := btrim(pg_read_file('/run/secrets/gp73_reader'), E'\r\n');
BEGIN
    IF secret_text !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'Invalid reader password file';
    END IF;
    EXECUTE format(
        'CREATE ROLE gp73_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
        secret_text
    );
END;
$bootstrap$;

REVOKE ALL ON DATABASE homelab FROM PUBLIC;
GRANT CONNECT ON DATABASE homelab TO gp73_reader;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA lab AUTHORIZATION postgres;
CREATE TABLE lab.probe (
    id smallint PRIMARY KEY,
    message text NOT NULL
);
INSERT INTO lab.probe (id, message) VALUES (1, 'GP73 DB OK');
GRANT USAGE ON SCHEMA lab TO gp73_reader;
GRANT SELECT ON TABLE lab.probe TO gp73_reader;

COMMIT;
