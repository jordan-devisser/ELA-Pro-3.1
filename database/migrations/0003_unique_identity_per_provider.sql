-- One identity per provider per user (e.g. a user can't link two Microsoft accounts).
ALTER TABLE user_identities
  ADD CONSTRAINT uq_user_identities_user_provider UNIQUE (user_id, provider);

-- The new constraint's index starts with user_id, so it already speeds up
-- lookups by user_id. This separate index is now redundant.
DROP INDEX ix_user_identities_user;