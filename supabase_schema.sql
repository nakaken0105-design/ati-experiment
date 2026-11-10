create table if not exists public.experiment_records (
  namespace text not null,
  owner_key text not null,
  record_key text not null,
  payload jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (namespace, owner_key, record_key)
);

alter table public.experiment_records enable row level security;

revoke all on table public.experiment_records from anon, authenticated;

comment on table public.experiment_records is
  'ATI診断実験の参加者別JSON記録。Streamlitサーバのservice_roleのみが操作する。';

