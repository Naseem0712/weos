-- Create an independent Cloudflare D1 database; never use the WEOS app database.
CREATE TABLE IF NOT EXISTS enquiries (
  id TEXT PRIMARY KEY NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  rate_key TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  phone TEXT NOT NULL,
  city TEXT NOT NULL,
  country TEXT NOT NULL,
  purpose TEXT NOT NULL,
  message TEXT NOT NULL,
  source TEXT NOT NULL,
  notification_state TEXT NOT NULL DEFAULT 'PENDING',
  notification_attempts INTEGER NOT NULL DEFAULT 0,
  notification_attempt_at INTEGER
);
CREATE INDEX IF NOT EXISTS enquiries_created_idx ON enquiries(created_at DESC);
CREATE INDEX IF NOT EXISTS enquiries_rate_idx ON enquiries(rate_key, created_at);
CREATE INDEX IF NOT EXISTS enquiries_expiry_idx ON enquiries(expires_at);
CREATE INDEX IF NOT EXISTS enquiries_notification_idx ON enquiries(notification_state, notification_attempt_at);
