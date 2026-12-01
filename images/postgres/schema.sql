CREATE SCHEMA :"schema_name" AUTHORIZATION techo_owner;

GRANT USAGE ON SCHEMA :"schema_name" TO :"app_user", grafana_reader;

ALTER DEFAULT PRIVILEGES FOR ROLE techo_owner IN SCHEMA :"schema_name"
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE techo_owner IN SCHEMA :"schema_name"
  GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE techo_owner IN SCHEMA :"schema_name"
  GRANT SELECT ON TABLES TO grafana_reader;

ALTER ROLE :"app_user" SET search_path TO :"schema_name";
