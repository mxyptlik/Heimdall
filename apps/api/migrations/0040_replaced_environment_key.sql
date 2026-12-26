-- Only a change of HEIMDALL_API_KEY revokes a key set by it. A server still holding the earlier
-- value would bring that key back at its next start, revoke the current one and put its own limits
-- back. Refusing here also stops servers older than this file: their whole change is undone.
CREATE FUNCTION core.keep_replaced_environment_key() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'This HEIMDALL_API_KEY was replaced and stays revoked. Set the current or a new one.';
END
$$;

CREATE TRIGGER keep_replaced_environment_key BEFORE UPDATE OF revoked_at ON core.api_keys
  FOR EACH ROW
  WHEN (OLD.environment AND OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL)
  EXECUTE FUNCTION core.keep_replaced_environment_key();
