-- ─────────────────────────────────────────────────────────────────────────────
-- Migration: add token_version column for logout-based token revocation
-- Run once in your Supabase SQL editor (Dashboard → SQL Editor)
-- ─────────────────────────────────────────────────────────────────────────────

-- 1. Add token_version column (defaults to 0, so existing users are unaffected)
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0;

-- 2. Optional: index for faster lookup on auth middleware hot-path
CREATE INDEX IF NOT EXISTS idx_users_token_version ON users (id, token_version);

-- 3. Verify the column was added
SELECT column_name, data_type, column_default
FROM information_schema.columns
WHERE table_name = 'users' AND column_name = 'token_version';
