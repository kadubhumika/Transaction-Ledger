
import ast, configparser, os, sys

EXPECTED = {
 "backend/analytics_routes.py": [
  "analytics",
  "router"
 ],
 "backend/analytics_service.py": [
  "_compute_analytics",
  "get_user_analytics"
 ],
 "backend/auth.py": [
  "SignupValidator"
 ],
 "backend/bank_account_models.py": [
  "BankAccount"
 ],
 "backend/bank_account_routes.py": [
  "CreateAccountData",
  "SwitchAccountData",
  "active_account",
  "create_account",
  "get_accounts",
  "router",
  "summary",
  "switch_account"
 ],
 "backend/config.py": [
  "DEFAULT_CORS_ORIGINS",
  "PROJECT_ROOT",
  "Settings",
  "_ENV_FILE",
  "get_settings",
  "settings"
 ],
 "backend/core.py": [
  "ACCESS_TOKEN_EXPIRE_MINUTES",
  "ALGORITHM",
  "BCRYPT_ROUNDS",
  "DUMMY_HASH",
  "LEGACY_PREFIX",
  "SECRET_KEY",
  "_prepare",
  "create_jwt",
  "decode_jwt",
  "generate_otp",
  "hash_password",
  "is_legacy_hash",
  "needs_rehash",
  "validate_aadhaar",
  "validate_accountNo",
  "validate_password",
  "verify_password"
 ],
 "backend/data_class.py": [
  "LoginData",
  "OTPVerifyData",
  "ScheduledPaymentCreate",
  "SignupData"
 ],
 "backend/database.py": [
  "Base",
  "SessionLocal",
  "engine",
  "get_db"
 ],
 "backend/dependencies.py": [
  "_unauthorized",
  "authenticate_token",
  "bearer_scheme",
  "get_current_user",
  "require_self",
  "same_email"
 ],
 "backend/dummy_users.py": [
  "db",
  "users"
 ],
 "backend/email_service.py": [
  "send_email_otp"
 ],
 "backend/fraud_service.py": [
  "FraudService",
  "cache"
 ],
 "backend/models.py": [
  "ScheduledPayment",
  "User"
 ],
 "backend/money.py": [
  "CENT",
  "DECIMAL_PLACES",
  "MAX_DIGITS",
  "Money",
  "PositiveMoney",
  "fmt"
 ],
 "backend/pdf_routes.py": [
  "download_statement",
  "router"
 ],
 "backend/pdf_service.py": [
  "_build_statement",
  "generate_pdf_statement"
 ],
 "backend/profile_data.py": [
  "AddBalanceData",
  "UpdateProfileData"
 ],
 "backend/profile_routes.py": [
  "MAX_TOPUP",
  "add_balance",
  "get_profile",
  "router",
  "service",
  "update_profile"
 ],
 "backend/profile_service.py": [
  "ProfileService"
 ],
 "backend/redis_cache.py": [
  "RedisCache"
 ],
 "backend/redis_client.py": [
  "redis_client"
 ],
 "backend/routes.py": [
  "auth_router",
  "login",
  "me",
  "service",
  "signup",
  "verify_otp"
 ],
 "backend/scheduled_routes.py": [
  "router",
  "schedule_payment"
 ],
 "backend/scheduled_service.py": [
  "create_scheduled_payment"
 ],
 "backend/scheduler_engine.py": [
  "BATCH_SIZE",
  "_run_one",
  "execute_scheduled_payments",
  "log",
  "scheduler",
  "start_scheduler"
 ],
 "backend/schema_check.py": [
  "alembic_config",
  "check_schema_is_current",
  "current_revision",
  "expected_revision"
 ],
 "backend/search_routes.py": [
  "router",
  "search_user",
  "service"
 ],
 "backend/search_service.py": [
  "SearchService",
  "cache"
 ],
 "backend/service.py": [
  "AuthService",
  "validator"
 ],
 "backend/transaction_data.py": [
  "SendMoneyData"
 ],
 "backend/transaction_models.py": [
  "Transaction"
 ],
 "backend/transaction_routes.py": [
  "get_history",
  "router",
  "send_money",
  "service"
 ],
 "backend/transaction_service.py": [
  "TransactionService",
  "cache",
  "invalidate_search_cache",
  "log"
 ],
 "backend/transfer_core.py": [
  "TXN_SUCCESS",
  "TransferError",
  "_active_account",
  "execute_transfer",
  "fraud",
  "lock_accounts_in_order",
  "transfer_in_txn"
 ],
 "backend/websocket_manager.py": [
  "ConnectionManager",
  "manager"
 ],
 "alembic/env.py": [
  "config",
  "run_migrations_offline",
  "run_migrations_online",
  "target_metadata"
 ],
 "alembic/versions/0001_baseline_legacy_schema.py": [
  "_needs_creating",
  "branch_labels",
  "depends_on",
  "down_revision",
  "downgrade",
  "revision",
  "upgrade"
 ],
 "alembic/versions/0002_money_numeric_and_balance_check.py": [
  "MONEY",
  "branch_labels",
  "depends_on",
  "down_revision",
  "downgrade",
  "revision",
  "upgrade"
 ],
 "tests/db_helpers.py": [
  "_ids",
  "balance_of",
  "build_schema",
  "make_user",
  "reset_schema"
 ],
 "tests/test_atomic_transfers.py": [
  "_ids",
  "_tables",
  "balance_of",
  "clean",
  "make_user",
  "payment_status",
  "run_parallel",
  "schedule",
  "test_120_parallel_http_requests_never_overdraw",
  "test_150_parallel_transfers_drain_one_account_exactly",
  "test_add_balance_does_not_lose_a_transfer_that_commits_in_between",
  "test_add_balance_does_not_overwrite_concurrent_transfers",
  "test_an_impossible_transfer_does_not_touch_the_fraud_counters",
  "test_cache_failure_after_commit_does_not_become_an_error",
  "test_control_experiment_naive_lock_order_really_deadlocks",
  "test_database_itself_refuses_a_negative_balance",
  "test_due_payment_runs_once_across_repeated_ticks",
  "test_failure_after_balances_change_rolls_everything_back",
  "test_fraud_scores_and_blocking",
  "test_fraud_velocity_counter_is_atomic_under_concurrency",
  "test_locks_are_taken_lowest_id_first",
  "test_non_positive_amounts_fail_in_the_core_too",
  "test_one_bad_payment_does_not_stop_the_others",
  "test_opposite_direction_transfers_do_not_deadlock",
  "test_random_many_to_many_transfers_conserve_money",
  "test_scheduled_payment_with_too_little_money_fails_and_moves_nothing",
  "test_scheduler_uses_utc_not_server_local_time",
  "test_twelve_racing_workers_post_the_payment_exactly_once",
  "test_unknown_accounts_and_self_transfer_are_rejected",
  "total_money",
  "transfer",
  "txn_count"
 ],
 "tests/test_authorization.py": [
  "OWNED",
  "PROTECTED",
  "ROOT",
  "SCHED",
  "_counter",
  "_forge",
  "_tables",
  "balance",
  "clean",
  "client",
  "register",
  "send",
  "test_add_balance_credits_only_the_callers_account",
  "test_add_balance_rejects_negative_zero_and_huge_amounts",
  "test_app_refuses_to_start_without_a_strong_secret",
  "test_bad_tokens_are_rejected",
  "test_cannot_schedule_non_positive_amounts",
  "test_cannot_schedule_payments_from_someone_else",
  "test_cannot_send_to_yourself",
  "test_cannot_spend_from_someone_elses_account_by_naming_them",
  "test_cannot_switch_to_someone_elses_account",
  "test_cors_only_allows_the_real_frontend",
  "test_create_account_ignores_a_client_supplied_balance_and_email",
  "test_create_account_validates_input_and_duplicates",
  "test_email_comparison_ignores_case",
  "test_every_protected_route_requires_a_token",
  "test_expired_token_gets_a_clear_message",
  "test_garbage_authorization_header_is_401",
  "test_non_positive_amounts_are_rejected",
  "test_old_cached_search_results_with_balances_are_never_served",
  "test_old_unauthenticated_ws_route_is_gone",
  "test_public_routes_stay_public",
  "test_schedule_payment_uses_token_identity",
  "test_search_hides_other_peoples_money_details",
  "test_switching_between_your_own_accounts_works",
  "test_token_has_subject_issue_and_expiry",
  "test_token_of_a_deleted_user_stops_working",
  "test_transfer_uses_the_token_identity",
  "test_websocket_accepts_a_valid_token",
  "test_websocket_closes_if_no_auth_arrives_in_time",
  "test_websocket_rejects_bad_first_messages",
  "test_you_can_access_your_own_data",
  "test_you_cannot_touch_another_users_data",
  "test_you_only_get_your_own_notifications",
  "ws_auth"
 ],
 "tests/test_config.py": [
  "GOOD_DB",
  "GOOD_SECRET",
  "ROOT",
  "build",
  "env",
  "test_cors_origins_are_split_and_trimmed",
  "test_database_url_is_normalised_for_sqlalchemy",
  "test_env_example_documents_every_setting",
  "test_importing_the_app_without_config_fails_with_a_readable_message",
  "test_minimal_valid_environment_uses_safe_defaults",
  "test_new_name_wins_when_both_are_set",
  "test_no_hardcoded_secrets_in_source_or_compose",
  "test_nothing_outside_config_py_reads_the_environment",
  "test_old_smtp_password_name_still_works",
  "test_out_of_range_values_are_rejected",
  "test_real_env_file_is_git_ignored",
  "test_required_values_have_no_default",
  "test_secrets_never_appear_in_repr_or_str",
  "test_short_or_empty_secret_key_is_rejected",
  "test_startup_error_lists_what_is_wrong_but_never_the_value",
  "test_unknown_variables_are_ignored",
  "test_values_can_come_from_an_env_file_but_real_env_vars_win"
 ],
 "tests/test_migrations.py": [
  "LEGACY_DATA",
  "LEGACY_DDL",
  "column_type",
  "legacy_db",
  "sql",
  "test_a_negative_balance_stops_the_migration_before_changing_anything",
  "test_app_starts_only_when_the_schema_is_current",
  "test_balance_check_constraint_is_added_and_enforced",
  "test_downgrade_and_upgrade_again_round_trips",
  "test_existing_data_survives_the_upgrade",
  "test_floats_are_rounded_to_whole_cents",
  "test_fresh_database_gets_every_table_from_the_migrations",
  "test_models_and_migrations_agree_so_no_migration_was_forgotten",
  "test_money_columns_become_numeric_18_2",
  "test_sql_preview_mode_prints_the_statements_without_touching_the_database",
  "test_startup_refuses_an_out_of_date_database",
  "test_upgrade_records_the_version_and_running_it_twice_is_harmless",
  "upgrade_legacy"
 ],
 "tests/test_money.py": [
  "_tables",
  "acct",
  "auth",
  "clean",
  "client",
  "send",
  "test_100_parallel_one_cent_transfers_are_exact",
  "test_a_float_is_never_accepted_as_an_amount",
  "test_add_balance_accepts_cents_and_enforces_the_cap",
  "test_analytics_for_a_user_without_transactions_is_zero",
  "test_analytics_totals_are_exact_sums",
  "test_balances_come_back_from_the_database_as_decimal",
  "test_cached_balance_is_stored_as_an_exact_string",
  "test_every_money_column_is_numeric_18_2",
  "test_floats_really_do_lose_money_but_decimals_do_not",
  "test_fmt_helper",
  "test_fractional_scheduled_payments_now_work",
  "test_fraud_half_of_balance_boundary_is_exact",
  "test_fraud_large_transfer_boundary_is_exact",
  "test_no_float_or_integer_money_left_in_the_models",
  "test_pdf_statement_formats_amounts_with_two_decimals",
  "test_point_one_plus_point_two_is_exactly_point_three",
  "test_send_money_accepts_amounts_with_up_to_two_decimals",
  "test_send_money_rejects_invalid_amounts",
  "test_transfer_core_rejects_malformed_amounts",
  "test_transfer_with_cents_end_to_end_and_json_stays_a_number",
  "transfer"
 ],
 "tests/test_password_security.py": [
  "Login",
  "Signup",
  "auth",
  "db",
  "fast_bcrypt",
  "sent",
  "test_correct_password_verifies_and_wrong_one_does_not",
  "test_default_cost_factor_is_at_least_12",
  "test_failed_legacy_login_does_not_change_the_stored_value",
  "test_fresh_bcrypt_hash_does_not_need_rehash_but_weaker_cost_does",
  "test_garbage_or_missing_stored_hash_returns_false_instead_of_crashing",
  "test_hash_is_bcrypt_not_the_plain_text",
  "test_legacy_hash_still_verifies_and_is_flagged_for_upgrade",
  "test_legacy_user_can_log_in_and_is_upgraded_to_bcrypt",
  "test_login_with_correct_password_sends_an_otp",
  "test_long_passwords_are_fully_used_not_truncated_at_72_bytes",
  "test_password_length_limits",
  "test_same_password_gives_different_hashes_because_of_salt",
  "test_signup_rejects_weak_password_with_a_helpful_message",
  "test_signup_stores_a_bcrypt_hash",
  "test_unicode_password_works",
  "test_wrong_password_and_unknown_email_get_the_same_401"
 ],
 "main.py": [
  "ALLOWED_ORIGINS",
  "WS_AUTH_TIMEOUT_SECONDS",
  "_ws_user_email",
  "app",
  "init_db",
  "on_startup",
  "websocket_endpoint"
 ]
}

