CREATE ROLE techo_owner LOGIN PASSWORD :'owner_password';
CREATE ROLE contracts_app LOGIN PASSWORD :'contracts_password';
CREATE ROLE payments_app LOGIN PASSWORD :'payments_password';
CREATE ROLE maintenance_app LOGIN PASSWORD :'maintenance_password';
CREATE ROLE bot_app LOGIN PASSWORD :'bot_password';
CREATE ROLE notifications_app LOGIN PASSWORD :'notifications_password';
CREATE ROLE grafana_reader LOGIN PASSWORD :'reader_password';

ALTER DATABASE techo OWNER TO techo_owner;
ALTER DATABASE techo SET timezone TO 'America/Bogota';
REVOKE ALL ON DATABASE techo FROM PUBLIC;
GRANT CONNECT ON DATABASE techo TO contracts_app, payments_app, maintenance_app, bot_app, notifications_app, grafana_reader;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

ALTER ROLE grafana_reader SET default_transaction_read_only TO on;
