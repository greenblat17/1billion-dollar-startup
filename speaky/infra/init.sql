\getenv core_password CORE_PASSWORD
\getenv agent_password AGENT_PASSWORD

BEGIN;
CREATE EXTENSION vector;
CREATE ROLE core LOGIN PASSWORD :'core_password';
CREATE ROLE agent LOGIN PASSWORD :'agent_password';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CREATE ON DATABASE speaky TO core;
GRANT CREATE ON SCHEMA public TO core;
CREATE SCHEMA agent AUTHORIZATION agent;
ALTER ROLE agent SET search_path = agent, public;
ALTER ROLE core SET search_path = core, public;
COMMIT;