problems = 0


def top_level_names(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.Assign):
            out.update(t.id for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            out.add(n.target.id)
    return out


for path, wanted in sorted(EXPECTED.items()):
    if not os.path.exists(path):
        print(f"MISSING  {path}")
        problems += 1
        continue
    try:
        have = top_level_names(path)
    except SyntaxError as e:
        print(f"BROKEN   {path}  (not valid Python: line {e.lineno})")
        problems += 1
        continue
    lacking = [w for w in wanted if w not in have]
    if lacking:
        print(f"WRONG    {path}  (does not contain: {', '.join(lacking[:4])}...)")
        problems += 1

# alembic.ini must be a real ini file
try:
    cp = configparser.RawConfigParser()
    cp.read("alembic.ini", encoding="utf-8")
    assert cp.has_option("alembic", "script_location")
    assert "def test_" not in open("alembic.ini", encoding="utf-8").read()
except Exception:
    print("WRONG    alembic.ini  (this is not an Alembic config file; restore it from the zip)")
    problems += 1

# requirements.txt
req = open("requirements.txt", "rb").read()
req = req.decode("utf-16" if req[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8").lower()
for pkg in ("alembic", "pydantic-settings", "pyjwt", "bcrypt"):
    if pkg not in req:
        print(f"MISSING  requirements.txt has no '{pkg}' line")
        problems += 1

# frontend reminders
html = open("frontend/index.html", encoding="utf-8").read()
for marker in ("authFetch", "auth_ok", 'step="0.01"'):
    if marker not in html:
        print(f"MISSING  frontend/index.html does not contain {marker}")
        problems += 1
if "127.0.0.1" in html:
    print("REMINDER frontend/index.html still points at 127.0.0.1 (fine for local testing; "
          "put the Render URLs back before you commit/deploy)")

print()
print("ALL FILES LOOK CORRECT" if problems == 0 else f"{problems} PROBLEM(S) FOUND - see above")
sys.exit(1 if problems else 0)
